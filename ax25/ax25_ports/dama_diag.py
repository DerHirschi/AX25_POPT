"""
DAMA diagnosis (PRIO 46, sketch DEV-Plan-Protokoll/berichte/SKIZZE_PRIO46_DAMA_DIAGNOSE.md): pure functions, no Tk.

Input: the snapshots the ports already have, port.dama_snapshot() (slave, P7) and port.dama_master_snapshot()
(master, P11b); both None when that side is off. Output: rows and texts for the window gui/dama/window.py, the
sysop command DAMA of the node CLI (cli/cli_commands/cli_cmd_dama.py, R40) and the extra marks of the MH column
'EAX/DAMA'. tr(key) is the string table lookup (keys dd_*, cfg/string_tab_dama.py).
Here and not under gui/: the package gui imports matplotlib/Tk, the CLI must run without a GUI (headless).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

# slave: why a heard master is not taken (DamaSlave._meets / snapshot), port: why DAMA is off although configured
SLAVE_REASONS = {
    'lost': 'dd_why_lost',
    'no answer to us': 'dd_why_no_answer',
    'too few frames': 'dd_why_few_frames',
    'not in the master list': 'dd_why_not_listed',
    'port group (not checked yet)': 'dd_why_port_group',
}
# master: states of a user (DamaUser.state)
USER_STATES = {
    'wartet': 'dd_st_waiting',
    'gepollt': 'dd_st_polled',
    'sendet': 'dd_st_sending',
    'inaktiv': 'dd_st_idle',
    'getrennt': 'dd_st_gone',
}
MARK_OUR_MASTER = 'DAMA-M●'     # 'DAMA-M●': the master our slave port follows right now
MARK_OUR_USER = 'DAMA-S'            # a user in our own master cycle (sure, not only likely)


def norm_call(call) -> str:
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


def _text(tr, key, *args):
    text = tr(key)
    try:
        return text.format(*args) if args else text
    except (IndexError, KeyError, ValueError):
        return text


def reason_text(tr, reason) -> str:
    if not reason:
        return ''
    key = SLAVE_REASONS.get(str(reason))
    return tr(key) if key else str(reason)


def state_text(tr, state) -> str:
    key = USER_STATES.get(str(state))
    return tr(key) if key else str(state or '')


def secs(value) -> str:
    try:
        return f'{float(value):.1f} s'
    except (TypeError, ValueError):
        return '-'


# ------------------------------------------------------------------------------------------------ collect
def _snapshot_failed(port_id, side: str, ex: Exception):
    log_throttled(logger, logging.WARNING, ('dama_diag_snapshot', port_id, side, type(ex).__name__),
                  f"DAMA diagnosis: port {port_id}: {side} snapshot failed: {ex!r}")


def port_snapshots(ports) -> list:
    """ [(port_id, name, slave snapshot or None, master snapshot or None)] of all ports, sorted by id.
        ports: {port_id: AX25Port}. A port that fails to answer counts as off (never breaks the window). """
    out = []
    for port_id, port in sorted((ports or {}).items(), key=lambda kv: kv[0]):
        if port is None:
            continue
        slave = master = None
        try:
            slave = port.dama_snapshot() if hasattr(port, 'dama_snapshot') else None
        except Exception as ex:     # counts as off; shown (throttled, the window asks every 2 s), not hidden
            _snapshot_failed(port_id, 'slave', ex)
        try:
            master = port.dama_master_snapshot() if hasattr(port, 'dama_master_snapshot') else None
        except Exception as ex:     # as above
            _snapshot_failed(port_id, 'master', ex)
        name = str(getattr(port, 'portname', '') or '')
        out.append((port_id, name, slave, master))
    return out


def mh_masters_by_port(mh_db: dict, is_master) -> dict:
    """ {port_id: [calls]} of the DAMA masters the MH list knows (is_master(ent) -> bool, MHList.proto_flags) """
    out = {}
    for port_id, port_db in list((mh_db or {}).items()):
        calls = []
        for call, ent in list((port_db or {}).items()):
            try:
                if is_master(ent):
                    calls.append(str(call))
            except Exception:   # an MH entry the flag check cannot read is no master (display only)
                continue
        if calls:
            out[port_id] = sorted(calls)
    return out


def diag_ports(snaps: list, mh_masters: dict = None) -> list:
    """ the ports for the list on the left: every port with slave or master on, and ports with both off where the
        MH list knows a DAMA master (R5: 'master heard, slave off'). [dict(port_id, name, slave, master, heard)] """
    mh_masters = mh_masters or {}
    out = []
    for port_id, name, slave, master in snaps:
        heard = list(mh_masters.get(port_id, ()))
        if slave is None and master is None and not heard:
            continue
        out.append(dict(port_id=port_id, name=name, slave=slave, master=master, heard=heard))
    return out


# ------------------------------------------------------------------------------------------------ texts
def port_summary(tr, port: dict) -> str:
    slave, master = port.get('slave'), port.get('master')
    blocked = (slave or {}).get('blocked') or (master or {}).get('blocked')
    if blocked:
        return _text(tr, 'dd_sum_blocked', reason_text(tr, blocked))
    if master is not None:
        times = master.get('cycle_time_s') or {}
        return _text(tr, 'dd_sum_master', len(master.get('users') or ()), secs(times.get('last', 0.0)))
    if slave is not None:
        if slave.get('master'):
            return _text(tr, 'dd_sum_slave_on', slave['master'])
        return tr('dd_sum_slave_none')
    return _text(tr, 'dd_sum_heard_off', ', '.join(port.get('heard') or ()))


def port_label(tr, port: dict) -> str:
    name = f" {port['name']}" if port.get('name') else ''
    return f"{port['port_id']}{name}: {port_summary(tr, port)}"


def slave_head(tr, slave) -> list:
    """ [(label, value)] for the head of the slave tab; [] when the slave is off """
    if not slave:
        return []
    active = bool(slave.get('master'))
    return [
        (tr('dd_h_mode'), str(slave.get('mode', ''))),
        (tr('dd_h_master'), slave.get('master') or '-'),
        (tr('dd_h_since'), secs(slave.get('active_s')) if active else '-'),
        (tr('dd_h_lost_in'), secs(slave.get('active_until_s')) if active else '-'),
        (tr('dd_h_polls'), str(slave.get('polls_rx', 0))),
        (tr('dd_h_held'), str(slave.get('held', 0))),
        (tr('dd_h_blocked'), reason_text(tr, slave.get('blocked')) or '-'),
    ]


def slave_rows(tr, slave) -> list:
    """ heard master candidates: (call, last, polls, answer proven, active, why not taken) """
    rows = []
    for cand in (slave or {}).get('heard') or ():
        rows.append((cand.get('call', ''), secs(cand.get('last_s')), str(cand.get('polls', 0)),
                     tr('dd_yes') if cand.get('proof') else tr('dd_no'),
                     tr('dd_yes') if cand.get('active') else '',
                     reason_text(tr, cand.get('reason'))))
    return rows


def master_head(tr, master) -> list:
    if not master:
        return []
    times = master.get('cycle_time_s') or {}
    err = master.get('tx_end_err_s') or {}
    fb = _text(tr, 'dd_tx_fb_on', err.get('avg', 0.0), err.get('n', 0)) if master.get('tx_feedback') \
        else tr('dd_tx_fb_off')
    return [
        (tr('dd_h_cycle'), str(master.get('cycle_no', 0))),
        (tr('dd_h_current'), master.get('current') or '-'),
        (tr('dd_h_cycle_time'), _text(tr, 'dd_cycle_times', secs(times.get('last')), secs(times.get('avg')),
                                      secs(times.get('max')))),
        (tr('dd_h_poll_load'), f"{round(float(master.get('poll_load', 0.0) or 0.0) * 100)} %"),
        (tr('dd_h_paused'), tr('dd_yes') if master.get('paused') else tr('dd_no')),
        (tr('dd_h_busy'), secs(master.get('channel_busy_est_until_s'))),
        (tr('dd_h_tx_fb'), fb),
        (tr('dd_h_blocked'), reason_text(tr, master.get('blocked')) or '-'),
    ]


def master_rows(tr, master) -> list:
    """ users of the cycle: (call, state, prio, polls, tries, frames rx/tx, violations, next poll in) """
    rows = []
    for user in (master or {}).get('users') or ():
        rows.append((user.get('call', ''), state_text(tr, user.get('state')), str(user.get('prio', 0)),
                     str(user.get('polls', 0)), str(user.get('tries', 0)),
                     f"{user.get('frames_rx', 0)}/{user.get('frames_tx', 0)}", str(user.get('violations', 0)),
                     secs(user.get('next_poll_in_s'))))
    return rows


def event_rows(tr, slave, master, limit=50) -> list:
    """ events of slave and master, newest first: (age, side, kind, call, detail) """
    rows = []
    for side, snap in (('S', slave), ('M', master)):
        if not snap:
            continue
        now = snap.get('now')
        for event in snap.get('events') or ():
            try:
                when, kind, call, detail = event
            except (TypeError, ValueError):
                continue
            age = (now - when) if isinstance(now, (int, float)) and isinstance(when, (int, float)) else None
            rows.append((age, side, str(kind), str(call or ''), str(detail or '')))
    rows.sort(key=lambda r: (r[0] is None, r[0] if r[0] is not None else 0.0))
    return [(secs(age) if age is not None else '-', tr('dd_side_slave') if side == 'S' else tr('dd_side_master'),
             kind, call, detail) for age, side, kind, call, detail in rows[:limit]]


# ------------------------------------------------------------------------------------------------ MH list
def own_dama(snaps: list) -> dict:
    """ {port_id: (our active master or '', {calls of our master cycle})} from port_snapshots();
        built once per MH refresh, not per row """
    out = {}
    for port_id, _name, slave, master in snaps:
        our_master = norm_call((slave or {}).get('master'))
        users = {norm_call(u.get('call')) for u in (master or {}).get('users') or () if u.get('call')}
        if our_master or users:
            out[port_id] = (our_master, users)
    return out


def mh_dama_label(label: str, call: str, port_id, own: dict) -> str:
    """ MH column 'EAX/DAMA' (MHList.proto_label) plus what our own port knows:
        'DAMA-M●' our active master on this port, 'DAMA-S' a user of our master cycle (replaces 'DAMA-S?') """
    entry = (own or {}).get(port_id)
    if not entry:
        return label
    our_master, users = entry
    call = norm_call(call)
    parts = [p for p in str(label or '').split() if p]
    if our_master and call == our_master:
        parts = [p for p in parts if p not in ('DAMA-M', 'DAMA-S?')] + [MARK_OUR_MASTER]
    elif call in users:
        parts = [p for p in parts if p != 'DAMA-S?'] + [MARK_OUR_USER]
    return ' '.join(parts)
