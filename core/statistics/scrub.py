"""
    PoPT - cleaning of log and audit texts (scrub), the pure part of core/statistics/log_ring.py: no handler, no
    ring, no state - the route audit window cleans its CSV rows with it (S2 IMPORT_PURE, R58, NETROM-128).
    The default host mask (cfg.log_helpers.mask_host, the installation key) is loaded only when a text is cleaned.
"""
import re

TEXT_MAX = 240              # characters per entry after cleaning
RAW_MAX = 2000              # characters looked at (bounded regex work per line)
MASK = '***'

_SECRET_WORDS = (r'pass(?:word|wd)?|passwort|kennwort|pw|pwd|secret|token|api[_-]?key|apikey|key|auth'
                 r'|authorization|hmac|cookie|session(?:id)?|sig(?:nature)?|credentials?|otp|pin')
_PW_WORDS = r'password|passwd|passwort|kennwort|pw|pwd'      # not 'pass' alone: 'pass through'
_VALUE = r'("[^"]*"|\'[^\']*\'|[^\s,;]+)'
# key=value / key: value / key="value"
_KEY_VALUE = re.compile(r'(?i)\b(' + _SECRET_WORDS + r')(\s*[=:]\s*)' + _VALUE)
# password words also with a blank: 'password geheim', 'PW geheim'
_PW_BLANK = re.compile(r'(?i)\b(' + _PW_WORDS + r')(\s+)(?![=:])' + _VALUE)
# scheme://user:password@host and scheme://user@host
_URL_USER = re.compile(r'(?i)\b([a-z][a-z0-9+.\-]*://)[^\s/@]+@')
# HTTP auth schemes
_AUTH_SCHEME = re.compile(r'(?i)\b(bearer|basic|digest)\s+[A-Za-z0-9._~+/=\-]{6,}')
# call:password, call-ssid:password (a call directly followed by ':' and a word)
_CALL_PW = re.compile(r'\b([A-Z]{1,2}[0-9][A-Z]{1,4}(?:-[0-9]{1,2})?):(?=\S)[^\s,;]+')
_EMAIL = re.compile(r'\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b')
_IPV4 = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
_IPV6 = re.compile(r'(?<![\w:.])(?:[0-9A-Fa-f]{0,4}:){2,7}(?:[0-9A-Fa-f]{0,4}|(?:\d{1,3}\.){3}\d{1,3})'
                   r'(?:%[\w.]+)?(?![\w:])')
_LONG_HEX = re.compile(r'\b[0-9A-Fa-f]{16,}\b')
_LONG_B64 = re.compile(r'(?<![\w+/=])(?=[A-Za-z0-9+/_\-]*[0-9])(?=[A-Za-z0-9+/_\-]*[A-Za-z])'
                       r'[A-Za-z0-9+/_\-]{24,}={0,2}(?![\w+/=])')
_CONTROL = re.compile(r'[\x00-\x08\x0b-\x1f\x7f]')


def _default_mask(host: str) -> str:
    from cfg.log_helpers import mask_host
    return mask_host(host)


def _is_ipv6(text: str) -> bool:
    """ compressed ('::') or all eight groups; '12:30:45' (a time) and MAC addresses are not """
    addr = text.split('%', 1)[0]
    return any(c.isalnum() for c in addr) and ('::' in addr or addr.count(':') == 7)


def scrub(text, mask_host=_default_mask, max_len: int = TEXT_MAX) -> str:
    """ text without secrets, addresses and control characters, at most max_len characters """
    text = _CONTROL.sub('?', str(text if text is not None else '')[:RAW_MAX])
    text = _URL_USER.sub(lambda m: m.group(1) + MASK + '@', text)
    text = _AUTH_SCHEME.sub(lambda m: m.group(1) + ' ' + MASK, text)
    text = _KEY_VALUE.sub(lambda m: m.group(1) + m.group(2) + MASK, text)
    text = _PW_BLANK.sub(lambda m: m.group(1) + m.group(2) + MASK, text)
    text = _EMAIL.sub(MASK + '@' + MASK, text)
    text = _IPV6.sub(lambda m: _safe_mask(m.group(0), mask_host) if _is_ipv6(m.group(0)) else m.group(0), text)
    text = _IPV4.sub(lambda m: _safe_mask(m.group(0), mask_host), text)
    text = _CALL_PW.sub(lambda m: m.group(1) + ':' + MASK, text)
    text = _LONG_HEX.sub(MASK, text)
    text = _LONG_B64.sub(MASK, text)
    text = text.replace('\n', ' ⏎ ').replace('\r', ' ').replace('\t', ' ')
    return text if len(text) <= max_len else text[:max_len - 1] + '…'


def _safe_mask(host: str, mask_host) -> str:
    try:
        return mask_host(host) or MASK
    except Exception:   # inside a log handler: logging here would recurse; mask everything instead
        return MASK
