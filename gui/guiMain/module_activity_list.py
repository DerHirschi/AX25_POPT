"""
N131 M4 c (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md 4): the list behind the sign ⧉ of the alarm bar - what
keeps running in the core while its GUI module is hidden, one row per item ("Mailbox: new mail  [Show module]").
'Show module' only sets the module's tick in gui_cfg_modules and rebuilds the GUI (module_hint.show_module +
main_gui.apply_modules), no restart, nothing in the core. The items come from gui/module_activity.activity()
(the alarm bar's tasker), the window shows them and follows while it is open.

    win = ActivityList(main_gui, items)     items: [(module, text_key, args)]
    win.show(items)                         new items (the list follows; empty: says so)
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import set_popt_icon

WRAP = 420


def item_text(item, lang) -> str:
    """ what runs, e.g. 'Mailbox: new mail' (the act_* texts name their module themselves) """
    _module, key, args = item
    text = get_strTab(key, lang)
    try:
        return text.format(*args)
    except (IndexError, KeyError, ValueError):     # a text without the place for its number: shown as it is
        return text


class ActivityList(tk.Toplevel):
    def __init__(self, main_gui, items, on_close=None):
        super().__init__(main_gui.main_win)
        self._main_gui = main_gui
        self._on_close = on_close
        self._lang = POPT_CFG.get_guiCFG_language()
        self.title(get_strTab('act_list_title', self._lang))
        set_popt_icon(self)
        self.resizable(False, False)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e: self.close())
        self.bind('<Destroy>', self._destroyed, add='+')    # destroyed another way: the alarm bar forgets it
        self._body = ttk.Frame(self, padding=(10, 8))
        self._body.pack(fill='both', expand=True)
        self._items = None
        self.show(items)

    def show(self, items):
        items = list(items or ())
        if items == self._items:
            return
        self._items = items
        for child in self._body.winfo_children():
            child.destroy()
        if not items:
            ttk.Label(self._body, text=get_strTab('act_list_none', self._lang), wraplength=WRAP,
                      justify='left').grid(row=0, column=0, sticky='w')
            return
        shown = []
        for row, item in enumerate(items):
            ttk.Label(self._body, text=item_text(item, self._lang), wraplength=WRAP,
                      justify='left').grid(row=row, column=0, sticky='w', pady=2)
            if item[0] in shown:
                continue                # one button per module (the first of its rows)
            shown.append(item[0])
            ttk.Button(self._body, text=get_strTab('mod_show', self._lang),
                       command=lambda m=item[0]: self.show_module(m)).grid(row=row, column=1, sticky='e',
                                                                            padx=(10, 0), pady=2)

    def show_module(self, module: str):
        """ the module's tick set, the GUI rebuilt (menu, side pages, alarm icons) - its row leaves the list """
        from gui.guiMain.module_hint import show_module
        try:
            show_module(self._main_gui, module)
        except Exception as ex:     # noqa: BLE001 - not stored (logged): the list stays as it is
            logger.warning(f"GUI-Main: module {module!r} not shown: {ex}")
            return
        apply = getattr(self._main_gui, 'apply_modules', None)
        if callable(apply):
            apply()
        self.show([item for item in self._items or () if item[0] != module])

    def close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass                    # gone already

    def _destroyed(self, event):
        if event.widget is self and self._on_close is not None:
            on_close, self._on_close = self._on_close, None
            on_close(self)
