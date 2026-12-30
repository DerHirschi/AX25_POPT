"""
A7 / bbs_forward.md 3.8.3 b (SECURITY>BBS-127): the reaction to a recognised no-route report of another box.

Called by bbs_noroute for a report that counts (MUSS 1: it came in the forward session of exactly the partner that
our PN went to, and that PN has a queue row S+ to that partner). Steps:

    1. sysop: one PN per partner and UTC day with every report of that day (SOLL 2); reports after that day's PN
       go into the next day's PN
    2. block: the recipient (call@target box) for the forward to that partner (bbs_noroute_block; full: nothing
       new, SOLL 1)
    3. reroute only with the box switch noroute_reroute (K1, off): the one reroute of 3.8.1 without the reporting
       partner and the box; otherwise, or without another way, or after the one reroute: Hold
    4. a second report over the alternative: the same steps for that partner (its block, then Hold: one reroute
       per BID stays the rule)
At most REACT_PER_PARTNER reports a UTC day per partner get a reaction; more are hints only (bbs_noroute).
Hold of a stored PN over the DB step bbs_hold_by_bid (DEV-DB, DB>BBS-33): H only from '$' / 'S+', reason and
hold log in one transaction; 'ok' held now, 'H' was held already (counts as held), another state (forwarded ...),
an unknown BID or an error: not held, the sysop PN says so. Only a PN is held (the DB step does not look at the
type). A DB without the step (older module): the sysop PN says so and nothing else changes.
"""
import logging
import threading
import time

from bbs.bbs_sysop_text import spn
from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG

REACT_PER_PARTNER = 20
LINES_MAX = 50                  # lines of one sysop PN; more are counted
HOLD_REASON = 'noroute'
ACT_REROUTED, ACT_HELD, ACT_HOLD_NONE, ACT_HOLD_FAIL = 'rerouted', 'held', 'hold_unavailable', 'hold_failed'
LOG_TAG = 'BBS no route: '
_lock = threading.Lock()


def _day(now: float) -> str:
    return time.strftime('%Y-%m-%d', time.gmtime(now))


def get_blocks(bbs):
    blocks = bbs.__dict__.get('_noroute_blocks')
    if blocks is None:
        from bbs.bbs_noroute_block import Blocks
        from cfg.constant import CFG_bbs_data_path
        blocks = bbs._noroute_blocks = Blocks(CFG_bbs_data_path, persist=bool(bbs.__dict__.get('_service_persist')))
    return blocks


def recipient_key(msg: dict) -> str:
    from bbs.bbs_noroute_block import key
    return key(msg.get('receiver', ''), msg.get('recipient_bbs_call', '') or msg.get('recipient_bbs', ''))


def blocked_for(bbs, msg: dict) -> set:
    """ the partners the PN lookup skips for this recipient (3.8.3 b 2); never raises """
    try:
        rkey = recipient_key(msg)
        return get_blocks(bbs).partners_for(rkey) if rkey else set()
    except Exception as ex:     # noqa: BLE001 - an unreadable list blocks nothing (the next report blocks again)
        log_throttled(BBS_LOG, logging.ERROR, 'noroute_block_read', LOG_TAG + f'block list: {ex!r}')
        return set()


def _box_key(bbs, key: str):
    from bbs.bbs_cfg_compat import new_key
    return new_key(getattr(bbs, '_pms_cfg', None) or {}, key)


def _react_ok(bbs, partner: str, now: float) -> bool:
    state = bbs.__dict__.setdefault('_noroute_react_day', {})
    with _lock:
        day = _day(now)
        if state.get('day') != day:
            state.clear()
            state['day'] = day
        n = state.get(partner, 0)
        if n >= REACT_PER_PARTNER:
            return False
        state[partner] = n + 1
        return True


def _hold(bbs, bid: str, msg: dict = None) -> str:
    db = bbs.get_db()
    fnc = getattr(db, 'bbs_hold_by_bid', None)
    if not callable(fnc):
        return ACT_HOLD_NONE
    if msg is not None and str(msg.get('message_type', '') or '').upper() != 'P':
        return ACT_HOLD_FAIL            # the DB step would hold a bulletin too: only our PN
    try:
        return ACT_HELD if fnc(bid, HOLD_REASON, 'SYSTEM') in ('ok', 'H') else ACT_HOLD_FAIL
    except Exception as ex:     # noqa: BLE001 - the mail stays as it is
        BBS_LOG.error(LOG_TAG + f'hold {bid}: {ex!r}')
        return ACT_HOLD_FAIL


def _audit(partner, bid, box, action, block):
    try:
        from core.security import get_security
        get_security().audit('bbs', 'bbs_noroute_react', call=partner, bid=bid, box=box, step=action,
                             block=block)
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(LOG_TAG + f'audit bbs_noroute_react: {ex!r}')


def react(bbs, bid: str, partner: str, box: str, reason: str, now: float = None) -> str:
    """ the steps 1-4 for one counting report -> the action ('' when the day limit of the partner is reached) """
    from bbs import bbs_fwd_reroute as rr
    from bbs.bbs_noroute_block import days_of
    now = time.time() if now is None else now
    if not _react_ok(bbs, partner, now):
        return ''
    msg = rr._out_msg(bbs, bid) or {}
    rkey = recipient_key(msg)
    block = get_blocks(bbs).add(partner, rkey, bid, reason, days_of(_box_key(bbs, 'noroute_block_days'))) \
        if rkey else 'bad'
    action, to = '', ''
    if block != 'full' and _box_key(bbs, 'noroute_reroute') is True:
        out = rr._decide(bbs, bid, partner, rr.REASON_BCM_UNKNOWN, extra_skip={box} | blocked_for(bbs, msg),
                         need_switch=False)
        if out.get('result') == rr.REROUTED:
            action, to = ACT_REROUTED, out.get('to', '')
            rebuild = getattr(bbs, '_build_new_fwd_Q', None)
            try:
                if callable(rebuild):
                    rebuild()
            except Exception as ex:     # noqa: BLE001
                BBS_LOG.error(LOG_TAG + f'queue build after reroute {bid}: {ex!r}')
    if not action:
        action = _hold(bbs, bid, msg)
    if block == 'full':
        log_throttled(BBS_LOG, logging.WARNING, ('noroute_block_full', partner),
                      LOG_TAG + f'block list of {partner} full: nothing new blocked, the mail is held')
    BBS_LOG.info(LOG_TAG + f'{bid} reported by {box} over {partner}: block {block}, {action} {to}'.rstrip())
    _audit(partner, bid, box, action, block)
    line = spn('bbs_spn_noroute_report', box, bid, str(msg.get('recipient_bbs', '') or rkey), _words(action, to))
    if block == 'full':
        line += '\r' + spn('bbs_spn_noroute_block_full')
    report(bbs, partner, line, now)
    return action


def _words(action: str, to: str) -> str:
    if action == ACT_REROUTED:
        return spn('bbs_spn_noroute_act_rerouted', to) + '\r' + spn('bbs_spn_bcm_twice')     # on its way twice
    return spn({ACT_HELD: 'bbs_spn_noroute_act_held', ACT_HOLD_NONE: 'bbs_spn_noroute_act_hold_none'}.get(
        action, 'bbs_spn_noroute_act_hold_fail'))


# ------------------------------------------------------------------ SOLL 2: one sysop PN per partner and UTC day
def report(bbs, partner: str, line: str, now: float):
    state = bbs.__dict__.setdefault('_noroute_pn', {})
    with _lock:
        ent = state.setdefault(partner, {'day': '', 'lines': [], 'more': 0})
        if len(ent['lines']) < LINES_MAX:
            ent['lines'].append(line)
        else:
            ent['more'] += 1
        due = ent['day'] != _day(now)
    if due:
        _send(bbs, partner, now)


def _send(bbs, partner: str, now: float):
    state = bbs.__dict__.setdefault('_noroute_pn', {})
    with _lock:
        ent = state.get(partner)
        if not ent or not ent['lines']:
            return
        lines, more = ent['lines'], ent['more']
        ent.update(day=_day(now), lines=[], more=0)
    text = '\r\r'.join(lines)
    if more:
        text += '\r\r' + spn('bbs_spn_reroute_more', more)
    try:
        bbs.send_sysop_msg(topic=spn('bbs_spn_t_noroute_report', partner), msg=text)
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(LOG_TAG + f'sysop PN for {partner}: {ex!r}')


def flush(bbs, now: float = None):
    """ cron: the reports that waited for a new UTC day go out """
    now = time.time() if now is None else now
    for partner, ent in list((bbs.__dict__.get('_noroute_pn') or {}).items()):
        if ent['lines'] and ent['day'] != _day(now):
            _send(bbs, partner, now)
