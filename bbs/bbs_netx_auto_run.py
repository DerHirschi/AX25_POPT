"""
NETX automatic mode, stage 2 (bbs_netx.md 3.6.2, R83 A6): the hourly check and the undo with their I/O - the
config (BBS.apply_cfg_change under BBS._APPLY_LOCK, on the config as it is at that moment), the security audit,
the BBS log and the sysop PN. The decisions are the pure functions of bbs_netx_auto; this module only moves data
between them and the box. One lock per box (_netx_auto_lock) keeps the check and an undo by hand apart.

check(bbs, stage, now)   the task step: switch-off, by hand, self-check, the basis, the seen days, one change
undo(bbs, cid, now)      bbs.route_auto_undo (sysop)
"""
import threading
import time

from bbs import bbs_fwd_window as fwd_window
from bbs import bbs_netx_auto as na
from cfg.logger_config import BBS_LOG

TAG = na.LOG_TAG
_CREATE = threading.Lock()


def lock(bbs):
    with _CREATE:
        lock = bbs.__dict__.get('_netx_auto_lock')
        if lock is None:
            lock = bbs._netx_auto_lock = threading.RLock()
        return lock


def _audit(action: str, **detail):
    try:
        from core.security import get_security
        get_security().audit('bbs', action, **{k: str(v) for k, v in detail.items()})
    except Exception as ex:      # noqa: BLE001 - the change is saved; the audit never breaks it
        BBS_LOG.warning(TAG + f'audit not written ({ex!r})')


def _pn(bbs, topic: str, text: str):
    try:
        bbs.send_sysop_msg(topic, text)
    except Exception as ex:      # noqa: BLE001 - a sysop PN never stops the check
        BBS_LOG.warning(TAG + f'sysop PN not sent ({ex!r})')


def _cfg_now() -> dict:
    from cfg.popt_config import POPT_CFG
    return POPT_CFG.get_BBS_cfg() or {}


def saved_stage(cfg: dict = None) -> int:
    """ route_auto of the saved config (review F1: the box copy _pms_cfg follows only at the reinit) """
    from bbs.bbs_cfg_compat import new_key
    return na.stage(new_key(_cfg_now() if cfg is None else (cfg or {}), 'route_auto'))


def _pn_daily(bbs, key: str, topic: str, text: str, now: float):
    """ a sysop PN at most once a day per key (failed undo, state not saved: review F3/F5) """
    told = bbs.__dict__.setdefault('_netx_auto_told', {})
    last = told.get(key)
    if last is not None and 0 <= now - last < na.DAY:
        return
    told[key] = now
    _pn(bbs, topic, text)


def _by_hand(c: dict, data: dict, now: float):
    """ the sysop changed the rule: the change ends, and its target waits like after an undo (review F2: not
        proposed and set again a week later) """
    c.update(state='by_hand', reason='by_hand')
    data.setdefault('pauses', {})[c['target']] = now + na.PAUSE_DAYS * na.DAY


def dry_partner(bbs, cfg: dict, target: str) -> str:
    """ the partner a PN @target would take on cfg: route_why_box on a shallow copy of the box that reads cfg
        (nothing stored, the real box untouched); '' on any error """
    dry = object.__new__(type(bbs))
    dry.__dict__.update(bbs.__dict__)
    dry._pms_cfg = cfg
    dry._fwd_cfg = cfg.get('fwd_bbs_cfg') or {}
    try:
        return str(dry.route_why_box(target).get('partner') or '').upper()
    except Exception as ex:      # noqa: BLE001 - no answer: no change
        BBS_LOG.debug(TAG + f'route check of {target} failed ({ex!r})')
        return ''


def _waits(bbs, call: str, target: str) -> bool:
    """ an open mail to target waits in the queue of call (flag open, first part of the hierarchy) """
    from bbs.fwd_route_data import QUEUE_OPEN
    q_vars = (bbs.get_bbsQ_vars() or {}).get(call) or {}
    for e in dict(q_vars.get('bbs_fwd_q') or {}).values():
        if not isinstance(e, dict) or str(e.get('flag', 'F')) not in QUEUE_OPEN:
            continue
        at = str(e.get('to_bbs_call') or e.get('to_bbs') or '').strip().upper().split('.')[0]
        if at == target:
            return True
    return False


def _undo_one(bbs, c: dict, data: dict, by: str, reason: str, now: float) -> str:
    """ takes T out of P's list if the rule is as the change left it -> 'undone' / 'by_hand' / 'failed' """
    target, call = c['target'], c['partner']

    def change(old):
        if not na.rule_still((old or {}).get('fwd_bbs_cfg'), target, call):
            return None, 'by_hand'
        return na.with_target(old, target, call, add=False), ''
    ok, errors, _pending, note = bbs.apply_cfg_change(change, way='bbs.route_auto_undo')
    if note == 'by_hand':
        _by_hand(c, data, now)
        BBS_LOG.info(TAG + f'change {c["id"]} ({target} over {call}) changed by hand, left as it is')
        return 'by_hand'
    if not ok:
        BBS_LOG.warning(TAG + f'undo of change {c["id"]} ({target} over {call}) not saved: {errors}')
        return 'failed'
    c.update(state='undone', reason=reason or by, by=by, undo_ts=now)
    data.setdefault('pauses', {})[target] = now + na.PAUSE_DAYS * na.DAY
    _audit('bbs_route_auto_undo', id=c['id'], target=target, partner=call, by=by)
    BBS_LOG.info(TAG + f'change {c["id"]} undone ({target} no longer over {call}; {by}: {reason or by})')
    return 'undone'


def _switch_off(bbs, data: dict, now: float) -> int:
    rows, failed = [], []
    for c in sorted([c for c in data.get('changes', ()) if c['state'] in na.OPEN_STATES],
                    key=lambda c: (-c['ts'], -c['id'])):
        got = _undo_one(bbs, c, data, 'switch_off', 'switch_off', now)
        if got == 'undone':
            rows.append(c)
        elif got == 'failed':
            failed.append(c)
    data.update(s2_on=False, seen={})
    data.pop('check_ts', None)
    if rows:
        _pn(bbs, 'NETX: routes taken back', na.undo_pn(rows, 'switch_off'))
    if failed:          # review F5: retried every hour, told once a day
        _pn_daily(bbs, 'undo_failed', 'NETX: routes not taken back', na.undo_failed_pn(failed), now)
    return len(rows)


def _refused(data: dict, target: str, why, now: float):
    """ a change that was not saved: counted per target, logged at most once a day, the third in a row pauses it """
    ent = data.setdefault('refused', {}).get(target) or [0, now, 0.0]
    n = ent[0] + 1
    if now - ent[2] >= na.DAY or ent[2] > now:
        BBS_LOG.info(TAG + f'{target}: change not saved ({why}), stays a suggestion')
        ent[2] = now
    if n >= na.REFUSE_MAX:
        data.setdefault('pauses', {})[target] = now + na.PAUSE_DAYS * na.DAY
        data['refused'].pop(target, None)
        BBS_LOG.info(TAG + f'{target}: {n} refused saves in a row, paused for {na.PAUSE_DAYS} days')
        return
    data['refused'][target] = [n, now, ent[2]]


def _reason(c: dict, rep) -> str:
    entry = next((e for e in rep or () if e.get('call') == c['via']), {})
    days = [time.strftime('%Y-%m-%d', time.gmtime(r['received'])) for r in (entry.get('routes') or [])[:na.RUNS]
            if r.get('received')]
    return (f"{c['via']} reported {c['rep_hops']} hops to {c['dest']} (signed runs received {', '.join(days)}); "
            f"the shortest own way over another partner has {c['own_min']} hops.")


def _apply(bbs, c: dict, data: dict, rep, now: float) -> bool:
    target, call = c['dest'], c['via']

    def change(old):
        if saved_stage(old) != 2:
            return None, 'stage'            # review F1: switched off in between - nothing is set
        fwd = (old or {}).get('fwd_bbs_cfg') or {}
        p_cfg = fwd.get(call)
        if not isinstance(p_cfg, dict) or target in na.ruled_targets(fwd):
            return None, 'gone'
        if p_cfg.get('noConnect') or p_cfg.get('pn_fwd_alter_path') or not p_cfg.get('pn_fwd', True):
            return None, 'partner'
        new = na.with_target(old, target, call, add=True)
        got = dry_partner(bbs, new, target)
        if got != call:
            return None, f'route {got or "none"}'
        return new, ''
    ok, errors, pending, note = bbs.apply_cfg_change(change, way='bbs.route_auto')
    if not ok and note == 'stage':
        return False
    if not ok:
        _refused(data, target, note or ', '.join(str(e) for e in errors)[:80] or 'refused', now)
        return False
    # review F3: the change goes into the list first - nothing after the config write may lose it
    cid = max([data.get('next_id', 1)] + [x['id'] + 1 for x in data.get('changes', ())])
    data['next_id'] = cid + 1
    entry = {'id': cid, 'ts': now, 'target': target, 'partner': call, 'state': 'active', 'base': None,
             'reason': 'b11'}
    data.setdefault('changes', []).append(entry)
    data['changes'] = na.trim(data['changes'])
    data.get('refused', {}).pop(target, None)
    try:
        entry['base'] = na.failed_share(bbs.get_fwd_reach().tried(call, now - 7 * na.DAY, now, now=now))[1]
    except Exception as ex:      # noqa: BLE001 - no base: the self-check compares with 0 (strict)
        BBS_LOG.warning(TAG + f'change {cid}: reach of {call} not read ({ex!r}), no base')
    _audit('bbs_route_auto_set', id=cid, target=target, partner=call)
    BBS_LOG.info(TAG + f'change {cid}: mail to {target} now over {call} (B11, stage 2)'
                 + (' - saved, the reinit waits for the forward session' if pending else ''))
    _pn(bbs, 'NETX: route changed', na.set_pn(c, _reason(c, rep)))
    return True


def _self_checks(bbs, data: dict, fwd: dict, now: float, elapsed: float) -> list:
    """ by hand and the self-check of every open change; -> the undone ones of the self-check """
    reach, undone = bbs.get_fwd_reach(), []
    for c in [c for c in data.get('changes', ()) if c['state'] in na.OPEN_STATES]:
        if not na.rule_still(fwd, c['target'], c['partner']):
            _by_hand(c, data, now)
            BBS_LOG.info(TAG + f'change {c["id"]} ({c["target"]} over {c["partner"]}) changed by hand')
            continue
        if c['state'] != 'active':
            continue
        if _waits(bbs, c['partner'], c['target']):
            if fwd_window.conn_open(fwd.get(c['partner']) or {}, now):
                c['stuck_s'] = c.get('stuck_s', 0.0) + elapsed
        else:
            c['stuck_s'] = 0.0
        if c['stuck_s'] >= na.STUCK_H * 3600:
            if _undo_one(bbs, c, data, 'self_check', 'stuck', now) == 'undone':
                undone.append(c)
            continue
        verdict, why = na.self_check(c, now, reach.tried(c['partner'], c['ts'], now, now=now))
        if verdict == 'undo':
            if _undo_one(bbs, c, data, 'self_check', why, now) == 'undone':
                undone.append(c)
        elif verdict == 'keep':
            c['state'] = 'kept'
            BBS_LOG.info(TAG + f'change {c["id"]} ({c["target"]} over {c["partner"]}) kept after the self-check')
    return undone


def _candidates(bbs, fwd: dict, now: float) -> tuple:
    """ (the stage 2 candidates, the reported runs) from the B11 suggestions of this moment """
    src, res = bbs.netx_auto_inputs(now)
    if not src or not src.get('reported'):
        return [], []
    s11 = na.b11(res['pairs'], src['reported'], na.working(res['partners']), res['own'])
    cands = [b for b in (na.basis(s, src['reported'], res.get('paths'), fwd, res['own'], now) for s in s11) if b]
    return cands, src['reported']


def check(bbs, stage: int, now: float = None) -> int:
    """ the stage 2 step of the hourly task -> changes made or undone """
    now = time.time() if now is None else now
    with lock(bbs):
        state = bbs.get_netx_auto_state()
        data = state.data()
        if state.load_status != 'ok' and not bbs.__dict__.get('_netx_auto_lost_told'):
            bbs._netx_auto_lost_told = True
            if stage == 2:
                _pn(bbs, 'NETX: automatic changes lost', na.lost_pn(state.load_status == 'broken'))
        open_ = [c for c in data.get('changes', ()) if c['state'] in na.OPEN_STATES]
        if stage != 2 and not data.get('s2_on') and not open_:
            return 0
        try:
            return _switch_off(bbs, data, now) if stage != 2 else _check_s2(bbs, state, data, now)
        finally:
            # review F3: whatever raised after a config write, the state of this moment is kept and saved
            state.update(data)
            _save(bbs, state, now)


def _save(bbs, state, now: float) -> bool:
    if state.save():
        return True
    _pn_daily(bbs, 'save_failed', 'NETX: state not saved', na.save_failed_pn(), now)
    return False


def _check_s2(bbs, state, data: dict, now: float) -> int:
    fwd = _cfg_now().get('fwd_bbs_cfg') or {}
    last = data.get('check_ts')
    elapsed = min(now - last, na.GAP_S) if data.get('s2_on') and na._ts_ok(last) and last <= now else 0.0
    undone = _self_checks(bbs, data, fwd, now, elapsed)
    if undone:
        _pn(bbs, 'NETX: route taken back', na.undo_pn(undone, 'self_check'))
    cands, rep = _candidates(bbs, fwd, now)
    seen = na.seen_update(data.get('seen'), [na.seen_key(c['dest'], c['via']) for c in cands], now, last,
                          bool(data.get('s2_on')))
    choice = na.pick(cands, seen, data.get('changes'), data.get('pauses'), now)
    data.update(seen=seen, check_ts=now, s2_on=True)
    data['pauses'] = {k: v for k, v in (data.get('pauses') or {}).items() if v > now}
    made = False
    if choice:
        # review F3: the state is written before a change - a box that cannot keep it never changes a route
        state.update(data)
        if _save(bbs, state, now):
            made = _apply(bbs, choice, data, rep, now)
    return len(undone) + int(made)


def undo(bbs, cid, now: float = None) -> dict:
    """ bbs.route_auto_undo: {ok, state, error ('' / 'unknown' / 'not_open' / 'by_hand' / 'failed')} """
    now = time.time() if now is None else now
    with lock(bbs):
        state = bbs.get_netx_auto_state()
        data = state.data()
        c = next((x for x in data.get('changes', ()) if x['id'] == cid), None)
        if c is None:
            return {'ok': False, 'state': '', 'error': 'unknown'}
        if c['state'] not in na.OPEN_STATES:
            return {'ok': False, 'state': c['state'], 'error': 'not_open'}
        try:
            got = _undo_one(bbs, c, data, 'sysop', 'sysop', now)
        finally:
            state.update(data)
            _save(bbs, state, now)
        return {'ok': got == 'undone', 'state': c['state'], 'error': '' if got == 'undone' else got}
