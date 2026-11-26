import http.client
import json
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener


class JsonError(Exception):
    def __init__(self, status: int, error: str, **details):
        super().__init__(error)
        self.status = status
        self.body = dict(error=error, **details)


class UpstreamTransportError(Exception):
    """The upstream did not provide a definitive HTTP response."""


@dataclass(frozen=True)
class JsonResponse:
    status: int
    body: dict


@dataclass(frozen=True)
class Endpoint:
    method: str
    pattern: str
    action: Callable[[dict, dict], JsonResponse]

    def match(self, method: str, path: list[str]) -> dict | None:
        pattern = self.pattern.split('/')[1:]
        if method != self.method or len(path) != len(pattern):
            return None
        params = {}
        for segment, part in zip(pattern, path):
            if segment.startswith('{') and part:
                params[segment[1:-1]] = part
            elif segment != part:
                return None
        return params


def require_text(body: dict, key: str) -> str:
    value = body.get(key)
    if not isinstance(value, str) or not value.strip():
        raise JsonError(422, 'invalid_field', field=key)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as exc:
        raise JsonError(422, 'invalid_field', field=key) from exc
    return value


def require_number(value: object, field: str, *, path: bool = False) -> int:
    if path and isinstance(value, str) and len(value) <= 19 and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or not 1 <= value <= 2**63 - 1:
        raise JsonError(422, 'invalid_field', field=field)
    return value


def make_handler(endpoints: list[Endpoint]) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            self._dispatch()

        def do_POST(self):
            self._dispatch()

        def log_message(self, _format, *_args):
            pass

        def _read_body(self, *, allow_empty: bool = False) -> dict:
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if length <= 0:
                    if allow_empty:
                        return {}
                    raise ValueError('empty body')
                raw = self.rfile.read(length)
                if not raw:
                    if allow_empty:
                        return {}
                    raise ValueError('empty body')
                body = json.loads(raw)
            except (ValueError, UnicodeError) as exc:
                raise JsonError(400, 'invalid_json') from exc
            if not isinstance(body, dict):
                raise JsonError(400, 'expected_json_object')
            return body

        def _dispatch(self):
            try:
                path = [unquote(part, errors='strict') for part in self.path.partition('?')[0].split('/')[1:]]
                for endpoint in endpoints:
                    params = endpoint.match(self.command, path)
                    if params is not None:
                        if self.command == 'POST':
                            allow_empty = endpoint.pattern.endswith(('/flip', '/discard'))
                            body = self._read_body(allow_empty=allow_empty)
                        else:
                            body = {}
                        response = endpoint.action(params, body)
                        break
                else:
                    raise JsonError(404, 'unknown_endpoint')
            except UnicodeError:
                response = JsonResponse(400, {'error': 'invalid_path'})
            except JsonError as exc:
                response = JsonResponse(exc.status, exc.body)
            except Exception:
                response = JsonResponse(500, {'error': 'internal_error'})
            payload = json.dumps(response.body, separators=(',', ':')).encode('utf-8')
            try:
                self.send_response(response.status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            except (BrokenPipeError, ConnectionResetError):
                return

    return Handler


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, message, headers, newurl):
        return None


def validate_loopback_url(base_url: str) -> None:
    parsed = urlsplit(base_url)
    if (parsed.scheme != 'http' or parsed.hostname != '127.0.0.1' or parsed.port is None
            or parsed.username is not None or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ValueError('use a loopback HTTP base URL with an explicit port')


def get_json(base_url: str, path: str) -> dict:
    validate_loopback_url(base_url)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    try:
        try:
            with opener.open(base_url.rstrip('/') + path, timeout=15) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                result = json.load(exc)
            if not isinstance(result, dict) or not isinstance(result.get('error'), str):
                raise ValueError('invalid error payload')
            error = result.pop('error')
            raise JsonError(exc.code, error, **result) from exc
        if not isinstance(result, dict):
            raise ValueError('invalid response payload')
        return result
    except (URLError, OSError, http.client.HTTPException, ValueError) as exc:
        raise JsonError(503, 'editorial_unavailable') from exc


def request_json(method: str, base_url: str, path: str, payload: dict | None = None) -> dict:
    validate_loopback_url(base_url)
    opener = build_opener(ProxyHandler({}), _NoRedirect())
    data = None
    headers = {}
    if payload is not None:
        data = json.dumps(payload).encode('utf-8')
        headers['Content-Type'] = 'application/json'
    request = Request(base_url.rstrip('/') + path, data=data, headers=headers, method=method)
    try:
        try:
            with opener.open(request, timeout=15) as response:
                result = json.load(response)
        except HTTPError as exc:
            with exc:
                result = json.load(exc)
            if not isinstance(result, dict) or not isinstance(result.get('error'), str):
                raise ValueError('invalid error payload')
            error = result.pop('error')
            raise JsonError(exc.code, error, **result) from exc
        if not isinstance(result, dict):
            raise ValueError('invalid response payload')
        return result
    except JsonError:
        raise
    except (URLError, OSError, http.client.HTTPException, ValueError) as exc:
        raise UpstreamTransportError('board_unavailable') from exc


def serve_loopback(endpoints: list[Endpoint], port: int) -> ThreadingHTTPServer:
    return ThreadingHTTPServer(('127.0.0.1', port), make_handler(endpoints))
