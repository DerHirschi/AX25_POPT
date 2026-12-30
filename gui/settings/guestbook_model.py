"""
Model of the dialog 'Guestbook entries' (gui/settings/guestbook_window.py, KOORDINATION>GUI-2-160): what it shows
of the answers of guestbook.entries and what it deletes. Tk-free, no core import (Python >= 3.8).

A text from another station is only shown: control characters out (again, besides the core), never formatted with
variables, never a link - the Treeview cell shows it as it is.
"""
import re

PAGE = 250                      # rows per guestbook.entries page (the core's PAGE_MAX)
PAGES_MAX = 4                   # 1000 entries: the most a guestbook keeps
TEXT_MAX = 140
_CTRL = re.compile(r'[\x00-\x1f\x7f-\x9f  ‪-‮⁦-⁩]')    # also line / bidi marks


def clean(text) -> str:
    """ one line, control and bidi characters out, runs of blanks to one """
    return ' '.join(_CTRL.sub(' ', str(text or '')).split())[:TEXT_MAX]


def when(ts) -> str:
    """ 'YYYY-MM-DD HH:MM:SS' -> 'YYYY-MM-DD HH:MM' (anything else as it came, cut) """
    text = clean(ts)
    return text[:16] if len(text) >= 16 and text[4:5] == '-' and text[13:14] == ':' else text[:19]


def page_rows(result) -> list:
    """ [(nr, when, call, text)] of one answer; a row that is not [int, str, str, str] is left out """
    out = []
    for row in (result or {}).get('rows') or ():
        try:
            nr, ts, call, text = row
            if type(nr) is not int or nr <= 0:
                continue
            out.append((nr, when(ts), clean(call)[:10], clean(text)))
        except (TypeError, ValueError):
            continue
    return out


def more(result, have: int) -> bool:
    """ another page to ask after this answer (have: rows so far, with this page) """
    result = result or {}
    rows = result.get('rows') or ()
    return bool(rows) and len(rows) >= PAGE and have < int(result.get('total') or 0) and have < PAGE * PAGES_MAX


def ids_of_call(rows, call: str) -> list:
    """ the numbers of all shown entries of this call, newest first """
    return [r[0] for r in rows if r[2] == call]
