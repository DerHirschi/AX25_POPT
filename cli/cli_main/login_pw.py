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

_RE_BAYCOM = re.compile(r'(?:^|[\s>])(\d{1,3}(?:[ \t]+\d{1,3}){4})[ \t]*(?:\[\d{10}\])?[ \t]*$')
_RE_MD5 = re.compile(r'\[(\d{10})\][ \t]*$')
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
    """ The characters at the asked positions ('' if a position is outside the password). """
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
    if not password or len(challenge or '') != MD5_CHALLENGE_LEN:
        return False
    expected = md5_response(challenge, password)
    return any(secrets.compare_digest(token.lower(), expected)
               for token in _RE_HEX32.findall(answer or ''))


# ===========================================================================
# Prompt recognition (client side)
def _last_line(text: str) -> str:
    lines = [line for line in (text or '').replace('\n', '\r').split('\r') if line.strip()]
    return lines[-1] if lines else ''


def parse_login_prompt(text: str) -> dict:
    """ Looks at the last non-empty line only.
        -> {'baycom': [5 positions] or None, 'md5': '10 digits' or None} """
    line = _last_line(text)
    ret = {'baycom': None, 'md5': None}
    match = _RE_BAYCOM.search(line)
    if match:
        ret['baycom'] = [int(num) for num in match.group(1).split()]
    match = _RE_MD5.search(line)
    if match:
        ret['md5'] = match.group(1)
    return ret


def login_answer(pw_type: str, password: str, prompt: str):
    """ Client answer to a login prompt without line end, or None if the prompt does not fit.
        BayCom without fill characters (BaycomLogin adds fill/fake answers itself). """
    if not password:
        return None
    parsed = parse_login_prompt(prompt)
    pw_type = norm_pw_type(pw_type, PW_TYPE_BAYCOM)
    if pw_type == PW_TYPE_MD5:
        if parsed['md5']:
            return md5_response(parsed['md5'], password)
        return None
    if pw_type == PW_TYPE_BAYCOM and parsed['baycom']:
        return baycom_expected(password, parsed['baycom']) or None
    return None
