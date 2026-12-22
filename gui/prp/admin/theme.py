"""
Design-Tokens der PRP-Admin-GUI (DESIGN_PRP_ADMIN_GUI.md).

Grund- und Textfarbe kommen aus dem aktiven ttk-Theme. Dazu fünf semantische Farben in
Hell/Dunkel-Paaren. Farbe ist nie das einzige Signal (immer auch Symbol/Text).
"""
import tkinter as tk
from tkinter import ttk, font as tkfont

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab

TOKENS = {
    #            hell       dunkel
    'air':    ('#B4610B', '#F2A93B'),   # gerade auf Sendung / Empfang
    'ready':  ('#2F6B3E', '#8CCB9B'),   # verbunden, angemeldet, ok
    'queued': ('#46608F', '#9FB4DC'),   # wartet im Puffer
    'danger': ('#A1271C', '#FF8B80'),   # folgenreiche Aktionen, Fehler
    'quiet':  ('#6F6F6F', '#9C9C9C'),   # Nebeninfo, unbekannt, Cache-Alter
}

# Zustand einer Station: Symbol + Token (Text kommt aus der String-Tabelle)
STATION_SYMBOL = {
    'admin':     ('●', 'ready'),     # angemeldet
    'handshake': ('◐', 'queued'),    # Handshake, nicht angemeldet
    'none':      ('○', 'quiet'),     # PRP-Verbindung ohne Handshake
}


def tr(key: str) -> str:
    return get_strTab(key, POPT_CFG.get_guiCFG_language())


def is_dark(widget) -> bool:
    try:
        style = ttk.Style(widget)
        background = style.lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
        red, green, blue = widget.winfo_rgb(background)
    except (tk.TclError, ValueError):
        return False
    return (0.299 * red + 0.587 * green + 0.114 * blue) / 65535 < 0.5


def palette(widget) -> dict:
    idx = 1 if is_dark(widget) else 0
    return {name: pair[idx] for name, pair in TOKENS.items()}


def theme_bg(widget) -> str:
    try:
        return ttk.Style(widget).lookup('TFrame', 'background') or widget.winfo_toplevel().cget('background')
    except tk.TclError:
        return ''


def theme_fg(widget) -> str:
    try:
        return ttk.Style(widget).lookup('TLabel', 'foreground') or ('#e6e6e6' if is_dark(widget) else '#000000')
    except tk.TclError:
        return '#000000'


def field_bg(widget) -> str:
    """ Hintergrund für tk.Text/Canvas-Flächen, die Inhalte tragen (wie ein Eingabefeld des Themes) """
    try:
        bg = ttk.Style(widget).lookup('TEntry', 'fieldbackground')
    except tk.TclError:
        bg = ''
    return bg or theme_bg(widget)


def style_text(widget):
    """ tk.Text im Theme: Feldhintergrund, Theme-Schrift, feine Kontur in 'quiet' (auch wenn das Feld
    dieselbe Farbe wie der Grund hat, bleibt es als Fläche erkennbar) """
    pal = palette(widget)
    fg = theme_fg(widget)
    widget.configure(background=field_bg(widget), foreground=fg, insertbackground=fg,
                     relief='flat', borderwidth=0, highlightthickness=1,
                     highlightbackground=pal['quiet'], highlightcolor=pal['queued'])


class Fonts:
    """
    Schriftrollen, relativ zur Systemgröße s (Verhältnis ≈ 1,25):
      call     1,6 s bold  Terminal   (Rufzeichen im Stationskopf)
      title    1,1 s bold  UI         (Abschnittstitel)
      body     1,0 s       UI
      small    0,9 s       UI         (Nebeninfo)
      mono     1,0 s       Terminal   (Rufzeichen in Listen, Werte, Konsole)
    """

    def __init__(self, root):
        # nametofont(..., root=) only exists from Python 3.10 on
        base = tkfont.Font(root=root, name='TkDefaultFont', exists=True)
        fixed = tkfont.Font(root=root, name='TkFixedFont', exists=True)
        size = abs(int(base.cget('size'))) or 10
        px = int(base.cget('size')) < 0            # negative Größe = Pixel
        sign = -1 if px else 1

        def scaled(factor):
            return sign * max(7, round(size * factor))

        self.body  = base.copy()
        self.small = base.copy()
        self.small.configure(size=scaled(0.9))
        self.title = base.copy()
        self.title.configure(size=scaled(1.1), weight='bold')
        self.mono  = fixed.copy()
        self.mono.configure(size=sign * size)
        self.call  = fixed.copy()
        self.call.configure(size=scaled(1.6), weight='bold')
        self.mono_bold = fixed.copy()
        self.mono_bold.configure(size=sign * size, weight='bold')


def setup_styles(root, fonts: Fonts):
    """ Eigene ttk-Styles (nur Schrift/Farbe, sonst Theme) """
    pal = palette(root)
    style = ttk.Style(root)
    style.configure('PRPCall.TLabel', font=fonts.call)
    style.configure('PRPTitle.TLabel', font=fonts.title)
    style.configure('PRPQuiet.TLabel', font=fonts.small, foreground=pal['quiet'])
    style.configure('PRPReady.TLabel', foreground=pal['ready'])
    style.configure('PRPAir.TLabel', foreground=pal['air'])
    style.configure('PRPDanger.TLabel', foreground=pal['danger'])
    style.configure('PRPDanger.TButton', foreground=pal['danger'])
    style.configure('PRPMono.TLabel', font=fonts.mono)
    style.configure('PRPStations.Treeview', font=fonts.mono, rowheight=int(fonts.mono.metrics('linespace') * 1.5))
    return pal


# ======================================================================
# Formatierung (Zeit ist die Währung auf diesem Medium)
# ======================================================================
def fmt_duration(seconds) -> str:
    """ 7 s, 42 s, 1:05, 12:40, 2 h 05 min """
    if seconds is None:
        return '?'
    s = int(round(max(0.0, float(seconds))))
    if s < 60:
        return f'{s} s'
    if s < 3600:
        return f'{s // 60}:{s % 60:02d}'
    return f'{s // 3600} h {(s % 3600) // 60:02d} min'


def fmt_bytes(num) -> str:
    num = int(num or 0)
    if num < 1000:
        return f'{num} B'
    for limit, div, unit in ((1_000_000, 1000, 'kB'), (1_000_000_000, 1_000_000, 'MB'),
                             (float('inf'), 1_000_000_000, 'GB')):
        if num < limit:
            value = num / div
            text = f'{value:.1f}' if value < 100 else f'{value:.0f}'
            return f"{text.replace('.', tr('prpa_decimal_sep'))} {unit}"


def fmt_rate(bytes_per_s) -> str:
    return f'{int(round(bytes_per_s * 8))} bit/s'


def fmt_age(ts, now) -> str:
    """ 'vor 12 min' """
    if not ts:
        return ''
    sec = max(0, int(now - ts))
    if sec < 60:
        return tr('prpa_age_now')
    if sec < 3600:
        return tr('prpa_age_min').format(sec // 60)
    if sec < 86400:
        return tr('prpa_age_h').format(sec // 3600)
    return tr('prpa_age_d').format(sec // 86400)
