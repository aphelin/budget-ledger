"""Modular FastAPI routers for the Budget Ledger API."""

from ledger.routers.ask import router as ask_router
from ledger.routers.auth import router as auth_router
from ledger.routers.documents import router as documents_router
from ledger.routers.ledger_routes import router as ledger_router
from ledger.routers.subscriptions import router as subscriptions_router
from ledger.routers.system import router as system_router

ALL_ROUTERS = (
    system_router,
    auth_router,
    documents_router,
    ledger_router,
    subscriptions_router,
    ask_router,
)

__all__ = [
    "ALL_ROUTERS",
    "ask_router",
    "auth_router",
    "documents_router",
    "ledger_router",
    "subscriptions_router",
    "system_router",
]
