"""Idempotent SeaweedFS S3 bucket initializer using AWS Signature Version 4 (stdlib only)."""

from __future__ import annotations

import datetime
import hashlib
import hmac
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET


def _sign(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _get_signature_key(secret_key: str, date_stamp: str, region: str, service: str) -> bytes:
    k_date = _sign(("AWS4" + secret_key).encode("utf-8"), date_stamp)
    k_region = _sign(k_date, region)
    k_service = _sign(k_region, service)
    return _sign(k_service, "aws4_request")


def signed_s3_request(
    method: str,
    endpoint: str,
    path: str,
    access_key: str,
    secret_key: str,
    region: str = "us-east-1",
    timeout: int = 10,
) -> tuple[int, str]:
    parsed = urllib.parse.urlparse(endpoint.rstrip("/"))
    host = parsed.netloc
    canonical_uri = path if path.startswith("/") else f"/{path}"
    url = f"{endpoint.rstrip('/')}{canonical_uri}"

    now = datetime.datetime.now(datetime.timezone.utc)
    amz_date = now.strftime("%Y%m%dT%H%M%SZ")
    date_stamp = now.strftime("%Y%m%d")

    payload_hash = hashlib.sha256(b"").hexdigest()
    canonical_headers = (
        f"host:{host}\n"
        f"x-amz-content-sha256:{payload_hash}\n"
        f"x-amz-date:{amz_date}\n"
    )
    signed_headers = "host;x-amz-content-sha256;x-amz-date"
    canonical_request = "\n".join(
        [
            method,
            canonical_uri,
            "",
            canonical_headers,
            signed_headers,
            payload_hash,
        ]
    )

    algorithm = "AWS4-HMAC-SHA256"
    credential_scope = f"{date_stamp}/{region}/s3/aws4_request"
    string_to_sign = "\n".join(
        [
            algorithm,
            amz_date,
            credential_scope,
            hashlib.sha256(canonical_request.encode("utf-8")).hexdigest(),
        ]
    )

    signing_key = _get_signature_key(secret_key, date_stamp, region, "s3")
    signature = hmac.new(
        signing_key, string_to_sign.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    authorization = (
        f"{algorithm} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    req = urllib.request.Request(
        url,
        method=method,
        headers={
            "Host": host,
            "x-amz-date": amz_date,
            "x-amz-content-sha256": payload_hash,
            "Authorization": authorization,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        return exc.code, body


def wait_for_s3(
    endpoint: str, access_key: str, secret_key: str, region: str, max_attempts: int = 30
) -> None:
    for attempt in range(1, max_attempts + 1):
        try:
            status, body = signed_s3_request("GET", endpoint, "/", access_key, secret_key, region)
            if status == 200:
                print(f"[seaweedfs-init] S3 endpoint ready at {endpoint} (attempt {attempt}).")
                return
            print(
                f"[seaweedfs-init] Attempt {attempt}/{max_attempts}: HTTP {status} - {body[:120]}"
            )
        except Exception as exc:
            print(f"[seaweedfs-init] Attempt {attempt}/{max_attempts}: waiting ({exc})")
        time.sleep(2)
    raise RuntimeError(f"SeaweedFS S3 endpoint did not become ready at {endpoint}")


def list_buckets(endpoint: str, access_key: str, secret_key: str, region: str) -> list[str]:
    status, body = signed_s3_request("GET", endpoint, "/", access_key, secret_key, region)
    if status != 200:
        raise RuntimeError(f"Failed to list buckets: HTTP {status} - {body}")
    root = ET.fromstring(body)
    buckets: list[str] = []
    for elem in root.iter():
        if elem.tag.endswith("Name") and elem.text:
            buckets.append(elem.text.strip())
    return buckets


def main() -> int:
    endpoint = os.environ.get("SEAWEEDFS_S3_ENDPOINT", "http://seaweedfs:8333")
    access_key = os.environ.get("AWS_ACCESS_KEY_ID", "seaweedfs_admin")
    secret_key = os.environ.get("AWS_SECRET_ACCESS_KEY", "seaweedfs_secret_dev")
    region = os.environ.get("AWS_DEFAULT_REGION", "us-east-1")
    buckets = [
        os.environ.get("S3_BUCKET_BRONZE", "bronze"),
        os.environ.get("S3_BUCKET_SILVER", "silver"),
        os.environ.get("S3_BUCKET_GOLD", "gold"),
    ]

    wait_for_s3(endpoint, access_key, secret_key, region)

    for bucket in buckets:
        status, body = signed_s3_request(
            "PUT", endpoint, f"/{bucket}", access_key, secret_key, region
        )
        if status in (200, 204):
            print(f"[seaweedfs-init] Created bucket '{bucket}'.")
        elif status == 409:
            print(f"[seaweedfs-init] Bucket '{bucket}' already exists.")
        else:
            print(
                f"[seaweedfs-init] ERROR creating bucket '{bucket}': HTTP {status} - {body}",
                file=sys.stderr,
            )
            return 1

    existing = list_buckets(endpoint, access_key, secret_key, region)
    print(f"[seaweedfs-init] Verified buckets: {existing}")
    missing = [b for b in buckets if b not in existing]
    if missing:
        print(f"[seaweedfs-init] Missing buckets after init: {missing}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
