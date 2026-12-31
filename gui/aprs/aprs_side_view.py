"""
Side tab 'APRS' (user wish 22.12., KOORDINATION>APRS-31): the APRS messages like the BBS tab lists mails.

Tk thread only. The rows come from the Tk-free model ax25aprs/aprs_msg_side.py (message pool of the core);
new incoming messages are highlighted. A double click (or Return) opens the APRS message window on that
conversation, the button opens the new message window. Nothing here sends: sending stays in the message
window, the send behaviour is unchanged. The row menu only opens and copies (rule N5).
DEV-GUI puts the frame into the flat side tab row and couples the alarm sign (new_count()).
"""
import tkinter as tk
from tkinter import ttk

from ax25aprs.aprs_msg_side import conv_of, new_count, rows_key, side_rows, status_cell
from cfg.logger_config import logger
from gui.aprs import aprs_ui
from gui.aprs.aprs_read_marks import CoreReadMarks
from gui.aprs.aprs_row_actions import call_entries
from gui.gui_classes.guiCL_row_menu import RowMenu
from gui.gui_classes.guiCL_tooltip import Tooltip

WRAP = 280
# column, heading key, width, stretch
COLUMNS = (('time', 'aprs_side_col_time', 78, False),
           ('frm', 'aprs_side_col_from', 72, False),
           ('to', 'aprs_side_col_to', 72, False),
           ('text', 'aprs_side_col_text', 120, True),
           ('st', 'aprs_side_col_status', 62, False))


class APRSMsgSideView(ttk.Frame):
    def __init__(self, parent, gui_root, tr, height=12, marks=None):
        super().__init__(parent)
        self._gui_root = gui_root
        self._tr = tr
        self._marks = CoreReadMarks(self, on_new=self._came) if marks is None else marks     # aprs.read_marks
        self._rows = {}
        self._key = None
        self._new = 0
        self._build(height)

    # ------------------------------------------------------------------ build
    def _build(self, height):
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        cols = tuple(c[0] for c in COLUMNS)
        tree = ttk.Treeview(self, columns=cols, show='headings', selectmode='browse', height=height)
        for col, key, width, stretch in COLUMNS:
            tree.heading(col, text=self._tr(key))
            tree.column(col, width=width, minwidth=30, stretch=stretch)
        bar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=tree.yview)
        tree.configure(yscrollcommand=bar.set)
        tree.grid(row=0, column=0, sticky='nsew')
        bar.grid(row=0, column=1, sticky='ns')
        tree.tag_configure('new', font='TkHeadingFont')
        tree.bind('<Double-1>', self._on_double)
        tree.bind('<Return>', self._on_double)
        self._tree = tree
        Tooltip(tree, self._tip_text)
        RowMenu(tree, (('action', 'aprs_side_open', lambda iid: self.open_conversation(iid), '#iid'),
                       ('sep',)) + tuple(call_entries(self._gui_root, 'frm')), self._tr)

        btns = ttk.Frame(self)
        btns.grid(row=1, column=0, columnspan=2, sticky='we', pady=(4, 0))
        btns.columnconfigure(0, weight=1)
        btns.columnconfigure(1, weight=1)
        self._btn_open = ttk.Button(btns, text=self._tr('aprs_side_open'), command=self._open_selected)
        self._btn_new = ttk.Button(btns, text=self._tr('aprs_side_new_msg'), command=self.new_message)
        self._btn_open.grid(row=0, column=0, sticky='we', padx=(0, 4))
        self._btn_new.grid(row=0, column=1, sticky='we')
        Tooltip(self._btn_new, lambda: self._tr('aprs_side_new_tip'))
        tree.bind('<<TreeviewSelect>>', lambda _e: self._update_buttons())

        self._locked = None             # GCV-30: the note over the empty list (role may not read the messages)
        self._state = ttk.Label(self, wraplength=WRAP, justify='left')
        self._state.grid(row=2, column=0, columnspan=2, sticky='we', pady=(4, 0))
        self._update_buttons()

    # ------------------------------------------------------------------ data
    def _messages(self) -> list:
        # query aprs.msg_pool (Fern-GUI S2 order 5); no APRS core / no answer (early start, closing): empty list
        pool = aprs_ui.unpacked(aprs_ui.kept(self, 'aprs.msg_pool', None, self._came)) or {}     # R68: no waiting
        return list(pool.get('message') or [])

    def _own_calls(self):
        return list(aprs_ui.cfg(self).get_stat_CFG_keys())

    def _selected(self):
        sel = self._tree.selection()
        return sel[0] if sel else None

    def new_count(self) -> int:
        """ new incoming messages in the list (alarm sign, DEV-GUI) """
        return self._new

    # ------------------------------------------------------------------ tasker
    def tasker(self) -> bool:
        """ called while the tab is shown; redraws only on a change """
        if isinstance(self._marks, CoreReadMarks):
            self._marks.refresh()
        rows = side_rows(self._messages(), self._own_calls(), self._marks)
        key = rows_key(rows)
        if key != self._key:
            self._key = key
            self._fill(rows)
        return False

    def refresh(self):
        self._key = None
        self.tasker()

    def _came(self):
        """ R68: messages or read marks came from the core (asked without waiting): redraw on a change """
        try:
            if self.winfo_exists():
                self.tasker()
        except tk.TclError:
            pass                        # the window closed meanwhile

    def _fill(self, rows):
        sel = self._selected()
        tree = self._tree
        tree.delete(*tree.get_children())
        self._rows = {}
        for row in rows:
            self._rows[row['iid']] = row
            tags = ('new',) if row['status'] == 'new' else ()
            tree.insert('', tk.END, iid=row['iid'], tags=tags,
                        values=(row['time'], row['from'], row['to'], row['text'],
                                status_cell(row['status'], self._tr)))
        if sel is not None and tree.exists(sel):
            tree.selection_set(sel)
        self._new = new_count(rows)
        # GCV-30: the remote login's role may not read the messages - said in the empty list (an overlay: the tab
        # keeps its height), not an empty list without a word
        locked = not rows and aprs_ui.not_offered(self, 'aprs.msg_pool')
        self._show_locked(locked)
        if locked:
            self._state.configure(text='')
        elif not rows:
            self._state.configure(text=self._tr('aprs_side_empty'))
        else:
            self._state.configure(text=self._tr('aprs_side_count').format(len(rows), self._new))
        self._update_buttons()

    def _show_locked(self, locked: bool):
        lbl = self._locked
        if not locked:
            if lbl is not None:
                lbl.place_forget()
            return
        if lbl is None:
            from gui.guiMain.unread_note import role_text
            lbl = self._locked = ttk.Label(self._tree, text=role_text(self._tr('aprs_mw_title')), foreground='red',
                                           wraplength=WRAP, justify='center', anchor='center')
        lbl.place(relx=0.5, rely=0.55, anchor='center')

    def _update_buttons(self):
        self._btn_open.state(['!disabled'] if self._selected() else ['disabled'])

    def _tip_text(self) -> str:
        row = self._rows.get(self._selected() or '')
        if not row:
            return ''
        return f"{row['from']} → {row['to']}  {row['time']}\n{row['full_text']}"

    # ------------------------------------------------------------------ actions
    def _on_double(self, _event=None):
        iid = self._selected()
        if iid:
            self.open_conversation(iid)
        return 'break'

    def _open_selected(self):
        iid = self._selected()
        if iid:
            self.open_conversation(iid)

    def _window(self):
        manager = self._gui_root.toplevel_manager
        manager.open_window('aprs_msg')
        return manager.aprs_pn_msg_win

    def open_conversation(self, iid) -> bool:
        """ message window on the conversation of row iid (it marks the conversation read) """
        own, peer = conv_of(iid)
        if not own or not peer:
            return False
        show = getattr(self._window(), 'show_conversation', None)
        if not callable(show):
            logger.warning('APRS side tab: message window has no show_conversation')
            return False
        done = bool(show(own, peer))
        self.refresh()
        return done

    def new_message(self) -> bool:
        """ message window and its new message window, empty; nothing is sent """
        new = getattr(self._window(), 'new_message', None)
        if not callable(new):
            logger.warning('APRS side tab: message window has no new_message')
            return False
        return bool(new())
