"""
PRIO 127 a F1/F6/F7 (doc/protokolle/bbs_netx.md 3.1): rows of the FWDNEG window from bbs.fwdneg_status, no Tk.

- status_rows(status, tr, now) -> one row per call and side: a running negotiation (state, seconds in it) wins over
  the last result of that call and side ('done', 'NO <reason>', 'timeout', 'foreign', 'no connection' - protocol
  words, not translated). Wrong accesses today (auth_tries) are added to the call's B rows.
- transcript_lines(status, call, side) -> the masked lines of the newest run of that call and side (F6), [] if none.
Everything from the facade is data from the network: only str() of it is shown, never evaluated.
"""
import time
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

ROWS_MAX = 60                   # 50 results + a few running ones; the list scrolls, the window does not
LINES_MAX = 48                  # bbs_fwdneg.TRANSCRIPT_LINES


def _text(value, limit: int = 80) -> str:
    return ' '.join(str(value if value is not None else '').split())[:limit]


def _call(value) -> str:
    return _text(value, 12).upper()


def _side(value) -> str:
    side = _text(value, 1).upper()
    return side if side in ('A', 'B') else '?'


def _when(stamp) -> str:
    try:
        return date_fmt.strftime('%d.%m. %H:%M', time.localtime(float(stamp)))
    except (TypeError, ValueError, OverflowError, OSError):
        return ''


def _int(value) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0


def status_rows(status, tr, now: float = None) -> list:
    """ [{iid, call, side, state, time, running}] newest first, running ones on top """
    status = status if isinstance(status, dict) else {}
    tries = status.get('auth_tries') if isinstance(status.get('auth_tries'), dict) else {}
    rows, seen = [], set()
    for run in status.get('running') or ():
        if not isinstance(run, dict):
            continue
        call, side = _call(run.get('call')), _side(run.get('side'))
        iid = f'{call}/{side}'
        if not call or iid in seen:
            continue
        seen.add(iid)
        rows.append(dict(iid=iid, call=call, side=side, running=True, time='',
                         state=tr('bbs_fwdneg_running').format(_text(run.get('state'), 20), _int(run.get('seconds')))))
    for res in status.get('results') or ():
        if not isinstance(res, dict):
            continue
        call, side = _call(res.get('call')), _side(res.get('side'))
        iid = f'{call}/{side}'
        if not call or iid in seen:
            continue
        seen.add(iid)
        state = _text(res.get('result'), 40)
        if side == 'B' and _int(tries.get(call)):
            state = f"{state} · {tr('bbs_fwdneg_tries').format(_int(tries.get(call)))}"
        rows.append(dict(iid=iid, call=call, side=side, running=False, state=state, time=_when(res.get('time'))))
    return rows[:ROWS_MAX]


def status_mark(status) -> tuple:
    """ R83-1 C15 (user 02.01.): what of bbs.fwdneg_status can bring a new draft - the runs (call, side, state)
        and results (call, side, result, time); not the seconds of a run, they change every tick """
    status = status if isinstance(status, dict) else {}
    runs = tuple(sorted((str(r.get('call', '')), str(r.get('side', '')), str(r.get('state', '')))
                        for r in status.get('running') or () if isinstance(r, dict)))
    results = tuple(sorted((str(r.get('call', '')), str(r.get('side', '')), str(r.get('result', '')),
                            str(r.get('time', ''))) for r in status.get('results') or () if isinstance(r, dict)))
    return runs, results


def transcript_lines(status, call: str, side: str) -> list:
    status = status if isinstance(status, dict) else {}
    for run in status.get('transcripts') or ():         # newest first
        if isinstance(run, dict) and _call(run.get('call')) == call and _side(run.get('side')) == side:
            return [_text(line, 200) for line in list(run.get('lines') or ())[-LINES_MAX:]]
    return []
