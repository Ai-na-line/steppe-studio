"""Check a local Steppe Studio instance without sending credentials."""
import json
import sys
from http.client import HTTPConnection


def check(port=8080):
    for path in ("/healthz", "/"):
        conn = HTTPConnection("127.0.0.1", port, timeout=5)
        try:
            conn.request("GET", path)
            response = conn.getresponse()
            if path == "/healthz":
                if response.status != 200:
                    raise ValueError(f"health returned HTTP {response.status}")
                data = json.loads(response.read(65536))
                if not isinstance(data, dict) or data.get("ok") is not True:
                    raise ValueError("expected ok=true from /healthz")
            elif response.status != 401:
                raise ValueError(f"expected HTTP 401 at /, got {response.status}. Check ADMIN_PASS")
        finally:
            conn.close()


if __name__ == "__main__":
    from http.client import HTTPException

    try:
        check()
    except (OSError, HTTPException, ValueError) as error:
        sys.exit(f"Studio check failed: {error}")
    print("Studio is ready and requires authentication at /")
