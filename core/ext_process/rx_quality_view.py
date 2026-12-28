"""
Tk-free display model of the receive quality per station (doc/protokolle/DW_EMPFANGSGUETE.md section 7), for the
MH list and the station view (DEV-GUI-2). Input is the frozen summary of the query 'ext.rx_quality' (a plain
dict, as RxAggregate.summary gives it); a missing or broken part gives '' / no row, never an error.
Labels are string table keys (cfg/string_tab_direwolf.py, prefix dw_rxq_). Stdlib only, Python >= 3.8.
"""
import time
from datetime import date, datetime
from typing import Iterable, List, Mapping, Optional, Tuple

FEC_FX25 = 1                # = rx_quality.FEC_FX25
FEC_IL2P = 2                # = rx_quality.FEC_IL2P
FX25_HINT_MIN = 3           # FX.25 frames heard before the hint "station sends FX.25, own FX25TX is off"
IL2P_HINT_MIN = 3           # the same for IL2P and the own IL2PTX
# PRIO 162 (spec 7.1): the MH column 'Signal' and the day values of the MH entry ('rxq', rx_quality.apply_rxq)
STAGES = ('\u2582', '\u2584', '\u2586')     # ▂ ▄ ▆: decoder share below 34 %, below 67 %, else
STAGE_BOUNDS = (34, 67)
STALE_S = 24 * 3600.0       # a stored value older than this: the cell is shown grey ('old')
DAYS_TIP = 7                # the tooltip names the median of the day values of the last 7 days


def _get(m, *keys):
    for k in keys:
        if not isinstance(m, Mapping):
            return None
        m = m.get(k)
    return m


def _num(v) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return ''
    return str(int(round(v)))


def text_cell(summary) -> str:
    """ MH cell: last level, ' FX' / ' IL2P' when the last frame came with it; '' without data """
    level = _num(_get(summary, 'last_level'))
    if not level:
        return ''
    return level + {FEC_FX25: ' FX', FEC_IL2P: ' IL2P'}.get(_get(summary, 'last_fec'), '')


def detail_rows(summary) -> List[Tuple[str, str]]:
    """ station view: [(label key, text)] - level median with range and n, FX.25 share with n """
    rows = []
    med = _num(_get(summary, 'rx_level', 'med'))
    if med:
        lo, hi = _num(_get(summary, 'rx_level', 'lo')), _num(_get(summary, 'rx_level', 'hi'))
        n = _num(_get(summary, 'rx_level', 'n'))
        rng = f' ({lo}–{hi})' if lo and hi else ''
        rows.append(('dw_rxq_level', f'{med}{rng}, n={n}' if n else f'{med}{rng}'))
    share = _get(summary, 'rx_fec', 'fx25_share')
    n_fec = _num(_get(summary, 'rx_fec', 'n'))
    if isinstance(share, (int, float)) and not isinstance(share, bool) and 0.0 <= share <= 1.0:
        rows.append(('dw_rxq_fx25', f'{int(round(share * 100))} %' + (f', n={n_fec}' if n_fec else '')))
    return rows


def fx25_hint(summary, own_fx25tx_on: bool) -> bool:
    """ show the hint 'station sends FX.25, own FX25TX of this port is off' (with a button to the setting; PoPT
        never switches it, decision 25.12.)? Only with at least FX25_HINT_MIN FX.25 frames in the kept samples """
    if own_fx25tx_on:
        return False
    share, n = _get(summary, 'rx_fec', 'fx25_share'), _get(summary, 'rx_fec', 'n')
    if not isinstance(share, (int, float)) or not isinstance(n, int) or isinstance(n, bool):
        return False
    return share * n >= FX25_HINT_MIN


def il2p_hint(summary, own_il2ptx_on: bool) -> bool:
    """ show the hint 'station sends IL2P, own IL2PTX of this port is off' (button to the setting, never switched
        by PoPT)? At least IL2P_HINT_MIN IL2P frames heard since PoPT started (not kept over a restart) """
    if own_il2ptx_on:
        return False
    n = _get(summary, 'rx_il2p', 'n')
    return isinstance(n, int) and not isinstance(n, bool) and n >= IL2P_HINT_MIN


# ------------------------------------------------------------------ PRIO 162: MH column, station view
def _int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)


def _day_ok(d) -> bool:
    return isinstance(d, (list, tuple)) and len(d) == 7 and all(_int(v) and v >= 0 for v in d)


def stage(dec) -> str:
    """ the stage mark of a decoder share in % (0..100); '' without one (a single decoder, no field) """
    if not _int(dec) or not 0 <= dec <= 100:
        return ''
    return STAGES[0] if dec < STAGE_BOUNDS[0] else STAGES[1] if dec < STAGE_BOUNDS[1] else STAGES[2]


def mh_cell(live=None, stored=None, now: Optional[float] = None) -> dict:
    """ the MH cell of a station: {'text', 'sort', 'old'}. live: the cell of ext.rx_cells ({last_level, last_fec,
        dec}) while PoPT hears it, stored: the 'rxq' of the MH entry (after a restart). text e.g. '▆ 52 FX', ''
        without a value (no dash); sort: None when empty (sort_rows puts it last), else (stage rank, level);
        old: from stored and older than STALE_S (shown grey) """
    src, level, fec, dec, old = None, None, None, None, False
    if isinstance(live, Mapping) and _int(live.get('last_level')):
        src, level, fec, dec = live, live.get('last_level'), live.get('last_fec'), live.get('dec')
    elif isinstance(stored, Mapping) and _int(stored.get('last')):
        src, level, fec, dec = stored, stored.get('last'), stored.get('fec'), stored.get('dec')
        ts = stored.get('ts')
        now = time.time() if now is None else now
        old = not isinstance(ts, (int, float)) or isinstance(ts, bool) or now - ts > STALE_S
    if src is None or not 0 <= level <= 999:
        return {'text': '', 'sort': None, 'old': False}
    mark = stage(dec)
    text = text_cell({'last_level': level, 'last_fec': fec})
    rank = STAGES.index(mark) + 1 if mark else 0
    return {'text': f'{mark} {text}' if mark else text, 'sort': (rank, level), 'old': old}


def sort_rows(rows: Iterable, key, reverse: bool = False) -> list:
    """ rows sorted by key(row) (a mh_cell 'sort'); rows with None always last, in either direction """
    rows = list(rows)
    full = [r for r in rows if key(r) is not None]
    empty = [r for r in rows if key(r) is None]
    return sorted(full, key=key, reverse=reverse) + empty


def is_dw_port(cfg) -> bool:
    """ a port whose receive lines come from a managed external program (parm_ext_instance) """
    return isinstance(cfg, Mapping) and bool(str(cfg.get('parm_ext_instance') or '').strip())


def column_shown(port_cfgs, any_value: bool, port_filter=None) -> bool:
    """ the MH column 'Signal': shown when a port is a Dire Wolf port or a row has a value; hidden while the list
        is filtered to a port that is no Dire Wolf port. port_filter: a port id, None / '' = every port """
    cfgs = port_cfgs if isinstance(port_cfgs, Mapping) else {}
    if port_filter not in (None, ''):
        cfg = cfgs.get(port_filter)
        if cfg is None and str(port_filter).isdigit():
            cfg = cfgs.get(int(port_filter), cfgs.get(str(port_filter)))
        return is_dw_port(cfg)
    return bool(any_value) or any(is_dw_port(c) for c in cfgs.values())


def day_series(stored, now: Optional[float] = None, days: int = 90) -> List[Tuple[int, int, int, int, int]]:
    """ (date ordinal, med, min, max, frames) of the stored day values, oldest first, the last `days` days """
    rows = stored.get('days') if isinstance(stored, Mapping) else None
    first = date.fromtimestamp(time.time() if now is None else now).toordinal() - max(1, int(days)) + 1
    return [tuple(d[:5]) for d in sorted((d for d in rows or () if _day_ok(d)), key=lambda d: d[0])
            if d[0] >= first and d[4] > 0]


def days_median(stored, now: Optional[float] = None, days: int = DAYS_TIP) -> Optional[Tuple[int, int, int]]:
    """ (median of the day medians, days, frames) over the last `days` days, None without a day """
    rows = day_series(stored, now, days)
    if not rows:
        return None
    meds = sorted(r[1] for r in rows)
    k = len(meds)
    med = meds[k // 2] if k % 2 else int(round((meds[k // 2 - 1] + meds[k // 2]) / 2.0))
    return med, k, sum(r[4] for r in rows)


def mh_tip_rows(summary=None, stored=None, live_dec=None, now: Optional[float] = None) -> List[Tuple[str, str]]:
    """ tooltip of an MH cell / rows of the station view: [(label key, text)] - detail_rows of the live summary,
        the decoder share, the median of the last DAYS_TIP days and the last reception """
    rows = detail_rows(summary) if summary else []
    dec = live_dec if _int(live_dec) else (stored.get('dec') if isinstance(stored, Mapping) else None)
    if _int(dec) and 0 <= dec <= 100:
        rows.append(('dw_rxq_dec', f'{dec} %'))
    week = days_median(stored, now)
    if week:
        rows.append(('dw_rxq_7d', f'{week[0]}, n={week[2]}'))
    ts = stored.get('ts') if isinstance(stored, Mapping) else None
    if isinstance(ts, (int, float)) and not isinstance(ts, bool) and ts > 0:
        rows.append(('dw_rxq_last', datetime.fromtimestamp(ts).strftime('%Y-%m-%d %H:%M')))
    return rows
