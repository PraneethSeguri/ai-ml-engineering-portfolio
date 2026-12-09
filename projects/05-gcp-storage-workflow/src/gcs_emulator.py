"""A minimal, local HTTP server that emulates the slice of the GCS JSON API
this project needs, standing in for a real GCP project's Cloud Storage
service (there is no real/emulated GCS backend reachable from this account
-- see the project README's "Toolchain substitution" section for why).

Route shapes are deliberately modeled on the *real* GCS JSON API's URL
layout (``/storage/v1/b/...`` for buckets, ``/upload/storage/v1/b/.../o``
for uploads with ``?uploadType=media&name=...`` query parameters, exactly
how the real `google-cloud-storage` Python client talks to GCS under the
hood) rather than reusing Milestone 10's S3-emulator route shapes -- this is
a genuinely different wire protocol, not just renamed fields over the same
routes. Responses are JSON metadata (matching the real GCS JSON API, which
really does return JSON, unlike S3's XML) with raw bytes returned from a
separate "download" route (real GCS similarly splits "metadata" JSON
responses from "media" byte-download responses via ``?alt=media``).

Routes:
    PUT    /storage/v1/b/<bucket>                         create a bucket
    GET    /storage/v1/b/<bucket>/o?prefix=                list blobs (optional prefix)
    HEAD   /storage/v1/b/<bucket>                          check bucket existence
    DELETE /storage/v1/b/<bucket>                          delete an (empty) bucket
    GET    /storage/v1/b                                   list all buckets
    POST   /upload/storage/v1/b/<bucket>/o?name=<name>     upload a blob (raw bytes in body)
    GET    /storage/v1/b/<bucket>/o/<name>?alt=media       download a blob's raw bytes
    GET    /storage/v1/b/<bucket>/o/<name>                 fetch blob metadata only (no ?alt=media)
    DELETE /storage/v1/b/<bucket>/o/<name>                 delete a blob
"""

from __future__ import annotations

from flask import Flask, Response, jsonify, request

from .gcs_storage import (
    BlobNotFoundError,
    BucketAlreadyExistsError,
    BucketNotEmptyError,
    BucketNotFoundError,
    GCSStorage,
)


def create_app(storage_root: str) -> Flask:
    app = Flask(__name__)
    storage = GCSStorage(storage_root)
    app.config["storage"] = storage

    @app.get("/storage/v1/b")
    def list_buckets():
        return jsonify({"kind": "storage#buckets", "items": storage.list_buckets()})

    @app.put("/storage/v1/b/<bucket>")
    def create_bucket(bucket: str):
        try:
            storage.create_bucket(bucket)
        except BucketAlreadyExistsError as e:
            return jsonify({"error": {"code": 409, "message": str(e)}}), 409
        except ValueError as e:
            return jsonify({"error": {"code": 400, "message": str(e)}}), 400
        return jsonify({"kind": "storage#bucket", "name": bucket}), 200

    @app.route("/storage/v1/b/<bucket>", methods=["HEAD"])
    def bucket_exists(bucket: str):
        if not storage.bucket_exists(bucket):
            return Response(status=404)
        return Response(status=200)

    @app.delete("/storage/v1/b/<bucket>")
    def delete_bucket(bucket: str):
        try:
            storage.delete_bucket(bucket)
        except BucketNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        except BucketNotEmptyError as e:
            return jsonify({"error": {"code": 409, "message": str(e)}}), 409
        return jsonify({"bucket": bucket, "deleted": True})

    @app.get("/storage/v1/b/<bucket>/o")
    def list_blobs(bucket: str):
        prefix = request.args.get("prefix")
        try:
            blobs = storage.list_blobs(bucket, prefix=prefix)
        except BucketNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        return jsonify(
            {"kind": "storage#objects", "items": [b.to_dict() for b in blobs]}
        )

    @app.post("/upload/storage/v1/b/<bucket>/o")
    def upload_blob(bucket: str):
        name = request.args.get("name")
        if not name:
            return jsonify(
                {"error": {"code": 400, "message": "missing required 'name' query param"}}
            ), 400
        content_type = request.headers.get("Content-Type", "application/octet-stream")
        try:
            meta = storage.upload_blob(bucket, name, request.get_data(), content_type)
        except BucketNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        except ValueError as e:
            return jsonify({"error": {"code": 400, "message": str(e)}}), 400
        return jsonify({"kind": "storage#object", **meta.to_dict()}), 200

    @app.get("/storage/v1/b/<bucket>/o/<path:name>")
    def get_blob(bucket: str, name: str):
        alt = request.args.get("alt")
        if alt == "media":
            try:
                data, meta = storage.download_blob(bucket, name)
            except BucketNotFoundError as e:
                return jsonify({"error": {"code": 404, "message": str(e)}}), 404
            except BlobNotFoundError as e:
                return jsonify({"error": {"code": 404, "message": str(e)}}), 404
            return Response(
                data,
                mimetype=meta.content_type,
                headers={
                    "X-Goog-Hash": f"md5={meta.md5_hash},crc32c={meta.crc32c}",
                    "X-Goog-Generation": str(meta.generation),
                    "Content-Length": str(meta.size),
                },
            )
        # No ?alt=media -> metadata-only response, matching the real JSON API.
        try:
            meta = storage.get_blob_metadata(bucket, name)
        except BucketNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        except BlobNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        return jsonify({"kind": "storage#object", **meta.to_dict()})

    @app.delete("/storage/v1/b/<bucket>/o/<path:name>")
    def delete_blob(bucket: str, name: str):
        try:
            storage.delete_blob(bucket, name)
        except BucketNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        except BlobNotFoundError as e:
            return jsonify({"error": {"code": 404, "message": str(e)}}), 404
        return jsonify({"bucket": bucket, "name": name, "deleted": True})

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "gcs-emulator"})

    return app
