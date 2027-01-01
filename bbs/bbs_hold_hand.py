"""
BBS-295 (b) (user, KOORDINATION>BBS-HOLD-FREIGABE 31.12., BBS-602): the sysop holds a mail BY HAND while a
forward of it is still open - the message center's button 'Hold' (All PN, All bulletins, forward queue) and the
same item in its row menu.

Rules (KOORDINATION>BBS-602):
- only a mail with an open forward (pms_fwd_q F / S= / $); it acts on ALL open forwards of the BID, never on the
  ones sent already (so a partner that has it does not get it twice after the release)
- an offer of it runs ('SW' in the DB, or the BID in the next queue of a session / a session with one of its
  partners): refused as a whole, no partial hold - REFUSE_RUNNING ('Forward runs - try again later')
- the open rows are DELETED in the same DB transaction as the check for 'SW' (sql_db bbs_hold_by_hand); the hold
  log and the audit name every deleted row (partner, flag)
- afterwards a normal held mail (reason 'by_hand'): release (H -> '$', routed again - the ways may have changed
  meanwhile) or discard over hold_release / hold_discard as the others

The race with a forward run (the same as bbs_reroute's): the BID leaves the memory queues FIRST, so a session
starting now does not take it; a session that runs with one of the partners, or a next queue that has it, puts
everything back and refuses. A DB refusal ('SW' set meanwhile, no open row, ...) puts it back as well.

No Tk. Called from the facade's slow command thread like BBS.reroute (the memory queues are plain dicts / lists;
the pop comes before the DB step, see above).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

OK = 'bbs_hbh_ok'
REFUSE_NO_OPEN = 'bbs_hbh_no_open'          # no open forward (sent already, never queued, a held mail)
REFUSE_RUNNING = 'bbs_hbh_running'          # an offer runs: try again later
REFUSE_NOT_IN_BOX = 'bbs_hbh_not_in_box'    # no incoming copy to hold
REFUSE_HELD = 'bbs_hbh_held'                # held already
REFUSE_STATE = 'bbs_hbh_state'              # the mail has another state
REFUSE_FAILED = 'bbs_hbh_failed'            # DB off / without the step / an error
KEYS = (OK, REFUSE_NO_OPEN, REFUSE_RUNNING, REFUSE_NOT_IN_BOX, REFUSE_HELD, REFUSE_STATE, REFUSE_FAILED)
MEMORY_FREE = ('F', 'S=')                   # memory flags nobody offers yet ('$' / 'SW': a session has it)
BIDS_MAX = 50                               # one call (as bbs.msg_release)
_DB_KEYS = {'no_open': REFUSE_NO_OPEN, 'running': REFUSE_RUNNING, 'not_in_box': REFUSE_NOT_IN_BOX,
            'H': REFUSE_HELD}
LOG_TAG = 'BBS hold by hand: '


def _partners_with(bbs, bid: str) -> list:
    return [call for call, q_vars in list((getattr(bbs, '_fwd_BBS_q', None) or {}).items())
            if bid in ((q_vars or {}).get('bbs_fwd_q') or {})]


def _running(bbs, partners) -> bool:
    return any(bbs._get_fwd_conns(call=call) for call in partners)


def _take(bbs, bid: str, partners) -> tuple:
    """ the BID out of the memory queues of partners -> (taken {call: (entry, was_next)}, busy) """
    taken, busy = {}, False
    for call in partners:
        q_vars = bbs._fwd_BBS_q.get(call) or {}
        fwd_q, next_q = q_vars.get('bbs_fwd_q') or {}, q_vars.get('bbs_fwd_next_q')
        entry = fwd_q.pop(bid, None)
        if entry is None:
            continue
        was_next = isinstance(next_q, list) and bid in next_q
        if was_next:
            next_q.remove(bid)
        taken[call] = (entry, was_next)
        if was_next or str((entry or {}).get('flag', 'F')) not in MEMORY_FREE:
            busy = True
    return taken, busy


def _put_back(bbs, bid: str, taken: dict):
    for call, (entry, was_next) in taken.items():
        q_vars = bbs._fwd_BBS_q.get(call)
        if not q_vars:
            continue
        q_vars.setdefault('bbs_fwd_q', {})[bid] = entry
        next_q = q_vars.get('bbs_fwd_next_q')
        if was_next and isinstance(next_q, list) and bid not in next_q:
            next_q.append(bid)


def _audit(bid: str, by_call: str, via: str, gone: list):
    try:
        from core.security import get_security
        get_security().audit('bbs', 'bbs_hold_by_hand', bid=bid, by=by_call, via=via,
                             unqueued=','.join(f'{p}:{f}' for p, f in gone))
    except Exception as ex:     # noqa: BLE001 - the audit never undoes the hold
        BBS_LOG.error(LOG_TAG + f'audit {bid}: {ex!r}')


def hold_one(bbs, bid: str, by_call: str = '', via: str = 'GUI') -> str:
    """ one BID by hand -> one of KEYS """
    bid = str(bid or '').strip()
    db = bbs.get_db()
    step = getattr(db, 'bbs_hold_by_hand', None)
    if not bid or not callable(step):
        return REFUSE_FAILED
    partners = _partners_with(bbs, bid)
    if _running(bbs, partners):
        return REFUSE_RUNNING
    taken, busy = _take(bbs, bid, partners)
    if busy or _running(bbs, partners):        # a session started meanwhile or has it in its next queue
        _put_back(bbs, bid, taken)
        return REFUSE_RUNNING
    try:
        state, gone = step(bid, by_call, via)
    except Exception as ex:     # noqa: BLE001 - nothing changed in the DB (one transaction): back as it was
        _put_back(bbs, bid, taken)
        log_throttled(BBS_LOG, logging.ERROR, ('bbs_hold_by_hand', type(ex).__name__),
                      LOG_TAG + f'{bid}: {ex!r}')
        return REFUSE_FAILED
    if state != 'ok':
        _put_back(bbs, bid, taken)
        return _DB_KEYS.get(state, REFUSE_FAILED if state is None else REFUSE_STATE)
    BBS_LOG.info(LOG_TAG + f"{bid} held by {by_call or '?'} via {via}, open forwards removed: "
                           f"{', '.join(f'{p}:{f}' for p, f in gone) or '-'}")
    _audit(bid, by_call, via, gone)
    note = getattr(bbs, 'note_event', None)
    if callable(note):
        try:
            note('hold', '', f'by hand ({by_call or "?"} via {via})', bid)
        except Exception as ex:     # noqa: BLE001 - the event log never stops a hold
            BBS_LOG.debug(LOG_TAG + f'event: {ex!r}')
    return OK


def hold(bbs, bids, by_call: str = '', via: str = 'GUI') -> dict:
    """ the BIDs by hand -> {bid: key} in the given order (doubles once) """
    out = {}
    for bid in list(dict.fromkeys(str(b or '').strip() for b in (bids or ()) if b))[:BIDS_MAX]:
        out[bid] = hold_one(bbs, bid, by_call, via)
    return out
