"""
Schedule dialog of beacons, APRS beacons, BBS forward and AutoMail (PRIO 69 S4c: moved from
schedule/guiPoPT_Scheduler.py, the core package stays Tk-free, sketch S-15). Under the interval a preview
of the next 5 runs, computed by the same PoPTSchedule the planner uses (schedule/plan_view.preview_runs), so
30.02. or offset 59 show at once what they do.
"""
import copy
import time
import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.constant import WEEK_DAYS_GE
from cfg.logger_config import logger
from schedule.popt_sched import getNew_schedule_config
from fnc.str_fnc import get_strTab
from cfg.popt_config import POPT_CFG
from schedule import plan_view as pm
from gui.gui_classes.guiCL_tooltip import Tooltip


def hour_range(start: str, end: str):
    """ hours of 'from start to end' (KOORDINATION>GUI-2-42): end is exclusive, over midnight when start > end
    (22 to 6 -> 22, 23, 0 .. 5). Both empty, or start == end: [] = the whole day (no hour box ticked).
    One empty: from 0 / to 24. Not a number or outside 0..24: None. Stored as the hour boxes as before. """
    start, end = str(start).strip(), str(end).strip()
    if not start and not end:
        return []
    try:
        first = int(start) if start else 0
        last = int(end) if end else 24
    except ValueError:
        return None
    if not (0 <= first <= 24 and 0 <= last <= 24):
        return None
    first, last = first % 24, last % 24
    if first == last:
        return []
    if first < last:
        return list(range(first, last))
    return list(range(first, 24)) + list(range(0, last))


def night_with_days(hours, week_days) -> bool:
    """ True when the ticked hours run over midnight (23 and 0, not the whole day) and only some weekdays are
        ticked: the scheduler counts the hours after midnight to the ticked day itself, not to the night after it
        (jagd R48F, unlike the BBS call window) - the dialog says so (KOORDINATION, R49 decision A) """
    on_h = {h for h, v in dict(hours or {}).items() if v}
    on_d = [d for d, v in dict(week_days or {}).items() if v]
    return 23 in on_h and 0 in on_h and len(on_h) < 24 and 0 < len(on_d) < 7


class PoPT_Set_Scheduler(tk.Toplevel):
    def __init__(self, root_win, sel_frames=None):
        """
        ROOT WIN VARS needed:
        self.schedule_config = getNew_schedule_config()
        self.schedule_win = None
        Func needed/triggered when closed:
        self.scheduler_config_save_task()

        :returns to self._root_win.schedule_config on call self._set_vars_to_conf()
        :param root_win:
        # :param schedule_conf:   getNew_schedule_config()
        :param sel_frames:      ['min', 'h', 'wd', 'm', 'md']
        """
        self._lang = POPT_CFG.get_guiCFG_language()
        tk.Toplevel.__init__(self)
        self._root_win = root_win
        self._root_win.schedule_win = self
        # self._lang = root_win.language
        ##############
        # DEV
        """
        schedule_conf = build_schedule_config(intervall=5, move_time=20,
                                              minutes={10: True, 50: True},
                                              hours={1: True, 5: True},
                                              week_days={'MO': True, 'DO': True},
                                              month={1: True, 6: True},
                                              month_day={11: True, 16: True},
                                              set_interval=False)
        """
        ###################################
        # Vars
        if not self._root_win.schedule_config:
            self._root_win.schedule_config = getNew_schedule_config()
        self.schedule_config = self._root_win.schedule_config
        self._select_vars = {}
        self._min_sel = {}
        self._interval_var = tk.StringVar(self, value='0')
        self._offset_var = tk.StringVar(self, value='0')
        self._preview_var = tk.StringVar(self, value='')
        self._preview_job = None
        self._from_var = tk.StringVar(self, value='')
        self._to_var = tk.StringVar(self, value='')
        self._range_err_var = tk.StringVar(self, value='')
        # from/to typed but not applied yet: OK applies them (jagd R48F); a box clicked afterwards wins
        self._range_dirty = False
        self._applying = False
        for var in (self._from_var, self._to_var):
            var.trace_add('write', lambda *_a: setattr(self, '_range_dirty', True))
        if not self.schedule_config:
            self.schedule_config = getNew_schedule_config()
        if not sel_frames:
            sel_frames = ['min', 'h', 'wd', 'm', 'md']
            # sel_frames = ['wd', 'm', 'md']
        ###################################
        # self.title(STR_TABLE['msg_center'][self._lang])
        self.title(get_strTab('scheduler_set', self._lang))
        # self.style = self._root_win.style
        if all((hasattr(self._root_win, 'winfo_x'), hasattr(self._root_win, 'winfo_y'))):
            self.geometry(f"800x"
                          f"600"
                          f"+{self._root_win.winfo_x()}+" 
                          f"{self._root_win.winfo_y()}"
                          )
        else:
            self.geometry(f"800x"
                          f"600")
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.attributes("-topmost", True)
        self.attributes("-topmost", False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ######################################
        ###################################
        l_frame = ttk.Frame(main_f, borderwidth=20, width=150)
        r_frame = ttk.Frame(main_f, borderwidth=20)
        l_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=False)
        ttk.Separator(main_f, orient=tk.VERTICAL).pack(side=tk.LEFT, fill=tk.Y, expand=False)
        r_frame.pack(side=tk.LEFT, expand=False, anchor='n')
        ###################################
        # L
        intervall_frame = ttk.Frame(l_frame, borderwidth=5, height=30)
        btn_frame = ttk.Frame(l_frame, borderwidth=5, height=40)
        intervall_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
        btn_frame.pack(side=tk.BOTTOM, fill=tk.X, expand=False)
        self._init_interval_frame(intervall_frame)
        self._init_btn_frame(btn_frame)
        preview_frame = ttk.Frame(l_frame, borderwidth=5)
        preview_frame.pack(side=tk.TOP, fill=tk.X, expand=False, pady=(12, 0))
        ttk.Label(preview_frame, text=get_strTab('pl_sd_preview', self._lang)).pack(side=tk.TOP, anchor='w')
        self.preview_label = ttk.Label(preview_frame, textvariable=self._preview_var, font='TkFixedFont',
                                       justify=tk.LEFT, wraplength=260)
        self.preview_label.pack(side=tk.TOP, anchor='w', pady=(4, 0))
        if 'h' in sel_frames:
            ttk.Label(preview_frame, text=get_strTab('pl_sd_range_help', self._lang), justify=tk.LEFT,
                      wraplength=260).pack(side=tk.TOP, anchor='w', pady=(10, 0))

        # RIGHT

        if 'min' in sel_frames:
            min_frame = ttk.Frame(r_frame, borderwidth=5)
            min_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            ttk.Separator(r_frame, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, expand=False)

            ttk.Label(min_frame, text=get_strTab('minutes', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=False)
            self._init_select_frames(min_frame,
                                     [x * 5 for x in range(0, 12)],
                                     'minutes',
                                     6
                                     )
        if 'h' in sel_frames:
            h_frame = ttk.Frame(r_frame, borderwidth=5)
            h_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            ttk.Separator(r_frame, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, expand=False)

            ttk.Label(h_frame, text=get_strTab('hours', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=False)
            self._init_select_frames(h_frame,
                                     list(range(24)),
                                     'hours',
                                     6
                                     )
            self._init_range_row(h_frame)
        if 'wd' in sel_frames:
            weekDay_frame = ttk.Frame(r_frame, borderwidth=5)
            weekDay_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            ttk.Separator(r_frame, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, expand=False)

            ttk.Label(weekDay_frame, text=get_strTab('week_day', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=False)
            self._init_select_frames(weekDay_frame,
                                     WEEK_DAYS_GE,
                                     'week_days',
                                     7
                                     )

        if 'm' in sel_frames:
            month_frame = ttk.Frame(r_frame, borderwidth=5)
            month_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            ttk.Separator(r_frame, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, expand=False)

            ttk.Label(month_frame, text=get_strTab('month', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=False)
            self._init_select_frames(month_frame,
                                     list(range(1, 13)),
                                     'month',
                                     6
                                     )

        if 'md' in sel_frames:
            monthDay_frame = ttk.Frame(r_frame, borderwidth=5)
            monthDay_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            ttk.Separator(r_frame, orient=tk.HORIZONTAL).pack(side=tk.TOP, fill=tk.X, expand=False)

            ttk.Label(monthDay_frame, text=get_strTab('month_day', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=False)
            self._init_select_frames(monthDay_frame,
                                     list(range(1, 32)),
                                     'month_day',
                                     7
                                     )

        self._set_vars_fm_conf()
        self._state_min_frame()
        for var in [self._interval_var, self._offset_var] + [v for d in self._select_vars.values() for v in d.values()]:
            var.trace_add('write', lambda *_a: self._preview_later())
        for var in self._select_vars.get('hours', {}).values():
            var.trace_add('write', lambda *_a: self._applying or setattr(self, '_range_dirty', False))
        for key in ('hours', 'week_days'):
            for var in self._select_vars.get(key, {}).values():
                var.trace_add('write', lambda *_a: self._update_night_hint())
        self._update_night_hint()
        self.update_preview()

    def _update_night_hint(self):
        label = getattr(self, 'night_hint', None)
        if label is None:
            return
        hours = {h: v.get() for h, v in self._select_vars.get('hours', {}).items()}
        days = {d: v.get() for d, v in self._select_vars.get('week_days', {}).items()}
        if night_with_days(hours, days):
            if not label.winfo_manager():
                label.pack(side=tk.TOP, anchor='w', pady=(4, 0))
        elif label.winfo_manager():
            label.pack_forget()

    # ------------------------------------------------------------ preview (S4c)
    def _preview_later(self):
        """ one recalculation after a burst of changes ('reset' clears dozens of boxes) """
        if self._preview_job is None:
            self._preview_job = self.after(150, self.update_preview)

    def update_preview(self):
        self._preview_job = None
        now = time.time()
        conf = self._conf_from_vars()
        self._preview_var.set('\n'.join(pm.preview_lines(pm.preview_runs(conf, now), now,
                                                         lambda k: get_strTab(k, self._lang))))

    def _init_interval_frame(self, frame: ttk.Frame):
        ttk.Label(frame, text=get_strTab('intervall', self._lang)).pack(side=tk.TOP, fill=tk.X, expand=True)
        f1 = ttk.Frame(frame, borderwidth=3)
        f2 = ttk.Frame(frame, borderwidth=3)
        f1.pack(side=tk.TOP, expand=False, anchor='w')
        f2.pack(side=tk.TOP, expand=False, anchor='w')
        ttk.Label(f1, text=get_strTab('intervall_mn', self._lang), width=15).pack(side=tk.LEFT, expand=False)
        ttk.Spinbox(f1,
                   from_=0,
                   to=1440,
                   increment=1,
                   textvariable=self._interval_var,
                   width=5,
                   command=self._state_min_frame
                   ).pack(side=tk.LEFT, expand=False)
        ttk.Label(f2, text=get_strTab('offset_sec', self._lang), width=15).pack(side=tk.LEFT, expand=False)
        ttk.Spinbox(f2,
                   from_=0,
                   to=59,
                   increment=1,
                   textvariable=self._offset_var,
                   width=3
                   ).pack(side=tk.LEFT, expand=False)

    def _init_range_row(self, frame: ttk.Frame):
        """ 'from [hh] to [hh] (apply)': ticks the hour boxes (KOORDINATION>GUI-2-42) """
        row = ttk.Frame(frame)
        row.pack(side=tk.TOP, anchor='w', pady=(4, 0))
        tip = get_strTab('pl_sd_range_tip', self._lang) + '\n' + get_strTab('pl_sd_night_hint', self._lang)
        ttk.Label(row, text=get_strTab('pl_sd_from', self._lang)).pack(side=tk.LEFT)
        self.from_entry = ttk.Entry(row, textvariable=self._from_var, width=3)
        self.from_entry.pack(side=tk.LEFT, padx=(3, 6))
        ttk.Label(row, text=get_strTab('pl_sd_to', self._lang)).pack(side=tk.LEFT)
        self.to_entry = ttk.Entry(row, textvariable=self._to_var, width=3)
        self.to_entry.pack(side=tk.LEFT, padx=(3, 6))
        self.range_btn = ttk.Button(row, text=get_strTab('pl_sd_apply', self._lang), command=self.apply_range)
        self.range_btn.pack(side=tk.LEFT)
        ttk.Label(row, textvariable=self._range_err_var, foreground='red').pack(side=tk.LEFT, padx=(6, 0))
        for widget in (self.from_entry, self.to_entry, self.range_btn):
            Tooltip(widget, tip)
        for entry in (self.from_entry, self.to_entry):
            entry.bind('<Return>', lambda _e: self.apply_range())
        # shown only while hours over midnight meet chosen weekdays (packed / forgotten by _update_night_hint)
        self.night_hint = ttk.Label(frame, text=get_strTab('pl_sd_night_hint', self._lang), justify=tk.LEFT,
                                    wraplength=330)

    def apply_range(self):
        """ tick the hours of 'from - to' (only those); empty fields: the whole day (no box) """
        hours = hour_range(self._from_var.get(), self._to_var.get())
        if hours is None:
            self._range_err_var.set(get_strTab('pl_sd_range_bad', self._lang))
            return False
        self._range_err_var.set('')
        self._applying = True
        try:
            for hour, var in self._select_vars.get('hours', {}).items():
                var.set(hour in hours)
        finally:
            self._applying = False
        self._range_dirty = False
        return True

    def _init_btn_frame(self, frame: ttk.Frame):
        ttk.Button(frame,
                  text=get_strTab('OK', self._lang),
                  command=self._ok
                  ).pack(side=tk.LEFT, expand=False)
        ttk.Button(frame,
                  text=get_strTab('cancel', self._lang),
                  command=self._close
                  ).pack(side=tk.RIGHT, expand=False)
        ttk.Button(frame,
                  text=get_strTab('reset', self._lang),
                  command=self._reset_all_selVars
                  ).pack(side=tk.RIGHT, expand=False)

    def _init_select_frames(self, frame: ttk.Frame, sel_list: list, var_k, items_p_line=7):
        """
        :param frame: tk.Frame
        :param sel_list: list
        :return: var_dict: dict
        """
        var_dict = {}
        el_c = 0
        intern_frame = ttk.Frame(frame)
        intern_frame.pack(side=tk.LEFT, expand=False)
        ttk.Button(intern_frame,
                  text=get_strTab('reset', self._lang),
                  command=lambda: self._reset_selVars(var_k)
                  ).pack(side=tk.TOP, expand=False)
        for el in sel_list:
            if not el_c:
                intern_frame = ttk.Frame(frame)
                intern_frame.pack(side=tk.TOP, fill=tk.X, expand=False)
            if intern_frame:
                var = tk.BooleanVar(self)
                var_dict[el] = var
                text = str(el).ljust(3)
                chk_btn = ttk.Checkbutton(intern_frame, text=text, variable=var, width=2)
                chk_btn.pack(side=tk.LEFT)

                if var_k == 'minutes':
                    self._min_sel[el] = chk_btn
                el_c = (el_c + 1) % items_p_line
        self._select_vars[var_k] = var_dict

    def _set_vars_fm_conf(self):
        for k in self._select_vars.keys():
            for kk in self._select_vars[k]:
                if self.schedule_config.get(k, {}).get(kk, False):
                    self._select_vars[k][kk].set(True)
        self._interval_var.set(value=self.schedule_config["repeat_min"])
        self._offset_var.set(value=self.schedule_config["move"])

    def _conf_from_vars(self) -> dict:
        """ the plan as the boxes show it now (a copy; the caller's config changes only with OK) """
        conf = copy.deepcopy(self.schedule_config)
        for k in self._select_vars.keys():
            for kk in list(self._select_vars.get(k, {}).keys()):
                if not conf.get(k, None):
                    conf[k] = {}
                conf[k][kk] = bool(self._select_vars[k][kk].get())
        try:
            conf["repeat_min"] = int(float(self._interval_var.get()))
        except ValueError:
            conf["repeat_min"] = 0
        try:
            conf["move"] = int(float(self._offset_var.get()))
        except ValueError:
            conf["move"] = 0
        return conf

    def _set_vars_to_conf(self):
        self.schedule_config.update(self._conf_from_vars())
        self._root_win.schedule_config = dict(self.schedule_config)

    def _state_min_frame(self, event=None):
        if float(self._interval_var.get()):
            self._disable_min_sel()
        else:
            self._enable_min_sel()

    def _disable_min_sel(self):
        for k in self._min_sel.keys():
            if self._min_sel[k].cget('state') == 'normal':
                self._min_sel[k].configure(state='disabled')

    def _enable_min_sel(self):
        for k in self._min_sel.keys():
            if self._min_sel[k].cget('state') == 'disabled':
                self._min_sel[k].configure(state='normal')

    def _reset_selVars(self, var_k):
        sel_vars = self._select_vars.get(var_k, {})
        for k in sel_vars.keys():
            sel_vars[k].set(False)

    def _reset_all_selVars(self):
        for k in self._select_vars.keys():
            for kk in self._select_vars[k].keys():
                self._select_vars[k][kk].set(False)
        self._interval_var.set(value='0')
        self._offset_var.set(value='0')
        self._state_min_frame()

    def _ok(self):
        # a typed 'from - to' without 'apply'/Return counts too; bad input keeps the dialog open with its error
        if self._range_dirty and not self.apply_range():
            return
        self._set_vars_to_conf()
        if hasattr(self._root_win, 'scheduler_config_save_task'):
            self._root_win.scheduler_config_save_task()
        self._close()

    def _close(self):
        if self._preview_job is not None:
            try:
                self.after_cancel(self._preview_job)
            except tk.TclError:     # window already gone: nothing left to cancel
                pass
            self._preview_job = None
        self._root_win.schedule_win = None
        self.destroy()

    def destroy_win(self):
        self._close()