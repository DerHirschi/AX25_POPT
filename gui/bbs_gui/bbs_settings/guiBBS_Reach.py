"""
PRIO 158 view 'Reachability ...' of one forward partner (KOORDINATION>GUI-300, bbs_forward.md 3.24): BBS settings
window > partner tab, next to 'Suggest partners ...'. Model and texts: DEV-BBS (reach_model.py, bbs_reach_*).

- The grid weekday x hour of bbs.reach_profile(call, way): one cell per hour, its colour and the CLI's mark (FWDINFO
  <call> REACH: '#' good, '+' mixed, '.' bad, '~' outside the call window, blank unknown), a legend under it.
- The current suggestion; Take over (bbs.reach_apply) and Decline (bbs.reach_decline) only for a current suggestion
  over all ways (reach_model.can_act). The client only names the suggestion by its key, the core computes it anew.
- 'Weekly probe on' is read only (part of the 'call window now' line).
- Taking over writes the partner's call window in the core (apply_cfg). The settings window holds its own copy of
  the config and saves it whole: Take over waits until the window has no unsaved input, and after it the window's
  copy gets the same values (BBSPartnerSettings.reach_taken_over) - a later OK never turns the window back.
- Rights as the facade: admin, local only - a remote admin may (N172). A login that does not offer the profile
  (viewer / operator over the remote GUI) gets the dialog with the reason and no question to the core.
- The main frame never scrolls (user rule 1280x720 / 1536x810).
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import reach_model as rm
from gui.bbs_gui.bbs_settings.bbs_link import BBS_OFF
from gui.guiMain import ui_access
from gui.settings.port_settings.common import show_state
from gui.gui_classes.guiCL_wrap import follow_wrap

POLL_MS = 100
PROFILE = 'bbs.reach_profile'
GOOD, MIXED, BAD, UNKNOWN, OUTSIDE = rm.STATES     # the cell states (bbs_fwd_reach, through the model: S2)
CELL = 20                           # px of one hour; 24 of them + the day column fit the narrowest room
HEAD = 18                           # px of the hour row
DAY_W = 34                          # px of the day column (short day names)
WRAP = 560                          # start value; then the window's width
# colour and mark of a state; the marks are those of the CLI view, so a colour is never the only sign
LOOK = {
    GOOD: ('#3a9a4a', '#'),
    MIXED: ('#d8b23a', '+'),
    BAD: ('#c4483f', '.'),
    UNKNOWN: ('#a8a8a8', ''),
    OUTSIDE: ('#e4e4e4', '~'),
}
MARK_FG = '#000000'


class BBSReachDialog(tk.Toplevel):
    def __init__(self, tab, link, tr, call: str):
        """ tab: BBSPartnerSettings (reach_closed, reach_may_apply, reach_taken_over); link: bbs_link.BbsLink """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._link = link
        self._tr = tr
        self._call = str(call or '').upper()
        self._prof = {}
        self._way = ''
        self._worker = None
        self._on_done = None
        self._after_id = None
        self._note = None               # (state, text) shown again after the next profile (apply / decline)
        self._allowed = ui_access.login_offers(PROFILE) is not False     # None: local, or no login list
        self.title(tr('bbs_reach_title').format(self._call))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._build()
        self.bind('<Escape>', lambda _e: self.close())
        if self._allowed:
            self._load()
        else:
            show_state(self._msg, 'off', tr('win_need_admin'))
            self._show()

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        self._head = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._head.grid(row=0, column=0, sticky='w')
        self._now = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._now.grid(row=1, column=0, sticky='w', pady=(2, 0))
        way = ttk.Frame(page)
        way.grid(row=2, column=0, sticky='w', pady=(6, 4))
        ttk.Label(way, text=self._tr('bbs_reach_way_label')).pack(side=tk.LEFT, padx=(0, 6))
        self._way_texts = [self._tr(rm.WAY_KEYS[w]) for w in rm.WAYS]
        self._way_var = tk.StringVar(value=self._way_texts[0])
        width = max(len(t) for t in self._way_texts) + 2
        self._way_box = ttk.Combobox(way, textvariable=self._way_var, values=self._way_texts, state='readonly',
                                     width=width)
        self._way_box.pack(side=tk.LEFT)
        self._way_box.bind('<<ComboboxSelected>>', lambda _e: self._way_changed())
        style = ttk.Style(self)
        bg = style.lookup('TFrame', 'background') or self.cget('background')
        self._fg = style.lookup('TLabel', 'foreground') or '#000000'
        self._grid = tk.Canvas(page, width=DAY_W + 24 * CELL + 1, height=HEAD + 7 * CELL + 1, background=bg,
                               highlightthickness=0, borderwidth=0)
        self._grid.grid(row=3, column=0, sticky='w')
        legend = ttk.Frame(page)
        legend.grid(row=4, column=0, sticky='w', pady=(6, 0))
        for n, state in enumerate(rm.STATES):
            colour, mark = LOOK[state]
            box = tk.Label(legend, text=mark or ' ', width=2, background=colour, foreground=MARK_FG,
                           borderwidth=1, relief=tk.SOLID)
            box.grid(row=n // 3, column=2 * (n % 3), sticky='w', padx=(0 if n % 3 == 0 else 12, 4), pady=1)
            ttk.Label(legend, text=self._tr(rm.STATE_KEYS[state])).grid(row=n // 3, column=2 * (n % 3) + 1,
                                                                       sticky='w')
        self._sug = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._sug.grid(row=5, column=0, sticky='w', pady=(8, 0))
        self._msg = ttk.Label(page, text='', wraplength=WRAP, justify=tk.LEFT)
        self._msg.grid(row=6, column=0, sticky='w', pady=(4, 0))
        labels = (self._head, self._now, self._sug, self._msg)
        follow_wrap(page, labels, lambda w: max(240, w - 24), add=None)
        btns = ttk.Frame(page)
        btns.grid(row=7, column=0, sticky='we', pady=(8, 0))
        self._btn_apply = ttk.Button(btns, text=self._tr('bbs_reach_apply'), command=self._apply)
        self._btn_apply.grid(row=0, column=0, sticky='w', padx=(0, 6))
        self._btn_decline = ttk.Button(btns, text=self._tr('bbs_reach_decline'), command=self._decline)
        self._btn_decline.grid(row=0, column=1, sticky='w')
        btns.columnconfigure(2, weight=1)
        ttk.Button(btns, text=self._tr('close'), command=self.close).grid(row=0, column=3, sticky='e')
        self._draw()
        self._update_buttons()

    def _draw(self):
        """ the grid of the shown profile: hours on top, Monday first """
        cv = self._grid
        cv.delete('all')
        for hour in range(24):
            if hour % 3 == 0:
                cv.create_text(DAY_W + hour * CELL + CELL // 2, HEAD // 2, text=str(hour), fill=self._fg,
                               tags=('hour',))
        for day, row in enumerate(rm.cells(self._prof)):
            top = HEAD + day * CELL
            cv.create_text(DAY_W - 6, top + CELL // 2, text=self._tr(rm.DAY_KEYS[day]), anchor='e', fill=self._fg,
                           tags=('day',))
            for hour, state in enumerate(row):
                colour, mark = LOOK.get(state, LOOK[UNKNOWN])
                left = DAY_W + hour * CELL
                cv.create_rectangle(left, top, left + CELL, top + CELL, fill=colour, outline='#808080',
                                    tags=('cell', f'{day}:{hour}', state))
                if mark:
                    cv.create_text(left + CELL // 2, top + CELL // 2, text=mark, fill=MARK_FG, tags=('mark',))

    # ------------------------------------------------------------------ worker (as guiBBS_Suggest)
    def _start(self, req, on_done, msg_key):
        if self._worker is not None:
            return False
        self._worker, self._on_done = req, on_done
        show_state(self._msg, 'wait', self._tr(msg_key))
        self._update_buttons()
        self._poll()
        return True

    def _poll(self):
        self._after_id = None
        res = self._worker.poll() if self._worker is not None else ('err', '')
        if res is None:
            self._after_id = self.after(POLL_MS, self._poll)
            return
        on_done, self._worker, self._on_done = self._on_done, None, None
        if res[0] == 'err':
            text = self._tr('bbs_suggest_no_bbs') if res[1] == BBS_OFF else \
                self._tr('bbs_suggest_error').format(res[1])
            show_state(self._msg, 'off' if res[1] == BBS_OFF else 'down', text)
            self._update_buttons()
            return
        self._msg.configure(text='')
        on_done(res[1])
        self._update_buttons()

    def busy(self) -> bool:
        return self._worker is not None

    # ------------------------------------------------------------------ profile
    def _load(self):
        self._start(self._link.request(PROFILE, call=self._call, way=self._way), self._loaded,
                    'bbs_suggest_loading')

    def _loaded(self, raw):
        self._prof = rm.clean(raw)
        self._show()

    def _show(self):
        self._head.configure(text=rm.header(self._prof, self._tr) if self._allowed else '')
        self._now.configure(text=rm.now_text(self._prof, self._tr))
        self._sug.configure(text=rm.suggestion_text(self._prof, self._tr) if self._allowed else '')
        self._draw()
        if self._note is not None:
            show_state(self._msg, *self._note)
            self._note = None
        self._update_buttons()

    def _way_changed(self):
        text = self._way_var.get()
        way = rm.WAYS[self._way_texts.index(text)] if text in self._way_texts else ''
        if way == self._way or not self._allowed:
            return
        if self.busy():                         # one question at a time: the box goes back
            self._way_var.set(self._way_texts[rm.WAYS.index(self._way)])
            return
        self._way = way
        self._load()

    def _update_buttons(self):
        can = self._allowed and not self.busy() and rm.can_act(self._prof)
        for btn in (self._btn_apply, self._btn_decline):
            btn.state(['!disabled'] if can else ['disabled'])
        self._way_box.state(['!disabled', 'readonly'] if self._allowed and not self.busy() else ['disabled'])

    # ------------------------------------------------------------------ actions
    def _apply(self):
        args = rm.action_args(self._prof)
        if args is None or self.busy():
            return
        if not self._tab.reach_may_apply():
            show_state(self._msg, 'wait', self._tr('bbs_reach_save_first'))
            return
        window = dict(self._prof['suggestion']['window'])
        self._start(self._link.request('bbs.reach_apply', **args), lambda ans: self._applied(ans, window),
                    'bbs_suggest_loading')

    def _applied(self, answer, window: dict):
        ok = isinstance(answer, (list, tuple)) and len(answer) == 2 and answer[0] is True
        if ok:
            self._tab.reach_taken_over(self._call, window)
        self._note = ('up' if ok else 'down', rm.apply_result_text(answer, self._tr))
        self._load()                            # the core's state: the new call window, the probe on

    def _decline(self):
        args = rm.action_args(self._prof)
        if args is None or self.busy():
            return
        self._start(self._link.request('bbs.reach_decline', **args), self._declined, 'bbs_suggest_loading')

    def _declined(self, ok):
        if not ok:
            self._note = ('down', self._tr('bbs_suggest_error').format('declined'))
        self._load()

    def close(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                    # already gone
            self._after_id = None
        self._worker = None             # a running request ends on its own; its answer is dropped
        closed = getattr(self._tab, 'reach_closed', None)
        if callable(closed):
            closed()
        try:
            self.destroy()
        except tk.TclError:
            pass                        # closed with the main window
