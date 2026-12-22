"""
PRIO 58c: 'Suggest partners' list of the BBS settings window, partner tab (BS3). Kernel and rows: DEV-BBS
(BBS.get_partner_suggestions, BBS.set_suggestion_state, partner_model.suggestion_rows).

- The DB queries run in a worker thread, never in the Tk thread. The worker never touches Tk: it leaves its result
  in a slot that the Tk thread fetches with after() (SuggestWorker.poll).
- One worker at a time: the action buttons are locked while it runs.
- Accept (only 'direct'): the partner tab pre-fills its editor with a new partner. Nothing is saved and no
  connection is made; 'accepted' is set only after the sysop saved the window (BBSPartnerSettings.saved).
- Decline: 'declined' (quiet for 3 months). Later: the row leaves this list, nothing is stored.
- The main frame never scrolls; only the list does (user rule 1280x720 / 1536x810).
"""
import threading
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui.bbs_gui.bbs_settings import partner_model as pm
from gui.settings.port_settings.common import show_state

POLL_MS = 100
DETAIL_WRAP = 640                  # start value; then the window's width
BTN_WRAP = 200
BTN_STYLE = 'BBSWrap.TButton'      # long translations wrap inside the button, the row stays


class SuggestWorker:
    """ runs func() in a thread; poll() (Tk thread) -> None while running, else ('ok', result) | ('err', text) """
    def __init__(self, func):
        self._slot = None
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(func,), name='BBS-suggest', daemon=True)
        self._thread.start()

    def _run(self, func):
        try:
            self._slot = ('ok', func())
        except Exception as ex:         # shown in the dialog; the BBS goes on
            logger.error(f"BBS suggestions: {ex!r}")
            self._slot = ('err', f"{type(ex).__name__}: {ex}")
        self._done.set()

    def poll(self):
        return self._slot if self._done.is_set() else None


def info_text(row: dict, tr) -> str:
    text = tr(row['info_key'])
    try:
        return text.format(*row['info_args'])
    except (IndexError, KeyError, ValueError):      # a translation with other fields: never lose the row
        return f"{text} {row['info_args']}"


class BBSSuggestDialog(tk.Toplevel):
    def __init__(self, tab, bbs, tr):
        """ tab: BBSPartnerSettings (accept_suggestion, suggest_closed); bbs: None = not running; tr: text getter """
        tk.Toplevel.__init__(self, tab)
        self._tab = tab
        self._bbs = bbs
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
        if bbs is None:
            show_state(self._msg, 'off', tr('bbs_suggest_no_bbs'))
            self._lock(True)
        else:
            self._start(lambda: bbs.get_partner_suggestions(), self._loaded, 'bbs_suggest_loading')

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
    def _start(self, func, on_done, msg_key):
        """ one worker at a time (DEV-BBS: no second DB job from this window) """
        if self._worker is not None:
            return False
        self._worker, self._on_done = SuggestWorker(func), on_done
        show_state(self._msg, 'wait', self._tr(msg_key))
        self._lock(True)
        self._after_id = self.after(POLL_MS, self._poll)
        return True

    def _poll(self):
        self._after_id = None
        res = self._worker.poll() if self._worker is not None else ('err', '')
        if res is None:
            self._after_id = self.after(POLL_MS, self._poll)
            return
        on_done, self._worker, self._on_done = self._on_done, None, None
        self._lock(False)
        if res[0] == 'err':
            show_state(self._msg, 'down', self._tr('bbs_suggest_error').format(res[1]))
            return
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
            self._start(lambda: self._bbs.set_suggestion_state(kind, subject, 'declined'),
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
