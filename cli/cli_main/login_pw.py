"""
Password procedures for logins over packet radio: BayCom positions and MD5 challenge/response.
Pure functions, no Tk, no core objects.

BayCom (OpenBCM 1.07 manual ch. 11.1, TNN l7ccp.c / l7utils.c get_password):
    The station asks for 5 different positions of the password string (1-based, never a blank),
    e.g. 'MD2BBS>  9 19 27 12 38'. The answer must contain these 5 characters in a row, optionally
    hidden in random characters; only the first 80 characters count.
MD5 (OpenBCM 1.07 manual ch. 11.2):
    The station sends exactly 10 random digits in brackets, e.g. 'MD2BBS> [1234567890]'. The answer
    is MD5(digits + password) as 32 hex digits (RFC 1321).
FBB answers SYS with both in one line: 'MD2BBS>  12 53 45 28 92  [0852415395]' (the number there
is meant for MD2, which PoPT does not support).
"""
import hashlib
import re
import secrets

PW_TYPE_OFF = 'OFF'
PW_TYPE_BAYCOM = 'BAYCOM'
PW_TYPE_MD5 = 'MD5'
PW_TYPES = (PW_TYPE_OFF, PW_TYPE_BAYCOM, PW_TYPE_MD5)

BAYCOM_POSITIONS = 5
BAYCOM_ANSWER_MAX = 80          # TNN cuts the answer at 80 characters
MD5_CHALLENGE_LEN = 10
USER_PW_MAX = 39                # OpenBCM: max. length of a user password

_RE_BAYCOM = re.compile(r'(?:^|[\s>])(\d{1,3}(?:[ \t]+\d{1,3}){4})[ \t]*(?:\[\d{10}\])?[ \t]*\Z')
_RE_MD5 = re.compile(r'\[(\d{10})\][ \t]*\Z')
_RE_HEX32 = re.compile(r'[0-9a-fA-F]{32}')


def norm_pw_type(value, default=PW_TYPE_OFF) -> str:
    """ Config/DB value -> one of PW_TYPES (unknown values -> default). """
    val = str(value or '').strip().upper()
    if val in PW_TYPES:
        return val
    return default


# ===========================================================================
# BayCom
def baycom_challenge(password: str, count=BAYCOM_POSITIONS, rng=None):
    """ 1-based positions to ask for, or None if the password has no usable character.
        Positions are different and never a blank (TNN). With fewer than 5 usable characters
        positions repeat (old PoPT behaviour, a short password must not lock its owner out). """
    rng = rng or secrets.SystemRandom()
    usable = [i + 1 for i, char in enumerate(password or '') if char != ' ']
    if not usable:
        return None
    if len(usable) >= count:
        return rng.sample(usable, count)
    return [rng.choice(usable) for _ in range(count)]


def format_baycom_challenge(positions) -> str:
    return ' '.join(str(pos) for pos in positions)


def baycom_expected(password: str, positions) -> str:
    """ The characters at the asked positions ('' if a position is outside the password or none
        were asked). """
    if not password or not positions:
        return ''
    res = ''
    for pos in positions:
        if not 0 < int(pos) <= len(password):
            return ''
        res += password[int(pos) - 1]
    return res


def baycom_check(password: str, positions, answer: str) -> bool:
    expected = baycom_expected(password, positions)
    if not expected:
        return False
    return expected in (answer or '')[:BAYCOM_ANSWER_MAX]


# ===========================================================================
# MD5
def md5_challenge(rng=None) -> str:
    """ Exactly 10 random digits (OpenBCM, FBB, BayBox). """
    rng = rng or secrets.SystemRandom()
    return ''.join(str(rng.randrange(10)) for _ in range(MD5_CHALLENGE_LEN))


def _pw_bytes(text: str) -> bytes:
    try:
        return text.encode('latin-1')
    except UnicodeEncodeError:
        return text.encode('utf-8')


def md5_response(challenge: str, password: str) -> str:
    """ MD5(challenge + password) as 32 lower case hex digits. """
    return hashlib.md5(_pw_bytes(challenge) + _pw_bytes(password)).hexdigest()


def md5_check(challenge: str, password: str, answer: str) -> bool:
    """ Only the first 32 hex digit token of the answer counts (one guess per login). """
    if not password or len(challenge or '') != MD5_CHALLENGE_LEN:
        return False
    match = _RE_HEX32.search(answer or '')
    if not match:
        return False
    return secrets.compare_digest(match.group(0).lower(), md5_response(challenge, password))


# ===========================================================================
# Prompt recognition (client side)
def _last_line(text: str) -> str:
    lines = [line for line in (text or '').replace('\n', '\r').split('\r') if line.strip()]
    return lines[-1] if lines else ''


_ALIAS = r'[A-Z0-9#_-]{1,9}'

# Old PoPT SYS servers ask 'Enter password chars> 2 5 1 4 3' (BayCom only, without call)
LEGACY_POPT_PROMPT = 'ENTER PASSWORD CHARS>'


def _prompt_rest(line: str, expected_call: str):
    """ The text after the prompt of the expected station or None.
        OpenBCM/FBB 'CALL[-SSID]> ', TNN 'ALIAS:CALL[-SSID]> ' or 'CALL[-SSID]:ALIAS> ',
        BPQ 'ALIAS:CALL[-SSID]} '. """
    base = str(expected_call or '').upper().split('-')[0]
    if not base:
        return None
    # BPQ ends the prompt with '}' ('ALIAS:CALL} ')
    # TNN aliases may contain '-' (e.g. 'MD2-GW'); max. 6 in TNN, 9 allowed here
    match = re.match(r'^\s*(?:' + _ALIAS + r':)?' + re.escape(base) +
                     r'(?:-\d{1,2})?(?::' + _ALIAS + r')?[>}]\s*', line.upper())
    if match:
        return line[match.end():]
    if line.upper().lstrip().startswith(LEGACY_POPT_PROMPT):
        return '\x00' + line.upper().lstrip()[len(LEGACY_POPT_PROMPT):]      # mark: BayCom only
    return None


def parse_login_prompt(text: str, expected_call=None, legacy_ok=True) -> dict:
    """ Looks at the last non-empty line only.
        With expected_call (client side) the line must be the prompt of that station and contain
        nothing but the challenge; old PoPT 'Enter password chars>' is taken for BayCom only and only
        with legacy_ok (manual SYS login).
        -> {'baycom': [5 positions] or None, 'md5': '10 digits' or None} """
    line = _last_line(text)
    ret = {'baycom': None, 'md5': None}
    if expected_call is not None:
        rest = _prompt_rest(line, expected_call)
        if rest is None:
            return ret
        legacy = rest.startswith('\x00')
        if legacy and not legacy_ok:
            return ret
        rest = rest.lstrip('\x00')
        match = re.fullmatch(r'\s*(\d{1,3}(?:[ \t]+\d{1,3}){4})?[ \t]*(?:\[(\d{10})\])?[ \t]*', rest)
        if not match or (legacy and match.group(2)):     # old PoPT: exactly 5 numbers, nothing else (U-2)
            return ret
        if match.group(1):
            ret['baycom'] = [int(num) for num in match.group(1).split()]
        if match.group(2) and not legacy:
            ret['md5'] = match.group(2)
        return ret
    match = _RE_BAYCOM.search(line)
    if match:
        ret['baycom'] = [int(num) for num in match.group(1).split()]
    match = _RE_MD5.search(line)
    if match:
        ret['md5'] = match.group(1)
    return ret


# BPQ node (G8BPQ, PASSWORD command; DEV-TestBBS capture of BPQ32 4.09b, TESTBBS>CLI-1):
# every reply starts with 'ALIAS:CALL} ', the challenge is 'ALIAS:CALL} n n n n n ' (positions from 1),
# the answer must be 'PASSWORD <5 characters>' exactly, success is 'ALIAS:CALL} Ok', a wrong answer
# gets no reply at all.
BPQ_LOGIN_CMD = 'PASSWORD'


def _bpq_rest(text: str, expected_call: str):
    """ The text after the '}' prompt of the expected station in the last line, or None. """
    line = _last_line(text)
    rest = _prompt_rest(line, expected_call)
    if rest is None or rest.startswith('\x00'):
        return None
    head = line[:len(line) - len(rest)].rstrip()
    if not head.endswith('}'):
        return None
    return rest


def is_bpq_prompt(text: str, expected_call: str) -> bool:
    """ BPQ challenge of the expected station: '}' prompt and 5 positions, nothing else. """
    rest = _bpq_rest(text, expected_call)
    if rest is None:
        return False
    return re.fullmatch(r'\s*\d{1,3}(?:[ \t]+\d{1,3}){4}[ \t]*', rest) is not None


def is_login_ok(text: str, expected_call: str, ok_text: str = 'Ok') -> bool:
    """ Success text of the expected station after a BPQ login ('ALIAS:CALL} Ok'); ok_text from the
        system profile (cli/cli_main/login_profile.py). """
    rest = _bpq_rest(text, expected_call)
    return rest is not None and bool(ok_text) and rest.strip().upper() == str(ok_text).strip().upper()


def login_answer(pw_type: str, password: str, prompt: str, expected_call: str):
    """ Client answer to the login prompt of expected_call without line end, or None if the
        prompt does not fit. BayCom without fill characters (BaycomLogin adds fill/fake answers). """
    if not password:
        return None
    parsed = parse_login_prompt(prompt, expected_call)
    pw_type = norm_pw_type(pw_type, PW_TYPE_BAYCOM)
    if pw_type == PW_TYPE_MD5:
        if parsed['md5']:
            return md5_response(parsed['md5'], password)
        return None
    if pw_type == PW_TYPE_BAYCOM and parsed['baycom']:
        return baycom_expected(password, parsed['baycom']) or None
    return None
