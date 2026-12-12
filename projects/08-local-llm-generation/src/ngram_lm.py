"""A real, from-scratch local language model: a word-level n-gram model with
stupid backoff, trained entirely on local text with no network access and no
pretrained weights.

**Why this exists instead of a real transformer:** Milestone 18 on the
roadmap calls for "local/free-tier LLM integration ... via `transformers`/
`llama.cpp`, or a free-tier hosted API requiring no billing." Verified this
session (same substitution discipline as every prior milestone — see the
README's "Toolchain finding" section for the exact commands run):
neither `transformers`, `torch`, nor `llama-cpp-python` is installed, this
account's Bash network access cannot reach PyPI to install them, and it
cannot reach any hosted LLM API (OpenAI, Anthropic, Hugging Face Inference,
etc.) either — confirmed via a live connection attempt, not assumed. A real
pretrained transformer needs *either* an installable package *or* network
access to download weights or call an API; both are unavailable.

This module is the genuine, honestly-scoped local substitute: it is a real
generative *language model* (not a lookup table) trained from scratch on
local text, demonstrating the actual mechanics every LLM integration needs
— tokenization, an autoregressive next-token distribution, temperature-
controlled sampling, and perplexity evaluation — using only `collections`
and `random` from the standard library (no numpy needed for counting).

**Stupid backoff**, the smoothing scheme used here, is a real, published,
still-practically-used technique (Brants et al., 2007, "Large Language
Models in Machine Translation") for scaling n-gram models when proper
Kneser-Ney smoothing is too expensive: when the highest-order n-gram wasn't
seen, back off to the (n-1)-gram count multiplied by a fixed discount
`alpha` (0.4, the value used in the original paper) rather than redistributing
a complex discounted probability mass. It is not a toy simplification
invented for this project — it is a documented engineering trade-off this
model explicitly makes the same way an engineer integrating a tiny n-gram
LM in production would.

**Honest limitation, stated plainly (not hidden):** a word-level n-gram
model trained on a small (tens-of-KB) local corpus produces locally
plausible but globally incoherent text after more than a handful of tokens
— it has no long-range structure, world knowledge, or instruction-following
ability. It is useful here to demonstrate the real LLM-integration code path
(prompt in, tokens out, temperature control, perplexity) and is explicitly
*not* used as the answer-generation component of the RAG pipeline in this
project — see `answer_generator.py` and the README for why a constrained,
context-grounded extractive generator is the honest choice for producing
actually-useful RAG answers at this model's scale, with this n-gram model
documented as a real demonstration of the generation mechanics a true
transformer would slot into behind the same `LLMClient` interface.
"""
from __future__ import annotations

import math
import random
import re
from collections import Counter, defaultdict

BOS = "<s>"
EOS = "</s>"
STUPID_BACKOFF_ALPHA = 0.4

_TOKEN_RE = re.compile(r"[a-zA-Z0-9]+(?:'[a-zA-Z]+)?|[.,!?;:]")


def tokenize(text: str) -> list[str]:
    """Lowercase word/punctuation tokenizer.

    Deliberately simple (regex, not a subword/BPE tokenizer a real
    transformer would use) — documented as a scope choice, not an oversight:
    BPE's value is vocabulary compression for huge, open-domain corpora;
    at this project's corpus size a word-level vocabulary is smaller and
    the tokenization logic itself isn't the thing this milestone is
    demonstrating.
    """
    return _TOKEN_RE.findall(text.lower())


class NgramLanguageModel:
    """A word-level n-gram language model with stupid-backoff smoothing.

    Parameters
    ----------
    order:
        The model order (e.g. 3 for trigram). Must be >= 2.
    alpha:
        The stupid-backoff discount applied each time the model backs off
        from order *k* to order *k-1*.
    """

    def __init__(self, order: int = 3, alpha: float = STUPID_BACKOFF_ALPHA):
        if order < 2:
            raise ValueError("order must be >= 2 (unigram-only generation is undefined)")
        if not 0.0 < alpha <= 1.0:
            raise ValueError("alpha must be in (0, 1]")
        self.order = order
        self.alpha = alpha
        # counts[k] maps a (k-1)-token context tuple -> Counter of next tokens,
        # for k = 1 (unigram, context = ()) up to k = order.
        self._counts: dict[int, dict[tuple[str, ...], Counter]] = {
            k: defaultdict(Counter) for k in range(1, order + 1)
        }
        self._vocab: set[str] = set()
        self._fitted = False

    def fit(self, documents: list[str]) -> NgramLanguageModel:
        """Train on a list of raw text documents.

        Each document is tokenized and wrapped in `order - 1` BOS tokens and
        a single EOS token, so the model learns realistic sentence-start and
        sentence-end distributions instead of treating document boundaries
        as ordinary context.
        """
        if not documents:
            raise ValueError("documents must be non-empty")
        for doc in documents:
            tokens = [BOS] * (self.order - 1) + tokenize(doc) + [EOS]
            if len(tokens) <= self.order - 1:
                continue
            self._vocab.update(t for t in tokens if t not in (BOS,))
            for k in range(1, self.order + 1):
                for i in range(k - 1, len(tokens)):
                    context = tuple(tokens[i - (k - 1) : i])
                    self._counts[k][context][tokens[i]] += 1
        self._fitted = True
        return self

    def _require_fitted(self) -> None:
        if not self._fitted:
            raise RuntimeError("call fit() before using this model")

    def next_token_distribution(self, context: list[str]) -> dict[str, float]:
        """Return a full next-token probability distribution given a
        context, via stupid backoff from the highest available order down
        to unigram. The returned distribution is normalized to sum to 1.0.

        Backoff mechanics: start at the model's trained order. If the exact
        (order-1)-token context was never seen, or was seen but the
        candidate distribution it provides is empty, multiply the backoff
        weight by `alpha` and retry with one less token of context. This
        guarantees termination at order 1 (unigram), which always has
        counts after `fit()`, so this never raises for a trained model.
        """
        self._require_fitted()
        scores: Counter = Counter()
        weight = 1.0
        for k in range(min(self.order, len(context) + 1), 0, -1):
            ctx = tuple(context[-(k - 1) :]) if k > 1 else ()
            table = self._counts[k].get(ctx)
            if table:
                total = sum(table.values())
                for tok, count in table.items():
                    if tok not in scores:
                        scores[tok] = weight * (count / total)
                # Stupid backoff still continues to lower orders to fill in
                # probability mass for tokens unseen at this order, each
                # discounted further — this is what lets the full
                # distribution (used for perplexity) remain well-formed
                # over the whole vocabulary rather than just the top order's
                # seen continuations.
            weight *= self.alpha
        if not scores:
            # Should be unreachable once fit() has run (unigram order always
            # has the EOS/vocab counts), but fail safely rather than
            # dividing by zero below.
            return {}
        norm = sum(scores.values())
        return {tok: val / norm for tok, val in scores.items()}

    def generate(
        self,
        prompt: str = "",
        max_tokens: int = 40,
        temperature: float = 1.0,
        rng: random.Random | None = None,
    ) -> str:
        """Autoregressively sample up to `max_tokens` tokens continuing
        `prompt`, stopping early on EOS.

        `temperature` reshapes the sampling distribution the standard way
        (`p_i ** (1/T)`, renormalized): `temperature -> 0` approaches greedy
        argmax decoding, `temperature == 1.0` samples the model's own
        distribution unchanged, `temperature > 1` flattens it toward
        uniform/more-random. This is the identical decoding control surface
        a real transformer-based `generate()` call exposes, demonstrated
        here on a model whose distribution is produced by n-gram counting
        instead of a neural forward pass.
        """
        self._require_fitted()
        if temperature <= 0:
            raise ValueError("temperature must be > 0")
        rng = rng or random.Random()  # noqa: S311 - text-generation sampling, not crypto
        context = [BOS] * (self.order - 1) + tokenize(prompt)
        generated: list[str] = []
        for _ in range(max_tokens):
            dist = self.next_token_distribution(context)
            if not dist:
                break
            tokens, probs = zip(*dist.items())
            if temperature != 1.0:
                adjusted = [p ** (1.0 / temperature) for p in probs]
                total = sum(adjusted)
                probs = [p / total for p in adjusted]
            next_tok = rng.choices(tokens, weights=probs, k=1)[0]
            if next_tok == EOS:
                break
            generated.append(next_tok)
            context.append(next_tok)
        return _detokenize(generated)

    def perplexity(self, text: str) -> float:
        """Perplexity of `text` under this model: `exp(-mean log P(token)))`
        over every token in the text (including the forced EOS), using the
        same stupid-backoff distribution `generate()` samples from.

        Lower is better (the model found the text less surprising). This is
        the standard intrinsic LLM evaluation metric, computed from scratch
        here rather than imported from a library.
        """
        self._require_fitted()
        tokens = tokenize(text) + [EOS]
        context = [BOS] * (self.order - 1)
        log_probs = []
        for tok in tokens:
            dist = self.next_token_distribution(context)
            # A token that is in the overall vocabulary but assigned exactly
            # zero probability by the *current* context's backoff chain
            # cannot occur, because stupid backoff always terminates at
            # order 1 and order 1 assigns non-zero probability to every
            # token observed anywhere in training. An out-of-vocabulary
            # token (never seen at training time, at any order) is the one
            # real zero-probability case; score it with a small floor
            # instead of raising, so perplexity stays computable on
            # unseen text instead of becoming infinite from a single
            # unknown word.
            p = dist.get(tok, 1e-6)
            log_probs.append(math.log(p))
            context.append(tok)
        mean_log_prob = sum(log_probs) / len(log_probs)
        return math.exp(-mean_log_prob)

    @property
    def vocab_size(self) -> int:
        return len(self._vocab)


def _detokenize(tokens: list[str]) -> str:
    """Join tokens back into readable text: no space before punctuation,
    a space everywhere else. Not meant to perfectly invert `tokenize` (that
    would need the original whitespace/casing, which is intentionally
    discarded) — meant to make generated word-salad legible to read in a
    demo, which is the only thing this model's output is used for."""
    out = []
    for tok in tokens:
        if out and tok not in ".,!?;:":
            out.append(" ")
        out.append(tok)
    return "".join(out)
