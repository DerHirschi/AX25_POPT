"""
Notification popup (target 'popup' of core/notify; user order R31/R32 over DEV-Koordination).

Not modal: PoPT goes on. Messages collect in one window as a list; "OK" confirms the selected
(or the first) message, "All OK" all of them; the window closes when the list is empty.
Closing the window with the window manager only minimises it: the messages wait for OK.
Tk only in the main thread: the GUI tasker calls tasker() every second, which takes the
messages from the queue of core/notify/popup.py. List logic: gui/notify_popup_model.py.
"""
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiMain.ui_access import _collector_of, remote
from gui.guiToplevelBase import set_popt_icon
from gui.notify_popup_model import PopupList
from gui.settings import core_link
from gui.routing.common import theme_background, theme_foreground

DETAIL_LINES = 6            # fixed height of the detail box: the window does not jump (review DEV-GUI SOLL 2)
OFFSET = (50, 50)           # place next to the main window, like PoPTToplevel

_win = None


BUSY_TICKS = 10             # a notify.popup_take without answer is given up after this many ticks
WAIT_MAX_S = 30.0           # S3.4b: without the event notify_waiting the tasker still asks after this long
_busy = {'job': 0, 'ticks': 0, 'asked': None}   # the notify.popup_take in flight: one at a time; when last asked


def tasker(master):
    """ GUI tasker (1 s): ask the core for new notifications (notify.popup_take, R62b). Never raises.
        master: the main window object (it carries the core's client); the popup opens on its Tk root main_win """
    if remote(master):
        return      # PRIO 137: notify.popup_take is the core's computer's alone - a remote GUI never asks it each tick
    if _busy['job']:
        _busy['ticks'] += 1
        if _busy['ticks'] < BUSY_TICKS:
            return
    _busy['ticks'] = 0
    col = _collector_of(master)
    flag = getattr(col, 'notify_waiting', None)
    if not _due(col, flag):
        return
    win = getattr(master, 'main_win', None) or master
    job, _reason = core_link.call_result(master, 'notify.popup_take', lambda ok, err, res: _taken(win, ok, res))
    if not job and flag is True:
        col.notify_waiting = True           # not sent: the waiting messages are asked for in the next tick
    _busy['job'] = job if job and not _busy.get('done') else 0
    _busy.pop('done', None)


def _due(col, flag) -> bool:
    """ S3.4b: ask the core only when it said messages wait (event notify_waiting, TkUiCollector), at the start
    and after a resync, and else at most every WAIT_MAX_S; without a collector every tick as before """
    if not isinstance(flag, bool):
        return True
    now = time.monotonic()
    asked = _busy.get('asked')
    if not flag and asked is not None and now - asked < WAIT_MAX_S:
        return False
    col.notify_waiting = False
    _busy['asked'] = now
    return True


def _taken(master, ok, result):
    """ the answer of notify.popup_take (Tk thread) """
    _busy['job'], _busy['done'] = 0, True
    items = [tuple(i) for i in (result or {}).get('items') or ()] if ok and isinstance(result, dict) else []
    if items:
        show(master, items)


def show(master, items):
    """ add [(time, text)] to the window (opens it) """
    global _win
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
        self.minsize(420, 260)
        set_popt_icon(self)
        try:
            self.geometry(f"+{master.winfo_x() + OFFSET[0]}+{master.winfo_y() + OFFSET[1]}")
        except (tk.TclError, AttributeError):
            pass                    # no main window position: the window manager places it
        frame = ttk.Frame(self, padding=(10, 8))
        frame.pack(fill='both', expand=True)
        self._count = ttk.Label(frame)
        self._count.pack(anchor='w')
        box = ttk.Frame(frame)
        box.pack(fill='both', expand=True, pady=(4, 4))
        self._lb = tk.Listbox(box, height=8, width=70, activestyle='dotbox', exportselection=False,
                              highlightthickness=0, **self._colours())
        scroll = ttk.Scrollbar(box, orient='vertical', command=self._lb.yview)
        self._lb.configure(yscrollcommand=scroll.set)
        self._lb.pack(side='left', fill='both', expand=True)
        scroll.pack(side='left', fill='y')
        self._lb.bind('<<ListboxSelect>>', lambda _e: self._show_detail())
        dbox = ttk.Frame(frame)
        dbox.pack(fill='x')
        self._detail = tk.Text(dbox, height=DETAIL_LINES, width=70, wrap='word', state='disabled',
                               highlightthickness=0, **self._colours())
        dscroll = ttk.Scrollbar(dbox, orient='vertical', command=self._detail.yview)
        self._detail.configure(yscrollcommand=dscroll.set)
        self._detail.pack(side='left', fill='x', expand=True)
        dscroll.pack(side='left', fill='y')
        btns = ttk.Frame(frame)
        btns.pack(anchor='e', pady=(6, 0))
        self._ok_btn = ttk.Button(btns, text=self._get('notify_popup_ok'), command=self.ack)
        self._ok_btn.pack(side='left')
        ttk.Button(btns, text=self._get('notify_popup_all_ok'), command=self.ack_all).pack(side='left', padx=(6, 0))
        self._lb.bind('<Return>', lambda _e: self.ack())
        self._lb.bind('<Delete>', lambda _e: self.ack())

    def _get(self, key: str) -> str:
        return get_strTab(key, self._lang)

    def _colours(self) -> dict:
        """ tk widgets follow the ttk theme (GUI-64: no white list under awdark) """
        ret = {}
        background, foreground = theme_background(self), theme_foreground(self)
        if background:
            ret['background'] = background
        if foreground:
            ret['foreground'] = foreground
        return ret

    # ------------------------------------------------------------------ list
    def add(self, items):
        """ New messages: a chosen row stays chosen (OK must hit what the sysop reads, review SOLL 1);
            a new window shows the newest one. """
        sel = self._lb.curselection()
        lost_before = self._list.lost
        self._list.add(items)
        if sel:
            select = max(0, int(sel[0]) - (self._list.lost - lost_before))
        else:
            select = len(self._list) - 1
        self._refresh(select=select)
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
        self._detail.configure(state='normal')
        self._detail.delete('1.0', 'end')
        self._detail.insert('1.0', self._list.text(self._selected()))
        self._detail.configure(state='disabled')

    def detail(self) -> str:
        """ tests """
        return self._detail.get('1.0', 'end-1c')

    def rows(self) -> list:
        """ tests """
        return self._list.rows()
