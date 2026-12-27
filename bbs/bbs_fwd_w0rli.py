"""
W0RLI/MBL forward (one mail per exchange, no batch), for partners without the FBB feature 'F'
(XRouter, BPQ in MBL mode, old boxes). KOORDINATION>BBS-39.

Spec: BBS_Specification (W0RLI), sections 1-3:
    SLAVE:  [SID] / text / prompt '>'          MASTER: [SID]         SLAVE: '>'
    MASTER: 'SB WANT @ ALLUS < MD1ABC $1029_MD1BBS'   SLAVE: 'OK' | 'NO' (| 'REJ' / 'LATER' with R)
    MASTER: subject, R: lines, blank line, text, ^Z   SLAVE: '>'
    ...    MASTER: 'F>' (reverse: roles change, the master answers with 'F>' instead of '>')
Answers: only the first letter counts (O/N/R/L/H/E), our answers are the full words.
Pure module: no Tk, no core, no database.
"""
import re

from bbs.bbs_charset import prop_addr_ok, prop_bid_ok
from bbs.bbs_constant import (FWD_RESP_OK, FWD_RESP_N_OK, FWD_RESP_REJ, FWD_RESP_LATER, FWD_RESP_HLD,
                              FWD_RESP_ERR, GET_MSG_STRUC)

from bbs.bbs_constant import MODE_AUTO, MODE_FBB, MODE_W0RLI, FWD_MODES     # noqa: E402,F401 (R62: old names)
FWD_MODE_FIELD = 'fwd_mode'

PROMPT = b'>\r'
REV_FWD = b'F>\r'

_RESPONSE = {'O': FWD_RESP_OK, 'Y': FWD_RESP_OK, 'N': FWD_RESP_N_OK, 'R': FWD_RESP_REJ,
             'L': FWD_RESP_LATER, 'H': FWD_RESP_HLD, 'E': FWD_RESP_ERR}

_SEND_CMD = re.compile(r'^S([BPT]?)\s+(\S.*)\Z', re.IGNORECASE)


def norm_fwd_mode(value) -> str:
    value = str(value or '').strip().upper()
    return value if value in FWD_MODES else MODE_AUTO


def sid_features(features, pms_cfg: dict, fwd_cfg: dict) -> list:
    """ Our SID features for this partner: 'B' in front when binary mode is on (global and for the
        partner), no 'F'/'B' when the partner is set to W0RLI (the partner then never starts FBB). """
    feats = [str(feat) for feat in features if str(feat) != 'B']
    fwd_cfg = fwd_cfg if isinstance(fwd_cfg, dict) else {}
    if norm_fwd_mode(fwd_cfg.get(FWD_MODE_FIELD)) == MODE_W0RLI:
        return [feat for feat in feats if feat != 'F']
    if all(((pms_cfg or {}).get('bin_mode', True), fwd_cfg.get('bin_mode', False))):
        return ['B'] + feats
    return feats


def choose_mode(common_features, fwd_cfg: dict):
    """ 'FBB' / 'W0RLI' from the common SID features and the partner setting; None: FBB is set,
        but the partner does not offer it. """
    mode = norm_fwd_mode((fwd_cfg or {}).get(FWD_MODE_FIELD))
    has_f = 'F' in common_features
    if mode == MODE_W0RLI:
        return MODE_W0RLI
    if mode == MODE_FBB:
        return MODE_FBB if has_f else None
    return MODE_FBB if has_f else MODE_W0RLI


def build_send_cmd(msg2fwd: dict, common_features) -> str:
    """ 'SP MD3USR @ MD2BBS.#XX.DEU.EU < MD1ABC $123_MD1BBS' from an entry of the FWD queue.
        Without 'H' the bare BBS call, without '$' no BID. """
    typ = str(msg2fwd.get('typ', '') or 'P').upper()[:1]
    to_call = str(msg2fwd.get('to_call', '')).strip()
    if 'H' in common_features:
        to_bbs = str(msg2fwd.get('to_bbs', '') or '').strip() or str(msg2fwd.get('to_bbs_call', '')).strip()
    else:
        to_bbs = str(msg2fwd.get('to_bbs_call', '') or '').strip() or \
            str(msg2fwd.get('to_bbs', '') or '').split('.')[0].strip()
    cmd = f"S{typ} {to_call}"
    if to_bbs:
        cmd += f" @ {to_bbs}"
    from_call = str(msg2fwd.get('from_call', '')).strip()
    if from_call:
        cmd += f" < {from_call}"
    bid = str(msg2fwd.get('bid', '')).strip()
    if bid and '$' in common_features and typ != 'T':
        cmd += f" ${bid}"
    return cmd


def parse_send_cmd(line, partner_call=''):
    """ SEND_CMD -> message structure like parse_forward_header() (keys message_type, sender,
        recipient_bbs, receiver, mid, bid_mid, sender_bbs, message_size, bin_mode), or None.
        'S MD3USR' without type: P for a call, B else; FROM missing: the partner. """
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode('latin-1')
    match = _SEND_CMD.match(str(line).strip())
    if not match:
        return None
    typ, rest = match.group(1).upper(), match.group(2)
    to_call = to_bbs = from_call = bid = ''
    tokens = rest.replace('@', ' @ ').replace('<', ' < ').split()
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if tok in ('@', '<'):
            value = tokens[i + 1] if i + 1 < len(tokens) else ''
            if value.startswith('$') or value in ('@', '<'):
                return None
            if tok == '@':
                to_bbs = value
            else:
                from_call = value
            i += 2
            continue
        if tok.startswith('$'):
            bid = tok[1:]
        elif not to_call:
            to_call = tok
        i += 1
    if not to_call or not prop_bid_ok(bid, empty=True):
        return None                     # SECURITY>BBS-17: the BID printable too
    if not (prop_addr_ok(to_call) and prop_addr_ok(to_bbs, empty=True) and prop_addr_ok(from_call, empty=True)):
        return None                     # TESTWACHE>BBS-3: control bytes or overlong; the session answers NO
    if not typ:
        typ = 'P' if any(char.isdigit() for char in to_call) else 'B'
    from_call = (from_call or str(partner_call or '')).upper()
    if not from_call:
        return None
    if '-' in bid:
        parts = bid.split('-')
    elif '_' in bid:
        parts = bid.split('_')
    else:
        parts = [bid]
    msg = GET_MSG_STRUC()
    msg.update({
        'message_type':  typ,
        'sender':        from_call,
        'recipient_bbs': to_bbs.upper(),
        'receiver':      to_call.upper(),
        'mid':           parts[0] if bid else '',
        'bid_mid':       bid,
        'sender_bbs':    parts[1] if len(parts) == 2 else '',
        'message_size':  '0',
        'bin_mode':      False,
    })
    return msg


def parse_response(line):
    """ First letter of the partner's answer -> FWD_RESP_* or None. """
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode('latin-1')
    line = str(line).strip()
    if not line or line.endswith('>'):
        return None
    return _RESPONSE.get(line[0].upper())


def answer(code: str, common_features) -> bytes:
    """ Our answer to a SEND_CMD. REJ/LATER only with feature 'R', else NO.
        Our own SID has no R today, so REJ/LATER are not sent yet (kept for a later R in the SID). """
    if code in (FWD_RESP_OK, FWD_RESP_HLD):
        return b'OK\r'
    if 'R' in common_features:
        if code == FWD_RESP_REJ:
            return b'REJ\r'
        if code == FWD_RESP_LATER:
            return b'LATER\r'
    return b'NO\r'


def is_prompt(line) -> bool:
    """ PROMPT = [COMMENT] '>' (also the master's 'F>'). """
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode('latin-1')
    return str(line).rstrip().endswith('>')


def is_rev_fwd(line) -> bool:
    if isinstance(line, (bytes, bytearray)):
        line = bytes(line).decode('latin-1')
    return str(line).strip().upper() == 'F>'
