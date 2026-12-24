"""
Colours of tk.Text fields that stay readable in every theme (KOORDINATION>GUI-2-65, live find V 2.127.69).

awthemes (awdark ...) give tk.Text its colours through the option database: dark ground, white text and cursor.
A fixed background='white' then made the routing lists white on white. Instead:

    keep_theme(text)            right after building: remember the theme's colours (and make the cursor visible)
    set_enabled(text, enabled)  normal with the remembered colours, disabled with a greyed ground made from them

No fixed colour names. Tk only, Python >= 3.8.
"""
import tkinter as tk

_ATTR = '_popt_theme_colors'
GREY_MIX = 0.15         # disabled ground: this much of the text colour mixed into the ground


def _rgb(widget, colour):
    try:
        r, g, b = widget.winfo_rgb(colour)
    except tk.TclError:
        return None
    return r / 257, g / 257, b / 257


def mix(widget, base: str, other: str, part: float) -> str:
    """ base with part of other ('#rrggbb'); base unchanged if Tk does not know a colour """
    a, b = _rgb(widget, base), _rgb(widget, other)
    if a is None or b is None:
        return base
    return '#%02x%02x%02x' % tuple(int(round(x + (y - x) * part)) for x, y in zip(a, b))


def visible_cursor(widget, ground: str, cursor: str, text: str) -> str:
    """ the cursor colour, the text colour if the cursor would vanish on the ground """
    a, b = _rgb(widget, ground), _rgb(widget, cursor)
    if a is None or b is None:
        return text
    return text if sum(abs(x - y) for x, y in zip(a, b)) < 96 else cursor


def keep_theme(widget) -> dict:
    """ remember background/foreground/cursor of the theme (as the widget got them when built) """
    bg, fg = str(widget.cget('background')), str(widget.cget('foreground'))
    cursor = visible_cursor(widget, bg, str(widget.cget('insertbackground')), fg)
    colours = {'background': bg, 'foreground': fg, 'insertbackground': cursor}
    widget.configure(insertbackground=cursor)
    setattr(widget, _ATTR, colours)
    return colours


def set_enabled(widget, enabled: bool):
    """ state normal with the theme's colours, or disabled on a ground greyed towards the text colour """
    colours = getattr(widget, _ATTR, None) or keep_theme(widget)
    bg = colours['background'] if enabled else mix(widget, colours['background'], colours['foreground'], GREY_MIX)
    widget.configure(state='normal' if enabled else 'disabled', background=bg,
                     foreground=colours['foreground'], insertbackground=colours['insertbackground'])


HINT_MIX = 0.4          # hint text: this much of the theme's ground mixed into its text colour


def hint_fg(widget) -> str:
    """ a quiet text colour for hints, readable on the theme's ground (fixed 'gray40' vanished under awdark) """
    from tkinter import ttk
    try:
        style = ttk.Style(widget)
        fg = str(style.lookup('TLabel', 'foreground') or 'black')
        bg = str(style.lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background'))
    except tk.TclError:
        return 'gray40'
    return mix(widget, fg, bg, HINT_MIX)
