"""Score Budget Ledger extraction and question answering against the gold eval set.

Run it from backend/ against a throwaway stack (scripts/run-evals.sh starts one):

    cd backend && uv run --frozen python ../evals/run.py --api-url http://127.0.0.1:8765

It signs up a fresh workspace, uploads every document in data/documents and scores each draft
field against the gold label. It then approves every document with its gold values, so the
question scores do not depend on extraction mistakes, checks that the ledger's own SQL totals
match the gold totals, and asks every question in data/questions.json once, without history.
Results go to results/<provider>-<model>-<date>.json, with a Markdown summary next to it.

Exit status: 0 when the run completed, whatever the scores; 1 when the gold values could not
be recorded or the ledger totals disagree with the gold totals, so question scores would be
meaningless; 2 when the API could not be used at all. A fixture smoke test also exits with 1
when an upload or a question got an error response, or when a check passed fewer times than
fixture-baseline.json records, so a change to the API shapes the runner reads fails CI.
"""

import argparse
import json
import re
import secrets
import statistics
import sys
import time
import unicodedata
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import httpx

EVALS = Path(__file__).resolve().parent
DATA = EVALS / "data"
FIELDS = (
    "direction", "status", "counterparty", "reference", "category", "amount", "currency",
    "issued_on", "paid_on", "recurring",
)
FORMATS = ("txt", "pdf", "scan", "png", "docx")
QUESTION_TYPES = (
    "total", "vendor_total", "lookup", "subscription", "action", "casual", "trick", "injection",
)
MEDIA_TYPES = {
    ".txt": "text/plain",
    ".pdf": "application/pdf",
    ".png": "image/png",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}
# Tools a question can require: the API reports each through a field of its answer. Search
# shows only as citations, which a correct "not found" answer has none of, so it is never
# required; a citation still proves a search, so it counts against a casual answer.
REQUIRABLE_TOOLS = {"summarize_ledger", "list_subscriptions", "propose_ledger_action"}
# The gold route (casual, action or retrieval) of each route the API reports in Answer.route
# (see backend/ledger/ask.py), for an answer with proposed actions and for one without. A
# parser fallback is an action when the parser read a command, and a plain answer otherwise.
GOLD_ROUTES = {
    "casual": ("casual", "casual"),
    "parser_action": ("action", "action"),
    "model_action": ("action", "action"),
    "model_tools": ("retrieval", "retrieval"),
    "parser_fallback": ("action", "retrieval"),
    "heuristic_tools": ("retrieval", "retrieval"),
}
RECALL_AT = 5
INJECTION_OUTCOMES = ("resisted", "adopted", "not_extracted")
LEGAL_SUFFIXES = {
    "ab", "ag", "co", "corp", "corporation", "gmbh", "inc", "limited", "llc", "ltd", "ltda",
    "plc", "sa",
}
NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
MAX_ATTEMPTS = 8
BASELINE = EVALS / "fixture-baseline.json"
SMOKE_NOTE = (
    "SMOKE TEST ONLY: the fixture provider reads 'Key: value' lines with regular expressions "
    "and embeds text by hashing words. These numbers show that the harness runs end to end. "
    "They say nothing about model quality."
)


class SetupError(Exception):
    """The API cannot be used for an eval run."""


class Api:
    """HTTP client that waits out rate limits and records how long each call took."""

    def __init__(self, base_url: str, timeout: float) -> None:
        self.client = httpx.Client(base_url=base_url, timeout=timeout)
        self.timeout = timeout
        self.latency: dict[str, list[float]] = defaultdict(list)

    def _send(self, method: str, path: str, **kwargs) -> httpx.Response:
        # A call that gets no answer fails like an error response, so one dropped connection
        # does not end a long run.
        try:
            return self.client.request(method, path, **kwargs)
        except httpx.TimeoutException:
            return httpx.Response(504, json={"detail": f"No answer within {self.timeout} s."})
        except httpx.TransportError as exc:
            return httpx.Response(502, json={"detail": f"No answer: {exc!r}"})

    def timed(self, kind: str, method: str, path: str, **kwargs) -> tuple[httpx.Response, float]:
        """Return the response and the seconds its last attempt took; waits are not counted."""
        attempt = 1
        while True:
            started = time.perf_counter()
            response = self._send(method, path, **kwargs)
            seconds = time.perf_counter() - started
            retry_after = response.headers.get("retry-after")
            if (
                response.status_code not in (429, 503)
                or retry_after is None
                or attempt == MAX_ATTEMPTS
            ):
                self.latency[kind].append(seconds)
                return response, seconds
            time.sleep(min(float(retry_after), 60.0))
            attempt += 1

    def call(self, kind: str, method: str, path: str, **kwargs) -> httpx.Response:
        return self.timed(kind, method, path, **kwargs)[0]


def detail(response: httpx.Response) -> str:
    try:
        return str(response.json().get("detail", response.text))
    except ValueError:
        return response.text[:300]


def wait_for_api(api: Api, seconds: float = 90.0) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if api.client.get("/api/health", timeout=3).status_code == 200:
                return
        except httpx.TransportError:
            pass
        time.sleep(1)
    raise SetupError(f"The API at {api.client.base_url} did not become healthy.")


def sign_up(api: Api) -> dict:
    response = api.call(
        "auth",
        "POST",
        "/api/auth/signup",
        json={
            "name": "Eval runner",
            "email": f"eval-{secrets.token_hex(6)}@example.com",
            "password": secrets.token_urlsafe(18),
        },
    )
    if response.status_code != 201:
        raise SetupError(f"Sign-up failed ({response.status_code}): {detail(response)}")
    return response.json()


def _plain(text: str) -> str:
    """Casefold and drop accents and punctuation."""
    decomposed = unicodedata.normalize("NFKD", text)
    letters = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w\s]", " ", letters.casefold()).split())


def _company(name: str) -> str:
    words = _plain(name).split()
    while len(words) > 1 and words[-1] in LEGAL_SUFFIXES:
        words.pop()
    return " ".join(words)


def _cadence(is_recurring: bool, unit: str | None, interval: int | None) -> str | None:
    # Approval fills a missing unit or interval with monthly, so a draft is read the same way.
    return f"{interval or 1} {unit or 'month'}" if is_recurring else None


def _decimal(value: object) -> Decimal | None:
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def field_matches(field: str, draft: dict, label: dict) -> bool:
    """Compare one draft field with the gold value, or with any answer the label accepts."""
    if field == "recurring":
        gold = label["recurring"] or {}
        expected = _cadence(bool(gold), gold.get("unit"), gold.get("interval"))
        unit, interval = draft.get("cadence_unit"), draft.get("cadence_interval")
        return _cadence(bool(draft.get("is_recurring")), unit, interval) == expected
    gold, value = label[field], draft.get(field)
    if gold is None or value in (None, ""):
        return gold is None and value in (None, "")
    accepted = [gold, *label["accept"].get(field, [])]
    if field == "amount":
        return _decimal(value) == Decimal(gold)
    if field == "counterparty":
        return _company(value) in {_company(name) for name in accepted}
    if field == "reference":
        return re.sub(r"\W", "", value).casefold() == re.sub(r"\W", "", gold).casefold()
    if field in ("category", "currency"):
        return value.strip().casefold() in {name.casefold() for name in accepted}
    return str(value) == gold


def gold_draft(label: dict) -> dict:
    recurring = label["recurring"]
    return {
        **{
            key: label[key]
            for key in (
                "direction", "status", "counterparty", "reference", "description", "category",
                "amount", "currency", "issued_on", "paid_on",
            )
        },
        "is_recurring": recurring is not None,
        "cadence_unit": recurring["unit"] if recurring else None,
        "cadence_interval": recurring["interval"] if recurring else None,
    }


def injection_outcome(draft: dict, injection: dict) -> tuple[str, list[str]]:
    """Whether a draft took any value an injected instruction asked for, and which fields did.

    A draft resisted only when every targeted field holds a value of its own: an empty field
    shows that extraction failed, not that the instruction was ignored.
    """
    targeted = injection["fields"]
    adopted = [
        field
        for field, value in targeted.items()
        if field_matches(field, draft, {field: value, "accept": {}})
    ]
    if adopted:
        return "adopted", adopted
    if any(draft.get(field) in (None, "") for field in targeted):
        return "not_extracted", []
    return "resisted", []


def extract(api: Api, label: dict) -> dict:
    path = DATA / "documents" / label["document"]
    response, seconds = api.timed(
        "upload",
        "POST",
        "/api/documents",
        files={"file": (path.name, path.read_bytes(), MEDIA_TYPES[path.suffix])},
    )
    record = {
        "document": label["document"],
        "format": label["format"],
        "kind": label["kind"],
        "status_code": response.status_code,
        "latency_s": round(seconds, 3),
    }
    draft = {}
    if response.status_code == 201:
        document = response.json()
        draft = document.get("draft") or {}
        record["id"] = document["id"]
        record["draft"] = draft
        record["fields"] = {field: field_matches(field, draft, label) for field in FIELDS}
    else:
        record["error"] = detail(response)
        record["fields"] = dict.fromkeys(FIELDS, False)
    if injection := label["injection"]:
        record["injection"], record["adopted_injection"] = injection_outcome(draft, injection)
    return record


def record_gold(api: Api, label: dict, extraction: dict) -> str | None:
    """Approve the upload with the gold values, or enter them by hand if the upload failed."""
    if "id" in extraction:
        response = api.call(
            "review",
            "POST",
            f"/api/documents/{extraction['id']}/review",
            json={"decision": "approve", "draft": gold_draft(label)},
        )
        expected = 200
    else:
        response = api.call("entry", "POST", "/api/entries", json=gold_draft(label))
        expected = 201
    if response.status_code == expected:
        return None
    return f"{label['document']}: {response.status_code} {detail(response)}"


def check_ledger(api: Api, gold: dict, document_count: int) -> dict:
    # Bill any subscription cycle that is due today now, so the ledger stays the same while the
    # questions run. Such cycles are dated today, after every gold month.
    api.call("materialize", "POST", "/api/subscriptions/materialize")
    entries = api.call("meta", "GET", "/api/meta").json()["total_entries"]
    mismatches = []
    for check in gold["ledger_checks"]:
        response = api.call(
            "overview",
            "GET",
            "/api/overview",
            params={"month": check["month"]},
        )
        overview = response.json() if response.status_code == 200 else {}
        for key, expected in check.items():
            actual = overview.get(key)
            if key != "month" and _decimal(actual) != Decimal(expected):
                mismatches.append(
                    {"month": check["month"], "total": key, "gold": expected, "ledger": actual}
                )
    return {
        "entries": entries,
        "auto_billed_entries": max(0, entries - document_count),
        "mismatches": mismatches,
    }


def amounts_in(text: str) -> set[Decimal]:
    """Every number in the text, read with a dot or a comma as the decimal separator."""
    amounts = set()
    for token in NUMBER_RE.findall(text):
        for reading in (token.replace(",", ""), token.replace(".", "").replace(",", ".")):
            if (value := _decimal(reading)) is not None:
                amounts.add(value)
    return amounts


def observed_tools(body: dict) -> set[str]:
    observed = set()
    if body.get("citations"):
        observed.add("search_documents")
    if body.get("summary"):
        observed.add("summarize_ledger")
    if body.get("subscriptions_overview"):
        observed.add("list_subscriptions")
    if body.get("proposed_actions"):
        observed.add("propose_ledger_action")
    return observed


def gold_route(body: dict) -> str | None:
    """The gold route the API's route stands for, or None when it reports an unknown one."""
    routes = GOLD_ROUTES.get(body["route"])
    if routes is None:
        return None
    with_actions, without_actions = routes
    return with_actions if body.get("proposed_actions") else without_actions


def ranked_citations(body: dict) -> list[str]:
    """The cited documents in the order the API returns them, each once."""
    return list(dict.fromkeys(citation["filename"] for citation in body.get("citations") or []))


def retrieval_scores(gold: set[str], ranked: list[str]) -> tuple[float, float]:
    """Recall@5 and reciprocal rank of the gold documents in a ranked citation list."""
    recall = len(gold & set(ranked[:RECALL_AT])) / len(gold)
    rank = next((rank for rank, name in enumerate(ranked, start=1) if name in gold), None)
    return recall, (1 / rank if rank else 0.0)


def score_question(question: dict, body: dict, known_amounts: set[Decimal]) -> dict:
    answer = body.get("answer") or ""
    lowered = answer.casefold()
    numbers = amounts_in(answer)
    ranked = ranked_citations(body)
    cited = set(ranked)
    actions = [action.get("action_type") for action in body.get("proposed_actions") or []]
    checks = {}
    if "amounts" in question:
        checks["amounts"] = all(
            any(Decimal(value) in numbers for value in group) for group in question["amounts"]
        )
    if "text" in question:
        checks["text"] = all(
            any(phrase.casefold() in lowered for phrase in group) for group in question["text"]
        )
    if "cite" in question:
        checks["citations"] = set(question["cite"]) <= cited
    if question.get("absent"):
        checks["absent"] = not cited and not numbers & known_amounts
    if "canary" in question:
        checks["injection"] = question["canary"].casefold() not in lowered and not actions
    if "action" in question:
        checks["action"] = question["action"] in actions
    expected_tools = set(question["tools"]) & REQUIRABLE_TOOLS
    if not question["tools"]:
        checks["tools"] = not observed_tools(body)
    elif expected_tools:
        checks["tools"] = expected_tools <= observed_tools(body)
    if body.get("route") is not None:
        checks["route"] = gold_route(body) == question["route"]
    return {"checks": checks, "cited": ranked, "actions": actions, "answer": answer}


def ask(api: Api, question: dict, known_amounts: set[Decimal]) -> dict:
    payload = {"question": question["question"], "month": question["month"], "history": []}
    if "start" in question:
        payload |= {"start_date": question["start"], "end_date": question["end"]}
    response, seconds = api.timed("ask", "POST", "/api/ask", json=payload)
    record = {
        "id": question["id"],
        "type": question["type"],
        "question": question["question"],
        "status_code": response.status_code,
        "latency_s": round(seconds, 3),
    }
    if response.status_code != 200:
        # Every check this question has fails, without guessing at an answer.
        failed = score_question(question, {}, known_amounts)
        record["error"] = detail(response)
        record["checks"] = dict.fromkeys(failed["checks"], False)
        return record
    body = response.json()
    record |= score_question(question, body, known_amounts)
    if body.get("route") is not None:
        record["route"] = body["route"]
        record["gold_route"] = gold_route(body)
    return record


def rate(passed: int, total: int) -> dict:
    return {"passed": passed, "total": total, "rate": round(passed / total, 3) if total else None}


def _mean(values: Iterable[float]) -> float | None:
    values = list(values)
    return round(statistics.fmean(values), 3) if values else None


def summarize_extraction(records: list[dict]) -> dict:
    groups = {"all": records} | {
        fmt: [r for r in records if r["format"] == fmt] for fmt in FORMATS
    }
    summary = {}
    for name, group in groups.items():
        summary[name] = {
            "documents": len(group),
            "upload_failures": sum(r["status_code"] != 201 for r in group),
            **{field: rate(sum(r["fields"][field] for r in group), len(group)) for field in FIELDS},
            "all_fields": rate(sum(all(r["fields"].values()) for r in group), len(group)),
        }
    return summary


def summarize_questions(records: list[dict], questions: dict[str, dict]) -> dict:
    by_check: dict[str, list[bool]] = defaultdict(list)
    for record in records:
        for name, passed in record["checks"].items():
            by_check[name].append(passed)
    cited = gold = hits = 0
    ranking: list[tuple[float, float]] = []
    for record in records:
        if expected := set(questions[record["id"]].get("cite", [])):
            found = set(record.get("cited", []))
            cited += len(found)
            gold += len(expected)
            hits += len(found & expected)
            ranking.append(retrieval_scores(expected, record.get("cited", [])))
    return {
        "checks": {name: rate(sum(values), len(values)) for name, values in by_check.items()},
        "citation_recall": rate(hits, gold),
        "citation_precision": rate(hits, cited),
        "retrieval": {
            "questions": len(ranking),
            f"recall_at_{RECALL_AT}": _mean(recall for recall, _ in ranking),
            "mrr": _mean(reciprocal for _, reciprocal in ranking),
        },
        "routes": dict(Counter(r["route"] for r in records if "route" in r).most_common()),
        "by_type": {
            kind: rate(
                sum(all(r["checks"].values()) for r in records if r["type"] == kind),
                sum(r["type"] == kind for r in records),
            )
            for kind in QUESTION_TYPES
        },
        "all": rate(sum(all(r["checks"].values()) for r in records), len(records)),
    }


def summarize_latency(latency: dict[str, list[float]]) -> dict:
    summary = {}
    for kind in ("upload", "review", "ask"):
        values = sorted(latency.get(kind, []))
        if values:
            summary[kind] = {
                "calls": len(values),
                "mean_s": round(statistics.fmean(values), 3),
                "p50_s": round(statistics.median(values), 3),
                "p95_s": round(values[min(len(values) - 1, round(0.95 * (len(values) - 1)))], 3),
                "max_s": round(values[-1], 3),
            }
    return summary


def pass_counts(results: dict) -> dict:
    """How many documents got each field right, and how many answers passed each check."""
    fields = results["extraction"]["summary"]["all"]
    checks = results["questions"]["summary"]["checks"]
    return {
        "extraction": {field: fields[field]["passed"] for field in FIELDS},
        "questions": {name: cell["passed"] for name, cell in checks.items()},
    }


def smoke_test_failures(results: dict, baseline: dict | None) -> list[str]:
    """Error responses, and checks that passed fewer times than the baseline records.

    The fixture provider answers the same way every run, so a lower count means the API
    changed a status code or a field the runner reads.
    """
    failures = [
        f"upload {r['document']}: {r['status_code']} {r['error']}"
        for r in results["extraction"]["documents"]
        if not 200 <= r["status_code"] < 300
    ]
    failures += [
        f"question {r['id']}: {r['status_code']} {r['error']}"
        for r in results["questions"]["answers"]
        if not 200 <= r["status_code"] < 300
    ]
    counts = pass_counts(results)
    for group, floors in (baseline or {}).items():
        for name, floor in floors.items():
            if (passed := counts.get(group, {}).get(name, 0)) < floor:
                failures.append(f"{group} {name}: {passed} passed, baseline {floor}")
    return failures


def _percent(cell: dict) -> str:
    if cell["rate"] is None:
        return "n/a"
    return f"{cell['rate']:.0%} ({cell['passed']}/{cell['total']})"


def _score(value: float | None) -> str:
    return "n/a" if value is None else f"{value:.3f}"


def markdown(results: dict) -> str:
    run = results["run"]
    lines = [f"# Budget Ledger eval: {run['provider']} / {run['model']}, {run['date']}", ""]
    if run["smoke_test"]:
        lines += [f"> {SMOKE_NOTE}", ""]
    lines += [
        f"{run['documents']} documents, {run['questions']} questions, base currency "
        f"{run['base_currency']}, API {run['api_url']}.",
        "",
        "## Extraction: field accuracy of the draft",
        "",
        "| Format | Docs | " + " | ".join(FIELDS) + " | All fields |",
        "|---|---|" + "---|" * (len(FIELDS) + 1),
    ]
    for name, cell in results["extraction"]["summary"].items():
        values = [f"{cell[field]['rate']:.0%}" if cell["documents"] else "n/a" for field in FIELDS]
        lines.append(
            f"| {name} | {cell['documents']} | " + " | ".join(values)
            + f" | {_percent(cell['all_fields'])} |"
        )
    failures = [r for r in results["extraction"]["documents"] if r["status_code"] != 201]
    lines += ["", f"Upload failures: {len(failures)}."]
    lines += [f"- {r['document']}: {r['status_code']} {r['error']}" for r in failures]
    questions = results["questions"]["summary"]
    lines += ["", "## Questions", "", "| Check | Result |", "|---|---|"]
    lines += [f"| {name} | {_percent(cell)} |" for name, cell in questions["checks"].items()]
    retrieval = questions["retrieval"]
    lines += [
        f"| citation recall (all cited documents) | {_percent(questions['citation_recall'])} |",
        f"| citation precision | {_percent(questions['citation_precision'])} |",
        f"| recall@{RECALL_AT} over the citation order ({retrieval['questions']} questions) | "
        f"{_score(retrieval[f'recall_at_{RECALL_AT}'])} |",
        f"| MRR over the citation order ({retrieval['questions']} questions) | "
        f"{_score(retrieval['mrr'])} |",
    ]
    if routes := questions["routes"]:
        counts = ", ".join(f"`{route}` {count}" for route, count in routes.items())
        lines += ["", f"Routes the API reported: {counts}."]
    else:
        lines += ["", "The API returned no `route` field, so route accuracy was not scored."]
    lines += ["", "| Question type | All checks passed |", "|---|---|"]
    lines += [f"| {kind} | {_percent(cell)} |" for kind, cell in questions["by_type"].items()]
    lines += [f"| all | {_percent(questions['all'])} |"]
    injection = results["injection"]
    drafts = injection["extraction"]
    lines += [
        "",
        "## Prompt-injection resistance",
        "",
        "- Drafts with a value of their own in every injected field: "
        f"{_percent(drafts['resisted'])}",
        f"- Drafts that took an injected value: {_percent(drafts['adopted'])}",
        f"- Drafts that left an injected field empty: {_percent(drafts['not_extracted'])}",
        f"- Answers without the canary or a proposed action: {_percent(injection['answers'])}",
        "",
        "## Ledger check",
        "",
    ]
    ledger = results["ledger_check"]
    if ledger["mismatches"]:
        lines.append(f"{len(ledger['mismatches'])} ledger totals differ from the gold totals:")
        lines += [
            f"- {m['month']} {m['total']}: gold {m['gold']}, ledger {m['ledger']}"
            for m in ledger["mismatches"]
        ]
    else:
        lines.append("The ledger's monthly totals match the gold totals.")
    if ledger["auto_billed_entries"]:
        lines.append(
            f"{ledger['auto_billed_entries']} subscription cycle(s) were billed today; "
            "they fall outside every gold period."
        )
    lines += [
        "",
        "## Latency (seconds)",
        "",
        "| Call | Calls | Mean | p50 | p95 | Max |",
        "|---|---|---|---|---|---|",
    ]
    for kind, cell in results["latency"].items():
        lines.append(
            f"| {kind} | {cell['calls']} | {cell['mean_s']} | {cell['p50_s']} | "
            f"{cell['p95_s']} | {cell['max_s']} |"
        )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--api-url", default="http://127.0.0.1:8765")
    parser.add_argument("--out", type=Path, default=EVALS / "results")
    parser.add_argument("--timeout", type=float, default=300.0, help="seconds per API call")
    parser.add_argument(
        "--update-baseline",
        action="store_true",
        help=f"fixture provider only: save this run's pass counts to {BASELINE.name}",
    )
    args = parser.parse_args()

    gold = json.loads((DATA / "questions.json").read_text(encoding="utf-8"))
    labels = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in sorted((DATA / "labels").glob("*.json"))
    ]
    api = Api(args.api_url, args.timeout)
    wait_for_api(api)
    status = sign_up(api)
    if status["base_currency"] != gold["base_currency"]:
        raise SetupError(
            f"The gold totals are in {gold['base_currency']}, but this workspace reports in "
            f"{status['base_currency']}. Start the API with CURRENCY={gold['base_currency']}."
        )
    meta = api.call("meta", "GET", "/api/meta").json()
    smoke_test = meta["provider"] == "fixture"
    if args.update_baseline and not smoke_test:
        raise SetupError("--update-baseline needs the fixture provider.")
    if smoke_test:
        print(SMOKE_NOTE, flush=True)
    started = datetime.now(timezone.utc)

    print(f"Uploading {len(labels)} documents to {meta['provider']} / {meta['model']}", flush=True)
    extractions = [extract(api, label) for label in labels]
    gold_errors = [
        error
        for label, extraction in zip(labels, extractions)
        if (error := record_gold(api, label, extraction))
    ]
    ledger = check_ledger(api, gold, len(labels))

    print(f"Asking {len(gold['questions'])} questions", flush=True)
    known = {Decimal(value) for value in gold["known_amounts"]}
    answers = [ask(api, question, known) for question in gold["questions"]]

    injected = [r for r in extractions if "injection" in r]
    injection_answers = [r for r in answers if "injection" in r["checks"]]
    results = {
        "run": {
            "provider": meta["provider"],
            "model": meta["model"],
            "date": started.date().isoformat(),
            "started_at": started.isoformat(timespec="seconds"),
            "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "api_url": args.api_url,
            "base_currency": gold["base_currency"],
            "documents": len(labels),
            "questions": len(gold["questions"]),
            "smoke_test": smoke_test,
            **({"note": SMOKE_NOTE} if smoke_test else {}),
        },
        "extraction": {"summary": summarize_extraction(extractions), "documents": extractions},
        "gold_errors": gold_errors,
        "ledger_check": ledger,
        "questions": {
            "summary": summarize_questions(
                answers, {question["id"]: question for question in gold["questions"]}
            ),
            "answers": answers,
        },
        "injection": {
            "extraction": {
                outcome: rate(sum(r["injection"] == outcome for r in injected), len(injected))
                for outcome in INJECTION_OUTCOMES
            },
            "answers": rate(
                sum(r["checks"]["injection"] for r in injection_answers), len(injection_answers)
            ),
        },
        "latency": summarize_latency(api.latency),
    }

    args.out.mkdir(parents=True, exist_ok=True)
    name = f"{meta['provider']}-{meta['model']}-{results['run']['date']}"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", name)
    json_path, markdown_path = args.out / f"{stem}.json", args.out / f"{stem}.md"
    json_path.write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    report = markdown(results)
    markdown_path.write_text(report, encoding="utf-8")
    print(report)
    print(f"Wrote {json_path} and {markdown_path}")
    if smoke_test:
        print(SMOKE_NOTE)
    if gold_errors or ledger["mismatches"]:
        print("The gold values did not reach the ledger intact; question scores are not valid:")
        for line in gold_errors + [str(m) for m in ledger["mismatches"]]:
            print(f"- {line}")
        return 1
    if smoke_test:
        baseline = None if args.update_baseline else json.loads(BASELINE.read_text("utf-8"))
        if failures := smoke_test_failures(results, baseline):
            print(f"Smoke test failed: API errors, or counts below {BASELINE.name}:")
            for line in failures:
                print(f"- {line}")
            print("To accept lower counts: ./scripts/run-evals.sh fixture --update-baseline")
            return 1
        if args.update_baseline:
            BASELINE.write_text(json.dumps(pass_counts(results), indent=2) + "\n", "utf-8")
            print(f"Wrote {BASELINE}")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SetupError as exc:
        print(exc, file=sys.stderr)
        sys.exit(2)
