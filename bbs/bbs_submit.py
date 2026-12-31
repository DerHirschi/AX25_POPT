""" One way to send a user mail, for the box prompt (cliBOX SP/SB/SR) and the BBS web (webmail, user decision N1).

check_address(...)  -> dict(ok, receiver, recipient_bbs, route, text_key, args)
    The address check and routing of the prompt's SP/SB: read only, writes and sends nothing. A typed @BBS always
    wins; the home BBS learned for the call only without @ (TESTBBS>BBS-28, like FBB/OpenBCM).
    text_key/args: on success the prompt's text ('box_cmd_sp_local' / 'box_cmd_sp_routing_to', CLI string table),
    on an error a key of cfg/string_tab_bbs.py ('bbs_err_invalid_call' ...); the prompt maps those back to its
    old wording.
check_text(subject, body, max_bytes) -> (subject, body, text_key, args)
    Same rules for both ways: subject cut to 79 characters, line ends -> CR, no end-of-mail mark inside the text
    (a line '/EX' or a Ctrl-Z would end the mail early at the partner in the forward), optional size limit.

Writing (new_msg, forward) is BBS.submit_user_msg in bbs_main; this module has no state and no Tk.
"""
import re

from bbs.bbs_constant import CNTRL_Z, CR, LF
from fnc.line_end import to_cr
from bbs.bbs_service_mail import is_service_address
from bbs.bbs_subject import CTRL as _CTRL     # one set for new and reply subjects (SECURITY>BBS-148)
from fnc.ax25_fnc import validate_ax25Call
from fnc.line_end import to_cr

SUBJECT_MAX = 79
ADDRESS_MAX = 40                # SECURITY>BBS-10 MUSS-2: the whole hierarchical address
# strict ASCII on top of validate_ax25Call (that one lets non-ASCII capitals through and raises on 'A-1-2')
CALL_RE = re.compile(r'[A-Z0-9]{2,6}(-(1[0-5]|[0-9]))?')
ADDRESS_RE = re.compile(r'[A-Z0-9.#-]{1,%d}' % ADDRESS_MAX)
WEB_MAX_BYTES = 32768           # WEB>BBS-6 b): the web passes this, the prompt None (no limit, as before)

ROUTE_LOCAL, ROUTE_FWD = 'local', 'fwd'


def split_address(text: str) -> tuple:
    """ 'call @ bbs.addr' (spaces anywhere) -> (CALL, BBS.ADDR or '') like the prompt (B7). A second '@' stays
        in the address, so check_address refuses it (it used to be dropped silently). """
    parts = str(text or '').replace(' ', '').split('@', 1)
    call = parts[0].upper()
    bbs_addr = parts[1].upper() if len(parts) > 1 else ''
    return call, bbs_addr


def is_call(call: str) -> bool:
    """ full call incl. SSID 0-15, ASCII only """
    call = str(call or '')
    return bool(CALL_RE.fullmatch(call)) and validate_ax25Call(call)


# R74 (KOORDINATION, user bug 2.127.91): PN or bulletin, one rule for the BOX command S and SMTP (webmail and NNTP
# POST name the type themselves). A station call has a digit in the amateur net, but in the CB net often none,
# and a number ('12') is a call there too - so a call without a digit is a PN when it is addressed to a packet
# BBS, and a bulletin only to a distributor of the list.
PN_ALIASES = ('SYSOP',)         # names the box takes as PN receivers (the CC table copies SYSOP to the sysop)
# R74 (KOORDINATION): rubrics that are AX.25-valid calls but topics - 'S ALL@<box>' stays a bulletin, no PN to
# 'ALL'. Kept small; the box adds local_theme and the rubrics its bulletin DB already has (BBS.is_rubric). A real
# call of the user DB wins (a user 'INFO' gets a PN, rare).
RUBRICS = ('ALL', 'AMSAT', 'DX', 'HELP', 'INFO', 'KEPS', 'NEWS', 'TEST', 'WX')


def _has_digit(text: str) -> bool:
    return any(ch.isdigit() for ch in str(text or ''))


def is_packet_bbs(label: str, known=()) -> bool:
    """ the first label of an address names a packet BBS: a call with a digit, or one the box knows (its own
        call, a forward partner) - a CB box without a digit; an Internet domain ('GMX' of GMX.DE) is none """
    label = str(label or '').upper().split('-')[0]
    if not label or label.startswith('#') or not is_call(label):
        return False
    return _has_digit(label) or label in {str(k or '').upper().split('-')[0] for k in (known or ())}


def is_rubric_name(name: str, themes=(), rubric=None, is_user=None) -> bool:
    """ a topic, not a station: RUBRICS, a topic of themes (local_theme) or one the box knows (rubric(name), its
        bulletin DB) - unless the user DB has a real call of that name (is_user(name)) """
    name = str(name or '').upper().split('-')[0]
    if not name:
        return False
    hit = name in RUBRICS or name in {str(t).upper() for t in (themes or ())} \
        or (callable(rubric) and rubric(name) is True)
    return hit and not (callable(is_user) and is_user(name) is True)


def mail_type(to: str, at: str = '', dists=(), known_bbs=(), themes=(), rubric=None, is_user=None) -> str:
    """ 'P' or 'B' for 'S to[@at]' (BOX S, SMTP RCPT): only the decision, check_address checks the address after.
        1. no receiver: 'P' (the prompt asks); a call with a digit: 'P' (as before); an alias (SYSOP): 'P';
        2. at a distributor of dists (one label): 'B';
        3. a rubric (is_rubric_name: RUBRICS, themes, the box's bulletin DB; a real user call wins): 'B';
        4. a call addressed to a packet BBS (is_packet_bbs): 'P' - also a CB call without a digit, a number;
        5. anything else: 'B' (a rubric without @, an unknown distributor) """
    to = str(to or '').upper()
    at = str(at or '').upper()
    base = to.split('-')[0]
    if not to or (_has_digit(base) and is_call(to)) or base in PN_ALIASES:
        return 'P'
    if at and '.' not in at and at in {str(d).upper() for d in (dists or ())}:
        return 'B'
    if is_rubric_name(base, themes, rubric, is_user):
        return 'B'
    if at and is_call(to) and is_packet_bbs(at.split('.')[0], known_bbs):
        return 'P'
    return 'B'


def _result(ok, receiver='', recipient_bbs='', route='', text_key='', args=()):
    return dict(ok=ok, receiver=receiver, recipient_bbs=recipient_bbs, route=route, text_key=text_key,
                args=tuple(args))


def _route(recipient_bbs: str, own_call: str) -> str:
    bbs_call = str(recipient_bbs or '').split('.')[0].upper()
    if not bbs_call or bbs_call == str(own_call or '').upper().split('-')[0]:
        return ROUTE_LOCAL
    return ROUTE_FWD


def check_address(typ: str, call: str, bbs_addr: str = '', own_call: str = '', user_db=None,
                  local_dist=(), local_theme=()) -> dict:
    """ typ 'P' (SP, SR) or 'B' (SB). call/bbs_addr as split_address gives them. """
    call = str(call or '').upper()
    bbs_addr = str(bbs_addr or '').upper()
    bbs_call = bbs_addr.split('.')[0].upper() if bbs_addr else ''
    if typ == 'P' and is_service_address(call, bbs_addr, own_call):
        # NETX S1 (bbs_netx.md 3.9.1, SECURITY>PLAN-PROTOKOLL-1 MUSS 1 a): a service user of this box takes mails
        # only by forward from a partner; a local hand-in (BOX S, SMTP, NNTP POST, webmail, message center) is
        # answered like an unknown user and nothing is stored. A PN to NETX/WP of another box passes as usual.
        return _result(False, text_key='bbs_err_unknown_user', args=(call,))
    if not is_call(call):
        return _result(False, text_key='bbs_err_invalid_call', args=(call,))
    if bbs_addr and not ADDRESS_RE.fullmatch(bbs_addr):
        # SECURITY>BBS-10 MUSS-2: the whole address goes into the forward header (S line, FA proposal)
        return _result(False, text_key='bbs_err_address', args=(bbs_addr[:ADDRESS_MAX],))
    if bbs_call and not is_call(bbs_call):
        return _result(False, text_key='bbs_err_invalid_bbs_call', args=(bbs_call,))
    if typ == 'B':
        if not bbs_addr or bbs_addr in (local_dist or ()) or call in (local_theme or ()):
            return _result(True, call, bbs_addr, ROUTE_LOCAL, 'box_cmd_sp_local', (call,))
        return _result(True, call, bbs_addr, ROUTE_FWD, 'box_cmd_sp_routing_to', (bbs_addr, call))
    if typ != 'P':
        return _result(False, text_key='bbs_err_msg_type', args=(typ,))
    if user_db is None:
        return _result(False, text_key='bbs_err_no_user_db')
    if bbs_addr:
        # a typed @BBS always wins (TESTBBS>BBS-28, like FBB and OpenBCM): a home BBS learned for the call from
        # foreign headers must not send the mail elsewhere. Only a short '@BBS' is completed with the
        # hierarchical address learned for that same BBS.
        to_bbs = bbs_addr
        if '.' not in bbs_addr and bbs_call != _own(own_call):
            learned = user_db.get_PRmail(bbs_call) or ''
            learned = (learned.split('@', 1)[1] if '@' in learned else learned).upper()
            if learned and not ADDRESS_RE.fullmatch(learned):
                return _bad_learned(learned)
            if learned.split('.')[0] != bbs_call:
                return _result(False, text_key='box_error_invalid_dist', args=(bbs_addr,))
            to_bbs = learned
        return _addressed(call, to_bbs, own_call)
    # no @: the home BBS learned for the call, else a local mail
    user_db_address = user_db.get_PRmail(call) or ''
    if user_db_address and '@' in user_db_address:
        to_bbs = user_db_address.split('@', 1)[1].upper()
        if not ADDRESS_RE.fullmatch(to_bbs):
            return _bad_learned(to_bbs)
        return _addressed(call, to_bbs, own_call)
    return _result(True, call, '', ROUTE_LOCAL, 'box_cmd_sp_local', (call,))


def full_address(at: str, own_call: str = '', own_regio: str = '', partner_regio: str = '',
                 learned: str = '') -> str:
    """ KOORDINATION>BBS-113: the whole hierarchical address of a BBS for a PN to it, or ''. An address with a
        dot stays as it is; for a bare call: the own box with its region, else the forward partner's region
        (fwd_bbs_cfg 'regio', as home_bbs builds it), else the address learned in the user DB (PR mail, only
        when it is the same BBS). Every result is checked like a typed address (fail closed). """
    at = str(at or '').strip().upper()
    if not at or not ADDRESS_RE.fullmatch(at):
        return ''
    if '.' in at:
        return at
    base = at.split('-')[0]
    if not is_call(base):
        return ''
    learned = str(learned or '').strip().upper()
    learned = learned.split('@', 1)[1] if '@' in learned else learned
    for regio, addr in ((own_regio if base == _own(own_call) else '', ''), (partner_regio, ''), ('', learned)):
        regio = str(regio or '').strip().upper().strip('.')
        full = f'{base}.{regio}' if regio else addr
        if full and full.split('.')[0] == base and '.' in full and ADDRESS_RE.fullmatch(full):
            return full
    return ''


def _own(own_call: str) -> str:
    return str(own_call or '').upper().split('-')[0]


def _addressed(call: str, to_bbs: str, own_call: str) -> dict:
    """ the text follows the way: 'Local message' only for a mail that stays here """
    route = _route(to_bbs, own_call)
    if route == ROUTE_LOCAL:
        return _result(True, call, to_bbs, ROUTE_LOCAL, 'box_cmd_sp_local', (f'{call}@{to_bbs}', call))
    return _result(True, call, to_bbs, ROUTE_FWD, 'box_cmd_sp_routing_to', (to_bbs, call))


def _bad_learned(to_bbs: str) -> dict:
    # SECURITY>BBS-11 SOLL-1: the PR mail address of the user DB is learned from foreign forward headers;
    # it goes into our S line / FA proposal, so it is checked like a typed one (fail closed)
    return _result(False, text_key='bbs_err_address', args=(to_bbs[:ADDRESS_MAX],))


def _lines(body: bytes) -> list:
    return to_cr(body).split(CR)


_LINE_SPLIT = re.compile(rb'(\r\n|\n\r|\r|\n)')     # zeilenende.md: CR LF and LF CR one line end each


def end_of_text(line: bytes) -> tuple:
    """ Prompt (like FBB/OpenBCM): -> (end, keep). A Ctrl-Z ends the text where it stands (the bytes before it
        are kept); a complete line '/EX' ends it in any case, also with spaces around. A line without its end
        (more may follow) is never '/EX'. """
    line = bytes(line or b'')
    pos = line.find(CNTRL_Z)
    if pos >= 0:
        return True, line[:pos]
    content = line.rstrip(b'\r\n')
    if content != line and content.strip().upper() == b'/EX':
        return True, b''
    return False, line


def is_abort(line: bytes) -> bool:
    """ Prompt (U3, DEV-Koordination 22.12., like FBB): a complete line '/ABORT' in any case, also with spaces
        around, throws the mail away while it is written. A line without its end is never '/ABORT'. """
    line = bytes(line or b'')
    content = line.rstrip(b'\r\n')
    return content != line and content.strip().upper() == b'/ABORT'


def cut_at_end(body: bytes) -> bytes:
    """ The text up to the first end mark (end_of_text), line ends as typed """
    parts = _LINE_SPLIT.split(bytes(body or b''))
    out = b''
    for i in range(0, len(parts), 2):
        line = parts[i] + (parts[i + 1] if i + 1 < len(parts) else b'')
        end, keep = end_of_text(line)
        if end:
            return out + keep
        if i + 1 >= len(parts) and line.strip().upper() == b'/EX':
            # SECURITY>BBS-11 SOLL-2: a whole text is complete, its last piece is a line too
            return out
        out += line
    return out


def subject_has_ctrl(subject) -> bool:
    """ SECURITY>BBS-10 MUSS-1: a control character in the subject (a Ctrl-Z ends the mail early in the forward).
        The prompt (KOORDINATION>BBS-282) and the web refuse the same characters. """
    if isinstance(subject, (bytes, bytearray)):
        return any(b in _CTRL for b in bytes(subject))
    return any(ord(c) in _CTRL for c in str(subject or ''))


def check_text(subject, body, max_bytes=None, normalize=False) -> tuple:
    """ -> (subject str, body bytes, text_key or '', args). normalize (web): line ends LF/CRLF -> CR, an end
        mark ('/EX' line, Ctrl-Z) or another control character is refused. The prompt keeps its text as typed and
        never loses it: the text ends at the first end mark like in FBB (decision DEV-Koordination 21.12.).
        Subject: cut to 79 characters, never stripped (like the prompt). """
    if isinstance(subject, (bytes, bytearray)):
        subject = bytes(subject).decode('utf-8', 'ignore')
    subject = str(subject or '')
    if subject_has_ctrl(subject):
        # SECURITY>BBS-10 MUSS-1: a Ctrl-Z in the subject ends the mail early in the forward - refused on every way
        # (KOORDINATION>BBS-282: the prompt asks again at the title; this is the last gate)
        return '', b'', 'bbs_err_subject_ctrl', ()
    subject = ''.join(' ' if ord(c) in _CTRL else c for c in subject)[:SUBJECT_MAX]
    if not subject:
        return subject, b'', 'bbs_err_no_subject', ()
    if isinstance(body, str):
        body = body.encode('utf-8')
    body = bytes(body or b'')
    if normalize:
        body = CR.join(_lines(body))
    else:
        # the prompt: its text as typed, every line end one CR (KOORDINATION>BBS-311, doc/protokolle/zeilenende.md;
        # a CRLF terminal's text was stored with LF - the local store turns CR LF into LF)
        body = to_cr(cut_at_end(body))
    if max_bytes is not None and len(body) > int(max_bytes):
        return subject, b'', 'bbs_err_text_long', (len(body), int(max_bytes))
    for n, line in enumerate(_lines(body) if normalize else (), 1):
        if CNTRL_Z in line or line.strip().upper() == b'/EX':
            return subject, b'', 'bbs_err_text_eom', (n,)
        if any(b in _CTRL and b != 9 for b in line):
            # SECURITY>BBS-10 2): web text without control characters other than CR, LF and TAB
            return subject, b'', 'bbs_err_text_ctrl', (n,)
    return subject, body, '', ()
