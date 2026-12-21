"""PRIO 62: no user data in shipped system profiles and their sample captures (sketch §11.2).

Used by tests/test_sysprofile_no_userdata.py; the loader tests (SP0, DEV-CLI) may use it too.
Allowed: calls MD<n>xxx and placeholders like <CALL>, IPs from RFC 5737, ports 10093+n, values <= 80 characters.
Forbidden: other calls, other IPs, other ports, password/secret keys with a value, locators, mail addresses.
"""
import ipaddress
import os
import re

VALUE_MAX = 80
# names of software and protocols that look like a call but are none (extend with care)
CALL_LIKE_WORDS = frozenset(('W0RLI',))

_CALL_RE = re.compile(r'(?<![A-Z0-9])((?:[A-Z]{1,2}|[0-9][A-Z])[0-9][A-Z]{1,4})(?:-[0-9]{1,2})?(?![A-Z0-9])')
_OWN_CALL_RE = re.compile(r'^MD[0-9][A-Z]{1,3}$')
_IP_RE = re.compile(r'(?<![0-9.])([0-9]{1,3}(?:\.[0-9]{1,3}){3})(?![0-9.])')
_PORT_RE = re.compile(r'(?i)\bport\s*[=:]?\s*([0-9]{2,5})\b|(?<=[0-9a-z\]]):([0-9]{4,5})\b')
_SECRET_KEY_RE = re.compile(r'(?i)^\s*[\w.]*(?:pw|passw|secret|token)[\w.]*\s*[=:]\s*\S')
_LOCATOR_RE = re.compile(r'(?<![A-Z0-9])[A-R]{2}[0-9]{2}[A-X]{2}(?:[0-9]{2})?(?![A-Z0-9])')
_MAIL_RE = re.compile(r'[\w.+-]+@[\w-]+\.[\w.]+')
_DOC_NETS = tuple(ipaddress.ip_network(n) for n in ('192.0.2.0/24', '198.51.100.0/24', '203.0.113.0/24'))


def _ini_value(line: str):
    """ Value of a 'key = value' line without the trailing ';' comment, or None. """
    stripped = line.strip()
    if not stripped or stripped[0] in '#;[' or '=' not in stripped:
        return None
    value = stripped.split('=', 1)[1]
    if ' ;' in value:
        value = value.split(' ;', 1)[0]
    return value.strip()


def problems_in_text(text: str, is_ini: bool = False) -> list:
    """ List of (line number, kind) for everything that looks like user data. Never quotes the hit. """
    found = []
    for num, line in enumerate(text.splitlines(), 1):
        upper = line.upper()
        for match in _CALL_RE.finditer(upper):
            word = match.group(1)
            if word not in CALL_LIKE_WORDS and not _OWN_CALL_RE.match(word):
                found.append((num, 'call'))
        for match in _IP_RE.finditer(line):
            try:
                addr = ipaddress.ip_address(match.group(1))
            except ValueError:
                continue
            if not any(addr in net for net in _DOC_NETS):
                found.append((num, 'ip'))
        for match in _PORT_RE.finditer(line):
            port = int(match.group(1) or match.group(2))
            if not 10093 <= port <= 10199:
                found.append((num, 'port'))
        if _SECRET_KEY_RE.match(line):
            found.append((num, 'secret'))
        if _LOCATOR_RE.search(upper):
            found.append((num, 'locator'))
        if _MAIL_RE.search(line):
            found.append((num, 'mail'))
        if is_ini:
            value = _ini_value(line)
            if value is not None and len(value.strip('"')) > VALUE_MAX:
                found.append((num, 'long'))
    return found


def shipped_files(root: str) -> list:
    """ All files under cfg/sysprofile/ and tests/sysprofile_samples/ of the repo root. """
    files = []
    for rel in (('cfg', 'sysprofile'), ('tests', 'sysprofile_samples')):
        base = os.path.join(root, *rel)
        for dirpath, _dirs, names in os.walk(base):
            for name in sorted(names):
                if name.endswith(('.ini', '.txt')):
                    files.append(os.path.join(dirpath, name))
    return files
