"""
Pure parts of the window 'Automatic changes ...' (guiBBS_AutoChanges, bbs_netx.md 3.6.2): the rows of
bbs.netx_state 'auto_changes' checked and shown, and the answer text of bbs.route_auto_undo. No Tk.
"""
import time

COLUMNS = ('time', 'target', 'partner', 'state')
WIDTHS = (130, 90, 90, 150)
OPEN = ('active', 'kept')
STATES = ('active', 'kept', 'undone', 'by_hand')
ERRORS = ('unknown', 'not_open', 'by_hand', 'failed')


def changes_of(state) -> list:
    """ the valid rows of the answer, newest first as the BBS sends them; anything else is left out """
    rows = (state or {}).get('auto_changes') if isinstance(state, dict) else None
    out = []
    for r in rows if isinstance(rows, list) else ():
        if not isinstance(r, dict) or isinstance(r.get('id'), bool) or not isinstance(r.get('id'), int):
            continue
        if r.get('state') not in STATES:
            continue
        out.append({'id': r['id'], 'ts': r.get('ts') if isinstance(r.get('ts'), (int, float)) else None,
                    'target': str(r.get('target') or '')[:10], 'partner': str(r.get('partner') or '')[:10],
                    'state': r['state'], 'reason': str(r.get('reason') or '')[:20]})
    return out


def state_text(row: dict, tr) -> str:
    text = tr(f"bbs_ac_st_{row['state']}")
    if row['state'] == 'undone' and row.get('reason') in ('stuck', 'worse', 'switch_off'):
        text += f" ({tr('bbs_ac_why_' + row['reason'])})"
    return text


def row_values(row: dict, tr) -> tuple:
    ts = row.get('ts')
    when = time.strftime('%Y-%m-%d %H:%M', time.localtime(ts)) if ts else '-'
    return when, row['target'], row['partner'], state_text(row, tr)


def undo_text(res, tr) -> str:
    """ ('ok', {ok, state, error}) | ('err', text) -> the line under the list """
    if not res or res[0] != 'ok' or not isinstance(res[1], dict):
        return tr('bbs_ac_err_failed')
    if res[1].get('ok'):
        return tr('bbs_ac_undone')
    err = res[1].get('error')
    return tr(f'bbs_ac_err_{err}') if err in ERRORS else tr('bbs_ac_err_failed')
