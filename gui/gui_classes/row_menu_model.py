"""Right-click menus on table rows (DEV-GUI RM1, KOORDINATION>GUI-14/16) - Tk-free part.

Rules agreed with the user (N5): the menu only copies or opens/filters, never sends, disconnects or deletes;
it copies exactly the text shown in the table (a masked IP stays masked); a right click does not change the
selection (in some tables selecting a row starts an action). The row under the mouse is used; if that row is
part of a multi-selection, "copy rows" copies all selected rows.

Entries (tuples, also for other teams' tables):
    ('copy', label_key, column[, transform])  copy the shown value of a column (transform: shown text -> text,
                                              e.g. call_from_shown for 'ALIAS:CALL')
    ('copy_rows', label_key)                  copy the row(s), shown columns tab-separated
    ('copy_cell', label_key)                  copy the shown value of the column under the mouse (values['#col'])
    ('action', label_key, callback, column[, enabled[, visible]])
                                              callback(value) with the shown value of column ('' = whole row dict,
                                              '#iid' = the row id); enabled(values) -> bool greys it out;
                                              visible(values) -> bool leaves it out of the menu (R72: "Fern-GPIO"
                                              only for a station with a key)
    ('cascade', label_key, entries)          a submenu (PRIO 165); entries: a list of the entries above or a
                                              function returning it (read when the menu opens); greyed out when
                                              none of its lines can be chosen
    ('sep',)
An entry whose value is empty is shown disabled; separators at the start/end or doubled are dropped.
The Tk helper adds the row id as values['#iid'] and the column under the mouse as values['#col'].

PRIO 67 (user, via KOORDINATION): every table gets the base entries "copy cell" and "copy row(s)" (with_base);
the owner's entries come first. Object menus (boxes, nodes, a whole text field) use object_lines().
"""
from typing import Callable, Dict, List, Optional, Sequence, Tuple

EMPTY_VALUES = ('', '-', '--', 'None')


def is_empty(value) -> bool:
    return value is None or str(value).strip() in EMPTY_VALUES


def shown(value) -> str:
    """The text as the table shows it (Treeview turns lists/tuples into space-separated text itself)."""
    if value is None:
        return ''
    return str(value)


def row_text(values: Sequence) -> str:
    return '\t'.join(shown(v) for v in values)


def rows_text(rows: Sequence[Sequence]) -> str:
    return '\n'.join(row_text(r) for r in rows)


def base_call(call: str) -> str:
    """Call without SSID and without the 'digipeated' star (for the user database)."""
    call = shown(call).strip().upper().rstrip('*')
    return call.split('-')[0]


def call_from_shown(text) -> str:
    """'ALIAS:CALL-7 *' -> 'CALL-7' (first word, part after the alias)."""
    words = shown(text).split()
    return words[0].rsplit(':', 1)[-1] if words else ''


BASE_ENTRIES = (('sep',), ('copy_cell', 'rm_copy_cell'), ('copy_rows', 'rm_copy_rows'))


def with_base(entries: Sequence[tuple]) -> List[tuple]:
    """The owner's entries plus the base entries the owner has not got already."""
    have = {ent[0] for ent in entries}
    return list(entries) + [ent for ent in BASE_ENTRIES if ent[0] == 'sep' or ent[0] not in have]


def resolve(entries: Sequence[tuple], values: Dict[str, object], tr: Callable[[str], str],
            rows: Optional[Sequence[Sequence]] = None) -> List[Tuple[str, str, bool, object]]:
    """Menu lines for one row: [(kind, label, enabled, payload)], kind 'copy' (payload = text),
    'action' (payload = (callback, value)) or 'sep'. rows: the shown values of the rows to copy."""
    out: List[Tuple[str, str, bool, object]] = []
    for ent in entries:
        kind = ent[0]
        if kind == 'sep':
            if out and out[-1][0] != 'sep':
                out.append(('sep', '', False, None))
            continue
        label = tr(ent[1])
        if kind == 'copy':
            value = shown(values.get(ent[2]))
            if len(ent) > 3 and ent[3] is not None and not is_empty(value):
                value = ent[3](value)
            out.append(('copy', label, not is_empty(value), value))
        elif kind == 'copy_cell':
            value = shown(values.get(shown(values.get('#col'))))
            out.append(('copy', label, not is_empty(value), value))
        elif kind == 'copy_rows':
            text = rows_text(rows) if rows else ''
            out.append(('copy', label, bool(text.strip()), text))
        elif kind == 'action':
            if len(ent) > 5 and ent[5] is not None and not ent[5](values):
                continue                    # not for this row: no line at all
            callback, column = ent[2], ent[3] if len(ent) > 3 else ''
            value = dict(values) if not column else shown(values.get(column))
            enabled = callback is not None and (not column or not is_empty(value))
            if enabled and len(ent) > 4 and ent[4] is not None:
                enabled = bool(ent[4](values))
            out.append(('action', label, enabled, (callback, value)))
        elif kind == 'cascade':
            sub = resolve(sub_entries(ent[2]), values, tr, rows)
            out.append(('cascade', label, any(line[2] for line in sub), sub))
        else:
            raise ValueError(f'unknown menu entry {kind!r}')
    while out and out[-1][0] == 'sep':
        out.pop()
    return out


def sub_entries(entries) -> list:
    """the entries of a cascade: the list itself or what its function returns (read when the menu opens)"""
    return list(entries() if callable(entries) else entries or [])


def object_lines(entries: Sequence[tuple], tr: Callable[[str], str]) -> List[Tuple[str, str, bool, object]]:
    """Menu lines for an object (a box, a node, a whole field): [(kind, label, enabled, payload)].
    entries: ('action', key, callback()[, enabled: bool]), ('copy', key, text), ('sep',),
             ('cascade', key, [entries]) - payload: its lines, ('check', key, variable, callback()[, accel]).
    Same rules as for rows: an empty copy is greyed out, separators at the start/end or doubled are dropped."""
    out: List[Tuple[str, str, bool, object]] = []
    for ent in entries:
        kind = ent[0]
        if kind == 'sep':
            if out and out[-1][0] != 'sep':
                out.append(('sep', '', False, None))
            continue
        label = tr(ent[1])
        if kind == 'action':
            enabled = ent[2] is not None and (len(ent) < 4 or bool(ent[3]))
            out.append(('action', label, enabled, ent[2]))
        elif kind == 'copy':
            text = shown(ent[2])
            out.append(('copy', label, not is_empty(text), text))
        elif kind == 'cascade':
            sub = object_lines(sub_entries(ent[2]), tr)
            out.append(('cascade', label, bool(sub), sub))
        elif kind == 'check':
            out.append(('check', label, True, (ent[2], ent[3], ent[4] if len(ent) > 4 else '')))
        else:
            raise ValueError(f'unknown menu entry {kind!r}')
    while out and out[-1][0] == 'sep':
        out.pop()
    return out
