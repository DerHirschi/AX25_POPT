"""Side frame, tab Global: quick switches in three groups (sketch accepted by the user 22.12.).

Operation: FWD on (DEV-BBS set_fwd_enabled, saved), DX mode (core/dx_mode.py), block incoming connects (all ports),
           RX echo
Station:   beacon, tracer, auto tracer, DX alarm
Sound / display: sound, bell, speech (voice in its menu), the status bars (menu)

The groups stand side by side, at most 4 rows each: the tab is ~130 px high at 1280x720, nothing scrolls. The symbols at the top right
(✉⇄, DX) stay the display; these switches change things. N5: no switch sends, disconnects or deletes - FWD off ends
running forward sessions only through their normal end (DEV-BBS).
STATION ALARM: the DX alarm switch becomes the station alarm (sketch DEV-UserDB version 4, core DEV-Statistik);
until then it is the DX alarm of before - see the marker STATION_ALARM below.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.routing.common import Tooltip
from sound.popt_sound import SOUND

# compact rows: the themes pad check buttons differently (clam ~30 px a row) - the tab has ~130 px at 1280x720
CHECK_STYLE = 'SideGlobal.TCheckbutton'
MENU_STYLE = 'SideGlobal.TMenubutton'
BLOCK_STATE = 2         # the quick switch rejects incoming connects (menu Net: ignore / reject / with text)


# ===================================================================== core access (no Tk)
def bbs_of(side):
    getter = getattr(side, '_get_bbs', None)
    try:
        return getter() if getter is not None else None
    except Exception:
        return None


def fwd_state(bbs):
    """ True/False, None: the BBS has no switch (older BBS) """
    fnc = getattr(bbs, 'is_fwd_enabled', None)
    if bbs is None or not callable(fnc) or not callable(getattr(bbs, 'set_fwd_enabled', None)):
        return None
    try:
        return bool(fnc())
    except Exception as ex:
        logger.warning(f"Global tab: FWD state: {ex!r}")
        return None


def set_fwd(bbs, on: bool) -> bool:
    fnc = getattr(bbs, 'set_fwd_enabled', None)
    if bbs is None or not callable(fnc):
        return False
    try:
        fnc(bool(on))
    except Exception as ex:
        logger.warning(f"Global tab: FWD switch: {ex!r}")
        return False
    return True


def dx_of(root):
    try:
        from automation import dx_mode_view
        return dx_mode_view.get_dx(root.get_PH_mainGUI())
    except Exception:       # no DX mode (tests, old core)
        return None


def dx_active(dx) -> bool:
    try:
        return bool(dx.status().get('ports')) if dx is not None else False
    except Exception:
        return False


def set_dx(dx, on: bool) -> bool:
    """ on: the ports of the DX settings (or the port of the DX alarm); False when nothing started / stopped """
    if dx is None:
        return False
    try:
        return bool(dx.start(by='hand') if on else dx.stop(by='hand'))
    except Exception as ex:
        logger.warning(f"Global tab: DX mode switch: {ex!r}")
        return False


def block_state(root) -> int:
    try:
        return int(root.get_PH_mainGUI().port_manager.get_glb_port_blocking())
    except Exception:
        return 0


# ===================================================================== Tk
class GlobalTab:
    def __init__(self, parent, side, root):
        self._side = side
        self._root = root
        self._tr = side._getTabStr
        self.fwd_var = tk.BooleanVar(parent, value=True)
        self.dx_var = tk.BooleanVar(parent, value=False)
        self.block_var = tk.BooleanVar(parent, value=False)
        style = ttk.Style(parent)
        style.configure(CHECK_STYLE, padding=(1, 0))
        style.configure(MENU_STYLE, padding=(2, 0))
        frame = ttk.Frame(parent)
        frame.pack(anchor='nw', padx=2, pady=0)
        self.frame = frame
        ops = self._group(frame, 0, 'gtab_glb_ops')
        station = self._group(frame, 1, 'gtab_glb_station')
        sound = self._group(frame, 2, 'gtab_glb_sound')
        # Operation
        self.fwd_box = self._check(ops, self._tr('gtab_glb_fwd'), self.fwd_var, self._on_fwd)
        self._tip_row(self.fwd_box, 'gtab_glb_fwd_tip')
        self.dx_box = self._check(ops, self._tr('gtab_glb_dx'), self.dx_var, self._on_dx, info='gtab_glb_dx_tip',
                                  info_click=self._open_dx)
        self.block_box = self._check(ops, self._tr('gtab_glb_block'), self.block_var, self._on_block,
                                     info='gtab_glb_block_tip')
        self._check(ops, 'RX-Echo', root.setting_rx_echo, side._set_rx_echo)
        # Station
        self._check(station, self._tr('beacon'), root.setting_bake, side._chk_beacon)
        self._check(station, 'Tracer', root.setting_tracer, side._chk_tracer)
        side._autotracer_chk_btn = self._check(station, 'Auto-Tracer', root.setting_auto_tracer,
                                               side._chk_auto_tracer,
                                               state='disabled' if root.get_tracer() else 'normal')
        # STATION_ALARM: switch point - becomes the station alarm (DEV-UserDB sketch v4, core DEV-Statistik)
        self._check(station, 'DX-Alarm', root.setting_dx_alarm, root.set_dx_alarm)
        # Sound / display
        self._check(sound, 'Sound', root.setting_sound, side._chk_sound)
        self._check(sound, 'Bell', root.setting_noty_bell, root.set_noty_bell_active)
        self.speech_box = self._speech(sound)
        self.bars_btn = self._bars(sound)
        self.sync()

    # ---------------------------------------------------------------- building
    def _group(self, parent, col, key):
        group = ttk.LabelFrame(parent, text=self._tr(key), padding=(2, 0, 2, 1))     # 1280x720: 130 px
        group.grid(row=0, column=col, sticky='nsew', padx=(0, 3))
        return group

    def _check(self, parent, text, var, command, state='normal', info=None, info_click=None):
        row = ttk.Frame(parent)
        row.pack(anchor='w', fill='x')
        box = ttk.Checkbutton(row, text=text, variable=var, command=command, state=state, style=CHECK_STYLE)
        box.pack(side='left', padx=(2, 0))
        if info:
            mark = ttk.Label(row, text='ⓘ', cursor='hand2' if info_click else '')
            mark.pack(side='left', padx=(2, 2))
            Tooltip(mark, self._tr(info))
            if info_click:
                mark.bind('<Button-1>', lambda _e: info_click())
        return box

    def _tip_row(self, box, key):
        Tooltip(box, self._tr(key))

    def _speech(self, parent):
        """ speech on/off as one switch; the voice (local / Google online) in its small menu """
        row = ttk.Frame(parent)
        row.pack(anchor='w', fill='x')
        # short label (pi1, RU: 'Голосовой вывод' made the tab 4 px too wide); the full name in the tooltip
        box = ttk.Checkbutton(row, text=self._tr('gtab_glb_speech'), variable=self._root.setting_sprech,
                              command=self._side._chk_sprech_on, style=CHECK_STYLE)
        box.pack(side='left', padx=(2, 0))
        Tooltip(box, self._tr('sprech'))
        btn = ttk.Menubutton(row, width=0, style=MENU_STYLE)      # the theme draws the arrow
        menu = tk.Menu(btn, tearoff=False)
        menu.add_radiobutton(label=self._tr('gtab_glb_voice_local'), value=False,
                             variable=self._root.setting_sprech_gtts, command=self._root.set_google_voice)
        menu.add_radiobutton(label=self._tr('sprech_gtts'), value=True, variable=self._root.setting_sprech_gtts,
                             command=self._root.set_google_voice,
                             state='normal' if SOUND.is_gTTS() else 'disabled')
        btn['menu'] = menu
        btn.pack(side='left', padx=(2, 0))
        Tooltip(btn, self._tr('gtab_glb_voice_tip'))
        return box

    def _bars(self, parent):
        """ the status bars of the channels: upper, lower, the extended upper bar """
        btn = ttk.Menubutton(parent, text=self._tr('gtab_glb_bars'), style=MENU_STYLE)
        menu = tk.Menu(btn, tearoff=False)
        menu.add_checkbutton(label=self._tr('sbar_top'), variable=self._root.setting_stat_bar_top,
                             command=self._root.apply_status_bars)
        menu.add_checkbutton(label=self._tr('sbar_bottom'), variable=self._root.setting_stat_bar_bottom,
                             command=self._root.apply_status_bars)
        menu.add_checkbutton(label=self._tr('gtab_ax25d_switch'), variable=self._root.setting_ax25_details,
                             command=self._root.apply_ax25_details)
        btn['menu'] = menu
        btn.pack(anchor='w', padx=(2, 0), pady=0)
        self.bars_menu = menu
        return btn

    # ---------------------------------------------------------------- actions
    def _on_fwd(self):
        if not set_fwd(bbs_of(self._side), self.fwd_var.get()):
            self.sync()

    def _on_dx(self):
        dx = dx_of(self._root)
        if not set_dx(dx, self.dx_var.get()) and self.dx_var.get():
            self._open_dx()     # nothing started (no radio port in the DX settings): the window says why
        self.sync()

    def _open_dx(self):
        try:
            self._root.toplevel_manager.open_window('dx_mode')
        except Exception as ex:
            logger.warning(f"Global tab: DX window: {ex!r}")

    def _on_block(self):
        try:
            self._root.set_port_blocking(BLOCK_STATE if self.block_var.get() else 0)
        except Exception as ex:
            logger.warning(f"Global tab: block switch: {ex!r}")
        self.sync()

    def sync(self):
        """ the switches follow the core (changed in a menu, by the CLI or a rule) """
        fwd = fwd_state(bbs_of(self._side))
        self.fwd_box.configure(state='disabled' if fwd is None else 'normal')
        if fwd is not None and fwd != self.fwd_var.get():
            self.fwd_var.set(fwd)
        dx = dx_of(self._root)
        self.dx_box.configure(state='disabled' if dx is None else 'normal')
        if dx_active(dx) != self.dx_var.get():
            self.dx_var.set(dx_active(dx))
        blocked = block_state(self._root) != 0
        if blocked != self.block_var.get():
            self.block_var.set(blocked)
        return False
