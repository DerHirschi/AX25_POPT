"""
System-Web W1 (PRIO 100, berichte/SKIZZE_SYSWEB_P100.md §3, §4): views - what the page shows of a facade answer.

    views_for(role, names) -> [{'name', 'title', 'group', 'queries'}]   the pages this login can open
    render(name, value, offset=0) -> {'cols', 'rows', 'total', 'offset', 'more'} | None (no view for name)

- A view turns the plain data of one query into rows of text: the page (sys.js) only puts text into cells
  (textContent), it never formats data itself. So a redacted value of viewer/operator ('*', a string where a
  number was), a missing field or a wrong type gives a cell, never an error (P137: the remote GUI's models broke
  on '*'). The guard test runs every view with a redacted and a scrambled answer.
- Pages (P131, KOORDINATION: only pages and reloading): at most PAGE_ROWS rows from offset; 'more' says whether
  more follow. The facade's answer itself is bounded by the core (RESULT_MAX_BYTES); a table that can grow over
  that needs a paged query of its owner.
- A view needs all its queries in the login's list (GuiApi login 'queries': names_for('net', role)); else it is
  not offered. The facade decides each query again anyway.
- Texts are German like the rest of System-Web (web/static/sys).

Tk-free, standard library only (Python >= 3.8).
"""
import json
import time

PAGE_ROWS = 200
CELL_MAX = 200
REDACTED = '*'


def cell(value, kind: str = 'text') -> str:
    """ one table cell as text; never raises """
    try:
        if value is None:
            return ''
        if isinstance(value, str):
            text = value
        elif kind == 'bool':
            text = 'ja' if value is True else ('nein' if value is False else str(value))
        elif kind == 'time' and isinstance(value, (int, float)) and not isinstance(value, bool):
            text = time.strftime('%d.%m. %H:%M', time.localtime(float(value))) if value > 0 else ''
        elif isinstance(value, bool):
            text = 'ja' if value else 'nein'
        elif isinstance(value, (int, float)):
            text = str(value)
        elif isinstance(value, (list, tuple)):
            text = ', '.join(cell(v) for v in value)
        else:
            text = json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)
    except Exception:       # noqa: BLE001 - a cell never stops the page
        text = '?'
    text = ''.join(ch if ch.isprintable() else ' ' for ch in text)
    return text if len(text) <= CELL_MAX else text[:CELL_MAX - 1] + '…'


def rows_of(value) -> list:
    """ the rows of an answer: a list as it is, a dict of rows by its keys in order; anything else: no rows """
    if isinstance(value, list):
        return value
    if isinstance(value, dict):
        try:
            keys = sorted(value)
        except TypeError:
            keys = list(value)
        return [value[k] for k in keys]
    return []


def table(value, cols, offset: int = 0) -> dict:
    """ cols: ((key, title, kind), ...); a row that is no dict gives one cell per column with '?' """
    rows = rows_of(value)
    try:
        offset = max(int(offset), 0)
    except (TypeError, ValueError):
        offset = 0
    page = rows[offset:offset + PAGE_ROWS]
    out = []
    for row in page:
        if isinstance(row, dict):
            out.append([cell(row.get(key), kind) for key, _title, kind in cols])
        else:
            out.append(['?' if i == 0 else '' for i in range(len(cols))])
    return {'cols': [title for _key, title, _kind in cols], 'rows': out, 'total': len(rows), 'offset': offset,
            'more': offset + len(page) < len(rows)}


def pairs(value, fields) -> dict:
    """ one dict as a two-column table (field, value); fields: ((key, title, kind), ...) """
    value = value if isinstance(value, dict) else {}
    rows = [[title, cell(value.get(key), kind)] for key, title, kind in fields]
    return {'cols': ['Feld', 'Wert'], 'rows': rows, 'total': len(rows), 'offset': 0, 'more': False}


class View:
    __slots__ = ('name', 'title', 'group', 'queries')

    def __init__(self, name, title, group, queries):
        self.name, self.title, self.group, self.queries = name, title, group, tuple(queries)


FORMATS = {}        # query name -> fnc(value, offset) -> table
VIEWS = []          # in the order of the navigation


def fmt(name):
    def put(fnc):
        if name in FORMATS:
            raise ValueError(f'{name}: second view format')
        FORMATS[name] = fnc
        return fnc
    return put


def render(name, value, offset: int = 0):
    fnc = FORMATS.get(name)
    if fnc is None:
        return None
    try:
        return fnc(value, offset)
    except Exception:       # noqa: BLE001 - the guard test keeps this empty; never an error to the page
        return {'cols': ['Fehler'], 'rows': [['Ansicht nicht lesbar']], 'total': 0, 'offset': 0, 'more': False}


def views_for(role: str, names) -> list:
    names = set(names or ())
    return [{'name': v.name, 'title': v.title, 'group': v.group, 'queries': list(v.queries)}
            for v in VIEWS if v.queries and all(q in names for q in v.queries)]


def add(name, title, group, queries):
    VIEWS.append(View(name, title, group, queries))


from web.sys_views import base  # noqa: E402,F401 - the views of the areas register themselves
