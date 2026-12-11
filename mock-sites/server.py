"""The mock application sites' server (Python standard library only).

Serves the pages in this folder and accepts their forms at ``POST /apply``, like an applicant
tracking system would, then shows a confirmation page. **Submitted values are read and thrown
away**: only which form was sent, the field names and the time are kept, in memory, so tests
can check that a submission happened exactly when it should.

    GET    /__submissions   what was received so far (JSON)
    DELETE /__submissions   forget it (tests)

Run: ``python mock-sites/server.py [port]`` (default 8090). Fictional sites, local use only.
"""

import functools
import http.server
import json
import re
import sys
import threading
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import parse_qs, quote, urlsplit

ROOT = Path(__file__).resolve().parent
MAX_BODY = 20 * 1024 * 1024

_lock = threading.Lock()
SUBMISSIONS: list[dict[str, object]] = []


def _field_names(content_type: str, body: bytes) -> list[str]:
    if content_type.startswith("multipart/form-data"):
        names = re.findall(rb'Content-Disposition: form-data; name="([^"]+)"', body)
        return sorted({n.decode("utf-8", "replace") for n in names})
    return sorted(parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True))


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return None  # quiet: request lines would include no values, but keep logs clean anyway

    def _json(self, status: int, data: object) -> None:
        body = json.dumps(data).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        if urlsplit(self.path).path == "/__submissions":
            with _lock:
                return self._json(200, list(SUBMISSIONS))
        super().do_GET()

    def do_DELETE(self) -> None:
        if urlsplit(self.path).path == "/__submissions":
            with _lock:
                SUBMISSIONS.clear()
            return self._json(200, [])
        self.send_error(405)

    def do_POST(self) -> None:
        if urlsplit(self.path).path != "/apply":
            return self.send_error(405)
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            return self.send_error(413)
        body = self.rfile.read(length)
        form = urlsplit(self.headers.get("Referer") or "").path or "unknown"
        record = {
            "form": form,
            "fields": _field_names(self.headers.get("Content-Type") or "", body),
            "at": datetime.now(UTC).isoformat(),
        }
        del body  # the values are never kept
        with _lock:
            SUBMISSIONS.append(record)
        self.send_response(303)
        self.send_header("Location", f"/received.html?form={quote(form)}")
        self.end_headers()


def serve(port: int = 8090, host: str = "0.0.0.0") -> http.server.ThreadingHTTPServer:  # noqa: S104
    handler = functools.partial(Handler, directory=str(ROOT))
    return http.server.ThreadingHTTPServer((host, port), handler)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8090
    print(f"mock sites on :{port}", flush=True)
    serve(port).serve_forever()
