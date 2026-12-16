"""Checkpointed human review for imported documents."""

from __future__ import annotations

from typing import Any, TypedDict
from uuid import UUID

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg import Connection

from ledger.errors import Conflict
from ledger.schemas import ConfirmedEntry, DraftValues

ALREADY_REVIEWED = "This document has already been reviewed."


class ApprovalConflict(Conflict):
    """The submitted review disagrees with the decision already recorded."""


class ReviewState(TypedDict, total=False):
    document_id: str
    draft: dict
    review: dict


def ask_for_review(state: ReviewState) -> ReviewState:
    review = interrupt({"document_id": state["document_id"], "draft": state["draft"]})
    return {"review": review}


def _review(decision: str, draft: ConfirmedEntry | None) -> dict:
    return {"decision": decision, "draft": draft.model_dump(mode="json") if draft else None}


_WORKFLOW = StateGraph(ReviewState)
_WORKFLOW.add_node("review_invoice", ask_for_review)
_WORKFLOW.add_edge(START, "review_invoice")
_WORKFLOW.add_edge("review_invoice", END)


class ApprovalFlow:
    """One LangGraph thread per document, paused at the review interrupt until a decision.

    Writers bind the flow to their ledger transaction with ``in_transaction``, so a checkpoint
    commits or rolls back together with the ledger change it records, and a recorded decision
    is always one the ledger applied.
    """

    def __init__(self, checkpointer: BaseCheckpointSaver) -> None:
        self.checkpointer = checkpointer
        self.graph = _WORKFLOW.compile(checkpointer=checkpointer)

    def in_transaction(self, connection: Connection[Any]) -> ApprovalFlow:
        """Return a flow whose checkpoint reads and writes run in ``connection``'s transaction."""
        if isinstance(self.checkpointer, PostgresSaver):
            return ApprovalFlow(PostgresSaver(connection, serde=self.checkpointer.serde))
        return self

    @staticmethod
    def config(document_id: UUID) -> dict:
        return {"configurable": {"thread_id": str(document_id)}}

    def reset(self, document_id: UUID) -> None:
        self.checkpointer.delete_thread(str(document_id))

    def start(self, document_id: UUID, draft: DraftValues | ConfirmedEntry) -> None:
        result = self.graph.invoke(
            {"document_id": str(document_id), "draft": draft.model_dump(mode="json")},
            self.config(document_id),
            durability="sync",
        )
        if not result.get("__interrupt__"):
            raise RuntimeError("Approval did not pause.")

    def restart(self, document_id: UUID, draft: DraftValues) -> None:
        self.reset(document_id)
        self.start(document_id, draft)

    def reopen(self, document_id: UUID, draft: DraftValues) -> bool:
        """Make the thread of a document the ledger holds as pending wait for a review again.

        This repairs state from releases that checkpointed outside the ledger transaction,
        which could leave a pending document with no thread, or with a decision whose ledger
        write rolled back. Returns True when the thread was restarted.
        """
        state = self.graph.get_state(self.config(document_id))
        if state.next and state.values.get("review") is None:
            return False
        self.restart(document_id, draft)
        return True

    def resume(
        self,
        document_id: UUID,
        decision: str,
        draft: ConfirmedEntry | None,
        *,
        pending_draft: DraftValues | None = None,
    ) -> bool:
        """Record a review decision, or recognise a retry of the recorded one.

        Returns True when the decision was recorded now and False when this exact decision was
        already recorded. Raises ApprovalConflict for any other decision, and for a document
        whose thread is not waiting for a review. Pass ``pending_draft`` for a document the
        ledger holds as pending: if it has no thread at all, such as a document inserted
        directly into the database, one is started with that draft first.
        """
        config = self.config(document_id)
        expected = _review(decision, draft)
        state = self.graph.get_state(config)
        if pending_draft is not None and not state.values and not state.next:
            self.start(document_id, pending_draft)
            state = self.graph.get_state(config)
        recorded = state.values.get("review")
        if recorded is not None:
            if recorded == expected:
                return False
            raise ApprovalConflict(ALREADY_REVIEWED)
        if not state.next:
            raise ApprovalConflict(ALREADY_REVIEWED)
        result = self.graph.invoke(Command(resume=expected), config, durability="sync")
        if result.get("review") != expected:
            raise RuntimeError("Approval did not finish.")
        return True
