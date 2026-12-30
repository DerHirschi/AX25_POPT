"""
BBS settings, tab "General": the mail import line (R66 gap audit, KOORDINATION go 26.12., decision A).

    ! Mail import: data/bbs/import/              [Open folder]

One line (the tab is full with +10 % fonts). The folder is fixed (cfg.constant) and only shown, never edited; the tooltip names the file import.poxt. The last
import is in the tooltip of the line (time, stored, not stored, left out, not queued); a '!' in red before the label
says without the tooltip that the last import had an error (format error, a mail not stored or not queued).
Folder and last import come from the query bbs.import_state (admin): a closed core gets no answer, then 'Open
folder' stays grey and the tooltip says so. A remote GUI (KOORDINATION>BBS-230) gets the last import but no folder
of the PoPT computer: the mark and the numbers as locally, 'Open folder' grey (it would open a folder of the remote
computer), the tooltip ends with 'only at the PoPT computer'. 'Open folder' runs only the file manager of the
system (gui/ft/ft_view.open_folder) with the folder the core answered - a fixed path, no user input. The import
itself has no switch: a file put there is taken.
"""
import time
from collections.abc import Mapping
import tkinter as tk
from tkinter import ttk

from cfg.constant import CFG_bbs_import_path
from gui.bbs_gui.bbs_settings.bbs_link import when_done
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiMain.ask_again import AskAgain, after_again
import fnc.date_fmt as date_fmt  # PRIO 184 (rest d): the date format of the GUI

QUERY = 'bbs.import_state'


def shown_path() -> str:
    """ the folder (the file name is in the tooltip: the whole path did not fit with +10 % fonts, uk/fr) """
    return CFG_bbs_import_path


def _when(last) -> str:
    try:
        return date_fmt.strftime('%d.%m. %H:%M', time.localtime(float(last['time'])))
    except (KeyError, TypeError, ValueError, OverflowError, OSError):
        return '-'


def _count(last, key) -> int:
    try:
        return max(0, int(last.get(key) or 0))
    except (TypeError, ValueError):
        return 0


def state_text(get, last) -> str:
    """ the first line of the tooltip: the last import ({} -> none since the start); get(key) -> text. Mails not
        taken (not stored, left out, not queued) as one number, each in state_detail """
    if not isinstance(last, Mapping) or not last.get('time'):
        return get('bbs_import_none')
    if last.get('bad'):
        return get('bbs_import_last_bad').format(_when(last))
    text = get('bbs_import_last').format(_when(last), _count(last, 'stored'))
    rest = sum(_count(last, key) for key in DETAIL_KEYS)
    if rest:
        text += get('bbs_import_rest').format(rest)
    return text


DETAIL_KEYS = ('failed', 'skipped', 'not_queued')
ERROR_KEYS = ('failed', 'not_queued')          # 'skipped' protects from a copy, no error
MARK = '!'
MARK_COLOUR = '#d00000'


def had_error(last) -> bool:
    """ the last import had an error: format error, a mail not stored, or stored but not queued """
    if not isinstance(last, Mapping) or not last.get('time'):
        return False
    return bool(last.get('bad')) or any(_count(last, key) for key in ERROR_KEYS)


def state_detail(get, last) -> str:
    """ the tooltip of the line: the last import, each number of it, and what the folder is for """
    if not isinstance(last, Mapping) or not last.get('time') or last.get('bad'):
        return '\n'.join([state_text(get, last), get('bbs_tip_import')])
    parts = [get(f'bbs_import_{key}').format(_count(last, key)) for key in DETAIL_KEYS if _count(last, key)]
    return '\n'.join([state_text(get, last)] + parts + [get('bbs_tip_import')])


class ImportLine(ttk.Frame):
    def __init__(self, parent, link, get, opener=None):
        ttk.Frame.__init__(self, parent)
        self._link = link
        self._get = get
        self._opener = opener          # tests; None: ft_view.open_folder
        self._folder = ''
        self.columnconfigure(2, weight=1)
        self._mark = ttk.Label(self, text='', padding=0, foreground=MARK_COLOUR, font='TkHeadingFont')
        self._mark.grid(row=0, column=0, sticky='w', padx=(0, 2))
        self._label = ttk.Label(self, text=get('bbs_import_lbl') + ':', padding=0)
        self._label.grid(row=0, column=1, sticky='w')
        self._path = ttk.Label(self, text=shown_path(), padding=0)
        self._path.grid(row=0, column=2, sticky='w', padx=(6, 6))
        # Toolbutton: no default ring, as low as a text line - the tab is full with +10 % fonts (classic: a TButton
        # is 39 px high); it keeps the keyboard focus
        self._btn = ttk.Button(self, text=get('bbs_import_open'), command=self.open_folder, style='Toolbutton',
                               takefocus=True, padding=(6, 0))
        self._btn.grid(row=0, column=3, sticky='e')
        self._btn.state(['disabled'])
        self._tip_text = get('bbs_import_local_only')
        self._tips = [Tooltip(w, self.tip_text) for w in (self._mark, self._label, self._path, self._btn)]
        self.refresh()

    def tip_text(self) -> str:
        return self._tip_text

    def refresh(self):
        when_done(self, self._link.query_then(QUERY), self._answer)

    def _answer(self, res):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        kind, value = res
        if kind != 'ok' or not isinstance(value, Mapping):
            # NETMAP-LEER (R73): no answer is not 'local only' - asked again later (a real answer decides)
            if getattr(self, '_again', None) is None:
                self._again = AskAgain()
            after_again(self, self._again, self.refresh)
        elif getattr(self, '_again', None) is not None:
            self._again.answered()
        if kind == 'ok' and isinstance(value, Mapping) and value.get('remote'):
            # remote GUI (BBS-230): the last import as locally, nothing to open on this computer
            self._folder = ''
            self._btn.state(['disabled'])
            last = value.get('last')
            self._mark.configure(text=MARK if had_error(last) else '')
            self._tip_text = state_detail(self._get, last) + '\n' + self._get('bbs_import_remote')
            return
        if kind != 'ok' or not isinstance(value, Mapping) or not str(value.get('folder') or ''):
            # no core: the path stays as text, nothing to open here
            self._folder = ''
            self._btn.state(['disabled'])
            self._mark.configure(text='')
            self._tip_text = self._get('bbs_import_local_only')
            return
        self._folder = str(value['folder'])
        self._btn.state(['!disabled'])
        last = value.get('last')
        self._mark.configure(text=MARK if had_error(last) else '')
        self._tip_text = state_detail(self._get, last)

    def open_folder(self) -> bool:
        if not self._folder:
            return False
        opener = self._opener
        if opener is None:
            from gui.ft.ft_view import open_folder as opener
        try:
            return bool(opener(self._folder))
        except Exception:       # noqa: BLE001  never a traceback from a file manager
            return False
