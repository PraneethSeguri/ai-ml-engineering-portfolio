# References

Links, papers, docs, and notes worth keeping, added as they come up during the daily
work.

## 2026-12-04 — Project 01 (classical ML pipeline)

- [Breast Cancer Wisconsin (Diagnostic) dataset — scikit-learn docs](https://scikit-learn.org/stable/datasets/toy_dataset.html#breast-cancer-wisconsin-diagnostic-dataset) —
  the dataset used; ships built into scikit-learn (`sklearn.datasets.load_breast_cancer`),
  so it's genuinely free/local with no download or API key.
- [scikit-learn `train_test_split` — stratify parameter](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.train_test_split.html) —
  used to keep class balance consistent across train/val/test splits.
- [scikit-learn `StandardScaler`](https://scikit-learn.org/stable/modules/generated/sklearn.preprocessing.StandardScaler.html) —
  why you must `fit` only on training data (data leakage otherwise); this project has a
  dedicated test (`test_scaler_does_not_leak_test_statistics`) proving it.
- [ROC-AUC vs. accuracy for imbalanced-ish classification](https://scikit-learn.org/stable/modules/model_evaluation.html#roc-metrics) —
  why the pipeline picks the "best" model by ROC-AUC rather than raw accuracy.

## 2026-12-04 (PM) — Milestone 3 (model serving)

- [Flask quickstart](https://flask.palletsprojects.com/en/stable/quickstart/) —
  framework used to build `service/app.py` (substituted for FastAPI, which could not be
  installed in this network-restricted environment; see the project README for why).
- [Flask testing / `test_client()`](https://flask.palletsprojects.com/en/stable/testing/) —
  how `tests/test_service.py` drives the API in-process with no real socket.
- [Pydantic v2 validators (`field_validator`, `Field(alias=...)`)](https://docs.pydantic.dev/latest/concepts/validators/) —
  used for strict request validation (required fields, non-negative/finite checks,
  rejecting unknown fields) in `service/schemas.py`.
- ["Training-serving skew"](https://developers.google.com/machine-learning/guides/rules-of-ml#rule_37_measure_trainserving_skew) —
  the real-world failure mode `service/app.py` avoids by reusing
  `src/features.py:add_engineered_features` instead of reimplementing it.

## 2026-12-05 (AM) — Milestone 4 (Docker containerization)

- [Dockerfile reference — `ARG`, `HEALTHCHECK`, `WORKDIR`](https://docs.docker.com/reference/dockerfile/) —
  used for the `ARG BASE_IMAGE=python:3.13-slim` pattern and the container-level
  `HEALTHCHECK` that polls `GET /health`.
- [Docker — running the daemon manually / `dockerd` flags](https://docs.docker.com/engine/daemon/) —
  `--iptables=false` and the daemon startup sequence, needed because this sandbox's
  init-script path (`service docker start`) fails on an unprivileged `ulimit` call.
- [`docker import`](https://docs.docker.com/reference/cli/docker/image/import/) —
  how `portfolio-base:sandbox` was built from a plain tarball instead of a registry
  pull, used only as a sandbox-local substitute base (the project's real `Dockerfile`
  defaults to the public `python:3.13-slim` image).
- [Python `-m` module execution vs. running a script directly](https://docs.python.org/3/using/cmdline.html#cmdoption-m) —
  why `CMD ["python3", "-m", "service.wsgi"]` resolves the `service` package import
  inside the container, while `CMD ["python3", "service/wsgi.py"]` does not.

## 2026-12-05 (PM) — Milestone 5 (experiment tracking & reproducibility)

- [MLflow Tracking — concepts](https://mlflow.org/docs/latest/tracking.html) —
  the "run = params + metrics + metadata, logged and queryable" model this
  milestone's hand-rolled tracker deliberately mirrors (`log_run`/`get_runs`/
  `get_best_run`), even though MLflow itself isn't installed in this sandbox
  and couldn't be `pip install`ed (no network access) — documented honestly in
  the project README so a future session with network access can swap it in.
- [Python `sqlite3` — built-in DB-API module](https://docs.python.org/3/library/sqlite3.html) —
  used for `reports/experiments.db`, the durable, queryable run store, with no
  extra dependency needed.
- [JSON Lines (JSONL)](https://jsonlines.org/) —
  format used for `reports/experiments.jsonl`, the human-readable, git-diffable
  mirror of the same run history.
- [`git rev-parse HEAD`](https://git-scm.com/docs/git-rev-parse) —
  how `get_git_commit_hash()` captures the exact commit a run's metrics should
  be attributed to, with a non-throwing `"unknown"` fallback outside a git repo.

## 2026-12-06 (AM) — Milestone 6 (hyperparameter search & cross-validation)

- [scikit-learn `GridSearchCV`](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.GridSearchCV.html) —
  exhaustive search over `LOGISTIC_REGRESSION_PARAM_GRID` /
  `RANDOM_FOREST_PARAM_GRID`, scored on `roc_auc` to match the project's existing
  "best model by ROC-AUC" convention.
- [scikit-learn `StratifiedKFold`](https://scikit-learn.org/stable/modules/generated/sklearn.model_selection.StratifiedKFold.html) —
  the cross-validation splitter used so every fold keeps the same
  malignant/benign class balance as the full training set, consistent with the
  `stratify=y` discipline `src/data.py` already applies to the train/val/test
  split.
- [scikit-learn `Pipeline` and "leakage during cross-validation"](https://scikit-learn.org/stable/modules/compose.html#pipeline-chaining-estimators) —
  the specific reason `StandardScaler` is wrapped inside the same `Pipeline` as
  the classifier for the search (so `GridSearchCV` refits the scaler per CV fold
  rather than reusing one scaler fit on the whole training set across all
  folds); scikit-learn's own [cross-validation user guide](https://scikit-learn.org/stable/modules/cross_validation.html#cross-validation-iterators-with-stratification-based-on-class-labels)
  was the reference for why this specific ordering matters.
- [scikit-learn `LogisticRegression` — `penalty` deprecation](https://scikit-learn.org/stable/modules/generated/sklearn.linear_model.LogisticRegression.html) —
  confirmed that scikit-learn 1.9.1 (installed in this sandbox) deprecates
  passing `penalty=` explicitly in favor of `l1_ratio`, which is why the search
  grid only varies `C` and leaves `penalty`/`solver` at their (already-default)
  values rather than pinning a deprecated argument.

## 2026-12-07 (AM) — Milestone 8 (local sentence embeddings)

- [Latent Semantic Analysis / Latent Semantic Indexing — background](https://en.wikipedia.org/wiki/Latent_semantic_analysis) —
  the classical (pre-transformer) embedding technique this milestone's
  `SentenceEmbedder` implements: TF-IDF followed by truncated SVD to project
  sparse word-count vectors into a small dense "latent semantic" space.
- [scikit-learn `TfidfVectorizer`](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) —
  the sparse term-weighting step; `stop_words="english"` removes common
  low-information words before weighting.
- [scikit-learn `TruncatedSVD`](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.TruncatedSVD.html) —
  the dimensionality-reduction step ("LSA" when applied to a TF-IDF matrix,
  per scikit-learn's own docs); used here instead of PCA because it works
  directly on the sparse TF-IDF matrix without densifying it first.
- [Cosine similarity for text vectors](https://scikit-learn.org/stable/modules/metrics.html#cosine-similarity) —
  the standard similarity metric for TF-IDF/embedding vectors, used throughout
  `src/embeddings.py` and the test suite; vectors are L2-normalized once at
  encode time so a plain dot product already equals cosine similarity.
- [`sentence-transformers` project page](https://www.sbert.net/) — the
  originally-specified (but not installable in this sandbox) library;
  `SentenceEmbedder.encode()`'s `(list[str]) -> np.ndarray` shape deliberately
  mirrors `SentenceTransformer.encode()` so a future session with network
  access could swap in a real pretrained model behind the same call sites.

## 2026-12-06 (PM) — Milestone 7 (data/feature validation layer)

- [pandas `api.types.is_numeric_dtype`](https://pandas.pydata.org/docs/reference/api/pandas.api.types.is_numeric_dtype.html) —
  used in `_check_numeric_dtype` to detect a column that's been corrupted into
  an `object` dtype (e.g. a stray string value) before any numeric comparison
  is attempted on it, avoiding a confusing `TypeError` from comparing a string
  to a float.
- [Pydantic v2 error model — "collect every field error, not just the first"](https://docs.pydantic.dev/latest/concepts/validation_errors/) —
  the design pattern `DataValidationError` deliberately mirrors: a request/
  dataset with several independent problems should report all of them in one
  pass rather than requiring a fix-rerun-fix loop.
- [Great Expectations — data validation concepts (schema + range "expectations")](https://greatexpectations.io/expectations) —
  read as background for how production data-validation tooling frames this
  same problem (declarative per-column "expectations" + a report of which
  passed/failed); this milestone's hand-rolled `ValidationReport` intentionally
  mirrors that report-first shape at a much smaller scale, without adding the
  dependency itself.
- [Google's ML Rules of ML — "Rule #37: Measure training/serving skew"](https://developers.google.com/machine-learning/guides/rules-of-ml#rule_37_measure_trainserving_skew) —
  same principle already cited for Milestone 3's serving code, extended here:
  training-time and serving-time validation sharing one column list
  (`RAW_FEATURE_NAMES`, imported from `service/schemas.py` rather than
  retyped) is the schema-level version of avoiding that skew.

## 2026-12-08 (AM) — Milestone 10 (AWS S3 storage workflow, emulated)

- [Amazon S3 REST API reference](https://docs.aws.amazon.com/AmazonS3/latest/API/Welcome.html) —
  the real HTTP operations (`PutObject`, `GetObject`, `HeadObject`,
  `DeleteObject`, `ListObjectsV2`, `CreateBucket`, `DeleteBucket`) this
  project's `src/s3_emulator.py` routes are modeled on at a simplified
  (JSON instead of XML) level.
- [boto3 S3 client reference](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/s3.html) —
  the exact method names and keyword arguments (`Bucket=`, `Key=`, `Body=`,
  `Prefix=`) `src/s3_client.py` deliberately copies, so the workflow code
  written against it would run unmodified against a real boto3 client later.
- [LocalStack docs — S3](https://docs.localstack.cloud/aws/services/s3/) —
  the originally-specified tool (not installable here — no network access to
  Docker Hub, confirmed via a real `403 Forbidden` on `docker pull
  localstack/localstack:latest`); this project's emulator stands in for it.
- [Amazon S3 — ETags](https://docs.aws.amazon.com/AmazonS3/latest/API/API_Object.html) —
  why a non-multipart object's ETag is the MD5 hash of its content, which
  `src/storage.py` reproduces exactly (`hashlib.md5(data).hexdigest()`) so
  the integrity-verification pattern this project demonstrates matches how
  real S3 ETags actually work, not an emulator-only convention.
- [werkzeug `make_server`](https://werkzeug.palletsprojects.com/en/stable/serving/) —
  used to run the Flask app as a real, independently-threaded HTTP server
  bound to a real socket for the integration tests and the demo script,
  rather than relying only on Flask's in-process test client.

## 2026-12-07 (PM) — Milestone 9 (semantic search engine: vector index)

- [FAISS wiki — "Getting started" / `IndexFlatIP`](https://github.com/facebookresearch/faiss/wiki/Getting-started) —
  the originally-specified (but not installable in this sandbox — confirmed
  via a real `NameResolutionError` on `pip install faiss-cpu`) library;
  `IndexFlatIP` is the exact exhaustive inner-product index this milestone's
  `VectorIndex` reimplements from scratch with numpy, since inner product on
  L2-normalized vectors equals cosine similarity.
- [Chroma docs — core concepts (collections, `add`/`query`)](https://docs.trychroma.com/docs/overview/introduction) —
  the other originally-specified library; `VectorIndex`'s `add`/`search` API
  deliberately mirrors a Chroma collection's `add`/`query` shape so either
  could be swapped in later behind the same call sites.
- [Pinecone learning center — "What is a Vector Database?"](https://www.pinecone.io/learn/vector-database/) —
  background on why production vector databases separate the embedding model
  from the index/storage layer (the same separation `vector_index.py` and
  `search_engine.py` keep here) and on approximate vs. exact nearest-neighbor
  search trade-offs at scale (HNSW/IVF vs. a flat index).
- [scikit-learn — precision/recall-style retrieval evaluation](https://scikit-learn.org/stable/modules/model_evaluation.html) —
  background for building `scripts/evaluate_search.py`'s precision@k metric
  (fraction of held-out queries whose known-correct document appears in the
  top-k results), the retrieval-specific analogue of classification
  precision used since Project 01.
- [numpy — vectorized matrix-vector products (`@` / `np.dot`)](https://numpy.org/doc/stable/reference/generated/numpy.dot.html) —
  the single operation `VectorIndex.search` relies on: one
  `(n_docs, dim) @ (dim,)` product computes cosine similarity against every
  stored vector at once, instead of looping in Python.

## 2026-12-09 (AM) — Milestone 12 (API rate limiting & request-size validation)

- [Flask — `MAX_CONTENT_LENGTH` configuration](https://flask.palletsprojects.com/en/stable/config/#MAX_CONTENT_LENGTH) —
  the built-in, WSGI-layer mechanism this milestone uses for the 413
  oversized-body rejection, instead of a hand-rolled "read the body then
  check `len()`" version that would still pay the buffering cost the check
  exists to avoid.
- [RFC 6585 — Additional HTTP Status Codes (429 Too Many Requests)](https://www.rfc-editor.org/rfc/rfc6585#section-4) —
  the status code and `Retry-After` header semantics `/predict`'s 429
  response follows.
- [Stripe API docs — Rate limits](https://stripe.com/docs/rate-limits) —
  a real, widely-used production example of exposing `X-RateLimit-Limit`/
  `X-RateLimit-Remaining`-style headers on every response so a well-behaved
  client can back off before being throttled, which this milestone's
  `/predict` headers are modeled on.
- [Cloudflare — "What is rate limiting?" (fixed vs. sliding window explainer)](https://www.cloudflare.com/learning/bots/what-is-rate-limiting/) —
  background on the fixed-window boundary-burst flaw that motivated
  choosing a sliding-window design for `RateLimiter` instead.

## 2026-12-08 (PM) — Milestone 11 (GCP Cloud Storage workflow, emulated)

- [Google Cloud Storage JSON API reference — Objects](https://cloud.google.com/storage/docs/json_api/v1/objects) —
  the real route/response shapes `gcs_emulator.py`'s routes and `gcs_storage.py`'s
  `BlobMetadata` fields are modeled on (`generation`, `md5Hash`, `crc32c`, the
  `?alt=media` vs. metadata-only response split).
- [google-cloud-storage Python client — Client/Bucket/Blob reference](https://cloud.google.com/python/docs/reference/storage/latest) —
  the real object-oriented API `gcs_client.py`'s `GCSClient`/`Bucket`/`Blob`
  classes deliberately mirror, so a future environment with real credentials
  could swap this emulator client for the real one with one line changed.
- [Object versioning and generation numbers — GCS docs](https://cloud.google.com/storage/docs/object-versioning) —
  background on why GCS's generation number (not a content hash) is its real
  object-identity/optimistic-concurrency mechanism; the thing this milestone's
  generation-increment test and live demonstration specifically prove out.
- [CRC32C (Castagnoli) — Wikipedia, with the standard test vector](https://en.wikipedia.org/wiki/Cyclic_redundancy_check#CRC-32C) —
  used to verify the from-scratch `_gcs_crc32c` implementation
  (`"123456789" -> 0xE3069283`) against a known-correct answer before trusting
  it anywhere else, since no `crc32c` package was installable in this sandbox.
- [gcloud CLI — authorization overview](https://cloud.google.com/sdk/docs/authorizing) —
  consulted while confirming `gcloud auth list`/`gcloud projects list` fail for
  a real, documented reason (no credentialed account, and separately the agent
  proxy blocking `*.googleapis.com`) rather than assuming it without checking.
- [Ruff — rules reference](https://docs.astral.sh/ruff/rules/) — the full list of
  rule codes used to pick Milestone 13's `select = ["E", "F", "I", "S", "UP"]`
  config in `pyproject.toml`, including the `S`-prefixed rules (ruff's own
  reimplementation of `bandit`'s security checks) used as the "basic security
  scan" since real `bandit` isn't installable here.
- [Ruff — flake8-bandit (`S`) rules](https://docs.astral.sh/ruff/rules/#flake8-bandit-s) —
  specifically consulted for `S104` (binding all interfaces), `S607` (partial
  executable path in `subprocess`), and `S324` (insecure hash function) to
  confirm each was a documented, known false-positive pattern (dev-server
  bind-all, trusted-PATH git invocation, content-hash-not-password-hash use of
  MD5) before adding a targeted `# noqa` rather than citing it informally.
- [OWASP — Secrets Detection cheat sheet](https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html) —
  background on common committed-secret shapes (cloud provider key formats,
  PEM blocks, API token prefixes) used to design `scripts/secret_scan.py`'s
  regex patterns around real credential shapes instead of a naive
  "any long string" heuristic.
- [Python docs — `logging` module (LogRecord attributes, `Formatter`,
  handler/propagation model)](https://docs.python.org/3/library/logging.html) —
  the standard-library foundation Milestone 14's `JSONFormatter` is built on
  (`structlog`/`python-json-logger` checked first and not installable, same
  network constraint as every prior substitution); specifically consulted for
  the reserved `LogRecord` attribute list (to correctly separate "always
  present" fields from caller-supplied `extra={...}` fields) and for how
  `exc_info` is normalized internally, which is why passing a raw exception
  instance to `logger.error(..., exc_info=exc)` is safe without manually
  building a `(type, value, traceback)` tuple.
- [12-Factor App — Logs](https://12factor.net/logs) — the "treat logs as an
  event stream written to stdout, let the execution environment capture and
  route them" principle behind Milestone 14's choice to log to `sys.stdout`
  by default (matching Milestone 4's Docker container, where `docker logs`
  already reads stdout) instead of having the application manage its own log
  files.
- [Google SRE Workbook — Monitoring Distributed Systems](https://sre.google/sre-book/monitoring-distributed-systems/) —
  background on choosing log severity by operator-actionability ("does a
  human need to do something about this") rather than by HTTP status code
  alone, which informed treating a 422/429 as WARNING (an expected,
  correctly-handled client error) rather than ERROR (reserved for a genuine
  service-side failure like the model failing to load).
- [Python docs — `sys.modules` and the import system](https://docs.python.org/3/reference/import.html#the-module-cache) —
  consulted while debugging a real `ModuleNotFoundError`/package-shadowing
  bug hit while building Milestone 15's capstone script: two sibling
  projects (`projects/04-aws-s3-storage-workflow` and
  `projects/05-gcp-storage-workflow`) each define their own top-level `src`
  package, so importing both into one interpreter via `sys.path.insert`
  tricks silently returns the first-imported project's `src` for both —
  the module cache is keyed by dotted name, not by filesystem path. Fixed
  by running each sibling project's own demo script as a real subprocess
  instead of importing both packages in-process.
- [Martin Fowler — "Integration Test"](https://martinfowler.com/bliki/IntegrationTest.html) —
  background on the distinction this milestone's capstone tests are built
  around: a passing unit-test suite per component does not imply the
  components behave correctly when composed, because the composition
  itself is untested surface area by definition.
- [Pinecone — "Chunking Strategies for LLM Applications"](https://www.pinecone.io/learn/chunking-strategies/) —
  background consulted while designing Milestone 16's two chunking
  strategies: the fixed-size-vs-content-aware trade-off (hard size bound
  vs. respecting semantic boundaries like sentences/paragraphs) and the
  rationale for overlap between chunks, which this project implements for
  both strategies (character-granularity for `chunk_fixed_size`,
  sentence-granularity for `chunk_by_sentences`) and tests directly rather
  than just asserting.
- [LangChain docs — Text Splitters](https://python.langchain.com/docs/concepts/text_splitters/) —
  background on how a mainstream RAG framework frames the same problem
  (`RecursiveCharacterTextSplitter`'s "try larger semantic units first,
  fall back to smaller ones" approach) — read for comparison, not copied;
  Milestone 16 builds the hand-rolled equivalent first so the actual
  mechanics are understood before Milestone 21 rebuilds this pipeline with
  LangChain's own abstractions and the README there can compare them
  honestly, the same "build it by hand first, then compare" discipline
  Milestone 10's hand-rolled boto3-shaped client used for S3.
- [Python docs — `re` module, lookahead/lookbehind assertions](https://docs.python.org/3/library/re.html#regular-expression-syntax) —
  consulted while building `split_into_sentences`'s negative lookbehind
  (`(?<!\d)`) so a decimal number like "3.01" is not mistaken for two
  sentences — a real false-split case this repo's own text (test timing
  output like "3.01s" elsewhere in the repo) would otherwise have hit.

## 2026-12-11 (PM) — Project 07 (vector database on Milestone 16's chunks)

- [Chroma docs — Collections](https://docs.trychroma.com/docs/collections/manage-collections) and
  [Chroma docs — Querying Collections](https://docs.trychroma.com/docs/querying-collections/query-and-get) —
  the real public API shape (`get_or_create_collection`,
  `add(ids, embeddings, documents, metadatas)`, `query(query_embeddings,
  n_results, where)`) `src/chroma_store.py` models, read for its interface
  design (ids/embeddings/documents/metadatas as parallel arrays, batched
  query results) since `chromadb` itself isn't installable in this
  environment (see this project's README "Toolchain substitution" section).
- [Chroma docs — Distance functions (`hnsw:space`)](https://docs.trychroma.com/docs/collections/configure) —
  background on why Chroma's distance metric is a configurable per-collection
  choice (L2, cosine, or inner product), which is why this project documents
  explicitly *choosing* cosine rather than treating it as Chroma's only
  option.
- [Facebook Research — FAISS wiki, "Getting started"](https://github.com/facebookresearch/faiss/wiki/Getting-started) —
  read for comparison while deciding Chroma's API shape was the better fit
  for this specific milestone (a document/metadata-oriented store, not a
  lower-level flat vector index, which Milestone 9's own `VectorIndex`
  already demonstrates).
- [Pinecone — "Precision and Recall at K in Search and Recommendation Systems"](https://www.pinecone.io/learn/offline-evaluation/) —
  background on precision@k/recall@k/MRR, the three metrics
  `src/evaluation.py` implements from scratch and
  `scripts/run_vector_db.py` reports real numbers for.
- Internal note, not an external link: the "two sibling packages named `src`"
  packaging lesson from Milestone 15's capstone (see its own `REFERENCES.md`
  entry citing Martin Fowler's "Integration Test") was re-applied here
  deliberately — `src/index_pipeline.py`'s module docstring explains
  precisely why importing Milestone 16's and Milestone 8's modules by flat
  name (not as `import src.whatever`) avoids repeating that earlier real bug.

## 2026-12-12 (AM) — Project 08 (local LLM integration for RAG answer generation)

- [Brants, Popat, Xu, Och, Dean — "Large Language Models in Machine
  Translation" (2007)](https://aclanthology.org/D07-1090/) — the original
  published source for **stupid backoff** smoothing, the technique
  `src/ngram_lm.py`'s `next_token_distribution` implements (back off to a
  shorter context discounted by a fixed `alpha=0.4` rather than redistribute
  a Kneser-Ney-style discounted probability mass) — read to confirm this is
  a real, still-practically-used engineering trade-off and not an invented
  simplification.
- [Jurafsky & Martin, *Speech and Language Processing* — Ch. 3, N-gram
  Language Models](https://web.stanford.edu/~jurafsky/slp3/3.pdf) —
  background on n-gram counting, backoff vs. interpolation, and perplexity
  as the standard intrinsic evaluation metric for a language model
  (`exp(-mean log P(token))`), which `NgramLanguageModel.perplexity()`
  implements from scratch.
- [Hugging Face — "How to generate text: using different decoding methods
  for language generation"](https://huggingface.co/blog/how-to-generate) —
  read for the standard temperature-scaling formula
  (`p_i ** (1/T)`, renormalized) `NgramLanguageModel.generate()` uses, so
  this project's decoding control surface matches what a real transformer's
  `generate()` call exposes, even though the underlying distribution here
  comes from n-gram counts rather than a neural forward pass.
- [Pinecone — "Retrieval Augmented Generation"](https://www.pinecone.io/learn/retrieval-augmented-generation/) —
  background on extractive vs. generative answer synthesis as two real,
  legitimate RAG answer-generation strategies (not "real LLM" vs. "fallback
  hack"), read while deciding and then documenting in this project's README
  why `answer_generator.py`'s context-grounded extractive approach, not the
  n-gram model, is the backend actually used for RAG answers at this
  project's scale.

## 2026-12-12 (PM) — Project 09 (full RAG pipeline, retrieval + generation)

- [Flask — Testing Flask Applications](https://flask.palletsprojects.com/en/stable/testing/) —
  official docs for `app.test_client()`, used in `tests/test_app.py` for
  real request/response-cycle tests through actual routing rather than
  calling view functions directly; the same approach Milestone 3's own
  `tests/test_service.py` already used, confirmed here as the documented,
  intended way to test a Flask app rather than an ad hoc pattern.
- [Pydantic — Validators](https://docs.pydantic.dev/latest/concepts/validators/) —
  reference for `field_validator`, used in `src/schemas.py` to reject a
  whitespace-only question that would otherwise pass Pydantic's plain
  `min_length=1` check (a string of only spaces has length > 0).
- [LangChain — Retrieval-Augmented Generation (RAG) concepts](https://python.langchain.com/docs/concepts/rag/) —
  read for how a standard RAG framework structures the retrieve-then-
  generate call as one composed "chain," informing `RagPipeline`'s own
  single-object design here (build once, call `.ask()` repeatedly) even
  though this project doesn't use LangChain itself (Milestone 21 is where
  this repo's roadmap plans a direct LangChain-based rebuild/comparison).
- [Martin Fowler — "Dependency Inversion Principle"](https://martinfowler.com/articles/dipInTheWild.html) —
  the underlying design principle behind Milestone 18's `LLMClient`
  interface and this project's injectable `RagPipeline` (the Flask app
  takes a `pipeline` parameter rather than always building its own),
  specifically referenced while writing this project's README section on
  why swapping in a real generative backend later would require no changes
  to the retrieval or API layers.

## 2026-12-13 (AM) — Project 09 (Milestone 20, RAG evaluation harness)

- [Pinecone — "Evaluation Measures in Information Retrieval"](https://www.pinecone.io/learn/offline-evaluation/) —
  reference for the conceptual distinction between retrieval metrics
  (precision@k, recall@k, MRR — already built in Milestone 17) and
  generation/answer-quality metrics, which directly informed keeping
  `rag_eval_harness.py`'s retrieval and answer-grounding scores as two
  separate reported families rather than one blended number.
- [Hugging Face — "RAG Evaluation"](https://huggingface.co/learn/cookbook/rag_evaluation) —
  read for how a real RAG evaluation harness typically separates
  "faithfulness" (is the answer actually grounded in retrieved context,
  what this project calls groundedness) from "relevance"/citation quality;
  informed the decision to independently re-verify groundedness in
  `evaluate_answer()` rather than trusting the generator's own
  self-reported flag alone.
- [scikit-learn — "Precision, recall and F-measures"](https://scikit-learn.org/stable/modules/model_evaluation.html#precision-recall-f-measure-metrics) —
  the standard precision/recall definitions this milestone's citation
  precision/citation recall metrics are a direct, document-level
  application of (treating "cited documents" and "relevant documents" as
  the predicted-positive and actual-positive sets, respectively).

## 2026-12-13 (PM) — Project 10 (Milestone 21, LangChain LCEL rebuild)

- [LangChain docs — "LangChain Expression Language (LCEL)"](https://python.langchain.com/docs/concepts/lcel/) —
  the real, authoritative source for the `Runnable` interface, the `\|` pipe
  operator, and `RunnableParallel`/`RunnablePassthrough`/`RunnableLambda`'s
  actual semantics, which `src/runnables.py` reimplements from scratch
  (package not installable in this account; see this project's README
  "Toolchain finding" section) rather than guessing at the API shape.
- [LangChain docs — "Build a Retrieval Augmented Generation (RAG) app"](https://python.langchain.com/docs/tutorials/rag/) —
  the real public tutorial whose `retriever | format_docs` /
  `{"context": ..., "question": RunnablePassthrough()} \| prompt \| llm \|
  StrOutputParser()` chain shape this project's `src/chain.py` directly
  mirrors, including the `format_docs` helper name itself.
- [LangChain API reference — `langchain_core.messages.AIMessage`](https://python.langchain.com/api_reference/core/messages/langchain_core.messages.ai.AIMessage.html) —
  confirms the real `.content` / `.additional_kwargs` field split this
  project's `AIMessage` reimplementation (`src/llm.py`) uses to carry this
  backend's citations/groundedness metadata alongside the answer text,
  rather than inventing new field names.
- [LangChain docs — "How to: add a prompt template"](https://python.langchain.com/docs/how_to/prompt_composition/) —
  reference for `PromptTemplate.from_template()`'s real construction and
  variable-extraction behavior, reimplemented in `src/prompts.py` with
  Python's own `string.Formatter` rather than a hand-rolled regex.

## 2026-12-14 — Milestone 22 (prompt engineering & testing)

- [Brants et al., 2007, "Large Language Models in Machine Translation"](https://aclanthology.org/D07-1090/) —
  previously used for Milestone 18's stupid-backoff LM; referenced again here for
  context on why structured-output reliability, not raw fluency, is the production
  concern this milestone's harness targets.
- [Python `json` module docs — `json.JSONDecodeError`](https://docs.python.org/3/library/json.html#json.JSONDecodeError) —
  the real exception type `output_parser.extract_json()` catches per extraction
  strategy, rather than a bare `except Exception`.
- [Python docs — `bool` is a subclass of `int`](https://docs.python.org/3/library/functions.html#bool) —
  the real language gotcha behind `schema.py`'s explicit `isinstance(value, bool)`
  guard on the `confidence` field (a naive `isinstance(value, (int, float))` check
  would silently accept `True`/`False` as a numeric confidence score).
- [OpenAI Cookbook — "Getting JSON from the model"](https://cookbook.openai.com/examples/how_to_format_inputs_to_chatgpt_models) —
  general real-world context for why production systems calling an LLM for
  structured output need both explicit-format prompting *and* a robust,
  multi-strategy parser on the receiving end, rather than relying on either alone.

## 2026-12-14 — Milestone 23 (multi-document RAG source attribution)

- [Lewis et al., 2020, "Retrieval-Augmented Generation for Knowledge-Intensive
  NLP Tasks"](https://arxiv.org/abs/2005.11401) — the original RAG paper,
  already referenced for Milestone 19; revisited here specifically for its
  framing of retrieved-passage provenance as part of what makes a RAG
  answer auditable, the same property this milestone's per-document
  attribution is built to surface in the API response rather than just in
  internal pipeline state.
- [Anthropic — "Building effective agents: citations"](https://docs.claude.com/en/docs/build-with-claude/citations) —
  general real-world context for why a production RAG-style system
  surfacing *which specific source* backs *which specific part* of an
  answer (not just an undifferentiated list of sources used somewhere in
  the answer) is treated as a first-class API feature in real systems, not
  an internal implementation detail to keep private.
- [Python docs — `statistics.mean`](https://docs.python.org/3/library/statistics.html#statistics.mean) —
  used for `attribution.py`'s `mean_relevance` per source, instead of a
  hand-rolled `sum(x)/len(x)` that would raise an unguarded
  `ZeroDivisionError` on an empty score list (this module guarantees a
  non-empty list per group by construction, but using the standard-library
  function keeps that invariant explicit rather than silently relied upon).

## 2026-12-15 — Milestone 24 (caching layer for repeated queries/embeddings)

- [Python docs — `sqlite3`](https://docs.python.org/3/library/sqlite3.html) —
  the standard-library module `SqliteCache` is built on; specifically its
  `INSERT ... ON CONFLICT ... DO UPDATE` ("upsert") support, used so
  `SqliteCache.set()` can overwrite an existing key in one statement
  instead of a separate check-then-insert/update (which would also be a
  real race condition in any future multi-writer use).
- [AWS — "Caching overview" (Amazon ElastiCache docs)](https://docs.aws.amazon.com/AmazonElastiCache/latest/red-ug/elasticache-use-cases.html) —
  general real-world context for the write-through / read-through caching
  patterns this project's `get_or_compute()` and the `CachingEmbedder`/
  `CachingRagPipeline` wrappers follow at small scale; useful background
  for discussing how the same local-SQLite pattern here would map onto a
  managed, multi-instance cache in a real deployment.
- [Martin Fowler — "Two Hard Things" (cache invalidation framing)](https://martinfowler.com/bliki/TwoHardThings.html) —
  context for this project's honestly-documented limitation (no TTL or
  invalidation hook tied to corpus changes) — a reminder that naming cache
  invalidation as a known gap, rather than silently shipping a cache with
  no invalidation story, is the realistic thing a real system does too.
- [scikit-learn docs — `TruncatedSVD`](https://scikit-learn.org/stable/modules/generated/sklearn.decomposition.TruncatedSVD.html) —
  consulted while debugging why two `SentenceEmbedder` instances fitted
  with different `random_state` values on this project's tiny 6-sentence
  test corpus produced numerically identical vectors (the randomized
  solver can converge to the same singular vectors regardless of seed on a
  small enough matrix) — the real finding documented in this project's
  README and test file rather than silently worked around.

## 2026-12-15 — Milestone 25 (RAG API service: rate limiting, logging, two-engine wrapper)

- [Flask docs — `MAX_CONTENT_LENGTH`](https://flask.palletsprojects.com/en/stable/config/#MAX_CONTENT_LENGTH) —
  the exact config key this project's 413 request-size ceiling relies on;
  confirmed it's enforced by Werkzeug before the body is read into memory,
  not after, which is why it's a real resource-exhaustion defense and not
  just a post-hoc validation check.
- [OWASP — API4:2023 Unrestricted Resource Consumption](https://owasp.org/API-Security/editions/2023/en/0xa4-unrestricted-resource-consumption/) —
  general real-world context for why an LLM-serving endpoint specifically
  (not just any API) needs both a request-size ceiling and a rate limit:
  an unbounded question length and an unbounded request rate are both
  direct levers on real compute cost per request in a way a typical CRUD
  endpoint's resource consumption isn't.
- [12-Factor App — "Logs: treat logs as event streams"](https://12factor.net/logs) —
  the design principle behind writing this service's structured JSON log
  lines to stdout rather than managing log files directly, matching the
  same convention Milestone 14 already established for Milestone 3's API
  and Milestone 4's Dockerfile.
- [Refactoring Guru — Adapter pattern](https://refactoring.guru/design-patterns/adapter) —
  the pattern name for `_ask_imperative`/`_ask_lcel` in `src/app.py`:
  normalizing two differently-shaped engine outputs (`RagAnswer` dataclass
  vs. a plain dict) into one common response shape at the API boundary,
  without changing either engine's own native interface.

## 2026-12-16 — Milestone 26 (AWS SQS-style ingestion queue)

- [AWS docs — Amazon SQS: how it works / message lifecycle](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-how-it-works.html) —
  the real visibility-timeout/receipt-handle/at-least-once delivery model
  `src/sqs_storage.py` reimplements from scratch; consulted specifically
  to confirm receipt handles are meant to change on every receive (not
  stay stable per message), which is what makes deleting with a stale
  handle a real, documented AWS error case (`ReceiptHandleIsInvalid`) and
  not an invented restriction.
- [AWS docs — Amazon SQS dead-letter queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html) —
  the real redrive-policy concept (`maxReceiveCount` + a target DLQ) this
  project's `redrive_expired_overdraws()` models; confirmed real SQS
  performs this check automatically, server-side, which is why this
  emulator's explicit `redrive()` client method is documented plainly as
  an emulator-only affordance rather than a real boto3 API surface.
- [boto3 docs — SQS client](https://boto3.amazonaws.com/v1/documentation/api/latest/reference/services/sqs.html) —
  the exact real method names/kwarg shapes (`create_queue(QueueName=...)`,
  `send_message(QueueUrl=, MessageBody=)`, `receive_message(QueueUrl=,
  MaxNumberOfMessages=)`, `delete_message(QueueUrl=, ReceiptHandle=)`)
  `src/sqs_client.py` deliberately mirrors, the same fidelity-to-the-real-
  API discipline Milestone 10's `s3_client.py` already established for S3.
- [Brewer / Gray — "The Dangers of Replication and a Solution" (background on at-least-once vs. exactly-once delivery)](https://dl.acm.org/doi/10.1145/233269.233330) —
  general background consulted while writing this project's README section
  on why at-least-once delivery requires idempotent consumers, and why
  that trade-off (vs. a harder-to-build exactly-once guarantee) is the
  one real SQS standard queues actually make.

## 2026-12-16 — Milestone 27 (GCP Cloud Run-style deploy/autoscaling)

All five links below were actually fetched/searched this session (via a
research subagent) to check the claims in this milestone's README against
real Google Cloud documentation, not recalled from memory — the same
verify-before-writing discipline as every other milestone's references.

- [Google Cloud docs — Update a Cloud Run service and create a tagged, immutable revision](https://docs.cloud.google.com/run/docs/samples/cloudrun-service-deploy-tag) —
  confirmed: each deploy creates a new, immutable revision; an existing
  revision is never edited in place. This is the real model
  `src/cloud_run_service.py`'s `Revision` dataclass reimplements, and it's
  what makes rollback a traffic-routing change rather than a redeploy.
- [Google Cloud docs — Traffic migration, splitting, and rollbacks](https://docs.cloud.google.com/run/docs/rollouts-rollbacks-traffic-migration) —
  confirmed: `gcloud run services update-traffic SERVICE
  --to-revisions=REV1=80,REV2=20` splits traffic by percentage (must sum to
  100), and rollback is the same command with the target revision at 100 —
  not a new deployment. This project's `update_traffic`/`rollback` methods
  mirror that exact command shape.
- [Google Cloud docs — Configuring concurrency for Cloud Run services](https://docs.cloud.google.com/run/docs/configuring/concurrency) —
  confirmed concurrency is a real per-revision setting: "the maximum number
  of simultaneous requests a single instance processes." Note (verified,
  not assumed): this specific page doesn't itself spell out "and a new
  instance is created once that limit is hit" — that's covered by Cloud
  Run's broader autoscaling behavior, which `_acquire_instance_locked`'s
  "find an instance under its concurrency limit, else spawn a new one up
  to `max_instances`" logic models.
- [Google Cloud docs — Setting minimum instances](https://docs.cloud.google.com/run/docs/configuring/min-instance) —
  confirmed min/max instances are real per-revision settings (default
  min=0, default max=100), and `min_instances=0` is what enables
  scale-to-zero. One real nuance this project's README did **not**
  originally call out and should: scale-to-zero means *zero running
  instances*, but whether that's *zero cost* depends on Cloud Run's
  billing mode — request-based billing (the default) charges nothing while
  idle; instance-based billing charges for the full instance lifecycle
  even when idle. This emulator models the instance-count mechanics (the
  part that's universal across both billing modes), not GCP's billing
  rules themselves.
- [Google Cloud docs — Configuring health checks for Cloud Run services](https://docs.cloud.google.com/run/docs/configuring/healthchecks) —
  confirmed Cloud Run gates a new revision's traffic eligibility on a
  startup probe (a default TCP probe is used if none is configured, and
  readiness/liveness checks only begin after it succeeds) — the real
  behavior `deploy()`'s pre-traffic readiness probe against
  `readiness_path` models, including raising without touching live traffic
  on failure.

## 2026-12-17 — Milestone 28 (vector DB deep dive: VectorIndex vs. ChromaLikeClient, chunking comparison)

- [Chroma documentation](https://docs.trychroma.com/) — the real
  `Client.get_or_create_collection(...).add(...)/.query(...)` public API
  shape `ChromaLikeClient`/`Collection` (Milestone 17) was built to mirror,
  re-checked while writing this milestone's README comparison section.
- [FAISS wiki — Guidelines to choose an index](https://github.com/facebookresearch/faiss/wiki/Guidelines-to-choose-an-index) —
  confirms `IndexFlatIP` (what Milestone 9's `VectorIndex` is shaped after)
  is FAISS's own recommended choice for small corpora where exact search is
  cheap, and that FAISS's own approximate indexes (IVF, HNSW) only start
  mattering at a scale this project's 25-chunk corpus doesn't reach —
  directly informed this README's "why the numbers only matter at genuine
  scale" framing.
- [Pinecone: vector database fundamentals](https://www.pinecone.io/learn/vector-database/) —
  real-world framing of the indexing-speed/recall/memory trade-off this
  milestone's roadmap line asks to document; used to check that this
  project's four measured axes (speed, quality, memory, disk) are the
  ones that actually matter when picking a vector store in practice, not
  an arbitrary list.
- [Python `tracemalloc` docs](https://docs.python.org/3/library/tracemalloc.html) —
  confirmed `get_traced_memory()` returns `(current, peak)` *since
  `tracemalloc.start()`*, which is why this benchmark calls `start()`/
  `stop()` freshly around each store's indexing step individually rather
  than once for the whole script — otherwise the second store's peak
  would include the first store's already-freed allocations' high-water
  mark.
- [OWASP Top 10 for LLM Applications — LLM09: Misinformation](https://genai.owasp.org/llmrisk/llm09-misinformation/) —
  used while designing Milestone 29's guardrails to frame "answering
  confidently from irrelevant retrieved context" as a named, real-world
  LLM application risk category (overreliance/misinformation), not just
  an ad hoc nuisance this project happened to notice.
- [Pinecone: Retrieval Augmented Generation — grounding and hallucination](https://www.pinecone.io/learn/retrieval-augmented-generation/) —
  corroborates the specific failure mode Milestone 29's README documents
  (a RAG system will confidently answer from whatever chunks it retrieves,
  even if none are actually relevant, unless a retrieval-confidence check
  is added) as a known, common production RAG issue rather than one
  specific to this repo's from-scratch embedder.
- [scikit-learn `TfidfVectorizer` docs — `vocabulary_` attribute](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html) —
  confirmed `vocabulary_` is a public, documented attribute (a dict mapping
  term → feature index) available on a *fitted* vectorizer, which is what
  `SentenceEmbedder.vocabulary()` (added for Milestone 29) wraps rather
  than guessing at an undocumented internal.
- [AWS: Amazon SQS dead-letter queues](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-dead-letter-queues.html) —
  confirmed the real-world `maxReceiveCount` semantics (a message is
  moved to the DLQ only once it has been *received* that many times
  without being deleted) that Milestone 30's capstone wires up for its
  own ingestion queue (`MaxReceiveCount=3`), matching Milestone 26's own
  emulator behavior rather than inventing a different policy for the
  capstone.
- [scikit-learn `TfidfVectorizer.transform` docs](https://scikit-learn.org/stable/modules/generated/sklearn.feature_extraction.text.TfidfVectorizer.html#sklearn.feature_extraction.text.TfidfVectorizer.transform) —
  confirmed `transform()` (as opposed to `fit_transform()`) silently
  ignores any vocabulary term not seen during `fit()` rather than raising
  — the documented mechanism behind Milestone 30's "Known limitations"
  finding that a newly ingested document's wholly novel vocabulary embeds
  with those words effectively dropped, explaining (not just observing)
  why the vocabulary-overlap guardrail can still refuse a question about
  content that is genuinely present in the live index.
- [Docker docs: Build context](https://docs.docker.com/build/building/context/) —
  confirmed a Dockerfile's `COPY` instructions can only reach files inside
  the build context passed to `docker build`, which is why Milestone 30's
  `docker-compose.yml` sets `context: ../..` (the repo root) rather than
  the project directory itself — this capstone's `capstone_access.py`
  imports sibling projects one level up, so the image needs the whole
  portfolio in its build context, not just this one project.

## 2026-12-18 (PM) — Milestone 31 (tool-using agent basics)

- [OpenAI function calling guide](https://platform.openai.com/docs/guides/function-calling) —
  the real `{name, description, parameters}` JSON-Schema-shaped tool
  contract `tools.py`'s `ToolSpec.to_schema()` deliberately mirrors, and the
  real `{name, arguments}` tool-call response shape `function_calling.py`'s
  `FunctionCall` mirrors — confirmed directly rather than assumed, since
  neither `openai` nor `anthropic` is installed/reachable in this
  environment (see the project README's "Toolchain substitution").
- [Anthropic tool use docs](https://docs.claude.com/en/docs/build-with-claude/tool-use) —
  cross-checked the same tool-calling contract shape against a second real
  vendor's API to confirm `{name, description, input_schema}` /
  `{name, input}` are a genuinely common convention, not an OpenAI-specific
  one, before modeling this project's `ToolSpec`/`FunctionCall` on it.
- [JSON Schema: `required`, `minimum`/`maximum`](https://json-schema.org/understanding-json-schema/reference/object#required) —
  the real keywords `ToolSpec.to_schema()`'s rendered parameter schema uses,
  confirmed against the spec rather than invented, even though this
  project's own validator (`ToolParameter.validate()`) is hand-rolled
  (no `jsonschema` package — same substitution Milestone 22 already
  documented) rather than a real JSON-Schema validator.
- [Python `bool` is a subclass of `int`](https://docs.python.org/3/library/functions.html#bool) —
  the same real gotcha Milestone 22's `schema.py` already guards against for
  a numeric field, re-confirmed here in `ToolParameter.validate()` for a
  tool-argument's `integer`/`number` type check (a bare `isinstance(value,
  int)` would otherwise silently accept `True`/`False` as a valid
  `n_results`).

## 2026-12-19 (AM) — Milestone 32 (multi-tool agent)

- [Python `ast` module docs](https://docs.python.org/3/library/ast.html) —
  the real `ast.parse(..., mode="eval")` / `ast.Expression` / `ast.BinOp` /
  `ast.UnaryOp` / `ast.Constant` node types `calculator_tool.py`'s
  `safe_eval_arithmetic()` walks directly, confirmed against the spec
  rather than guessed, since getting a node-type allowlist wrong in either
  direction (too permissive = a real security hole; too strict = legitimate
  arithmetic rejected) is exactly the kind of mistake worth checking a
  primary source for.
- [OWASP: Code Injection](https://owasp.org/www-community/attacks/Code_Injection) —
  the general code-injection risk class `eval()`-on-untrusted-input falls
  into, cited in `calculator_tool.py`'s module docstring as the reason this
  project builds a real AST-allowlist evaluator instead of a regex-filtered
  `eval()`, which is a well-documented losing pattern (there are too many
  ways to spell a dangerous call in valid Python).
- [`simpleeval` (PyPI)](https://pypi.org/project/simpleeval/) /
  [`asteval` (PyPI)](https://pypi.org/project/asteval/) — the two common,
  real third-party packages that solve exactly this "safe expression
  evaluation" problem with the same AST-allowlist strategy this project
  reimplements from scratch; checked directly (`ModuleNotFoundError` for
  both, no PyPI access) before deciding a from-scratch implementation was
  necessary, same toolchain-verification discipline as every prior
  substitution in this repo.
- Milestone 31's own `projects/20-tool-using-agent-basics/src/tools.py` /
  `function_calling.py` / `agent.py` — read in full before writing a single
  line of this milestone's code, specifically to import
  (`ToolSpec`/`ToolParameter`/`ToolResult`/`RagQueryTool`/`FunctionCall`/
  `DirectReply`/question-detection helpers/`derive_topic_keywords`)
  unchanged rather than re-deriving or copying any of it, so this milestone
  is a real, provable extension of Milestone 31's design rather than a
  parallel reimplementation that could silently drift from it.
- [LangGraph documentation (langchain-ai.github.io/langgraph)](https://langchain-ai.github.io/langgraph/) —
  the real public API (`StateGraph`, `START`/`END`, `add_node`,
  `add_edge`, `add_conditional_edges`, `.compile()`, `.invoke()`,
  `GraphRecursionError`) Milestone 33's `langgraph_shim.py` reimplements
  from the published interface, since `langgraph` itself is not installed
  and unreachable from this account's Bash (checked directly: see
  `projects/22-langgraph-agent/README.md`'s "Toolchain finding" section).
- Milestone 32's own `projects/21-multi-tool-agent/src/multi_tool_agent.py`
  / `multi_tool_planner.py` / `calculator_tool.py` — read in full before
  designing the graph, specifically so `agent_graph.py`'s node functions
  (`execute_tool`'s dispatch logic, `render`'s reply-formatting rules)
  are a faithful re-expression of Milestone 32's real, already-tested
  logic rather than an independent guess at what it should do — proven by
  the parity test that runs both agents over the same conversation and
  asserts identical output.

## 2026-12-20 (AM) — Milestone 34 (agent error recovery)

- [Python `concurrent.futures` docs — `ThreadPoolExecutor`/`Future.result(timeout=...)`](https://docs.python.org/3/library/concurrent.futures.html) —
  the real mechanism `src/timeout_wrapper.py`'s `call_with_timeout()` uses
  to enforce a wall-clock deadline around a tool call it doesn't control.
- [Python `sqlite3` docs — `check_same_thread`](https://docs.python.org/3/library/sqlite3.html#sqlite3.connect) —
  the real cause of, and real fix for, the thread-affinity bug this
  milestone surfaced in Milestone 17's `chroma_store.py` once tool calls
  started running on a worker thread (`sqlite3.ProgrammingError: SQLite
  objects created in a thread can only be used in that same thread`).
- [Real-world outage postmortems on "degrade gracefully" vs. "fail loudly"](https://sre.google/sre-book/addressing-cascading-failures/) —
  the SRE-book framing behind this milestone's `fallback_node`: once
  retries are exhausted, return a pre-written, honest degraded response
  rather than surface a raw internal error string to the end user.
- Milestone 33's own `projects/22-langgraph-agent/src/agent_graph.py` /
  `langgraph_shim.py` — read in full and reused unchanged (imported, not
  copied) as the base graph shape this milestone extends with new failure
  classes and a `fallback` node, proven by the parity test that runs both
  graphs over the same non-failing conversation and asserts identical
  routing/replies.

## 2026-12-21 (AM) — Milestone 36 (planning agent: task decomposition)

- [Python `re` module docs — lookahead assertions `(?=...)`](https://docs.python.org/3/library/re.html#regular-expression-syntax) —
  the mechanism `task_decomposer.py`'s `_AND_OPENER_SPLIT_RE` uses to split
  right before a recognized request-opener word (`"what"`, `"compute"`,
  ...) while keeping that word as part of the *next* segment rather than
  consuming/discarding it.
- [Python `ast` module docs](https://docs.python.org/3/library/ast.html) —
  reused understanding from Milestone 32's `calculator_tool.py` (not new
  code here), relevant because `task_decomposer.py`'s numbered-list guard
  against misreading `"2.5"` as a list marker is the same category of
  "don't let a narrow syntactic pattern misfire on numeric text" problem
  Milestone 32 solved for arithmetic parsing.
- Milestone 34's own `projects/23-agent-error-recovery/src/recovery_graph.py`
  / `recovery_access.py` (reached via Milestone 35's `integration_access.py`)
  — read in full and reused completely unchanged as the single-turn graph
  `PlanningAgent` calls once per decomposed sub-task, proven by the parity
  test that asserts `PlanningAgent`'s single-sub-task reply is
  byte-identical to calling `run_recovery_agent()` directly.
- Milestone 31's `projects/20-tool-using-agent-basics/src/function_calling.py`
  (`_looks_like_a_question`, `derive_topic_keywords`) — read in full while
  investigating why two real demo sub-tasks fell through to `DirectReply`;
  confirmed both were genuine, pre-existing gaps in that module's existing
  logic (a keyword-substring miss, a question-phrase-match miss) rather
  than anything introduced by this milestone's new decomposition layer.
- [Python `re` module docs](https://docs.python.org/3/library/re.html) —
  reused understanding (not new to this repo) for Milestone 37's
  `reference_resolution.py`, specifically case-insensitive matching
  (`re.IGNORECASE`) and `\b` word boundaries to avoid a pattern like
  `\bit\b` matching inside an unrelated word.
- Milestone 36's own `projects/25-planning-agent/src/planning_agent.py`
  (`PlanningAgent`, `SubtaskResult`) — read in full and reused completely
  unchanged as the thing Milestone 37's `ConversationalAgent` hands a
  (possibly reference-resolved) message to; confirmed via the pass-through
  tests that a message with no reference reaches it byte-for-byte
  unmodified.
- Milestone 23's own `projects/23-agent-error-recovery/src/recovery_graph.py`
  `render_node` — read to confirm the exact, stable textual contract
  (`f"{expression} = {value}"`) a successful calculator reply is rendered
  as, which Milestone 37's `conversational_agent.py` parses the numeric
  result back out of rather than reaching past `SubtaskResult` into a raw,
  unexposed `ToolResult`.
- [OpenTelemetry Semantic Conventions for Generative AI
  systems](https://opentelemetry.io/docs/specs/semconv/gen-ai/) — read for
  Milestone 38's `Tracer`/`TraceEvent` design (the span/trace mental model:
  a named step with start/end time, structured attributes, and a
  success/failure status), as the real-world convention this project's
  from-scratch structured tracing mirrors the shape of, without a hosted
  OpenTelemetry collector reachable in this offline environment.
- [LangSmith tracing concepts](https://docs.smith.langchain.com/old/tracing)
  and [Langfuse tracing
  docs](https://langfuse.com/docs/tracing) — read for the general
  "trace = ordered spans with inputs/outputs per agent step" model real
  production LLM-ops tooling uses, which Milestone 38's `ObservableAgent`
  reproduces the shape of (without either hosted service, both unreachable
  from this offline environment).
- Milestone 36's own `projects/25-planning-agent/src/planning_agent.py`
  (`build_default_planning_agent`) — read closely to confirm it was the one
  existing function across Milestones 31-37 that already accepted a
  caller-supplied `tools` dict, which is the exact seam Milestone 38's
  `TracedTool`-wrapped tools are slotted into with zero edits to any
  earlier milestone's code.
- Milestone 33/34's own `FlakyTool` test fixture
  (`projects/23-agent-error-recovery/tests/test_recovery_graph.py`) — read
  and reused (same shape, not copied source) as Milestone 38's own
  `FlakyTool` double in `tests/test_observable_agent.py`, specifically for
  its `.calls` counter as the independent ground truth a trace's
  `tool_call` event count is checked against.

## 2026-12-22 (PM) — Milestone 39 (model/prompt version registry)

- [MLflow Model Registry concepts](https://mlflow.org/docs/latest/model-registry.html) —
  read for the real staging/production "stage" separation pattern (a model
  can exist registered without being the one serving traffic) that this
  milestone's `active` vs. `latest` resolution modes are modeled on.
- [Amazon SageMaker Model Registry — versioning & approval status](https://docs.aws.amazon.com/sagemaker/latest/dg/model-registry-version.html) —
  read for the "register many versions, explicitly approve/promote one"
  workflow, the same explicit-promotion-not-automatic design
  `ModelVersionRegistry.set_active()` follows.
- Python's own [`importlib.import_module`](https://docs.python.org/3/library/importlib.html#importlib.import_module) —
  used in `registry_access.py` to import Milestone 36's `task_decomposer` as
  a live module object (rather than a static `from ... import`), so this
  project's registered "v1" opener list can never drift from what Milestone
  36 actually ships.
- Milestone 36's own `projects/25-planning-agent/src/task_decomposer.py`
  module docstring — read closely for its own documented, named limitation
  ("What is RAG and summarize chunking" not splitting), which this
  milestone's `decomposer_openers_prompt` v2 is built to verifiably close,
  rather than inventing an untested, hypothetical improvement.
- Milestone 8's own `projects/08-local-llm-generation/src/answer_generator.py`
  and `llm_client.py` — read to confirm `ExtractiveAnswerGenerator`'s exact
  shipped constructor defaults before registering them as this milestone's
  "v1", and to confirm the existing `LLMClient` abstraction already
  separates "which generation backend" from "how the RAG pipeline calls it"
  — exactly the seam a model-version registry is meant to sit behind.

## 2026-12-23 (AM) — Milestone 40 (API layer for the Phase 3 agent)

- Milestone 37's own `projects/26-agent-memory/src/conversational_agent.py`
  and Milestone 38's own `projects/27-agent-observability/src/
  observable_agent.py` — read side by side to find the *same* underlying
  seam (`build_default_planning_agent(tools, max_retries)` accepting
  caller-supplied tools) each milestone already used for a different
  purpose, confirming the two could be chained without editing either.
- Milestone 23's own `projects/23-agent-error-recovery/src/recovery_graph.py`
  (`build_default_recovery_agent_graph`) and Milestone 36's own
  `projects/25-planning-agent/src/planning_agent.py`
  (`PlanningAgent.__init__(graph=...)`) — read to confirm `PlanningAgent`
  accepts a pre-built graph directly, the exact seam
  `build_default_planning_agent` sits on top of and the one this
  milestone's `TracedConversationalAgent` relies on transitively.
- [Python docs: the import system — module caching](https://docs.python.org/3/reference/import.html#the-module-cache) —
  re-read while diagnosing the real `ImportError: cannot import name
  'create_app' from 'app'` this session hit, to confirm (not assume) that
  `sys.modules` is keyed by bare module name process-wide regardless of
  `sys.path` search order — the exact mechanism behind the real
  `agent_access.py`/`app.py`/`api_schemas.py` name collision this
  milestone found and fixed by renaming its own new modules.
- Flask's own [`test_client()` docs](https://flask.palletsprojects.com/en/latest/testing/) —
  re-confirmed the same real-request-through-real-routing testing
  approach Milestones 3/19/25 already use (no mocked view functions) is
  the right tool for asserting on this project's new session-based routes
  end to end.

## 2026-12-23 (PM) — Milestone 41 (AWS event-driven pipeline: Lambda-style + SQS)

- [AWS Lambda Developer Guide: Using Lambda with Amazon SQS](https://docs.aws.amazon.com/lambda/latest/dg/with-sqs.html) —
  read to confirm the real semantics `event_source_mapping.py` reproduces:
  an SQS-triggered Lambda's batch item is only removed from the queue once
  the function returns successfully for it, and a failure leaves the item
  to become visible again after the queue's own visibility timeout — the
  real mechanism this project's `EventSourceMapping.poll_once()` models
  (delete-on-success, leave-on-failure) rather than inventing a different
  retry scheme.
- [AWS Lambda Developer Guide: Lambda function invocation types & context object](https://docs.aws.amazon.com/lambda/latest/dg/csharp-context.html) —
  re-read (language-API-agnostic for the fields that matter) to confirm
  the real shape of `context.function_name`/`context.aws_request_id`/
  `context.get_remaining_time_in_millis()`, which `lambda_emulator.
  LambdaContext` mirrors directly rather than inventing field names.
- [AWS Lambda API Reference: Invoke](https://docs.aws.amazon.com/lambda/latest/dg/API_Invoke.html) —
  confirmed the real invoke HTTP path (`POST /2015-03-31/functions/
  <FunctionName>/invocations`) and that a handler-level failure returns
  HTTP 200 with an `X-Amz-Function-Error`/`FunctionError` indicator rather
  than a 4xx/5xx status — directly informed `lambda_http_emulator.py`'s
  route and its 200-with-`FunctionError` vs. 404-for-unknown-function
  distinction, tested explicitly in `tests/test_lambda_http_emulator.py`.
- Milestone 26's own `projects/15-aws-sqs-ingestion-queue/src/
  ingestion_queue_workflow.py` — re-read specifically for its documented
  "redrive before receive, not after" ordering and the reasoning behind
  it, reused verbatim (not reinvented) in this project's own
  `EventSourceMapping.poll_once()`.

## Milestone 42: GCP event-driven pipeline (Pub/Sub + Cloud Functions)

- [Google Cloud Pub/Sub: Subscriber overview — pull subscriptions, ack
  deadlines, and acknowledgment](https://cloud.google.com/pubsub/docs/subscriber) —
  confirmed the real pull/ack/nack contract (`ack_id`, ack deadline
  extension, explicit negative acknowledgment) that
  `pubsub_emulator.Subscription.pull/ack/nack` models directly.
- [Google Cloud Pub/Sub: Dead letter topics](https://cloud.google.com/pubsub/docs/handling-failures#dead_letter_topic) —
  confirmed `maxDeliveryAttempts` is tracked per-subscription (not
  per-queue) and that the dead-letter target is an ordinary topic, not a
  special resource type — directly informed `DeadLetterPolicy` taking a
  plain `Topic` instance and `test_dead_letter_policy_forwards_after_
  max_delivery_attempts` asserting it can be pulled from with a normal
  subscription.
- [Google Cloud Pub/Sub: At-least-once delivery and ordering](https://cloud.google.com/pubsub/docs/subscriber#at-least-once-delivery) —
  confirmed Pub/Sub's documented at-least-once (not exactly-once-by-
  default) guarantee, the same reasoning this project's module docstrings
  use to justify why a handler must not swallow a malformed event rather
  than silently dropping it.
- [Google Cloud Functions (2nd gen): Write Pub/Sub functions](https://cloud.google.com/functions/docs/calling/pubsub) —
  confirmed the real CloudEvent `.data` shape a Pub/Sub-triggered function
  receives (`{"message": {"data": "<base64>", "attributes": ..., 
  "messageId": ..., "publishTime": ...}, "subscription": ...}`) and that
  `message.data` is base64-encoded on arrival — directly informed
  `cloud_function_emulator.build_cloud_event`/`decode_pubsub_message_data`
  and the dedicated round-trip test for that encoding step.
- [CloudEvents specification v1.0](https://github.com/cloudevents/spec/blob/v1.0.2/cloudevents/spec.md) —
  confirmed the `id`/`source`/`type`/`time` envelope fields Google Cloud
  Functions' CloudEvent implementation carries, modeled in
  `CloudEventContext`.
- [Google Cloud Pub/Sub: Quotas and limits — dead letter policy](https://cloud.google.com/pubsub/quotas#resource_limits) —
  confirmed real GCP enforces `maxDeliveryAttempts` between 5 and 100;
  noted honestly in `pubsub_emulator.py`'s module docstring that this
  emulator does not enforce that GCP-side quota minimum since it is a
  provisioning/validation detail, not a mechanical one, and tests use
  smaller values (2-3) specifically to keep dead-letter walkthroughs fast
  and deterministic.
- Milestone 41's own `projects/30-agent-event-pipeline/src/
  agent_turn_events.py` — re-read and reused **unchanged**
  (`build_agent_turn_event`/`parse_agent_turn_event`) via
  `agent_gcp_access.py`, specifically to demonstrate that a well-designed
  event payload is cloud-agnostic and only the transport envelope around
  it needs to differ between AWS and GCP.

### Milestone 43 — Agent prompt-injection defense
- [OWASP Top 10 for LLM Applications — LLM01: Prompt Injection](https://owasp.org/www-project-top-10-for-large-language-model-applications/) —
  the taxonomy (direct vs. indirect injection) `injection_detector.py`'s
  six `InjectionCategory` values and this project's README are built
  around; confirmed this is still the current, actively maintained
  industry-standard framing for the risk this milestone targets.
- [Simon Willison, "Prompt injection: what's the worst that can happen?"](https://simonwillison.net/2023/Apr/14/worst-that-can-happen/) —
  the plain-language explainer that directly informed this project's
  "direct vs. indirect" framing and the choice to build a dedicated
  indirect-injection test (`test_output_scanner.py`) against a real
  poisoned vector store rather than only testing the input side.
- [Microsoft Learn — Azure AI Content Safety, "Prompt Shields" / jailbreak detection](https://learn.microsoft.com/azure/ai-services/content-safety/concepts/jailbreak-detection) —
  confirmed that a signature/heuristic layer like this project's
  `injection_detector.py` is a real, standard production first line of
  defense (not a toy), used directly to write this project's "Honest scope
  note" rather than overselling the detector as a complete solution.
- Milestone 17's own `projects/07-vector-db-chunks/data/eval_queries.py`
  (`EVAL_QUERIES`) — reused verbatim as this project's `BENIGN_QUESTIONS`
  false-positive-check set (via `tests/payloads.py`), so the "0 false
  positives" claim is measured against questions this repo already
  treats as its canonical in-domain examples, not a set written to make
  the detector look good.
- Milestone 30's own `projects/19-phase2-rag-capstone/src/
  capstone_pipeline.py` (`process_ingestion_queue`) — read closely to
  reuse its exact "embed with the already-fitted embedder, append to the
  already-open collection" runtime-ingestion pattern
  (`pipeline._embedder.encode(...)` + `pipeline._collection.add(...)`) for
  `test_output_scanner.py`'s malicious-document injection tests, so the
  indirect-injection proof-of-vulnerability uses the same code path a real
  ingested document would actually go through, not an invented shortcut.

### Milestone 44 — Load/stress test of the agent API
- [Werkzeug documentation — "Application Deployment" / dev server caveats](https://werkzeug.palletsprojects.com/en/stable/serving/) —
  confirmed Werkzeug's own `make_server`/`run_simple` dev server is
  explicitly documented as single-process and not meant for production
  traffic, which is what this project's measured throughput plateau
  (rather than linear scaling with concurrency) turned out to match —
  used to write the README's honest "is this a bug?" interpretation
  rather than reporting the plateau as an unexplained number.
- [k6 documentation — "Thresholds" and percentile metrics](https://grafana.com/docs/k6/latest/using-k6/metrics/reference/) —
  confirmed nearest-rank percentiles (p50/p90/p95/p99) are the standard
  vocabulary real load-testing tools report by default, which is why
  `metrics.percentile()` implements that exact method rather than
  linear-interpolation percentiles, so this project's numbers are
  directly comparable to what a reader would see from a real tool like
  k6 or wrk.
- [Python docs — `socket.bind(('', 0))` idiom for picking a free port](https://docs.python.org/3/library/socket.html) —
  the standard-library-documented technique `live_server.py`'s
  `_pick_free_port()` uses to find an unused localhost port before
  handing it to Werkzeug's real dev server.
- Milestone 40's own `agent_api_app.py` and `test_app.py` — read closely
  to confirm `/health` is deliberately exempt from the rate limiter
  (so monitoring is never itself rate-limited), which is why this
  project's dedicated rate-limit scenario uses `calculator_workload`
  (which does hit `/sessions`) rather than the cheaper health-check
  workload -- a health-check burst could never produce a single real 429
  no matter how low the configured limit, and would have silently tested
  nothing.

### Milestone 45 — Phase 3 capstone (combined, secured, registry-driven LangGraph agent service)
- [LangGraph documentation — "Graphs" concept guide](https://langchain-ai.github.io/langgraph/concepts/low_level/) —
  confirmed a graph's nodes can themselves invoke other, independently
  compiled graphs/runnables (the real-world basis for LangGraph's
  sub-graph support), which is what this project's own docstring calls a
  "graph of graphs" when describing why `converse` delegates into
  Milestone 34's separately-compiled recovery graph rather than
  re-expressing its nodes inline.
- [OWASP Top 10 for LLM Applications — LLM01: Prompt Injection](https://owasp.org/www-project-top-10-for-large-language-model-applications/) —
  re-consulted (first used by Milestone 43) to confirm direct prompt
  injection (an attacker's instruction embedded in the user-facing input
  channel itself) is a distinct, named category from indirect injection
  (via a retrieved document) — the distinction this milestone's
  `security_gate` (direct, message-level) and `RegistryDrivenRagTool`'s
  output scan (indirect, document-level) are each built to cover.
- Milestone 39's own `versioned_components.py` and `component_versions.py`
  — read closely to confirm `build_answer_generator()`/`build_decomposer()`
  already returned real, usable objects/functions from a resolved
  registry version (not just metadata) — the exact, pre-existing seam
  this milestone's `RegistryDrivenRagTool`/`RegistryPlanningAgent` needed
  to actually wire a resolved version into live pipeline/decomposition
  behavior, rather than inventing a new resolution mechanism.
- Milestone 34's own `recovery_graph.py` and Milestone 43's
  `sanitizing_tool.py` — read closely side by side to confirm the exact
  attribute mismatch (`ToolResult.output` vs. `GuardedToolResult` having
  no `.output` at all) that `security_guarded_tool.py`'s adapter exists
  to bridge, and to confirm adapting at the call-result boundary (rather
  than editing either existing class) was sufficient to preserve both
  milestones' own test suites unchanged.

## 2026-12-26 (AM) — Milestone 46 (Phase 4 capstone design doc)

- [Mermaid flowchart syntax](https://mermaid.js.org/syntax/flowchart.html) —
  used for the capstone architecture diagram; verified to actually render
  (not just parse as a fenced code block) with the locally-installed `mmdc`
  CLI before committing.
- [Architecture Decision Records (ADR) concept](https://adr.github.io/) —
  the general practice this design doc's "Decisions and trade-offs" and
  "What could go wrong" sections are modeled on: writing down *why* a
  choice was made and what was rejected, not just the choice itself, so a
  future session doesn't silently re-litigate it.
- Internal: `projects/34-phase3-langgraph-capstone/` (Milestone 45) — the
  direct precedent for this design doc's in-process tool-composition
  decision; `RegistryDrivenRagTool` already proved that pattern works at
  this scale, which is why Milestone 46 extends it rather than proposing
  HTTP-based tool calls.

## 2026-12-27 (AM) — Milestone 48 (Capstone build part 2: real RAG wiring)

- [`importlib.util` — "Importing a source file directly"](https://docs.python.org/3/library/importlib.html#importing-a-source-file-directly) —
  the standard-library recipe used to load Milestone 34's
  `registry_rag_tool.py` by explicit file path (`spec_from_file_location`
  + `module_from_spec` + `exec_module`), specifically to avoid putting
  Milestone 34's `src/` directory on `sys.path` and silently shadowing
  this project's own same-named `capstone_access.py`/`capstone_graph.py`.
- [Python docs — "The Import System: searching"](https://docs.python.org/3/reference/import.html#the-module-cache) —
  explains why `sys.modules` is checked *before* `sys.path`, which is the
  exact mechanism this project relies on for `registry_rag_tool.py`'s own
  `from capstone_access import (...)` to resolve to this project's module
  while that module is still mid-import.
- Internal: `projects/34-phase3-langgraph-capstone/src/registry_rag_tool.py`
  (Milestone 45) — the tool class reused byte-for-byte this session; its
  own module docstring and `tests/test_registry_rag_tool.py` were read
  directly as the reference for how to construct and call it correctly
  (registry-resolved `answer_generator`, `ToolResult` contract, output
  scanning before return).

## 2026-12-27 (PM) — Milestone 49 (Capstone build part 3: agent/planning layer wiring)

- Internal: `projects/34-phase3-langgraph-capstone/src/capstone_planning_agent.py`
  (Milestone 45) — `RegistryPlanningAgent`, reused byte-for-byte this
  session (loaded the same `importlib.util` explicit-file-path way as
  Milestone 48's `registry_rag_tool.py`, for the same
  `capstone_access.py`/`capstone_graph.py` module-name-collision reason).
- Internal: `projects/25-planning-agent/src/planning_agent.py` and
  `task_decomposer.py` (Milestone 36) — the single-sub-task pass-through
  contract (`PlanningAgent.run()`'s docstring) is what makes it safe for
  `_act_calculate` to delegate a plain, non-multi-step `calculate` message
  to the agent/planning layer and still get byte-identical behavior to a
  direct tool call.
- Internal: `projects/26-agent-memory/src/conversational_agent.py`
  (Milestone 37) — `ConversationalAgent.send()`'s `_resolve()`/
  `_missing_context_reply()` read directly to understand exactly which
  phrasings its "that"/"it" memory resolution recognizes, which is what
  surfaced the real, documented routing-gap finding this session (a bare
  "multiply that by 2" follow-up never reaches the agent/planning layer
  because `routing.classify_route` sends it to `chitchat` first).
- [Real Python — "Python's `functools.lru_cache`" is *not* used here,
  but the general "lazy singleton" pattern](https://en.wikipedia.org/wiki/Lazy_initialization) —
  the reasoning behind making `CapstoneGraphDeps.conversational_agent`
  a lazily-built, cached field instead of a dataclass `default_factory`,
  so a test double with no real `.spec` (`_FailingRagTool`) never has to
  satisfy the agent/planning layer's tool contract.
- [MLflow — "Concepts" (Model Registry & Tracking)](https://mlflow.org/docs/latest/concepts.html) —
  read for Milestone 52 the same way it was checked (and found not
  installed/installable in this network-off environment) for Milestone 5:
  the real-world shape of a "model registry" (staging vs. production
  stages, explicit promotion/rollback) and a "run" (params/metrics/git
  commit per execution) that `ModelVersionRegistry`/`ExperimentTracker`'s
  hand-rolled stand-ins are deliberately shaped to match, so a future
  session with network access could swap in the real library behind the
  same call sites.
- Internal: `projects/01-classical-ml-pipeline/src/experiment_tracking.py`
  (Milestone 5) — read directly (not just its README) to confirm
  `CapstoneRunTracker` could reuse its exact SQLite-table-plus-JSONL-
  mirror shape and `get_git_commit_hash()`'s non-raising contract, and to
  find `get_best_run()`'s real ranking semantics (`ORDER BY best_roc_auc
  DESC LIMIT 1`) — the query `capstone_component_versions.py`'s
  `resolve_diagnosis_model_artifact()` relies on to pick a real, honest
  `diagnosis_model` version.
- [Docker docs — "Dockerfile reference"](https://docs.docker.com/reference/dockerfile/) and
  [Docker Compose docs — "Compose file reference"](https://docs.docker.com/reference/compose-file/) —
  read for Milestone 53 to confirm `HEALTHCHECK`'s exact retry/start-period
  semantics and `docker-compose.yml`'s `build.context`/`build.dockerfile`
  fields (needed here specifically because the build context is the repo
  root, not the project directory — see Milestone 30's own
  `19-phase2-rag-capstone/Dockerfile` for the precedent this reuses).
- Internal: `projects/01-classical-ml-pipeline/service/middleware.py` and
  `service/logging_config.py` (Milestones 12/14) — read directly to
  confirm `RateLimiter`'s constructor signature (`max_requests`,
  `window_seconds`, `clock`) and `configure_logging`'s exact
  stream/level parameters before reusing both unchanged in
  `capstone_service/app.py` — the same two modules Milestone 40's agent
  API already reused once; this is their third reuse, not a copy.
- Internal: `projects/19-phase2-rag-capstone/Dockerfile` and
  `docker-compose.yml` (Milestone 30) — read directly as the precedent
  for "build from the repo root because sibling projects are imported as
  flat `src/` modules," and for the exact wording of the "no reachable
  Docker daemon in this sandbox" honesty note this milestone's own
  Dockerfile extends.
- [AWS docs — "Checking object integrity" (S3 ETag/content-hashing
  semantics)](https://docs.aws.amazon.com/AmazonS3/latest/userguide/checking-object-integrity.html) —
  read for Milestone 54 to confirm that a real S3 ETag is MD5-of-the-body
  only for a non-multipart `PUT` (and not a general-purpose integrity
  hash for multipart uploads), which is exactly why
  `capstone_artifact_storage.py` keeps its own explicit SHA-256 record
  instead of relying on the emulator's ETag as a drop-in substitute.
- [Google Cloud docs — "Cloud Functions: Write Pub/Sub triggered
  functions"](https://cloud.google.com/functions/docs/calling/pubsub) —
  read for Milestone 54 (re-confirming what Milestone 42's own README
  already documented) to verify the real `CloudEvent.data.message.data`
  base64-encoding behavior `capstone_event_notifier.py`'s
  `_aggregate_turn_event` decodes, and that an unhandled exception in a
  2nd-gen Pub/Sub-triggered function is a real, documented delivery
  failure (the basis for this module's nack-then-re-raise behavior).
- Internal: `projects/04-aws-s3-storage-workflow/src/storage.py` (Milestone
  4/10) and `projects/31-agent-gcp-event-pipeline/src/pubsub_emulator.py` /
  `cloud_function_emulator.py` (Milestone 31/42) — read directly, then
  loaded by file path (`importlib.util.spec_from_file_location`) rather
  than imported via `sys.path`, to confirm each module is fully
  self-contained (no sibling-module imports within its own project)
  before reusing it unchanged from `projects/36-capstone-service/src/
  capstone_artifact_storage.py`/`capstone_event_notifier.py` — the same
  file-path-loading fix Milestone 48 already established for
  `registry_rag_tool.py`, applied here pre-emptively to avoid a second
  `src`-package-name collision.

### Milestone 55 — Capstone performance & cost-awareness pass
- [AWS EC2 On-Demand Pricing](https://aws.amazon.com/ec2/pricing/on-demand/) —
  source for the `t3.medium` on-demand compute figure in the README's
  cost table; explicitly flagged there as approximate/subject to change,
  to be re-verified against this live page before anyone budgets a real
  deployment.
- [Google Compute Engine Pricing](https://cloud.google.com/compute/all-pricing) —
  the GCP equivalent source, for the `e2-medium` figure.
- [AWS S3 Pricing](https://aws.amazon.com/s3/pricing/) and
  [Google Cloud Storage Pricing](https://cloud.google.com/storage/pricing) —
  confirmed per-GB-month storage pricing is low enough that backing up a
  few-MB `.joblib` file (Milestone 54's own artifact-storage integration)
  rounds to under $0.01/month, i.e. genuine noise next to the compute
  line item.
- [AWS Lambda Pricing](https://aws.amazon.com/lambda/pricing/) and
  [Google Cloud Functions Pricing](https://cloud.google.com/functions/pricing) —
  confirmed both providers' free-tier invocation ceilings (roughly 1M and
  2M free invocations/month respectively) comfortably cover this
  project's real measured per-turn event-aggregation volume (Milestone
  54's GCP half), used to justify treating that line item as "within free
  tier" rather than guessing a dollar figure for it.
- [Google Cloud Pub/Sub Pricing](https://cloud.google.com/pubsub/pricing) —
  confirmed the 10 GiB/month free tier comfortably covers this project's
  small, sub-KB-per-message turn-event volume.
- Internal: `projects/36-capstone-service/reports/capstone_load_test_report.json`
  (this session's own output) — every usage-based cost-table line item in
  the README is sized against these real measured request numbers, not
  invented traffic figures; re-read directly before writing the cost
  analysis rather than estimated from memory of running the benchmark.
- Internal: `projects/33-agent-api-load-test/src/live_server.py`/
  `metrics.py`/`load_generator.py` (Milestone 44) — read closely, then
  reused unchanged (`metrics.py`/`load_generator.py`) or adapted
  (`live_server.py`'s technique, not its code, since its `create_app`
  call is hardcoded to a different project's app) for this milestone's
  own `capstone_live_server.py`.

## 2027-01-01 (AM) — Milestone 58 (Interview-prep consolidation)

- [GitHub: Markdown heading anchors (github-slugger behavior)](https://github.com/Flet/github-slugger) —
  reference for how GitHub derives a heading's `#anchor` link (lowercase,
  strip punctuation except hyphens/underscores, spaces to hyphens, dedupe
  repeats with a `-1`/`-2` suffix). Used to write `scripts/build_interview_prep.py`'s
  `slugify`/`unique_anchor` helpers so `INTERVIEW_PREP.md`'s table-of-contents
  links actually resolve on GitHub instead of guessing at the format.
- Internal: every `projects/*/README.md`'s own "Interview prep" section — the
  entire source material for this milestone; re-read fresh via a real parse
  of each file's Markdown heading structure (not from memory or an earlier
  session's notes) to build the consolidated file.
