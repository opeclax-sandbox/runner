#!/usr/bin/env python3
"""Read-only smoke tests for OCODEJS Cloud Storage. No uploads or mutations."""
import json
import os
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit, urlunsplit

BASE = os.environ.get("STORAGE_BASE_URL", "https://ocodejs-cloud-storage.huynhthuongg2505-f9b.workers.dev").rstrip("/")
CI_SECRET = os.environ.get("STORAGE_CI_SECRET", "")
HEADERS = {"x-api-key": CI_SECRET, "User-Agent": "ocodejs-storage-ci/1.0 (+https://ocodejs.studio)"} if CI_SECRET else {"User-Agent": "ocodejs-storage-ci/1.0 (+https://ocodejs.studio)"}
TIMEOUT = 30

def get(path, headers=None):
    req = urllib.request.Request(BASE + path, headers=(headers if headers is not None else HEADERS), method="GET")
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read(512).decode("utf-8", errors="replace").replace("\\n", " ")
        raise RuntimeError(f"GET {path} returned HTTP {exc.code}; server={detail}") from exc

def main():
    failures = []
    if not CI_SECRET:
        raise RuntimeError("STORAGE_CI_SECRET is not configured in GitHub Actions")
    status, _, body = get("/api/quota")
    assert status == 200, f"/api/quota returned HTTP {status}"
    quota = json.loads(body)
    required = ("limit_bytes", "used_bytes", "remaining_bytes", "unlimited_downloads")
    assert all(k in quota for k in required), "Quota response is missing required fields"
    assert all(isinstance(quota[k], int) and quota[k] >= 0 for k in required[:3]), "Quota byte fields must be non-negative integers"
    assert quota["remaining_bytes"] == quota["limit_bytes"] - quota["used_bytes"], "Quota arithmetic mismatch"
    assert quota["unlimited_downloads"] is True, "unlimited_downloads is not true"
    print("PASS quota endpoint and arithmetic")

    status, _, body = get("/api/files")
    assert status == 200, f"/api/files returned HTTP {status}"
    payload = json.loads(body)
    files = payload if isinstance(payload, list) else payload.get("files")
    assert isinstance(files, list), "Files response is not a list or {files:[...]}"
    print(f"PASS files endpoint ({len(files)} records)")
    total = 0
    for item in files:
        size = item.get("size", item.get("size_bytes", item.get("bytes", 0)))
        if isinstance(size, int) and size >= 0:
            total += size
    if files and total:
        assert quota["used_bytes"] >= total, "Quota used_bytes is lower than listed file bytes"
    print("PASS listed file metadata sanity")

    # Probe byte-range support only when an explicit HTTP(S) download URL is present.
    candidates = []
    for item in files:
        for key in ("download_url", "url", "file_url", "playback_url"):
            value = item.get(key)
            if isinstance(value, str) and value.startswith(("https://", "http://")):
                candidates.append(value)
                break
    if not candidates:
        print("SKIP Range test: API response exposes no explicit download URL")
    else:
        candidate = candidates[0]
        parsed = urlsplit(candidate)
        if parsed.hostname and parsed.hostname.endswith(".workers.dev"):
            # /api/files builds absolute URLs from the CI host; use the production
            # hostname for the public file route because CI host intentionally
            # exposes only /api/quota and /api/files.
            candidate = urlunsplit(("https", "storage.ocodejs.studio", parsed.path, parsed.query, parsed.fragment))
        req = urllib.request.Request(candidate, headers={"Range": "bytes=0-0", "User-Agent": "ocodejs-storage-ci/1.0 (+https://ocodejs.studio)"}, method="GET")
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                assert response.status == 206, f"Range request returned HTTP {response.status}, expected 206"
                data = response.read(2)
                assert len(data) == 1, "Range response did not return exactly one byte"
                print("PASS HTTP Range request")
        except urllib.error.HTTPError as exc:
            raise AssertionError(f"Range request returned HTTP {exc.code}") from exc

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAIL: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
