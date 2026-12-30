"""KOORDINATION>GUI-315 (user, v.100): the QSO colours of the own stations for every role of the remote GUI.

The QSO window colours a connection's lines by the station it runs on (tags TX-<call> / RX-<call>, stat_cfgs
stat_parm_qso_col_*). cfg.get is admin only (core/ui_port/cfg_port.py): an operator's or viewer's remote GUI never
had stat_cfgs, so it built no station tag and all lines came in the tag NOCALL (white). The core answers the three
colours of every station to every role with the query QUERY (DEV-Core, Security); the window takes them where the
config mirror has no station, and the mirror's stat_cfgs as before once they are there (admin, local).

Tk-free: stations(mirror_cfgs, ask) -> {call: (tx, rx, bg)}.
"""
import re

from cfg.constant import DEF_STAT_QSO_TX_COL, DEF_STAT_QSO_RX_COL, DEF_STAT_QSO_BG_COL

QUERY = 'stat.qso_colors'
ASK_AGAIN_S = 30.0          # an unknown own call asks the core again at most this often (a station added later)
_COLOUR = re.compile(r'#[0-9A-Fa-f]{3}([0-9A-Fa-f]{3})?|[A-Za-z][A-Za-z0-9 ]{0,31}')
_CALL = re.compile(r'[A-Za-z0-9]{1,6}(-[0-9]{1,2})?')


def colour(value, default: str) -> str:
    """ a colour Tk takes (#rgb, #rrggbb or a colour name), else the default: nothing else goes to tag_config """
    text = str(value) if isinstance(value, str) else ''
    return text if _COLOUR.fullmatch(text) else default


def from_cfgs(stat_cfgs) -> dict:
    """ {call: (tx, rx, bg)} from the stations of the config (the mirror's get_stat_CFGs) """
    out = {}
    for call, cfg in (stat_cfgs or {}).items():
        cfg = cfg if isinstance(cfg, dict) else {}
        out[str(call)] = (cfg.get('stat_parm_qso_col_text_tx', DEF_STAT_QSO_TX_COL),
                          cfg.get('stat_parm_qso_col_text_rx', DEF_STAT_QSO_RX_COL),
                          cfg.get('stat_parm_qso_col_bg', DEF_STAT_QSO_BG_COL))
    return out


def from_answer(answer) -> dict:
    """ {call: (tx, rx, bg)} from the answer of QUERY ({call: {tx, rx, bg}}); a call or colour of another form is
    left out or set to the default """
    out = {}
    if not isinstance(answer, dict):
        return out
    for call, row in answer.items():
        if not isinstance(call, str) or not _CALL.fullmatch(call) or not isinstance(row, dict):
            continue
        out[call] = (colour(row.get('tx'), DEF_STAT_QSO_TX_COL), colour(row.get('rx'), DEF_STAT_QSO_RX_COL),
                     colour(row.get('bg'), DEF_STAT_QSO_BG_COL))
    return out


def stations(stat_cfgs, ask) -> dict:
    """ the colours of the own stations: from the config where it has stations, else from ask() (QUERY's answer,
    None without one) """
    if stat_cfgs:
        return from_cfgs(stat_cfgs)
    return from_answer(ask())
