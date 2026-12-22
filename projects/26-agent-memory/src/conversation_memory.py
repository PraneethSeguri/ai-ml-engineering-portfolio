"""Milestone 37: `ConversationMemory` -- the short-term conversational state
a multi-turn agent needs to resolve a follow-up message that refers back to
something from earlier in the *same* conversation ("multiply **that** by
2", "tell me more about **it**"), without needing any external database or
persistence layer.

**Scope, stated up front (same honesty discipline as every prior
milestone):** this is deliberately *short-term*, in-process, per-
conversation memory -- exactly what the roadmap entry asks for ("short-term
conversational state across turns"). It lives only as long as one
`ConversationalAgent`/`ConversationMemory` object does; it is not a
persistent user-profile store, it does not survive a process restart, and
it is not shared across conversations. `reset()` is the explicit, tested
operation that starts a brand-new conversation with zero carried-over
state -- as real as walking away and coming back having forgotten
everything that was said.

What this object actually remembers, and why those two things specifically:
- `last_numeric_result`: the numeric value of the most recent **successful**
  `calculate` tool call, so "multiply that by 2" has a "that" to resolve
  against (Milestone 32's `CalculatorTool`).
- `last_topic_question`: the exact question text of the most recent
  **successful** `query_knowledge_base` tool call, so "tell me more about
  that" has something concrete to re-ask (Milestone 20's `RagQueryTool`).

Both fields persist across turns **until overwritten by a new successful
result of that same kind, or cleared by `reset()`** -- a turn that doesn't
produce a new calculator result (e.g. a knowledge-base question, or small
talk) does *not* silently wipe out an earlier numeric result, because a
real user might reasonably ask "what is overfitting?" and *then* still say
"what was that times 2 again?" two turns later. This is a deliberate design
choice, tested explicitly in `tests/test_conversation_memory.py`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class ConversationTurn:
    """One full turn of a conversation: what the user actually typed, what
    message was actually handed to the planner (after any reference
    resolution), what came back, and what (if anything) this turn
    contributes to memory going forward."""

    turn_index: int
    user_message: str
    resolved_message: str
    final_reply: str
    tool_name: str | None
    numeric_result: float | None
    topic_question: str | None

    @property
    def was_reference_resolved(self) -> bool:
        """True iff this turn's message was rewritten before being handed
        to the planner (i.e. `user_message` contained a "that"/"it"
        reference this project's `reference_resolution` module actually
        resolved against prior memory)."""
        return self.resolved_message != self.user_message

    def to_dict(self) -> dict[str, Any]:
        return {
            "turn_index": self.turn_index,
            "user_message": self.user_message,
            "resolved_message": self.resolved_message,
            "final_reply": self.final_reply,
            "tool_name": self.tool_name,
            "numeric_result": self.numeric_result,
            "topic_question": self.topic_question,
            "was_reference_resolved": self.was_reference_resolved,
        }


class ConversationMemory:
    """Mutable, in-process, per-conversation short-term state. Built once
    per conversation by a `ConversationalAgent` and updated after every
    turn via `record_turn()`; `reset()` is the only way to clear it."""

    def __init__(self) -> None:
        self._turns: list[ConversationTurn] = []
        self._last_numeric_result: float | None = None
        self._last_topic_question: str | None = None

    @property
    def turns(self) -> tuple[ConversationTurn, ...]:
        return tuple(self._turns)

    @property
    def last_numeric_result(self) -> float | None:
        return self._last_numeric_result

    @property
    def last_topic_question(self) -> str | None:
        return self._last_topic_question

    def reset(self) -> None:
        """Start a brand-new conversation: clears turn history and both
        pieces of carried-over context. After this call,
        `last_numeric_result` and `last_topic_question` are both `None`
        again, exactly as they were for a freshly constructed
        `ConversationMemory` -- this is what Milestone 37's "tested for
        correct ... reset" requirement verifies."""
        self._turns.clear()
        self._last_numeric_result = None
        self._last_topic_question = None

    def record_turn(
        self,
        *,
        user_message: str,
        resolved_message: str,
        final_reply: str,
        tool_name: str | None,
        numeric_result: float | None,
        topic_question: str | None,
    ) -> ConversationTurn:
        turn = ConversationTurn(
            turn_index=len(self._turns),
            user_message=user_message,
            resolved_message=resolved_message,
            final_reply=final_reply,
            tool_name=tool_name,
            numeric_result=numeric_result,
            topic_question=topic_question,
        )
        self._turns.append(turn)
        # Only overwrite each piece of state when this turn actually
        # produced a new one of that kind -- see the module docstring for
        # why a turn of the "other" kind (or a failed/no-tool turn) must
        # not silently clear context a later turn might still need.
        if numeric_result is not None:
            self._last_numeric_result = numeric_result
        if topic_question is not None:
            self._last_topic_question = topic_question
        return turn
