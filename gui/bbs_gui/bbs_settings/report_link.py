"""
B11 (gap audit group B, user 29.12.): the way from the BBS settings to the monthly report of the box (PRIO 54). The
report is set up in Settings › Notifications (inner tab 'Monthly report'); before, the BBS settings did not say so.

ReportLink(parent, bbs_win, get, lang): in the button row of the BBS settings (every tab), one line
'Monthly report: [Settings › Notifications …]', the long text as a tip.
The button closes the BBS settings the way Cancel does (unsaved changes are asked first; 'No' keeps the window and
nothing opens) - only one settings window can be open (SETTINGS_EXCLUSIVE) - and opens the settings window on the
notifications page, inner tab monthly report. Local and remote GUI alike (the page is a core page, remote_pages).
"""
import tkinter as tk
from tkinter import ttk

from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip

SETTINGS_KEY = 'all_sett'           # gui/guiMain/guiMain_ToplevelManager.SETTINGS_WINDOWS
PAGE_KEY = 'notify_settings'        # gui/settings/guiSettingsMain


def button_text(lang: int) -> str:
    return f"{get_strTab('settings', lang)} › {get_strTab(PAGE_KEY, lang)} …"


def _alive(win) -> bool:
    try:
        return bool(win.winfo_exists())
    except (tk.TclError, AttributeError):
        return False


def open_report_settings(main_win) -> bool:
    """ the settings window on the notifications page, inner tab monthly report -> page shown """
    manager = getattr(main_win, 'toplevel_manager', None)
    if manager is None:
        return False
    win = manager.open_settings_window(SETTINGS_KEY)
    if win is None or not hasattr(win, 'show_tab') or not win.show_tab(PAGE_KEY):
        return False
    page = win.page(PAGE_KEY) if hasattr(win, 'page') else None
    if page is not None and hasattr(page, 'show_report'):
        page.show_report()
    return True


def jump(bbs_win) -> bool:
    """ close the BBS settings like Cancel, then open the report page; False: the sysop kept the window """
    main_win = getattr(bbs_win, '_root_win', None)
    abort = getattr(bbs_win, '_abort_btn', None)
    if main_win is None or abort is None:
        return False
    abort()
    if _alive(bbs_win):
        return False            # 'No' to discarding the changes: stay
    return open_report_settings(main_win)


class ReportLink(ttk.Frame):
    def __init__(self, parent, bbs_win, get, lang: int):
        ttk.Frame.__init__(self, parent)
        self._bbs_win = bbs_win
        self._label = ttk.Label(self, text=get('bbs_report_link') + ':', padding=0)
        self._label.grid(row=0, column=0, sticky='w')
        # Toolbutton as the import line's button: as low as a text line (the tab is full with +10 % fonts)
        self.button = ttk.Button(self, text=button_text(lang), command=self.jump, style='Toolbutton',
                                 takefocus=True, padding=(6, 0))
        self.button.grid(row=0, column=1, sticky='w', padx=(6, 0))
        tip = get('bbs_report_link_tip')
        self._tips = [Tooltip(w, tip) for w in (self._label, self.button)]

    def jump(self) -> bool:
        return jump(self._bbs_win)
