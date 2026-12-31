"""
PRIO 120 cut 3: the area Coordination of the BBS window (sketch SKIZZE_PRIO120_BBS_FENSTER.md, KOORDINATION>BBS-589),
a mixin of BBSWindow (window.py builds and asks the tab in front, every REFRESH_MS):

- WP: left the WP query at a forward partner (gui/bbs_gui/guiBBS_wp_ask.WpAskEmbed - the panel of the dialog 'WP
  query ...', bbs.wp_ask_state / start / cancel / restart; F5: Start and Restart grey while the box key wp_ask is
  off), the partners from the snapshot bbs.state. Right (f) the own WP updates per partner from bbs.netx_state
  'wp' (WP out mode, interval, last sent, last WP received, automatic query); 'Edit partner ...' opens the NETX
  dialog of the BBS settings for it - the same stored keys (F4), nothing doubled here.
- PoPT boxes: FWDNEG runs and results (bbs.fwdneg_status, fwdneg_model.status_rows), the step lines of the runs
  (bbs.fwdneg_log since_seq, the newest STEPS_KEPT) and the drafts (bbs.fwdneg_drafts). 'Negotiate ...' opens the
  dialog of the BBS settings (partner tab): start, one-time code and taking a draft stay there (the settings are
  not doubled, sketch "Die Einstellungen bleiben"). B39: 'Fixed routes ...' opens man_route_dlg.ManRouteDialog
  (bbs.man_routes / man_route_set / man_route_del, KOORDINATION>PLAN-AUTOMATION-57 E3: a dialog, no tab).

Read only here; nothing waits in the Tk thread.
"""
import time
import tkinter as tk
from collections.abc import Mapping
from tkinter import ttk

from gui.bbs_gui.bbs_settings import fwdneg_model as fm
from gui.bbs_gui.bbs_settings import partner_model as pm
from gui.bbs_gui.bbs_settings.guiBBS_Suggest import info_text
from gui.bbs_gui.bbs_window import model as bm
from gui.guiMain import ui_access

STEPS_KEPT = 200                # step lines of bbs.fwdneg_log the tab keeps (the core keeps 200)
WP_EVERY_S = 5.0                # the WP state at most this often (the dialog's REFRESH_MS)
RUNS_H = 6
TABLE_WP = 14                   # rows of the own WP updates (50 partners scroll in the table)
DRAFTS_H = 6


class CoordTabs:
    """ needs of the host: _tr, _ask(tab, query, done, **args), _table, _text, _put, _root_win, _pending """

    # ------------------------------------------------------------------ Coordination > WP
    def _build_wp(self, frame):
        from gui.bbs_gui.guiBBS_wp_ask import WpAskEmbed
        box = ttk.LabelFrame(frame, text=self._tr('bw_wp_query'), padding=4)
        box.pack(side=tk.LEFT, fill=tk.BOTH, padx=(0, 4))
        self._wp = WpAskEmbed(box, self._root_win, partners=self._wp_partners, on_netx=self._wp_out_came)
        self._wp.pack(fill=tk.BOTH, expand=True)
        self._wp_asked = 0.0
        out = ttk.LabelFrame(frame, text=self._tr('bw_wp_out'), padding=4)
        out.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar = self._wp_bar = ttk.Frame(out)
        bar.pack(fill=tk.X)
        self._wp_edit_btn = ttk.Button(bar, text=self._tr('bw_wp_edit'), command=self.open_netx)
        self._wp_edit_btn.pack(side=tk.LEFT)
        # Mac fit (aqua: a page has 1164 px at 1280): the table 560 px, the query left of it wraps at WP_WRAP
        self._wp_table = self._table(out, (('call', 'bw_c_partner', 85), ('kind', 'bw_c_box', 55),
                                           ('out', 'bw_c_wp_out', 70), ('interval', 'bw_c_interval', 80),
                                           ('last', 'bw_c_last', 95), ('rx', 'bw_c_rx', 95),
                                           ('auto', 'bw_c_ask_auto', 60)), height=TABLE_WP)
        self._wp_table.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        self._wp_table.tree.bind('<<TreeviewSelect>>', lambda _e: self._wp_buttons(), add='+')
        self._wp_table.tree.bind('<Double-1>', lambda _e: self.open_netx(), add='+')
        self._wp_buttons()

    def _wp_out_came(self, state):
        self._wp_table.set_rows(bm.wp_rows(state, self._tr))
        self._wp_buttons()
        self._loaded()

    def _wp_buttons(self):
        self._wp_edit_btn.state(['!disabled'] if self._wp_table.selected() else ['disabled'])

    def open_netx(self, call: str = ''):
        """ BBS settings > partner tab > 'NETX / WP ...' of the chosen partner (F4: the same stored keys) """
        call = call or self._wp_table.selected()
        tab = self._settings_tab() if call else None
        if tab is None:
            return None
        if call != getattr(tab, '_call', '') and (not tab._commit() or not tab._tree.exists(call)):
            return None             # an input error of the shown partner stays there; an unknown call: nothing
        if call != tab._call:
            tab._select(call)
        tab._netx()
        return tab._netx_win

    def _settings_tab(self):
        opener = getattr(getattr(self._root_win, 'toplevel_manager', None), 'open_settings_window', None)
        if not callable(opener):
            return None
        win = opener('pms_all_sett')
        tab = getattr(win, '_tab_list', {}).get('fwd_settings') if win is not None else None
        if tab is not None:
            win._tabControl.select(tab)
        return tab

    def _wp_partners(self) -> list:
        snap = ui_access.snapshot(self._root_win, 'bbs.state') or {}
        # GCV-37: the partners of a local snapshot are frozen (mappingproxy): Mapping, not dict
        return sorted({str(p.get('call') or '').upper() for p in snap.get('partners') or () if isinstance(p, Mapping)}
                      - {''})

    def _ask_wp(self):
        now = time.monotonic()
        if self._wp.busy() or now - self._wp_asked < WP_EVERY_S:
            return
        self._wp_asked = now
        self._wp.ask_state()

    # ------------------------------------------------------------------ Coordination > PoPT boxes
    def _build_boxes(self, frame):
        tr = self._tr
        bar = self._box_bar = ttk.Frame(frame)
        bar.pack(fill=tk.X)
        ttk.Button(bar, text=tr('bw_box_negotiate'), command=self.open_fwdneg).pack(side=tk.LEFT)
        ttk.Button(bar, text=tr('mr_button'), command=self.open_man_route).pack(side=tk.LEFT, padx=(6, 0))
        self._box_note = ttk.Label(bar, text='')
        self._box_note.pack(side=tk.LEFT, padx=8)
        pane = ttk.PanedWindow(frame, orient=tk.VERTICAL)
        pane.pack(fill=tk.BOTH, expand=True, pady=(4, 0))
        top = ttk.LabelFrame(pane, text=tr('bbs_fwdneg_runs'), padding=4)
        self._runs_table = self._table(top, (('call', 'bbs_p_col_call', 100), ('side', 'bbs_fwdneg_col_side', 60),
                                             ('state', 'bbs_fwdneg_col_state', 420),
                                             ('time', 'bbs_fwdneg_col_time', 130)), height=RUNS_H)
        self._runs_table.pack(fill=tk.BOTH, expand=True)
        self._runs_table.tree.bind('<<TreeviewSelect>>', lambda _e: self._show_steps(), add='+')
        pane.add(top, weight=1)
        low = ttk.Frame(pane)
        steps = ttk.LabelFrame(low, text=tr('bw_box_steps'), padding=4)
        steps.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 4))
        text_box, self._steps_text = self._text(steps, height=DRAFTS_H + 2)
        self._steps_text.configure(font='TkFixedFont', wrap=tk.NONE)
        text_box.pack(fill=tk.BOTH, expand=True)
        drafts = ttk.LabelFrame(low, text=tr('bw_box_drafts'), padding=4)
        drafts.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._drafts_table = self._table(drafts, (('call', 'bbs_p_col_call', 100), ('info', 'bw_c_text', 380)),
                                         height=DRAFTS_H)
        self._drafts_table.pack(fill=tk.BOTH, expand=True)
        pane.add(low, weight=1)
        self._box_status = {}
        self._run_rows = {}
        self._steps = []
        self._steps_seq = 0

    def _ask_boxes(self):
        self._ask('boxes_status', 'bbs.fwdneg_status', self._box_status_came)
        self._ask('boxes_steps', 'bbs.fwdneg_log', self._box_steps_came, since_seq=self._steps_seq)
        self._ask('boxes_drafts', 'bbs.fwdneg_drafts', self._box_drafts_came)

    def _box_status_came(self, value):
        self._box_status = value if isinstance(value, dict) else {}
        rows = fm.status_rows(self._box_status, self._tr)
        self._run_rows = {row['iid']: row for row in rows}
        self._runs_table.set_rows([(row['iid'], (row['call'], row['side'], row['state'], row['time']), ())
                                   for row in rows])
        self._show_steps()
        self._loaded()

    def _box_steps_came(self, value):
        value = value if isinstance(value, dict) else {}
        steps = [s for s in value.get('steps') or () if isinstance(s, dict)]
        last = value.get('last_seq')
        base = self._steps_seq
        if isinstance(last, int) and last < self._steps_seq:
            self._steps, base = [], 0   # the core started anew: its numbers begin again
        # only steps newer than the last one seen: an answer that repeats older ones adds nothing twice
        steps = [s for s in steps if not isinstance(s.get('seq'), int) or s['seq'] > base]
        self._steps = (self._steps + steps)[-STEPS_KEPT:]
        if isinstance(last, int):
            self._steps_seq = last
        self._show_steps()

    def _box_drafts_came(self, value):
        rows = pm.fwdneg_rows(value if isinstance(value, list) else [])
        seen, out = set(), []
        for row in rows:
            if row['call'] not in seen:
                seen.add(row['call'])
                out.append((row['call'], (row['call'], info_text(row, self._tr)), ()))
        self._drafts_table.set_rows(out)
        self._box_note.configure(text=self._tr('bw_box_none') if not out and not self._run_rows else '')

    def _show_steps(self):
        """ the step lines of the chosen run (its call and side), else of all runs; the chosen run's masked
            transcript when the core has no step line of it any more """
        iid = self._runs_table.selected()
        row = self._run_rows.get(iid) if iid else None
        lines = bm.step_lines(self._steps, row)
        if row is not None and not lines:
            lines = fm.transcript_lines(self._box_status, row['call'], row['side'])
        self._put(self._steps_text, '\n'.join(lines))

    def open_fwdneg(self):
        """ BBS settings > partner tab > 'Negotiate partner ...' (start, code, take a draft) """
        tab = self._settings_tab()
        if tab is None:
            return None
        tab._fwdneg()
        return tab._fwdneg_win

    def open_man_route(self, kind: str = '', value: str = ''):
        """ B39: the dialog 'Fixed routes ...' (one per window, lifted when open); kind/value fill its form """
        from gui.bbs_gui.bbs_window.man_route_dlg import ManRouteDialog
        dlg = getattr(self, '_route_win', None)
        try:
            if dlg is not None and dlg.winfo_exists():
                dlg.lift()
            else:
                dlg = self._route_win = ManRouteDialog(self)
        except tk.TclError:
            dlg = self._route_win = ManRouteDialog(self)
        if value:
            dlg.preset(kind or 'call', value)
        return dlg

    def _close_coord(self):
        if getattr(self, '_wp', None) is not None:
            self._wp.close()
        if getattr(self, '_route_win', None) is not None:
            self._route_win.close()

    def _coord_busy(self) -> bool:
        dlg = getattr(self, '_route_win', None)
        return (getattr(self, '_wp', None) is not None and self._wp.busy()) or (dlg is not None and dlg.busy())
