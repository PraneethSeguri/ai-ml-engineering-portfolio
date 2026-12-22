"""Milestone 37: `ConversationalAgent` -- wraps Milestone 36's unchanged
`PlanningAgent` with `ConversationMemory` so a multi-turn conversation can
refer back to "that"/"it" across turns, with an explicit, tested `reset()`.

**Deliberately a thin layer, same discipline as Milestone 36 over Milestone
34.** This class does not re-implement routing, tool execution, retries, or
decomposition -- it does exactly one new thing per turn: decide what
message to actually hand to the unchanged `PlanningAgent.run()`, then read
back enough of the result to update memory for the *next* turn. Every
single-step/multi-step/tool-routing/error-recovery behavior Milestones
31-36 already built and tested keeps working completely unchanged -- a
message with no "that"/"it" reference is handed to `PlanningAgent.run()`
byte-for-byte unmodified.
"""
from __future__ import annotations

import re

from conversation_memory import ConversationMemory, ConversationTurn
from memory_access import MultiToolPlanner, PlanningAgent
from reference_resolution import (
    looks_like_numeric_followup,
    looks_like_topic_followup,
    resolve_numeric_reference,
    resolve_topic_reference,
)

NO_PRIOR_NUMERIC_RESULT_REPLY = (
    "I don't have a previous calculation result in this conversation to "
    "refer to -- ask me a full expression instead (e.g. '5 + 3'), or ask "
    "a calculation once before referring back to 'that' or 'it'."
)
NO_PRIOR_TOPIC_REPLY = (
    "We haven't discussed a knowledge-base topic yet in this conversation "
    "-- ask your question directly, and I can expand on it afterwards."
)

# Milestone 34's `recovery_graph.render_node` always renders a successful
# calculator reply as exactly ``f"{expression} = {value}"`` (see that
# module's own `render_node`) -- this is the stable textual contract this
# module reads the numeric result back out of, rather than reaching past
# `SubtaskResult` into a raw, unexposed `ToolResult`.
_CALCULATOR_REPLY_RESULT_RE = re.compile(r"=\s*(-?\d+(?:\.\d+)?)\s*$")


def _extract_numeric_result(tool_name: str | None, ok: bool, reply: str) -> float | None:
    if tool_name != MultiToolPlanner.CALCULATE_TOOL_NAME or not ok:
        return None
    match = _CALCULATOR_REPLY_RESULT_RE.search(reply)
    if match is None:
        return None
    return float(match.group(1))


def _extract_topic_question(tool_name: str | None, ok: bool, subtask: str) -> str | None:
    if tool_name != MultiToolPlanner.RAG_TOOL_NAME or not ok:
        return None
    return subtask


class ConversationalAgent:
    """A multi-turn conversational wrapper around `PlanningAgent`. Call
    `send()` once per user turn; call `reset()` to start a brand-new
    conversation with zero carried-over context."""

    def __init__(self, planning_agent: PlanningAgent | None = None) -> None:
        self._planning_agent = planning_agent if planning_agent is not None else PlanningAgent()
        self._memory = ConversationMemory()

    @property
    def memory(self) -> ConversationMemory:
        return self._memory

    def reset(self) -> None:
        """Start a brand-new conversation: clears all carried-over context.
        A message that previously resolved against memory (e.g. "multiply
        that by 2") is, after `reset()`, treated exactly as it would be on
        the very first turn of a fresh conversation -- see
        `tests/test_conversational_agent.py::TestReset`."""
        self._memory.reset()

    def send(self, message: str) -> ConversationTurn:
        """Resolve any "that"/"it" reference in `message` against current
        memory, run the (possibly rewritten) message through the unchanged
        `PlanningAgent`, update memory from the outcome, and return the
        full `ConversationTurn`."""
        missing_context_reply = self._missing_context_reply(message)
        if missing_context_reply is not None:
            return self._memory.record_turn(
                user_message=message,
                resolved_message=message,
                final_reply=missing_context_reply,
                tool_name=None,
                numeric_result=None,
                topic_question=None,
            )

        resolved = self._resolve(message)
        result = self._planning_agent.run(resolved)
        last = result.subtask_results[-1] if result.subtask_results else None
        tool_name = last.tool_name if last is not None else None
        ok = last.ok if last is not None else False
        subtask_text = last.subtask if last is not None else resolved

        return self._memory.record_turn(
            user_message=message,
            resolved_message=resolved,
            final_reply=result.final_reply,
            tool_name=tool_name,
            numeric_result=_extract_numeric_result(tool_name, ok, last.reply if last else ""),
            topic_question=_extract_topic_question(tool_name, ok, subtask_text),
        )

    def _missing_context_reply(self, message: str) -> str | None:
        """A reference the user plausibly intended (it uses the right cue
        words) but that this conversation has no memory to resolve against
        yet -- answered directly, without ever reaching the planner, since
        handing an unresolved "multiply that by 2" to the planner would
        just produce a confusing "I don't understand" reply instead of
        telling the user *why*."""
        if (
            self._memory.last_numeric_result is None
            and looks_like_numeric_followup(message)
            and resolve_numeric_reference(message, 0.0) is not None
        ):
            return NO_PRIOR_NUMERIC_RESULT_REPLY
        if (
            self._memory.last_topic_question is None
            and looks_like_topic_followup(message)
        ):
            return NO_PRIOR_TOPIC_REPLY
        return None

    def _resolve(self, message: str) -> str:
        numeric = resolve_numeric_reference(message, self._memory.last_numeric_result)
        if numeric is not None:
            return numeric
        topic = resolve_topic_reference(message, self._memory.last_topic_question)
        if topic is not None:
            return topic
        return message
