"""Search and download through a stack's API, as a researcher would (RM-091).

The drill runs it on the source before backup and on the restored stack, and requires
the same answer. It runs inside the project's ``api`` container with ``VERSION_ID`` naming the
seeded submitted version, and prints one JSON line.
"""

import hashlib
import http.cookiejar
import json
import os
import urllib.request

BASE = "http://127.0.0.1:8000/api/v1"
opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def call(path: str, payload: object = None) -> bytes:
    data = None if payload is None else json.dumps(payload).encode()
    request = urllib.request.Request(
        BASE + path, data=data, headers={"Content-Type": "application/json"}
    )
    with opener.open(request, timeout=60) as response:
        return response.read()


call(
    "/auth/sign-in",
    {"email": "researcher@researchmap.test", "password": "researchmap-demo-only"},
)
page = json.loads(call("/research-search?q=energy+demand"))
content = call(f"/submission-versions/{os.environ['VERSION_ID']}/file")
print(
    json.dumps(
        {
            "search_mode": page["mode"],
            "index_state": page["index_state"],
            "total": page["total"],
            "items": [
                [item["submission_version_id"], round(item["score"], 6)] for item in page["items"]
            ],
            "download_sha256": hashlib.sha256(content).hexdigest(),
        }
    )
)
