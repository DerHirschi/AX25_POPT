"""
S2 (Fern-GUI, security review S4/S5): no secret crosses the facade.

    find_secrets(value) -> [(path, reason), ...]    keys that name a secret or an address, values that look like an
                                                    IP address or a host name
    redact(value)                                   copy with the values of secret and address keys replaced by
                                                    '***' (audit)

The rule: no query and no snapshot below the role admin returns a password, token, host mask, AXIP/Telnet address,
host name or a live link parameter. The test runs every registered query with sample data through find_secrets (window orders
add their sample data when they add queries).

Tk-free, standard library only (Python >= 3.8).
"""
import re

# a key that names a secret: pw, passwd, password, pass, secret, token, api_key, apikey, host_mask, priv(ate)_key
SECRET_KEY = re.compile(r'(?i)(^|[_\-.])(pw|passw\w*|pass|pin|secret\w*|token\w*|api_?key|host_?mask|priv\w*_?key'
                        r'|cookie|session_?id)($|[_\-.])')
# a key that names an address (SECURITY>KOORDINATION-252 SOLL 4a): host, addr, address, ip, axip..., telnet...
ADDR_KEY = re.compile(r'(?i)(^|[_\-.])(hosts?|host_?name|addr\w*|address\w*|ip|ipv[46]|ip_?add\w*|axip\w*'
                      r'|telnet\w*)($|[_\-.])')
# a host name: labels and any top-level domain of letters (SOLL 4b) - but not a file name (x.txt, popt_cfg.popt)
FILE_EXTS = ('py', 'pyc', 'txt', 'log', 'json', 'popt', 'cfg', 'ini', 'conf', 'md', 'rst', 'html', 'htm', 'css', 'js',
             'png', 'jpg', 'jpeg', 'gif', 'ico', 'svg', 'wav', 'mp3', 'ogg', 'zip', 'gz', 'tgz', 'bz2', 'xz', 'tar',
             'csv', 'xml', 'pdf', 'db', 'sqlite', 'bak', 'tmp', 'old', 'new', 'exe', 'sh', 'bat', 'yml', 'yaml',
             'pem', 'crt', 'key', 'so', 'dll', 'lock', 'pid', 'spec', 'toml', 'service', 'desktop')
HOSTNAME = re.compile(r'(?i)(?<![\w.-])(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?!(?:' + '|'.join(FILE_EXTS) +
                      r')(?![a-z0-9-]))[a-z]{2,24}(?![\w-])|(?i:\blocalhost\b)')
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
        elif isinstance(key, str) and ADDR_KEY.search(key):
            found.append((path, 'address key'))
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
        return {k: ('***' if isinstance(k, str) and (SECRET_KEY.search(k) or ADDR_KEY.search(k)) else redact(v))
                for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(v) for v in value]
    return value
