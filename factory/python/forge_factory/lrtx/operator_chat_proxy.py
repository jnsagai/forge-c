"""Same-origin Plant Floor chat relay. The separate broker owns bounded command execution."""
import json
import os
from urllib.parse import urlparse
from urllib.request import Request, urlopen
from urllib.error import HTTPError

PREFIX = "/operator-chat/"
MAX_BODY = 32768


def relay(handler, u, q, lines):
    """One allowlisted API resource, trusted line endpoints only, no CORS/credential logging."""
    if u.path != PREFIX + "requests":
        handler.send_error(404)
        return
    line_id = (q.get("line") or [None])[0]
    line = next((x for x in lines if x["id"] == line_id), None) if line_id else None
    if line_id and not line and not (line_id == "local" and not lines):
        handler.send_error(404)
        return
    base = (line or {}).get("url") or os.environ.get("FORGE_OPERATOR_CHAT_URL")
    if not base:
        handler.send_error(503, "No Omniverse chat on this line")
        return
    if urlparse(base).hostname not in ("localhost", "127.0.0.1", "::1"):
        handler.send_error(503, "Local relay endpoint required")
        return
    data, headers = None, {}
    if handler.command == "POST":
        if handler.headers.get("X-Forge-Control") != "operator-chat":
            handler.send_error(403)
            return
        origin = handler.headers.get("Origin")
        if origin and urlparse(origin).netloc != handler.headers.get("Host"):
            handler.send_error(403)
            return
        try:
            n = int(handler.headers.get("Content-Length", "0"))
        except ValueError:
            n = 0
        if not 0 < n <= MAX_BODY or handler.headers.get_content_type() != "application/json":
            handler.send_error(400)
            return
        data = handler.rfile.read(n)
        headers.update({"Content-Type": "application/json", "X-Forge-Control": "operator-chat"})
    # Browser Origin was validated at this hop, not forwarded with the previous hop's Host.
    path = PREFIX + "requests" if (line or {}).get("url") else "/requests"
    req = Request(base.rstrip("/") + path, data=data, headers=headers, method=handler.command)
    try:
        response = urlopen(req, timeout=15)
    except HTTPError as exc:
        response = exc
    except OSError:
        handler.send_error(502, "Omniverse chat unavailable")
        return
    with response:
        raw, code = response.read(262145), response.code
    if len(raw) > 262144:
        handler.send_error(502)
        return
    try:
        json.loads(raw)
    except ValueError:
        handler.send_error(502)
        return
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Content-Length", str(len(raw)))
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.end_headers()
    handler.wfile.write(raw)
