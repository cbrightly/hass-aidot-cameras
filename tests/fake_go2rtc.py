"""A stand-in for the go2rtc program, for tests of go2rtc_server.

Run as ``fake_go2rtc.py MODE -c CONFIG``. It reads the API port and the
API's user name and password from the configuration file the integration
wrote and, by MODE:

- ``serve``: answers on that port until it is stopped, as a go2rtc that
  enforces the configuration does: 401 to a caller without the password,
  ``GET /api`` to one with it, 404 for every other path.
- ``open``: as ``serve``, but asks nobody for the password, as a go2rtc
  too old to know those keys.
- ``unrestricted``: as ``serve``, but serves the path that rewrites the
  configuration, as a go2rtc that knows the password and not ``allow_paths``.
- ``exit``: prints a line and exits with code 3 at once.
- ``silent``: stays up but never listens.
- ``stubborn``: as ``serve``, and ignores the request to stop.
"""

import base64
import json
import re
import signal
import socketserver
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


class _Api(BaseHTTPRequestHandler):
    authorization = ""
    paths = ("/api",)

    def do_GET(self):  # noqa: N802 - the name http.server calls
        if self.authorization and (
            self.headers.get("Authorization") != self.authorization
        ):
            status = 401
        else:
            status = 200 if self.path in self.paths else 404
        body = json.dumps({"version": "1.10.0"}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class _Server(HTTPServer):
    def server_bind(self):
        """Bind without asking the resolver for this host's name.

        ``HTTPServer.server_bind`` calls ``socket.getfqdn`` for a name nothing
        here reads. A resolver that is slow to give up on 127.0.0.1 (35 s was
        measured on a macOS machine) kept this stand-in from listening until
        long after the integration had stopped waiting for it.
        """
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def _key(text: str, name: str) -> str:
    found = re.search(rf'^  {name}: "([^"]*)"$', text, re.MULTILINE)
    assert found, text
    return found.group(1)


def main() -> int:
    mode = sys.argv[1]
    with open(sys.argv[sys.argv.index("-c") + 1], encoding="ascii") as fh:
        text = fh.read()
    found = re.search(r'^api:\n  listen: "127\.0\.0\.1:(\d+)"$', text, re.MULTILINE)
    assert found, text
    port = int(found.group(1))
    if mode == "exit":
        print("fake go2rtc: told to exit", flush=True)
        return 3
    if mode == "silent":
        print("fake go2rtc: up, not listening", flush=True)
        while True:
            time.sleep(60)
    if mode == "stubborn":
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if mode != "open":
        pair = f"{_key(text, 'username')}:{_key(text, 'password')}"
        _Api.authorization = "Basic " + base64.b64encode(pair.encode()).decode()
    if mode == "unrestricted":
        _Api.paths = ("/api", "/api/config")
    print(f"fake go2rtc: listen addr=127.0.0.1:{port}", flush=True)
    _Server(("127.0.0.1", port), _Api).serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
