"""
Settings tab "F-Text" (K7): texts for the keys F1..F12 with their encoding.

Values and checks in the Tk-free model gui/settings/ftext_model.py; writes only through
POPT_CFG.set_f_text_f_id. Class names and import path stay (gui/settings/guiSettingsMain.py).
"""
import tkinter as tk
from tkinter import ttk

from cfg.constant import DEF_TEXTSIZE, ENCODINGS
from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx
from fnc.str_fnc import zeilenumbruch, tk_filter_bad_chars
from gui.settings import ftext_model as model
from gui.settings.port_settings.common import show_state, state_color
from gui.settings.settings_base import SettingsTab
from gui import fonts
from gui.gui_classes.guiCL_wrap import set_wrap


class FText_Tab(ttk.Frame):
    """ One F-key: text box, encoding, size/warning line. """
    def __init__(self, tabctl, f_i: int, entry: dict = None, get_str=None):
        ttk.Frame.__init__(self, tabctl, padding=(8, 6))
        self._fi = f_i
        self._get = get_str or (lambda key: key)
        entry = entry or dict(text='', enc=model.DEFAULT_ENCODING)
        text_size = int(POPT_CFG.load_guiPARM_main().get('gui_parm_text_size', int(DEF_TEXTSIZE)))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._text = tk.Text(self, font=fonts.mono(self, text_size), relief='flat', highlightthickness=0,
                             width=82, height=20, undo=True)
        self._text.grid(row=0, column=0, sticky='nsew')
        scrollbar = ttk.Scrollbar(self, orient=tk.VERTICAL, command=self._text.yview)
        scrollbar.grid(row=0, column=1, sticky='ns')
        self._text.configure(yscrollcommand=scrollbar.set)
        self._text.insert(tk.END, entry['text'])
        self._text.edit_reset()
        self._text.bind('<KeyRelease>', self._on_key)

        status = ttk.Frame(self)
        status.grid(row=1, column=0, columnspan=2, sticky='we', pady=(6, 0))
        status.columnconfigure(2, weight=1)
        ttk.Label(status, text=self._get('cfg_ft_encoding')).grid(row=0, column=0, padx=(0, 6))
        self._enc_var = tk.StringVar(self, entry['enc'])
        box = ttk.Combobox(status, textvariable=self._enc_var, values=list(ENCODINGS), state='readonly', width=9)
        box.grid(row=0, column=1, sticky='w')
        box.bind('<<ComboboxSelected>>', lambda _e=None: self.update_status())
        self._status = ttk.Label(status, anchor='e', justify='right')
        self._status.grid(row=0, column=2, sticky='e')
        self.update_status()

    def _on_key(self, _event=None):
        """ Wrap the current line at 79 characters, drop characters Tcl cannot show. """
        start = self._text.index('insert linestart')
        end = self._text.index(tk.INSERT)
        line = self._text.get(start, end)
        new = tk_filter_bad_chars(zeilenumbruch(line))
        if new != line:
            self._text.delete(start, end)
            self._text.insert(start, new)
        self.update_status()

    def get_entry(self) -> dict:
        return dict(text=self._text.get('1.0', tk.END)[:-1], enc=self._enc_var.get())

    def set_entry(self, text: str, enc: str = None):
        """ For tests and scripts. """
        self._text.delete('1.0', tk.END)
        self._text.insert(tk.END, text)
        if enc:
            self._enc_var.set(enc)
        self.update_status()

    def update_status(self):
        entry = self.get_entry()
        size = self._get('cfg_ft_bytes').format(model.byte_count(entry['text'], entry['enc']))
        bad = model.bad_chars(entry['text'], entry['enc'])
        if bad:
            show_state(self._status, 'down', self._get('cfg_ft_bad_chars').format(
                entry['enc'], ' '.join(bad[:10])) + '   ' + size)
        else:
            self._status.configure(text=size, foreground=state_color(self, 'off'))


HINT_WRAP0 = 900       # px: the hint before the first <Configure> (fits the page at 1200x660 in every language)


class FTextSettings(SettingsTab):
    def __init__(self, tabctl, root_win=None):
        SettingsTab.__init__(self, tabctl, root_win, padding=(10, 8))
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        # R51: wraps at the page width (a fixed 1000 px was cut by 12-19 px at the factory window size 1200x660,
        # NL/RU/PT/ES, +10 % fonts); HINT_WRAP0 until the page knows its width
        hint = ttk.Label(self, text=self._get('cfg_ft_hint'), wraplength=HINT_WRAP0, justify='left')
        hint.grid(row=0, column=0, sticky='w', pady=(0, 6))
        self._hint = hint
        self.bind('<Configure>', self._wrap_hint, add='+')
        self._notebook = ttk.Notebook(self)
        self._notebook.grid(row=1, column=0, sticky='nsew')
        form = model.form_from_cfg(POPT_CFG.get_f_text_fm_id)
        self._tablist = {}
        for f_id in model.F_IDS:
            tab = FText_Tab(self._notebook, f_id, form[f_id], self._get)
            self._tablist[f_id] = tab
            # Mac fit (KOORDINATION, aqua +10 %: the tab row 'F 1' ... 'F 12' 10 px too wide): 'F1' as in the menu
            self._notebook.add(tab, text='F{}'.format(f_id))
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=2, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._start_form = self.get_form()

    def _wrap_hint(self, event=None):
        """ the hint wraps inside the page (its padding taken off) """
        width = (event.width if event is not None else self.winfo_width()) - 24
        if width > 100:
            set_wrap(self._hint, width, width + 24)     # GUI-2-200: never swings

    def get_form(self) -> dict:
        return {f_id: tab.get_entry() for f_id, tab in self._tablist.items()}

    def has_changes(self) -> bool:
        return self.get_form() != self._start_form

    def save_config(self) -> bool:
        result, self.errors = model.collect(self.get_form())
        self.show_errors()
        if self.errors:
            first = int(self.errors[0][0].split('_')[1])
            self._notebook.select(self._tablist[first])
            return False
        changed = model.changed_ids(result, POPT_CFG.get_f_text_fm_id)
        with cfg_tx(self) as tx:
            for f_id in changed:
                tx.set_f_text_f_id(f_id, result[f_id])
        self._start_form = self.get_form()
        return bool(changed)
