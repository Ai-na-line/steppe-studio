"""Read-only local smoke test. No cookies, credentials, redirects or proxy."""
import argparse
import http.client
import json
import sys


def request(port, path):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request("GET", path)
        response = conn.getresponse()
        return response.status, response.read(512 * 1024)
    finally:
        conn.close()


def check(port, get=request):
    status, body = get(port, "/healthz")
    if status != 200:
        raise ValueError(f"health HTTP {status}")
    info = json.loads(body)
    if not isinstance(info, dict) or info.get("ok") is not True:
        raise ValueError("health check failed")
    for path in ("/", "/api/projects"):
        status, _ = get(port, path)
        if status != 401:
            raise ValueError(f"{path} expected HTTP 401, received {status}")
    for path, token in (("/m/", b"/m/excerpts.js"), ("/m/app.js", b"STAGES"),
                        ("/m/excerpts.js", b"Excerpts"), ("/m/app.css", b":root")):
        status, body = get(port, path)
        if status != 200 or token not in body:
            raise ValueError(f"missing mobile component {path}")
    return info.get("version", "unknown")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8090)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be 1–65535")
    try:
        print("Preview checks passed for", check(args.port))
    except (ValueError, OSError, http.client.HTTPException) as exc:
        sys.exit(f"Preview check failed: {exc}")
