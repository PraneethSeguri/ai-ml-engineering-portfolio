# Project 05 — GCP Cloud Storage Workflow (emulated)

**Milestone 11** on the program's `ROADMAP.md`: "GCP fundamentals project #1: an
equivalent small workflow using GCP's free tier or a local emulator, chosen based
on what's genuinely free with no billing enabled."

---

## What this is, in plain language

Google Cloud Storage (GCS) is Google's equivalent of Amazon S3 — a place to store
files ("blobs") in logical containers ("buckets") and fetch them back over HTTP,
the way most real ML systems store trained models, datasets, and reports so other
services (or other people) can get at them without SSH-ing into a box.

This project does the same real exercise as Milestone 10 (Project 04, AWS S3) but
against GCS instead: it takes Project 01's actual trained model files
(`logistic_regression.joblib`, `random_forest.joblib`) and its report files
(`results.json`, `hyperparameter_search.json`), uploads them to a bucket, lists
them back, downloads each one, and proves — with a real SHA-256 hash comparison,
not just "the HTTP call returned 200" — that what comes back out is byte-for-byte
identical to what went in.

It is **not a repaint of Project 04**. GCS and S3 are both "object storage," but
their actual object models differ in a way worth knowing for real interviews: GCS
identifies object versions with a strictly-increasing **generation number**, while
S3 identifies content with an **ETag** (a content hash with no ordering). This
project's emulator implements real GCS generation semantics — not just renamed S3
fields — and a demonstration run that proves it (see "Real demonstration run"
below).

## Toolchain substitution — documented honestly, same discipline as every prior milestone

The roadmap asks for "GCP's free tier or a local emulator, whichever is genuinely
free with no billing enabled." Here's exactly what was checked, in order, before
building a substitute:

**1. Is `google-cloud-storage` (the real Python client) already installed?**
```
$ python3 -c "import google.cloud.storage"
ModuleNotFoundError: No module named 'google.cloud'
```
Not installed. Is it installable?
```
$ pip install google-cloud-storage --dry-run
...
ERROR: Could not find a version that satisfies the requirement google-cloud-storage (from versions: none)
ERROR: No matching distribution found for google-cloud-storage
```
Real DNS failure to `pypi.org` — this account's Bash network access is off for
package installs, same root cause documented in every prior milestone (3, 5, 8, 9,
10).

**2. Are `gcloud`/`gsutil` (the real Google Cloud CLIs) available?** Yes — unlike
every prior milestone's toolchain check, these came pre-installed and
proxy-configured in this environment:
```
$ gcloud --version
Google Cloud SDK 570.0.0
...
$ gsutil --version
gsutil version: 5.37
```
This looked promising — real CLIs, no `pip install` needed. But two things block
using them for a real GCS workflow:
```
$ gcloud auth list
No credentialed accounts.
To login, run:
  $ gcloud auth login `ACCOUNT`

$ gcloud projects list
ERROR: gcloud crashed (ProxyError): ... Tunnel connection failed: 403 Forbidden
(agent proxy: no rule or network setting allows this host)
```
No credentials are configured (creating a real Google Cloud account/project is
explicitly out of scope for autonomous work — the standing instructions require
the human owner's direct action for any new account or credential setup), **and**
even with credentials, the agent proxy's network allowlist does not reach
`*.googleapis.com` (a real, confirmed 403, not assumed) — so real GCS API calls
would fail regardless. Both the "free tier" and the "needs billing-free setup"
paths are genuinely blocked here, not merely inconvenient.

**3. Is a local GCS emulator (e.g. `fake-gcs-server`) reachable?** That ships only
as a Docker image, and this account's network allowlist doesn't reach Docker Hub
either — the exact same constraint Milestone 10 hit trying to pull the real
`localstack/localstack` image.

**Conclusion:** rather than describe a real GCS integration that can't be run or
verified here, this project builds a real, tested, from-scratch GCS-shaped
substitute using only what's already installed (Flask, requests, werkzeug — the
same toolkit Milestone 10 used), with:
- a storage engine that implements GCS's *actual* object-identity model
  (generation numbers, base64-encoded MD5/CRC32C — not just S3's model with
  different names), and
- a client whose class/method shapes mirror the real `google-cloud-storage`
  library's object-oriented API (`Client` → `Bucket` → `Blob`), not a flat
  `boto3`-style kwarg client — see "Key design decisions" below for why that
  distinction matters.

**Future swap path:** if a future environment has real GCP credentials and network
access, only `src/gcs_client.py`'s `GCSClient` needs replacing with
`from google.cloud import storage; storage.Client()` — every caller
(`src/workflow.py`, `scripts/upload_model_artifacts.py`) is already written
against the real library's `Client`/`Bucket`/`Blob` method names and call shape.

## Architecture

```mermaid
flowchart TD
    subgraph "Project 01 (already built, Milestones 2-7)"
        A1[logistic_regression.joblib]
        A2[random_forest.joblib]
        A3[results.json]
        A4[hyperparameter_search.json]
    end

    subgraph "This project — src/"
        W[workflow.py<br/>upload_artifacts]
        C[gcs_client.py<br/>GCSClient / Bucket / Blob<br/>mirrors google-cloud-storage API]
        E[gcs_emulator.py<br/>Flask app<br/>GCS JSON API-shaped routes]
        S[gcs_storage.py<br/>GCSStorage<br/>filesystem-backed engine<br/>generation counter, md5/crc32c]
    end

    D[("gcs-data/ on local disk<br/>(gitignored)<br/>buckets as directories,<br/>blobs as files,<br/>.metadata.json catalog")]

    A1 & A2 & A3 & A4 --> W
    W -->|"Client → Bucket → Blob<br/>.upload_from_string()<br/>.download_as_bytes()"| C
    C -->|"real HTTP, real socket<br/>(werkzeug server)"| E
    E --> S
    S --> D

    W -.->|"SHA-256 compare:<br/>local file vs. downloaded bytes"| V{{Integrity verified?}}
    W -.->|"re-upload same name,<br/>compare generation before/after"| GV{{Generation incremented?}}
```

Three independently-testable layers, same discipline as Project 04:
1. **`gcs_storage.py`** — the actual storage logic (buckets/blobs/generations/
   hashes on local disk). No HTTP, no Flask — pure Python, directly unit-tested.
2. **`gcs_emulator.py`** — a Flask app that exposes layer 1 over HTTP routes
   shaped like the real GCS JSON API (`/storage/v1/b/...`, `?alt=media`,
   `?uploadType=media`-style upload semantics).
3. **`gcs_client.py`** — a `requests`-based client that talks to layer 2 over
   real HTTP, with a `Client`/`Bucket`/`Blob` surface matching
   `google-cloud-storage`'s real API.

## Implementation guide

### Run it

```bash
cd projects/05-gcp-storage-workflow

# 1. Run the real end-to-end workflow: starts a real local HTTP server on a
#    random free port, uploads Project 01's actual model + report files,
#    lists them back, downloads each one, verifies SHA-256 integrity,
#    re-uploads one artifact to prove generation increments, and writes
#    reports/gcs_workflow_report.json.
python3 scripts/upload_model_artifacts.py

# 2. Or run the emulator as its own long-lived server and talk to it with curl:
python3 scripts/run_emulator.py --port 5200
# in another terminal:
curl -X PUT http://127.0.0.1:5200/storage/v1/b/my-bucket
curl -X POST "http://127.0.0.1:5200/upload/storage/v1/b/my-bucket/o?name=hello.txt" --data-binary "hello world"
curl "http://127.0.0.1:5200/storage/v1/b/my-bucket/o/hello.txt?alt=media"
curl "http://127.0.0.1:5200/storage/v1/b/my-bucket/o/hello.txt"   # metadata only
```

### Run the tests

```bash
cd projects/05-gcp-storage-workflow
python3 -m pytest tests/ -v
```

### Key design decisions and trade-offs

- **Generation numbers, not content hashes, as the versioning identity.** This is
  the single biggest real difference between GCS and S3's object models. Real
  GCS assigns a strictly-increasing integer to every write of a given blob name —
  the previous bytes are a *different* object identity even though the name
  didn't change (this underlies real GCS object versioning and
  "generation-match" preconditions used for optimistic concurrency control in
  production systems). `GCSStorage.upload_blob` implements this for real:
  `tests/test_gcs_storage.py::test_overwriting_an_existing_name_increments_generation_and_replaces_content`
  and `test_generation_keeps_incrementing_across_many_overwrites` prove it, and
  the live demonstration script re-uploads a real artifact to show `1 -> 2` with
  a real HTTP round trip.
- **Base64-encoded MD5/CRC32C, not S3's hex ETag.** Real GCS's `md5Hash` field is
  base64, not hex — a real, easy-to-get-wrong encoding difference for anyone who
  has only worked with S3's ETags. `tests/test_gcs_storage.py::test_md5_hash_is_base64_encoded_not_hex`
  explicitly asserts the emulator's output is NOT the hex string, to guard
  against silently copying Milestone 10's encoding by accident. CRC32C (the
  Castagnoli polynomial GCS actually uses for integrity checks, preferred by
  `gsutil` over MD5) is implemented from scratch bit-by-bit (no `crc32c` package
  available in this environment) and verified against the standard
  `"123456789" -> 0xE3069283` test vector before being wired into the emulator.
- **Object-oriented client API (`Client`→`Bucket`→`Blob`), not a flat kwarg
  client.** Milestone 10's `S3Client` deliberately copies `boto3`'s flat,
  kwarg-based style (`s3.put_object(Bucket=, Key=, Body=)`). The real
  `google-cloud-storage` library is different on purpose: you get a `Bucket`
  object, then ask it for a `Blob` object, then call upload/download *on that
  blob*. `gcs_client.py` mirrors this faithfully rather than flattening GCS into
  S3's shape, because learning to recognize "this SDK wants an object handle,
  not a kwarg bag" is itself a transferable skill across any cloud/vendor SDK,
  not just these two.
- **GCS JSON-API-shaped routes, not a copy of Milestone 10's S3-emulator
  routes.** `/storage/v1/b/<bucket>/o/<name>?alt=media` vs. S3's flat
  `/<bucket>/<key>` is a deliberate structural match to the real GCS wire
  protocol's `?alt=media` vs. metadata-only split, not an arbitrary choice.
- **Reused, not duplicated:** the SHA-256 integrity-check pattern and the
  `WorkflowReport` dataclass shape from Milestone 10 are intentionally
  reproduced here (same proven pattern for a genuinely similar problem) — what's
  different is specifically the parts that reflect a real GCS/S3 difference
  (generation tracking, hash encoding, client shape), not everything.
- **Trade-off, stated honestly:** this emulator implements only the slice of the
  real GCS JSON API this project's workflow needs (no ACLs, no signed URLs, no
  lifecycle rules, no resumable multi-chunk uploads — real GCS's actual upload
  protocol for large files is a separate resumable-upload flow this project
  doesn't model). It is accurate about generations and hash encoding because
  those are the two things worth learning here; it does not claim to be a full
  GCS reimplementation.

## Real test results

```
$ python3 -m pytest tests/ -v
...
55 passed in 11.93s
```

Breakdown: `test_gcs_storage.py` (21 tests — bucket/blob CRUD, generation
increment across repeated overwrites, base64 MD5/CRC32C encoding, metadata
persistence across a simulated process restart), `test_gcs_emulator.py` (16
tests — the Flask HTTP layer via the in-process test client, including the
generation increment proven over a real HTTP round trip), `test_gcs_client.py`
(10 tests — the `google-cloud-storage`-shaped client against a **real** HTTP
server on a real socket, not the Flask test client), and `test_workflow.py` (5
tests — end-to-end with Project 01's actual artifact files, including a test
that deliberately tampers with a downloaded payload to prove the integrity
check would actually catch corruption, and a test proving the workflow's
generation check genuinely confirms the increment).

## Real demonstration run

```
$ python3 scripts/upload_model_artifacts.py
Started real GCS-emulator HTTP server at http://127.0.0.1:35437
Uploading 4 real artifact(s) from .../projects/01-classical-ml-pipeline ...

Listing blobs back from the bucket over real HTTP:
  - project-01-artifacts/hyperparameter_search.json
  - project-01-artifacts/logistic_regression.joblib
  - project-01-artifacts/random_forest.joblib
  - project-01-artifacts/results.json

Integrity check (SHA-256 of local file vs. downloaded bytes):
  [OK] project-01-artifacts/logistic_regression.joblib (3905 bytes, generation=1, md5=z04E/2/8aBYKyGbBcE/ceA==)
  [OK] project-01-artifacts/random_forest.joblib (596881 bytes, generation=1, md5=PxiPhkitB9SVycqt/uxr/A==)
  [OK] project-01-artifacts/results.json (946 bytes, generation=1, md5=alUgzPJNyZS1/9nOC6X/lw==)
  [OK] project-01-artifacts/hyperparameter_search.json (2201 bytes, generation=1, md5=or7HVTDDyqRhu2zIZUOKDA==)

Generation-increment check on 'project-01-artifacts/logistic_regression.joblib': 1 -> 2 (OK, incremented by 1)

Wrote workflow report to .../reports/gcs_workflow_report.json

PASS: all artifacts uploaded, listed, downloaded, verified byte-for-byte, and the generation-increment behavior was confirmed.
```

All four of Project 01's real artifacts (including a 596KB binary `.joblib`
file, not just small text fixtures) round-tripped through the emulated bucket
with matching SHA-256 hashes — and the generation counter on the re-uploaded
artifact went from `1` to `2` exactly as real GCS would, confirmed over a real
HTTP round trip rather than asserted against the storage layer directly.

**Emulated, not real/billed GCP — stated plainly:** no Google Cloud account, no
GCP credentials, and no real GCS bucket are used anywhere in this project.
Everything lives on local disk under `gcs-data/` (gitignored). This section and
the "Toolchain substitution" section above state this up front, and the future
swap path to the real `google-cloud-storage` client is spelled out explicitly
(one line changed at the client-construction call site).

## Interview prep

**Q1: Walk me through the difference between how S3 and GCS identify object
versions.**
> S3 uses an ETag — for a regular (non-multipart) upload, it's just the MD5 hash
> of the content, hex-encoded. Two uploads with identical bytes get the same
> ETag; there's no inherent ordering between versions. GCS instead assigns a
> generation number — a strictly increasing integer — to every write of an
> object name, independent of content. Even if you upload the exact same bytes
> twice, you get two different generations. That matters in practice for
> optimistic concurrency: GCS lets you say "only overwrite if the current
> generation is still X," which is a cleaner compare-and-swap primitive than
> anything ETag-based gives you on S3. I built a real generation counter into my
> local GCS emulator and wrote a test that overwrites a blob five times and
> checks the generations come back `1, 2, 3, 4, 5` — plus the integration test
> does the same check over a real HTTP round trip, not just inside the storage
> class.

**Q2: Why does your GCS client look so different from your S3 client, when
they're solving basically the same problem?**
> Because the real SDKs are shaped differently on purpose. `boto3`'s S3 client is
> flat — one method, `put_object`, that takes `Bucket=`/`Key=`/`Body=` keyword
> arguments. `google-cloud-storage` is object-oriented — you get a `Client`,
> ask it for a `Bucket`, ask that for a `Blob`, and call `upload_from_string()`
> on the blob itself. I mirrored each library's real shape rather than
> flattening GCS into S3's style, because if I'd just copied Milestone 10's
> client and renamed fields, I'd have learned nothing transferable — the actual
> skill here is recognizing "this SDK wants an object handle" vs. "this SDK
> wants a kwarg bag," which comes up with almost every pair of competing cloud
> SDKs, not just these two.

**Q3: You didn't have real GCP credentials in this environment. What did you
actually verify, and what are you simply trusting?**
> I verified the actual storage mechanics: bucket/blob CRUD, prefix-based
> listing, and specifically GCS's generation-increment behavior and its
> base64-encoded hash fields, all against a real local HTTP server with real
> model files, including a test that proves my integrity check would catch
> corrupted data rather than just assuming it works. What I'm trusting, not
> verifying, is that my emulator's route shapes and response fields actually
> match the real GCS JSON API precisely enough that `gcs_client.py` could be
> swapped for the real `google-cloud-storage` client with no other changes — I
> modeled the real API's shape carefully from documentation, but I don't have a
> real GCP project to confirm it against end-to-end. That's a real, named gap I
> noted rather than quietly assuming away.

**Q4: Why build your own emulator instead of using something like
`fake-gcs-server` or a hosted free-tier bucket?**
> I checked both, in order, before deciding to build anything — `fake-gcs-server`
> only ships as a Docker image, and this account's network allowlist doesn't
> reach Docker Hub (confirmed with a real failed pull in Milestone 10's work,
> same constraint). A real free-tier GCS bucket needs a real Google Cloud
> account and credentials, which is explicitly outside what I'll set up on my
> own — that's a real-world account/billing decision that belongs to a human,
> not something an autonomous process should do, even on a "free" tier. Given
> both were genuinely blocked, not just inconvenient, I built a real, tested
> substitute instead of describing an integration I couldn't actually run or
> verify.

**Q5: Your CRC32C implementation isn't from a library. How do you know it's
correct?**
> I checked it against the standard published CRC32C test vector before trusting
> it anywhere else: the Castagnoli polynomial CRC32C of the ASCII bytes
> `"123456789"` is documented everywhere as `0xE3069283`, and my implementation
> produces exactly that. I ran that check by hand during development, then
> relied on it being correct for the actual emulator — I didn't write a
> property-based "this probably works" test, I checked it against a known-right
> answer, which is the same discipline as checking the real S3 ETag scheme in
> Milestone 10 rather than assuming an MD5-shaped string is correct.

**Q6: What would change if you pointed this project at a real GCP project
tomorrow?**
> Exactly one line: in `scripts/upload_model_artifacts.py`,
> `GCSClient(endpoint_url=...)` becomes `google.cloud.storage.Client()`.
> Everything downstream — `workflow.py`'s `upload_artifacts()`, the
> `Client`/`Bucket`/`Blob` call sequence, the SHA-256 verification — is already
> written against the real library's method names and object shape, because I
> built the emulator client to match that shape deliberately rather than
> invent a shape of my own. The generation-check demonstration would also keep
> working unmodified, since real GCS blobs really do expose a `.generation`
> attribute with exactly this semantic.

## Hands-on assignment for you (beginner-friendly, ~20 min)

1. `cd projects/05-gcp-storage-workflow` and run `python3 -m pytest tests/ -v` —
   confirm you see the same `55 passed`.
2. Run `python3 scripts/upload_model_artifacts.py` yourself and open
   `reports/gcs_workflow_report.json`. Find the `generation_check` section —
   what are `first_generation` and `second_generation` for
   `logistic_regression.joblib`, and why did only *that* artifact get
   re-uploaded a second time (hint: re-read the "Real demonstration run"
   section above)?
3. Open `tests/test_gcs_storage.py`'s
   `test_md5_hash_is_base64_encoded_not_hex` test. In your own words, explain
   what would have gone silently wrong if this project had accidentally reused
   Milestone 10's hex-encoding helper function for GCS's `md5_hash` field
   instead of writing a base64 one — would any test have caught it if this
   specific test didn't exist?

Report back in chat what you found for #2 and #3 — that's what gets logged in
`LEARNING_VERIFICATION.md` as actually verified by you.
