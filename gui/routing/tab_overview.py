"""Tab 'Overview': is everything all right? Status lights and link schematic (same widget as
in the side frame), latest changes and current problems."""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing.common import LogText, fmt_clock, palette
from gui.routing.status_model import HANG_SEC, DROP_WINDOW, hang_sec, link_state
from gui.routing.status_view import RoutingStatusView


class OverviewTab(ttk.Frame):
    parts = ('status', 'peers', 'circuits', 'changes', 'ip')

    def __init__(self, master, window):
        super().__init__(master)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._win = window
        s = self._getTabStr
        pane = ttk.PanedWindow(self, orient=tk.HORIZONTAL)
        pane.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
        left = ttk.Frame(pane)
        self.status = RoutingStatusView(left, on_select=self._select, height=24)
        self.status.pack(fill=tk.BOTH, expand=True)
        right = ttk.Frame(pane)
        self._hang = HANG_SEC
        legend = ttk.Label(right, text=s('rt_ov_legend').format(hang=HANG_SEC, drop=DROP_WINDOW),
                           wraplength=500, justify=tk.LEFT)
        legend.pack(side=tk.BOTTOM, fill=tk.X, pady=(6, 0))
        self._legend = legend
        legend.bind('<Configure>', lambda e: legend.configure(wraplength=max(200, e.width - 8)))
        ttk.Label(right, text=s('rt_ov_problems')).pack(anchor='w')
        self._problems = LogText(right, height=8)
        self._problems.pack(fill=tk.BOTH, expand=False, pady=(0, 6))
        ttk.Label(right, text=s('rt_ov_changes')).pack(anchor='w')
        self._changes = LogText(right, height=16, max_lines=500)
        self._changes.pack(fill=tk.BOTH, expand=True)
        pane.add(left, weight=2)
        pane.add(right, weight=3)
        self._last_change = 0.0

    def _select(self, area, key):
        mapping = {'engine': ('operation', 'links'), 'links': ('operation', 'links'),
                   'circuits': ('operation', 'circuits'), 'bridge': ('config', 'config'),
                   'ip': ('ip', 'ip'), 'overview': ('operation', 'overview')}
        target = mapping.get(area)
        if target:
            self._win.show(*target, select=key)

    def update_snapshot(self, snap: dict):
        self.status.update_snapshot(snap)
        if hang_sec(snap) != self._hang:            # parameter cir_hang changed
            self._hang = hang_sec(snap)
            self._legend.configure(text=self._getTabStr('rt_ov_legend').format(hang=self._hang, drop=DROP_WINDOW))
        lines = []
        for ts, kind, text in snap.get('changes', []):
            if ts <= self._last_change:
                continue
            self._last_change = ts
            lines.append((f'{fmt_clock(ts)} {kind:<6} {text}', 'off' if kind == 'cfg' else ''))
        self._changes.append(lines)
        self._problems.set_text('\n'.join(self._problem_lines(snap)) or self._getTabStr('rt_ov_no_problems'))

    def _problem_lines(self, snap: dict) -> list:
        s = self._getTabStr
        result = []
        state_keys = {'down': 'rt_state_down', 'connecting': 'rt_state_connecting'}
        for peer in snap.get('peers', []):
            if not peer.get('enabled', True):
                continue
            state = link_state(peer)
            text = peer.get('last_error') or ''
            if state in state_keys and not peer.get('on_demand'):
                text = f"{s(state_keys[state])}{'  ' + text if text else ''}"
            if text:
                result.append(f"{peer['call']}: {text}")
        ip = snap.get('ip') or {}
        rejected = [a for a in ip.get('announcements', []) if not a.get('used')]
        if rejected:
            result.append(s('rt_ov_ip_rejected').format(num=len(rejected)))
        drops = ip.get('drops', [])
        if drops:
            last = drops[-1]
            result.append(s('rt_ov_ip_drops').format(num=len(drops), reason=last.get('reason', ''),
                                                    time=fmt_clock(last.get('time', 0))))
        kernel = ip.get('kernel', {})
        if kernel.get('error') and kernel.get('error') != 'disabled':
            result.append(f"{s('rt_ip_kernel')}: {kernel['error']}")
        return result
