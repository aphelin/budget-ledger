"""Expose the local ledger's read-only summary over MCP stdio."""

import os
from datetime import date
from typing import Annotated

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations
from pydantic import Field

from ledger.schemas import Overview

mcp = FastMCP("Budget Ledger")


@mcp.tool(
    annotations=ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True)
)
def summarize_ledger(
    month: Annotated[
        str | None, Field(description="Month in YYYY-MM format. Defaults to this month.")
    ] = None,
) -> Overview:
    """Return approved income, expenses, and open balances for a month."""
    month = month if month is not None else date.today().strftime("%Y-%m")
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
            params={"month": month, "materialize": "false"},
            headers=headers,
            timeout=15,
        )
        response.raise_for_status()
        return Overview.model_validate(response.json())
    except httpx.HTTPStatusError as error:
        if error.response.status_code == 401:
            raise RuntimeError(
                "Authentication required. Set LEDGER_SESSION_COOKIE to a valid bl_session token."
            ) from None
        if error.response.status_code == 422:
            raise ValueError("Use a valid month in YYYY-MM format.") from None
        raise RuntimeError("The local Budget Ledger API could not return a summary.") from None
    except (httpx.HTTPError, ValueError):
        raise RuntimeError("The local Budget Ledger API could not return a summary.") from None


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
