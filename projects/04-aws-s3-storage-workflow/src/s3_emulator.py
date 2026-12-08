"""A minimal, local HTTP server that emulates the slice of the S3 REST API
this project needs, standing in for a real LocalStack ``s3`` service.

This is deliberately NOT a full S3 API implementation (no XML envelopes,
no multipart uploads, no versioning, no ACLs) -- only what a real client
of this project (``s3_client.S3Client``) needs: create/list/delete bucket,
put/get/head/delete/list object. Real S3 and LocalStack return XML bodies
for most responses; this emulator returns JSON for simplicity, which is why
``s3_client.py`` (not a real boto3 client) is the thing that talks to it.
See the project README for the full reasoning behind this substitution and
exactly what would change to point this project at real LocalStack+boto3
instead.

Routes:
    PUT    /<bucket>              create a bucket
    GET    /<bucket>              list objects (optional ?prefix=)
    HEAD   /<bucket>              check whether a bucket exists
    DELETE /<bucket>              delete an (empty) bucket
    GET    /buckets               list all buckets
    PUT    /<bucket>/<key>        upload an object (raw bytes in the body)
    GET    /<bucket>/<key>        download an object (raw bytes in the body)
    HEAD   /<bucket>/<key>        fetch object metadata only
    DELETE /<bucket>/<key>        delete an object
"""

from __future__ import annotations

from flask import Flask, Response, jsonify, request

from .storage import (
    BucketAlreadyExistsError,
    BucketNotEmptyError,
    BucketNotFoundError,
    ObjectNotFoundError,
    S3Storage,
)


def create_app(storage_root: str) -> Flask:
    app = Flask(__name__)
    storage = S3Storage(storage_root)
    app.config["storage"] = storage

    @app.get("/buckets")
    def list_buckets():
        return jsonify({"buckets": storage.list_buckets()})

    @app.put("/<bucket>")
    def create_bucket(bucket: str):
        try:
            storage.create_bucket(bucket)
        except BucketAlreadyExistsError as e:
            return jsonify({"error": "BucketAlreadyExists", "message": str(e)}), 409
        except ValueError as e:
            return jsonify({"error": "InvalidBucketName", "message": str(e)}), 400
        return jsonify({"bucket": bucket, "created": True}), 200

    @app.get("/<bucket>")
    def list_objects(bucket: str):
        prefix = request.args.get("prefix")
        try:
            objects = storage.list_objects(bucket, prefix=prefix)
        except BucketNotFoundError as e:
            return jsonify({"error": "NoSuchBucket", "message": str(e)}), 404
        return jsonify({"bucket": bucket, "objects": [o.to_dict() for o in objects]})

    @app.route("/<bucket>", methods=["HEAD"])
    def bucket_exists(bucket: str):
        if not storage.bucket_exists(bucket):
            return Response(status=404)
        return Response(status=200)

    @app.delete("/<bucket>")
    def delete_bucket(bucket: str):
        try:
            storage.delete_bucket(bucket)
        except BucketNotFoundError as e:
            return jsonify({"error": "NoSuchBucket", "message": str(e)}), 404
        except BucketNotEmptyError as e:
            return jsonify({"error": "BucketNotEmpty", "message": str(e)}), 409
        return jsonify({"bucket": bucket, "deleted": True})

    @app.put("/<bucket>/<path:key>")
    def put_object(bucket: str, key: str):
        content_type = request.headers.get("Content-Type", "application/octet-stream")
        try:
            meta = storage.put_object(bucket, key, request.get_data(), content_type)
        except BucketNotFoundError as e:
            return jsonify({"error": "NoSuchBucket", "message": str(e)}), 404
        except ValueError as e:
            return jsonify({"error": "InvalidRequest", "message": str(e)}), 400
        return jsonify(meta.to_dict()), 200

    @app.get("/<bucket>/<path:key>")
    def get_object(bucket: str, key: str):
        try:
            data, meta = storage.get_object(bucket, key)
        except BucketNotFoundError as e:
            return jsonify({"error": "NoSuchBucket", "message": str(e)}), 404
        except ObjectNotFoundError as e:
            return jsonify({"error": "NoSuchKey", "message": str(e)}), 404
        return Response(
            data,
            mimetype=meta.content_type,
            headers={
                "ETag": meta.etag,
                "Content-Length": str(meta.size),
                "X-Last-Modified": str(meta.last_modified),
            },
        )

    @app.route("/<bucket>/<path:key>", methods=["HEAD"])
    def head_object(bucket: str, key: str):
        try:
            meta = storage.head_object(bucket, key)
        except (BucketNotFoundError, ObjectNotFoundError):
            return Response(status=404)
        return Response(
            status=200,
            headers={
                "ETag": meta.etag,
                "Content-Length": str(meta.size),
                "Content-Type": meta.content_type,
                "X-Last-Modified": str(meta.last_modified),
            },
        )

    @app.delete("/<bucket>/<path:key>")
    def delete_object(bucket: str, key: str):
        try:
            storage.delete_object(bucket, key)
        except BucketNotFoundError as e:
            return jsonify({"error": "NoSuchBucket", "message": str(e)}), 404
        except ObjectNotFoundError as e:
            return jsonify({"error": "NoSuchKey", "message": str(e)}), 404
        return jsonify({"bucket": bucket, "key": key, "deleted": True})

    @app.get("/health")
    def health():
        return jsonify({"status": "ok", "service": "s3-emulator"})

    return app
