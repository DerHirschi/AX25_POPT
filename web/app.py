"""
Request routing of one web area (DEV-Web W0). Tk-free, no network code here.

Data never goes out as HTML: API answers are JSON, the pages are static files that insert the
data with textContent (PLAN_WEB §3.1). Every route declares whether it needs the CSRF token
(default: every POST/DELETE) and whether it needs a logged-in user.
"""
import json

JSON_TYPE = 'application/json; charset=utf-8'

REASONS = {
    200: 'OK', 204: 'No Content', 304: 'Not Modified', 400: 'Bad Request', 401: 'Unauthorized',
    403: 'Forbidden', 404: 'Not Found', 405: 'Method Not Allowed', 408: 'Request Timeout',
    411: 'Length Required', 413: 'Content Too Large', 429: 'Too Many Requests',
    431: 'Request Header Fields Too Large', 500: 'Internal Server Error', 501: 'Not Implemented',
    503: 'Service Unavailable', 505: 'HTTP Version Not Supported',
}


class Request:
    __slots__ = ('method', 'path', 'query', 'headers', 'body', 'ip', 'session', 'area', 'cookie', 'conn')

    def __init__(self, method: str, path: str, query: str, headers, body: bytes, ip: str, area: str):
        self.method = method
        self.path = path
        self.query = query
        self.headers = headers
        self.body = body
        self.ip = ip
        self.area = area
        self.session = None
        self.cookie = ''
        self.conn = None        # the ConnState of the TCP connection (gui listener: token binding, S3.1)

    def json(self):
        """ Body as JSON object; None if it is none. """
        try:
            data = json.loads(self.body.decode('utf-8'))
        except Exception:           # also RecursionError of deeply nested JSON (R20b W-S1)
            return None
        return data if isinstance(data, dict) else None


class Response:
    __slots__ = ('status', 'body', 'ctype', 'headers', 'cache', 'reason', 'keep', 'sent')

    def __init__(self, status: int = 200, body: bytes = b'', ctype: str = JSON_TYPE, headers=None,
                 cache: str = 'no-store', reason: str = ''):
        self.status = int(status)
        self.body = body
        self.ctype = ctype
        self.headers = list(headers or ())
        self.cache = cache
        self.reason = reason        # for the security report of a refused request (http_bad), not sent
        self.keep = False           # True: keep-alive also after a 4xx answer (gui listener: the token's connection)
        self.sent = None            # sent(ok): called once the answer is written (or failed) - fern_gui.md §5.3 M2


def json_response(data, status: int = 200, headers=None) -> Response:
    body = json.dumps(data, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    return Response(status, body, JSON_TYPE, headers)


def error_response(status: int, reason: str = '') -> Response:
    resp = json_response({'error': status}, status)
    resp.reason = reason
    return resp


class Route:
    __slots__ = ('fn', 'csrf', 'auth', 'role')

    def __init__(self, fn, csrf: bool, auth: bool, role: str):
        self.fn = fn
        self.csrf = csrf
        self.auth = auth
        self.role = role


class App:
    """ Routes of one area; the listener decides the area, so a route of the other area simply
    does not exist here (404), whatever cookie the client sends. """

    def __init__(self, area: str):
        self.area = area
        self.routes = {}        # (method, path) -> Route

    def route(self, method: str, path: str, fn, csrf=None, auth: bool = False, role: str = ''):
        method = method.upper()
        if csrf is None:
            csrf = method not in ('GET', 'HEAD')
        if method in ('POST', 'DELETE') and not csrf:
            raise ValueError(f'{method} {path}: state changing route without CSRF token')
        self.routes[(method, path)] = Route(fn, bool(csrf), bool(auth or role), role)

    def find(self, method: str, path: str):
        """ -> (Route | None, allowed methods of the path) """
        route = self.routes.get((method, path))
        if route is None and method == 'HEAD':
            route = self.routes.get(('GET', path))
        allowed = sorted({m for (m, p) in self.routes if p == path})
        return route, allowed
