"""
The security area over the remote GUI (R80, SECURITY>KOORDINATION-770, KOORDINATION go): what a network client
gets of the security data, and how its commands name an address it never saw.

Rule (user decision 29.12. ~03:30, KOORDINATION>SECURITY-198: full remote administration over the GUI, the
encryption - TLS, VPN, SSH tunnel - is the operator's business): a remote admin gets the security data plain like
the local window, with and without TLS (the dispatcher's leaks.redact_result of secret keys stays as for every
answer). Below admin (a role that reads a security answer at all, and an unknown client: fail closed) every string
goes through mask_text: each IPv4 / IPv6 address (with a /prefix) and each host name where an address stands
becomes a TOKEN '***#' + 10 hex digits - the same for the same address while the core runs (HMAC with a key of this
process); resolve() turns a token back in the commands (an unknown one or a bare '***' is refused).

    is_remote(core, client)     a network client (also an unknown one: fail closed)
    mask(value)                 the answer below admin: leaks.redact_result, then every string masked
    plain_ok(core, client)      the client may read plain (role admin)
    mask_text(text)             one string: its addresses as tokens
    resolve(text)               a command argument: a token -> its address (JobFailed when unknown), else text
    has_token(value)            a value still holding a token or '***' (cfg_set from the net: refused)

Tk-free, standard library only (Python >= 3.8).
"""
import functools
import hashlib
import hmac
import ipaddress
import re
import secrets
import threading
from collections import OrderedDict

from core.ui_port import leaks

TOKEN_HEAD = '***#'
TOKEN_RE = re.compile(r'\*\*\*#([0-9a-f]{10})')
KNOWN_MAX = 20000               # tokens remembered (oldest handed out go first)

_KEY = secrets.token_bytes(32)  # per process: a token says nothing outside this run
_lock = threading.Lock()
_known = OrderedDict()          # token -> address

_PREFIX = r'(?:/\d{1,3})?'
# candidates, each checked by ipaddress (_is_address): IPv4 with a /prefix, IPv6 in every short form ('2001:db8::',
# '::1', with a /prefix) - a time 12:30:45, a port :10093 or std::string is no address
_ADDR = re.compile(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,3})?(?![\d.])'
                   r'|(?<![0-9a-f:])(?=[0-9a-f:]*:[0-9a-f]*:)[0-9a-f:]{2,39}(?:/\d{1,3})?(?![0-9a-z:])',
                   re.IGNORECASE)
_HOST = re.compile(r'(?i)^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}\.?$|^localhost$')
# a host name is masked where an address stands as a whole (these keys, also as items of their lists); inside free
# texts only IP addresses are (a config path 'rules.flood.mode' in the audit is no host name)
HOST_KEYS = frozenset(('key', 'target', 'net', 'nets', 'whitelist', 'trusted_proxies', 'protect', 'proxy',
                       'proxies', 'entry', 'source', 'src', 'peer', 'remote'))


def _token(address: str) -> str:
    digest = hmac.new(_KEY, address.encode('utf-8', 'replace'), hashlib.sha256).hexdigest()[:10]
    token = TOKEN_HEAD + digest
    with _lock:
        _known[token] = address
        _known.move_to_end(token)
        while len(_known) > KNOWN_MAX:
            _known.popitem(last=False)
    return token


def _is_address(match) -> bool:
    text = match.group(0)
    try:
        if '/' in text:
            ipaddress.ip_network(text, strict=False)
        else:
            ipaddress.ip_address(text)
        return True
    except ValueError:
        return False


def mask_text(text: str, whole_host: bool = False) -> str:
    """ text with its IP addresses (and, with whole_host, the text itself when it is a host name) as tokens """
    if not isinstance(text, str) or not text:
        return text
    if whole_host and _HOST.match(text.strip()):
        return _token(text.strip())
    return _ADDR.sub(lambda m: _token(m.group(0)) if _is_address(m) else m.group(0), text)


def mask(value):
    """ the security answer for a network client (see the module doc) """
    return _walk(leaks.redact_result(value))


def _walk(value, host=False):
    if isinstance(value, str):
        return mask_text(value, whole_host=host)
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {(mask_text(k, whole_host=True) if isinstance(k, str) else k):
                _walk(v, host=isinstance(k, str) and k.lower() in HOST_KEYS) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_walk(v, host) for v in value]
    return value


def resolve(text):
    """ a command argument from the net: every token -> the address it stands for; unknown token: JobFailed """
    if not isinstance(text, str) or '***' not in text:
        return text
    from core.ui_port.jobs import JobFailed

    def one(m):
        with _lock:
            address = _known.get(m.group(0))
        if address is None:
            raise JobFailed('address not known here any more - read the security window again')
        return address
    out = TOKEN_RE.sub(one, text)
    if '***' in out:
        raise JobFailed('a masked address cannot be used - read the security window again')
    return out


def has_token(value) -> bool:
    """ a value (also nested) still holding '***' - a masked address or secret the client sent back """
    if isinstance(value, str):
        return '***' in value
    if isinstance(value, dict) or hasattr(value, 'items'):
        return any(has_token(k) or has_token(v) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(has_token(v) for v in value)
    return False


def _rec(core, client):
    try:
        from core.ui_port import net_chan
        return net_chan.client_rec(core, client) if client else None
    except Exception:       # noqa: BLE001 - registry not readable: unknown
        return None


def is_remote(core, client) -> bool:
    """ a client not of the local user interface; an unknown client counts as remote (fail closed). client None:
    a direct call in the core (no dispatcher; the dispatcher always hands the id of its client) - local """
    if client is None:
        return False
    rec = _rec(core, client)
    return rec is None or getattr(rec, 'origin', '') != 'local'


def who(core, client) -> str:
    """ the audit 'who' of a security command (SecurityAdmin, admin.who_parts): 'GUI' locally, 'NET <call>' for a
    remote client (its login account; never a secret) """
    if not is_remote(core, client):
        return 'GUI'
    rec = _rec(core, client)
    origin = str(getattr(rec, 'origin', '') or 'net').upper()
    return f"{origin} {getattr(rec, 'account', '') or ''}".strip()


def plain_ok(core, client) -> bool:
    """ user decision 29.12. ~03:30 (KOORDINATION>SECURITY-196/-198): full remote administration over the GUI, the
    encryption (TLS, VPN, SSH tunnel) is the operator's business - a remote admin sees addresses plain like the
    local window, with and without TLS. Below admin (a role that reads a security answer at all: security.lines):
    masked. Fail closed: an unknown client is masked """
    rec = _rec(core, client)
    if rec is None:
        return False
    try:
        from core.ui_port.roles import rank
        return rank(getattr(rec, 'role', '')) >= rank('admin')
    except Exception:       # noqa: BLE001 - masked
        return False


def net_answer(fnc):
    """ decorator below @query (with_client=True): fnc(core, **args) as before; for a network client its answer
    through mask(), unless plain_ok (role admin: plain, the dispatcher's own redact as for every answer) """
    @functools.wraps(fnc)
    def run(core, client=None, **args):
        out = fnc(core, **args)
        if not is_remote(core, client) or plain_ok(core, client):
            return out
        return mask(out)
    return run
