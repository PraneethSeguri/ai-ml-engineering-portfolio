"""A small HTTP client whose method names and keyword arguments deliberately
mirror ``boto3``'s real ``S3`` client (``boto3.client("s3", endpoint_url=...)``
pointed at LocalStack), so that swapping this class for the real thing later
is a localized change, not a rewrite of every caller.

Real code using boto3 + LocalStack looks like::

    import boto3
    s3 = boto3.client("s3", endpoint_url="http://localhost:4566")
    s3.create_bucket(Bucket="my-bucket")
    s3.put_object(Bucket="my-bucket", Key="a.txt", Body=b"hello")
    body = s3.get_object(Bucket="my-bucket", Key="a.txt")["Body"].read()

Code using this project's emulator instead looks identical except for the
client construction::

    from src.s3_client import S3Client
    s3 = S3Client(endpoint_url="http://localhost:5100")
    s3.create_bucket(Bucket="my-bucket")
    s3.put_object(Bucket="my-bucket", Key="a.txt", Body=b"hello")
    body = s3.get_object(Bucket="my-bucket", Key="a.txt")["Body"].read()

Every caller in this project (``scripts/upload_model_artifacts.py``) is
written against this ``Bucket=``/``Key=``/``Body=`` kwarg shape specifically
so a future environment with real network access could delete this file,
`pip install boto3`, start real LocalStack, and change only the one line
that constructs the client.
"""

from __future__ import annotations

import io
from typing import Any, Optional

import requests


class S3ClientError(Exception):
    """Raised for any non-2xx response, carrying the emulator's error code."""

    def __init__(self, error_code: str, message: str, status_code: int):
        super().__init__(f"{error_code}: {message} (HTTP {status_code})")
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


class S3Client:
    """boto3-shaped client for the local S3 emulator in ``s3_emulator.py``."""

    def __init__(self, endpoint_url: str, timeout: float = 10.0):
        self.endpoint_url = endpoint_url.rstrip("/")
        self.timeout = timeout

    def _url(self, *parts: str) -> str:
        return self.endpoint_url + "/" + "/".join(parts)

    def _raise_for_error(self, resp: requests.Response) -> None:
        if resp.ok:
            return
        try:
            body = resp.json()
            error_code = body.get("error", "UnknownError")
            message = body.get("message", resp.text)
        except ValueError:
            error_code = "UnknownError"
            message = resp.text
        raise S3ClientError(error_code, message, resp.status_code)

    # ---- bucket operations --------------------------------------------

    def create_bucket(self, Bucket: str) -> dict:
        resp = requests.put(self._url(Bucket), timeout=self.timeout)
        self._raise_for_error(resp)
        return resp.json()

    def list_buckets(self) -> dict:
        resp = requests.get(self._url("buckets"), timeout=self.timeout)
        self._raise_for_error(resp)
        return {"Buckets": [{"Name": b} for b in resp.json()["buckets"]]}

    def head_bucket(self, Bucket: str) -> dict:
        resp = requests.head(self._url(Bucket), timeout=self.timeout)
        if resp.status_code == 404:
            raise S3ClientError("NoSuchBucket", f"bucket {Bucket!r} not found", 404)
        return {"ResponseMetadata": {"HTTPStatusCode": resp.status_code}}

    def delete_bucket(self, Bucket: str) -> dict:
        resp = requests.delete(self._url(Bucket), timeout=self.timeout)
        self._raise_for_error(resp)
        return resp.json()

    # ---- object operations ----------------------------------------------

    def put_object(
        self,
        Bucket: str,
        Key: str,
        Body: bytes,
        ContentType: str = "application/octet-stream",
    ) -> dict:
        resp = requests.put(
            self._url(Bucket, Key),
            data=Body,
            headers={"Content-Type": ContentType},
            timeout=self.timeout,
        )
        self._raise_for_error(resp)
        body = resp.json()
        return {"ETag": body["etag"], "ResponseMetadata": {"HTTPStatusCode": resp.status_code}}

    def get_object(self, Bucket: str, Key: str) -> dict:
        resp = requests.get(self._url(Bucket, Key), timeout=self.timeout)
        self._raise_for_error(resp)
        return {
            "Body": io.BytesIO(resp.content),
            "ContentType": resp.headers.get("Content-Type"),
            "ContentLength": int(resp.headers.get("Content-Length", len(resp.content))),
            "ETag": resp.headers.get("ETag"),
        }

    def head_object(self, Bucket: str, Key: str) -> dict:
        resp = requests.head(self._url(Bucket, Key), timeout=self.timeout)
        if resp.status_code == 404:
            raise S3ClientError("NoSuchKey", f"key {Key!r} not found", 404)
        return {
            "ContentType": resp.headers.get("Content-Type"),
            "ContentLength": int(resp.headers.get("Content-Length", 0)),
            "ETag": resp.headers.get("ETag"),
        }

    def delete_object(self, Bucket: str, Key: str) -> dict:
        resp = requests.delete(self._url(Bucket, Key), timeout=self.timeout)
        self._raise_for_error(resp)
        return resp.json()

    def list_objects_v2(self, Bucket: str, Prefix: Optional[str] = None) -> dict:
        params = {"prefix": Prefix} if Prefix else {}
        resp = requests.get(self._url(Bucket), params=params, timeout=self.timeout)
        self._raise_for_error(resp)
        objects = resp.json()["objects"]
        contents = [
            {
                "Key": o["key"],
                "Size": o["size"],
                "ETag": o["etag"],
            }
            for o in objects
        ]
        return {"Contents": contents, "KeyCount": len(contents)}
