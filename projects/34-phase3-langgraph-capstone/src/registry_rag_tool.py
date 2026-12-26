"""Milestone 45: `RegistryDrivenRagTool` -- a RAG tool built directly from
Milestone 9's `RagPipeline.build_default()`, using a Milestone 39
registry-resolved `answer_generator` config, with Milestone 43's
indirect-injection output scan applied before the answer ever leaves the
tool.

**Why not just reuse Milestone 20's `RagQueryTool` unchanged, the way
Milestone 29's `TracedConversationalAgent` and Milestone 40's API do?**
`RagQueryTool.__init__` takes no configuration at all -- it builds
`create_app()` (Milestone 25's Flask-wrapped pipeline) with whatever
defaults that app factory hardcodes, which gives this milestone no seam to
plug a *registry-resolved* `answer_generator` version into. Milestone 39
itself never wired its registry into any live agent path either (its own
scope, stated in its README, is "register and resolve versions, tested" --
not "swap production behavior"). This tool is the piece that closes that
gap for real: `ModelVersionRegistry.get("answer_generator", version)`
returns the exact constructor config (`{"max_sentences", "min_similarity"}`)
that `RagPipeline.build_default(**config)` already accepts directly (see
Milestone 9's `pipeline.py`), so resolving a different registered version
and handing it to `build_default()` genuinely changes what answers this
tool returns -- demonstrated directly in
`tests/test_registry_rag_tool.py::test_v1_and_v2_answer_generator_versions_differ`,
not just asserted.

**Same `ToolSpec`, same `ToolResult` contract.** This tool reuses Milestone
20's own `RagQueryTool.spec` object unchanged (same name
`"query_knowledge_base"`, same parameters) so `MultiToolPlanner`'s existing
routing rule and every subtask-level consumer in Milestones 34-40 need no
changes to accept this tool as a drop-in replacement.

**Indirect-injection defense, applied once, at the one place a malicious
document can actually reach an answer.** Milestone 18's corpus is a fixed,
trusted 5-document set, but Milestone 30's own ingestion pipeline is
explicitly built to accept new documents at runtime -- the same reason
Milestone 43 built `output_scanner.py` in the first place. This tool scans
every `RagAnswer` it generates with `scan_rag_answer()` and applies
`sanitize_rag_answer()` before returning, exactly the way Milestone 43's
own `sanitizing_tool.py`/tests prove against a real malicious document
actually inserted into a real vector store -- reused unchanged here, just
invoked from a different (registry-driven) pipeline instance.
"""
from __future__ import annotations

from typing import Any

from capstone_access import (
    ANSWER_GENERATOR_COMPONENT,
    ModelVersionRegistry,
    RagPipeline,
    RagQueryTool,
    ToolArgumentError,
    ToolResult,
    build_answer_generator,
    sanitize_rag_answer,
    scan_rag_answer,
)


class RegistryDrivenRagTool:
    """Builds one real `RagPipeline` (Milestone 16's corpus, chunked,
    embedded, indexed -- the full real cold start Milestone 9's
    `RagPipeline.build_default()` always does) using an `answer_generator`
    built from whichever registry version is resolved at construction
    time. Built once and reused across calls, the same "expensive setup
    paid once" discipline every RAG-backed tool in this repo follows."""

    # Reuse Milestone 20's exact spec object: same tool name, same
    # parameters, so this is a drop-in replacement for `RagQueryTool`
    # anywhere a `tools: dict[str, Tool]` is built.
    spec = RagQueryTool.spec

    def __init__(
        self,
        registry: ModelVersionRegistry,
        *,
        answer_generator_version: str | None = None,
        db_path: str = ":memory:",
    ) -> None:
        self.registry = registry
        self.answer_generator_version = answer_generator_version
        generator = build_answer_generator(registry, answer_generator_version)
        self._pipeline = RagPipeline.build_default(
            db_path=db_path,
            max_sentences=generator.max_sentences,
            min_similarity=generator.min_similarity,
        )
        self._resolved_version = registry.resolve(
            ANSWER_GENERATOR_COMPONENT, answer_generator_version
        ).version

    @property
    def resolved_version(self) -> str:
        """The exact `answer_generator` version id this tool's pipeline was
        actually built from (resolves `None`/`"latest"` to a concrete
        version id, so a caller never has to guess what "active" meant at
        construction time)."""
        return self._resolved_version

    def call(self, arguments: dict[str, Any]) -> ToolResult:
        try:
            validated = self.spec.validate_arguments(arguments)
        except ToolArgumentError as exc:
            return ToolResult(
                tool_name=self.spec.name, arguments=arguments, ok=False, error=str(exc)
            )

        question = validated["question"]
        n_results = validated.get("n_results")

        try:
            answer = self._pipeline.ask(question, n_results=n_results)
        except Exception as exc:  # pragma: no cover - defensive; mirrors
            # Milestone 20's `RagQueryTool` own posture of never letting a
            # pipeline-internal error escape as a bare exception.
            return ToolResult(
                tool_name=self.spec.name, arguments=validated, ok=False, error=str(exc)
            )

        output = {
            "answer": answer.answer,
            "sources": answer.sources,
            "supporting_sentences": answer.supporting_sentences,
            "grounded": answer.grounded,
            "backend": answer.backend,
            "answer_generator_version": self._resolved_version,
        }

        scan = scan_rag_answer(output)
        if scan.is_flagged:
            output = sanitize_rag_answer(output, scan)
            output["answer_generator_version"] = self._resolved_version

        return ToolResult(
            tool_name=self.spec.name,
            arguments=validated,
            ok=True,
            output={**output, "_output_scan": scan.to_dict()},
        )

    def close(self) -> None:
        self._pipeline.close()


def build_registry_driven_rag_tool(
    registry: ModelVersionRegistry,
    *,
    answer_generator_version: str | None = None,
    db_path: str = ":memory:",
) -> RegistryDrivenRagTool:
    """Factory mirroring the `build_default_*` naming convention every
    agent-builder in this repo uses."""
    return RegistryDrivenRagTool(
        registry, answer_generator_version=answer_generator_version, db_path=db_path
    )
