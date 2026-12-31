"""
Held mails (R41, sketch DEV-BBS SKIZZE_HELD_MAILS, released by the user): one way for the BOX commands
(LH/RH/RE/KH/HOLD), the node CLI hint after SYS, the GUI tab Hold and the web.

A mail is held (pms_in_msg.flag 'H') for one of these reasons (pms_in_msg.hold_reason, at most 16 characters):
    'rule:<n>'    rule n (1 = first) of the reject table with action H (active and passive forward)
    'passive_pn'  a private mail heard in the passive forward (switch passive_fwd_hold_p, on by default)
    'no_crc'      a passively heard mail without CRC16 (text FB or plain B0): never goes on by itself (R37)
    'by_hand'     held by the sysop while a forward was open (BBS-295 b, bbs_hold_hand): its open forward rows
                  went, a release routes it again
    ''            held before R41, reason unknown ('old')
Release: H -> '$' (the next forward run routes and delivers it), discard: H -> DL (trash, can be restored),
restore: DL -> H (only a mail that was discarded while held). Every change is written to pms_hold_log by the DB
in the same transaction (who, when, which way); a mail that is no longer in the starting state is not changed.

No Tk, no thread of its own. list/view/apply/log ask the DB: call them from the BBS worker, a CLI session or a GUI
helper thread, never from the port or RX thread. The counts for hints come from memory (BBS.held_summary()).
Rights (DEV-Rechte, RECHTE>BBS-1) are checked by the callers, not here.
"""
import re
from datetime import datetime

from bbs.bbs_charset import display_addr, display_text
from bbs.bbs_constant import FWD_RESP_HLD
from cfg.constant import SQL_TIME_FORMAT
from cfg.logger_config import logger

REASON_RULE       = 'rule'
REASON_PASSIVE_PN = 'passive_pn'
REASON_NO_CRC     = 'no_crc'
REASON_BY_HAND    = 'by_hand'       # BBS-295 (b): the sysop, by hand (sql_db HOLD_HAND_REASON)
REASON_OLD        = 'old'           # display key for '' (held before R41)
REASON_MAX        = 16

ACT_RELEASE = 'release'
ACT_DISCARD = 'discard'
ACT_RESTORE = 'restore'
ACTIONS     = (ACT_RELEASE, ACT_DISCARD, ACT_RESTORE)
ACT_UNQUEUE = 'unqueue'     # BBS-295 (b): log only - an open forward row a hold by hand removed ('<partner>:<flag>')

VIA_BOX, VIA_NODE, VIA_GUI, VIA_WEB = 'BOX', 'NODE', 'GUI', 'WEB'
VIA_HOLDTIME = 'HOLDTIME'     # A7: released by the housekeeping after hk_hold_hours (by 'system'; DB HOLD_VIA)
VIAS = (VIA_BOX, VIA_NODE, VIA_GUI, VIA_WEB, VIA_HOLDTIME)

LIST_MAX      = 200         # rows of one list
LOG_MAX       = 100
BULK_ASK      = 5           # release more than this: ask first (discard: always)
LOG_KEEP_DAYS = 90
BY_MAX        = 12          # pms_hold_log.by_call

_REASON_RE = re.compile(r'^(rule:[1-9][0-9]{0,4}|passive_pn|no_crc|by_hand)\Z')
_LOG_TAG   = 'BBS hold> '


# --- reasons ---------------------------------------------------------------------------------------------------
def rule_reason(bbs, msg: dict) -> str:
    """ 'rule:<n>' for the reject rule with action H that matches msg, 'rule' if the number is not known """
    get_index = getattr(bbs, 'reject_rule_index', None)
    try:
        index = get_index(msg) if callable(get_index) else None
    except Exception as ex:             # the reason is display only: the mail stays held
        logger.debug(_LOG_TAG + f"rule index: {ex!r}")
        index = None
    if isinstance(index, int) and not isinstance(index, bool) and 0 <= index < 99999:
        return f'{REASON_RULE}:{index + 1}'
    return REASON_RULE


def passive_reason(bbs, prop: dict, crc16: bool) -> str:
    """ Reason of a held passive mail: a rule first (the sysop set it), then no CRC16, then the PN switch """
    try:
        rule = bbs.check_reject_tab(prop) == FWD_RESP_HLD
    except Exception as ex:             # display only, see rule_reason
        logger.debug(_LOG_TAG + f"passive reason: {ex!r}")
        rule = False
    if rule:
        return rule_reason(bbs, prop)
    if not crc16:
        return REASON_NO_CRC
    return REASON_PASSIVE_PN


def reason_parts(code) -> tuple:
    """ stored code -> (key, argument) for the texts: 'rule:3' -> ('rule', '3'); '' or unknown -> ('old', '') """
    code = str(code or '')
    if code == REASON_RULE:
        return REASON_RULE, ''
    if not _REASON_RE.match(code):
        return REASON_OLD, ''
    if code.startswith(REASON_RULE + ':'):
        return REASON_RULE, code.split(':', 1)[1]
    return code, ''


# PRIO 119 (a): the reason in the BBS log in words, with the way to the release (the log is English; the GUI has the
# texts bbs_hold_l_* of the string table)
_REASON_LOG = {
    REASON_RULE: 'reject rule {} with action H (BBS settings > Reject/Hold)',
    REASON_PASSIVE_PN: 'private mail heard in the passive forward (AX.25 senders can be forged; switch '
                       'passive_fwd_hold_p, BBS settings > Passive forward)',
    REASON_NO_CRC: 'heard in the passive forward without CRC16 (text forward or B without B1/B2), never goes on '
                   'by itself',
    REASON_BY_HAND: 'held by the sysop by hand; a release routes it again (the ways may have changed)',
    REASON_OLD: 'held before R41, reason unknown',
}
RELEASE_WAY = 'release by the sysop: message center > Hold (right click) or BOX RE <no>'


def reason_words(code) -> str:
    """ stored reason code -> 'held: <reason in words>' (the event log) """
    key, arg = reason_parts(code)
    text = _REASON_LOG.get(key, _REASON_LOG[REASON_OLD])
    return 'held: ' + (text.format(arg or '?') if '{}' in text else text)


def reason_log(code) -> str:
    """ stored reason code -> 'held: <reason in words> - release by the sysop: ...' for one BBS log line """
    return f'{reason_words(code)} - {RELEASE_WAY}'


# --- display ---------------------------------------------------------------------------------------------------
def clean_body(raw) -> bytes:
    """ Text of a held mail for the sysop: CR, LF and TAB stay, every other control byte (C0, DEL, C1) becomes '?'.
        A held mail is unchecked input: no terminal control sequence reaches the sysop's screen. """
    if raw is None:
        return b''
    if isinstance(raw, str):
        raw = raw.encode('latin-1', 'replace')
    return bytes(b if (b >= 0x20 and b != 0x7F and not 0x80 <= b <= 0x9F) or b in (9, 10, 13) else 0x3F
                 for b in bytes(raw))


def _clean_line(value) -> str:
    """ one line of a list: no control characters, no line breaks """
    return ''.join(ch if ch.isprintable() else '?' for ch in display_text(value if value is not None else ''))


def _addr(call, bbs) -> str:
    call, bbs = display_addr(call), display_addr(bbs)
    return f'{call}@{bbs}' if bbs else call


def _ts(value):
    """ rx_time (SQL_TIME_FORMAT string) -> epoch, None if unknown """
    if value is None or value == '':
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return datetime.strptime(str(value), SQL_TIME_FORMAT).timestamp()
    except ValueError:
        return None


# --- facade ----------------------------------------------------------------------------------------------------
class BBSHold:
    """ Held mails over the DB (DEV-DB functions bbs_hold_*). db: the DB object or a function returning it. """

    def __init__(self, db, on_event=None):
        # the DB object itself, or a function returning it (BBS.get_db)
        self._db_fnc = (lambda: db) if hasattr(db, 'bbs_hold_list') or db is None else db
        self._on_event = on_event   # PRIO 119 (b): BBS.note_event(kind, partner, text, bid) after a change

    def _get_db(self):
        db = self._db_fnc()
        if db is None:
            raise RuntimeError('no database')
        return db

    def list(self, limit: int = LIST_MAX) -> list:
        """ [dict(nr, msgid, bid, typ, frm, to, subject, size, reason, reason_arg, rx_ts)], oldest first, every
            text cleaned for display. nr counts from 1 (the number of the BOX list). """
        limit = max(1, min(int(limit), 1000))
        rows = self._get_db().bbs_hold_list(limit) or []
        ret = []
        for nr, row in enumerate(rows, 1):
            msgid, bid, frm, frm_bbs, to, to_bbs, typ, subject, size, reason, rx_time = tuple(row)[:11]
            key, arg = reason_parts(reason)
            ret.append(dict(nr=nr, msgid=msgid, bid=str(bid or ''), typ=display_addr(typ),
                            frm=_addr(frm, frm_bbs), to=_addr(to, to_bbs), subject=_clean_line(subject),
                            size=int(size or 0), reason=key, reason_arg=arg, rx_ts=_ts(rx_time)))
        return ret

    def view(self, bid: str):
        """ dict(list fields + header, body (bytes, cleaned), path, flag) or None """
        row = self._get_db().bbs_hold_get(str(bid))
        if not row:
            return None
        (msgid, bid, frm, frm_bbs, to, to_bbs, typ, subject, size, reason, rx_time,
         header, msg, path, flag) = tuple(row)[:15]
        from bbs.bbs_fnc import display_body
        key, arg = reason_parts(reason)
        return dict(msgid=msgid, bid=str(bid or ''), typ=display_addr(typ), frm=_addr(frm, frm_bbs),
                    to=_addr(to, to_bbs), subject=_clean_line(subject), size=int(size or 0), reason=key,
                    reason_arg=arg, rx_ts=_ts(rx_time), header=clean_body(header),
                    body=clean_body(display_body(header, msg, subject)), path=_clean_line(path),
                    flag=str(flag or ''))

    def apply(self, bids, action: str, by_call: str, via: str) -> list:
        """ release / discard / restore the given BIDs; returns the BIDs really changed (a mail another sysop
            released in the meantime is left out). by_call: the sysop's call or 'GUI'. """
        if action not in ACTIONS:
            raise ValueError(f'unknown hold action {action!r}')
        if via not in VIAS:
            raise ValueError(f'unknown hold way {via!r}')
        bids = [str(b) for b in dict.fromkeys(bids or []) if b]
        if not bids:
            return []
        by_call = display_addr(by_call)[:BY_MAX] or '?'
        changed = list(self._get_db().bbs_hold_apply(bids, action, by_call, via) or [])
        if changed:
            logger.info(_LOG_TAG + f"{action} by {by_call} via {via}: {', '.join(changed)}")
            self._event(action, changed, by_call, via)
        return changed

    def _event(self, action: str, changed: list, by_call: str, via: str):
        if not callable(self._on_event):
            return
        try:
            text = f"{len(changed)} mail(s) by {by_call} via {via}"
            self._on_event(action, '', text, changed[0] if len(changed) == 1 else '')
        except Exception as ex:     # noqa: BLE001 - the event log never stops a release
            logger.debug(_LOG_TAG + f"event: {ex!r}")

    def log(self, limit: int = LOG_MAX) -> list:
        """ [dict(ts, bid, msgid, action, reason, reason_arg, by, via)], newest first """
        limit = max(1, min(int(limit), 1000))
        ret = []
        for row in self._get_db().bbs_hold_log_list(limit) or []:
            ts, bid, msgid, action, reason, by_call, via = tuple(row)[:7]
            key, arg = ('', display_addr(reason)) if action == ACT_UNQUEUE else reason_parts(reason)
            ret.append(dict(ts=_ts(ts), bid=display_addr(bid), msgid=msgid, action=display_addr(action),
                            reason=key, reason_arg=arg, by=display_addr(by_call), via=display_addr(via)))
        return ret

    def counts(self) -> dict:
        """ BBS worker only (DB): dict(count, pn, bl, oldest_ts) for held_summary() """
        res = self._get_db().bbs_hold_counts()
        if not res:
            return dict(count=0, pn=0, bl=0, oldest_ts=None)
        count, pn, bl, oldest = tuple(res)[:4]
        return dict(count=int(count or 0), pn=int(pn or 0), bl=int(bl or 0), oldest_ts=_ts(oldest))

    def prune_log(self, days: int = LOG_KEEP_DAYS) -> int:
        return int(self._get_db().bbs_hold_log_prune(int(days)) or 0)
