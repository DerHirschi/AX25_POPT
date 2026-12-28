"""
PRIO 162 S3 (sketch DEV-Direwolf/planung/SKIZZE_P162_GUETE_MH_STATISTIK.md section 2, KOORDINATION>GUI-253): the MH
column 'Signal' - cell text, visibility, sort and the row tooltip, Tk-free.

- Cell: the live cell of ext.rx_cells (RxCells.live, refreshed more often than the list) while PoPT hears the
  station, else the cell mh.list brings (rxq_cell, built by the core from the stored day values). A ttk.Treeview
  colours rows, not cells: a stored value older than 24 h (rxq_old) is shown in brackets instead of grey.
- Visibility: rx_quality_view.column_shown (a Dire Wolf port or a value; a filter on a port that is none hides it).
- Sort: rx_quality_view.sort_rows by rxq_sort (stage, level), empty cells last in both directions; the first click
  shows the strongest first, as the other columns show the most first.
- Tooltip: rx_quality_view.mh_tip_rows of mh.rxq (stored) and ext.rx_quality (live summary, admin; refused: the
  stored rows only), as 'label: value' lines.
Python >= 3.8.
"""
from collections.abc import Mapping

import core.ext_process.rx_quality_view as rqv     # pure display model of DEV-Direwolf (IMPORT_PURE)

WIDTH = 80                  # px (sketch 2.2: 60 -> 80)
COLUMN = 'mh_rxq'
SORT_FLAG = 'rxq'


def cell_text(ent, live=None) -> str:
    """ the cell of one MH row; live: RxCells.live(call, port) (a mh_cell dict) or None """
    if isinstance(live, Mapping) and live.get('text'):
        return str(live['text'])
    text = str(getattr(ent, 'rxq_cell', '') or '')
    return f'({text})' if text and getattr(ent, 'rxq_old', False) else text


def shown(port_cfgs, cells, live_any: bool = False, port_filter='') -> bool:
    """ the column is shown: a Dire Wolf port, a cell with a value (cells: the texts) or a live cell """
    return rqv.column_shown(port_cfgs if isinstance(port_cfgs, Mapping) else {},
                            bool(live_any) or any(cells), port_filter or None)


def sort_key(ent):
    srt = getattr(ent, 'rxq_sort', None)
    return tuple(srt) if isinstance(srt, (list, tuple)) and len(srt) == 2 else None


def sort_entries(ents, reverse: bool = False) -> list:
    """ MH entries by the cell: strongest first (reverse False, as the core's lists), empty always last """
    return rqv.sort_rows(ents, sort_key, reverse=not reverse)


def tip_text(tr, stored=None, summary=None, live_dec=None, now=None) -> str:
    """ the row tooltip: 'label: value' per line, '' without anything to say """
    rows = rqv.mh_tip_rows(summary=summary if isinstance(summary, Mapping) else None,
                           stored=stored if isinstance(stored, Mapping) else None, live_dec=live_dec, now=now)
    return '\n'.join(f'{tr(key)}: {value}' for key, value in rows)
