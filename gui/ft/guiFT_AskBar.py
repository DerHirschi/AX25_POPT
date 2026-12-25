"""
Accept bar for incoming files (DEV-FileTransfer S6, SKIZZE_FT_GUI section 3): not modal, above the QSO of the
channel shown (DEV-GUI hooks it into QsoFrame; GUI>FILETRANSFER-1). Also used in the details of the FT manager.

    bar = AskBar(parent, owner)     creating one tells the core that questions can be answered (ft.ask_available
                                    with the bar's own id; show / hide / refresh say it again every HEARTBEAT_S,
                                    so a bar that dies without a word counts as gone after the core's lease);
                                    owner: the main window (its facade client, gui/guiMain/ui_access)
    bar.show(ask)                   ask: one question of the query ft.asks; refreshes the countdown
    bar.hide()                      both also map / unmap the bar with the geometry manager the parent used
                                    (pack or grid, the options are kept)
    bar.refresh(ch_index)           convenience for a tasker: show the open question of the channel, or hide

Buttons: accept / always from <call> / refuse / never from <call>. 'Always' and 'never' are disabled when the
call is not checked (via a node, R17 MUSS-1); they write the FT config, so they go as ft.answer_remember (admin),
accept / refuse as ft.answer (operator). No timer of its own: the caller refreshes (tasker / after()).
"""
import itertools
import time
import tkinter as tk
from tkinter import ttk

from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.ft import ft_view
from gui.guiMain import ui_access
from gui.settings.port_settings.common import show_state


HEARTBEAT_S = 10                # well inside the core's lease (ax25_ft/ft_ask.FRONT_LEASE_S, 30 s)
_bar_numbers = itertools.count(1)


def pending_ask(asks, ch_index):
    """ the oldest open question of a channel from the ft.asks answer (dict), None if there is none """
    for ask in asks or ():
        if ask.get('ch_index') == ch_index:
            return dict(ask)
    return None


class AskBar(ttk.Frame):
    def __init__(self, parent, owner=None, on_answer=None, **kw):
        ttk.Frame.__init__(self, parent, padding=(8, 4), **kw)
        self._owner = owner
        self._front = f'askbar{next(_bar_numbers)}'
        self._said = 0.0                # monotonic time of the last ft.ask_available(True)
        self._gone = False
        self._on_answer = on_answer
        self._lang = POPT_CFG.get_guiCFG_language()
        self._ask = None
        self._shown = None          # last texts (only set widgets that changed, DEV-GUI)
        self._geom = None           # (manager, options) while unmapped by hide()
        self._title = ttk.Label(self, font=('TkDefaultFont', 10, 'bold'))
        self._title.grid(row=0, column=0, columnspan=4, sticky='w')
        self._line = ttk.Label(self)
        self._line.grid(row=1, column=0, columnspan=3, sticky='w')
        self._left = ttk.Label(self)
        self._left.grid(row=1, column=3, sticky='e')
        self._btns = {}
        for col, choice in enumerate(('accept', 'always', 'deny', 'never')):
            btn = ttk.Button(self, command=lambda c=choice: self._answer(c))
            btn.grid(row=2, column=col, sticky='w', padx=(0, 6), pady=(4, 0))
            self._btns[choice] = btn
        self.columnconfigure(3, weight=1)
        self._keep_alive(force=True)
        self.bind('<Destroy>', self._on_destroy, add='+')

    def _get(self, key):
        return get_strTab(key, self._lang)

    def _on_destroy(self, event=None):
        if event is None or event.widget is self:
            self._gone = True
            ui_access.core_call(self._owner, 'ft.ask_available', flag=False, front=self._front)

    def _keep_alive(self, force: bool = False):
        """ tell the core again that this bar can answer (its lease runs out otherwise) """
        if self._gone:
            return                      # destroyed: never there again
        now = time.monotonic()
        if force or now - self._said >= HEARTBEAT_S:
            self._said = now
            ui_access.core_call(self._owner, 'ft.ask_available', flag=True, front=self._front)

    @property
    def ask(self):
        return self._ask

    def show(self, ask):
        self._keep_alive()
        if not ask:
            self.hide()
            return
        self._ask = ask
        call = ask['call']
        texts = (
            self._get('ft_ask_title').format(ask['ch_index'], call),
            self._get('ft_ask_line').format(ask['name'], ask['size'] if ask['size'] is not None else '?',
                                            ask['proto'],
                                            self._get(ft_view.det_key(ask))),
            self._get('ft_ask_left').format(ft_view.fmt_secs(ask['remaining'])),
            ask['direct'], call,
        )
        self._set_visible(True)
        if texts != self._shown:
            self._shown = texts
            self._title.configure(text=texts[0])
            show_state(self._line, 'up' if ask['direct'] else 'wait', texts[1])
            self._left.configure(text=texts[2])
            self._btns['accept'].configure(text=self._get('ft_ask_accept'))
            self._btns['deny'].configure(text=self._get('ft_ask_deny'))
            self._btns['always'].configure(text=self._get('ft_ask_always').format(call),
                                           state='normal' if ask['direct'] else 'disabled')
            self._btns['never'].configure(text=self._get('ft_ask_never').format(call),
                                          state='normal' if ask['direct'] else 'disabled')

    def hide(self):
        self._keep_alive()
        self._ask = None
        self._shown = None
        self._set_visible(False)

    def _set_visible(self, flag: bool):
        try:
            if flag:
                if self._geom is not None:
                    manager, info = self._geom
                    self._geom = None
                    if manager == 'pack':
                        self.pack(**info)
                    elif manager == 'grid':
                        self.grid()
                return
            manager = self.winfo_manager()
            if manager == 'pack':
                info = dict(self.pack_info())
                info.pop('in', None)
                self._geom = ('pack', info)
                self.pack_forget()
            elif manager == 'grid':
                self._geom = ('grid', None)
                self.grid_remove()
        except tk.TclError:
            pass

    def refresh(self, ch_index) -> bool:
        """ True while a question of the channel is shown """
        ask = pending_ask(ui_access.core_query(self._owner, 'ft.asks'), ch_index)
        if ask is None:
            self.hide()
            return False
        self.show(ask)
        return True

    def _answer(self, choice: str):
        ask = self._ask
        if ask is None:
            return
        name = 'ft.answer_remember' if choice in ('always', 'never') else 'ft.answer'
        ui_access.core_call(self._owner, name, ask_id=int(ask['ask_id']), choice=choice)
        self.hide()
        if callable(self._on_answer):
            try:
                self._on_answer(ask, choice)
            except tk.TclError:
                pass
