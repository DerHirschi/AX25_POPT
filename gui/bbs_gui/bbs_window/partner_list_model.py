"""
PRIO 120 rest 1b (sketch SKIZZE_PRIO120_BBS_FENSTER.md, Betrieb > Partner: "die Combobox wird zur Liste"): the rows
of the partner list left in the forward panel's Partner tab, Tk-free. The partners and their ports come from
bbs.fwd_q_state ({call: port}), the state of each from the snapshot bbs.state (as the overview: state, Q PN/BL,
errors). A partner the snapshot does not name yet shows '-' - never left out.
"""
from collections.abc import Mapping

import bbs.bbs_status_const as bs           # constants only (S2, R62)
from gui.routing.status_model import STATE_SYMBOL   # tk-free (test_gui_tkfree_models)

# 1280x720 with +10 % fonts: beside the list the partner's counters, values and views must fit - so the list keeps
# call, port, state, Q and errors; next / last run stand in the overview and in the state word's line
COLS = (('call', 'bbs_p_col_call', 75), ('port', 'bbs_p_col_port', 35), ('state', 'bbs_p_col_state', 85),
        ('q', 'pl120_c_q', 55), ('err', 'pl120_c_err', 40))
# overview state -> (symbol key, colour tag) as bbs_status_view.STATE_LOOK - the word is always there
STATE_LOOK = {bs.ST_IDLE: ('off', 'off'), bs.ST_WAIT: ('off', 'off'), bs.ST_OFF: ('off', 'off'),
              bs.ST_CONN: ('wait', 'wait'), bs.ST_NEGO: ('wait', 'wait'), bs.ST_SEND: ('up', 'up'),
              bs.ST_RECV: ('up', 'up'), bs.ST_DONE: ('up', 'up'), bs.ST_ERROR: ('down', 'down'),
              bs.ST_BLOCKED: ('down', 'down')}


def _port_key(port):
    return str(type(port)), port


def rows(fwd_state, snap, tr) -> list:
    """ [(iid call, values, tags)] sorted by port, call; fwd_state: bbs.fwd_q_state, snap: bbs.state """
    parts = fwd_state.get('partners') if isinstance(fwd_state, Mapping) else None
    parts = parts if isinstance(parts, Mapping) else {}
    info = {}
    for p in (snap.get('partners') or ()) if isinstance(snap, Mapping) else ():
        if isinstance(p, Mapping) and p.get('call'):
            info[str(p['call']).upper()] = p
    out = []
    for call, port in sorted(parts.items(), key=lambda cp: (_port_key(cp[1]), str(cp[0]))):
        call = str(call).upper()
        p = info.get(call)
        if p is None:
            out.append((call, (call, str(port), '-', '-', '-'), ()))
            continue
        st = str(p.get('state') or '')
        sym, tag = STATE_LOOK.get(st, ('off', 'off'))
        word = tr('bbs_st_' + st) if st in STATE_LOOK else st or '-'
        if p.get('progress'):
            word += f" {p['progress']}"
        err = str(p.get('errors') or 0) if p.get('errors') else ''
        out.append((call, (call, str(port), f"{STATE_SYMBOL[sym]} {word}", f"{p.get('q_pn', 0)}/{p.get('q_bl', 0)}",
                           err), (tag,) if tag != 'off' else ()))
    return out
