# Project 04 — AWS S3 Storage Workflow (emulated)

**Milestone 10** on the program `ROADMAP.md`: "AWS fundamentals project #1: an
S3-style storage workflow against LocalStack (free, local AWS emulation) —
upload/list/retrieve artifacts from Milestone 3's model, with tests against
the emulator, document clearly that it's emulated, not a real billed AWS
account."

## What this is, in plain language

Amazon S3 is a cloud "file storage" service: you create a **bucket** (like a
top-level folder), then **put** (upload), **get** (download), **list**, and
**delete** objects (files) inside it, each identified by a **key** (its path
inside the bucket, e.g. `models/my-model.joblib`). Almost every real-world
ML/data engineering job eventually needs to read training data from, or write
model artifacts to, something shaped like S3 — it's one of the most common
building blocks in the field.

This project builds a small, real, working version of that whole workflow —
create a bucket, upload Project 01's actual trained model files into it,
list what's in the bucket, download each file back, and mathematically prove
(via a SHA-256 hash comparison) that what came back is byte-for-byte
identical to what went in — using **only free, local tools**, no AWS account,
no credit card, nothing billed.

## Toolchain substitution — documented honestly, same discipline as every prior milestone

The roadmap calls for **LocalStack** (a tool that runs a fake-but-compatible
AWS inside a Docker container) plus **boto3** (AWS's official Python SDK, the
normal way anyone actually talks to S3 or LocalStack). Checked first, before
assuming either was unavailable, per this program's standing rule:

```
$ python3 -c "import boto3"
ModuleNotFoundError: No module named 'boto3'
$ pip show localstack
WARNING: Package(s) not found: localstack
```

This account's Bash network access is off, so installing either was refused
for real, not assumed:

```
$ pip install localstack
...
ERROR: Could not find a version that satisfies the requirement localstack (from versions: none)
ERROR: No matching distribution found for localstack
```

Docker itself *is* installed here (as it was for Milestone 4), and its daemon
can be started manually the same way Milestone 4 did
(`dockerd --iptables=false`). But LocalStack ships only as a container image,
and this account's network allowlist doesn't include Docker Hub either —
confirmed with a real pull attempt, not assumed:

```
$ docker pull localstack/localstack:latest
Error response from daemon: failed to resolve reference "docker.io/localstack/localstack:latest":
failed to do request: Head "https://registry-1.docker.io/v2/localstack/localstack/manifests/latest":
Forbidden (agent proxy: no rule or network setting allows this host)
```

So **both** halves of the intended stack (the LocalStack server and the
boto3 client) are unavailable here, for the same root cause as every prior
milestone's substitution (Flask instead of FastAPI, SQLite instead of MLflow,
a from-scratch numpy index instead of FAISS/Chroma): no outbound network
access to PyPI or to container registries in this sandboxed account.

**What was built instead**, using only what's already installed
(`Flask`, `requests`, already proven out in Milestones 3–4):

1. **`src/storage.py` — `S3Storage`**: a real filesystem-backed object
   store implementing S3's actual semantics (buckets, keys, prefixes,
   ETags as MD5 hashes exactly like real S3 computes them for
   non-multipart uploads, metadata that survives a process restart).
2. **`src/s3_emulator.py`**: a small Flask HTTP server exposing that store
   over real HTTP routes shaped like the S3 REST API (`PUT /<bucket>`,
   `PUT/GET/HEAD/DELETE /<bucket>/<key>`, etc.) — this stands in for the
   LocalStack *server* half.
3. **`src/s3_client.py` — `S3Client`**: a small `requests`-based client
   whose **method names and keyword arguments are deliberately identical
   to boto3's real S3 client** (`create_bucket(Bucket=...)`,
   `put_object(Bucket=, Key=, Body=, ContentType=)`,
   `get_object(Bucket=, Key=)` returning a dict with a `Body` you `.read()`,
   `list_objects_v2(Bucket=, Prefix=)`, etc.) — this stands in for the
   boto3 *client* half.

Because the client's call shape is a deliberate copy of boto3's, **the
workflow code that actually does the work (`src/workflow.py`,
`scripts/upload_model_artifacts.py`) is written exactly the way it would be
written against real boto3 + real LocalStack.** If a future environment has
real network access, the swap is: `pip install boto3`, start real
`localstack start`, and replace the one line that constructs `S3Client(...)`
with `boto3.client("s3", endpoint_url="http://localhost:4566")`. Nothing else
in `workflow.py` would need to change — same `Bucket=`/`Key=`/`Body=` calls,
same `["Body"].read()` pattern for reading a downloaded object back.

**This is emulated storage, not a real or billed AWS account.** No AWS
credentials, no AWS account, and no real S3 bucket are used anywhere in this
project. Everything lives on this machine's local disk under
`s3-data/` (gitignored — it's test/demo output, not source).

## Architecture

```mermaid
flowchart TB
    subgraph workflow["Workflow script (scripts/upload_model_artifacts.py)"]
        W[workflow.upload_artifacts]
    end

    subgraph client_side["Client (boto3-shaped)"]
        C[S3Client<br/>create_bucket / put_object / get_object /<br/>list_objects_v2 / delete_object]
    end

    subgraph server_side["Emulated 'LocalStack' (this project)"]
        E[Flask app: s3_emulator.py<br/>REST routes mimicking the S3 API]
        S[S3Storage: storage.py<br/>bucket + object + metadata logic]
        FS[(Local filesystem<br/>s3-data/&lt;bucket&gt;/objects/&lt;key&gt;<br/>+ .metadata.json)]
    end

    P01[(Project 01 real artifacts<br/>models/*.joblib, reports/*.json)]

    P01 -- "read bytes from disk" --> W
    W -- "Bucket=, Key=, Body=" --> C
    C -- "real HTTP: PUT/GET/HEAD/DELETE" --> E
    E --> S
    S -- "read/write" --> FS
    E -- "JSON response + raw bytes" --> C
    C -- "{'Body': BytesIO(...), 'ETag': ...}" --> W
    W -- "SHA-256 local vs. retrieved" --> R[/reports/s3_workflow_report.json/]
```

## Implementation guide

### Run it

```bash
cd projects/04-aws-s3-storage-workflow

# 1. Run the real end-to-end workflow: starts a real local HTTP server on a
#    random free port, uploads Project 01's actual model + report files,
#    lists them back, downloads each one, verifies SHA-256 integrity, and
#    writes reports/s3_workflow_report.json.
python3 scripts/upload_model_artifacts.py

# 2. Or run the emulator as its own long-lived server and talk to it with curl:
python3 scripts/run_emulator.py --port 5100 --root ./s3-data
# in another terminal:
curl -X PUT http://127.0.0.1:5100/my-bucket
curl -X PUT --data-binary @README.md http://127.0.0.1:5100/my-bucket/readme.md
curl http://127.0.0.1:5100/my-bucket
curl http://127.0.0.1:5100/my-bucket/readme.md
```

### Run the tests

```bash
cd projects/04-aws-s3-storage-workflow
python3 -m pytest tests/ -v
```

### Key design decisions and trade-offs

- **Storage layer (`S3Storage`) is tested independently of the HTTP layer.**
  `tests/test_storage.py` exercises the filesystem logic directly (no
  Flask, no sockets); `tests/test_s3_emulator.py` exercises the HTTP routes
  via Flask's in-process test client; `tests/test_s3_client.py` and
  `tests/test_workflow.py` go one level further and spin up a **real** HTTP
  server (`werkzeug.serving.make_server` on a real socket, a real free
  port) and talk to it over genuine TCP — the same "don't just trust the
  test harness" discipline Milestone 4's Docker smoke test used for the
  Flask service. This separation means a bug can be isolated to exactly one
  layer instead of needing to debug the whole HTTP stack every time.
- **The client's method signatures copy boto3's on purpose**, even though
  that means slightly more ceremony (`Bucket=`, `Key=`, `Body=` as explicit
  keyword args rather than positional convenience params) than a from-scratch
  design would naturally produce. The entire point of this project is
  demonstrating the AWS storage **workflow pattern**, so the code that
  implements that pattern (`workflow.py`) needed to be realistic, not just
  functional.
- **ETags are real MD5 hashes of the object body**, exactly matching how
  real S3 computes ETags for ordinary (non-multipart) uploads — so the
  integrity-verification pattern demonstrated here (compare a retrieved
  object's hash against what you expect) is the same pattern that works
  against real S3, not an emulator-only trick.
- **Metadata is a JSON sidecar file per bucket, not a database.** A real S3
  (or LocalStack) keeps a much richer internal catalog; a flat JSON file is
  enough to prove persistence-across-restart (tested explicitly in
  `test_metadata_persists_across_a_fresh_storage_instance`) without building
  more machinery than this milestone needs.
- **Not implemented** (explicitly out of scope, to keep this honest about
  what it is): multipart upload, object versioning, bucket policies/ACLs,
  presigned URLs, and the real S3 XML response format (this emulator
  returns JSON — acceptable since nothing here claims to be
  wire-compatible with the real AWS SDK, only workflow-compatible with how
  `boto3`'s Python API is *called*).

## Real test results

```
$ python3 -m pytest tests/ -v
...
47 passed in 7.94s
```

47/47 tests pass: 16 on the storage layer (bucket/object CRUD, validation,
prefix filtering, restart-persistence), 15 on the Flask HTTP layer (every
route, every documented error code), 8 on the boto3-shaped client against a
**real** HTTP server, and 4 end-to-end tests that upload Project 01's actual
`.joblib`/`.json` files, confirming prefix-filtered listing, idempotent
bucket creation on a retried upload, and — crucially — a test that
deliberately tampers with a retrieved payload to prove the integrity check
would actually catch real corruption rather than always reporting "OK".

## Real demonstration run

```
$ python3 scripts/upload_model_artifacts.py
Started real S3-emulator HTTP server at http://127.0.0.1:42567
Uploading 4 real artifact(s) from .../projects/01-classical-ml-pipeline ...

Listing objects back from the bucket over real HTTP:
  - project-01-artifacts/hyperparameter_search.json
  - project-01-artifacts/logistic_regression.joblib
  - project-01-artifacts/random_forest.joblib
  - project-01-artifacts/results.json

Integrity check (SHA-256 of local file vs. retrieved bytes):
  [OK] project-01-artifacts/logistic_regression.joblib (3905 bytes, etag=cf4e04ff6ffc68160ac866c1704fdc78)
  [OK] project-01-artifacts/random_forest.joblib (596881 bytes, etag=3f188f8648ad07d495c9caadfeec6bfc)
  [OK] project-01-artifacts/results.json (946 bytes, etag=6a5520ccf24dc994b5ffd9ce0ba5ff97)
  [OK] project-01-artifacts/hyperparameter_search.json (2201 bytes, etag=a2bec75530c3caa461bb6cc865438a0c)

PASS: all artifacts uploaded, listed, retrieved, and verified byte-for-byte.
```

All four of Project 01's real trained-model and report files round-tripped
through the emulated bucket with matching SHA-256 hashes, including a
596KB binary `.joblib` file — not just small text fixtures.

## Interview prep

**Q1: Walk me through what happens when you call `s3.put_object(Bucket=..., Key=..., Body=...)` against real S3.**
> The SDK signs the request (SigV4), sends an HTTP PUT to the bucket's
> endpoint with the key as the path and the body as the request payload, and
> S3 durably writes the object and returns an ETag (an MD5 hash of the
> content for a simple PUT) you can use to verify integrity. I built a local
> emulator that implements exactly that contract — PUT with a body, get an
> ETag back, GET returns the same bytes — specifically so the client code I
> wrote matches the real call shape: `Bucket=`, `Key=`, `Body=`, reading the
> response's `ETag`.

**Q2: Why does an object's "key" matter more than people think, and why do folders in S3 feel fake?**
> S3 doesn't actually have directories — a key like `models/v2/model.joblib`
> is just one flat string with slashes in it; the console *renders* it as
> folders by splitting on `/`, but there's no real directory object backing
> it. I implemented that literally: my storage layer nests files on disk
> using the key as a path, and prefix-based listing (`list_objects_v2(Prefix=...)`)
> is just a string-prefix filter over the full key, not a real directory
> traversal.

**Q3: How do you verify that a file you downloaded from object storage wasn't corrupted in transit?**
> Compare a hash of the downloaded bytes against a hash you trust — either
> one you computed before uploading, or the ETag the service gives you (for
> a non-multipart upload, S3's ETag is literally the MD5 of the body, so you
> can compare directly). I do exactly this in the workflow: SHA-256 the
> local file before upload, SHA-256 the retrieved bytes after download, and
> fail loudly if they don't match. I even wrote a test that intentionally
> tampers with the retrieved bytes to prove that check isn't a no-op.

**Q4: Why didn't you just use boto3 and LocalStack directly, and how do you know your substitute is actually representative?**
> I checked first — neither `boto3` nor `localstack` were installed, and
> this sandboxed account has no outbound network access to PyPI or to
> Docker Hub, so I couldn't install or pull either one; I confirmed both
> failures with real commands rather than assuming. Rather than fake a
> description of a LocalStack integration I couldn't run, I built a real,
> tested HTTP server and client and deliberately copied boto3's exact method
> signatures for the client, so the actual business logic (the upload/list/
> retrieve/verify workflow) is unchanged if you swap in the real SDK and a
> real LocalStack container later — the only thing that would change is one
> line constructing the client.

**Q5: What's the difference between an application-level health check and proving your integration actually works end-to-end?**
> A health check only proves a process is alive and responding; it doesn't
> prove the actual data path works. That's why my test suite doesn't stop at
> hitting `/health` — the integration tests spin up a real HTTP server on a
> real socket (not just Flask's in-process test client) and run the *same*
> client code the production script uses against it, then verify the
> returned bytes are byte-identical to what was uploaded via a hash
> comparison. That's the same "prove it over a real connection, not just
> inside the test harness" standard I used for Milestone 4's Docker smoke
> test.

**Q6: If you had real AWS access, what would you change architecturally, not just swap a client for?**
> A few things: real S3 has no process-wide lock on my `.metadata.json`
> sidecar file, so I'd rely on S3's own strong read-after-write consistency
> instead of hand-rolled metadata; I'd add retry/backoff with exponential
> jitter for throttling (my emulator never throttles); I'd consider
> multipart upload for anything over a few hundred MB, which my emulator
> deliberately doesn't implement; and I'd move from "list keys by prefix in
> one call" to paginated listing, since `list_objects_v2` on real S3 caps
> at 1,000 keys per page and requires a continuation token for more.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. `cd projects/04-aws-s3-storage-workflow` and run
   `python3 -m pytest tests/ -v` — confirm you see the same `47 passed`.
2. Run `python3 scripts/upload_model_artifacts.py` yourself and open the
   generated `reports/s3_workflow_report.json`. Find the `etag` field for
   `random_forest.joblib` — it should be a 32-character hex string. That's
   a real MD5 hash of the model file's bytes, the same way real S3 computes
   ETags.
3. Open `tests/test_workflow.py` and read
   `test_upload_artifacts_detects_a_corrupted_retrieval`. In your own words
   (1–2 sentences), explain what this test is actually proving, and why a
   workflow that only checks "did the upload return 200 OK" wouldn't catch
   the kind of bug this test simulates.

Report back in chat what you found for #2 and #3 — that's what gets logged
in `LEARNING_VERIFICATION.md` as actually verified by you.
