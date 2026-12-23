"""
Mail search for the message center (PRIO 86, KOORDINATION>DB-35): subject, from, to and optionally the text of
the BBS mails, on SQLite and MySQL.

A part-of-the-word search cannot use a B-tree index, so every call reads a bounded window instead of the whole
table: at most `scan` rows, newest first by ID (keyset, before_id), through the existing indexes
(pms_in_msg: idx_pmsin_typ_id / idx_pmsin_typ_to; pms_out_msg: the primary key). The window is the only SQL
statement of a call and holds the shared DB lock for one short read; the matching runs afterwards in Python, the
same on both backends (case-insensitive with casefold, umlauts included, wildcards are plain text). The flag filters
run in Python as well, so a table full of deleted mails cannot stretch the window. No new index is needed.

A call returns at most `limit` hits and a cursor: the caller asks again with before_id=result['next_before'] until
result['done']. A search over a big table thus is several short calls (from a worker, never the Tk thread), not one
long one. Mail text: only the first TEXT_MAX_BYTES of each mail are read and searched.

The meaning of folders, flags and types stays with the callers (DEV-BBS facade, DEV-GUI): they pass the values.
Errors: None when the DB is off.
"""

from sql_db.db_bbs_mark import mark_exists_sql

SEARCH_DEFAULT_LIMIT = 50
SEARCH_MAX_LIMIT = 200
SCAN_DEFAULT = 1000             # rows per call without the mail text
SCAN_TEXT_DEFAULT = 200         # rows per call with the mail text
SCAN_MAX = 5000
TEXT_MAX_BYTES = 65536          # searched part of each mail text
FIELDS = ('subject', 'from', 'to', 'text')
DEFAULT_FIELDS = ('subject', 'from', 'to')

# Columns of the hits. In: the columns of bbs_web_in_page plus flag and typ; out: like the SV list plus BID, flag.
IN_COLS = ('MSGID', 'BID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'rx_time',
           'new', 'flag', 'typ')
OUT_COLS = ('MID', 'BID', 'from_call', 'from_bbs', 'to_call', 'to_bbs', 'subject', 'size', 'time', 'tx_time',
            'type', 'flag')
_IN_IDX = {c: i for i, c in enumerate(IN_COLS)}
_OUT_IDX = {c: i for i, c in enumerate(OUT_COLS)}


def _text(value) -> str:
    """ DB value as text: bytes as UTF-8, else Latin-1 (never fails); None as ''. """
    if value is None:
        return ''
    if isinstance(value, (bytes, bytearray, memoryview)):
        raw = bytes(value)
        try:
            return raw.decode('utf-8')
        except UnicodeDecodeError:
            return raw.decode('latin-1')
    return str(value)


def search_terms(text) -> list:
    """ The words of the search text, casefolded; every word must hit (in any of the fields). """
    return [w.casefold() for w in _text(text).split()]


def _int(value, default, low, high) -> int:
    try:
        return max(low, min(high, int(value)))
    except (TypeError, ValueError):
        return default


def _fields(fields) -> tuple:
    """ The chosen fields in a fixed order; unknown names are ignored, nothing left means the default fields. """
    chosen = tuple(f for f in FIELDS if f in tuple(fields or ()))
    return chosen or DEFAULT_FIELDS


def _haystack(row, idx, fields, text) -> str:
    parts = []
    if 'subject' in fields:
        parts.append(_text(row[idx['subject']]))
    if 'from' in fields:
        parts.append(_text(row[idx['from_call']]) + '@' + _text(row[idx['from_bbs']]))
    if 'to' in fields:
        parts.append(_text(row[idx['to_call']]) + '@' + _text(row[idx['to_bbs']]))
    if text is not None:
        parts.append(_text(text))
    # NUL between the fields: a word never hits across two of them
    return '\0'.join(parts).casefold()


def _flag_ok(flag, include_flags, exclude_flags) -> bool:
    flag = _text(flag)
    if include_flags is not None and flag not in include_flags:
        return False
    return flag not in exclude_flags


class BbsSearchDBMixin:
    """ Mixed into SQL_Database (DBBase: _send_query_bin, MYSQL). """

    def _search_window(self, table, id_col, cols, where, args, before_id, scan, with_text, extra=()):
        """ extra: (SQL expression, value) selected after cols, e.g. a mark test; then the cut mail text. """
        where = list(where)
        sel_args = [value for _sql, value in extra]
        args = list(args)
        if before_id is not None:
            where.append(f"{id_col} < %s")
            args.append(int(before_id))
        select = ', '.join(list(cols) + [sql for sql, _value in extra])
        if with_text:
            select += ", SUBSTR(msg, 1, %s)"
            sel_args.append(TEXT_MAX_BYTES)
        args = sel_args + args
        args.append(scan)
        query = f"SELECT {select} FROM {table}"
        if where:
            query += " WHERE " + ' AND '.join(where)
        query += f" ORDER BY {id_col} DESC LIMIT %s;"
        return self._send_query_bin(query, tuple(args))

    def _search(self, table, id_col, cols, idx, where, args, text, fields, include_flags, exclude_flags, before_id,
                limit, scan, row_ok=None, extra=()):
        fields = _fields(fields)
        with_text = 'text' in fields
        limit = _int(limit, SEARCH_DEFAULT_LIMIT, 1, SEARCH_MAX_LIMIT)
        scan = _int(scan, SCAN_TEXT_DEFAULT if with_text else SCAN_DEFAULT, 1, SCAN_MAX)
        scan = max(scan, limit)
        include = None if include_flags is None else {_text(f) for f in include_flags}
        exclude = {_text(f) for f in exclude_flags or ()}
        terms = search_terms(text)
        window = self._search_window(table, id_col, cols, where, args, before_id, scan, with_text, extra)
        if window is None:
            return None
        hits, next_before = [], None
        for row in window:
            next_before = int(row[0])
            if not _flag_ok(row[idx['flag']], include, exclude) or (row_ok and not row_ok(row)):
                continue
            hay = _haystack(row, idx, fields, row[len(cols) + len(extra)] if with_text else None)
            if all(t in hay for t in terms):
                hits.append(tuple(row[:len(cols)]))
                if len(hits) >= limit:
                    break
        done = len(window) < scan and len(hits) < limit
        return {'rows': hits, 'next_before': None if done else next_before, 'done': done,
                'scanned': len(window)}

    def bbs_search_in(self, text, typ=None, to_call=None, fields=DEFAULT_FIELDS, include_flags=None,
                      exclude_flags=('DL',), before_id=None, limit=SEARCH_DEFAULT_LIMIT, scan=None, marked=None,
                      unmarked=None):
        """
        Search received mails (pms_in_msg), newest first by MSGID.
        text: words, each must be part of one of the fields (case-insensitive). fields: of FIELDS
        ('from'/'to' = call@bbs, 'text' = mail text). typ: 'P', 'B' or None (all); to_call: exact (BL rubric),
        None = all (without typ it is checked in Python, so the window stays bounded).
        include_flags: only these flags (None = all), exclude_flags: never these.
        marked / unmarked: only mails with / without this mark of pms_in_mark (e.g. 'MC:I'); read as a column of
        the window, so it stays bounded.
        before_id: result['next_before'] of the previous call. limit 1..200 hits, scan 1..5000 rows per call.
        Returns {'rows': [IN_COLS tuples], 'next_before': int or None, 'done': bool, 'scanned': int},
        None if the DB is off or the read failed.
        next_before is None once done; a caller with few hits keeps asking until done (each call is short).
        """
        where, args, checks = [], [], []
        if typ is not None:
            where.append("typ = %s")
            args.append(str(typ))
        if to_call is not None:
            if typ is not None:             # idx_pmsin_typ_to
                where.append("to_call = %s")
                args.append(str(to_call))
            else:
                call = str(to_call)
                checks.append(lambda row: _text(row[_IN_IDX['to_call']]) == call)
        extra = []
        for mark, want in ((marked, True), (unmarked, False)):
            if mark is not None:
                pos = len(IN_COLS) + len(extra)
                extra.append(("CASE WHEN " + mark_exists_sql(False) + " THEN 1 ELSE 0 END", str(mark)))
                checks.append(lambda row, pos=pos, want=want: bool(row[pos]) == want)
        row_ok = (lambda row: all(c(row) for c in checks)) if checks else None   # noqa: E731
        return self._search('pms_in_msg', 'MSGID', IN_COLS, _IN_IDX, where, args, text, fields, include_flags,
                            exclude_flags, before_id, limit, scan, row_ok, extra)

    def bbs_search_out(self, text, typ=None, fields=DEFAULT_FIELDS, include_flags=None, exclude_flags=('DL',),
                       before_id=None, limit=SEARCH_DEFAULT_LIMIT, scan=None):
        """
        Search own mails (pms_out_msg: SV, drafts, sent), newest first by MID. Arguments and result like
        bbs_search_in (rows: OUT_COLS tuples); drafts e.g. include_flags=('E',). typ ('P'/'B', column type) is
        checked in Python: pms_out_msg has only the primary key, the window walks it.
        """
        row_ok = None
        if typ is not None:
            want = str(typ)
            row_ok = lambda row: _text(row[_OUT_IDX['type']]) == want      # noqa: E731
        return self._search('pms_out_msg', 'MID', OUT_COLS, _OUT_IDX, [], [], text, fields, include_flags,
                            exclude_flags, before_id, limit, scan, row_ok)
