"""
DX mode window (PRIO 53, X-G): switch the DX mode of the core by hand (X1).

Radio ports to choose (X2), maximum time (X7, 0 = none), Start / End, the state line and the
hint after a restart (X8), and (B8) the automatic start at a station alarm with its reasons, greyed
while the core cannot change it (no set_cfg before core 5acf2401). All logic and texts of the state live in automation/dx_mode_view.py
(Tk-free, tested); this window only shows them. Opened from the menu 'Network' through
ToplevelManager.open_window('dx_mode') (DEV-GUI). Small, fixed layout without scrolling.

Fern-GUI S2 (order 8, KOORDINATION>GUI-2-59): the core only through the facade - snapshot dx_state (state, automatic
start), commands dx.start(ports, max_min), dx.stop, dx.set_cfg(changes) and dx.ack_hint; their result comes as
job_done (filtered by job id, own subscription). The port list from the ports snapshot, maximum time and stored
ports from the config mirror. The texts stay those of automation/dx_mode_view.py: _StateDx gives it the snapshot in
the shape of the core's DxMode.status().
"""
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk

import automation.dx_mode_view as view
from cfg.logger_config import logger
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.ui_access import mirror_of
from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.ui_subscribe import subscribe_or_none

REFRESH_MS = 1000
JOB_POLL_MS = 100           # job_done of a button, looked for this often while one is open


class _StateDx:
    """ the dx_state snapshot in the shape automation/dx_mode_view reads from the core's DxMode (status(),
    was_active): end times back from the seconds left """

    def __init__(self, state: Mapping, clock=time.time):
        now = clock()
        left, tail = int(state.get('left_s') or 0), int(state.get('tail_left_s') or 0)
        self._status = {'ports': list(state.get('ports') or []), 'by': str(state.get('by') or ''),
                        'since': float(state.get('since') or 0), 'until': now + left if left else 0,
                        'tail_until': now + tail if tail else 0}
        self.was_active = float(state.get('was_active') or 0)

    def status(self) -> dict:
        return dict(self._status)


def auto_of(state):
    """ (can_set, on, reasons) of the automatic start from dx_state (as view.auto_state for the core) """
    if not state or not state.get('available'):
        return False, False, list(view.AUTO_REASONS_DEFAULT)
    got = {str(r).strip().lower() for r in state.get('auto_reasons') or ()}
    reasons = [r for r in view.AUTO_REASONS if r in got] or list(view.AUTO_REASONS_DEFAULT)
    return True, bool(state.get('auto')), reasons
WIN_SIZE = (460, 420)       # fixed; fits 1280x720 (B8: two rows more for the automatic start)


class DxModeWin(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, title='', size=WIN_SIZE, resizable=(False, False),
                         manager_attr='dx_mode_win')
        self.title(self._getTabStr('dx_win_title'))
        self._lang = self._gui_lang()
        get = getattr(root_win, 'get_ui_client', None)
        self._ui = get() if callable(get) else None             # None: no core (only 'not available')
        self._sub = subscribe_or_none(self._ui, self._on_ui_event, {'job_done'}, 'dx_mode_win')   # R66: closed core
        self._jobs = {}                 # job id -> (kind, args) of the buttons, until its job_done
        self._poll_id = None
        self._port_vars = {}
        self._auto_var = None
        self._reason_vars = {}
        self._auto_widgets = []
        self._after_id = None
        self._last = None
        self._hint_shown = False
        self._build()
        self._refresh()

    # ================================================================== build
    def _build(self):
        frm = ttk.Frame(self, padding=8)
        frm.pack(fill=tk.BOTH, expand=True)
        ttk.Label(frm, text=self._getTabStr('dx_info'), wraplength=440, justify=tk.LEFT).pack(anchor=tk.W)

        ports = ttk.LabelFrame(frm, text=self._getTabStr('dx_ports'), padding=4)
        ports.pack(fill=tk.X, pady=(8, 4))
        state = self._dx_state()
        cfg = self._dx_cfg(self._cfg())
        chosen = set((state or {}).get('ports') or [])
        cfg_ports = set()
        try:
            cfg_ports = {int(p) for p in (cfg.get('ports') or [])} if state else set()
        except (TypeError, ValueError) as ex:
            logger.debug(f"DX mode window: cfg ports: {ex!r}")
        port_ids = self._port_ids()
        col = 0
        for port_id, name, radio in view.radio_ports(port_ids, lambda p: self._cfg().get_port_CFG_fm_id(port_id=p)):
            var = tk.BooleanVar(value=radio and (port_id in chosen or port_id in cfg_ports))
            text = f"{port_id} {name}".strip()
            if not radio:
                text += f" ({self._getTabStr('dx_no_radio')})"
            cb = ttk.Checkbutton(ports, text=text[:26], variable=var, command=self._set_ports)
            if not radio:
                cb.state(['disabled'])
            cb.grid(row=col // 2, column=col % 2, sticky=tk.W, padx=4)
            self._port_vars[port_id] = (var, radio)
            col += 1

        Tooltip(ports, self._getTabStr('dx_ports_tip'))        # gap audit r53: the choice is stored
        row = ttk.Frame(frm)
        row.pack(fill=tk.X, pady=4)
        ttk.Label(row, text=self._getTabStr('dx_max_min')).pack(side=tk.LEFT)
        self._max_var = tk.StringVar(value=str(self._max_min(cfg)))
        ttk.Spinbox(row, from_=0, to=view.MAX_MIN_LIMIT, increment=30, width=6,
                    textvariable=self._max_var).pack(side=tk.LEFT, padx=6)

        self._build_auto(frm, state)

        btns = ttk.Frame(frm)
        btns.pack(fill=tk.X, pady=(6, 4))
        self._btn_start = ttk.Button(btns, text=self._getTabStr('dx_start'), command=self._start)
        self._btn_start.pack(side=tk.LEFT)
        self._btn_stop = ttk.Button(btns, text=self._getTabStr('dx_stop'), command=self._stop)
        self._btn_stop.pack(side=tk.LEFT, padx=6)

        self._state = tk.StringVar()
        ttk.Label(frm, textvariable=self._state, font=('TkDefaultFont', 11, 'bold')).pack(anchor=tk.W, pady=(4, 0))
        self._msg = tk.StringVar()
        ttk.Label(frm, textvariable=self._msg, wraplength=440, justify=tk.LEFT).pack(anchor=tk.W)

    def _build_auto(self, frm, state):
        """ B8: automatic start at a station alarm and its reasons (3 per row) """
        can_set, on, reasons = auto_of(state)
        box = ttk.LabelFrame(frm, text=self._getTabStr('dx_auto_frame'), padding=4)
        box.pack(fill=tk.X, pady=4)
        self._auto_var = tk.BooleanVar(value=on)
        cb = ttk.Checkbutton(box, text=self._getTabStr('dx_auto_on'), variable=self._auto_var,
                             command=self._set_auto)
        cb.grid(row=0, column=0, columnspan=3, sticky=tk.W)
        self._auto_widgets = [cb]
        for idx, reason in enumerate(view.AUTO_REASONS):
            var = tk.BooleanVar(value=reason in reasons)
            rcb = ttk.Checkbutton(box, text=self._getTabStr('dx_auto_r_' + reason)[:18], variable=var,
                                  command=self._set_auto)
            rcb.grid(row=1 + idx // 3, column=idx % 3, sticky=tk.W, padx=(12 if idx % 3 == 0 else 4, 4))
            self._reason_vars[reason] = var
            self._auto_widgets.append(rcb)
        self._auto_enable(can_set)

    def _auto_enable(self, can_set):
        on = bool(self._auto_var.get()) if self._auto_var is not None else False
        for idx, widget in enumerate(self._auto_widgets):
            ok = can_set and (idx == 0 or on)       # reasons only count with the switch on
            widget.state(['!disabled'] if ok else ['disabled'])

    # ================================================================== facade
    def _dx_state(self):
        """ the dx_state snapshot; None without a core or when it says no (window: 'not available') """
        if self._ui is None:
            return None
        try:
            state = self._ui.query('dx_state')
        except Exception as ex:
            logger.debug(f"DX mode window: dx_state not read: {ex!r}")
            return None
        # CORE>GUI-54: the local client hands snapshots frozen (MappingProxyType) - a Mapping, not a dict
        return state if isinstance(state, Mapping) and state.get('available') else None

    def _cfg(self):
        """ the config mirror of the main window (R65 S2: reading over the mirror, not POPT_CFG) """
        return mirror_of(self._root_win)

    @staticmethod
    def _dx_cfg(mirror) -> dict:
        try:
            cfg = mirror.get_dx_mode_cfg()
        except Exception as ex:
            logger.debug(f"DX mode window: cfg: {ex!r}")
            return {}
        return dict(cfg) if isinstance(cfg, Mapping) else {}

    @staticmethod
    def _max_min(cfg) -> int:
        try:
            value = int(cfg.get('max_min', view.MAX_MIN_DEFAULT))
        except (TypeError, ValueError):
            return view.MAX_MIN_DEFAULT
        return value if 0 <= value <= view.MAX_MIN_LIMIT else view.MAX_MIN_DEFAULT

    def _port_ids(self) -> list:
        if self._ui is None:
            return []
        try:
            return sorted(int(p) for p in (self._ui.query('ports') or {}))
        except Exception as ex:
            logger.debug(f"DX mode window: port list: {ex!r}")
            return []

    def _job(self, kind, name, **args):
        """ a command for a button; its result comes with job_done (_done) """
        if self._ui is None:
            self._msg.set(view.t('na', self._lang))
            return
        try:
            self._jobs[self._ui.call(name, **args)] = (kind, args)
        except Exception as ex:
            logger.warning(f"DX mode window: {name} refused: {ex}")
            self._done(kind, args, False, str(ex))
            return
        if self._poll_id is None:
            self._poll_id = self.after(JOB_POLL_MS, self._poll)

    def _poll(self):
        self._poll_id = None
        if self._sub is not None:
            self._sub.drain()
        if self._jobs:
            self._poll_id = self.after(JOB_POLL_MS, self._poll)

    def _on_ui_event(self, kind, fields):
        job = self._jobs.pop(fields.get('id'), None)
        if kind == 'job_done' and job is not None:
            self._done(job[0], job[1], bool(fields.get('ok')), str(fields.get('error') or ''))

    def _done(self, kind, args, ok, error):
        lang = self._lang
        if kind == 'start':
            if ok:
                pt = view._ports_text(args['ports'], lang)
                until = time.time() + args['max_min'] * 60 if args['max_min'] else 0
                self._msg.set(view.t('started', lang, pt, view._hhmm(until)) if until
                              else view.t('started_open', lang, pt))
            else:
                self._msg.set(view.t('not_started' if 'not started' in error else 'failed', lang))
        elif kind == 'stop':
            self._msg.set(view.t('stopped' if ok else 'not_active', lang))
        elif kind == 'ports':
            ports = args['changes']['ports']
            if not ok:
                self._msg.set(self._getTabStr('dx_ports_failed'))
            elif ports:
                self._msg.set(self._getTabStr('dx_ports_saved').format(view._ports_text(ports, lang)))
            else:
                self._msg.set(self._getTabStr('dx_ports_saved_none'))
        elif kind == 'auto':
            on = args['changes']['auto_on_dx_alarm']
            self._msg.set(self._getTabStr(('dx_auto_is_on' if on else 'dx_auto_is_off') if ok else 'dx_auto_failed'))
            if not ok:
                self._show_auto(self._dx_state())
        self._last = None
        self._refresh(reschedule=False)

    # ================================================================== actions
    def _show_auto(self, state):
        """ the automatic start as in force again (refused or failed) """
        can_set, on, now = auto_of(state)
        self._auto_var.set(on)
        for reason, var in self._reason_vars.items():
            var.set(reason in now)
        self._auto_enable(can_set)

    def _set_auto(self):
        """ B8: a click on the switch or a reason is stored at once (dx.set_cfg; at least one reason) """
        state = self._dx_state()
        if state is None:
            self._msg.set(self._getTabStr('dx_auto_na'))
            self._show_auto(state)
            return
        reasons = [r for r in view.AUTO_REASONS if r in {r for r, var in self._reason_vars.items() if var.get()}]
        if not reasons:
            self._msg.set(self._getTabStr('dx_auto_no_reason'))
            self._show_auto(state)
            return
        self._auto_enable(True)
        self._job('auto', 'dx.set_cfg', changes={'auto_on_dx_alarm': bool(self._auto_var.get()),
                                                 'auto_reasons': reasons})

    def chosen_ports(self) -> list:
        return sorted(p for p, (var, radio) in self._port_vars.items() if radio and var.get())

    def _set_ports(self):
        """ gap audit r53 (KOORDINATION>GUI-2-66 point 8): a click on a port stores the choice at once
        (dx_mode_cfg.ports via dx.set_cfg; none = the port of the last DX alarm) """
        if self._dx_state() is None:
            self._msg.set(view.t('na', self._lang))
            return
        self._job('ports', 'dx.set_cfg', changes={'ports': self.chosen_ports()})

    def _start(self):
        ports = self.chosen_ports()
        if self._dx_state() is None:
            self._msg.set(view.t('na', self._lang))
            return
        if not ports:
            self._msg.set(view.t('no_port', self._lang))
            return
        try:
            max_min = max(0, min(view.MAX_MIN_LIMIT, int(self._max_var.get())))
        except (TypeError, ValueError):
            max_min = view.MAX_MIN_DEFAULT
        self._job('start', 'dx.start', ports=ports, max_min=max_min)

    def _stop(self):
        if self._dx_state() is None:
            self._msg.set(view.t('na', self._lang))
            return
        self._job('stop', 'dx.stop')

    def _refresh(self, reschedule=True):
        state = self._dx_state()
        if state is None:
            state_line = (self._getTabStr('dx_na'), False, False)
        else:
            dx = _StateDx(state)
            line = view.status_long(dx, self._lang)
            state_line = (line or self._getTabStr('dx_off'), True, bool(line))     # start also adds ports
            hint = view.hint_line(dx, self._lang)
            if hint and not self._msg.get():
                self._msg.set(hint)
                self._hint_shown = True
        if state_line != self._last:                 # touch Tk only on a change
            self._last = state_line
            text, can_start, can_stop = state_line
            self._state.set(text)
            self._btn_start.state(['!disabled'] if can_start else ['disabled'])
            self._btn_stop.state(['!disabled'] if can_stop else ['disabled'])
        if reschedule:
            self._after_id = self.after(REFRESH_MS, self._refresh)

    def destroy_win(self):
        if self._hint_shown and self._ui is not None:     # seen: the hint is not shown again (X8)
            try:
                self._ui.call('dx.ack_hint')
            except Exception as ex:
                logger.debug(f"DX mode window: hint not acknowledged: {ex}")
            self._hint_shown = False
        for attr in ('_after_id', '_poll_id'):
            after_id = getattr(self, attr)
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass        # window already gone: nothing left to cancel
                setattr(self, attr, None)
        if self._sub is not None:
            self._ui.unsubscribe(self._sub)
            self._sub = None
        super().destroy_win()
