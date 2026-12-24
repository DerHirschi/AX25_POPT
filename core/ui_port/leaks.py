"""
S2 (Fern-GUI, security review S4/S5): no secret crosses the facade.

    find_secrets(value) -> [(path, reason), ...]    keys that name a secret, values that look like an IP address
    redact(value)                                   copy with the values of secret keys replaced by '***' (audit)

The rule: no query and no snapshot below the role admin returns a password, token, host mask, AXIP/Telnet address,
host name or a live link parameter. The test runs every registered query with sample data through find_secrets (window orders
add their sample data when they add queries).

Tk-free, standard library only (Python >= 3.8).
"""
import re

# a key that names a secret: pw, passwd, password, pass, secret, token, api_key, apikey, host_mask, priv(ate)_key
SECRET_KEY = re.compile(r'(?i)(^|[_\-.])(pw|passw\w*|pass|pin|secret\w*|token\w*|api_?key|host_?mask|priv\w*_?key'
                        r'|cookie|session_?id)($|[_\-.])')
# a host name: labels and a top-level domain people use for stations and links (not file names like x.txt)
HOST_TLDS = ('de', 'at', 'ch', 'eu', 'uk', 'nl', 'be', 'fr', 'it', 'pl', 'cz', 'dk', 'se', 'no', 'fi', 'us', 'ca',
             'com', 'net', 'org', 'info', 'io', 'biz', 'ham', 'radio', 'local', 'lan', 'home', 'arpa', 'test',
             'example', 'invalid', 'internal', 'ampr')
HOSTNAME = re.compile(r'(?i)(?<![\w.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:' + '|'.join(HOST_TLDS) +
                      r')(?![\w-])|(?i:\blocalhost\b)')
IPV4 = re.compile(r'(?<![\d.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![\d.])')
# full form, or shortened with '::' and a group after it (a time like 12:30:45, a port :10093 or std::string is
# none)
_H = r'[0-9a-f]{1,4}'
IPV6 = re.compile(r'(?i)(?<![0-9a-f:])(?:(?:' + _H + r':){7}' + _H +
                  r'|(?:' + _H + r'(?::' + _H + r'){0,6})?::' + _H + r'(?::' + _H + r'){0,6})(?![0-9a-f:])')


def _walk(value, path):
    if isinstance(value, dict) or hasattr(value, 'items'):
        for key, item in value.items():
            yield f'{path}.{key}' if path else str(key), key, item
            yield from _walk(item, f'{path}.{key}' if path else str(key))
    elif isinstance(value, (list, tuple)):
        for i, item in enumerate(value):
            yield f'{path}[{i}]', None, item
            yield from _walk(item, f'{path}[{i}]')


def find_secrets(value) -> list:
    found = []
    if isinstance(value, str):
        found.extend(_scan_str('', value))
    for path, key, item in _walk(value, ''):
        if isinstance(key, str) and SECRET_KEY.search(key):
            found.append((path, 'secret key'))
        if isinstance(item, str):
            found.extend(_scan_str(path, item))
    return found


def _scan_str(path, text):
    out = []
    if any(all(int(p) <= 255 for p in m.groups()) for m in IPV4.finditer(text)):
        out.append((path, 'IPv4 address'))
    if IPV6.search(text):
        out.append((path, 'IPv6 address'))
    if HOSTNAME.search(text):
        out.append((path, 'host name'))
    return out


def redact(value):
    if isinstance(value, dict) or hasattr(value, 'items'):
        return {k: ('***' if isinstance(k, str) and SECRET_KEY.search(k) else redact(v)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
