"""
Tk-free display model of the receive quality per station (doc/protokolle/DW_EMPFANGSGUETE.md section 7), for the
MH list and the station view (DEV-GUI-2). Input is the frozen summary of the query 'ext.rx_quality' (a plain
dict, as RxAggregate.summary gives it); a missing or broken part gives '' / no row, never an error.
Labels are string table keys (cfg/string_tab_direwolf.py, prefix dw_rxq_). Stdlib only, Python >= 3.8.
"""
from typing import List, Mapping, Tuple

FEC_FX25 = 1                # = rx_quality.FEC_FX25
FEC_IL2P = 2                # = rx_quality.FEC_IL2P
FX25_HINT_MIN = 3           # FX.25 frames heard before the hint "station sends FX.25, own FX25TX is off"
IL2P_HINT_MIN = 3           # the same for IL2P and the own IL2PTX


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
