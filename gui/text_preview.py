"""
Text preview (R83-2 D6, user 02.01., KOORDINATION>CORE-377/378): a text as it would go out - with ANSI shown like
the QSO window (its decoder gui/gui_classes/ansi_model, the same colour rules) or literally, in the packet font,
80 columns wide. A reusable piece for every text of the GUI (station texts now; later PR mail, the pre-write window,
beacons, BBS texts and - R84 - the ANSI text editor with its tool bar): it knows no station config.

    open_text_preview(owner, text, ansi=False, variables=None, title='', tr=None) -> TextPreviewWindow

- variables: text -> text (the example values of the text variables, built by the caller), applied first.
- ansi: ESC sequences shown as colours / styles; off: the text literally, ESC as a visible sign.
- With ansi the switch 'as a station without ANSI' shows the text as the send filter gives it to such a station.
- A line wider than the columns (80) is named below the text.
- TextView is the text part alone (read only now; the text widget is made so that it can become an editor).
- A plain window (user 02.01.): the text, the switch, 'Close' - nothing more.
- One window per owner: a second open shows the new text in it and lifts it.
"""
import tkinter as tk
from tkinter import ttk
from tkinter import font as tkfont

from cfg.constant import DEF_STAT_QSO_BG_COL, DEF_STAT_QSO_TX_COL
from fnc.ansi_strip import strip_ansi_bytes
from fnc.str_fnc import tk_filter_bad_chars
from gui import fonts
from gui.gui_classes.ansi_model import AnsiDecoder, BOLD, ITALIC, strip_ansi, style_tag, tag_options

COLUMNS = 80            # a terminal line
ROWS = 24
ESC_SIGN = '\u241b'     # a literal ESC (ansi off): visible, never sent to Tk
BASE_TAG = 'pv'


def wide_lines(text: str, width: int = COLUMNS) -> int:
    """ lines of the text (without ESC sequences) wider than width """
    lines = strip_ansi(str(text or '')).replace('\r\n', '\n').replace('\r', '\n').split('\n')
    return sum(1 for line in lines if len(line) > width)


def filtered(text: str) -> str:
    """ the text as the send filter (fnc.ansi_strip) gives it to a station without ANSI """
    return strip_ansi_bytes(str(text or '').encode('utf-8', 'surrogateescape')).decode('utf-8', 'replace')


def segments(text: str, ansi: bool) -> list:
    """ [(text, style)] to show: decoded with ansi, else one literal segment (ESC as ESC_SIGN) """
    text = str(text or '').replace('\r\n', '\n').replace('\r', '\n')
    if not ansi:
        return [(tk_filter_bad_chars(text.replace('\x1b', ESC_SIGN)), None)]
    out = []
    for seg, style in AnsiDecoder().feed(text):
        seg = tk_filter_bad_chars(seg)
        if seg:
            out.append((seg, style))
    return out


class TextView(ttk.Frame):
    """ the text with its scroll bars; show(text, ansi) """

    def __init__(self, master, width: int = COLUMNS, height: int = ROWS, size: int = None):
        ttk.Frame.__init__(self, master)
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._fg, self._bg = DEF_STAT_QSO_TX_COL, DEF_STAT_QSO_BG_COL
        self.text = tk.Text(self, width=width, height=height, wrap='none', font=fonts.mono(self, size),
                            foreground=self._fg, background=self._bg, insertbackground=self._fg)
        self.text.grid(row=0, column=0, sticky='nsew')
        y_bar = ttk.Scrollbar(self, orient='vertical', command=self.text.yview)
        y_bar.grid(row=0, column=1, sticky='ns')
        x_bar = ttk.Scrollbar(self, orient='horizontal', command=self.text.xview)
        x_bar.grid(row=1, column=0, sticky='ew')
        self.text.configure(yscrollcommand=y_bar.set, xscrollcommand=x_bar.set, state='disabled')
        self._tags = set()
        self._fonts = {}

    def _font(self, bold: bool, italic: bool):
        key = (bold, italic)
        if key not in self._fonts:
            base = tkfont.Font(self, font=self.text.cget('font'))
            base.configure(weight='bold' if bold else 'normal', slant='italic' if italic else 'roman')
            self._fonts[key] = base
        return self._fonts[key]

    def _tag(self, style) -> str:
        tag = style_tag(BASE_TAG, style)
        if tag not in self._tags:
            opts = tag_options(style, self._fg, self._bg)
            flags = int(style[2])
            if flags & (BOLD | ITALIC):
                opts['font'] = self._font(bool(flags & BOLD), bool(flags & ITALIC))
            self.text.tag_config(tag, **opts)
            self._tags.add(tag)
        return tag

    def show(self, text: str, ansi: bool = False):
        self.text.configure(state='normal')
        self.text.delete('1.0', 'end')
        for seg, style in segments(text, ansi):
            if style is None:
                self.text.insert('end', seg)
            else:
                self.text.insert('end', seg, (self._tag(style),))
        self.text.tag_raise(tk.SEL)
        self.text.configure(state='disabled')

    def shown(self) -> str:
        return self.text.get('1.0', 'end-1c')


class TextPreviewWindow(tk.Toplevel):
    def __init__(self, owner, tr=None):
        tk.Toplevel.__init__(self, owner)
        self._tr = tr or default_tr
        self._text, self._ansi, self._variables = '', False, None
        try:
            self.transient(owner.winfo_toplevel())
        except tk.TclError:
            pass                # an owner without a toplevel (tests): a free window
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.bind('<Escape>', lambda _e=None: self.close())
        page = ttk.Frame(self, padding=8)
        page.pack(fill=tk.BOTH, expand=True)
        page.columnconfigure(0, weight=1)
        page.rowconfigure(0, weight=1)
        self.view = TextView(page)
        self.view.grid(row=0, column=0, sticky='nsew')
        foot = ttk.Frame(page)
        foot.grid(row=1, column=0, sticky='ew', pady=(6, 0))
        self._plain_var = tk.BooleanVar(self, value=False)
        self._plain = ttk.Checkbutton(foot, text=self._tr('tpv_plain'), variable=self._plain_var, command=self._show)
        self._plain.pack(side=tk.LEFT)
        self._wide = ttk.Label(foot, text='')
        self._wide.pack(side=tk.LEFT, padx=(10, 0))
        ttk.Button(foot, text=self._tr('close'), command=self.close).pack(side=tk.RIGHT)

    def show(self, text: str, ansi: bool = False, variables=None, title: str = ''):
        self._text, self._ansi, self._variables = str(text or ''), bool(ansi), variables
        self.title(title or self._tr('tpv_title'))
        if self._ansi:
            self._plain.configure(state='normal')
        else:
            self._plain_var.set(False)
            self._plain.configure(state='disabled')
        self._show()

    def out_text(self) -> str:
        """ the text as it would go out (the variables set) """
        text = self._text
        if callable(self._variables):
            text = self._variables(text)
        return text

    def _show(self):
        text = self.out_text()
        if self._ansi and self._plain_var.get():
            self.view.show(filtered(text), ansi=False)
        else:
            self.view.show(text, ansi=self._ansi)
        count = wide_lines(text)
        self._wide.configure(text=self._tr('tpv_wide').format(count, COLUMNS) if count else '')

    def close(self):
        try:
            self.destroy()
        except tk.TclError:
            pass                # already gone with its owner


def open_text_preview(owner, text: str, ansi: bool = False, variables=None, title: str = '', tr=None):
    """ the preview window of owner (one at a time: an open one shows the new text and comes to the front) """
    win = getattr(owner, '_text_preview_win', None)
    try:
        if win is None or not win.winfo_exists():
            win = None
    except tk.TclError:
        win = None
    if win is None:
        win = TextPreviewWindow(owner, tr=tr)
        try:
            owner._text_preview_win = win
        except AttributeError:
            pass                # an owner without attributes: no reuse, the window still works
    win.show(text, ansi=ansi, variables=variables, title=title)
    try:
        win.lift()
    except tk.TclError:
        pass                    # no window manager (tests)
    return win


def default_tr(key: str) -> str:
    from cfg.popt_config import POPT_CFG
    from fnc.str_fnc import get_strTab
    return get_strTab(key, POPT_CFG.get_guiCFG_language())
