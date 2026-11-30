"""Prepare ordinary issue pairs and control HTTP links in integration tests."""
from contextlib import contextmanager
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock, Thread


_HOP_HEADERS = {"connection", "content-length", "keep-alive", "proxy-authenticate",
                "proxy-authorization", "te", "trailer", "transfer-encoding", "upgrade"}


def _checked(page):
    if page.status != 200:
        raise AssertionError(f"V1 request returned HTTP {page.status}")
    return page


def issue_pair(browser, edits=(("yi", 0, 1, "诵"),)):
    """Use a fresh sample workbench to issue two snapshots of the same cards."""
    home = _checked(browser.get("/"))
    cards = dict(zip(("jia", "yi", "bing"), home.order, strict=True))
    selected = [cards["jia"], cards["yi"]]
    issue = _checked(browser.get("/issue"))
    first = _checked(browser.submit(issue, "issue", cards=selected)).number
    for key, start, end, replacement in edits:
        card = _checked(browser.get("/card", card=cards[key]))
        _checked(browser.submit(card, "card-edit", start=start, end=end, replacement=replacement))
    second = _checked(browser.submit(issue, "issue", cards=selected)).number
    if first is None or second is None or first == second:
        raise AssertionError("V1 did not return two distinct issue numbers")
    return first, second


class PeerLink:
    def __init__(self):
        self._target = None
        self._drops = set()
        self._lock = Lock()

    def set_target(self, port: int | None):
        """Point at a loopback service. None takes the link offline."""
        with self._lock:
            self._target = port

    def drop_next(self, method: str, path: str):
        """Discard the next matching complete upstream response."""
        with self._lock:
            self._drops.add((method.upper(), path))

    def forward(self, request: BaseHTTPRequestHandler):
        with self._lock:
            target = self._target
        if target is None:
            request.send_error(503, "Fixture link offline")
            return
        length = int(request.headers.get("Content-Length", "0"))
        body = request.rfile.read(length) if length else None
        headers = {name: value for name, value in request.headers.items()
                   if name.lower() not in _HOP_HEADERS | {"host"}}
        upstream = HTTPConnection("127.0.0.1", target, timeout=3)
        try:
            upstream.request(request.command, request.path, body=body, headers=headers)
            response = upstream.getresponse()
            payload = response.read()
        except (HTTPException, OSError):
            request.send_error(502, "Fixture upstream unavailable")
            return
        finally:
            upstream.close()
        key = (request.command, request.path.partition("?")[0])
        with self._lock:
            if key in self._drops:
                self._drops.remove(key)
                request.close_connection = True
                return
        request.send_response(response.status)
        for name, value in response.getheaders():
            if name.lower() not in _HOP_HEADERS | {"server", "date"}:
                request.send_header(name, value)
        request.send_header("Content-Length", str(len(payload)))
        request.end_headers()
        request.wfile.write(payload)


@contextmanager
def running_link():
    link = PeerLink()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            link.forward(self)

        def do_POST(self):
            link.forward(self)

        def log_message(self, format, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        try:
            yield link, server.server_port
        finally:
            server.shutdown()
            thread.join()
