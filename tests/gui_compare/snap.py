"""
The content of a window as data (PRIO 176): Treeview rows and headings, Entry/Combobox/Spinbox values, Label and
Button texts, check and radio values, Notebook tabs, Listbox items, Text content, Canvas texts. Times, dates,
durations and temperatures masked - they differ between two takes without meaning anything.

    snapshot(widget) -> [[path, kind, value], ...]   (sorted by path, JSON-ready)
    diff(local, remote) -> [(path, local_value, remote_value)]
"""
import os
import re
import tkinter as tk

TEXT_MAX = 2000         # a Text widget's content is cut after this many characters
ROWS_MAX = 500          # Treeview rows per widget at most

_MASKS = (
    (re.compile(r'\d{4}-\d{2}-\d{2}'), '<DATE>'),
    (re.compile(r'(?<![\d.])\d{1,2}\.\d{1,2}\.(\d{2,4})?(?![\d.])'), '<DATE>'),
    (re.compile(r'-?\d+([.,]\d+)?\s?°[CF]'), '<TEMP>'),
    (re.compile(r'(?<![\d.])\d{1,2}:\d{2}(:\d{2})?(\.\d+)?(?![\d])'), '<TIME>'),
    (re.compile(r'\b\d+([.,]\d+)?\s?(ms|s|sec|min|m|h|d|Std\.?|Min\.?|Sek\.?|Tage?)\b'), '<DUR>'),
    (re.compile(r'\b(vor|ago|seit|since)\s+\S+'), r'\1 <DUR>'),
)
# TESTWACHE R83 (GCV-29, 1-Wire live): GC_TEMP_RAW=1 (the 1-Wire live cases only) keeps the temperatures - a new
# reading must reach the other side with the same value
if os.environ.get('GC_TEMP_RAW') == '1':
    _MASKS = tuple(m for m in _MASKS if m[1] != '<TEMP>')


# KOORDINATION>TESTWACHE-192: rows of a live value - PortStat "Disk free" changed by 0.1 % between the two takes. In a
# Treeview row with one of these labels (every GUI language) the numbers of the other columns become <LIVE>
LIVE_ROW_KEYS = ('stat_k_sensors_disk_free',)
_LIVE_NUM = re.compile(r'-?\d+([.,]\d+)?')


def _live_labels() -> frozenset:
    try:
        from cfg.string_tab_automation import STR_TABLE_AUTOMATION
    except ImportError:
        return frozenset()
    return frozenset(text for key in LIVE_ROW_KEYS for text in STR_TABLE_AUTOMATION.get(key, ()) if text)


LIVE_LABELS = _live_labels()


def mask_live_row(values: list) -> list:
    """ the masked values of one Treeview row: numbers out of a live row (LIVE_ROW_KEYS), else as they are """
    if not any(str(v) in LIVE_LABELS for v in values):
        return values
    return [v if str(v) in LIVE_LABELS else _LIVE_NUM.sub('<LIVE>', str(v)) for v in values]


def mask(text) -> str:
    text = str(text)
    for rx, rep in _MASKS:
        text = rx.sub(rep, text)
    return text


def _var_value(widget, option):
    try:
        name = str(widget.cget(option))
    except tk.TclError:
        return None
    if not name:
        return None
    try:
        return widget.getvar(name)
    except tk.TclError:
        return None


def _tree_rows(tree, item='', depth=0, out=None):
    out = [] if out is None else out
    for child in tree.get_children(item):
        if len(out) >= ROWS_MAX:
            break
        out.append([depth, mask(tree.item(child, 'text')),
                    mask_live_row([mask(v) for v in tree.item(child, 'values')])])
        _tree_rows(tree, child, depth + 1, out)
    return out


def _one(widget):
    """ (kind, value) of one widget, or None for a pure container """
    cls = widget.winfo_class()
    try:
        if cls == 'Treeview':
            heads = [mask(widget.heading(c, 'text')) for c in widget['columns']]
            return 'tree', {'heads': heads, 'rows': _tree_rows(widget)}
        if cls in ('Entry', 'TEntry', 'Spinbox', 'TSpinbox', 'TCombobox'):
            return 'entry', mask(widget.get())
        if cls in ('Checkbutton', 'TCheckbutton'):
            return 'check', [mask(widget.cget('text')), str(_var_value(widget, 'variable'))]
        if cls in ('Radiobutton', 'TRadiobutton'):
            return 'radio', [mask(widget.cget('text')), str(_var_value(widget, 'variable')) ==
                             str(widget.cget('value'))]
        if cls in ('Label', 'TLabel', 'Button', 'TButton', 'Menubutton', 'TMenubutton', 'Labelframe',
                   'TLabelframe'):
            text = widget.cget('text')
            var = _var_value(widget, 'textvariable')
            value = var if var not in (None, '') else text
            return ('label', mask(value)) if str(value) != '' else None
        if cls == 'TNotebook':
            return 'tabs', [mask(widget.tab(t, 'text')) for t in widget.tabs()]
        if cls == 'Listbox':
            return 'list', [mask(v) for v in widget.get(0, 'end')]
        if cls == 'Text':
            return 'text', mask(widget.get('1.0', 'end-1c')[:TEXT_MAX])
        if cls == 'Canvas':
            texts = sorted(mask(widget.itemcget(i, 'text')) for i in widget.find_all()
                           if widget.type(i) == 'text')
            return ('canvas', texts) if texts else None
    except tk.TclError:
        return None
    return None


def snapshot(widget) -> list:
    rows = []
    root_path = str(widget)
    stack = [widget]
    while stack:
        w = stack.pop()
        got = _one(w)
        if got is not None:
            path = str(w)[len(root_path):] or '.'
            rows.append([path, got[0], got[1]])
        try:
            stack.extend(w.winfo_children())
        except tk.TclError:
            pass
    rows.sort(key=lambda r: r[0])
    return rows


def diff(local: list, remote: list) -> list:
    """ [(path, local, remote)]: what differs, a widget only on one side has None on the other """
    a = {r[0]: [r[1], r[2]] for r in local}
    b = {r[0]: [r[1], r[2]] for r in remote}
    return [(p, a.get(p), b.get(p)) for p in sorted(set(a) | set(b)) if a.get(p) != b.get(p)]


def explain(item) -> str:
    """ one difference as text: for two tables only the rows that are on one side """
    path, a, b = item
    if a and b and a[0] == b[0] == 'tree':
        ra = [r for r in a[1]['rows'] if r not in b[1]['rows']]
        rb = [r for r in b[1]['rows'] if r not in a[1]['rows']]
        heads = '' if a[1]['heads'] == b[1]['heads'] else f" heads {a[1]['heads']} / {b[1]['heads']}"
        return f'{path}: rows only local {ra[:5]} ({len(ra)}), only remote {rb[:5]} ({len(rb)}){heads}'
    return f'{path}: local {a} / remote {b}'


def drop_volatile(rows: list, volatile) -> list:
    """ without the widgets whose path contains one of volatile (live values: temperatures, event lists) """
    return [r for r in rows if not any(v in r[0] for v in volatile)]


def filled(rows: list) -> int:
    """ how many values are not empty (a take of a window that shows nothing is no comparison) """
    n = 0
    for _path, kind, value in rows:
        if kind == 'tree':
            n += len(value['rows'])
        elif kind in ('entry', 'text', 'label') and value:
            n += 1
        elif kind in ('list', 'canvas', 'tabs') and value:
            n += 1
    return n
