"""Development-only HTTP adapter for the Fog Mode Lambda handler.

Run from the repository root:
    python -m backend.local_server

This server binds only to localhost and is not a production entry point.
"""

import json
import logging
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import unquote, urlsplit

from backend.functions.api_handler import MAX_BODY_SIZE_BYTES
from backend.functions.lambda_handler import lambda_handler


LOGGER = logging.getLogger(__name__)
DEFAULT_PORT = 8001


def _resolve_route(method, request_target):
    """Translate a local HTTP path into an existing API Gateway route key."""

    method = method.upper()
    path = urlsplit(request_target).path
    segments = path.split("/")

    if method == "POST" and path == "/trips":
        return "POST /trips", {}

    if (
        len(segments) == 3
        and segments[1] == "trips"
        and segments[2]
    ):
        trip_id = unquote(segments[2])

        if method == "GET":
            return "GET /trips/{tripId}", {"tripId": trip_id}

    if (
        len(segments) == 4
        and segments[1] == "trips"
        and segments[2]
    ):
        trip_id = unquote(segments[2])
        action = segments[3]

        if action == "updates" and method == "POST":
            return (
                "POST /trips/{tripId}/updates",
                {"tripId": trip_id},
            )

        if action == "risk" and method == "GET":
            return (
                "GET /trips/{tripId}/risk",
                {"tripId": trip_id},
            )

        if action == "history" and method == "GET":
            return (
                "GET /trips/{tripId}/history",
                {"tripId": trip_id},
            )

    return f"{method} {path}", {}


def build_api_gateway_event(method, request_target, headers=None, body=None):
    """Construct the HTTP API v2 event expected by the existing dispatcher."""

    parsed_target = urlsplit(request_target)
    normalized_method = method.upper()

    route_key, path_parameters = _resolve_route(
        normalized_method,
        request_target,
    )

    normalized_headers = {
        str(name).lower(): str(value)
        for name, value in (headers or {}).items()
    }

    return {
        "version": "2.0",
        "routeKey": route_key,
        "rawPath": parsed_target.path,
        "rawQueryString": parsed_target.query,
        "headers": normalized_headers,
        "requestContext": {
            "http": {
                "method": normalized_method,
                "path": parsed_target.path,
                "sourceIp": "127.0.0.1",
            }
        },
        "pathParameters": path_parameters,
        "body": body,
        "isBase64Encoded": False,
    }


class FogModeRequestHandler(BaseHTTPRequestHandler):
    """Convert local HTTP requests into Lambda invocations."""

    server_version = "FogModeLocalAPI/1.0"

    def do_GET(self):
        self._handle_request()

    def do_POST(self):
        self._handle_request()

    def do_PUT(self):
        self._handle_request()

    def do_PATCH(self):
        self._handle_request()

    def do_DELETE(self):
        self._handle_request()

    def do_OPTIONS(self):
        self._handle_request()

    def _send_json_error(self, status_code, payload):
        """Send a JSON error response from the local adapter."""

        response_bytes = json.dumps(payload).encode("utf-8")

        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def _send_lambda_response(self, response):
        """Write the existing Lambda proxy response as HTTP."""

        if not isinstance(response, dict):
            raise ValueError("Lambda handler returned an invalid response.")

        status_code = int(response.get("statusCode", 500))
        body = response.get("body", "")

        if not isinstance(body, str):
            body = json.dumps(body)

        response_bytes = body.encode("utf-8")

        self.send_response(status_code)

        for name, value in response.get("headers", {}).items():
            if name.lower() not in {
                "content-length",
                "connection",
                "transfer-encoding",
            }:
                self.send_header(str(name), str(value))

        self.send_header("Content-Length", str(len(response_bytes)))
        self.end_headers()
        self.wfile.write(response_bytes)

    def _handle_request(self):
        """Read a bounded request and invoke the existing Lambda handler."""

        if self.headers.get("Transfer-Encoding"):
            self._send_json_error(
                400,
                {"error": "Transfer-Encoding is not supported."},
            )
            return

        try:
            content_length = int(
                self.headers.get("Content-Length", "0")
            )

            if content_length < 0:
                raise ValueError

        except ValueError:
            self._send_json_error(
                400,
                {"error": "Invalid Content-Length."},
            )
            return

        bytes_to_read = min(
            content_length,
            MAX_BODY_SIZE_BYTES + 1,
        )

        raw_body = self.rfile.read(bytes_to_read)

        if len(raw_body) != bytes_to_read:
            self.close_connection = True
            self._send_json_error(
                400,
                {"error": "Request body was incomplete."},
            )
            return

        if content_length > MAX_BODY_SIZE_BYTES:
            # Let the existing API dispatcher enforce its 16 KB limit.
            body = " " * (MAX_BODY_SIZE_BYTES + 1)
            self.close_connection = True
        else:
            try:
                body = raw_body.decode("utf-8") if raw_body else None
            except UnicodeDecodeError:
                self._send_json_error(
                    400,
                    {"error": "Request body must be UTF-8 encoded."},
                )
                return

        event = build_api_gateway_event(
            method=self.command,
            request_target=self.path,
            headers=self.headers,
            body=body,
        )

        try:
            response = lambda_handler(event, None)
            self._send_lambda_response(response)

        except Exception:
            LOGGER.exception("Local API adapter request failed.")
            self._send_json_error(
                500,
                {"error": "The local API server encountered an error."},
            )


def main():
    """Start the development server on loopback only."""

    port_value = os.getenv("FOG_MODE_LOCAL_PORT", str(DEFAULT_PORT))

    try:
        port = int(port_value)
    except ValueError as exc:
        raise SystemExit(
            "FOG_MODE_LOCAL_PORT must be a valid integer."
        ) from exc

    if not 1 <= port <= 65535:
        raise SystemExit(
            "FOG_MODE_LOCAL_PORT must be between 1 and 65535."
        )

    server = HTTPServer(
        ("127.0.0.1", port),
        FogModeRequestHandler,
    )

    print(
        f"Fog Mode local API listening at "
        f"http://127.0.0.1:{port}"
    )
    print("Press Ctrl+C to stop the server.")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping Fog Mode local API.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
