"""
Small Tk helpers shared by the telnet GUI parts (port settings, user DB): theme-aware state
colours. Colour is never the only signal: every state also has a symbol and a sentence.
"""
import tkinter as tk
from tkinter import ttk

# state: (light theme, dark theme)
STATE_COLORS = {
    'up':   ('#1d6b3a', '#7fcf95'),     # running / login possible
    'wait': ('#9a5b00', '#f2b955'),     # attention: works, but check it
    'down': ('#a8231a', '#ff8f85'),     # not running / blocked / error
    'off':  ('#5f5f5f', '#a8a8a8'),     # switched off / nothing selected
}
STATE_SYMBOL = {'up': '●', 'wait': '▲', 'down': '✕', 'off': '○'}


def is_dark(widget) -> bool:
    """ True when the active ttk theme has a dark background. """
    try:
        background = ttk.Style(widget).lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
        red, green, blue = widget.winfo_rgb(background)
    except (tk.TclError, ValueError):
        return False
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 65535 < 0.5


def state_color(widget, state: str) -> str:
    colors = STATE_COLORS.get(state, STATE_COLORS['off'])
    return colors[1] if is_dark(widget) else colors[0]


def state_text(state: str, text: str) -> str:
    """ symbol + sentence; no sentence -> empty (a hint label is cleared, no lone symbol, PRIO 28) """
    if not str(text or '').strip():
        return ''
    return f"{STATE_SYMBOL.get(state, '')} {text}".strip()


def show_state(label, state: str, text: str):
    """ ttk.Label: symbol + sentence in the theme-aware state colour. """
    try:
        label.configure(text=state_text(state, text), foreground=state_color(label, state))
    except tk.TclError:
        pass


def text_colors(widget):
    """ (fg, bg, cursor) for a tk.Text that should look like a ttk.Entry of the active theme. """
    style = ttk.Style(widget)
    try:
        bg = style.lookup('TEntry', 'fieldbackground') or style.lookup('TFrame', 'background')
        fg = style.lookup('TEntry', 'foreground') or style.lookup('TLabel', 'foreground')
    except tk.TclError:
        bg, fg = '', ''
    if not fg:
        fg = '#e6e6e6' if is_dark(widget) else '#000000'
    if not bg:
        bg = '#2b2b2b' if is_dark(widget) else '#ffffff'
    return fg, bg, fg
