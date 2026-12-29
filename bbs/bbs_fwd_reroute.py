"""
PRIO 154 T3 (bbs_forward.md 3.8.1, R80, SECURITY>BBS-116): one automatic reroute after a refusal.

A configured partner answers our own proposal of a PN with 'R' (FS line by position, or the W0RLI answer to our
open line): the mail gets ONE new queue row over the next partner of the real PN lookup, without the refusing
partner, the R: path, partners with a row or a refusal of this BID, and partners whose call is blocked now. The
memory mark (pms_fwd_reroute, DB part DEV-DB) is an atomic INSERT on the BID together with the new row: two
sessions refusing at once make one reroute; a second refusal makes none (undeliverable).

    refused(bbs, bid, fwd_id, partner, now=None) -> dict    called instead of today's "rejected" sysop PN
    switch_on(pms_cfg) -> bool                              fwd_auto_reroute (K1: a kept config off)

DB interface (sql_db, DEV-DB):
    bbs_reroute_take(bid, from_partner, to_partner, reason, ts) -> 'ok' | 'known' | 'error'
    bbs_reroute_get(bid) -> dict | None
    bbs_fwd_q_partners(bid) -> [(partner, flag), ...]       every queue row of the BID (optional; without it the
                                                            whole queue as the sysop reroute reads it)
Never raises into the forward session: an error keeps today's behaviour (the row 'R', the PN).
"""
import threading
import time

from bbs.bbs_cfg_compat import new_key
from bbs.bbs_sysop_text import spn
from cfg.logger_config import BBS_LOG

REASON_FS_R = 'fs_r'
REASON_BCM_UNKNOWN = 'bcm_unknown'     # T6 (3.8.2): pattern 1 of a foreign box's "no route" answer
KEEP_DAYS = 90                  # a mark goes after 90 days at the latest (3.8.1 'Memory')
PN_THROTTLE_S = 3600            # one sysop PN per partner and hour, the rest counted
FWDID_MAX = 20                  # pms_fwd_q.FWDID = <bid>-<partner> (DB>BBS-29): a longer one cannot be written
CANDIDATES_MAX = 8              # lookups per refusal at most (each one skips the refused candidates)
REROUTED, NO_WAY, ONCE, OFF, NOT_PN, ERROR = 'rerouted', 'no_way', 'once', 'off', 'not_pn', 'error'

_lock = threading.Lock()


def switch_on(pms_cfg) -> bool:
    return bool(new_key(pms_cfg or {}, 'fwd_auto_reroute'))


def _is_sysop_note(msg: dict) -> bool:
    subject = str(msg.get('subject', '') or '').strip()
    return subject.startswith('***') and subject.endswith('***')


def _out_msg(bbs, bid):
    from bbs import bbs_route_why as rw
    rows = bbs.get_db().bbs_get_out_msg_for_GUI(bid) or []
    return rw.lookup_msg(rows[0]) if rows else None


def _local(bbs, msg: dict) -> bool:
    """ a mail for this box itself (local delivery): never rerouted """
    own = str((getattr(bbs, '_pms_cfg', {}) or {}).get('user', '') or '').strip().upper()
    to_bbs = str(msg.get('recipient_bbs_call', '') or msg.get('recipient_bbs', '') or '').upper().split('.')[0]
    return bool(own) and to_bbs.split('-')[0] == own.split('-')[0]


def _passive(bbs, bid) -> bool:
    from bbs.bbs_passive_fwd import MARK_HEARD
    try:
        return any(str(m).startswith(MARK_HEARD) for m in bbs.get_db().bbs_get_in_marks(bid) or [])
    except Exception:       # noqa: BLE001 - unknown counts as passive: no reroute
        return True


def _blocked(bbs, partner: str) -> bool:
    """ SECURITY>BBS-116 SOLL 2: a partner whose call is blocked now is no candidate (fail closed) """
    try:
        if partner in bbs._global_block_list('block_bbs', 'block_call', 'reject_bbs', 'reject_call'):
            return True
        from core.security import get_security
        port_id = (bbs._fwd_cfg.get(partner) or {}).get('port_id', -1)
        return bool(get_security().call_state(port_id, partner))
    except Exception:       # noqa: BLE001 - unreadable block state: fail closed, no candidate
        return True


def _candidate(bbs, msg: dict, skip: set):
    """ the first hit of the real PN lookup without skip, a configured partner with PN forward on, not blocked """
    from bbs import bbs_route_why as rw
    skip = set(skip)
    for _ in range(CANDIDATES_MAX):
        hit = str(bbs._get_fwd_bbs_pn(msg, skip=tuple(sorted(skip))) or '').upper()
        if not hit or hit in skip:
            return ''
        cfg = bbs._fwd_cfg.get(hit)
        why, _arg = rw.refuses(hit, cfg, msg, ()) if cfg else ('not_cfg', '')
        fits = len(str(msg.get('bid_mid', ''))) + 1 + len(hit) <= FWDID_MAX
        if cfg and not why and fits and not _blocked(bbs, hit):
            return hit
        skip.add(hit)
    return ''


def _audit(partner, bid, rerouted, to, reason=REASON_FS_R):
    try:
        from core.security import get_security
        get_security().audit('bbs', 'bbs_fwd_refused', call=partner, bid=bid, reason=reason,
                             rerouted='yes' if rerouted else 'no', to=to)
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(f"BBS: audit bbs_fwd_refused {bid}: {ex!r}")


def _pn(bbs, bid, fwd_id, partner, line, now, head=None):
    """ today's 'rejected' PN with one more line; at most one per partner and PN_THROTTLE_S, the rest counted.
        head: another first text (T6: 'reported as unknown by <box>') """
    state = bbs.__dict__.setdefault('_reroute_pn', {})
    with _lock:
        last, held = state.get(partner, (0.0, 0))
        if last and now - last < PN_THROTTLE_S:
            state[partner] = (last, held + 1)
            return False
        state[partner] = (now, 0)
    text = (head or spn('bbs_spn_rejected', bid, fwd_id, partner)) + '\r' + line
    if held:
        text += '\r' + spn('bbs_spn_reroute_more', held)
    bbs.send_sysop_msg(topic=spn('bbs_spn_t_rejected'), msg=text)
    return True


def _old_pn(bbs, bid, fwd_id, partner):
    bbs.send_sysop_msg(topic=spn('bbs_spn_t_rejected'), msg=spn('bbs_spn_rejected', bid, fwd_id, partner))


def refused(bbs, bid: str, fwd_id: str, partner: str, now=None) -> dict:
    """ a refusal 'R' of our proposal `bid` by the session partner `partner`; the caller acks the row 'R' as
        before. Returns {result, to}. Not met (switch off, no PN, ...): today's PN, nothing else. """
    now = time.time() if now is None else now
    partner, bid = str(partner or '').strip().upper(), str(bid or '').strip()
    try:
        out = _decide(bbs, bid, partner)
    except Exception as ex:     # noqa: BLE001 - never into the session: today's behaviour
        BBS_LOG.error(f"BBS: reroute after refusal {bid}: {ex!r}")
        out = dict(result=ERROR, to='')
    if out['result'] in (OFF, NOT_PN, ERROR):
        _old_pn(bbs, bid, fwd_id, partner)
        return out
    to = out['to']
    if out['result'] == REROUTED:
        BBS_LOG.info(f"BBS: Refused by {partner}: {bid} rerouted over {to}")
        line = spn('bbs_spn_rerouted', to)
    elif out['result'] == ONCE:
        BBS_LOG.info(f"BBS: Refused by {partner}: {bid} already rerouted once (undeliverable)")
        line = spn('bbs_spn_reroute_once')
    else:
        BBS_LOG.info(f"BBS: Refused by {partner}: {bid} no other way (undeliverable)")
        line = spn('bbs_spn_reroute_none')
    _audit(partner, bid, out['result'] == REROUTED, to)
    _pn(bbs, bid, fwd_id, partner, line, now)
    if out['result'] == REROUTED:
        rebuild = getattr(bbs, '_build_new_fwd_Q', None)
        try:
            if callable(rebuild):
                rebuild()           # the new row is in the DB: the next queue build takes it anyway
        except Exception as ex:     # noqa: BLE001 - never into the forward session
            BBS_LOG.error(f"BBS: queue build after reroute {bid}: {ex!r}")
    return out


def _q_partners(db, bid: str) -> list:
    """ (partner, flag) of every queue row of the BID """
    get = getattr(db, 'bbs_fwd_q_partners', None)
    if callable(get):
        return list(get(bid) or [])
    from bbs import bbs_route_why as rw
    return [(rw._text(q[6]), rw._text(q[10])) for q in db.pms_get_fwd_q_for_GUI(active_only=False) or []
            if rw._text(q[1]) == bid]


def bcm_unknown(bbs, bid: str, partner: str, box: str, now=None) -> dict:
    """ T6 (bbs_forward.md 3.8.2): `box` reported our PN `bid` (sent to `partner`) as unknown (pattern 1, checked
        by bbs_noroute). The one reroute of 3.8.1, reason bcm_unknown; the box is left out too if it is a partner.
        Returns {result, to}; the caller counts the day limit (SECURITY>BBS-125 SOLL 1). """
    now = time.time() if now is None else now
    partner, box, bid = (str(x or '').strip().upper() for x in (partner, box, bid))
    try:
        out = _decide(bbs, bid, partner, REASON_BCM_UNKNOWN, extra_skip={box})
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(f"BBS: reroute after unknown report {bid}: {ex!r}")
        out = dict(result=ERROR, to='')
    if out['result'] in (OFF, NOT_PN, ERROR):
        return out
    to = out['to']
    if out['result'] == REROUTED:
        BBS_LOG.info(f"BBS: Reported unknown by {box}: {bid} (sent over {partner}) rerouted over {to}, "
                     f"the mail is on its way twice now")
        line = spn('bbs_spn_rerouted', to) + '\r' + spn('bbs_spn_bcm_twice')
    elif out['result'] == ONCE:
        BBS_LOG.info(f"BBS: Reported unknown by {box}: {bid} already rerouted once")
        line = spn('bbs_spn_reroute_once')
    else:
        BBS_LOG.info(f"BBS: Reported unknown by {box}: {bid} no other way")
        line = spn('bbs_spn_reroute_none')
    _audit(partner, bid, out['result'] == REROUTED, to, REASON_BCM_UNKNOWN)
    _pn(bbs, bid, '', partner, line, now, head=spn('bbs_spn_bcm_unknown', bid, box, partner))
    if out['result'] == REROUTED:
        rebuild = getattr(bbs, '_build_new_fwd_Q', None)
        try:
            if callable(rebuild):
                rebuild()
        except Exception as ex:     # noqa: BLE001
            BBS_LOG.error(f"BBS: queue build after reroute {bid}: {ex!r}")
    return out


def _decide(bbs, bid: str, partner: str, reason: str = REASON_FS_R, extra_skip=(), need_switch: bool = True) -> dict:
    """ need_switch False: the caller checked its own switch (3.8.3 b: noroute_reroute) """
    if need_switch and not switch_on(getattr(bbs, '_pms_cfg', {})):
        return dict(result=OFF, to='')
    if not bid or partner not in (getattr(bbs, '_fwd_cfg', {}) or {}):
        return dict(result=NOT_PN, to='')
    msg = _out_msg(bbs, bid)
    if not msg or msg.get('message_type') != 'P' or _is_sysop_note(msg) or _local(bbs, msg) or _passive(bbs, bid):
        return dict(result=NOT_PN, to='')
    db = bbs.get_db()
    if db.bbs_reroute_get(bid):
        return dict(result=ONCE, to='')
    rows = _q_partners(db, bid)
    skip = {partner} | {str(p or '').upper() for p, _flag in rows}
    skip |= {str(c).upper() for c in bbs._path_and_heard(msg)}
    skip |= {str(c).upper() for c in extra_skip if c}
    to = _candidate(bbs, msg, skip)
    if not to and reason == REASON_BCM_UNKNOWN:
        # KOORDINATION (T6): no way after a foreign report - the mark is not used up, a real FS R later can still
        # reroute the BID (a made-up box costs nothing)
        return dict(result=NO_WAY, to='')
    res = db.bbs_reroute_take(bid, partner, to, reason, time.time())
    if res == 'known':
        return dict(result=ONCE, to='')
    if res != 'ok':
        return dict(result=ERROR, to='')
    return dict(result=REROUTED if to else NO_WAY, to=to)


# facade (read, DEV-GUI): route_why.auto_reroute and the notes of the queue table (bbs_ui_port.fwd_queue_page)
def auto_reroute(db, bid: str):
    """ {from, to, time} of the reroute of `bid` or None (no mark, no DB, DB without the interface) """
    try:
        mark = db.bbs_reroute_get(str(bid or '').strip()) if db is not None else None
    except Exception as ex:     # noqa: BLE001 - an explanation, never an error of the window
        BBS_LOG.debug(f"BBS: auto_reroute {bid}: {ex!r}")
        return None
    if not mark:
        return None
    return {'from': mark.get('from_partner', ''), 'to': mark.get('to_partner', ''), 'time': mark.get('ts', 0)}


MARKS_CHUNK = 500               # bbs_reroute_for takes at most 500 BIDs (DB>BBS-29)


def marks_for(db, bids) -> dict:
    """ {bid: {from, to, time}} of the BIDs that had their reroute; {} on any error """
    out, bids = {}, sorted({str(b) for b in bids if b})
    get = getattr(db, 'bbs_reroute_for', None)
    if not callable(get):
        return {}
    try:
        for i in range(0, len(bids), MARKS_CHUNK):
            for bid, mark in (get(bids[i:i + MARKS_CHUNK]) or {}).items():
                out[bid] = {'from': mark.get('from_partner', ''), 'to': mark.get('to_partner', ''),
                            'time': mark.get('ts', 0)}
    except Exception as ex:     # noqa: BLE001 - the table shows without the notes
        BBS_LOG.debug(f"BBS: reroute marks: {ex!r}")
        return {}
    return out


def row_note(marks: dict, bid: str, partner: str, flag: str) -> dict:
    """ the note of one queue row: {'refused_by': X} on the refused 'R' row, {'rerouted_from': X} on the new row,
        {} else """
    mark = marks.get(bid)
    if not mark:
        return {}
    partner = str(partner or '').upper()
    if mark['to'] and partner == mark['to']:
        return {'rerouted_from': mark['from']}
    if partner == mark['from'] and str(flag or '').upper() == 'R':
        return {'refused_by': mark['from']}
    return {}


def prune(bbs, now=None) -> int:
    """ once a UTC day: bbs_reroute_cleanup(now - KEEP_DAYS); the number of marks removed (0: not today / no DB) """
    now = time.time() if now is None else now
    day = int(now // 86400)
    if bbs.__dict__.get('_reroute_prune_day') == day:
        return 0
    bbs._reroute_prune_day = day
    try:
        get_db = getattr(bbs, 'get_db', None)
        db = get_db() if callable(get_db) else None
        clean = getattr(db, 'bbs_reroute_cleanup', None)
        return int(clean(now - KEEP_DAYS * 86400) or 0) if callable(clean) else 0
    except Exception as ex:     # noqa: BLE001 - the next day tries again
        BBS_LOG.error(f"BBS: reroute marks prune: {ex!r}")
        return 0
