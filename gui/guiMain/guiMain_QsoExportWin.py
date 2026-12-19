"""QSO export dialog (DEV-GUI G8b, question 14 stage 1).

Text file for line printers: 80 columns, form feed between pages, CP437 or ASCII. The formatting is in the
Tk-free model gui/gui_classes/qso_export_model.py; here only the options and the file dialog. The existing
"save QSO to file" stays unchanged.
"""
import time
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

from gui.guiToplevelBase import PoPTToplevel
from gui.gui_classes.qso_export_model import (CODECS, PAGE_LINES_DEFAULT, PAGE_LINES_MIN, PAGE_LINES_MAX,
                                              clean_page_lines, export_bytes)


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

    # ------------------------------------------------------------------ data
    def _text(self) -> str:
        if self._sel_var.get() and self._qso_txt.tag_ranges(tk.SEL):
            return self._qso_txt.get(tk.SEL_FIRST, tk.SEL_LAST)
        return self._qso_txt.get('1.0', 'end-1c')

    def _title_line(self) -> str:
        root = self._root_win
        ch = int(getattr(root, 'channel_index', 0) or 0)
        parts = ['PoPT QSO', f"{self._getTabStr('qexp_channel')} {ch}"]
        conn = root.get_conn() if ch else None
        if conn is not None:
            parts.append(f'{conn.my_call_str} > {conn.to_call_str}')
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
