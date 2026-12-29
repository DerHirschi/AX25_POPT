"""
R65 L7 (gap audit, KOORDINATION, decision E on BBS>KOORDINATION-304): the mail footer (config area pms_footer,
PRIO 90) in the BBS settings. The tab General has one line (switch "Mail footer" and "Edit..."); the button opens
FooterDialog, a small modal dialog with FooterGroup (switch, the sysop's own line, the grey preview of the block as in
the compose window, GUI 3151f5282) and OK / Cancel - it saves only at OK. The model is footer_model (Tk-free).

The area has its own way to the core, next to bbs.cfg_apply of the window (as the Mail-Server tab has
bbs.mailsrv_apply), in FooterArea:
    cfg.get(area='pms_footer')          the value and its version (base of the next save)
    cfg.set(area, value, base_version)  only when changed; StaleVersion or a refusal is said, nothing is written,
                                        the form stays as typed
    bbs.footer_info(encoding='UTF-8')   version, features and charset digit of the station: the preview is built
                                        here from them and the form
"""
import tkinter as tk
from tkinter import ttk

from cfg.logger_config import logger
from gui import fonts
from gui.bbs_gui.bbs_settings import footer_model as fm
from gui.bbs_gui.bbs_settings.bbs_link import NO_CORE, when_done
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.guiMain.ask_again import AskAgain, after_again

EXTRA_WIDTH = 40
PREVIEW_FG = 'grey50'
NOTE_WRAP = 520


def _alive(widget) -> bool:
    try:
        return bool(widget.winfo_exists())
    except tk.TclError:
        return False


BAD_ANSWER = 'invalid answer of the core'


class FooterArea:
    """ the area pms_footer as the window read it; read(widget, done) / save(widget, form, done(ok, error)) """

    def __init__(self, link):
        self._link = link
        self.cfg = None                     # None: not read (yet) - nothing can be saved
        self.version = None
        self.epoch = None
        self.error = NO_CORE                # why cfg is None (GUI-2 Fund 2: OK said '-'); '' once read
        self._again = AskAgain()            # NETMAP-LEER (R73): not readable - read again later

    def form(self) -> dict:
        return fm.form_from_cfg(self.cfg)

    def read(self, widget, done):
        def answer(res):
            kind, value = res
            if kind == 'ok' and isinstance(value, dict) and isinstance(value.get('version'), int):
                self.cfg, self.version, self.error = dict(value.get('value') or {}), value['version'], ''
                epoch = value.get('epoch')
                self.epoch = epoch if isinstance(epoch, str) else None      # PRIO 172: sent back with cfg.set
            else:
                self.error = str(value or NO_CORE) if kind != 'ok' else BAD_ANSWER
                logger.warning(f"BBS settings: mail footer config not readable: {self.error}")
            if self.cfg is None:
                after_again(widget, self._again, lambda: self.read(widget, done))   # never 'off' for good
            else:
                self._again.answered()
            done(self.cfg is not None)
        when_done(widget, self._link.query_then('cfg.get', area=fm.KEY), answer)

    def save(self, widget, form: dict, done):
        """ cfg.set of the form (errors checked by the caller), then read again: done(ok, error) """
        new = fm.collect(self.cfg or {}, form)[0]

        def answer(res):
            if res[0] != 'ok':
                logger.warning(f"BBS settings: mail footer not saved: {res[1]}")
                done(False, str(res[1] or NO_CORE))
                return
            self.read(widget, lambda _ok: done(True, ''))
        extra = {'epoch': self.epoch} if self.epoch is not None else {}     # PRIO 172
        when_done(widget, self._link.request('cfg.set', area=fm.KEY, value=new, base_version=self.version, **extra),
                  answer)


class FooterGroup(ttk.Frame):
    """ switch, own line, grey preview; form_now() / errors of the form. The values come from area (read) and on
        (the switch of the tab, may be unsaved) """

    def __init__(self, parent, link, area: FooterArea, get_text, get_optional, on=None, **kw):
        ttk.Frame.__init__(self, parent, **kw)
        self._link = link
        self._area = area
        self._info = None                   # answer of bbs.footer_info
        self.errors = []
        self.columnconfigure(1, weight=1)
        form = area.form()
        self._on = tk.BooleanVar(self, value=form['on'] if on is None else bool(on))
        self._extra = tk.StringVar(self, value=form['extra'])
        check = ttk.Checkbutton(self, text=get_text('bbs_lbl_footer_on'), variable=self._on)
        check.grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 4))
        # SECURITY>BBS-61 KANN 1: the full version tells every receiver the exact state - said next to the switch
        self._full = tk.BooleanVar(self, value=form['full_version'])
        full = ttk.Checkbutton(self, text=get_text('bbs_lbl_footer_full_version'), variable=self._full)
        full.grid(row=1, column=0, columnspan=2, sticky='w')
        self._full_help = ttk.Label(self, text=get_text('bbs_help_footer_full_version'), foreground=PREVIEW_FG,
                                    justify='left', wraplength=NOTE_WRAP)
        self._full_help.grid(row=2, column=0, columnspan=2, sticky='w', padx=(22, 0), pady=(0, 4))
        # R66 (gap audit): the other switches of spec 6.1 - machine line (E2), bulletins (E4), automatic mails
        self._sw = {}
        for row, key in enumerate(('machine', 'bl', 'auto'), start=3):
            self._sw[key] = tk.BooleanVar(self, value=form[key])
            ttk.Checkbutton(self, text=get_text(f'bbs_lbl_footer_{key}'), variable=self._sw[key]).grid(
                row=row, column=0, columnspan=2, sticky='w')
        ttk.Label(self, text=get_text('bbs_lbl_footer_extra') + ':').grid(row=6, column=0, sticky='w', padx=(0, 6),
                                                                          pady=(4, 0))
        entry = ttk.Entry(self, textvariable=self._extra, width=EXTRA_WIDTH)
        entry.grid(row=6, column=1, sticky='we', pady=(4, 0))
        self.entry = entry
        self._tips = []
        for widget, key in ((check, 'bbs_tip_footer_on'), (entry, 'bbs_tip_footer_extra')):
            text = get_optional(key)
            if text:
                self._tips.append(attach_texts(widget, text))
        # the block as a mail gets it: grey, never editable; room for 4 lines of 79 characters
        self._preview = tk.Label(self, text='', anchor='nw', justify=tk.LEFT, foreground=PREVIEW_FG,
                                 font=fonts.mono(self, 8), padx=0, pady=0, height=4)
        self._preview.grid(row=7, column=0, columnspan=2, sticky='we', pady=(8, 0))
        for var in (self._on, self._full, self._extra, *self._sw.values()):
            var.trace_add('write', lambda *_a: self._refresh())
        when_done(self, self._link.query_then(fm.QUERY, encoding='UTF-8'), self._info_answer)

    def _info_answer(self, res):
        if not _alive(self):
            return
        self._info = res[1] if res[0] == 'ok' and isinstance(res[1], dict) else None
        if self._info is None:      # NETMAP-LEER (R73): asked again later, the preview fills in then
            if getattr(self, '_info_again', None) is None:
                self._info_again = AskAgain()
            after_again(self, self._info_again,
                        lambda: when_done(self, self._link.query_then(fm.QUERY, encoding='UTF-8'), self._info_answer))
        self._refresh()

    def form_now(self) -> dict:
        form = {'on': bool(self._on.get()), 'full_version': bool(self._full.get()), 'extra': str(self._extra.get())}
        form.update((key, bool(var.get())) for key, var in self._sw.items())
        return form

    def preview_text(self) -> str:
        return fm.preview(self._area.cfg or {}, self.form_now(), self._info)

    def _refresh(self):
        try:
            self._preview.configure(text=self.preview_text())
        except tk.TclError:
            pass                        # the window is going

    def check(self) -> list:
        self.errors = fm.collect(self._area.cfg or {}, self.form_now())[1]
        return self.errors


class FooterDialog(tk.Toplevel):
    """ modal: FooterGroup, a note line, OK / Cancel. OK saves when changed (cfg.set) and closes on success;
        done(form) after a save or an unchanged OK - the tab takes the switch from it """

    def __init__(self, parent, link, area: FooterArea, get_text, get_optional, lang: int, on=None, done=None):
        tk.Toplevel.__init__(self, parent)
        self.title(get_text('bbs_grp_footer'))
        self.resizable(False, False)
        self._area, self._get, self._lang = area, get_text, lang
        self._done = done or (lambda _form: None)
        self._busy = False
        page = ttk.Frame(self, padding=(12, 10))
        page.pack(fill=tk.BOTH, expand=True)
        self.group = FooterGroup(page, link, area, get_text, get_optional, on=on)
        self.group.pack(side=tk.TOP, fill=tk.X)
        self._note = ttk.Label(page, text='', justify='left', wraplength=NOTE_WRAP)
        self._note.pack(side=tk.TOP, fill=tk.X, pady=(6, 0))
        btns = ttk.Frame(page)
        btns.pack(side=tk.TOP, fill=tk.X, pady=(10, 0))
        self._ok_b = ttk.Button(btns, text=' OK ', command=self.ok)
        self._ok_b.pack(side=tk.LEFT)
        ttk.Button(btns, text=get_text('cancel'), command=self.cancel).pack(side=tk.RIGHT)
        self.protocol('WM_DELETE_WINDOW', self.cancel)
        self.bind('<Escape>', lambda _e: self.cancel())
        self.bind('<Return>', lambda e: self.ok() if e.widget is self.group.entry else None)
        try:
            self.transient(parent.winfo_toplevel())
            self.grab_set()
        except tk.TclError:
            pass                        # not viewable yet (tests without a window manager): not modal then
        self.group.entry.focus_set()

    def _say(self, text: str):
        self._note.configure(text=('⚠ ' + text) if text else '')

    def ok(self):
        if self._busy:
            return
        errors = self.group.check()
        if errors:
            self._say(error_line(errors[0], self._lang))
            return
        form = self.group.form_now()
        if self._area.cfg is None:
            self._say(self._get('bbs_footer_not_saved').format(self._area.error or NO_CORE))
            return
        new = fm.collect(self._area.cfg, form)[0]
        if new == fm.collect(self._area.cfg, self._area.form())[0]:
            self._close(form)               # nothing changed: nothing sent
            return
        self._busy = True
        self._ok_b.state(['disabled'])
        self._area.save(self, form, lambda ok, error: self._saved(ok, error, form))

    def _saved(self, ok: bool, error: str, form: dict):
        if not _alive(self):
            return
        self._busy = False
        self._ok_b.state(['!disabled'])
        if not ok:
            self._say(self._get('bbs_footer_not_saved').format(error))
            return
        self._close(form)

    def _close(self, form: dict):
        try:
            self.grab_release()
        except tk.TclError:
            pass                        # no grab (not viewable)
        self.destroy()
        self._done(form)

    def cancel(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass                        # no grab (not viewable)
        self.destroy()


__all__ = ['FooterArea', 'FooterDialog', 'FooterGroup']
