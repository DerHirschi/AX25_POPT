"""
Settings tab "General" (K7): language and location, units, display, guestbook of the node CLI (DEV-CLI),
autosave, disconnect time at shutdown (PRIO 34), log files, colours of the pre-write window.

Layout with grid and field groups; values and checks in the Tk-free model
gui/settings/general_model.py. Writes only through the setters of POPT_CFG.
Class name and import path stay (gui/settings/guiSettingsMain.py).
"""
import datetime
import os
import tkinter as tk
from tkinter import ttk
from tkinter.colorchooser import askcolor

from cfg.constant import STYLES_AWTHEMES_PATH
from cfg.popt_config import POPT_CFG
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx
from cfg.units import DATE_FMTS, METRIC, IMPERIAL, WIND_UNITS
from fnc.os_fnc import is_linux
from gui.gui_classes.guiCL_info import info_icon
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings import general_model as model
from gui.settings.port_settings.common import state_color
from gui.settings.settings_base import SettingsTab

PAD_GROUP = dict(padx=(0, 10), pady=(0, 8))



def font_values(auto: str, shown: str, names) -> list:
    """ the values of the text font box: automatic first, the monospace fonts, a set one not installed here last
    (stays selectable) """
    values = [auto] + list(names)
    if shown not in values:
        values.append(shown)
    return values


class _Owner:
    """ owner for cfg_tx in static helpers: this module's POPT_CFG without a main window """

# C7: the warning under the dump switch of another station ('wait' colour of the theme, as port warnings)
DUMP_WARN_WRAP = 360


class GeneralSettings(SettingsTab):
    # P1b: form part -> config section (the remote form reads and changes these)
    SECTIONS = (('gui', 'gui_main_parm'), ('unit', 'unit_cfg'), ('log', 'log_cfg'),
                ('shutdown', model.SHUTDOWN_CFG_KEY), ('guestbook', 'guestbook'))
    # P1b KANN 1: the groups Anzeige and Farben are about the local screen of that station - not shown in the
    # remote form, their keys are never sent and their errors never block it
    REMOTE_HIDDEN = ('gui_parm_style_name', 'gui_cfg_txtWin_pos') + tuple(model.COLOR_KEYS) + model.STAT_BAR_KEYS

    def __init__(self, tabctl, root_win=None, source=None):
        SettingsTab.__init__(self, tabctl, root_win, source=source, padding=(14, 4))
        self._root_win = root_win
        self._vars = {}
        form = model.form_from_cfg(*self._current())
        self._colors = {key: form[key] for key in model.COLOR_KEYS}
        # user 22.12. (settings without scroll bars, approved sketch): inner tabs instead of a scroll frame -
        # location & units, display (not remote), save & shutdown, guestbook, logs; long hints behind ⓘ
        self.columnconfigure(0, weight=1)
        self.rowconfigure(0, weight=1)
        self._inner_nb = ttk.Notebook(self)
        self._inner_nb.grid(row=0, column=0, sticky='nsew')
        self._inner_pages = {}

        def page(key):
            frame = ttk.Frame(self._inner_nb, padding=(6, 8))
            frame.columnconfigure(0, weight=1)
            self._inner_nb.add(frame, text=self._get(key))
            self._inner_pages[key] = frame
            return frame

        where = page('gtab_location')
        self._build_location(where, form)
        self._build_units(where, form)
        if self._remote:
            self._var('text_win', form['text_win'])         # kept unchanged, without a widget
            self._var('style', form['style'])
            self._preview = None
        else:
            show = page('cfg_gen_display')
            self._build_display(show, form)
            self._build_stat_bars(show, form)
            self._build_colors(show)
        save = page('gtab_save')
        self._build_autosave(save, form)
        self._build_shutdown(save, form)
        self._build_map_cache(save, form)
        self._build_guestbook(page('cfg_gen_guestbook'), form)
        self._build_logs(page('cfg_gen_logs'), form)
        # PRIO 193 (user 29.12., KOORDINATION>GUI-2-146): speech output - on/off, local / Google voice, system
        # voice, tempo, test; over the core facade sound.* (local_only: not in the remote form)
        self._speech = None
        if not self._remote:
            from gui.settings.speech_block import PAGE_KEY, SpeechBlock
            self._speech = SpeechBlock(page(PAGE_KEY), root_win, self._get)
            self._speech.grid(row=0, column=0, sticky='nw', **PAD_GROUP)
        error_label = ttk.Label(self, anchor='w', justify='left')
        error_label.grid(row=1, column=0, sticky='we', pady=(4, 0))
        self.set_error_label(error_label)
        self._start_form = self.get_form()
        # P1b: collected start values (collect() normalizes: that is no change)
        self._remote_base = model.collect(self._start_form, *self._current())[0] if self._remote else None

    # ------------------------------------------------------------------ helpers
    def _var(self, name: str, value, kind=tk.StringVar):
        var = kind(self, value=value)
        self._vars[name] = var
        return var

    def _group(self, parent, row: int, title_key: str):
        # the title with room for an ⓘ beside it (_hint)
        head = ttk.Frame(parent)
        ttk.Label(head, text=self._get(title_key)).pack(side='left')
        # text too: shown is the labelwidget, text keeps the title readable for code and tests (cget('text'))
        frame = ttk.LabelFrame(parent, text=self._get(title_key), labelwidget=head, padding=(10, 4))
        frame.grid(row=row, column=0, sticky='nw', **PAD_GROUP)
        frame.columnconfigure(1, weight=1)
        frame.head = head
        return frame

    def _hint(self, parent, row: int, key: str, column: int = 0):
        """ user 22.12.: the long help text as ⓘ tooltip beside the group title (same string key) """
        holder = getattr(parent, 'head', None)
        icon = info_icon(holder if holder is not None else parent, self._get(key))
        if holder is not None:
            icon.pack(side='left', padx=(6, 0))
        else:
            icon.grid(row=row, column=column, sticky='w', pady=(2, 0))

    def _hint_color(self):
        return state_color(self, 'off')

    def _label(self, parent, row: int, key: str):
        ttk.Label(parent, text=self._get(key)).grid(row=row, column=0, sticky='w', padx=(0, 10), pady=2)

    # ------------------------------------------------------------------ groups
    def _build_location(self, parent, form):
        frame = self._group(parent, 0, 'cfg_gen_location')
        self._label(frame, 0, 'cfg_gen_language')
        ttk.Combobox(frame, textvariable=self._var('language', form['language']), values=model.language_names(),
                     state='readonly', width=6).grid(row=0, column=1, sticky='w', pady=2)
        self._label(frame, 1, 'cfg_gen_qth')
        ttk.Entry(frame, textvariable=self._var('qth', form['qth']), width=30).grid(row=1, column=1, sticky='w', pady=2)
        self._label(frame, 2, 'cfg_gen_locator')
        ttk.Entry(frame, textvariable=self._var('locator', form['locator']), width=10).grid(
            row=2, column=1, sticky='w', pady=2)
        self._hint(frame, 3, 'cfg_gen_locator_hint')
        if not self._remote:
            # P159 (KOORDINATION>WEB-49 F3): which access the CLI command MAP shows - a dialog, no tab of its own
            ttk.Button(frame, text=self._get('cfg_si_btn'), command=self._open_station_info).grid(
                row=3, column=0, columnspan=2, sticky='w', pady=(4, 2))

    def _open_station_info(self):
        from gui.settings.station_info_dialog import open_dialog
        return open_dialog(self)

    def _build_units(self, parent, form):
        frame = self._group(parent, 1, 'cfg_gen_units')
        system = self._var('unit_system', form['unit_system'])
        self._label(frame, 0, 'cfg_gen_unit_system')
        radios = ttk.Frame(frame)
        radios.grid(row=0, column=1, sticky='w')
        ttk.Radiobutton(radios, text=self._get('cfg_gen_metric'), value=METRIC, variable=system).grid(
            row=0, column=0, sticky='w')
        ttk.Radiobutton(radios, text=self._get('cfg_gen_imperial'), value=IMPERIAL, variable=system).grid(
            row=1, column=0, sticky='w')
        self._label(frame, 1, 'cfg_gen_wind_unit')
        self._wind_texts = [self._get('cfg_gen_wind_auto')] + list(WIND_UNITS[1:])
        wind_text = self._wind_texts[WIND_UNITS.index(form['wind_unit'])]
        ttk.Combobox(frame, textvariable=self._var('wind_text', wind_text), values=self._wind_texts,
                     state='readonly', width=max(len(t) for t in self._wind_texts) + 1).grid(
            row=1, column=1, sticky='w', pady=2)
        # PRIO 184 (rest d): date format of the GUI, each choice shown as an example date
        self._label(frame, 2, 'gui_date_fmt')
        import fnc.date_fmt as date_fmt
        sample = datetime.date(2026, 12, 31)
        self._date_texts = [date_fmt.strftime_in(name, '%d.%m.%y', sample) + f' ({name.upper()})' for name in DATE_FMTS]
        date_text = self._date_texts[DATE_FMTS.index(form['date_fmt'])]
        box = ttk.Combobox(frame, textvariable=self._var('date_text', date_text), values=self._date_texts,
                           state='readonly', width=max(len(t) for t in self._date_texts) + 1)
        box.grid(row=2, column=1, sticky='w', pady=2)
        Tooltip(box, self._get('gui_date_fmt_tip'))
        self._hint(frame, 3, 'cfg_gen_units_hint')

    def _build_display(self, parent, form):
        frame = self._group(parent, 0, 'cfg_gen_display')
        self._label(frame, 0, 'cfg_gen_text_win')
        labels = model.text_win_labels()
        ttk.Combobox(frame, textvariable=self._var('text_win', form['text_win']), values=labels, state='readonly',
                     width=max(len(t) for t in labels) + 1).grid(row=0, column=1, sticky='w', pady=2)
        self._label(frame, 1, 'cfg_gen_theme')
        styles = model.style_names(is_linux(), os.path.exists(STYLES_AWTHEMES_PATH))   # the GUI's own theme files
        if form['style'] not in styles:
            styles.append(form['style'])
        ttk.Combobox(frame, textvariable=self._var('style', form['style']), values=styles, state='readonly',
                     width=max(len(t) for t in styles) + 1).grid(row=1, column=1, sticky='w', pady=2)
        self._build_text_font(frame, 2, form)
        for row, (field, key) in enumerate((('qso_wrap', 'gui_wrap_qso'), ('mon_wrap', 'gui_wrap_mon')), 3):
            box = ttk.Checkbutton(frame, text=self._get(key), variable=self._var(field, form[field], tk.BooleanVar))
            box.grid(row=row, column=0, columnspan=2, sticky='w', pady=(2, 0))     # PRIO 184 (rest a)
            Tooltip(box, self._get(key + '_tip'))
        self._hint(frame, 5, 'cfg_gen_restart_hint')

    def _build_text_font(self, frame, row, form):
        """ font of the text windows (sketch 22.12.): automatic (the first installed of a Unicode monospace chain)
        or a monospace family; applied at once on save """
        from gui.guiMain.frames import text_font
        self._label(frame, row, 'gtab_text_font')
        auto = self._get('gtab_text_font_auto').format(text_font.resolve(self, ''))
        shown = form['text_font'] or auto
        self._text_font_auto = auto
        var = self._var('text_font_shown', shown)
        # GUI-255: the list of all monospace fonts only when it opens (on the Mac 2.2 s for every settings window)
        box = ttk.Combobox(frame, textvariable=var, values=[auto] + ([shown] if shown != auto else []),
                           state='readonly', width=24)
        box.configure(postcommand=lambda: box.configure(values=font_values(auto, shown, text_font.choices(self))))
        box.grid(row=row, column=1, sticky='w', pady=2)
        Tooltip(box, self._get('gtab_text_font_tip'))

    def _build_stat_bars(self, parent, form):
        """ user 22.12.: font size and padding of the upper and the lower status bar, applied at once on save.
        One compact line below the right column: the page must not scroll at 1280x720 (no room for a group).
        The size spin box goes only up to what the main window takes now (KOORDINATION 22.12.). """
        line = ttk.Frame(parent)
        line.grid(row=3, column=0, sticky='w', padx=(10, 10), pady=(0, 8))
        ttk.Label(line, text=self._get('sbsz_row')).pack(side='left', padx=(0, 8))
        limits = self._stat_bar_limits()
        for bar in ('top', 'bottom'):
            ttk.Label(line, text=self._get('sbsz_' + bar + '_short')).pack(side='left', padx=(6, 4))
            for what in ('size', 'pad'):
                field = f'sb_{bar}_{what}'
                _key, (low, high), _default = model.STAT_BAR_FIELDS[field]
                if what == 'size':
                    high = max(low, min(high, limits.get(bar, high)))
                box = ttk.Spinbox(line, from_=low, to=high, width=3, textvariable=self._var(field, form[field]))
                box.pack(side='left', padx=(0, 2))
                tip = self._get('sbsz_hint')
                if what == 'size':
                    tip = self._get('sbsz_limit_tip').format(high) + ' ' + tip
                Tooltip(box, tip)
        # user 22.12.: the extended upper bar (arrow + protocol details) is optional
        box = ttk.Checkbutton(line, text=self._get('gtab_ax25d_switch'),
                              variable=self._var('ax25_details', bool(form['ax25_details']), kind=tk.BooleanVar))
        box.pack(side='left', padx=(10, 0))
        Tooltip(box, self._get('gtab_ax25d_switch_tip'))

    def _stat_bar_limits(self) -> dict:
        get_main = getattr(self._root_win, 'get_root_gui', None)
        limits = getattr(get_main() if get_main else None, 'stat_bar_limits', None)
        try:
            return dict(limits()) if limits is not None else {}
        except Exception:           # no main window (tests, remote): the schema limits
            return {}

    def _build_guestbook(self, parent, form):
        """ Guestbook of the node and box CLI (SHOUT/GUEST, DEV-CLI, BBS-274): switch and three limits (cfg/guestbook_cfg.py). """
        frame = self._group(parent, 0, 'cfg_gen_guestbook')
        ttk.Checkbutton(frame, text=self._get('cfg_gen_gb_on'),
                        variable=self._var('gb_on', form['gb_on'], tk.BooleanVar)).grid(
            row=0, column=0, columnspan=2, sticky='w', pady=2)
        for row, (field, key) in enumerate(model.GUESTBOOK_FIELDS, start=1):
            low, high = model.GUESTBOOK_LIMITS[key]
            self._label(frame, row, model.FIELD_LABELS[field])
            ttk.Spinbox(frame, from_=low, to=high, width=7,
                        textvariable=self._var(field, form[field])).grid(row=row, column=1, sticky='w', pady=2)
        self._hint(frame, len(model.GUESTBOOK_FIELDS) + 1, 'cfg_gen_gb_hint')
        # GUI-2-160 / GUI-2-164 (R82): the stored entries - delete, keep for good, add an own entry
        ttk.Button(frame, text=self._get('gbw_open'), command=self._open_guestbook).grid(
            row=len(model.GUESTBOOK_FIELDS) + 2, column=0, columnspan=2, sticky='w', pady=(4, 2))

    def _open_guestbook(self):
        from gui.settings.guestbook_window import open_guestbook
        return open_guestbook(self.winfo_toplevel())

    def _build_autosave(self, parent, form):
        frame = self._group(parent, 0, 'cfg_gen_autosave')
        self._label(frame, 0, 'cfg_gen_autosave_min')
        ttk.Spinbox(frame, from_=model.AUTOSAVE_LIMITS[0], to=model.AUTOSAVE_LIMITS[1], increment=5, width=7,
                    textvariable=self._var('autosave', form['autosave'])).grid(row=0, column=1, sticky='w', pady=2)
        self._hint(frame, 1, 'cfg_gen_autosave_hint')

    def _build_map_cache(self, parent, form):
        """ gap audit U7-7: size of the map tile cache, 0 = off """
        frame = self._group(parent, 2, 'cfg_gen_map_cache')
        self._label(frame, 0, 'cfg_gen_map_cache_mb')
        ttk.Spinbox(frame, from_=model.MAP_CACHE_LIMITS[0], to=model.MAP_CACHE_LIMITS[1], increment=100, width=7,
                    textvariable=self._var('map_cache', form['map_cache'])).grid(row=0, column=1, sticky='w', pady=2)
        self._hint(frame, 1, 'cfg_gen_map_cache_hint')

    def _build_shutdown(self, parent, form):
        frame = self._group(parent, 1, 'cfg_gen_shutdown')
        self._label(frame, 0, 'cfg_gen_shutdown_timeout')
        ttk.Spinbox(frame, from_=model.SHUTDOWN_LIMITS[0], to=model.SHUTDOWN_LIMITS[1], width=7,
                    textvariable=self._var('shutdown_timeout', form['shutdown_timeout'])).grid(
            row=0, column=1, sticky='w', pady=2)
        self._hint(frame, 1, 'cfg_gen_shutdown_hint')
        if not self._remote:            # R68 (user): a question of this GUI, not of a remote core's config
            ttk.Checkbutton(frame, text=self._get('cfg_gen_ask_quit'),
                            variable=self._var('ask_quit', form['ask_quit'], tk.BooleanVar)).grid(
                row=2, column=0, columnspan=2, sticky='w', pady=(2, 0))

    def _build_logs(self, parent, form):
        frame = self._group(parent, 0, 'cfg_gen_logs')
        for row, key in enumerate(model.LOG_FIELDS):
            _default, low, high = model.LOG_LIMITS[key]
            self._label(frame, row, 'cfg_gen_log_' + key)
            ttk.Spinbox(frame, from_=low, to=high, width=7,
                        textvariable=self._var('log_' + key, form['log_' + key])).grid(
                row=row, column=1, sticky='w', pady=2)
        row = len(model.LOG_FIELDS)
        box = ttk.Checkbutton(frame, text=self._get('cfg_gen_cmd_log'),
                              variable=self._var('cmd_log', bool(form['cmd_log']), tk.BooleanVar))
        box.grid(row=row, column=0, columnspan=2, sticky='w', pady=2)
        Tooltip(box, self._get('cfg_gen_cmd_log_tip'))          # gap audit r53: log_cfg.cmd_log
        self._hint(frame, row + 1, 'cfg_gen_logs_hint')
        # C7 (user 29.12., gap audit): also in the PRP admin form and the remote GUI - with a warning; the station
        # audits the change (cfg.set: cfg_port._audit_area, PRP admin: its log). An import still never switches it on
        self._build_dump(parent, form)

    def _build_dump(self, parent, form):
        frame = self._group(parent, 1, 'cfg_gen_dump')
        ttk.Checkbutton(frame, text=self._get('cfg_gen_dump_on'),
                        variable=self._var('dump_on', bool(form['dump_on']), tk.BooleanVar)).grid(
            row=0, column=0, columnspan=2, sticky='w', pady=2)
        self._label(frame, 1, 'cfg_gen_dump_min')
        ttk.Spinbox(frame, from_=model.DUMP_MIN_LIMITS[0], to=model.DUMP_MIN_LIMITS[1], width=7,
                    textvariable=self._var('dump_min', form['dump_min'])).grid(row=1, column=1, sticky='w', pady=2)
        self._hint(frame, 2, 'cfg_gen_dump_hint')
        # C7: shown everywhere (own window, remote GUI, PRP admin) - the same page on both sides of the remote GUI
        # (PRIO 176 comparison): the dump writes on the disk of the station whose core runs it
        self.dump_warn = ttk.Label(frame, text=self._get('cfg_gen_dump_remote_warn'),
                                   foreground=state_color(frame, 'wait'), wraplength=DUMP_WARN_WRAP, justify='left')
        self.dump_warn.grid(row=3, column=0, columnspan=2, sticky='w', pady=(4, 0))

    def _build_colors(self, parent):
        frame = self._group(parent, 4, 'cfg_gen_colors')
        frame.columnconfigure(0, weight=1)
        self._preview = tk.Text(frame, height=3, width=34, font=('Courier New', 11, 'bold'), relief='flat',
                                padx=8, pady=4, takefocus=0)
        self._preview.grid(row=0, column=0, columnspan=3, sticky='we', pady=(0, 6))
        buttons = ttk.Frame(frame)
        buttons.grid(row=1, column=0, columnspan=3, sticky='w')
        for col, (key, text_key) in enumerate((('gui_cfg_vor_tx_col', 'cfg_gen_color_sent'),
                                               ('gui_cfg_vor_col', 'cfg_gen_color_typed'),
                                               ('gui_cfg_vor_bg_col', 'cfg_gen_color_bg'))):
            ttk.Button(buttons, text=self._get(text_key), command=lambda k=key: self._choose_color(k)).grid(
                row=0, column=col, padx=(0, 6))
        self._update_preview()

    def _update_preview(self):
        text = self._preview
        if text is None:
            return
        text.configure(state='normal', background=self._colors['gui_cfg_vor_bg_col'],
                       foreground=self._colors['gui_cfg_vor_col'])
        text.delete('1.0', tk.END)
        text.tag_config('sent', foreground=self._colors['gui_cfg_vor_tx_col'])
        text.insert(tk.END, self._get('cfg_gen_preview_sent') + '\n', 'sent')
        text.insert(tk.END, self._get('cfg_gen_preview_typed'))
        text.configure(state='disabled')

    def _choose_color(self, key: str):
        result = askcolor(self._colors[key], title=self._get('cfg_gen_colors'), parent=self)
        if not result or result[1] is None:
            return
        self._colors[key] = result[1]
        self._update_preview()

    # ------------------------------------------------------------------ form
    def get_form(self) -> dict:
        form = {name: var.get() for name, var in self._vars.items()
                if name not in ('wind_text', 'text_font_shown', 'date_text')}
        if 'text_font_shown' in self._vars:     # the shown 'automatic (...)' is stored as ''
            shown = self._vars['text_font_shown'].get()
            form['text_font'] = '' if shown == getattr(self, '_text_font_auto', None) else shown
        wind_text = self._vars['wind_text'].get()
        form['wind_unit'] = WIND_UNITS[self._wind_texts.index(wind_text)] if wind_text in self._wind_texts else ''
        date_text = self._vars['date_text'].get()
        form['date_fmt'] = DATE_FMTS[self._date_texts.index(date_text)] if date_text in self._date_texts else 'de'
        form.update(self._colors)
        return form

    def set_color(self, key: str, color: str):
        """ For tests and scripts: the colour dialog without a dialog. """
        self._colors[key] = color
        self._update_preview()

    def _current(self):
        if self._remote:
            return tuple(self._src.section(key) for _part, key in self.SECTIONS)
        cfg = self.cfg_view()       # R58: the config mirror (its copies are shared: the model copies them)
        return (POPT_CFG.load_guiPARM_main(), cfg.get_unit_cfg(), cfg.get_logging_cfg(),
                cfg.get_CFG_by_key(model.SHUTDOWN_CFG_KEY), cfg.get_guestbook_cfg())

    def has_changes(self) -> bool:
        """ Changed by the user since the tab was built. """
        return self.get_form() != self._start_form or bool(self._speech is not None and self._speech.has_changes())

    def show_speech(self):
        """ PRIO 193: the side frame's menu "Voice ...": the inner tab of the speech output to the front """
        from gui.settings.speech_block import PAGE_KEY
        frame = self._inner_pages.get(PAGE_KEY)
        if frame is not None:
            self._inner_nb.select(frame)
        return self._speech

    def remote_changes(self) -> tuple:
        """ P1b: {<section>.<key>: value} the user changed in this remote form """
        from gui.settings.port_settings.model import mask_changes
        if not self._remote:
            return {}, []
        result, errors = model.collect(self.get_form(), *self._current())
        self.errors = [err for err in errors if err[0] not in self.REMOTE_HIDDEN]
        self.show_errors()
        if self.errors:
            return {}, self.errors
        paths = {}
        for part, key in self.SECTIONS:
            for sub, value in mask_changes(self._remote_base.get(part, {}), result.get(part, {})).items():
                if part == 'gui' and sub.split('.')[0] in self.REMOTE_HIDDEN:
                    continue
                paths[f'{key}.{sub}'] = value
        date = paths.get('unit_cfg.date_fmt')
        if date is not None:                # PRIO 184 (rest d): this GUI shows the new format at once
            import fnc.date_fmt as date_fmt
            date_fmt.set_style(date)
        return paths, []

    def save_config(self) -> bool:
        if self._remote:
            return False            # P1b: a remote form never writes the local config
        current = self._current()
        result, self.errors = model.collect(self.get_form(), *current)
        if self._speech is not None:
            self.errors += self._speech.errors()
        self.show_errors()
        if self.errors:
            return False
        parts = model.changed_parts(result, *current)
        # GCV-9 (Testwache 30.12.): only the parts whose fields were changed in this form - a part the user did not
        # touch is never written, also when the config it was built from changed since (a remote copy that came
        # later, another sysop)
        start = model.collect(self._start_form, *current)[0]
        parts &= model.changed_parts(result, start['gui'], start['unit'], start['log'], start.get('shutdown'),
                                     start.get('guestbook'))
        with cfg_tx(self) as tx:
            if 'gui' in parts:
                tx.set_guiPARM_main(result['gui'])
                self._keep_map_cache(result['gui'], self)
                details = result['gui'].get(model.AX25_DETAILS_KEY, True)
                tx.on_done(lambda _failed: self._apply_gui(details))    # they read the stored values
            if 'unit' in parts:
                tx.set_unit_cfg(result['unit'])
                import fnc.date_fmt as date_fmt
                date_fmt.set_style(result['unit'].get('date_fmt'))     # PRIO 184 (rest d): new dates at once
            if 'log' in parts:
                tx.set_logging_cfg(result['log'])
            if 'shutdown' in parts:
                tx.set_CFG_by_key(model.SHUTDOWN_CFG_KEY, result['shutdown'])
            if 'guestbook' in parts:
                tx.set_guestbook_cfg(result['guestbook'])     # read by the node CLI at each command
        self._start_form = self.get_form()
        speech = self._speech is not None and self._speech.save()      # sound.set / sound.voice_set (the core saves)
        return bool(parts) or bool(speech)

    def _apply_gui(self, ax25_details: bool):
        """ after the transaction: the main window takes the new GUI values """
        self._apply_autosave()
        self._apply_stat_bars()
        self._apply_text_font()
        self._apply_text_wrap()
        self._apply_ax25_details(ax25_details)

    def _apply_stat_bars(self):
        """ the status bars of the main window take the new size at once (user 22.12.) """
        get_main = getattr(self._root_win, 'get_root_gui', None)     # root_win: the settings window
        apply = getattr(get_main() if get_main else None, 'apply_stat_bar_size', None)
        if apply is not None:
            apply()

    def _apply_text_font(self):
        """ the text windows of the main window take the new font at once """
        get_main = getattr(self._root_win, 'get_root_gui', None)
        apply = getattr(get_main() if get_main else None, 'apply_text_font', None)
        if apply is not None:
            apply()

    def _apply_text_wrap(self):
        """ PRIO 184 (rest a): QSO and monitor take the line wrap switches at once """
        get_main = getattr(self._root_win, 'get_root_gui', None)
        apply = getattr(get_main() if get_main else None, 'apply_text_wrap', None)
        if apply is not None:
            apply()

    def _apply_ax25_details(self, on: bool):
        """ the upper status bar of the main window shows or hides the extended part at once """
        get_main = getattr(self._root_win, 'get_root_gui', None)
        apply = getattr(get_main() if get_main else None, 'apply_ax25_details', None)
        if apply is not None:
            apply(on)

    @staticmethod
    def _keep_map_cache(gui: dict, owner=None):
        """ U7-7: set_guiPARM_main takes only keys the stored part has; a config from before the cache had none """
        value = gui.get(model.MAP_CACHE_KEY)
        if value is None:
            return
        with cfg_tx(owner if owner is not None else _Owner()) as tx:     # the caller's tx if one is open
            parm = tx.load_guiPARM_main()
            if parm.get(model.MAP_CACHE_KEY) != value:
                parm[model.MAP_CACHE_KEY] = value
                tx.save_guiPARM_main(parm)

    def _apply_autosave(self):
        """ the stored autosave interval takes effect (core.autosave_reinit; R56: over the facade) """
        core_link.call(self._root_win, 'core.autosave_reinit')
