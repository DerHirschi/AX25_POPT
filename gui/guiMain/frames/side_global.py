"""Side frame, tab Global: quick switches in three groups (sketch accepted by the user 22.12.; the service switches,
RX echo to the Kanal tab and the status bars to the tab menu: KOORDINATION>GUI-103/106 - way C's fourth group did not
fit, the coordinator chose three groups).

Operation: FWD on (DEV-BBS set_fwd_enabled, saved), DX mode (core/dx_mode.py), block incoming connects (all ports),
           lock remote control for all connections (DEV-Security; lifting the lock asks first, R47 GUI-2-37)
Station:   beacon, tracer + auto tracer, DX alarm, RX echo (all ports, GUI-128)
Sound / pause: sound + bell, speech (voice in its menu), pause the planner (sched.pause_all); the monitor pause is
           under Monitor > Display since 23.12. (GUI-129, side_monitor.py). AutoRoute left the tab 23.12. (user,
           GUI-130/134): its main switch is under Routing > Configuration > Autorouting (DEV-NetRom).
A service switch whose core API is not there yet is disabled and says so in its tooltip (SERVICES). The fourth group
'Services' of way C did not fit (427-548 px wide in the themes / languages / +10 % fonts, the tab has ~425).
RX echo was in the channel tab 22.12.-23.12. (it is global: back here, GUI-128); the status bars are in the
right-click menu of the tab row.

The groups stand side by side, at most 4 rows each: the tab is ~130 px high at 1280x720, nothing scrolls. The symbols at the top right
(✉⇄, DX) stay the display; these switches change things. N5: no switch sends, disconnects or deletes - FWD off ends
running forward sessions only through their normal end (DEV-BBS).
STATION ALARM: the DX alarm switch becomes the station alarm (sketch DEV-UserDB version 4, core DEV-Statistik);
until then it is the DX alarm of before - see the marker STATION_ALARM below.
"""
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import messagebox, ttk

from cfg.logger_config import logger
from gui.guiMain import incoming_mode, sound_access
from gui.guiMain.incoming_mode import MODE_ALLOW, MODE_REJECT
from gui.guiMain.ui_access import channel_snap, core_call_result, core_call_then, core_query_then, snapshot
from gui.routing.common import Tooltip
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

# compact rows: the themes pad check buttons differently (clam ~30 px a row) - the tab has ~130 px at 1280x720
CHECK_STYLE = 'SideGlobal.TCheckbutton'
ALERT_STYLE = 'GlbAlert.' + CHECK_STYLE
ALERT_SERVICES = ('sched', 'rlock')
MENU_STYLE = 'SideGlobal.TMenubutton'
BLOCK_MODE = MODE_REJECT     # the quick switch rejects incoming connects (security center incoming mode, R43)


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


DX_WAIT_S = 3.0             # the switch waits this long for the result of dx.start / dx.stop
DX_SETTLE_S = 0.5           # after the result: until the snapshot dx_state shows it
VARIANT_EVERY_S = 10.0      # PRIO 184 (rest b1): text.variants asked again at most this often (and after an event)
VARIANT_QUERY = 'text.variants'
VARIANT_SET = 'text.variant_set'
VARIANT_CHARS = 5           # the menu button's width; a longer name is cut with '…' (the menu shows it whole)
VARIANT_STATIONS_MAX = 20   # submenus (as core/text_variant_ui_port.STATIONS_MAX)


def dx_of(root):
    """ S2: the snapshot dx_state, None when there is no DX mode (or no connection to the core) """
    state = snapshot(root, 'dx_state')
    return state if state and state.get('available') else None


def dx_active(dx) -> bool:
    return bool(dx.get('active')) if dx else False


def set_dx(root, on: bool, done) -> int:
    """ S2: command dx.start (the ports of the DX settings or of the DX alarm) / dx.stop; done(ok, error) when the
    core ran it. The job id, 0 when refused at once """
    return core_call_then(root, 'dx.start' if on else 'dx.stop', done)


# Services (GUI-103): (owner, object getter, state, on, off) - the core APIs come from their owners; names as
# proposed to them 22.12. (post GUI>SCHEDULER / NETROM / SECURITY), checked with hasattr: missing = switch disabled
def _sched_state(root):
    """ S2 (KOORDINATION>GUI-182): 'paused' of DEV-Scheduler's snapshot sched.next (CORE-103); None without a
        planner (start-up, headless) or an answer """
    snap = snapshot(root, 'sched.next')
    if not snap or not snap.get('available'):
        return None
    return bool(snap.get('paused'))


def _sched_set(root, on: bool, done=None):
    """ S2: command sched.pause_all (the core pauses / resumes with by='gui'): '' when sent - done(ok, error) when
        the core ran it - else the reason """
    sent = core_call_then(root, 'sched.pause_all', done or (lambda _ok, _error: None), on=bool(on))
    return '' if sent else 'refused'


def _rlock_info(root):
    """ R62b: security.icon 'remote_lock' {'locked', 'by', 'since', 'error'}; no answer: None """
    snap = snapshot(root, 'security.icon')
    lock = snap.get('remote_lock') if isinstance(snap, Mapping) else None
    return dict(lock) if isinstance(lock, Mapping) else None   # snapshots are frozen (MappingProxyType)


def _rlock_state(root):
    """ R62b: locked or not (fail closed in the core: an error is locked); no answer: None """
    lock = _rlock_info(root)
    return None if lock is None else lock.get('locked') is not False


def _rlock_set(root, on: bool, done=None):
    """ R62b: command security.remote_lock_set (the core switches, stores and audits it, by='gui'): '' when sent -
        done(ok, error) when the core ran it - else the reason """
    def answered(ok, error, result=None):
        result = result if isinstance(result, dict) else {}
        if ok and result.get('ok') and not result.get('stored'):
            error, ok = result.get('error') or 'not saved', False      # it applies, but not on disk
        elif ok and not result.get('ok'):
            error, ok = result.get('error') or 'refused', False
        (done or (lambda _ok, _error: None))(bool(ok), str(error or ''))
    sent = core_call_result(root, 'security.remote_lock_set', answered, on=bool(on))
    return '' if sent else 'refused'


BY = 'gui'
SVC_KEYS = {'sched': 'gtab_glb_sched', 'rlock': 'gtab_glb_rlock'}
# name: (owner, state(root) -> bool | None (no API), set(root, on, done) -> '' or the error); the switches of
# ASYNC_SERVICES are commands: '' = sent, done(ok, error) when the core ran it
ASYNC_SERVICES = ('sched', 'rlock')
SERVICES = {
    'sched':  ('DEV-Scheduler', _sched_state, _sched_set),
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


def set_service(root, name, on: bool, done=None) -> str:
    """ '' when switched (sent, for ASYNC_SERVICES: done(ok, error) follows), else the reason (shown to the user) """
    if service_state(root, name) is None:
        return 'n/a'
    try:
        return SERVICES[name][2](root, bool(on), done)
    except Exception as ex:
        logger.warning(f"Global tab: {name} switch: {ex!r}")
        return type(ex).__name__


def block_state(_root=None):
    """ True: the stored global incoming mode takes no new connects (security center, R43); None: not readable
        (R62b: the switch is disabled then, it shows neither open nor closed) """
    mode = incoming_mode.current_mode(_root)
    if mode == incoming_mode.MODE_UNKNOWN:
        return None
    return mode != MODE_ALLOW


# ===================================================================== Tk
# PRIO 184 (rest b1): the variant menu button without vertical padding - the 4th row of its group must not make the
# tab higher than 130 with clam and 10 % wider fonts (test_gui_side_pages)
VARIANT_STYLE = 'SideVariant.TMenubutton'


def _short_name(name: str) -> str:
    return name if len(name) <= VARIANT_CHARS else name[:VARIANT_CHARS - 1] + '…'


def _variant_entry(one) -> dict:
    """ one station of the answer of text.variants, cleaned: {call, variants, active, origin} """
    names = [str(n) for n in one.get('variants') or () if isinstance(n, str)]
    active = str(one.get('active') or '')
    if active and active not in names:
        names.append(active)            # set by the CLI with no variants configured
    return {'call': str(one.get('call') or ''), 'variants': names, 'active': active,
            'origin': str(one.get('origin') or '')}


def _variant_style(widget):
    try:
        ttk.Style(widget).configure(VARIANT_STYLE, padding=(1, -1, 1, -1))
    except tk.TclError:     # the window is gone: no style needed
        pass


class GlobalTab:
    def __init__(self, parent, side, root):
        self._side = side
        self._root = root
        self._tr = side._getTabStr
        self.fwd_var = tk.BooleanVar(parent, value=True)
        self.dx_var = tk.BooleanVar(parent, value=False)
        self.block_var = tk.BooleanVar(parent, value=False)
        self.svc_vars = {name: tk.BooleanVar(parent, value=False) for name in SERVICES}
        self._svc_wait = {}                 # name -> monotonic time until which sync leaves the switch (commands)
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
        self.tracer_box = tracer
        Tooltip(auto, 'Auto-Tracer')
        auto.configure(state='disabled' if root.get_tracer() else 'normal')
        side._autotracer_chk_btn = auto
        # STATION_ALARM: switch point - becomes the station alarm (DEV-UserDB sketch v4, core DEV-Statistik)
        self._check(station, 'DX-Alarm', root.setting_dx_alarm, root.set_dx_alarm)
        # RX echo works on all ports (user 23.12., KOORDINATION>GUI-128: it stood under CH > switches). Its own row:
        # beside the beacon the tab was up to 7 px too wide (vps, alt/classic +10 %, FR/CZ/IT)
        self.rx_echo_box = self._check(station, 'RX-Echo', root.setting_rx_echo, side._set_rx_echo)
        Tooltip(self.rx_echo_box, self._tr('gtab_glb_rxecho_tip'))
        # Sound and pauses
        self._pair(sound, ('Sound', root.setting_sound, side._chk_sound),
                   ('Bell', root.setting_noty_bell, root.set_noty_bell_active))
        self.speech_box = self._speech(sound)
        self._svc(sound, 'sched', 'gtab_glb_sched', 'gtab_glb_sched_tip')
        # PRIO 184 (rest b1): the active station text variant - the 4th row of this group (the others are full)
        self._variant = {'call': '', 'variants': [], 'active': '', 'origin': '', 'all': [], 'asked': 0.0, 'seq': -1,
                         'busy': False}
        self.variant_box = self._variant_row(sound)
        # N131 M4 e (gui/gui_modules.OWNER['global']): the rows of switches whose module is hidden
        self._module_rows = {'fwd_on': self.fwd_box.master, 'dx_mode': self.dx_box.master,
                             'tracer': tracer.master, 'auto_tracer': tracer.master,
                             'rx_echo': self.rx_echo_box.master}
        self._row_order = {}            # group -> its rows in the built order (shown again in place)
        self._rows_off = set()
        self.sync()

    def set_module_switches_off(self, keys):
        """ N131 M4 e (gui_modules.off_keys('global', cfg)): the switches of hidden GUI modules leave the tab -
        only the view: their state stays and works on (FWD, tracer, DX mode, RX echo run in the core). Sound,
        language, beacon, bell and DX alarm are 'term': always shown """
        rows = {self._module_rows[k] for k in set(keys or ()) if k in self._module_rows}
        if rows == self._rows_off:
            return
        self._rows_off = rows
        for row in set(self._module_rows.values()):
            group = row.master
            if group not in self._row_order:
                self._row_order[group] = list(group.pack_slaves())
        for group, order in self._row_order.items():
            for row in order:
                row.pack_forget()
            for row in order:
                if row not in rows:
                    row.pack(anchor='w', fill='x')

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
                             command=self._root.set_google_voice)
        # PRIO 193 (user 29.12., GUI-2-146): the voice of the local engine - Settings > General > speech output
        menu.add_separator()
        menu.add_command(label=self._tr('vc_menu'), command=self._open_voice_dialog)
        # R63 S2: gTTS installed comes from the snapshot sound.state (before: SOUND.is_gTTS()), asked again on
        # every opening - at start-up the snapshot may not be there yet
        menu.configure(postcommand=lambda: self._voice_menu_state(menu))
        self._voice_menu_state(menu)
        btn['menu'] = menu
        btn.pack(side='left', padx=(2, 0))
        # GUI-195: say before the choice that the Google voice sends the spoken texts to Google
        Tooltip(btn, f"{self._tr('gtab_glb_voice_tip')}\n{self._tr('gtab_glb_voice_google')}")
        return box

    def _variant_row(self, parent):
        """ PRIO 184 (rest b1, KOORDINATION GUI-602): 'Text' and a menu button with the active variant of the
        channel's own station (else the main station). Its menu: auto and the variants, a check at the active one;
        with several own stations one submenu per station. The same switch as TEXT VAR <name>|AUTO. Disabled until
        the core answered (a remote viewer: never) """
        row = ttk.Frame(parent)
        row.pack(anchor='w', fill='x')
        label = ttk.Label(row, text=self._tr('gtab_glb_var'))
        label.pack(side='left', padx=(4, 2))
        self.variant_var = tk.StringVar(row, value=self._tr('gtab_glb_var_auto'))
        self._variant_vars = {}                  # station -> StringVar of its radio entries ('' = auto)
        _variant_style(row)
        button = ttk.Menubutton(row, textvariable=self.variant_var, state='disabled', width=VARIANT_CHARS,
                                style=VARIANT_STYLE)
        self.variant_menu = tk.Menu(button, tearoff=False)
        button.configure(menu=self.variant_menu)
        button.pack(side='left', padx=(0, 2))
        button.bind('<<ThemeChanged>>', lambda _e: _variant_style(row), add='+')      # a style is per theme
        for widget in (label, button):
            Tooltip(widget, self._variant_tip)
        return button

    def _variant_tip(self) -> str:
        v = self._variant
        auto = self._tr('gtab_glb_var_auto')
        text = self._tr('gtab_glb_var_tip')
        for one in v['all']:
            origin = self._tr('gtab_glb_var_by_' + one['origin']) if one['origin'] else ''
            text += '\n' + self._tr('gtab_glb_var_now').format(call=one['call'], variant=one['active'] or auto)
            if one['active'] and origin:
                text += f' ({origin})'
        return text

    def _variant_call(self) -> str:
        row = channel_snap(self._root, getattr(self._root, 'channel_index', 0)) or {}
        return str(row.get('my_call') or '')

    def _ask_variants(self, force=False):
        v = self._variant
        seq = getattr(self._root, 'text_variant_seq', 0)
        call = self._variant_call()
        now = time.monotonic()
        if v['busy'] or (not force and seq == v['seq'] and call == v.get('asked_call')
                         and now - v['asked'] < VARIANT_EVERY_S):
            return
        v.update(asked=now, seq=seq, asked_call=call, busy=True)
        job = core_query_then(self._root, VARIANT_QUERY, self._variants_answer, call=call)
        if job == 0:
            v['busy'] = False
            self._variant_show(None)

    def _variants_answer(self, ok, _error, answer):
        self._variant['busy'] = False
        self._variant_show(answer if ok and isinstance(answer, Mapping) else None)

    def _variant_show(self, answer):
        v = self._variant
        auto = self._tr('gtab_glb_var_auto')
        try:
            if answer is None:
                self.variant_box.configure(state='disabled')
                self.variant_var.set(auto)
                self.variant_menu.delete(0, 'end')
                v.update(call='', variants=[], active='', origin='', all=[])
                return
            stations = [_variant_entry(one) for one in (answer.get('all') or [answer])[:VARIANT_STATIONS_MAX]
                        if isinstance(one, Mapping) and one.get('call')]
            here = _variant_entry(answer)
            v.update(here, all=stations)
            self.variant_var.set(_short_name(here['active']) if here['active'] else auto)
            self._variant_menu_build(stations)
            usable = any(one['variants'] for one in stations)
            self.variant_box.configure(state='normal' if usable else 'disabled')
        except tk.TclError:
            pass                                # the main window closes

    def _variant_menu_build(self, stations):
        auto = self._tr('gtab_glb_var_auto')
        menu = self.variant_menu
        menu.delete(0, 'end')
        for child in list(menu.winfo_children()):
            child.destroy()
        self._variant_vars = {}
        for one in stations:
            var = tk.StringVar(menu, value=one['active'])
            self._variant_vars[one['call']] = var
            if len(stations) == 1:
                target = menu
            else:
                target = tk.Menu(menu, tearoff=False)
                menu.add_cascade(label=self._tr('gtab_glb_var_now').format(call=one['call'],
                                                                           variant=one['active'] or auto),
                                 menu=target)
            for name in ['', *one['variants']]:
                target.add_radiobutton(label=name or auto, value=name, variable=var,
                                       command=lambda c=one['call'], n=name: self._on_variant(c, n))

    def _on_variant(self, call, name):
        """ an entry of the menu: the variant name of an own station, '' = auto """
        v = self._variant
        now = next((one['active'] for one in v['all'] if one['call'] == call), None)
        if now is None or name == now:
            return

        def done(ok, error=''):
            if not ok:
                self._report(self._tr('gtab_glb_svc_failed').format(self._tr('gtab_glb_var'), error or 'refused'))
            self._ask_variants(force=True)
        if not core_call_then(self._root, VARIANT_SET, done, call=call, variant=name):
            self._ask_variants(force=True)

    def _open_voice_dialog(self):
        from gui.settings.speech_block import open_speech_settings
        return open_speech_settings(self._root)

    def _voice_menu_state(self, menu):
        """ the Google voice can be chosen only with gTTS installed at the core """
        ok = sound_access.state(self._root)['gtts_ok']
        menu.entryconfigure(1, state='normal' if ok else 'disabled')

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
            st = _rlock_info(self._root) or {}
            if st.get('locked') and st.get('since'):
                text += '\n' + self._tr('gtab_glb_rlock_since').format(
                    date_fmt.strftime('%d.%m. %H:%M', time.localtime(st['since'])), st.get('by', ''))
            if st.get('error'):
                text += '\n' + self._tr('gtab_glb_rlock_err').format(st['error'])
        return text

    # ---------------------------------------------------------------- actions
    def _on_fwd(self):
        if not set_fwd(bbs_of(self._side), self.fwd_var.get()):
            self.sync()

    def _on_dx(self):
        on = self.dx_var.get()
        if set_dx(self._root, on, self._dx_done):
            self._dx_wait = time.monotonic() + DX_WAIT_S        # the switch keeps its place until the core answers
            return
        if on:
            self._open_dx()
        self.sync()

    def _dx_done(self, ok: bool, _error: str):
        if ok:
            # done; the snapshot dx_state follows in the next core round - until then the switch stays
            self._dx_wait = time.monotonic() + DX_SETTLE_S
            return
        self._dx_wait = 0.0
        if self.dx_var.get():
            self._open_dx()     # nothing started (no radio port in the DX settings): the window says why
        self.sync()

    def _open_dx(self):
        try:
            self._root.toplevel_manager.open_window('dx_mode')
        except Exception as ex:
            logger.warning(f"Global tab: DX window: {ex!r}")

    def _on_service(self, name):
        if name == 'rlock' and not self.svc_vars[name].get() and service_state(self._root, name) \
                and not self._ask(self._tr(SVC_KEYS[name]), self._tr('gtab_glb_rlock_ask')):
            self.svc_vars[name].set(True)       # R47 (KOORDINATION>GUI-2-37): lifting the lock asks first
            return
        error = set_service(self._root, name, self.svc_vars[name].get(),
                            done=lambda ok, err: self._svc_done(name, ok, err))
        if error:
            self._report(self._tr('gtab_glb_svc_failed').format(self._tr(SVC_KEYS[name]), error))
        elif name in ASYNC_SERVICES:
            self._svc_wait[name] = time.monotonic() + DX_WAIT_S     # the switch keeps its place until the answer
            return
        self.sync()

    def _svc_done(self, name: str, ok: bool, error: str):
        """ the core ran the command of a service switch (sched.pause_all) """
        if ok:
            self._svc_wait[name] = time.monotonic() + DX_SETTLE_S  # the snapshot follows in the next core round
            return
        self._svc_wait[name] = 0.0
        self._report(self._tr('gtab_glb_svc_failed').format(self._tr(SVC_KEYS[name]), error or 'refused'))
        self.sync()

    def _ask(self, title, text) -> bool:
        return messagebox.askyesno(title, text, default='no', parent=self.frame)

    def _report(self, text):
        try:
            self._root.sysMsg_to_monitor(text)
        except Exception as ex:
            logger.warning(f"Global tab: {ex!r}")

    def _on_block(self):
        try:
            self._root.set_incoming_mode(BLOCK_MODE if self.block_var.get() else MODE_ALLOW)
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
        if time.monotonic() >= getattr(self, '_dx_wait', 0.0) and dx_active(dx) != self.dx_var.get():
            self.dx_var.set(dx_active(dx))
        blocked = block_state(self._root)
        # R62b: not readable - disabled and half set (ttk 'alternate'): neither open nor closed
        self.block_box.state(['disabled', 'alternate'] if blocked is None else ['!disabled', '!alternate'])
        if blocked is not None and blocked != self.block_var.get():
            self.block_var.set(blocked)
        for name, box in self.svc_boxes.items():
            state = service_state(self._root, name)
            box.configure(state='disabled' if state is None else 'normal')
            waiting = time.monotonic() < self._svc_wait.get(name, 0.0)
            if state is not None and state != self.svc_vars[name].get() and not waiting:
                self.svc_vars[name].set(state)
            if name in ALERT_SERVICES:
                box.configure(style=ALERT_STYLE if state else CHECK_STYLE)
        self._ask_variants()
        return False
