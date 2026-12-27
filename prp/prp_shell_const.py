"""
PRIO 104 K1b: constants of the PRP console for the settings page (gui/settings/prp_shell_section.py), which loads no
PRP runtime (tests/test_prp_r61_pure.py NEW_CONST): the password length that warns, the key formats (D.3, S29) and
the call list check. Standard library and fnc.ax25_fnc only.
"""
import base64
import re

from fnc.ax25_fnc import validate_ax25Call

PASSWORD_MIN = 10           # user decision N102 (a); shorter only warns (K-4)
KEY_LEN = 16
HEX_LEN = 32
B32_LEN = 26                # 16 bytes in Base32 without the '=' padding
NO_CALL_WILDCARDS = ('ALL', '*')
# D.2: setting -> (default, min, max); values outside are clamped, unreadable ones take the default (prp_shell.limits)
LIMITS = {
    'admin_shell_idle_min':  (60, 10, 480),     # minutes without input until the shell ends
    'admin_shell_session_h': (8, 1, 24),        # hours a session lasts at most
    'admin_shell_out_kb':    (16, 1, 256),      # output per command line, then cut
    'admin_shell_rate_pct':  (30, 10, 50),      # share of the port's air time for output (SECURITY>PRP-29: <= 50)
}
_SPACES = re.compile(r'[\s\-:]+')
_HEX = re.compile(r'[0-9A-Fa-f]{32}')
_B32 = re.compile(r'[A-Za-z2-7]{26}')


def key_texts(key: bytes) -> dict:
    """ the key to show once: hex in groups of 4 and Base32 (both pasted the same at the other end) """
    raw = bytes(key).hex()
    b32 = base64.b32encode(bytes(key)).decode('ascii').rstrip('=')
    return {'hex': '-'.join(raw[i:i + 4] for i in range(0, len(raw), 4)),
            'b32': ' '.join(b32[i:i + 4] for i in range(0, len(b32), 4))}


def parse_pasted(text) -> bytes:
    """ S29: 32 hex or 26 Base32 characters (spaces, '-' and ':' ignored) -> 16 bytes; anything else ValueError
    (never naming the text) """
    raw = _SPACES.sub('', text) if isinstance(text, str) and len(text) <= 80 else ''
    if len(raw) == HEX_LEN and _HEX.fullmatch(raw):
        return bytes.fromhex(raw)
    if len(raw) == B32_LEN and _B32.fullmatch(raw):
        key = base64.b32decode(raw.upper() + '=' * 6)
        if base64.b32encode(key).decode('ascii').rstrip('=') == raw.upper():   # no stray low bits
            return key
    raise ValueError('the key needs 32 hex or 26 Base32 characters') from None


def parse_calls(text):
    """ 'MD1ABC-2, MD3QQQ' -> (calls, None) or (None, the bad entry); '*' and 'all' are bad (never 'everyone') """
    out = []
    for item in str(text or '').replace(';', ',').replace(' ', ',').split(','):
        call = item.strip().upper()
        if not call:
            continue
        if call in NO_CALL_WILDCARDS or not validate_ax25Call(call):
            return None, call
        if call not in out:
            out.append(call)
    return out, None
