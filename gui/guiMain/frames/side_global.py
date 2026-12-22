"""Side frame, tab Global: quick switches in three groups (sketch accepted by the user 22.12.; the service switches,
RX echo to the Kanal tab and the status bars to the tab menu: KOORDINATION>GUI-103/106 - way C's fourth group did not
fit, the coordinator chose three groups).

Operation: FWD on (DEV-BBS set_fwd_enabled, saved), DX mode (core/dx_mode.py), block incoming connects (all ports),
           lock remote control for all connections (DEV-Security)
Station:   beacon, tracer + auto tracer, DX alarm, AutoRoute (DEV-NetRom)
Sound / pause: sound + bell, speech (voice in its menu), pause the monitor (no loss, gui/guiMain/mon_freeze.py),
           pause the planner (DEV-Scheduler)
A service switch whose core API is not there yet is disabled and says so in its tooltip (SERVICES). The fourth group
'Services' of way C did not fit (427-548 px wide in the themes / languages / +10 % fonts, the tab has ~425).
RX echo moved to the channel tab, the status bars to the right-click menu of the tab row.

The groups stand side by side, at most 4 rows each: the tab is ~130 px high at 1280x720, nothing scrolls. The symbols at the top right
(✉⇄, DX) stay the display; these switches change things. N5: no switch sends, disconnects or deletes - FWD off ends
running forward sessions only through their normal end (DEV-BBS).
STATION ALARM: the DX alarm switch becomes the station alarm (sketch DEV-UserDB version 4, core DEV-Statistik);
until then it is the DX alarm of before - see the marker STATION_ALARM below.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from core.security import remote_lock
from gui.routing.common import Tooltip
from sound.popt_sound import SOUND

# compact rows: the themes pad check buttons differently (clam ~30 px a row) - the tab has ~130 px at 1280x720
CHECK_STYLE = 'SideGlobal.TCheckbutton'
ALERT_STYLE = 'GlbAlert.' + CHECK_STYLE
ALERT_SERVICES = ('sched', 'rlock')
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


# Services (GUI-103): (owner, object getter, state, on, off) - the core APIs come from their owners; names as
# proposed to them 22.12. (post GUI>SCHEDULER / NETROM / SECURITY), checked with hasattr: missing = switch disabled
def _ph(root):
    try:
        return root.get_PH_mainGUI()
    except Exception:
        return None


def _planner(root):
    """ DEV-Scheduler S4d: port_handler.get_scheduled_tasker().get_planner() """
    try:
        return _ph(root).get_scheduled_tasker().get_planner()
    except Exception:
        return None


def _routing(root):
    try:
        return _ph(root).get_routing_engine()
    except Exception:
        return None


def _sched_state(root):
    pl = _planner(root)
    return None if pl is None else pl.is_paused_all()


def _sched_set(root, on: bool):
    pl = _planner(root)
    ok, reason = (pl.pause_all if on else pl.resume_all)(by=BY)
    return '' if ok else str(reason)


def _route_state(root):
    eng = _routing(root)
    if getattr(eng, 'autoroute_on', None) is None:      # DEV-NetRom 289d8b36, not in every build yet
        return None
    return eng.autoroute_on()


def _route_set(root, on: bool):
    _routing(root).set_autoroute(on, by=BY)
    return ''


def _rlock_state(_root):
    return remote_lock.is_remote_locked()


def _rlock_set(_root, on: bool):
    if remote_lock.set_remote_locked(on, by=BY):
        return ''
    return remote_lock.lock_state().get('error') or 'not saved'


BY = 'gui'
SVC_KEYS = {'sched': 'gtab_glb_sched', 'route': 'gtab_glb_route', 'rlock': 'gtab_glb_rlock'}
# name: (owner, state(root) -> bool | None (no API), set(root, on) -> '' or the error)
SERVICES = {
    'sched':  ('DEV-Scheduler', _sched_state, _sched_set),
    'route':  ('DEV-NetRom', _route_state, _route_set),
    'rlock':  ('DEV-Security', _rlock_state, _rlock_set),
}


def service_state(root, name):
    """ True/False, None: the core API is not there (yet) """
    try:
        state = SERVICES[name][1](root)
    except Exception as ex:
        logger.warning(f"Global tab: {name} state: {ex!r}")
        return None
    return None if state is None else bool(state)


def set_service(root, name, on: bool) -> str:
    """ '' when switched, else the reason (shown to the user) """
    if service_state(root, name) is None:
        return 'n/a'
    try:
        return SERVICES[name][2](root, bool(on))
    except Exception as ex:
        logger.warning(f"Global tab: {name} switch: {ex!r}")
        return type(ex).__name__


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
        self.svc_vars = {name: tk.BooleanVar(parent, value=False) for name in SERVICES}
        self.svc_boxes = {}
        style = ttk.Style(parent)
        # 4 rows in ~130 px, also in 'classic' with +10 % fonts (its focus ring and border took 2-3 px a row)
        style.configure(CHECK_STYLE, padding=(1, 0), focusthickness=0, highlightthickness=0, borderwidth=0,
                        indicatormargin=(0, 0, 2, 0))
        style.configure(MENU_STYLE, padding=(2, 0))
        style.configure(ALERT_STYLE, foreground='#c00000')       # a brake / lock is on: red (DEV-Security)
        frame = ttk.Frame(parent)
        frame.pack(anchor='nw', padx=2, pady=0)
        self.frame = frame
        ops = self._group(frame, 0, 'gtab_glb_ops')
        station = self._group(frame, 1, 'gtab_glb_station')
        sound = self._group(frame, 2, 'gtab_glb_snd_pause')
        # Operation
        self.fwd_box = self._check(ops, self._tr('gtab_glb_fwd'), self.fwd_var, self._on_fwd)
        self._tip_row(self.fwd_box, 'gtab_glb_fwd_tip')
        self.dx_box = self._check(ops, self._tr('gtab_glb_dx'), self.dx_var, self._on_dx, info='gtab_glb_dx_tip',
                                  info_click=self._open_dx)
        self.block_box = self._check(ops, self._tr('gtab_glb_block'), self.block_var, self._on_block,
                                     info='gtab_glb_block_tip')
        # GUI-103: the four service switches share the three groups (a fourth group was 427-548 px wide, the tab
        # has ~425); short texts, the meaning in the tooltip
        self._svc(ops, 'rlock', 'gtab_glb_rlock', 'gtab_glb_rlock_tip')
        # Station
        self._check(station, self._tr('beacon'), root.setting_bake, side._chk_beacon)
        tracer, auto = self._pair(station, ('Tracer', root.setting_tracer, side._chk_tracer),
                                  ('Auto', root.setting_auto_tracer, side._chk_auto_tracer))
        Tooltip(auto, 'Auto-Tracer')
        auto.configure(state='disabled' if root.get_tracer() else 'normal')
        side._autotracer_chk_btn = auto
        # STATION_ALARM: switch point - becomes the station alarm (DEV-UserDB sketch v4, core DEV-Statistik)
        self._check(station, 'DX-Alarm', root.setting_dx_alarm, root.set_dx_alarm)
        self._svc(station, 'route', 'gtab_glb_route', 'gtab_glb_route_tip')
        # Sound and pauses
        self._pair(sound, ('Sound', root.setting_sound, side._chk_sound),
                   ('Bell', root.setting_noty_bell, root.set_noty_bell_active))
        self.speech_box = self._speech(sound)
        self.mon_box = self._check(sound, self._tr('gtab_glb_monp'), root.setting_mon_freeze, self._on_mon_pause)
        Tooltip(self.mon_box, self._mon_tip)
        self._svc(sound, 'sched', 'gtab_glb_sched', 'gtab_glb_sched_tip')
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

    def _pair(self, parent, first, second):
        """ two short switches in one row (frees a row for the service switches, GUI-103) """
        row = ttk.Frame(parent)
        row.pack(anchor='w', fill='x')
        boxes = []
        for text, var, command in (first, second):
            box = ttk.Checkbutton(row, text=text, variable=var, command=command, style=CHECK_STYLE)
            box.pack(side='left', padx=(2, 0))
            boxes.append(box)
        return boxes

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

    def _svc(self, parent, name, key, tip):
        box = self._check(parent, self._tr(key), self.svc_vars[name], lambda n=name: self._on_service(n))
        Tooltip(box, lambda: self._svc_tip(name, tip))
        self.svc_boxes[name] = box
        return box

    def _svc_tip(self, name, tip) -> str:
        text = self._tr(tip)
        if service_state(self._root, name) is None:
            return f"{text}\n{self._tr('gtab_glb_svc_missing').format(SERVICES[name][0])}"
        if name == 'rlock':
            st = remote_lock.lock_state()
            if st.get('locked') and st.get('since'):
                text += '\n' + self._tr('gtab_glb_rlock_since').format(
                    time.strftime('%d.%m. %H:%M', time.localtime(st['since'])), st.get('by', ''))
            if st.get('error'):
                text += '\n' + self._tr('gtab_glb_rlock_err').format(st['error'])
        return text

    def _mon_tip(self) -> str:
        freeze = getattr(self._root, 'mon_freeze', None)
        held = freeze.held if freeze is not None and freeze.frozen else 0
        tip = self._tr('gtab_glb_monp_tip')
        return f"{tip}\n{self._tr('gtab_glb_monp_held').format(held)}" if held else tip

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

    def _on_service(self, name):
        error = set_service(self._root, name, self.svc_vars[name].get())
        if error:
            self._report(self._tr('gtab_glb_svc_failed').format(self._tr(SVC_KEYS[name]), error))
        self.sync()

    def _report(self, text):
        try:
            self._root.sysMsg_to_monitor(text)
        except Exception as ex:
            logger.warning(f"Global tab: {ex!r}")

    def _on_mon_pause(self):
        try:
            self._root.set_mon_frozen(self._root.setting_mon_freeze.get())
        except Exception as ex:
            logger.warning(f"Global tab: monitor pause: {ex!r}")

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
        for name, box in self.svc_boxes.items():
            state = service_state(self._root, name)
            box.configure(state='disabled' if state is None else 'normal')
            if state is not None and state != self.svc_vars[name].get():
                self.svc_vars[name].set(state)
            if name in ALERT_SERVICES:
                box.configure(style=ALERT_STYLE if state else CHECK_STYLE)
        mon = getattr(self._root, 'mon_freeze', None)
        self.mon_box.configure(style=ALERT_STYLE if mon is not None and mon.frozen else CHECK_STYLE)
        return False
