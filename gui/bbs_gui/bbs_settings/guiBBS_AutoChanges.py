"""
NETX automatic mode, stage 2 (bbs_netx.md 3.6.2, R83 A6): the small window 'Automatic changes ...' of the dialog
'Exchange / reroute ...'. A list of the automatic changes (time, target, partner, state; newest first, from
bbs.netx_state 'auto_changes'), the button 'Undo' (asks first; bbs.route_auto_undo, admin, also over the remote
GUI, audited by the BBS) and 'Close'. 8 rows, only the list scrolls. Pure parts: auto_changes_model.
"""
import tkinter as tk
from tkinter import messagebox, ttk

from gui.bbs_gui.bbs_settings import auto_changes_model as am
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.guiMain.ask_again import AskAgain, after_again

ROWS = 8
WRAP = 420


class BBSAutoChangesDialog(tk.Toplevel):
    def __init__(self, parent, link, tr, on_close=None):
        tk.Toplevel.__init__(self, parent)
        self._link = link
        self._tr = tr
        self._on_close = on_close
        self._rows = {}
        self._busy = False
        self._tips = []
        self.title(tr('bbs_ac_title'))
        self.transient(parent.winfo_toplevel())
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        self._note = tk.StringVar(self, value='')
        self._build()
        self.load()

    def _build(self):
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        lst = ttk.Frame(page)
        lst.grid(row=0, column=0, sticky='nsew')
        lst.columnconfigure(0, weight=1)
        lst.rowconfigure(0, weight=1)
        self._tree = ttk.Treeview(lst, columns=am.COLUMNS, show='headings', height=ROWS, selectmode='browse')
        for col, width in zip(am.COLUMNS, am.WIDTHS):
            self._tree.heading(col, text=self._tr(f'bbs_ac_c_{col}'))
            self._tree.column(col, width=width, stretch=col == 'state')
        self._tree.grid(row=0, column=0, sticky='nsew')
        bar = ttk.Scrollbar(lst, orient=tk.VERTICAL, command=self._tree.yview)
        bar.grid(row=0, column=1, sticky='ns')
        self._tree.configure(yscrollcommand=bar.set)
        self._tree.bind('<<TreeviewSelect>>', lambda _e: self._states())
        ttk.Label(page, textvariable=self._note, wraplength=WRAP, justify=tk.LEFT) \
            .grid(row=1, column=0, sticky='w', pady=(6, 0))
        btns = ttk.Frame(page)
        btns.grid(row=2, column=0, sticky='e', pady=(8, 0))
        self._btn_undo = ttk.Button(btns, text=self._tr('bbs_ac_undo'), command=self.undo)
        self._btn_undo.pack(side=tk.LEFT)
        self._tips.append(attach_texts(self._btn_undo, self._tr('bbs_ac_tip_undo')))
        ttk.Button(btns, text=self._tr('close'), command=self.close).pack(side=tk.LEFT, padx=(8, 0))
        self._states()

    def _alive(self) -> bool:
        try:
            return bool(self.winfo_exists())
        except tk.TclError:
            return False

    def load(self):
        if self._link is None or not hasattr(self._link, 'query_then'):
            self.show(None)
            return
        self._busy = True
        self._states()
        when_done(self, self._link.query_then('bbs.netx_state'), self._loaded)

    def _loaded(self, res):
        self._busy = False
        if not self._alive():
            return
        ok = bool(res) and res[0] == 'ok'
        self.show(am.changes_of(res[1]) if ok else None)
        # NETMAP-LEER (R73): without an answer it is asked again (2 s growing to 30 s), 'No answer' meanwhile
        again = self.__dict__.setdefault('_again', AskAgain())
        if ok:
            again.answered()
        else:
            after_again(self, again, self.load)

    def show(self, rows):
        """ rows: the list of bbs.netx_state 'auto_changes', None without an answer """
        self._tree.delete(*self._tree.get_children())
        self._rows = {}
        if rows is None:
            self._note.set(self._tr('bbs_ac_no_answer'))
        else:
            for row in rows:
                iid = str(row['id'])
                self._rows[iid] = row
                self._tree.insert('', tk.END, iid=iid, values=am.row_values(row, self._tr))
            self._note.set('' if rows else self._tr('bbs_ac_none'))
        self._states()

    def busy(self) -> bool:
        """ PRIO 176: the list or an undo is still out """
        return self._busy

    def selected(self):
        sel = self._tree.selection()
        return self._rows.get(sel[0]) if sel else None

    def _states(self):
        row = self.selected()
        on = row is not None and row.get('state') in am.OPEN and not self._busy
        self._btn_undo.state(['!disabled'] if on else ['disabled'])

    def undo(self) -> bool:
        row = self.selected()
        if row is None or row.get('state') not in am.OPEN or self._busy or self._link is None:
            return False
        text = self._tr('bbs_ac_undo_ask').format(target=row['target'], partner=row['partner'])
        if not messagebox.askyesno(self._tr('bbs_ac_title'), text, parent=self):
            return False
        self._busy = True
        self._states()
        when_done(self, self._link.request('bbs.route_auto_undo', id=int(row['id'])), self._undone)
        return True

    def _undone(self, res):
        self._busy = False
        if not self._alive():
            return
        self._note.set(am.undo_text(res, self._tr))
        self.load()

    def close(self):
        if callable(self._on_close):
            self._on_close()
        self.destroy()
