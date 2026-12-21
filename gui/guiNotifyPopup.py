"""
Notification popup (target 'popup' of core/notify; user order R31/R32 over DEV-Koordination).

Not modal: PoPT goes on. Messages collect in one window as a list; "OK" confirms the selected
(or the first) message, "All OK" all of them; the window closes when the list is empty.
Closing the window with the window manager only minimises it: the messages wait for OK.
Tk only in the main thread: the GUI tasker calls tasker() every second, which takes the
messages from the queue of core/notify/popup.py. List logic: gui/notify_popup_model.py.
"""
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from core.notify import popup
from fnc.str_fnc import get_strTab
from gui.notify_popup_model import PopupList

WRAP = 520

_win = None


def tasker(master):
    """ GUI tasker (1 s): show new notifications. Never raises into the tasker. """
    global _win
    items = popup.take()
    if not items:
        return
    try:
        if _win is None or not _win.winfo_exists():
            _win = NotifyPopupWin(master)
        _win.add(items)
    except tk.TclError:             # main window is closing: the messages are of no use any more
        _win = None


def current():
    """ the open window or None (tests) """
    return _win


class NotifyPopupWin(tk.Toplevel):
    def __init__(self, master):
        tk.Toplevel.__init__(self, master)
        self._lang = POPT_CFG.get_guiCFG_language()
        self._list = PopupList()
        self.title(self._get('notify_popup_title'))
        self.protocol('WM_DELETE_WINDOW', self._minimise)
        self.minsize(420, 220)
        frame = ttk.Frame(self, padding=(10, 8))
        frame.pack(fill='both', expand=True)
        self._count = ttk.Label(frame)
        self._count.pack(anchor='w')
        box = ttk.Frame(frame)
        box.pack(fill='both', expand=True, pady=(4, 4))
        self._lb = tk.Listbox(box, height=8, width=70, activestyle='dotbox', exportselection=False)
        scroll = ttk.Scrollbar(box, orient='vertical', command=self._lb.yview)
        self._lb.configure(yscrollcommand=scroll.set)
        self._lb.pack(side='left', fill='both', expand=True)
        scroll.pack(side='left', fill='y')
        self._lb.bind('<<ListboxSelect>>', lambda _e: self._show_detail())
        self._detail = ttk.Label(frame, wraplength=WRAP, justify='left')
        self._detail.pack(anchor='w', fill='x')
        btns = ttk.Frame(frame)
        btns.pack(anchor='e', pady=(6, 0))
        self._ok_btn = ttk.Button(btns, text=self._get('notify_popup_ok'), command=self.ack)
        self._ok_btn.pack(side='left')
        ttk.Button(btns, text=self._get('notify_popup_all_ok'), command=self.ack_all).pack(side='left', padx=(6, 0))
        self._lb.bind('<Return>', lambda _e: self.ack())
        self._lb.bind('<Delete>', lambda _e: self.ack())

    def _get(self, key: str) -> str:
        return get_strTab(key, self._lang)

    # ------------------------------------------------------------------ list
    def add(self, items):
        self._list.add(items)
        self._refresh(select=len(self._list) - 1)
        try:
            if self.state() == 'iconic':
                self.deiconify()
            self.lift()             # to the front, but no focus grab: typing in a QSO goes on
        except tk.TclError:
            pass                    # window manager without iconify/lift: the list is updated anyway

    def _selected(self) -> int:
        sel = self._lb.curselection()
        return int(sel[0]) if sel else 0

    def ack(self):
        """ OK: confirm the selected message (none selected: the first) """
        index = self._selected()
        self._list.ack(index)
        if not len(self._list):
            self.destroy()
            return
        self._refresh(select=min(index, len(self._list) - 1))

    def ack_all(self):
        self._list.ack_all()
        self.destroy()

    def _minimise(self):
        try:
            self.iconify()
        except tk.TclError:         # no iconify (e.g. transient): keep the window as it is
            pass

    def _refresh(self, select=0):
        self._lb.delete(0, 'end')
        for row in self._list.rows():
            self._lb.insert('end', row)
        if len(self._list):
            self._lb.selection_clear(0, 'end')
            self._lb.selection_set(select)
            self._lb.see(select)
        text = self._get('notify_popup_count').format(len(self._list))
        if self._list.lost:
            text += '  ' + self._get('notify_popup_lost').format(self._list.lost)
        self._count.configure(text=text)
        self._show_detail()

    def _show_detail(self):
        self._detail.configure(text=self._list.text(self._selected()))

    def rows(self) -> list:
        """ tests """
        return self._list.rows()
