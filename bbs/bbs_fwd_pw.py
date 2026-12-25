"""
Password protected store & forward (OpenBCM 1.07 Kap. 11.1.3 / 11.2.3, PRIO 19).

Format as OpenBCM src/fwd.cpp putsid() / fwd_pwauswert() and src/pw.cpp genPWstring():
- The called box (incoming forward) sends its SID followed by a challenge:
      BayCom: '[OpenBCM-1.08-AB1D1FHMRW$]  7 23 49 87 34'   (each position with a leading blank)
      MD5:    '[OpenBCM-1.08-AB1D1FHMRW$] [1234567890]'
- The calling box answers with its SID followed by the answer:
      BayCom: '[PoPT-2.127-BFHM$]  ' + 30 characters, the 5 asked ones in one place
      MD5:    '[PoPT-2.127-BFHM$] ' + MD5(digits + password) as 32 lower case hex digits
- Wrong or missing answer: '*** pw failure' and the called box disconnects.

The password is the BBS password of the partner in the UserDB (as OpenBCM 'SETUSER <box> PW'); the
method is the forward setting 'sf_pw_type' of that partner (OFF / BAYCOM / MD5, OFF by default). MD2
is not supported (no MD2 in hashlib). Pure module: no Tk, no core. The password and the answers are
never logged.
"""
import logging
import secrets
import string

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cli.cli_main import login_pw as lp

SF_PW_FIELD = 'sf_pw_type'
from bbs.bbs_constant import SF_PW_TYPES      # noqa: E402 (R62: lp.PW_TYPE_OFF, BAYCOM, MD5; test pins it)
ERR_NO_PW = 'NO_PW'                 # method set, but no usable password: fail closed
BAYCOM_BLOCKS = 6                   # OpenBCM: 6 blocks of 5 characters, one holds the answer
SID_LINE_MAX = 118                  # OpenBCM fwdget(sid, 118)
FAIL_TEXT = b'*** pw failure\r'
_FILL = string.ascii_letters + string.digits


def split_sid_line(line: str):
    """ '[SID] rest' -> ('[SID]', 'rest') with exactly one separating blank taken off (OpenBCM
        klzu + 2), '[SID]' -> ('[SID]', ''). None if the line is no BBS SID ('[' ... '$]'). """
    line = str(line or '').strip('\r\n')
    if not line.startswith('[') or len(line) > SID_LINE_MAX:
        return None
    end = line.find('$]')
    if end < 0:
        return None
    sid = line[:end + 2]
    rest = line[end + 2:]
    if rest and rest[0] != ' ':
        return None                 # '[SID]x...': not a SID line
    return sid, rest[1:]


def sf_pw_cfg(fwd_cfg: dict, user_db, call: str):
    """ -> (pw_type, password) for the forward with `call`: ('OFF', '') when off,
        (pw_type, ERR_NO_PW) when a method is set but the partner has no usable password. """
    pw_type = lp.norm_pw_type((fwd_cfg or {}).get(SF_PW_FIELD, lp.PW_TYPE_OFF))
    if pw_type == lp.PW_TYPE_OFF:
        return lp.PW_TYPE_OFF, ''
    try:
        ent = user_db.get_entry(str(call or '').upper().split('-')[0], add_new=False)
    except Exception as ex:
        # fail closed (ERR_NO_PW below), but not silent (B-0318 NIT, like user_pw_cfg)
        log_throttled(logger, logging.ERROR, ('bbs_sf_pw_cfg', type(ex).__name__),
                      f"BBS forward: UserDB entry of {str(call or '').upper().split('-')[0]} not readable "
                      f"({type(ex).__name__}), forward password check fails")
        ent = None
    password = str(getattr(ent, 'bbs_pw', '') or '') if ent else ''
    if not password or (pw_type == lp.PW_TYPE_BAYCOM and not lp.baycom_challenge(password)):
        return pw_type, ERR_NO_PW
    return pw_type, password


def has_bbs_pw(user_db, call: str) -> bool:
    """ For the settings window (BS3, check_partner has_bbs_pw): does the user DB hold a BBS password for this
        partner? Only yes/no; the password itself never leaves here. Use functools.partial(has_bbs_pw, user_db). """
    try:
        ent = user_db.get_entry(str(call or '').upper().split('-')[0], add_new=False)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('bbs_has_bbs_pw', type(ex).__name__),
                      f"BBS settings: UserDB entry not readable ({type(ex).__name__})")
        return False
    return bool(ent and str(getattr(ent, 'bbs_pw', '') or ''))


class FwdPwCheck:
    """ Called box: makes the challenge behind our SID and checks the partner's answer once. """
    def __init__(self, pw_type: str, password: str, rng=None):
        self.pw_type = lp.norm_pw_type(pw_type)
        self._password = password if password != ERR_NO_PW else ''
        self._rng = rng or secrets.SystemRandom()
        self._positions = None
        self._md5_challenge = ''
        self._used = False

    @property
    def active(self) -> bool:
        return self.pw_type != lp.PW_TYPE_OFF

    def challenge(self) -> str:
        """ Text behind our SID ('' when off): ' 7 23 49 87 34' or '[1234567890]'. """
        if self.pw_type == lp.PW_TYPE_MD5:
            self._md5_challenge = lp.md5_challenge(rng=self._rng)
            return f'[{self._md5_challenge}]'
        if self.pw_type == lp.PW_TYPE_BAYCOM:
            self._positions = lp.baycom_challenge(self._password, rng=self._rng)
            if not self._positions:
                return ''
            return ''.join(f' {pos}' for pos in self._positions)
        return ''

    def check(self, rest: str) -> bool:
        """ The text behind the partner's SID. One check per challenge (no oracle). """
        if not self.active:
            return True
        if self._used or not self._password:
            return False
        self._used = True
        rest = str(rest or '')
        if self.pw_type == lp.PW_TYPE_MD5:
            return lp.md5_check(self._md5_challenge, self._password, rest.strip())
        return lp.baycom_check(self._password, self._positions, rest)


def parse_challenge(rest: str):
    """ Text behind the partner's SID -> ('MD5', digits), ('BAYCOM', positions) or None. """
    rest = str(rest or '').strip()
    if len(rest) == lp.MD5_CHALLENGE_LEN + 2 and rest[0] == '[' and rest[-1] == ']' \
            and rest[1:-1].isdigit():
        return lp.PW_TYPE_MD5, rest[1:-1]
    parts = rest.split()
    if len(parts) == lp.BAYCOM_POSITIONS and all(part.isdigit() and len(part) <= 3 for part in parts):
        return lp.PW_TYPE_BAYCOM, [int(part) for part in parts]
    return None


def make_answer(pw_type: str, password: str, rest: str, rng=None):
    """ Calling box: the text behind our SID that answers the partner's challenge, or None
        (no challenge, other method, position outside the password, no password). """
    pw_type = lp.norm_pw_type(pw_type)
    if pw_type == lp.PW_TYPE_OFF or not password or password == ERR_NO_PW:
        return None
    parsed = parse_challenge(rest)
    if parsed is None or parsed[0] != pw_type:
        return None
    if pw_type == lp.PW_TYPE_MD5:
        return lp.md5_response(parsed[1], password)
    expected = lp.baycom_expected(password, parsed[1])
    if len(expected) != lp.BAYCOM_POSITIONS:
        return None
    rng = rng or secrets.SystemRandom()
    hot = rng.randrange(BAYCOM_BLOCKS)
    blocks = [expected if i == hot else ''.join(rng.choice(_FILL) for _ in range(lp.BAYCOM_POSITIONS))
              for i in range(BAYCOM_BLOCKS)]
    return ' ' + ''.join(blocks)
