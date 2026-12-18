"""
Statusleuchten im Stationskopf: die PRP-Symbole der Seitenleiste (⮔ ⚿ ⌨ ⎚ ⭿) plus Log-Stream (▤),
an das Theme angepasst.

Jede Leuchte hat einen Zustand aus der Palette:
    ready   an (grün)          air     läuft gerade / wartet auf Antwort (bernstein, blinkt langsam)
    danger  Fehler (rot, blinkt schnell, hört nach einiger Zeit auf)
    queued  offene Aufträge (blau, pulsiert)
    off     aus (blasses 'quiet')

Farbe ist nicht das einzige Signal: das Blinken unterscheidet „läuft“ von „an“, und jede Leuchte hat einen
Tooltip mit einem ganzen Satz. Die Zustandszeile darunter sagt das Wichtigste ohnehin in Worten.
Blinken heißt hier Wechsel zwischen voller und halber Farbe, nicht Verschwinden: die Leuchte bleibt auffindbar.
Ein Zustandswechsel wird mit kurzem Aufblitzen quittiert (wie FEEDBACK_BLINK im alten StatusFrame).
"""
import tkinter as tk
from tkinter import ttk

from .theme import palette, theme_bg, theme_fg

# Ticks à 250 ms pro Halbperiode
BLINK_TICKS = {None: 0, 'slow': 2, 'fast': 1}
FLASH_TICKS = 4          # Aufblitzen nach Zustandswechsel: 2 volle Zyklen

LIGHTS = (
    # name         Symbol  Größe (relativ)
    ('handshake', '⮔', 1.7),
    ('login',     '⚿', 1.75),
    ('cli_esc',   '⌨', 1.7),
    ('monitor',   '⎚', 2.0),
    ('log',       '▤', 1.7),
    ('pending',   '⭿', 1.7),
)


def _blend(widget, color, toward, amount):
    """ color um amount (0..1) in Richtung toward mischen """
    try:
        r1, g1, b1 = (c / 257 for c in widget.winfo_rgb(color))
        r2, g2, b2 = (c / 257 for c in widget.winfo_rgb(toward))
    except tk.TclError:
        return color
    mix = lambda a, b: int(round(a + (b - a) * amount))
    return f'#{mix(r1, r2):02x}{mix(g1, g2):02x}{mix(b1, b2):02x}'


class _Tip:
    """ Schlichter Tooltip, erscheint nach kurzer Verzögerung """
    DELAY_MS = 450

    def __init__(self, widget, fonts):
        self._w = widget
        self._fonts = fonts
        self.text = ''
        self._after = None
        self._top = None
        widget.bind('<Enter>', self._schedule, add='+')
        widget.bind('<Leave>', self._hide, add='+')
        widget.bind('<ButtonPress>', self._hide, add='+')

    def _schedule(self, _e=None):
        self._cancel()
        self._after = self._w.after(self.DELAY_MS, self._show)

    def _cancel(self):
        if self._after is not None:
            try:
                self._w.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None

    def _show(self):
        self._after = None
        if not self.text or self._top is not None:
            return
        x = self._w.winfo_rootx()
        y = self._w.winfo_rooty() + self._w.winfo_height() + 4
        self._top = top = tk.Toplevel(self._w)
        top.wm_overrideredirect(True)
        top.wm_geometry(f'+{x}+{y}')
        bg = theme_bg(self._w)
        fg = theme_fg(self._w)
        frame = tk.Frame(top, background=palette(self._w)['quiet'], padx=1, pady=1)
        frame.pack()
        tk.Label(frame, text=self.text, background=bg, foreground=fg, font=self._fonts.small,
                 justify='left', wraplength=320, padx=8, pady=4).pack()

    def refresh(self):
        """ Text geändert, während der Tooltip offen ist """
        if self._top is not None:
            self._hide()
            self._show()

    def _hide(self, _e=None):
        self._cancel()
        if self._top is not None:
            try:
                self._top.destroy()
            except tk.TclError:
                pass
            self._top = None


class _Light:
    def __init__(self, master, symbol, font, bg):
        self.label = tk.Label(master, text=symbol, font=font, background=bg, borderwidth=0,
                              padx=3, pady=0, takefocus=0)
        self.token = None
        self.blink = None
        self.tip = None
        self.flash = 0


class StatusLights(ttk.Frame):
    def __init__(self, master, fonts):
        super().__init__(master)
        self._fonts = fonts
        self._tick = 0
        self._lights = {}
        self._fonts_own = []
        bg = theme_bg(self)
        base_size = abs(int(fonts.body.cget('size'))) or 10
        sign = -1 if int(fonts.body.cget('size')) < 0 else 1
        for name, symbol, rel in LIGHTS:
            font = fonts.body.copy()
            font.configure(size=sign * round(base_size * rel))
            self._fonts_own.append(font)
            light = _Light(self, symbol, font, bg)
            light.label.pack(side=tk.LEFT, padx=(0, 4))
            light.tip = _Tip(light.label, fonts)
            self._lights[name] = light
        self._recolor_base()

    def _recolor_base(self):
        pal = palette(self)
        bg = theme_bg(self)
        self._colors = {k: pal[k] for k in ('ready', 'air', 'danger', 'queued')}
        # 'aus': quiet, zur Grundfarbe hin abgeschwächt - sichtbar, aber zurückgenommen
        self._colors['off'] = _blend(self, pal['quiet'], bg, 0.35)
        self._dim = {k: _blend(self, c, bg, 0.6) for k, c in self._colors.items()}

    # ------------------------------------------------------------------
    def set(self, name, token, blink=None, tip=''):
        """ token: ready | air | danger | queued | off; blink: None | 'slow' | 'fast' """
        light = self._lights[name]
        changed = token != light.token
        blink_changed = blink != light.blink
        if changed and light.token is not None and token != 'off' and blink is None:
            light.flash = FLASH_TICKS
        light.token, light.blink = token, blink
        if tip != light.tip.text:
            light.tip.text = tip
            light.tip.refresh()
        if changed or blink_changed:
            self._paint(light)

    def state(self, name):
        light = self._lights[name]
        return light.token, light.blink

    def _paint(self, light, dim=False):
        colors = self._dim if dim else self._colors
        light.label.configure(foreground=colors.get(light.token or 'off', self._colors['off']))

    def tick(self):
        """ alle 250 ms """
        self._tick += 1
        for light in self._lights.values():
            if light.flash:
                light.flash -= 1
                self._paint(light, dim=bool(light.flash % 2))
                continue
            half = BLINK_TICKS.get(light.blink, 0)
            if not half:
                continue
            self._paint(light, dim=bool((self._tick // half) % 2))
