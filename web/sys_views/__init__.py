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
- W2-3 row actions (PLAN_P100_W2W3_R83 W2-3): row_act(query, key, acts) names, for a view whose row is the target,
  which facade command a row offers and which of its columns become the arguments (RowAct.args: arg -> column,
  [column] for a list of one, '?column' optional, ('=', value) a fixed value). The page gets per row its key, its fingerprint
  (row_fp of the raw row) and the actions; the bridge reads the row again before the command (row_target): a row
  that is not there any more is refused, a changed one is 409. A redacted row (row_redacted) has no action.
- W2-5 logs and audit: alias(view_query, real_query, fixed args, cursor keys) - one facade query shown as several
  views (security.archive kind audit / events). The page may send only the cursor keys (the core's next page);
  the fixed args and 'since' are the bridge's. Every row of such a view goes through mask_row and every cell
  through mask_addresses (no address in plain, also where the facade answered plain) - W3-1 (user decision,
  KOORDINATION 30.12.): except for an admin on a TLS listener (render plain=True), as the GUI locally and the
  remote GUI with TLS show host names and addresses.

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


ROW_ACTS = {}       # query name -> (key columns, (RowAct, ...), fingerprint columns or None: the whole row)
RAW_ROWS = {}       # query name -> fnc(value, offset, whole) -> the raw rows (dicts) of the page, or all of them
FP_LEN = 16
KEY_MAX = 64        # characters of one key value of a row


class RowAct:
    __slots__ = ('id', 'label', 'command', 'args', 'when')

    def __init__(self, act_id, label, command, args, when=None):
        self.id, self.label, self.command, self.args, self.when = act_id, label, command, dict(args), when

    def args_of(self, row) -> dict:
        out = {}
        for arg, col in self.args.items():
            if isinstance(col, tuple) and col[:1] == ('=',):
                out[arg] = col[1]
            elif isinstance(col, list):
                out[arg] = [row.get(col[0])]
            elif col.startswith('?'):      # optional: left out when the row has no value
                if row.get(col[1:]) is not None:
                    out[arg] = row.get(col[1:])
            else:
                out[arg] = row.get(col)
        return out

    def fits(self, row) -> bool:
        try:
            return self.when is None or self.when(row) is True
        except Exception:       # noqa: BLE001 - a row the rule cannot read gets no action
            return False


def row_act(query, key, acts, fp_cols=None):
    """ fp_cols: the columns the fingerprint covers (what makes the row this target: a counter or a timestamp
    that ticks would else give a 409 on every busy row); None: the whole row """
    if query in ROW_ACTS:
        raise ValueError(f'{query}: second row actions')
    if query not in RAW_ROWS:
        raise ValueError(f'{query}: row actions need a rows_view')
    fp_cols = None if fp_cols is None else tuple(sorted(set(fp_cols) | set(key)))
    ROW_ACTS[query] = (tuple(key), tuple(acts), fp_cols)


def row_fp(row, cols=None) -> str:
    """ the fingerprint of a raw row (or of its columns cols): any change of one of those values changes it;
    a row that cannot be written as JSON: '' (no action, fail closed) """
    import hashlib
    if cols is not None and isinstance(row, dict):
        row = {c: row.get(c) for c in cols}
    try:
        text = json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(',', ':'), default=str)
    except (TypeError, ValueError):
        return ''
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:FP_LEN]


def _key_value_ok(value) -> bool:
    return type(value) in (str, int) and len(str(value)) <= KEY_MAX


def _has_mark(value) -> bool:
    if isinstance(value, str):
        return value == REDACTED or '***' in value
    if isinstance(value, dict):
        return any(_has_mark(v) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(_has_mark(v) for v in value)
    return False


def row_redacted(row) -> bool:
    """ a row the facade redacted anywhere (viewer/operator '*', '***'): never a target """
    return not isinstance(row, dict) or _has_mark(row)


def row_key(row, key):
    """ {column: value} of the key columns, None if one is no plain value (then no action) """
    out = {}
    for col in key:
        value = row.get(col)
        if not _key_value_ok(value):
            return None
        out[col] = value
    return out


def row_acts(query, value, offset, allowed) -> dict:
    """ {'acts': [{id, label, command}], 'row_acts': [{key, fp, acts} | None per row of the page]} for the
    commands in allowed (the ones this login may try); {} without row actions """
    spec = ROW_ACTS.get(query)
    if spec is None:
        return {}
    key, acts, fp_cols = spec
    acts = [a for a in acts if a.command in allowed]
    if not acts:
        return {}
    out = []
    for row in RAW_ROWS[query](value, offset, False):
        ident = row_key(row, key) if not row_redacted(row) else None
        fp = row_fp(row, fp_cols) if ident is not None else ''
        ids = [a.id for a in acts if a.fits(row)] if fp else []
        out.append({'key': ident, 'fp': fp, 'acts': ids} if ids else None)
    return {'acts': [{'id': a.id, 'label': a.label, 'command': a.command} for a in acts], 'row_acts': out}


def row_target(query, value, offset, act_id, key, fp):
    """ (RowAct, args, None) or (None, None, (status, why)): the row with this key in the answer read now """
    spec = ROW_ACTS.get(query)
    act = None if spec is None else next((a for a in spec[1] if a.id == act_id), None)
    if act is None:
        return None, None, (404, 'act')
    cols, fp_cols = spec[0], spec[2]
    if not isinstance(key, dict) or set(key) != set(cols) or not all(_key_value_ok(v) for v in key.values()):
        return None, None, (400, 'key')     # W2-3 review: a key value of the page as strict as the row's
    try:
        rows = RAW_ROWS[query](value, offset, True)
    except Exception:       # noqa: BLE001 - an answer that cannot be read: no target
        rows = []
    found = [r for r in rows if isinstance(r, dict) and row_key(r, cols) == key]
    if len(found) != 1 or row_redacted(found[0]) or not act.fits(found[0]):
        return None, None, (403, 'target')
    now = row_fp(found[0], fp_cols)
    if not now or now != fp:
        return None, None, (409, 'changed')
    return act, act.args_of(found[0]), None


ALIASES = {}        # view query name -> (real query, fixed args, cursor keys)


def alias(name, real, args, cursor=()):
    if name in ALIASES:
        raise ValueError(f'{name}: second alias')
    ALIASES[name] = (real, dict(args), tuple(cursor))


def real_query(name: str) -> str:
    return ALIASES[name][0] if name in ALIASES else name


def mask_addresses(text: str) -> str:
    """ every IPv4 / IPv6 address and host name of a text as the security system's token ('***#...');
    any error: '***' (fail closed) """
    try:
        from core.security.net_mask import mask_text
        out = mask_text(text)
        return out if isinstance(out, str) else '***'
    except Exception:       # noqa: BLE001 - fail closed: nothing of the text
        return '***'


def mask_row(row):
    """ a row of an archive view through the security system's mask (addresses, and host names under its address
    keys such as peer, src, target); any error: None (the row is shown as '***') """
    try:
        from core.security.net_mask import mask
        out = mask(row)
        return out if isinstance(out, dict) else None
    except Exception:       # noqa: BLE001 - fail closed
        return None


def fmt(name):
    def put(fnc):
        if name in FORMATS:
            raise ValueError(f'{name}: second view format')
        FORMATS[name] = fnc
        return fnc
    return put


def render(name, value, offset: int = 0, plain: bool = False):
    """ plain (W3-1): an admin on a TLS listener - a view that masks itself (plain_ok) shows the facade's values as
    they came (the facade's own masks stay: its gate decides); every other view ignores it """
    fnc = FORMATS.get(name)
    if fnc is None:
        return None
    try:
        if plain is True and getattr(fnc, 'plain_ok', False):
            return fnc(value, offset, plain=True)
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
            for v in VIEWS if v.queries and all(real_query(q) in names for q in v.queries)]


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

    def raw(value, offset=0, whole=False):
        """ W2-3: the raw rows as the table shows them (whole: every row of the answer, not only the page) """
        rows = pick(value, path)
        if key is not None:
            rows = keyed(rows, key)
        rows = rows_of(rows)
        if not paged and not whole:
            try:
                first = max(int(offset), 0)
            except (TypeError, ValueError):
                first = 0
            rows = rows[first:first + PAGE_ROWS]
        elif paged:
            rows = rows[:PAGE_ROWS]
        return [conv(r) if conv is not None else r for r in rows]
    RAW_ROWS[name] = raw
    return fnc


from web.sys_views import base, areas  # noqa: E402,F401 - the views of the areas register themselves
