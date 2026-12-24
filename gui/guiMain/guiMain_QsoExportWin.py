"""QSO export dialog (DEV-GUI G8b, question 14 stage 1).

Text file for line printers: 80 columns, form feed between pages, CP437 or ASCII. The formatting is in the
Tk-free model gui/gui_classes/qso_export_model.py; here only the options and the file dialog. The existing
"save QSO to file" stays unchanged.

Print (R40, with DEV-TNC): only when core.printer exists. The button sends the same bytes as the file
(core.printer.print_job) in a helper thread; the thread only sets an attribute, an after() tick in the Tk
thread shows the result. Grey while no printer is set up (printer_configured).
"""
import importlib
import importlib.util
import threading
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.guiToplevelBase import PoPTToplevel
from gui.guiMain.ui_access import channel_row
from gui.gui_classes.qso_export_model import (CODECS, PAGE_LINES_DEFAULT, PAGE_LINES_MIN, PAGE_LINES_MAX,
                                              clean_page_lines, export_bytes)

PRINT_POLL_MS = 200
_NO_RESULT = object()


def printer_module():
    """ core.printer (DEV-TNC) or None when this PoPT has none """
    try:
        if importlib.util.find_spec('core.printer') is None:
            return None
        return importlib.import_module('core.printer')
    except (ImportError, ValueError):
        return None


class QsoExportWin(PoPTToplevel):
    def __init__(self, root_win):
        super().__init__(root_win, manager_attr='qso_export_win', resizable=(False, False))
        self.title(self._getTabStr('qexp_title'))
        self._qso_txt = root_win.qso_txt
        has_sel = bool(self._qso_txt.tag_ranges(tk.SEL))
        self._codec_var = tk.StringVar(self, value=CODECS[0])
        self._lines_var = tk.StringVar(self, value=str(PAGE_LINES_DEFAULT))
        self._header_var = tk.BooleanVar(self, value=True)
        self._sel_var = tk.BooleanVar(self, value=has_sel)
        self._printer = printer_module()
        self._print_btn = None
        self._print_result = _NO_RESULT      # set by the print thread only
        self._build(has_sel)
        self.update_idletasks()
        self.geometry(f"+{root_win.main_win.winfo_x() + 80}+{root_win.main_win.winfo_y() + 80}")

    def _build(self, has_sel: bool):
        main = ttk.Frame(self, padding=10)
        main.pack(fill='both', expand=True)
        row = ttk.Frame(main)
        row.pack(fill='x', pady=(0, 6))
        ttk.Label(row, text=self._getTabStr('qexp_codec')).pack(side='left')
        for codec in CODECS:
            ttk.Radiobutton(row, text=codec.upper(), value=codec,
                            variable=self._codec_var).pack(side='left', padx=(10, 0))
        row = ttk.Frame(main)
        row.pack(fill='x', pady=(0, 2))
        ttk.Label(row, text=self._getTabStr('qexp_lines')).pack(side='left')
        ttk.Spinbox(row, from_=PAGE_LINES_MIN, to=PAGE_LINES_MAX, width=5,
                    textvariable=self._lines_var).pack(side='left', padx=(10, 0))
        ttk.Label(main, text=self._getTabStr('qexp_lines_hint')).pack(anchor='w', pady=(0, 6))
        ttk.Checkbutton(main, text=self._getTabStr('qexp_header'),
                        variable=self._header_var).pack(anchor='w')
        ttk.Checkbutton(main, text=self._getTabStr('qexp_selection'), variable=self._sel_var,
                        state='normal' if has_sel else 'disabled').pack(anchor='w', pady=(0, 8))
        btns = ttk.Frame(main)
        btns.pack(fill='x')
        ttk.Button(btns, text=self._getTabStr('qexp_cancel'), command=self.destroy_win).pack(side='right')
        ttk.Button(btns, text=self._getTabStr('qexp_ok'), command=self._save).pack(side='right', padx=(0, 6))
        if self._printer is not None:
            self._print_btn = ttk.Button(btns, text=self._getTabStr('qexp_print'), command=self._print)
            self._print_btn.pack(side='right', padx=(0, 6))
            Tooltip(self._print_btn, self._print_tip)
            if not self._printer_ready():
                self._print_btn.state(['disabled'])
        self._print_state = ttk.Label(main, wraplength=320, justify='left')
        self._print_state.pack(anchor='w', pady=(6, 0))

    # ------------------------------------------------------------------ print
    def _printer_ready(self) -> bool:
        try:
            return bool(self._printer.printer_configured())
        except Exception:                    # noqa: BLE001 - a broken printer config only greys the button
            return False

    def _print_tip(self) -> str:
        return self._getTabStr('qexp_print_tip' if self._printer_ready() else 'qexp_print_off')

    def _print(self):
        if self._printer is None or not self._printer_ready() or self._print_result is not _NO_RESULT:
            return
        data = self.build_bytes()
        self._print_btn.state(['disabled'])
        self._print_state.configure(text=self._getTabStr('qexp_printing'))
        self._print_result = None            # running
        threading.Thread(target=self._print_thread, args=(self._printer.print_job, data),
                         name='qso-export-print', daemon=True).start()
        self.after(PRINT_POLL_MS, self._print_poll)

    def _print_thread(self, print_job, data: bytes):
        """ helper thread: blocks up to ~30 s in print_job, sets one attribute, no Tk call """
        try:
            result = print_job(data)
        except Exception as ex:              # noqa: BLE001 - shown in the window, not raised in a thread
            result = (False, f'! {ex}')
        self._print_result = result

    def _print_poll(self):
        result = self._print_result
        if result is None:
            self.after(PRINT_POLL_MS, self._print_poll)
            return
        self._print_result = _NO_RESULT
        ok, err = (tuple(result) + ('',))[:2] if isinstance(result, (tuple, list)) else (False, 'prn_err_error')
        if ok:
            text = self._getTabStr('qexp_printed')
        elif str(err).startswith('! '):
            text = self._getTabStr('qexp_print_failed').format(str(err)[2:])
        else:
            text = self._getTabStr('qexp_print_failed').format(self._getTabStr(str(err)))
        self._print_state.configure(text=text)
        if self._printer_ready():
            self._print_btn.state(['!disabled'])

    # ------------------------------------------------------------------ data
    def _text(self) -> str:
        if self._sel_var.get() and self._qso_txt.tag_ranges(tk.SEL):
            return self._qso_txt.get(tk.SEL_FIRST, tk.SEL_LAST)
        return self._qso_txt.get('1.0', 'end-1c')

    def _title_line(self) -> str:
        root = self._root_win
        ch = int(getattr(root, 'channel_index', 0) or 0)
        parts = ['PoPT QSO', f"{self._getTabStr('qexp_channel')} {ch}"]
        row = channel_row(root, ch)
        if row is not None:
            parts.append(f"{row['my_call']} > {row['to_call']}")
        parts.append(time.strftime('%d.%m.%Y %H:%M'))
        return '  '.join(parts)

    def build_bytes(self) -> bytes:
        title = self._title_line() if self._header_var.get() else None
        return export_bytes(self._text(), self._codec_var.get(), clean_page_lines(self._lines_var.get()),
                            title, self._getTabStr('qexp_page'))

    def _save(self):
        data = self.build_bytes()
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.txt',
                                            initialfile=time.strftime('qso_%Y%m%d_%H%M.txt'),
                                            filetypes=(('Text', '*.txt'), ('*', '*.*')))
        if not path:
            return
        try:
            with open(path, 'wb') as f:
                f.write(data)
        except OSError as e:
            messagebox.showerror(self._getTabStr('qexp_title'), self._getTabStr('qexp_error').format(e),
                                 parent=self)
            return
        self.destroy_win()
