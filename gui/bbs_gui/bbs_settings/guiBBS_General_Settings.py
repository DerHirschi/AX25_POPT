"""
BBS settings, tab "General" (PRIO 68 BS2): view of gui/bbs_gui/bbs_settings/general_model.py (DEV-BBS).

Groups in two columns, each stacked on its own, no scrolling at 1280x720 (user rule): Box (call, sysop, regio, guest
PN to the sysop), copy of the sysop notes to CALL@BBS (PRIO 54, end of the right column),
Forward (switches with the FWDNEG ones, PN path), mail number (MID), "stays in the box" (local distributors and topics) and blocks (until BS5 moves
them to Filter/Rules; with the FWDNEG block list). The model checks; this tab only shows. Wrong values are listed by the window
(BBSSettingsMain), never dropped silently (BS0 F7). Setting the MID acts at once, so it is an action of its
own with a question, greyed without a running BBS (BS0 F8).
"""
import tkinter as tk
from tkinter import messagebox, ttk

from cfg.logger_config import logger
from gui.bbs_gui.bbs_settings import general_model as gm
from gui.bbs_gui.bbs_settings.bbs_link import BBS_OFF, link_of, when_done
from gui.bbs_gui.bbs_settings.bbs_settings_save import error_line
from gui.bbs_gui.bbs_settings.footer_group import FooterArea, FooterDialog
from gui.bbs_gui.bbs_settings.import_line import ImportLine
from gui.gui_classes.guiCL_tooltip import attach_texts
from gui.guiMain.ask_again import AskAgain, after_again
from gui.settings.settings_base import SettingsTab

ENTRY_WIDTH = 14
LIST_WIDTH = 40
PAIR_WIDTH = 18             # a list of two side by side (_pair)
THEMES_FIELD_WIDTH = 5      # PRIO 163: the local topics field next to "Themes ..." (it grows; RU alt +10 %)
PAIR_LABEL_WRAP = 200       # px: a long label (ru, uk) wraps instead of widening its half
PN_AUTO_PATH_KEYS = {0: 'bbs_pn_auto_path_0', 1: 'bbs_pn_auto_path_1', 2: 'bbs_pn_auto_path_2'}


class BBSGeneralSettings(SettingsTab):
    def __init__(self, tabctl, root_win, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source)
        self._root_win = root_win
        self._link = link_of(root_win)       # BBS-116: bbs.mid / bbs.mid_set through the facade
        self._pms_cfg: dict = root_win.get_root_pms_cfg()
        form = gm.form_from_cfg(self._pms_cfg)
        self._form0 = dict(form)            # fields not shown (single_auto_conn) go back unchanged
        self._vars = {}
        self._tips = []
        self._pn_choice = {}                # shown text -> number
        self._build(form)
        self._base = self._general(gm.collect(self._pms_cfg, self.form_now())[0])     # 'no change' = as loaded

    # ------------------------------------------------------------------ build
    def _build(self, form: dict):
        page = ttk.Frame(self, padding=(10, 8))
        page.pack(fill=tk.BOTH, expand=True)
        # each column stacks its own groups (PRIO 54 fit): the copy of the sysop notes is a small group at the end of
        # the right column, which has room; in the Box group it made the tab up to 18 px too high (uk, pt)
        cols = []
        for col in (0, 1):
            page.columnconfigure(col, weight=1, uniform='bbs_gen')
            frame = ttk.Frame(page)
            frame.grid(row=0, column=col, sticky='nsew', padx=(0, 6) if col == 0 else 0)
            frame.columnconfigure(0, weight=1)
            cols.append(frame)
        page.rowconfigure(0, weight=1)
        groups = {}
        for col, names in ((0, ('box', 'fwd', 'mid')), (1, ('local', 'block', 'web', 'copy'))):
            for n, name in enumerate(names):
                title = self._get('bbs_lbl_sysop_msg_to' if name == 'copy' else f'bbs_grp_{name}')
                # R65 L7: 3 px gaps (were 6/4) - the room for the mail footer line (ru, classic, +10 % fonts)
                grp = ttk.LabelFrame(cols[col], text=title, padding=(10, 3))
                grp.grid(row=n, column=0, sticky='nsew', pady=(0, 3) if n < len(names) - 1 else 0)
                groups[name] = grp
        box, fwd, mid = groups['box'], groups['fwd'], groups['mid']
        local, block, web = groups['local'], groups['block'], groups['web']
        self._copy_entry(groups['copy'], form['sysop_msg_to'])

        row = 0
        for key in ('user', 'sysop', 'regio'):
            row = self._entry(box, key, form[key], row, width=ENTRY_WIDTH if key != 'regio' else 24)
        self._check(box, 'guest_sp_sysop', form['guest_sp_sysop'], row)        # gap audit R42 A18
        row = 0
        # FWDNEG (PRIO 58e, gap audit R42 B1/A12, A16): negotiation switches next to the forward switches
        for key in ('enable_fwd', 'auto_conn', 'bin_mode', 'fwdneg_accept', 'fwdneg_send_path'):
            row = self._check(fwd, key, form[key], row)
        row = self._pn_auto_path(fwd, form['pn_auto_path'], row)
        self._hours(fwd, form.get('fwd_balance_fail_h', '6'), row)
        # BBS-134 (GUI-340 item 2): two lists side by side in Local and Block - one above the other the right column
        # was up to 55 px too high for the real window (1200x660, classic, +10 % fonts)
        self._pair(local, ('local_dist', 'local_theme'), form, 0)
        row = self._pair(block, ('block_bbs', 'block_call'), form, 0)
        self._entry(block, 'fwdneg_block', form['fwdneg_block'], row, width=LIST_WIDTH, above=True)
        row = self._entry(web, 'web_bl_dist', form.get('web_bl_dist', ''), 0, width=LIST_WIDTH, above=True)
        # coordination: say it plainly, an empty list means the web sends no bulletins
        note = ttk.Label(web, text=self._get('bbs_web_bl_dist_empty'), wraplength=360, justify='left')
        note.grid(row=row, column=0, columnspan=2, sticky='w')
        # R65 L7: wrap with the group's width (one line less in ru/uk: room for the mail footer line)
        web.bind('<Configure>', lambda e: note.configure(wraplength=max(200, e.width - 24)), add='+')
        # UDB GET: moved to the user DB sync window (PRIO 122 S1, udbsync.get_enabled_set)
        self._build_mid(mid)
        self._build_footer(cols[1], 4)        # under local, block, web, copy
        # R66 gap audit: the mail import folder (fixed path, only shown) and its last import, under the MID: the
        # left column has 44 px or more left (uk, clam, +10 % fonts), the right one about 0 (ru)
        self._import_line = ImportLine(cols[0], self._link, self._get)
        self._import_line.grid(row=3, column=0, sticky='we', pady=(2, 0))

    def _build_footer(self, column, row):
        """ R65 L7 (decision E): the mail footer as one line under the right column's groups - its switch and
            'Edit...' (FooterDialog: own line, grey preview). Own config area pms_footer, own cfg.set (FooterArea);
            'Edit...' works with the switch off too: one sees what would be added """
        self._footer_area = FooterArea(self._link)
        self._footer_base = None            # the switch as read; None: not read, nothing is saved
        self._footer_on = tk.BooleanVar(self, value=True)
        line = ttk.Frame(column)
        line.grid(row=row, column=0, sticky='we', pady=(3, 0))
        self._footer_chk = ttk.Checkbutton(line, text=self._get('bbs_grp_footer'), variable=self._footer_on)
        self._footer_chk.pack(side=tk.LEFT)
        self._footer_btn = ttk.Button(line, text=self._get('bbs_footer_edit'), command=self._edit_footer,
                                      padding=(6, 0))      # one line: as low as the switch next to it
        self._footer_btn.pack(side=tk.RIGHT)
        self._tip(self._footer_chk, 'footer_on')
        self._footer_chk.state(['disabled'])
        self._footer_area.read(self, self._footer_read)

    def _footer_read(self, ok: bool):
        try:
            if not ok or not self.winfo_exists():
                return
        except tk.TclError:
            return
        self._footer_base = self._footer_area.form()['on']
        self._footer_on.set(self._footer_base)
        self._footer_chk.state(['!disabled'])

    def _edit_footer(self):
        FooterDialog(self, self._link, self._footer_area, self._get, self._get_optional, self._lang,
                     on=self._footer_on.get(), done=self._footer_edited)

    def _footer_edited(self, form: dict):
        """ the dialog saved (or OK unchanged): the switch shows the dialog's, the saved one is the base """
        self._footer_base = self._footer_area.form()['on']
        self._footer_on.set(bool(form.get('on')))

    def _footer_changed(self) -> bool:
        return self._footer_base is not None and bool(self._footer_on.get()) != self._footer_base

    def save_own(self, done):
        """ BBS-hunt R65: the window applied its config - now the footer switch (own area, own cfg.set); never in
            save_config, a refused apply must write nothing. done(ok, text) when cfg.set answered (at once when
            unchanged); the window shows the text and stays open """
        if not self._footer_changed():
            done(True)
            return
        form = dict(self._footer_area.form(), on=bool(self._footer_on.get()))

        def answer(ok: bool, error: str):
            if ok:
                self._footer_base = self._footer_area.form()['on']
                done(True)
                return
            done(False, self._get('bbs_footer_not_saved').format(error))
        self._footer_area.save(self, form, answer)

    def _copy_entry(self, frame, value):
        """ PRIO 54: CALL@BBS of a sysop elsewhere; the group title is the label, the tooltip explains """
        frame.columnconfigure(0, weight=1)
        var = tk.StringVar(self, value=value)
        entry = ttk.Entry(frame, textvariable=var, width=24)
        entry.grid(row=0, column=0, sticky='we')
        self._vars['sysop_msg_to'] = var
        self._tip(entry, 'sysop_msg_to')

    def _entry(self, frame, key, value, row, width, label_key=None, above=False) -> int:
        frame.columnconfigure(1, weight=1)
        var = tk.StringVar(self, value=value)
        label = ttk.Label(frame, text=self._get(label_key or f'bbs_lbl_{key}') + ':')
        entry = ttk.Entry(frame, textvariable=var, width=width)
        if above:
            label.grid(row=row, column=0, columnspan=2, sticky='w')
            entry.grid(row=row + 1, column=0, columnspan=2, sticky='we', pady=(0, 6))
            row += 2
        else:
            label.grid(row=row, column=0, sticky='w', pady=2)
            entry.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
            row += 1
        self._vars[key] = var
        self._tip(entry, key)
        return row

    def _pair(self, frame, keys, form: dict, row) -> int:
        """ two list fields side by side, each with its label above (the halves share the group's width) """
        labels = []
        for col, key in enumerate(keys):
            frame.columnconfigure(col, weight=1, uniform=f'pair{id(frame)}')
            var = tk.StringVar(self, value=form[key])
            pad = (0, 6) if col == 0 else (6, 0)
            label = ttk.Label(frame, text=self._get(f'bbs_sett_{key}') + ':', wraplength=PAIR_LABEL_WRAP,
                              justify='left')
            label.grid(row=row, column=col, sticky='sw', padx=pad)
            labels.append(label)
            if key == 'local_theme':
                # PRIO 163: 'Themes ...' (dialog Bulletin themes) right of the field, in its row - the group keeps
                # its height; the field is narrower for it
                cell = ttk.Frame(frame)
                cell.grid(row=row + 1, column=col, sticky='we', padx=pad, pady=(0, 6))
                entry = ttk.Entry(cell, textvariable=var, width=THEMES_FIELD_WIDTH)
                entry.pack(side=tk.LEFT, fill=tk.X, expand=True)
                self._themes_btn = ttk.Button(cell, text=self._get('bbs_th_open'), command=self.open_themes,
                                              padding=(4, 0))
                self._themes_btn.pack(side=tk.LEFT, padx=(4, 0))
                self._tip(self._themes_btn, 'themes_open')
            else:
                entry = ttk.Entry(frame, textvariable=var, width=PAIR_WIDTH)
                entry.grid(row=row + 1, column=col, sticky='we', padx=pad, pady=(0, 6))
            self._vars[key] = var
            self._tip(entry, key)
        # R65 L7: wrap with the half the group really has (ru: one line, room for the mail footer line)
        frame.bind('<Configure>', lambda e: [lbl.configure(wraplength=max(PAIR_LABEL_WRAP, e.width // 2 - 16))
                                             for lbl in labels], add='+')
        return row + 2

    def _check(self, frame, key, value, row) -> int:
        var = tk.BooleanVar(self, value=bool(value))
        widget = ttk.Checkbutton(frame, text=self._get(f'bbs_lbl_{key}'), variable=var)
        widget.grid(row=row, column=0, columnspan=2, sticky='w', pady=2)
        self._vars[key] = var
        self._tip(widget, key)
        return row + 1

    def _pn_auto_path(self, frame, value, row) -> int:
        self._pn_choice = {self._get(text_key): str(num) for num, text_key in PN_AUTO_PATH_KEYS.items()}
        shown = next((text for text, num in self._pn_choice.items() if num == str(value)), None)
        if shown is None:                   # a number of a newer version: stays until changed (model warning)
            shown = str(value)
            self._pn_choice[shown] = shown
        ttk.Label(frame, text=self._get('bbs_lbl_pn_auto_path') + ':').grid(row=row, column=0, sticky='w', pady=2)
        var = tk.StringVar(self, value=shown)
        combo = ttk.Combobox(frame, textvariable=var, values=list(self._pn_choice), state='readonly', width=22)
        combo.grid(row=row, column=1, sticky='w', padx=(6, 0), pady=2)
        self._vars['pn_auto_path'] = var
        self._tip(combo, 'pn_auto_path')
        return row + 1

    def _hours(self, frame, value, row):
        """ 58d stage 2 (DEV-BBS): hours a partner may be down before its personal mail moves on (1-168, default 6).
            Own row over both columns, the label wraps: long translations (RU/UA) must not widen column 0. """
        line = ttk.Frame(frame)
        line.grid(row=row, column=0, columnspan=2, sticky='we', pady=2)
        line.columnconfigure(0, weight=1)
        label = ttk.Label(line, text=self._get('bbs_lbl_fwd_balance_fail_h') + ':', justify='left', wraplength=300)
        label.grid(row=0, column=0, sticky='w')
        var = tk.StringVar(self, value=value)
        entry = ttk.Entry(line, textvariable=var, width=5)
        entry.grid(row=0, column=1, sticky='e', padx=(6, 0))
        line.bind('<Configure>', lambda e: label.configure(
            wraplength=max(80, e.width - entry.winfo_reqwidth() - 12)), add='+')
        self._vars['fwd_balance_fail_h'] = var
        self._tip(entry, 'fwd_balance_fail_h')

    def _build_mid(self, frame):
        self._mid_label = ttk.Label(frame)
        self._mid_label.grid(row=0, column=0, sticky='w')
        self._mid_var = tk.StringVar(self)
        self._mid_entry = ttk.Entry(frame, textvariable=self._mid_var, width=10)
        self._mid_entry.grid(row=0, column=1, sticky='w', padx=(10, 6))
        self._mid_btn = ttk.Button(frame, text=self._get('bbs_mid_set'), command=self._set_mid)
        self._mid_btn.grid(row=0, column=2, sticky='w')
        self._show_mid()

    def open_themes(self):
        """ PRIO 163: the dialog Bulletin themes over the stored BBS config (it saves itself, bbs.cfg_apply); a
            saved value goes into the window's copy too, so OK of the window keeps it """
        from gui.bbs_gui.bbs_settings.themes_dialog import open_themes_dialog
        return open_themes_dialog(self, self._link, base_cfg=lambda: self._root_win.get_root_pms_cfg(),
                                  on_saved=self._themes_saved)

    def _themes_saved(self, value):
        for cfg in (self._root_win.get_root_pms_cfg(), getattr(self._root_win, '_pms_cfg0', None)):
            if isinstance(cfg, dict):       # the copy and the 'as loaded' one: no question 'unsaved changes'
                cfg['bl_themes'] = value

    def _tip(self, widget, key):
        text = self._get_optional(f'bbs_tip_{key}')
        if text:
            self._tips.append(attach_texts(widget, text))

    # ------------------------------------------------------------------ MID (acts at once)
    def _show_mid(self):
        """ asks the core for the MID (bbs.mid, a DB read in the core's worker) """
        when_done(self, self._link.query_then('bbs.mid'), self._mid_answer)

    def _mid_answer(self, res):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        kind, value = res
        if kind == 'err' and value == BBS_OFF:
            self._mid_label.configure(text=self._get('bbs_mid_no_bbs'))
            self._mid_entry.state(['disabled'])
            self._mid_btn.state(['disabled'])
            return
        if kind == 'err':               # the BBS DB may be gone; the tab stays usable
            logger.warning(f"BBS settings: MID not readable: {value}")
            value = '-'
            # NETMAP-LEER (R73): '-' is 'unknown', asked again later
            if getattr(self, '_mid_again', None) is None:
                self._mid_again = AskAgain()
            after_again(self, self._mid_again, self._show_mid)
        elif getattr(self, '_mid_again', None) is not None:
            self._mid_again.answered()
        self._mid_entry.state(['!disabled'])
        self._mid_btn.state(['!disabled'])
        self._mid_label.configure(text=self._get('bbs_mid_now').format(value))
        self._mid_var.set(str(value))

    def _set_mid(self):
        try:
            mid = int(str(self._mid_var.get()).strip())
        except ValueError:
            self._mid_label.configure(text=self._get('bbs_err_number').format(self._mid_var.get()))
            return
        if mid < 0:
            self._mid_label.configure(text=self._get('bbs_err_range').format(mid))
            return
        try:
            yes = messagebox.askyesno(self._get('bbs_grp_mid'), self._get('bbs_mid_confirm').format(mid),
                                      icon='warning', default='no', parent=self)
        except tk.TclError:
            return
        if not yes:
            return
        when_done(self, self._link.request('bbs.mid_set', mid=mid), self._mid_set_answer)

    def _mid_set_answer(self, res):
        if res[0] == 'err':
            logger.warning(f"BBS settings: MID not set: {res[1]}")
        self._show_mid()

    # ------------------------------------------------------------------ form
    def form_now(self) -> dict:
        form = dict(self._form0)
        for key, var in self._vars.items():
            form[key] = var.get()
        form['pn_auto_path'] = self._pn_choice.get(form.get('pn_auto_path'), form.get('pn_auto_path'))
        return form

    @staticmethod
    def _general(cfg: dict) -> dict:
        return {key: cfg.get(key) for key in gm.FIELDS}

    def has_changes(self) -> bool:
        return self._general(gm.collect(self._pms_cfg, self.form_now())[0]) != self._base or self._footer_changed()

    def save_config(self) -> bool:
        """ Into the window's config (saved by the window via apply_cfg). Errors: nothing written. """
        new, self.errors = gm.collect(self._pms_cfg, self.form_now())
        if self.errors:
            return False
        changed = self._general(new) != self._general(self._pms_cfg) or self._footer_changed()
        # the footer switch is written by save_own, after the window's apply (BBS-hunt R65)
        for key in gm.FIELDS:
            if key in new:
                self._pms_cfg[key] = new[key]
        return changed

    def saved(self):
        """ the window saved: the state now is the new 'no change' """
        self._base = self._general(gm.collect(self._pms_cfg, self.form_now())[0])

    def error_lines(self) -> list:
        return [error_line(err, self._lang) for err in self.errors]
