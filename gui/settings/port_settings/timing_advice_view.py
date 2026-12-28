"""
Port settings, AX.25 inner tab of a Dire Wolf port: frame "Timing proposal" (P99 (2), DEV-Direwolf; coordination
28.12.: a plain frame in an existing view, no new tab, no scroll).

Shows one line of core.ext_process.timing_advice (ext.timing_advice of the core, asked every
POLL_MS with after() in the Tk thread): the first proposal (then hints), the others behind "+n"; a one-line
summary otherwise. A value already put into the form is left out, so the next one shows. "apply" only
puts the value into the field of this form (txd, t1_min, maxframe) - the sysop stores it with "Save" as any other
value, nothing is set behind his back. A row for a value of another window (KISS settings) or with its automatic
on has no button. All decisions in timing_advice (Tk-free); this file only draws.
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from core.ext_process.timing_advice import STATE_NO_DATA, STATE_PROPOSE, advise, shown_rows, summary
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import core_link

POLL_MS = 5000
WRAP = 560              # below the AX.25 group: its width


def row_values(row) -> str:
    """ '3000 → 4500', or for a hint without a value only the current one """
    if row['proposed'] is None:
        return str(row['current'])
    return f"{row['current']} → {row['proposed']}"


def row_line(get, row) -> str:
    """ 'T1 at least: 3000 → 4500' """
    return get('dw_adv_k_' + row['key']) + ': ' + row_values(row)


def row_tip(get, row) -> str:
    b = row.get('basis') or {}
    lines = [get(f"dw_{row['why']}")]
    if b.get('n'):
        lines.append(get('dw_adv_basis').format(b.get('n'), b.get('median', '-'), b.get('p95', '-')))
    return '\n'.join(lines)


def can_apply(row, fields) -> bool:
    return (row['state'] == STATE_PROPOSE and not row['auto'] and row['field'] is not None
            and row['field'] in fields and row['proposed'] is not None)


class TimingAdviceView:
    def __init__(self, parent, tab):
        self._tab = tab
        self._get = tab._get
        self._alive = True
        self._after = None
        self._last = None
        self.frame = ttk.LabelFrame(parent, text=self._get('dw_adv_grp'), padding=(6, 2))
        self.frame.columnconfigure(0, weight=1)
        self._lines = ttk.Frame(self.frame)
        self._lines.grid(row=0, column=0, sticky='we')
        info_icon(self.frame, self._get('dw_adv_info')).grid(row=0, column=1, sticky='ne', padx=(6, 0))
        if not getattr(tab, '_remote', False):      # the automatic is set at the core's computer only
            ttk.Button(self.frame, text=self._get('dw_auto_btn'), command=self._open_auto
                       ).grid(row=0, column=2, sticky='ne', padx=(6, 0))
        self._poll()

    def _port(self):
        return self._tab.port_setting.get('parm_PortNr', -1)

    def _answer(self):
        port = self._port()
        if not isinstance(port, int) or port < 0:
            return None
        win = getattr(self._tab, '_main_cl', None)
        answer = core_link.query(win, 'ext.timing_advice', port=port)
        return answer if isinstance(answer, dict) else None

    def _poll(self):
        if not self._alive:
            return
        try:
            self._render(self._answer())
        except tk.TclError:
            self._alive = False
        except Exception as ex:
            logger.error(f"Timing advice view: {ex!r}", exc_info=True)
        if self._alive:
            try:
                self._after = self.frame.after(POLL_MS, self._poll)
            except tk.TclError:
                self._alive = False

    def _pending(self, rows):
        """ proposals and hints, a value already put into the form ("apply") left out: the next one shows """
        fields = getattr(self._tab, '_vars', {}) or {}
        out = []
        for row in shown_rows(rows, len(rows)):
            var = fields.get(row['field']) if row['field'] else None
            try:
                if var is not None and row['proposed'] is not None and str(var.get()).strip() == str(row['proposed']):
                    continue
            except tk.TclError:
                pass            # the field is gone (tab rebuilt): show the row
            out.append(row)
        return out

    def _render(self, answer):
        # no answer (no core yet): the rows of the form's values, all without data
        rows = list(answer.get('rows') or ()) if answer else advise(dict(self._tab.port_setting), None)
        shown = self._pending(rows)
        key = (bool(answer and answer.get('txc')), [(r['key'], r['state'], r['current'], r['proposed'])
                                                    for r in shown], len(rows))
        if key == self._last:
            return
        self._last = key
        for child in self._lines.winfo_children():
            child.destroy()
        if not shown:
            if answer is not None and not answer.get('txc') and rows:
                text = self._get('dw_adv_no_txc')
            else:
                count = summary(rows)
                text = self._get('dw_adv_none').format(len(rows) - count[STATE_NO_DATA], len(rows))
            ttk.Label(self._lines, text=text, wraplength=WRAP, justify='left').grid(row=0, column=0, sticky='w')
            return
        # one line (settings without scroll): the most important row, the others behind "+n"
        row, rest = shown[0], shown[1:]
        label = ttk.Label(self._lines, text=row_line(self._get, row))
        label.grid(row=0, column=0, sticky='w')
        Tooltip(label, row_tip(self._get, row))
        fields = getattr(self._tab, '_vars', {}) or {}
        if can_apply(row, fields):
            widget = ttk.Button(self._lines, text=self._get('dw_adv_btn'), command=lambda r=row: self._apply(r))
        elif row['auto']:
            widget = ttk.Label(self._lines, text=self._get('dw_adv_auto_on'))
        elif row['field'] is None and row['proposed'] is not None:
            widget = ttk.Label(self._lines, text=self._get('dw_adv_other_win'))
        else:
            widget = None
        if widget is not None:
            widget.grid(row=0, column=1, sticky='w', padx=(8, 0))
        if rest:
            more = ttk.Label(self._lines, text=f"+{len(rest)}")
            more.grid(row=0, column=2, sticky='w', padx=(8, 0))
            Tooltip(more, '\n'.join(row_line(self._get, r) for r in rest))

    def _apply(self, row):
        """ into the form only; "Save" stores it (local, as every value of this window) """
        var = (getattr(self._tab, '_vars', {}) or {}).get(row['field'])
        if var is not None:
            var.set(str(row['proposed']))

    def _open_auto(self):
        from gui.settings.port_settings.timing_auto_dialog import TimingAutoDialog
        self._auto = TimingAutoDialog(self.frame, self._tab)

    def stop(self):
        self._alive = False
        if self._after is not None:
            try:
                self.frame.after_cancel(self._after)
            except tk.TclError:
                pass            # the frame is gone already (window closed)
        self._after = None
