"""
PRIO 88 stage 5 (KOORDINATION>GUI-201, user 26.12.): the window 'Received files' - the 7plus files the BBS put
together (name, size, sender, receiver, date, status; the unpacked names of a ZIP below it) and the ones still
being collected (parts x of y, the missing ones, since when, expiry once the facade gives it). Save as ... (the
core hands out the pieces, the window writes them where the user chose) and show the folder (on the PoPT
computer only). Nothing is opened or run (decision GUI-205 (3)).

Data and download: gui/msgcenter/attach_model.py (Tk-free). Called from the menu (Mail) and from the message
center's tool bar; one window per main window (ToplevelManager.bbs_files_win). Redrawn only when a snapshot
version changed (bbs_attach_changed in the core). The two lists scroll in themselves, the window never (user
rule 1280x720).
"""
import tkinter as tk
from tkinter import filedialog, ttk

from gui.guiToplevelBase import PoPTToplevel
from gui.msgcenter import attach_model as am
from gui.gui_classes.guiCL_wrap import follow_wrap

WIN_SIZE = (900, 520)
MIN_SIZE = (640, 400)
POLL_MS = 1000
FILE_COLS = ('size', 'sender', 'receiver', 'date', 'status')
PEND_COLS = ('sender', 'parts', 'missing', 'since', 'expires')
_HEAD = {'size': 'mc_files_c_size', 'sender': 'mc_files_c_from', 'receiver': 'mc_files_c_to',
         'date': 'mc_files_c_date', 'status': 'mc_files_c_status', 'parts': 'mc_files_c_parts',
         'missing': 'mc_files_c_missing', 'since': 'mc_files_c_since', 'expires': 'mc_files_c_expires'}
_WIDTH = {'size': 80, 'sender': 100, 'receiver': 100, 'date': 110, 'status': 190, 'parts': 80, 'missing': 170,
          'since': 110, 'expires': 110}


def _wrapping_label(parent, **kwargs) -> ttk.Label:
    """ a label that wraps its text at its own width (gridded sticky='ew'): a long text never widens the window """
    label = ttk.Label(parent, justify='left', anchor='w', **kwargs)
    follow_wrap(label, (label,), lambda w: max(80, w - 4), add=None)
    return label


class ReceivedFilesWin(PoPTToplevel):
    def __init__(self, root_win, model: am.AttachModel = None):
        super().__init__(root_win, size=WIN_SIZE, manager_attr='bbs_files_win')
        self.title(self._getTabStr('mc_files_title'))
        self.minsize(*MIN_SIZE)
        self._model = model or am.AttachModel(self)
        self._rows = {}             # iid -> (row, name) of the file list (iids f<n> and f<n>.<m>: no name in it)
        self._seen = None           # snapshot versions drawn
        self._dl = None
        self._after_id = None
        self._closed = False
        self._build()
        self.refresh(force=True)
        self._after_id = self.after(POLL_MS, self._poll)

    def get_root_gui(self):
        return self._root_win

    # ------------------------------------------------------------------ widgets
    def _build(self):
        tr = self._getTabStr
        self.columnconfigure(0, weight=1)
        self._hint = _wrapping_label(self, text=tr('mc_files_local_only'), foreground='red', width=1)
        ttk.Label(self, text=tr('mc_files_done'), font=('TkDefaultFont', 10, 'bold')).grid(
            row=1, column=0, sticky='w', padx=8, pady=(6, 0))
        self._files = self._tree(2, FILE_COLS, height=7, tree=True)
        ttk.Label(self, text=tr('mc_files_pending'), font=('TkDefaultFont', 10, 'bold')).grid(
            row=3, column=0, sticky='w', padx=8, pady=(6, 0))
        self._pend = self._tree(4, PEND_COLS, height=3, tree=True)
        self._detail = _wrapping_label(self, text=tr('mc_files_choose'), width=1)
        self._detail.grid(row=5, column=0, sticky='ew', padx=8, pady=(6, 0))
        bar = ttk.Frame(self)
        bar.grid(row=6, column=0, sticky='ew', padx=8, pady=6)
        bar.columnconfigure(2, weight=1)
        # the status line in a row of its own, wrapped: the longest text ('Saving <name>: ...') never fits beside
        # the buttons at the minimum size
        self._save_btn = ttk.Button(bar, text=tr('mc_files_save'), command=self._on_save)
        self._save_btn.grid(row=0, column=0, sticky='w')
        self._folder_btn = ttk.Button(bar, text=tr('mc_files_folder'), command=self._on_folder)
        self._folder_btn.grid(row=0, column=1, sticky='w', padx=(6, 0))
        from cfg.popt_config import POPT_CFG
        from gui.gui_classes.guiCL_tooltip import HelpButton
        from gui.msgcenter.signature_win import help_text
        self._help_btn = HelpButton(bar, help_text(POPT_CFG.get_guiCFG_language(), am.HELP_TOPIC),
                                    title=tr('mc_files_title'))
        self._help_btn.grid(row=0, column=3, sticky='e', padx=(6, 0))
        self._status = _wrapping_label(self, text='', width=1)
        self._status.grid(row=7, column=0, sticky='ew', padx=8, pady=(0, 6))
        self.rowconfigure(2, weight=3)
        self.rowconfigure(4, weight=1)
        self._files.bind('<<TreeviewSelect>>', lambda _e: self._on_select())
        self._save_btn.state(['disabled'])

    def _tree(self, row: int, cols: tuple, height: int, tree: bool) -> ttk.Treeview:
        tr = self._getTabStr
        frame = ttk.Frame(self)
        frame.grid(row=row, column=0, sticky='nsew', padx=8)
        frame.columnconfigure(0, weight=1)
        frame.rowconfigure(0, weight=1)
        view = ttk.Treeview(frame, columns=cols, show='tree headings' if tree else 'headings', height=height,
                            selectmode='browse')
        view.heading('#0', text=tr('mc_files_c_file'), anchor='w')
        view.column('#0', width=200, minwidth=120, stretch=True)
        for col in cols:
            view.heading(col, text=tr(_HEAD[col]), anchor='w')
            view.column(col, width=_WIDTH[col], minwidth=50, stretch=col in ('status', 'missing'))
        bar = ttk.Scrollbar(frame, orient='vertical', command=view.yview)
        view.configure(yscrollcommand=bar.set)
        view.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        return view

    # ------------------------------------------------------------------ data
    def _poll(self):
        self._after_id = None
        if self._closed:
            return
        try:
            self.refresh()
        except tk.TclError:
            return                  # closed meanwhile
        self._after_id = self.after(POLL_MS, self._poll)

    def refresh(self, force: bool = False):
        local = self._model.local()
        if not local:
            self._hint.grid(row=0, column=0, sticky='ew', padx=8, pady=(6, 0))
            self._folder_btn.state(['disabled'])
        else:
            self._hint.grid_remove()
            self._folder_btn.state(['!disabled'])
        versions = self._model.versions() if local else (0, 0)
        if not force and versions == self._seen and all(versions):
            return
        self._seen = versions
        files = self._model.files() if local else []
        pending = self._model.pending() if local else []
        self._fill_files(files)
        self._fill_pending(pending)
        self._on_select()

    def _fill_files(self, rows: list):
        tr = self._getTabStr
        chosen = [(r[0]['file'], r[1]) for i, r in self._rows.items() if i in self._files.selection()]
        opened = {self._rows[i][0]['file'] for i in self._files.get_children() if i in self._rows
                  and self._files.item(i, 'open')}
        self._files.delete(*self._files.get_children())
        self._rows = {}
        for n, row in enumerate(rows):
            iid = f'f{n}'
            self._files.insert('', 'end', iid=iid, text=row['file'], open=row['file'] in opened,
                               values=(am.fmt_size(row['size']), row['sender'], row['receiver'],
                                       am.fmt_time(row['time']), am.status(row, tr)))
            self._rows[iid] = (row, row['file'])
            for m, name in enumerate(row['files']):
                sub = f'{iid}.{m}'
                self._files.insert(iid, 'end', iid=sub, text=name.replace('\\', '/').rsplit('/', 1)[-1],
                                   values=('', '', '', '', ''))
                self._rows[sub] = (row, name)
        if not rows:
            self._files.insert('', 'end', iid='-', text=tr('mc_files_empty'), values=('',) * len(FILE_COLS))
        keep = [i for i, r in self._rows.items() if (r[0]['file'], r[1]) in chosen]     # the same file again
        if keep:
            self._files.selection_set(keep)
            self._files.see(keep[0])

    def _fill_pending(self, rows: list):
        tr = self._getTabStr
        self._pend.delete(*self._pend.get_children())
        for n, row in enumerate(rows):
            self._pend.insert('', 'end', iid=str(n), text=row['name'],
                              values=(row['sender'], tr('mc_files_parts').format(row['found'], row['total']),
                                      am.ranges(row['missing']), am.fmt_time(row['first']),
                                      am.fmt_time(row['expires']) if row['expires'] else '-'))

    def selected(self):
        """ (row, name) of the chosen file or unpacked name; None """
        chosen = self._files.selection()
        return self._rows.get(chosen[0]) if chosen else None

    def _on_select(self):
        tr = self._getTabStr
        got = self.selected()
        busy = self._dl is not None and not self._dl.finished
        if got is None:
            self._detail.configure(text=tr('mc_files_choose'))
            self._save_btn.state(['disabled'])
            return
        row, _name = got
        lines = [row['file']]
        if row['bids']:
            lines.append(tr('mc_files_bids').format(', '.join(row['bids'])))
        if row['files']:
            lines.append(tr('mc_files_unpacked').format(len(row['files'])))
        self._detail.configure(text='   '.join(lines))
        self._save_btn.state(['disabled'] if busy or not self._model.local() else ['!disabled'])

    # ------------------------------------------------------------------ actions
    def _on_save(self):
        got = self.selected()
        if got is None or (self._dl is not None and not self._dl.finished):
            return
        row, name = got
        target = filedialog.asksaveasfilename(parent=self, title=self._getTabStr('mc_files_save'),
                                              initialfile=am.safe_name(name))
        if not target:
            return
        shown = am.safe_name(name)
        self._dl = self._model.download(row, name, target,
                                        on_progress=lambda done, size: self._show_progress(shown, done, size),
                                        on_done=lambda ok, error: self._saved(shown, ok, error))
        self._on_select()

    def _show_progress(self, shown, done, size):
        if self._closed:
            return
        self._status.configure(text=self._getTabStr('mc_files_saving').format(
            shown, am.fmt_size(done), am.fmt_size(size)))

    def _saved(self, shown, ok, error):
        if self._closed:
            return
        tr = self._getTabStr
        self._status.configure(text=tr('mc_files_saved').format(shown) if ok else
                               tr('mc_files_save_failed').format(error))
        self._on_select()

    def _on_folder(self):
        self._model.folder(self._folder_came)

    def _folder_came(self, path):
        if self._closed:
            return
        from gui.ft.ft_view import open_folder
        if not path or not open_folder(path):
            self._status.configure(text=self._getTabStr('mc_files_no_folder'))

    # ------------------------------------------------------------------ end
    def destroy_win(self):
        self._closed = True
        if self._dl is not None:
            self._dl.cancel()
        if self._after_id is not None:
            try:
                self.after_cancel(self._after_id)
            except tk.TclError:
                pass                # closing only
        super().destroy_win()
