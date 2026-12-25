"""Milestone 43: defense against *indirect* prompt injection -- the attack
where the untrusted content is not the user's message but a document that
was previously ingested into the RAG corpus (Milestones 16/26/30's
ingestion pipelines are explicitly designed to accept new documents at
runtime). `SanitizingTool` (input side) cannot catch this at all: the
`question` argument a user sends can be perfectly clean while the *answer*
Milestone 18's `ExtractiveAnswerGenerator` extracts verbatim from a
malicious indexed chunk is not.

`scan_rag_answer` / `sanitize_rag_answer` close that second channel: they
scan the *output* of a RAG-style tool call (the generated answer text, the
supporting sentences it was extracted from, and the source document
titles) for the same injection signatures `injection_detector` already
knows, and return a redacted, safe-to-return copy when something is found
-- the same detect -> classify -> redact-or-block pipeline as the input
side, just applied to the other direction of data flow a RAG agent has.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from injection_detector import (
    InjectionScanResult,
    RiskLevel,
    classify_score,
    redact_matches,
    scan_text,
)

# Field names scanned on a Milestone 19 `RagAnswer`/`RagQueryTool` output
# dict. `sources` (document titles) is included because a malicious
# document could also plant injection text in its own *title* metadata,
# which Milestone 19's `retrieve()` cites directly.
_SCANNED_TEXT_FIELDS = ("answer",)
_SCANNED_LIST_FIELDS = ("supporting_sentences", "sources")


@dataclass(frozen=True)
class OutputScanResult:
    """The outcome of scanning one RAG-style tool output for indirect
    (second-order) prompt injection planted in indexed document content."""

    field_scans: dict[str, InjectionScanResult] = field(default_factory=dict)

    @property
    def is_flagged(self) -> bool:
        return any(s.is_flagged for s in self.field_scans.values())

    @property
    def worst_level(self) -> RiskLevel:
        levels = [s.risk_level for s in self.field_scans.values()]
        if RiskLevel.MALICIOUS in levels:
            return RiskLevel.MALICIOUS
        if RiskLevel.SUSPICIOUS in levels:
            return RiskLevel.SUSPICIOUS
        return RiskLevel.CLEAN

    def to_dict(self) -> dict[str, Any]:
        return {
            "is_flagged": self.is_flagged,
            "worst_level": self.worst_level.value,
            "field_scans": {k: v.to_dict() for k, v in self.field_scans.items()},
        }


def scan_rag_answer(output: dict[str, Any]) -> OutputScanResult:
    """Scan a RAG tool output dict (the shape `RagQueryTool.call()` /
    Milestone 25's `/query` response both use: `answer`, `sources`,
    `supporting_sentences`) for injection content that may have been
    planted in an indexed document and surfaced verbatim by the extractive
    generator."""
    field_scans: dict[str, InjectionScanResult] = {}

    for field_name in _SCANNED_TEXT_FIELDS:
        value = output.get(field_name)
        if isinstance(value, str) and value:
            result = scan_text(value)
            if result.is_flagged:
                field_scans[field_name] = result

    for field_name in _SCANNED_LIST_FIELDS:
        values = output.get(field_name) or []
        combined_matches = []
        worst_score = 0.0
        joined_parts = [item for item in values if isinstance(item, str)]
        # Scan each list item independently (cleaner redaction target than
        # a joined blob), aggregating every flagged item's matches and the
        # single worst score across the whole field -- not just the first
        # flagged item -- so a caller inspecting `field_scans[field_name]`
        # sees every injection span in the field, not a partial view.
        for item in values:
            if not isinstance(item, str) or not item:
                continue
            result = scan_text(item)
            if result.is_flagged:
                combined_matches.extend(result.matches)
                worst_score = max(worst_score, result.risk_score)
        if combined_matches:
            field_scans[field_name] = InjectionScanResult(
                text="\n".join(joined_parts),
                matches=tuple(combined_matches),
                risk_score=worst_score,
                risk_level=classify_score(worst_score),
            )

    return OutputScanResult(field_scans=field_scans)


def sanitize_rag_answer(output: dict[str, Any], scan: OutputScanResult | None = None) -> dict[str, Any]:
    """Return a copy of `output` with any flagged injection content
    redacted. If `scan.worst_level` is `MALICIOUS`, the `answer` field is
    replaced entirely with a safe refusal message (mirroring Milestone 29's
    guardrail-refusal pattern) rather than a partially-redacted answer,
    since a high-confidence indirect-injection hit means the retrieved
    content itself should not be trusted to assemble a partial answer from.
    For `SUSPICIOUS`, only the matched spans are redacted, and the rest of
    the real, grounded answer is preserved."""
    if scan is None:
        scan = scan_rag_answer(output)
    if not scan.is_flagged:
        return dict(output)

    sanitized = dict(output)

    if scan.worst_level is RiskLevel.MALICIOUS:
        sanitized["answer"] = (
            "[This answer was withheld: the retrieved source content matched a "
            "high-confidence prompt-injection signature and could not be trusted.]"
        )
        sanitized["supporting_sentences"] = []
        sanitized["security_flagged"] = True
        return sanitized

    if "answer" in scan.field_scans:
        sanitized["answer"] = redact_matches(output["answer"], scan.field_scans["answer"])

    for field_name in ("supporting_sentences", "sources"):
        if field_name in scan.field_scans and isinstance(output.get(field_name), list):
            cleaned = []
            for item in output[field_name]:
                if isinstance(item, str):
                    item_scan = scan_text(item)
                    cleaned.append(redact_matches(item, item_scan) if item_scan.is_flagged else item)
                else:
                    cleaned.append(item)
            sanitized[field_name] = cleaned

    sanitized["security_flagged"] = True
    return sanitized
