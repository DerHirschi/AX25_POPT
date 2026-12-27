"""
PACSAT tab of the FT manager (DEV-FileTransfer, user decision N182: tab A, counters collapsed; sketch
berichte/PACSAT_GUI_SKIZZE.md).

Two columns, so that the tab fits 1280x720 without scrolling the main frame (only the tables scroll):
    left   reception: keys in work (request now, forget), finished files in the quarantine (open folder, delete)
    right  heard servers (display only: 'heard', never 'trusted'), the own server (out folder, rotation id, air time;
           add a file, remove it, open the folder)
    below  the counters (a small table with its own scroll bar), collapsed until clicked

Only the facade (pb_ui_port.py): snapshot pacsat.state, commands pacsat.request_now / forget / delete_received /
out_add / out_remove. No core module is imported here. Formats: gui/ft/ft_pacsat_view.py.
"""
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from gui.ft import ft_pacsat_view as view
from gui.ft import ft_view
from gui.ft.ft_tkfont import text_width
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.port_settings.common import show_state

KEY_COLS = ('source', 'file', 'have', 'holes', 'state', 'last')
RECV_COLS = ('call', 'file', 'size', 'time')
SRV_COLS = ('call', 'port', 'last', 'files')
OWN_COLS = ('file', 'id', 'size', 'time')
CNT_COLS = ('file', 'rx', 'tx')               # 'file': the stretching column (the counter's name)
REFRESH_S = 2.0                 # pacsat.state refresh_s
TREE_ROWS = 4
WRAP = 480
COL_LEAST = 30                                  # no table column gets narrower when the table is too narrow


class PacsatTab:
    def __init__(self, notebook, win):
        """ win: the FT manager (its _query, _call and _getTabStr; a Toplevel for the dialogs) """
        self._win = win
        self._get = win._getTabStr
        self._state = {}
        self._next = 0.0
        self._counters_open = False
        self._focus = ''                # open_pacsat(entry=...): selected at the next answer
        page = ttk.Frame(notebook, padding=6)
        notebook.add(page, text=self._get('ft_tab_pacsat'))
        self.page = page
        page.columnconfigure(0, weight=1, uniform='pb')
        page.columnconfigure(1, weight=1, uniform='pb')
        page.rowconfigure(2, weight=1)

        head = ttk.Frame(page)
        head.grid(row=0, column=0, columnspan=2, sticky='ew')
        self._switches = ttk.Label(head)
        self._switches.pack(side=tk.LEFT)
        ttk.Button(head, text=self._get('ft_pb_btn_help'), command=self._help).pack(side=tk.RIGHT)
        self._hint = ttk.Label(page, wraplength=2 * WRAP)
        self._hint.grid(row=1, column=0, columnspan=2, sticky='w')

        self._build_rx(page)
        right = ttk.Frame(page)
        right.grid(row=2, column=1, sticky='nsew', padx=(4, 0))
        right.columnconfigure(0, weight=1)
        right.rowconfigure(0, weight=1)
        right.rowconfigure(1, weight=1)
        self._build_servers(right)
        self._build_own(right)

        foot = ttk.Frame(page)
        foot.grid(row=3, column=0, columnspan=2, sticky='ew', pady=(4, 0))
        self._cnt_btn = ttk.Button(foot, text=self._get('ft_pb_btn_counters_show'), command=self._toggle_counters)
        self._cnt_btn.pack(side=tk.LEFT, anchor='n')
        # a table with its own scroll bar: any number of counters never pushes the tab out of the window
        self._cnt_frame, self._tree_cnt = self._tree(
            foot, CNT_COLS, ('ft_pb_col_counter', 'ft_pb_sec_rx', 'ft_pb_col_tx'), (220, 90, 90),
            dict(rx=['1234567'], tx=['1234567']), rows=2)

    # ================================================================ build
    def _tree(self, parent, cols, heads, widths, samples=None, rows=TREE_ROWS):
        frame = ttk.Frame(parent)
        tree = ttk.Treeview(frame, columns=cols, show='headings', selectmode='browse', height=rows)
        samples = samples or {}
        for col, head, width in zip(cols, heads, widths):
            text = self._get(head)
            stretch = col in ('file', 'files')
            if not stretch:
                width = text_width(tree, (text,) + tuple(samples.get(col, ())), width)
            tree.heading(col, text=text)
            tree.column(col, width=width, minwidth=min(width, 40), stretch=stretch)
        bar = ttk.Scrollbar(frame, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bar.pack(side=tk.RIGHT, fill=tk.Y)
        wanted = {col: int(tree.column(col, 'width')) for col in cols}
        tree.bind('<Configure>', lambda e: self._fit_columns(tree, wanted, e.width), add='+')
        return frame, tree

    @staticmethod
    def column_widths(wanted: dict, width: int, least: int = COL_LEAST) -> dict:
        """ the column widths for a table `width` px wide: the wanted ones if they fit, else shrunk in proportion,
        none below `least` (wider fonts, e.g. Python 3.8 hosts: the table never cuts its last columns) """
        total = sum(wanted.values())
        if width <= 1 or total <= width:
            return dict(wanted)
        out = {col: max(min(w, least), int(w * width / total)) for col, w in wanted.items()}
        while sum(out.values()) > width:
            col = max(out, key=out.get)             # still too wide by the minimum widths: take it from the widest
            if out[col] <= least:
                break
            out[col] -= min(out[col] - least, sum(out.values()) - width)
        return out

    @classmethod
    def _fit_columns(cls, tree, wanted: dict, width: int):
        try:
            for col, new in cls.column_widths(wanted, width).items():
                if int(tree.column(col, 'width')) != new:
                    tree.column(col, width=new, minwidth=min(new, COL_LEAST))
        except tk.TclError:
            pass                                    # closed meanwhile

    def _button(self, parent, key, command, tip=None, **pack):
        btn = ttk.Button(parent, text=self._get(key), command=command, state='disabled')
        btn.pack(side=tk.LEFT, **pack)
        if tip:
            Tooltip(btn, self._get(tip))
        return btn

    def _build_rx(self, page):
        g = self._get
        box = ttk.LabelFrame(page, text=g('ft_pb_sec_rx'), padding=(6, 4))
        box.grid(row=2, column=0, sticky='nsew', padx=(0, 4))
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        box.rowconfigure(4, weight=1)
        ttk.Label(box, text=g('ft_pb_in_work')).grid(row=0, column=0, sticky='w')
        frame, self._tree_keys = self._tree(
            box, KEY_COLS, ('ft_pb_col_source', 'ft_col_file', 'ft_pb_col_have', 'ft_pb_col_holes', 'ft_col_state',
                            'ft_pb_col_last'),
            (80, 60, 45, 50, 80, 75),
            dict(source=['MD0ABC-15'], have=['100 %'], holes=['9999'],
                 state=[g(k) for k in view.STATE_KEYS.values()], last=[g('ft_pb_ago_min').format(59)]))
        frame.grid(row=1, column=0, sticky='nsew')
        self._tree_keys.bind('<<TreeviewSelect>>', lambda e: self._buttons())
        btns = ttk.Frame(box)
        btns.grid(row=2, column=0, sticky='w', pady=(3, 4))
        self._btn_request = self._button(btns, 'ft_pb_btn_request', self._request_now, 'ft_pb_tip_request')
        self._btn_forget = self._button(btns, 'ft_pb_btn_forget', self._forget, 'ft_pb_tip_forget', padx=(6, 0))
        ttk.Label(box, text=g('ft_pb_done')).grid(row=3, column=0, sticky='w')
        frame, self._tree_recv = self._tree(
            box, RECV_COLS, ('ft_col_call', 'ft_col_file', 'ft_col_size', 'ft_col_time'), (80, 160, 70, 90),
            dict(call=['MD0ABC-15'], size=['999.99 KiB'], time=['00.00. 00:00']))
        frame.grid(row=4, column=0, sticky='nsew')
        self._tree_recv.bind('<<TreeviewSelect>>', lambda e: self._buttons())
        btns = ttk.Frame(box)
        btns.grid(row=5, column=0, sticky='w', pady=(3, 0))
        open_in = ttk.Button(btns, text=g('ft_pb_btn_open'), command=lambda: self._open('in_dir'))
        open_in.pack(side=tk.LEFT)
        self._btn_delete = self._button(btns, 'ft_pb_btn_delete', self._delete, 'ft_pb_tip_delete', padx=(6, 0))
        self._rx_msg = ttk.Label(box, wraplength=WRAP)
        self._rx_msg.grid(row=6, column=0, sticky='w')

    def _build_servers(self, right):
        g = self._get
        box = ttk.LabelFrame(right, text=g('ft_pb_sec_srv'), padding=(6, 4))
        box.grid(row=0, column=0, sticky='nsew')
        frame, self._tree_srv = self._tree(
            box, SRV_COLS, ('ft_col_call', 'ft_pb_col_port', 'ft_pb_col_last', 'ft_pb_col_files'), (80, 40, 75, 200),
            dict(call=['MD0ABC-15'], port=['99'], last=[g('ft_pb_ago_min').format(59)]), rows=2)
        frame.pack(fill=tk.BOTH, expand=True)
        Tooltip(self._tree_srv, g('ft_pb_tip_servers'))

    def _build_own(self, right):
        g = self._get
        box = ttk.LabelFrame(right, text=g('ft_pb_sec_own'), padding=(6, 4))
        box.grid(row=1, column=0, sticky='nsew', pady=(4, 0))
        frame, self._tree_own = self._tree(
            box, OWN_COLS, ('ft_col_file', 'ft_pb_col_id', 'ft_col_size', 'ft_col_time'), (160, 60, 70, 90),
            dict(id=['0xFFFF', g('ft_pb_id_wait')], size=['999.99 KiB'], time=['00.00. 00:00']), rows=2)
        frame.pack(fill=tk.BOTH, expand=True)
        self._tree_own.bind('<<TreeviewSelect>>', lambda e: self._buttons())
        self._air = ttk.Label(box, justify=tk.LEFT, wraplength=WRAP)
        self._air.pack(anchor='w', pady=(3, 0))
        btns = ttk.Frame(box)
        btns.pack(fill=tk.X, pady=(3, 0))
        self._btn_add = ttk.Button(btns, text=g('ft_pb_btn_add'), command=self._add)
        self._btn_add.pack(side=tk.LEFT)
        Tooltip(self._btn_add, g('ft_pb_tip_add'))
        self._btn_remove = self._button(btns, 'ft_pb_btn_remove', self._remove, 'ft_pb_tip_remove', padx=(6, 0))
        ttk.Button(btns, text=g('ft_pb_btn_open'), command=lambda: self._open('out_dir')).pack(side=tk.LEFT,
                                                                                               padx=(6, 0))
        self._own_msg = ttk.Label(box, wraplength=WRAP)
        self._own_msg.pack(anchor='w')
        ttk.Label(box, text=g('ft_pb_hint_own'), wraplength=WRAP).pack(anchor='w')

    # ================================================================ refresh
    def refresh(self, force: bool = False):
        now = time.monotonic()
        if not force and now < self._next:
            return
        self._next = now + REFRESH_S
        self.show(self._win._query('pacsat.state') or {})

    def show(self, state: dict):
        from gui.ft.guiFT_Manager import sync_tree, sync_tree_ordered      # the manager imports this module
        self._state = state or {}
        g = self._get
        kind, text = view.switch_text(self._state, g)
        show_state(self._switches, kind, text)
        self._hint.configure(text=view.hint_text(self._state, g))
        sync_tree(self._tree_keys, view.key_rows(self._state, g))
        sync_tree(self._tree_recv, view.received_rows(self._state, g))
        sync_tree(self._tree_srv, view.server_rows(self._state, g))
        sync_tree(self._tree_own, view.own_rows(self._state, g))
        self._air.configure(text=view.air_text(self._state, g))
        if self._counters_open:
            sync_tree_ordered(self._tree_cnt, view.counter_rows(self._state, g))
        if self._focus:
            self._select(self._focus)
        self._buttons()

    def focus_entry(self, entry):
        """ open_pacsat(entry=...): select the key or the server of entry (now, and at the next answer) """
        self._focus = str(entry or '')
        self.refresh(force=True)

    def _select(self, entry):
        which, iid = view.find_entry(self._state, entry)
        tree = {'keys': self._tree_keys, 'servers': self._tree_srv}.get(which)
        if tree is not None and tree.exists(iid):
            tree.selection_set(iid)
            tree.see(iid)
            self._focus = ''

    def _buttons(self):
        running = bool(self._state.get('running'))
        key = bool(self._tree_keys.selection()) and running
        self._btn_request.configure(state='normal' if key else 'disabled')
        self._btn_forget.configure(state='normal' if key else 'disabled')
        self._btn_delete.configure(state='normal' if self._tree_recv.selection() and running else 'disabled')
        self._btn_remove.configure(state='normal' if self._tree_own.selection() else 'disabled')

    def _toggle_counters(self):
        self._counters_open = not self._counters_open
        if self._counters_open:
            from gui.ft.guiFT_Manager import sync_tree_ordered
            sync_tree_ordered(self._tree_cnt, view.counter_rows(self._state, self._get))
            self._cnt_frame.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(8, 0))
        else:
            self._cnt_frame.pack_forget()
        self._cnt_btn.configure(text=self._get('ft_pb_btn_counters_hide' if self._counters_open
                                               else 'ft_pb_btn_counters_show'))

    # ================================================================ commands (facade)
    def _done(self, label, ok_key: str, what: str):
        def done(ok, error=''):
            try:
                if ok:
                    show_state(label, 'up', self._get(ok_key).format(what))
                else:
                    show_state(label, 'down', self._get('ft_pb_fail').format(view.error_text(error, self._get)))
                self.refresh(force=True)
            except tk.TclError:
                pass                    # the window was closed meanwhile
        return done

    def _key(self):
        sel = self._tree_keys.selection()
        return sel[0] if sel else ''

    def _key_name(self, key: str) -> str:
        values = self._tree_keys.item(key, 'values') if key and self._tree_keys.exists(key) else ()
        return str(values[1]) if len(values) > 1 else key

    def _request_now(self):
        key = self._key()
        if key:
            self._win._call('pacsat.request_now', self._done(self._rx_msg, 'ft_pb_ok_request', self._key_name(key)),
                            entry_id=key)

    def _forget(self):
        key = self._key()
        if key:
            self._win._call('pacsat.forget', self._done(self._rx_msg, 'ft_pb_ok_forget', self._key_name(key)),
                            entry_id=key)

    def _ask(self, key: str, *args) -> bool:
        try:
            return bool(messagebox.askyesno(self._get('ft_tab_pacsat'), self._get(key).format(*args), default='no',
                                            parent=self._win))
        except tk.TclError:
            return False

    def _delete(self):
        sel = self._tree_recv.selection()
        if not sel:
            return
        call, name = sel[0].split('/', 1)
        if self._ask('ft_pb_delete_q', name, call):
            self._win._call('pacsat.delete_received', self._done(self._rx_msg, 'ft_pb_ok_delete', name),
                            call=call, name=name)

    def _add(self):
        try:
            path = filedialog.askopenfilename(parent=self._win, title=self._get('ft_pb_btn_add'))
        except tk.TclError:
            return
        if path:
            name = path.replace('\\', '/').rsplit('/', 1)[-1]
            self._win._call('pacsat.out_add', self._done(self._own_msg, 'ft_pb_ok_add', name), path=path)

    def _remove(self):
        sel = self._tree_own.selection()
        if sel and self._ask('ft_pb_remove_q', sel[0]):
            self._win._call('pacsat.out_remove', self._done(self._own_msg, 'ft_pb_ok_remove', sel[0]), name=sel[0])

    def _open(self, which: str):
        ft_view.open_folder(str((self._state.get('paths') or {}).get(which, '')))

    def _help(self):
        try:
            messagebox.showinfo(self._get('ft_pb_help_title'), view.help_text(self._get), parent=self._win)
        except tk.TclError:
            pass                        # the window was closed meanwhile
