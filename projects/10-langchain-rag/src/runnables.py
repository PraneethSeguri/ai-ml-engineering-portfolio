"""Milestone 21: a real, from-scratch reimplementation of LangChain's core
"Runnable" protocol and LCEL (LangChain Expression Language) pipe-composition
syntax -- the actual public API shape `langchain_core.runnables` exposes,
not an invented simplification.

**Toolchain finding, documented honestly (same discipline as every prior
substitution in this program):**

    $ python3 -c "import langchain"       -> ModuleNotFoundError
    $ python3 -c "import langchain_core"  -> ModuleNotFoundError
    $ pip install langchain               -> ERROR: pypi.org cannot be
                                              resolved (no network access,
                                              same root cause as every prior
                                              milestone's substitution:
                                              Milestones 3, 5, 8-11, 13-14,
                                              16-18)

Real LangChain's own core abstraction -- the thing every chain, every
`invoke()` call, and the `|` pipe syntax are built on -- is the `Runnable`
interface: anything with `.invoke(input) -> output`, composable with the
`|` operator into a `RunnableSequence`, with `RunnableParallel` (a plain
`dict` of Runnables, run against the same input and merged into one output
dict) and `RunnablePassthrough` (returns its input unchanged) as the two
other building blocks nearly every real LCEL chain uses. This module
reimplements exactly that shape -- the same method names
(`invoke`, `batch`), the same operator overload (`__or__`/`__ror__` for
`|`), and the same automatic-dict-to-RunnableParallel coercion real LCEL
performs when you write `{"context": ..., "question": ...} | prompt` --
rather than inventing a differently-named pipeline API and calling it
"LangChain-flavored."

Why this matters for *this* milestone specifically (unlike, say, Milestone
17's Chroma-shaped store, which only had to match one library's API): the
whole point of Milestone 21 is to compare LCEL's *declarative* composition
style against Milestone 19's hand-rolled *imperative* `RagPipeline.ask()`
method. That comparison is only honest if the chain in this project is
actually built by piping real `Runnable` objects together with `|`, the way
a real LangChain user writes `retriever | prompt | llm | StrOutputParser()`,
not by wrapping the old imperative pipeline in LangChain-sounding class
names.
"""
from __future__ import annotations

import abc
from collections.abc import Callable
from typing import Any, Generic, TypeVar

Input = TypeVar("Input")
Output = TypeVar("Output")


class Runnable(Generic[Input, Output], abc.ABC):  # noqa: UP046 -- matches
    # real `langchain_core.runnables.Runnable`'s actual base-class
    # declaration verbatim (it also subclasses `Generic[Input, Output]`
    # rather than using PEP 695 type-parameter syntax, for Python
    # version-compatibility reasons of its own); kept here for API-shape
    # fidelity rather than "modernized" away from what the real library does.
    """The one interface every composable unit in this module implements --
    the real `langchain_core.runnables.Runnable` shape, trimmed to the
    subset this project actually exercises (`invoke`, `batch`, and the `|`
    pipe operator). A deliberately *small* real subset, not a full
    reimplementation of LCEL's much larger surface (streaming, async,
    config propagation, `RunnableBinding`, etc.) -- documented in the
    project README as an explicit scope boundary, the same way Milestone
    19's API deliberately left rate limiting to Milestone 25 rather than
    silently shipping a thinner version of something it implied it built in
    full.
    """

    @abc.abstractmethod
    def invoke(self, input: Input) -> Output:  # noqa: A002 -- matches the
        # real LangChain Runnable.invoke(input) signature exactly, dropped
        # in-param is intentional, not accidental shadowing of a builtin.
        raise NotImplementedError

    def batch(self, inputs: list[Input]) -> list[Output]:
        """Real LangChain's default `batch()` -- call `invoke()` once per
        input and collect the results. (Real LangChain can run these
        concurrently; this from-scratch version is sequential, documented
        as a real, named scope boundary in the README, not hidden.)"""
        return [self.invoke(item) for item in inputs]

    def __or__(self, other: Runnable[Output, Any] | Callable[[Output], Any]) -> RunnableSequence:
        """`self | other` -- the real LCEL pipe operator. `other` may be
        another `Runnable`, a plain function (auto-wrapped in
        `RunnableLambda`, matching real LangChain's own coercion rule), or a
        plain `dict` (auto-wrapped in `RunnableParallel`, also matching real
        LangChain)."""
        return RunnableSequence([self, _coerce(other)])

    def __ror__(self, other: Callable[[Any], Input] | dict) -> RunnableSequence:
        """`other | self` when `other` is a plain function or dict, so a
        chain can legally *start* with one (e.g.
        `{"context": retriever, "question": RunnablePassthrough()} | prompt`
        -- the dict on the left has no `__or__` of its own, so Python falls
        back to this `__ror__` on the right-hand `Runnable`)."""
        return RunnableSequence([_coerce(other), self])


def _coerce(value: Any) -> Runnable:
    """Matches real LangChain's own implicit coercion rules for the right-
    hand side of `|`: a `Runnable` passes through unchanged, a plain
    callable becomes a `RunnableLambda`, and a plain `dict` of
    Runnable-or-callable values becomes a `RunnableParallel`."""
    if isinstance(value, Runnable):
        return value
    if isinstance(value, dict):
        return RunnableParallel(value)
    if callable(value):
        return RunnableLambda(value)
    raise TypeError(
        f"Cannot compose {value!r} into a Runnable chain: expected a Runnable, "
        "a plain dict of Runnables, or a callable."
    )


class RunnableSequence(Runnable[Any, Any]):
    """The real `RunnableSequence`: a flat list of steps, each step's output
    fed as the next step's input. `|` on an existing `RunnableSequence`
    appends a flattened step rather than nesting another sequence inside
    it -- matching real LCEL's own flattening behavior, which is what keeps
    a long `a | b | c | d` chain's `.invoke()` a single flat loop instead of
    a chain of nested wrapper calls."""

    def __init__(self, steps: list[Runnable]) -> None:
        if len(steps) < 2:
            raise ValueError("RunnableSequence needs at least 2 steps")
        self.steps = steps

    def invoke(self, input: Any) -> Any:  # noqa: A002
        value = input
        for step in self.steps:
            value = step.invoke(value)
        return value

    def __or__(self, other: Runnable | Callable | dict) -> RunnableSequence:
        return RunnableSequence([*self.steps, _coerce(other)])

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"RunnableSequence({' | '.join(type(s).__name__ for s in self.steps)})"


class RunnableLambda(Runnable[Any, Any]):
    """Wraps a plain Python function as a `Runnable` -- real LangChain's
    `RunnableLambda`, used throughout real LCEL chains for small glue steps
    (e.g. `RunnableLambda(format_docs)`) that don't deserve their own named
    class."""

    def __init__(self, fn: Callable[[Any], Any]) -> None:
        self.fn = fn

    def invoke(self, input: Any) -> Any:  # noqa: A002
        return self.fn(input)

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        name = getattr(self.fn, "__name__", repr(self.fn))
        return f"RunnableLambda({name})"


class RunnablePassthrough(Runnable[Any, Any]):
    """Returns its input unchanged -- real LangChain's `RunnablePassthrough`,
    used when one branch of a `RunnableParallel` needs the original input
    carried through untouched (e.g. the user's raw question, alongside a
    `retriever` branch that transforms the same input into context)."""

    def invoke(self, input: Any) -> Any:  # noqa: A002
        return input

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return "RunnablePassthrough()"


class RunnableParallel(Runnable[Any, dict]):
    """Real LangChain's `RunnableParallel`: a mapping of named branches, each
    a `Runnable`, all invoked against the *same* input, with the results
    merged into one output dict keyed by branch name. This is what a plain
    `{"context": retriever | format_docs, "question": RunnablePassthrough()}`
    literally becomes once `_coerce()` wraps it -- the exact mechanism real
    LCEL uses to fan a single chain input out into a prompt template's
    multiple named variables."""

    def __init__(self, branches: dict[str, Runnable | Callable]) -> None:
        self.branches = {name: _coerce(step) for name, step in branches.items()}

    def invoke(self, input: Any) -> dict:  # noqa: A002
        return {name: branch.invoke(input) for name, branch in self.branches.items()}

    def __repr__(self) -> str:  # pragma: no cover - cosmetic
        return f"RunnableParallel({list(self.branches)})"


__all__ = [
    "Runnable",
    "RunnableLambda",
    "RunnableParallel",
    "RunnablePassthrough",
    "RunnableSequence",
]
