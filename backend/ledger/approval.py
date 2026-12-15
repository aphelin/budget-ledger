"""Checkpointed human review for imported documents."""

from typing import TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from ledger.schemas import DraftValues


class ApprovalConflict(ValueError):
    """The stored approval disagrees with a retry."""


class ReviewState(TypedDict, total=False):
    document_id: str
    draft: dict
    review: dict


def ask_for_review(state: ReviewState) -> ReviewState:
    review = interrupt({"document_id": state["document_id"], "draft": state["draft"]})
    return {"review": review}


class ApprovalFlow:
    def __init__(self, checkpointer):
        self.checkpointer = checkpointer
        workflow = StateGraph(ReviewState)
        workflow.add_node("review_invoice", ask_for_review)
        workflow.add_edge(START, "review_invoice")
        workflow.add_edge("review_invoice", END)
        self.graph = workflow.compile(checkpointer=checkpointer)

    @staticmethod
    def config(document_id: UUID) -> dict:
        return {"configurable": {"thread_id": str(document_id)}}

    def reset(self, document_id: UUID) -> None:
        delete_thread = getattr(self.checkpointer, "delete_thread", None)
        if callable(delete_thread):
            delete_thread(str(document_id))

    def start(self, document_id: UUID, draft: DraftValues) -> None:
        result = self.graph.invoke(
            {"document_id": str(document_id), "draft": draft.model_dump(mode="json")},
            self.config(document_id),
        )
        if not result.get("__interrupt__"):
            raise RuntimeError("Approval did not pause.")

    def restart(self, document_id: UUID, draft: DraftValues) -> None:
        self.reset(document_id)
        self.start(document_id, draft)

    def ensure_pending(self, document_id: UUID, draft: DraftValues) -> None:
        state = self.graph.get_state(self.config(document_id))
        if state.values.get("review") is not None or not state.next:
            self.restart(document_id, draft)

    def resume(self, document_id: UUID, decision: str, draft: DraftValues | None) -> None:
        config = self.config(document_id)
        expected = {
            "decision": decision,
            "draft": draft.model_dump(mode="json") if draft else None,
        }
        state = self.graph.get_state(config)
        recorded = state.values.get("review")
        if recorded is not None:
            if recorded == expected:
                return
            raise ApprovalConflict("A different review decision has already been recorded.")
        if not state.next:
            raise ApprovalConflict("This document has no pending approval.")
        result = self.graph.invoke(Command(resume=expected), config)
        if result.get("review") != expected:
            raise RuntimeError("Approval did not finish.")
