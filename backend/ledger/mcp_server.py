"""Expose the local ledger's read-only summary over MCP stdio."""

import argparse
import os
from typing import Annotated

import httpx
import psycopg
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from psycopg.rows import dict_row
from pydantic import Field

from ledger import auth
from ledger.config import Settings
from ledger.schemas import Overview

mcp = FastMCP("Budget Ledger")
_MINT_COMMAND = "python -m ledger.mcp_server mint-token --email <your-email>"


@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
)
def summarize_ledger(
    month: Annotated[
        str | None, Field(description="Month in YYYY-MM format. Defaults to this month.")
    ] = None,
) -> Overview:
    """Return approved income, expenses, and open balances for a month."""
    # Without a month the API picks the current one in the ledger's timezone.
    params = {"materialize": "false"} if month is None else {"month": month, "materialize": "false"}
    api_url = os.getenv("BUDGET_LEDGER_API_URL", "http://127.0.0.1:8765").rstrip("/")
    session_cookie = os.getenv("LEDGER_SESSION_COOKIE", "").strip()
    headers: dict[str, str] = {}
    if session_cookie:
        cookie_value = (
            session_cookie
            if session_cookie.startswith("bl_session=")
            else f"bl_session={session_cookie}"
        )
        headers["Cookie"] = cookie_value
    try:
        response = httpx.get(
            f"{api_url}/api/overview",
            params=params,
            headers=headers,
            timeout=15,
        )
        response.raise_for_status()
        return Overview.model_validate(response.json())
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 401:
            raise RuntimeError(
                "Authentication required. Set LEDGER_SESSION_COOKIE to a read-only token from "
                f"`{_MINT_COMMAND}`."
            ) from None
        if error.response.status_code == 422:
            raise ValueError("Use a valid month in YYYY-MM format.") from None
        raise RuntimeError("The local Budget Ledger API could not return a summary.") from None
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("The local Budget Ledger API could not return a summary.") from None


def mint_read_only_token(email: str, *, days: int, settings: Settings | None = None) -> str:
    """Store a read-only session for the account and return its token."""
    config = settings or Settings()
    with psycopg.connect(config.database_url, row_factory=dict_row) as connection:
        user = connection.execute(
            "SELECT id FROM users WHERE lower(email) = %s", (email.strip().lower(),)
        ).fetchone()
        if user is None:
            raise LookupError(f"No account uses {email}.")
        return auth.create_read_only_token(connection, user["id"], days=days)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m ledger.mcp_server",
        description="Run the read-only MCP server over stdio, or mint a token for it.",
    )
    commands = parser.add_subparsers(dest="command")
    mint = commands.add_parser(
        "mint-token", help="Print a read-only token to use as LEDGER_SESSION_COOKIE."
    )
    mint.add_argument("--email", required=True, help="Email of the account to read.")
    mint.add_argument(
        "--days", type=int, default=auth.SESSION_TTL_DAYS, help="Days until the token expires."
    )
    args = parser.parse_args(argv)
    if args.command != "mint-token":
        mcp.run(transport="stdio")
        return
    if not 1 <= args.days <= 365:
        parser.error("--days must be between 1 and 365.")
    try:
        print(mint_read_only_token(args.email, days=args.days))
    except LookupError as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
