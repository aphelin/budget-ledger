"""Test doubles that implement the real contracts: a connection pool and a language model."""

from contextlib import nullcontext
from types import SimpleNamespace

from ledger.auth import DEMO_USER_ID
from ledger.providers import LLMProvider, ModelError

USER_ID = DEMO_USER_ID


def empty_pool(*, counterparties: tuple[str, ...] = ()) -> SimpleNamespace:
    """A connection pool over a ledger with no rows. ``counterparties`` answers the vendor
    lookup, so vendor questions can be resolved while the summaries themselves are mocked."""
    rows = [{"counterparty": name} for name in counterparties]

    def execute(sql, params=None):
        found = rows if "DISTINCT counterparty" in sql else []
        return SimpleNamespace(fetchall=lambda: found, fetchone=lambda: found[0] if found else None)

    return SimpleNamespace(connection=lambda: nullcontext(SimpleNamespace(execute=execute)))


class ScriptedLLM(LLMProvider):
    """A language model that calls no tools and has no structured reply; tests override the
    methods their scenario needs."""

    name = "scripted"
    label = "Scripted model"

    def choose_tools(
        self, question, month, tools, *, history=None, period_label=None, categories=None
    ):
        return []

    def structured(self, schema, system, text):
        raise ModelError("The scripted model has no structured reply for this test.")
