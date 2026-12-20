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
UA = "ocodejs-storage-ci/1.0 (+https://ocodejs.studio)"
HEADERS = {"User-Agent": UA}
if CI_SECRET:
    HEADERS["x-api-key"] = CI_SECRET
TIMEOUT = 30
failures = []

def request(url, method="GET", headers=None, data=None):
    req = urllib.request.Request(url, headers=headers or {"User-Agent": UA}, method=method, data=data)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
            return response.status, response.headers, response.read()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.headers, exc.read(512)

def check(label, fn):
    try:
        fn()
    except Exception as exc:
        failures.append(f"{label}: {type(exc).__name__}: {exc}")
        print(f"FAIL {label}: {type(exc).__name__}: {exc}")
    else:
        print(f"PASS {label}")

def main():
    if not CI_SECRET:
        raise RuntimeError("STORAGE_CI_SECRET is not configured in GitHub Actions")

    quota = {}
    files = []
    def quota_check():
        status, _, body = request(BASE + "/api/quota", headers=HEADERS)
        assert status == 200, f"HTTP {status}"
        q = json.loads(body)
        required = ("limit_bytes", "used_bytes", "remaining_bytes", "unlimited_downloads")
        assert all(k in q for k in required), "missing quota fields"
        assert all(isinstance(q[k], int) and q[k] >= 0 for k in required[:3]), "invalid quota byte fields"
        assert q["remaining_bytes"] == q["limit_bytes"] - q["used_bytes"], "quota arithmetic mismatch"
        assert q["unlimited_downloads"] is True, "unlimited_downloads is not true"
        quota.update(q)
    check("quota endpoint and arithmetic", quota_check)

    def files_check():
        status, _, body = request(BASE + "/api/files", headers=HEADERS)
        assert status == 200, f"HTTP {status}"
        payload = json.loads(body)
        records = payload if isinstance(payload, list) else payload.get("files")
        assert isinstance(records, list), "response is not a list or {files:[...]}"
        files.extend(records)
        total = sum(x.get("size", x.get("size_bytes", x.get("bytes", 0))) for x in records
                    if isinstance(x.get("size", x.get("size_bytes", x.get("bytes", 0))), int)
                    and x.get("size", x.get("size_bytes", x.get("bytes", 0))) >= 0)
        if records and total and quota:
            assert quota["used_bytes"] >= total, "quota used_bytes is lower than listed file bytes"
        print(f"PASS files endpoint ({len(records)} records) and metadata sanity")
    check("files endpoint and metadata", files_check)

    def no_key_check():
        status, _, _ = request(BASE + "/api/quota", headers={"User-Agent": UA})
        assert status == 401, f"expected 401, got {status}"
    check("missing x-api-key is rejected", no_key_check)

    def health_block_check():
        status, _, _ = request(BASE + "/api/health", headers=HEADERS)
        assert status == 404, f"expected 404, got {status}"
    check("CI GET /api/health is blocked", health_block_check)

    def post_block_check():
        status, _, _ = request(BASE + "/api/files", method="POST", headers=HEADERS, data=b"{}")
        assert status == 404, f"expected 404, got {status}"
    check("CI POST /api/files is blocked", post_block_check)

    def range_check():
        candidates = []
        for item in files:
            for key in ("download_url", "url", "file_url", "playback_url"):
                value = item.get(key)
                if isinstance(value, str) and value.startswith(("https://", "http://")):
                    candidates.append(value)
                    break
        if not candidates:
            print("SKIP HTTP Range: no explicit download URL in API response")
            return
        parsed = urlsplit(candidates[0])
        candidate = candidates[0]
        if parsed.hostname and parsed.hostname.endswith(".workers.dev"):
            candidate = urlunsplit(("https", "storage.ocodejs.studio", parsed.path, parsed.query, parsed.fragment))
        status, headers, data = request(candidate, headers={"Range": "bytes=0-0", "User-Agent": UA})
        assert status == 206, f"expected 206, got {status}"
        assert headers.get("Content-Range", "").startswith("bytes 0-0/"), "missing/invalid Content-Range"
        assert headers.get("Accept-Ranges", "").lower() == "bytes", "missing Accept-Ranges: bytes"
        assert len(data) == 1, f"expected exactly one byte, got {len(data)}"
    check("HTTP byte-range response", range_check)

    if failures:
        print("\nSMOKE TEST FAILED:")
        for failure in failures:
            print("- " + failure)
        sys.exit(1)
    print("\nALL READ-ONLY CHECKS PASSED")

if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FATAL: {type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(1)
