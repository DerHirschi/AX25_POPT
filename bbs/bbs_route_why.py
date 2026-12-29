"""
Route explanation and one-time reroute for the message center (PRIO 86 sketch 2.3a stage B, KOORDINATION>BBS-86/87).

route_why: the real forward lookup (_get_fwd_bbs_pn / _get_fwd_bbs_bl) runs with a trace list: every partner it looked
at gets a reason, the log lines go to DEBUG and no sysop PN is sent. Nothing is written. The lookup is the one of
today's config: a mail queued before a rule change or moved by hand shows reason 'manual' (the queue says where it
waits, the lookup where it would go now).

reroute: one waiting entry (flag F or $) to another partner that takes the mail (type allowed, not on the path, no
block rule); the move itself is BBS._balance_move_one / db.bbs_fwd_q_move (one transaction, never two queues).

Tk-free. Text keys in cfg/string_tab_bbs.py: 'bbs_rw_<reason>' and the REROUTE_* keys.
"""
import logging

from bbs.bbs_fnc import spilt_regio
from cfg.logger_config import BBS_LOG

# ---- why it goes to this partner (route_why 'reason', sketch 2.3a)
WHY_DIRECT, WHY_RULE, WHY_AUTO, WHY_BALANCE, WHY_MANUAL = 'direct', 'rule', 'auto_path', 'balance', 'manual'

# ---- reasons of the trace (key 'bbs_rw_' + reason)
DIRECT = 'direct'                   # the target BBS itself
RULE_CALL, RULE_BBS, RULE_H = 'rule_call', 'rule_bbs', 'rule_h'
RULE_DIST, RULE_TOPIC, RULE_ALL = 'rule_dist', 'rule_topic', 'rule_all'
AUTO_PATH = 'auto_path'
BALANCE = 'balance'
MANUAL = 'manual'
# out of the race
SKIPPED, PN_OFF, BL_OFF, ON_PATH = 'skipped', 'pn_off', 'bl_off', 'on_path'
CALL_BLOCK, BBS_BLOCK, H_BLOCK = 'call_block', 'bbs_block', 'h_block'
TOPIC_BLOCK, DIST_BLOCK, GLOBAL_BLOCK = 'topic_block', 'dist_block', 'global_block'
NO_RULE, NO_AUTO_PATH, AUTO_OFF = 'no_rule', 'no_auto_path', 'auto_off'
AFTER_PICK, NOT_BALANCED, BL_GROUP = 'after_pick', 'not_balanced', 'bl_group'
H_AFTER_NAMED = 'h_after_named'      # spec 3.16: its H rule matched, but a named partner (pass 1) won
BACK_ROUTE = 'back_route'            # spec 3.26 (PRIO 154 T2): the partner that delivered PN from this box

RULE_REASONS = (RULE_CALL, RULE_BBS, RULE_H, RULE_DIST, RULE_TOPIC, RULE_ALL)
TRACE_REASONS = (DIRECT,) + RULE_REASONS + (AUTO_PATH, BALANCE, MANUAL, SKIPPED, PN_OFF, BL_OFF, ON_PATH, CALL_BLOCK,
                                            BBS_BLOCK, H_BLOCK, TOPIC_BLOCK, DIST_BLOCK, GLOBAL_BLOCK, NO_RULE,
                                            NO_AUTO_PATH, AUTO_OFF, AFTER_PICK, NOT_BALANCED, BL_GROUP,
                                            H_AFTER_NAMED, BACK_ROUTE)

# ---- reroute answers (string keys, as FWD_START_*)
REROUTE_TAKES = 'reroute'             # route_why_box (R71): this partner would take the PN on a reroute
REROUTE_OK = 'bbs_reroute_ok'
REROUTE_NO_ENTRY = 'bbs_reroute_no_entry'           # no open queue entry with this id
REROUTE_NOT_WAITING = 'bbs_reroute_not_waiting'     # in the send list, sent or held: not moved
REROUTE_NO_PARTNER = 'bbs_reroute_no_partner'       # no forward partner with this call
REROUTE_SAME = 'bbs_reroute_same'
REROUTE_RUNNING = 'bbs_reroute_running'             # a session to the old partner runs: it may be sending it
REROUTE_NOT_MOVED = 'bbs_reroute_not_moved'         # the DB did not move it (the partner has it already)
REROUTE_FAILED = 'bbs_reroute_failed'
REROUTE_KEYS = (REROUTE_OK, REROUTE_NO_ENTRY, REROUTE_NOT_WAITING, REROUTE_NO_PARTNER, REROUTE_SAME, REROUTE_RUNNING,
                REROUTE_NOT_MOVED, REROUTE_FAILED)
MOVABLE_FLAGS = ('F', '$')          # = db FWD_MOVE_FLAGS_RESERVED


class _Quiet:
    """ the lookup's log while tracing: everything at DEBUG (route_why is a click, not a forward) """
    @staticmethod
    def _log(msg, *args, **kwargs):
        if BBS_LOG.isEnabledFor(logging.DEBUG):
            BBS_LOG.debug('route_why: ' + str(msg), *args, **kwargs)

    debug = info = warning = error = _log


QUIET = _Quiet()


class Note:
    """ collects the trace of one lookup; a no-op without a trace list (the normal forward) """

    def __init__(self, trace, fwd_cfg):
        self._t = trace
        self._cfg = fwd_cfg or {}

    def _set(self, partner, reason, arg='', ok=False, **extra):
        if self._t is None:
            return
        entry = dict(partner=str(partner or ''), reason=reason, arg=str(arg or ''), ok=ok, **extra)
        for i, old in enumerate(self._t):
            if old.get('partner') == entry['partner']:
                self._t[i] = entry
                return
        self._t.append(entry)

    def out(self, partner, reason, arg=''):
        self._set(partner, reason, arg)

    def pick(self, partner, reason, arg=''):
        self._set(partner, reason, arg, True)

    def all_out(self, reason, arg=''):
        for partner in self._cfg:
            self.out(partner, reason, arg)

    def no_auto(self):
        self._set('', AUTO_OFF)

    def auto_seen(self, bbs, path, excluded, partner_cfg):
        """ a learned path via bbs; a partner without 'auto path' says so (instead of 'no rule') """
        if self._t is None or bbs not in self._cfg or excluded:
            return
        if not (partner_cfg or {}).get('pn_fwd_auto_path', False):
            self.out(bbs, NO_AUTO_PATH, _text(path))

    def auto_pick(self, bbs, hops, path, mode):
        self._set(bbs, AUTO_PATH, 'most current' if mode == 1 else 'low hops', True, via=_text(path), hops=hops)

    def groups(self, before, after):
        for partner in before:
            if partner not in after:
                self.out(partner, BL_GROUP)


def balance(trace, best, cands):
    """ 58d balance: the winner and the partners it beat """
    note = Note(trace, {})
    note.pick(best, BALANCE, ', '.join(cands))
    for partner in cands:
        if partner != best:
            note.out(partner, NOT_BALANCED, best)


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return bytes(value).decode('latin-1', 'ignore')
    return '' if value is None else str(value)


def text_key(reason: str) -> str:
    """ string key of a trace reason """
    return 'bbs_rw_' + str(reason or '')


def refused_key(reason: str) -> str:
    """ reroute answer when the partner does not take the mail: the reason's own text key """
    return text_key(reason)


def why_of(entry: dict) -> str:
    """ the sketch's reason word of a picked trace entry """
    reason = (entry or {}).get('reason', '')
    if reason == DIRECT:
        return WHY_DIRECT
    if reason in RULE_REASONS:
        return WHY_RULE
    if reason in (AUTO_PATH, BACK_ROUTE):         # both learned from received mail
        return WHY_AUTO
    if reason == BALANCE:
        return WHY_BALANCE
    return WHY_MANUAL


def stamps_of(header) -> list:
    """ the R: lines of a stored out header (subject line first, then the stamps) """
    raw = bytes(header or b'') if not isinstance(header, str) else header.encode('latin-1', 'ignore')
    lines = raw.replace(b'\r\n', b'\r').replace(b'\n', b'\r').split(b'\r')
    return [line.decode('ASCII', 'ignore') for line in lines if line.startswith(b'R:')]


def lookup_msg(out_row) -> dict:
    """ the routing input of a mail from its pms_out_msg row (SELECT *: MID, BID, from_call, from_bbs,
        from_bbs_call, to_call, to_bbs, to_bbs_call, size, subject, header, msg, time, tx_time, utctime, type, flag) """
    r = list(out_row) + [None] * (17 - len(out_row))
    try:
        size = int(r[8] or 0)
    except (TypeError, ValueError):
        size = 0
    return dict(mid=r[0] or 0, bid_mid=_text(r[1]), sender=_text(r[2]), sender_bbs=_text(r[3]),
                receiver=_text(r[5]), recipient_bbs=_text(r[6]), recipient_bbs_call=_text(r[7]),
                message_size=size, subject=_text(r[9]), path=stamps_of(r[10]), message_type=_text(r[15]))


def refuses(partner: str, cfg: dict, msg: dict, path_calls, global_blocks=()) -> tuple:
    """ ('', '') if the partner takes this mail on a reroute, else (trace reason, arg). The block rules of the
        lookup; the route rules (H, call, distributor) do not matter: the sysop chose the partner. """
    cfg = cfg or {}
    typ = msg.get('message_type', '')
    to_call, to_bbs = msg.get('receiver', ''), msg.get('recipient_bbs', '')
    to_bbs_call = msg.get('recipient_bbs_call', '')
    for value in (to_call, to_bbs, to_bbs_call):
        if value and value in global_blocks:
            return GLOBAL_BLOCK, value
    if partner in (path_calls or ()):
        return ON_PATH, partner
    if typ == 'P':
        if not cfg.get('pn_fwd', True):
            return PN_OFF, ''
        if to_call in cfg.get('pn_fwd_not_call_out', []):
            return CALL_BLOCK, to_call
        if to_bbs_call in cfg.get('pn_fwd_not_bbs_out', []):
            return BBS_BLOCK, to_bbs_call
        h_block = cfg.get('pn_fwd_not_h_out', [])
        for el in spilt_regio(to_bbs):
            if el in h_block or '#' + el in h_block:
                return H_BLOCK, el
        return '', ''
    if typ == 'B':
        if not cfg.get('bl_fwd', True):
            return BL_OFF, ''
        if to_call in cfg.get('bl_top_not_out', []):
            return TOPIC_BLOCK, to_call
        if to_bbs in cfg.get('bl_dist_not_out', []):
            return DIST_BLOCK, to_bbs
        return '', ''
    return PN_OFF, typ
