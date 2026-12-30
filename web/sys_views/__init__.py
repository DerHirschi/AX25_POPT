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
- A query that pages itself (PAGED: mh.list, mh.paths) gets offset and limit from the bridge; its answer is the
  page, with its own total.
- Never a view of a query whose read changes something (aprs.tracer_rows takes the alarm marks, monitor switches
  the stream on): a view only reads (test).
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


def table(value, cols, offset: int = 0, total=None, conv=None, nxt=-1) -> dict:
    """ cols: ((key, title, kind), ...); a row that is no dict gives one cell per column with '?'. total given:
    value is already the page from offset (a query that pages itself). conv(row) -> row: applied to the rows of
    the page only (P147: a big table is not converted as a whole). nxt: the 'next' of a query that pages itself
    (TW-P147-1: a page cut by bytes is shorter than its limit; None: the last page); page: the rows a page has at
    most - the page goes back by it, not by the length of a cut page """
    rows = rows_of(value)

    def one(row):
        return _row_cells(conv(row) if conv is not None else row, cols)
    try:
        offset = max(int(offset), 0)
    except (TypeError, ValueError):
        offset = 0
    if total is not None:
        page = rows[:PAGE_ROWS]
        total = total if type(total) is int and total >= offset + len(page) else offset + len(page)
        more = offset + len(page) < total if nxt == -1 else (type(nxt) is int and nxt > offset)
        return {'cols': [title for _key, title, _kind in cols], 'rows': [one(row) for row in page],
                'total': total, 'offset': offset, 'more': more, 'page': PAGE_ROWS}
    page = rows[offset:offset + PAGE_ROWS]
    out = [one(row) for row in page]
    return {'cols': [title for _key, title, _kind in cols], 'rows': out, 'total': len(rows), 'offset': offset,
            'more': offset + len(page) < len(rows), 'page': PAGE_ROWS}


def _row_cells(row, cols) -> list:
    if isinstance(row, dict):
        return [cell(row.get(key), kind) for key, _title, kind in cols]
    return ['?' if i == 0 else '' for i in range(len(cols))]


def pick(value, path):
    """ value[path[0]][path[1]]...; None where a step is no dict """
    for key in path:
        value = value.get(key) if isinstance(value, dict) else None
    return value


def listed(rows, keys):
    """ rows given as lists (bbs.fwd_queue, net.live_edges, userdb.overview) as dicts by keys """
    return [as_dict(row, keys) for row in rows_of(rows)]


def as_dict(row, keys):
    return dict(zip(keys, row)) if isinstance(row, (list, tuple)) else row


def keyed(value, key):
    """ {k: {..}} as rows with the key under key (bbs.partner_states, web.status); rows that are no dict: {} """
    if not isinstance(value, dict):
        return []
    try:
        keys = sorted(value)
    except TypeError:
        keys = list(value)
    return [dict(value[k], **{key: k}) if isinstance(value[k], dict) else {key: k} for k in keys]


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
PAGED = {}          # query name -> True: the bridge passes offset and limit (PAGE_ROWS) as its arguments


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


def render_with(fnc, value, offset: int = 0):
    """ render() with a view function that has no name (W2-2: the result of a command) """
    try:
        return fnc(value, offset)
    except Exception:       # noqa: BLE001 - never an error to the page
        return {'cols': ['Fehler'], 'rows': [['Ansicht nicht lesbar']], 'total': 0, 'offset': 0, 'more': False}


def views_for(role: str, names) -> list:
    names = set(names or ())
    return [{'name': v.name, 'title': v.title, 'group': v.group, 'queries': list(v.queries)}
            for v in VIEWS if v.queries and all(q in names for q in v.queries)]


def add(name, title, group, queries):
    VIEWS.append(View(name, title, group, queries))


def rows_view(name, cols, path=(), keys=None, key=None, paged=False):
    """ the usual view: the rows at path of the answer (as dicts: keys for list rows, key for a dict of rows),
    cols ((key, title, kind), ...); paged: the query pages itself (offset/limit, its total at path[:-1] 'total') """
    conv = (lambda row: as_dict(row, keys)) if keys is not None else None

    def fnc(value, offset=0):
        rows = pick(value, path)
        if key is not None:
            rows = keyed(rows, key)
        if paged:
            head = pick(value, path[:-1]) if path else value
            head = head if isinstance(head, dict) else {}
            got = head.get('offset', offset)
            return table(rows, cols, got if type(got) is int else offset, head.get('total'), conv,
                         head.get('next', -1))
        return table(rows, cols, offset, conv=conv)
    fmt(name)(fnc)
    if paged:
        PAGED[name] = True
    return fnc


from web.sys_views import base, areas  # noqa: E402,F401 - the views of the areas register themselves
