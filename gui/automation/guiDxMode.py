"""
DX mode window (PRIO 53, X-G): switch the DX mode of the core by hand (X1).

Radio ports to choose (X2), maximum time (X7, 0 = none), Start / End, the state line and the
hint after a restart (X8). All logic and texts of the state live in automation/dx_mode_view.py
(Tk-free, tested); this window only shows them. Opened from the menu 'Network' through
ToplevelManager.open_window('dx_mode') (DEV-GUI). Small, fixed layout without scrolling.
"""
import tkinter as tk
from tkinter import ttk

from automation import dx_mode_view as view
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.guiToplevelBase import PoPTToplevel

REFRESH_MS = 1000


class DxModeWin(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, title='', size=(460, 330), resizable=(False, False),
                         manager_attr='dx_mode_win')
        self.title(self._getTabStr('dx_win_title'))
        self._lang = view.gui_lang()
        self._ph = None
        try:
            self._ph = root_win.get_PH_mainGUI()
        except Exception as ex:
            logger.debug(f"DX mode window: no port handler: {ex!r}")
        self._port_vars = {}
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
        dx = self._dx()
        chosen = set((view._status(dx).get('ports') or []))
        cfg_ports = set()
        try:
            cfg_ports = {int(p) for p in (dx.cfg().get('ports') or [])} if dx is not None else set()
        except Exception as ex:
            logger.debug(f"DX mode window: cfg ports: {ex!r}")
        port_ids = []
        try:
            port_ids = list(self._ph.get_all_port_ids()) if self._ph is not None else []
        except Exception as ex:
            logger.debug(f"DX mode window: port list: {ex!r}")
        col = 0
        for port_id, name, radio in view.radio_ports(port_ids, lambda p: POPT_CFG.get_port_CFG_fm_id(port_id=p)):
            var = tk.BooleanVar(value=radio and (port_id in chosen or port_id in cfg_ports))
            text = f"{port_id} {name}".strip()
            if not radio:
                text += f" ({self._getTabStr('dx_no_radio')})"
            cb = ttk.Checkbutton(ports, text=text[:26], variable=var)
            if not radio:
                cb.state(['disabled'])
            cb.grid(row=col // 2, column=col % 2, sticky=tk.W, padx=4)
            self._port_vars[port_id] = (var, radio)
            col += 1

        row = ttk.Frame(frm)
        row.pack(fill=tk.X, pady=4)
        ttk.Label(row, text=self._getTabStr('dx_max_min')).pack(side=tk.LEFT)
        self._max_var = tk.StringVar(value=str(view.max_min_of(dx)))
        ttk.Spinbox(row, from_=0, to=view.MAX_MIN_LIMIT, increment=30, width=6,
                    textvariable=self._max_var).pack(side=tk.LEFT, padx=6)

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

    # ================================================================== actions
    def _dx(self):
        return view.get_dx(self._ph)

    def _start(self):
        ports = [p for p, (var, radio) in self._port_vars.items() if radio and var.get()]
        ok, text = view.start(self._dx(), ports, self._max_var.get(), self._lang)
        self._msg.set(text)
        self._last = None
        self._refresh(reschedule=False)

    def _stop(self):
        ok, text = view.stop(self._dx(), self._lang)
        self._msg.set(text)
        self._last = None
        self._refresh(reschedule=False)

    def _refresh(self, reschedule=True):
        dx = self._dx()
        if dx is None:
            state = (self._getTabStr('dx_na'), False, False)
        else:
            line = view.status_long(dx, self._lang)
            active = bool(line)
            state = (line or self._getTabStr('dx_off'), True, active)     # start also adds ports
            hint = view.hint_line(dx, self._lang)
            if hint and not self._msg.get():
                self._msg.set(hint)
                self._hint_shown = True
        if state != self._last:                      # touch Tk only on a change
            self._last = state
            text, can_start, can_stop = state
            self._state.set(text)
            self._btn_start.state(['!disabled'] if (dx is not None and can_start) else ['disabled'])
            self._btn_stop.state(['!disabled'] if can_stop else ['disabled'])
        if reschedule:
            self._after_id = self.after(REFRESH_MS, self._refresh)

    def destroy_win(self):
        if self._hint_shown:                         # seen: the hint is not shown again (X8)
            view.ack_hint(self._dx())
            self._hint_shown = False
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass        # window already gone: nothing left to cancel
            self._after_id = None
        super().destroy_win()
