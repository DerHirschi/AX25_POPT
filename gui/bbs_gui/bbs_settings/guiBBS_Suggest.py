"""
PRIO 58c: 'Suggest partners' list of the BBS settings window, partner tab (BS3). Kernel and rows: DEV-BBS
(BBS.get_partner_suggestions, BBS.set_suggestion_state, partner_model.suggestion_rows).

- The DB queries run in the core's worker (KOORDINATION>BBS-116: bbs.suggestions / bbs.suggestion_state through
  bbs_link.BbsLink, never the live BBS object); the Tk thread fetches the answer with after() (Request.poll).
- One request at a time: the action buttons are locked while it runs.
- Accept (only 'direct'): the partner tab pre-fills its editor with a new partner. Nothing is saved and no
  connection is made; 'accepted' is set only after the sysop saved the window (BBSPartnerSettings.saved).
- Decline: 'declined' (quiet for 3 months). Later: the row leaves this list, nothing is stored.
- The main frame never scrolls; only the list does (user rule 1280x720 / 1536x810).
"""
import tkinter as tk
from tkinter import ttk

from gui.bbs_gui.bbs_settings import partner_model as pm
from gui.bbs_gui.bbs_settings.bbs_link import BBS_OFF
from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings.port_settings.common import show_state

POLL_MS = 100
DETAIL_WRAP = 640                  # start value; then the window's width
BTN_WRAP = 200
BTN_STYLE = 'BBSWrap.TButton'      # long translations wrap inside the button, the row stays


def info_text(row: dict, tr) -> str:
    text = tr(row['info_key'])
    try:
        return text.format(*row['info_args'])
    except (IndexError, KeyError, ValueError):      # a translation with other fields: never lose the row
        return f"{text} {row['info_args']}"


class BBSSuggestDialog(tk.Toplevel):
    def __init__(self, tab, link, tr):
        """ tab: BBSPartnerSettings (accept_suggestion, suggest_closed); link: bbs_link.BbsLink; tr: text getter """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._link = link
        self._tr = tr
        self._rows = {}                 # iid -> row of suggestion_rows
        self._worker = None
        self._after_id = None
        self._on_done = None
        self.title(tr('bbs_suggest_title'))
        self.transient(tab.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self._build()
        self.bind('<Escape>', lambda _e: self.close())
        self.geometry('900x420')
        self._load_again = AskAgain()
        self._load()

    def _load(self):
        self._start(lambda: self._link.query_then('bbs.suggestions'), self._loaded, 'bbs_suggest_loading')

    # ------------------------------------------------------------------ build
    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(1, weight=1)
        hint = ttk.Label(page, text=self._tr('bbs_suggest_hint'), wraplength=DETAIL_WRAP, justify=tk.LEFT)
        hint.grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 6))
        cols = ('kind', 'subject', 'info')
        tree = ttk.Treeview(page, columns=cols, show='headings', selectmode='browse', height=10)
        for col, width, stretch in (('kind', 130, False), ('subject', 120, False), ('info', 560, True)):
            tree.heading(col, text=self._tr(f'bbs_suggest_col_{col}'))
            tree.column(col, width=width, minwidth=60, stretch=stretch)
        bar = ttk.Scrollbar(page, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=1, column=0, sticky='nsew')
        bar.grid(row=1, column=1, sticky='ns')
        tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())
        self._tree = tree
        # the info column is long: the selected row in full, wrapped
        self._detail = ttk.Label(page, text='', wraplength=DETAIL_WRAP, justify=tk.LEFT)
        self._detail.grid(row=2, column=0, columnspan=2, sticky='w', pady=(6, 0))
        self._msg = ttk.Label(page, text='', wraplength=DETAIL_WRAP, justify=tk.LEFT)
        self._msg.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))
        ttk.Style(self).configure(BTN_STYLE, wraplength=BTN_WRAP, justify=tk.CENTER)
        # the texts wrap at the window's width, not at a fixed one (DEV-GUI NIT on BS2)
        page.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(200, e.width - 24))
                                            for lbl in (hint, self._detail, self._msg)])
        btns = ttk.Frame(page)
        btns.grid(row=4, column=0, columnspan=2, sticky='we', pady=(8, 0))
        self._btn = {}
        for col, action in enumerate(('accept', 'decline', 'later')):
            btn = ttk.Button(btns, text=self._tr(f'bbs_suggest_{action}'), style=BTN_STYLE,
                             command=lambda a=action: self._action(a))
            btn.grid(row=0, column=col, sticky='nsw', padx=(0, 6))
            self._btn[action] = btn
        btns.columnconfigure(3, weight=1)
        self._btn_close = ttk.Button(btns, text=self._tr('close'), style=BTN_STYLE, command=self.close)
        self._btn_close.grid(row=0, column=4, sticky='nse')
        self._update_buttons()

    # ------------------------------------------------------------------ worker
    def _start(self, ask, on_done, msg_key):
        """ ask() -> the link's Request (query_then for the slow list, request for a command); one request at a
            time (DEV-BBS: no second DB job from this window) """
        if self._worker is not None:
            return False
        self._worker, self._on_done = ask(), on_done
        show_state(self._msg, 'wait', self._tr(msg_key))
        self._lock(True)
        self._poll()                    # an answer that is there already (the BBS is off) shows at once
        return True

    def _poll(self):
        self._after_id = None
        res = self._worker.poll() if self._worker is not None else ('err', '')
        if res is None:
            self._after_id = self.after(POLL_MS, self._poll)
            return
        on_done, self._worker, self._on_done = self._on_done, None, None
        self._lock(False)
        if res[0] == 'err' and res[1] == BBS_OFF:
            show_state(self._msg, 'off', self._tr('bbs_suggest_no_bbs'))
            self._lock(True)
            return
        if res[0] == 'err':
            show_state(self._msg, 'down', self._tr('bbs_suggest_error').format(res[1]))
            if on_done == self._loaded:     # NETMAP-LEER (R73): the list without answer is asked again later
                after_again(self, self._load_again, self._load)
            return
        if on_done == self._loaded:
            self._load_again.answered()
        self._msg.configure(text='')
        on_done(res[1])

    def busy(self) -> bool:
        return self._worker is not None

    # ------------------------------------------------------------------ list
    def _loaded(self, sugs):
        self._tree.delete(*self._tree.get_children())
        self._rows = {}
        for n, row in enumerate(pm.suggestion_rows(sugs)):
            iid = f"{row['kind']}:{row['subject']}:{n}"
            self._rows[iid] = row
            self._tree.insert('', tk.END, iid=iid, values=(self._tr(row['kind_key']), row['subject'],
                                                            info_text(row, self._tr)))
        if not self._rows:
            show_state(self._msg, 'off', self._tr('bbs_suggest_empty'))
        else:
            first = self._tree.get_children()[0]
            self._tree.selection_set(first)
            self._tree.focus(first)
        self._update_buttons()

    def selected(self):
        sel = self._tree.selection()
        return (sel[0], self._rows.get(sel[0])) if sel else ('', None)

    def _drop(self, iid: str):
        self._rows.pop(iid, None)
        if self._tree.exists(iid):
            self._tree.delete(iid)
        rest = self._tree.get_children()
        if rest:
            self._tree.selection_set(rest[0])
        else:
            show_state(self._msg, 'off', self._tr('bbs_suggest_empty'))
        self._update_buttons()

    def _lock(self, locked: bool):
        self._locked = locked
        self._update_buttons()

    def _update_buttons(self):
        _iid, row = self.selected()
        allowed = () if (row is None or getattr(self, '_locked', False)) else row['actions']
        for action, btn in self._btn.items():
            btn.state(['!disabled'] if action in allowed else ['disabled'])
        self._detail.configure(text=info_text(row, self._tr) if row else '')

    # ------------------------------------------------------------------ actions
    def _action(self, action: str):
        iid, row = self.selected()
        if row is None or action not in row['actions'] or self.busy():
            return
        if action == 'later':
            self._drop(iid)
        elif action == 'decline':
            kind, subject = row['kind'], row['subject']
            self._start(lambda: self._link.request('bbs.suggestion_state', kind=kind, subject=subject,
                                                   state='declined'),
                        lambda ok: self._declined(iid, ok), 'bbs_suggest_loading')
        elif action == 'accept':
            if self._tab.accept_suggestion(row['kind'], row['subject']):
                self._drop(iid)
                self.close()             # the sysop goes on in the pre-filled editor

    def _declined(self, iid: str, ok):
        if ok:
            self._drop(iid)
        else:
            show_state(self._msg, 'down', self._tr('bbs_suggest_error').format('declined'))

    def close(self):
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                    # already gone
            self._after_id = None
        self._worker = None             # a running worker ends on its own; its result is dropped
        closed = getattr(self._tab, 'suggest_closed', None)
        if callable(closed):
            closed()
        try:
            self.destroy()
        except tk.TclError:
            pass                        # closed with the main window
