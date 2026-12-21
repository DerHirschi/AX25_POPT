"""
Static files of a web area (DEV-Web W0): loaded once into memory at start.

Only files below web/static/<area>/ with a known extension and a plain name are served, so a
request path can never leave that directory (no path is ever joined from the request).
ETag = SHA-256 prefix of the content; gzip variant prepared once for text files above 1 KiB.
"""
import gzip
import hashlib
import os
import re

STATIC_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'static')

MIME = {
    '.html': 'text/html; charset=utf-8',
    '.css': 'text/css; charset=utf-8',
    '.js': 'text/javascript; charset=utf-8',
    '.json': 'application/json; charset=utf-8',
    '.svg': 'image/svg+xml',
    '.png': 'image/png',
    '.ico': 'image/x-icon',
    '.txt': 'text/plain; charset=utf-8',
}
_COMPRESS = ('.html', '.css', '.js', '.json', '.svg', '.txt')
_NAME_RE = re.compile(r'^[a-z0-9][a-z0-9_.-]{0,63}$')
MAX_FILE = 2 * 1024 * 1024


class StaticFile:
    __slots__ = ('body', 'gz', 'etag', 'ctype')

    def __init__(self, body: bytes, ctype: str, compress: bool):
        self.body = body
        self.ctype = ctype
        self.etag = '"' + hashlib.sha256(body).hexdigest()[:20] + '"'
        self.gz = None
        if compress and len(body) > 1024:
            packed = gzip.compress(body, 9, mtime=0)       # mtime= since Python 3.8
            if len(packed) < len(body):
                self.gz = packed


def load_area(area: str, root: str = STATIC_ROOT) -> dict:
    """ {'/': StaticFile(index.html), '/app.css': …} for web/static/<area>/ and web/static/common/. """
    files = {}
    for sub in ('common', area):
        base = os.path.join(root, sub)
        if not os.path.isdir(base):
            continue
        for name in sorted(os.listdir(base)):
            ext = os.path.splitext(name)[1].lower()
            path = os.path.join(base, name)
            if ext not in MIME or not _NAME_RE.match(name) or not os.path.isfile(path) or os.path.islink(path):
                continue
            if os.path.getsize(path) > MAX_FILE:
                continue
            with open(path, 'rb') as f:
                body = f.read()
            files['/' + name] = StaticFile(body, MIME[ext], ext in _COMPRESS)
    if '/index.html' in files:
        files['/'] = files['/index.html']
    return files
