"""
R73 (live 2.127.90, KOORDINATION PRIO): a text field that wraps its whole text on every key (beacon text, station
texts) put the cursor at the end - typing in the middle of the text was not possible.

    map_offset(old, new, offset)     the cursor's place in new: the wrap only turns a space into a line break or
                                     adds a line break (fnc/str_fnc.zeilenumbruch), every other character stays
    replace_keeping_cursor(widget, new)  the widget's whole text becomes new - only if it differs - with the cursor
                                     (INSERT) mapped and the view (yview) kept; -> changed?
    cut_before_cursor(widget, n)     n characters less: the ones just typed before the cursor (the beacon's 256 bytes),
                                     the rest from the end; the cursor stays where it is
"""
import tkinter as tk


def map_offset(old: str, new: str, offset: int) -> int:
    """ offset in old (characters before the cursor) -> the same place in new """
    i = j = 0
    offset = max(0, min(int(offset), len(old)))
    while i < offset and j < len(new):
        if old[i] == new[j] or (old[i] == ' ' and new[j] == '\n'):
            i += 1
            j += 1
        elif new[j] == '\n':
            j += 1                          # a line break the wrap added
        else:
            i += 1                          # dropped in new (not by the wrap): skip it
    return j


def _offset(widget, index) -> int:
    return len(widget.get('1.0', index))


def replace_keeping_cursor(widget, new: str) -> bool:
    old = widget.get('1.0', tk.END)[:-1]
    if old == new:
        return False
    cursor = map_offset(old, new, _offset(widget, tk.INSERT))
    view = widget.yview()[0]
    widget.delete('1.0', tk.END)
    widget.insert('1.0', new)
    widget.mark_set(tk.INSERT, f'1.0+{cursor}c')
    widget.yview_moveto(view)
    widget.see(tk.INSERT)
    return True


def cut_before_cursor(widget, count: int) -> None:
    if count <= 0:
        return
    before = min(count, _offset(widget, tk.INSERT))
    if before:
        widget.delete(f'{tk.INSERT}-{before}c', tk.INSERT)
    rest = count - before
    if rest:
        widget.delete(f'{tk.END}-{rest + 1}c', f'{tk.END}-1c')
