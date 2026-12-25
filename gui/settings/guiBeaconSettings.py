import copy
import os
import tkinter as tk
from tkinter import messagebox
from tkinter import filedialog as fd
from tkinter import ttk as ttk
from tkinter import scrolledtext  # noqa: F401  (loads tk.scrolledtext used below)
from cfg.constant import GUI_DISABLED_CLR
from cfg.default_config import getNew_BEACON_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx, mirror_of
from gui.settings import core_link
from gui.settings.port_settings.radio_ports import radio_cfg_ids, radio_row_ids
from fnc.file_fnc import get_bin_fm_file
from fnc.str_fnc import tk_filter_bad_chars, get_strTab, zeilenumbruch_lines
from gui.planner.schedule_dialog import PoPT_Set_Scheduler
from schedule.popt_sched import getNew_schedule_config
from schedule.tasks.BeaconTask import BEACON_DIR, beacon_file_name, resolve_beacon_file
from gui import fonts


class BeaconTab:
    def __init__(self, root, tabclt: ttk.Notebook, beacon: dict):
        self._need_reinit = False
        self._tab_clt = tabclt
        self._root_win = root
        remote = getattr(root, 'is_remote', False)
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self.own_tab = ttk.Frame(self._tab_clt)
        self.beacon: dict = beacon
        self.schedule_config = self.beacon.get('scheduler_cfg', getNew_schedule_config())

        #################
        # Von
        call_x = 10
        call_y = 20
        call_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('from')}:")
        call_label.place(x=call_x, y=call_y)
        self.from_select_var = tk.StringVar(self.own_tab)
        # from_opt = dict(PORT_HANDLER.ax25_stations_settings)
        opt = root.call_options()
        if not opt:
            opt = ['NOCALL']
        self.from_select_var.set(beacon.get('own_call', 'NOCALL'))  # default value
        opt = [self.from_select_var.get()] + opt
        from_call = ttk.OptionMenu(self.own_tab, self.from_select_var, *opt, command=self._cmd_fm_call_set)
        #from_call.configure(width=8, height=1)
        from_call.place(x=call_x + 55, y=call_y - 5)

        #################
        #################
        # An
        call_x = 220
        call_y = 20
        call_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('to')}:")
        call_label.place(x=call_x, y=call_y)
        self.call = ttk.Entry(self.own_tab, width=9)
        self.call.place(x=call_x + 35, y=call_y)
        self.call.insert(tk.END, beacon.get('dest_call', 'BEACON'))
        #################
        # VIA
        call_x = 370
        call_y = 20
        call_label = ttk.Label(self.own_tab, text='VIA:')
        call_label.place(x=call_x, y=call_y)
        self.via = ttk.Entry(self.own_tab, width=35)
        self.via.place(x=call_x + 40, y=call_y)
        vias = ' '.join(beacon.get('via_calls', []))
        self.via.insert(tk.END, vias)
        #################
        #################
        # CTL or RPT
        call_x = 750
        call_y = 20
        self.aprs_check_var = tk.IntVar(self.own_tab)
        self.aprs_check = ttk.Checkbutton(self.own_tab,
                                         text='CTL/RPT',
                                         variable=self.aprs_check_var)
        self.aprs_check.var = self.aprs_check_var
        if beacon.get('cmd_poll', (False, False))[0]:
            # self.aprs_check.select()
            self.aprs_check_var.set(1)
        self.aprs_check.place(x=call_x + 55, y=call_y)
        #################
        # Poll
        call_x = 750
        call_y = 55
        self.pool_check_var = tk.IntVar(self.own_tab)
        self.pool_check = ttk.Checkbutton(self.own_tab,
                                         text='Poll',
                                         variable=self.pool_check_var)
        self.pool_check.var = self.pool_check_var
        if beacon.get('cmd_poll', (False, False))[1]:
            # self.pool_check.select()
            self.pool_check_var.set(1)
        self.pool_check.place(x=call_x + 55, y=call_y)
        #################
        #################
        # Port
        call_x = 10
        call_y = 55
        call_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('port')}:")
        call_label.place(x=call_x, y=call_y)
        self.port_select_var = tk.StringVar(self.own_tab)
        self.port_select_var.set(str(beacon.get('port_id', 0)))  # default value
        opt = root.port_options()
        if not opt:
            opt = ['0']
        opt = [self.port_select_var.get()] + opt
        port = ttk.OptionMenu(self.own_tab,
                             self.port_select_var,
                             *opt,
                             )
        #.configure(width=8, height=1)
        port.place(x=call_x + 55, y=call_y - 5)
        #################
        #################
        # Intervall
        call_x = 220
        call_y = 55
        call_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('intervall')} (min):")
        call_label.place(x=call_x, y=call_y)
        self.intervall_var = tk.StringVar(self.own_tab)
        self.intervall_var.set(str(int(self.schedule_config.get('repeat_min', 30))))
        self._interv = ttk.Entry(self.own_tab, width=4, textvariable=self.intervall_var)
        self._interv.place(x=call_x + 135, y=call_y)
        self._interv.bind('<KeyRelease>', self._set_need_reinit)
        #################
        # Versatz
        call_x = 420
        call_y = 55
        move_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('versatz')} (s):")
        move_label.place(x=call_x, y=call_y)
        self.move_var = tk.StringVar(self.own_tab)
        self.move_var.set(str(self.schedule_config.get('move', 0)))
        move = ttk.Entry(self.own_tab, width=5, textvariable=self.move_var)
        move.place(x=call_x + 135, y=call_y)
        move.bind('<KeyRelease>', self._set_need_reinit)

        #################
        #################
        # Active Checkbox
        call_x = 750
        call_y = 90
        self.active_check_var = tk.IntVar(self.own_tab)
        active_check = ttk.Checkbutton(self.own_tab,
                                      text=self._getTabStr('active'),
                                      variable=self.active_check_var,
                                      command=self._cmd_be_enabled)
        active_check.var = self.active_check_var
        active_check.place(x=call_x + 55, y=call_y)
        if beacon.get('is_enabled', False):
            self.active_check_var.set(1)
            # active_check.select()

        ########################
        # Typ TEXT/MH/File bla .. .
        call_x = 750
        call_y = 125
        ttk.Label(self.own_tab, text='Typ: ').place(x=call_x + 68, y=call_y)
        options = ["Text", "File", "MH"]
        self.beacon_type_var = tk.StringVar(self.own_tab)
        self.beacon_type_var.set(beacon.get('typ', 'Text'))
        options = [self.beacon_type_var.get()] + options
        ttk.OptionMenu(self.own_tab,
                      self.beacon_type_var,
                      command=self._cmd_be_change_typ,
                      *options
                      ).place(x=call_x + 125, y=call_y)

        ####################################################
        # Scheduler BTN
        call_x = 600
        call_y = 55
        ttk.Button(self.own_tab,
                  text=f"{self._getTabStr('scheduler')}",
                  command=self._open_schedWin
                  ).place(x=call_x + 55, y=call_y)

        ###################################################################
        #################
        # Beacon Text
        call_x = 10
        call_y = 175
        # call_y = 100
        self.b_text_ent = tk.scrolledtext.ScrolledText(self.own_tab, font=fonts.mono(self.own_tab, 12))
        # self.b_text_ent.configure(width=83, height=15)
        self.b_text_ent.configure(width=82, height=8)
        self.b_text_ent.place(x=call_x, y=call_y)
        self.b_text_ent.insert(tk.END, beacon.get('text', ''))
        self.b_text_ent.bind('<KeyRelease>', self._update_byte_c_var_bind)

        #################
        # Aus Datei
        call_x = 10
        call_y = self._root_win.win_height - 180
        # call_y = 100
        call_label = ttk.Label(self.own_tab, text=f"{self._getTabStr('text_fm_file')}:")
        call_label.place(x=call_x, y=call_y)
        self.be_txt_filename_var = tk.StringVar(self.own_tab)
        self._be_txt_filename = ttk.Entry(self.own_tab, textvariable=self.be_txt_filename_var, width=50)
        self._be_txt_filename.bind("<KeyRelease>", self._on_key_press_filename_ent)
        self._b_text_bg_color = self.b_text_ent.cget('background')
        self.be_txt_filename_var.set(beacon.get('text_filename', ''))
        self._be_txt_filename.place(x=call_x + 140, y=call_y)
        be_txt_openfile_btn = ttk.Button(self.own_tab, text=self._getTabStr('file_1'), command=self._select_files)
        be_txt_openfile_btn.place(x=call_x + 710, y=call_y - 2)
        # P1b: the file is on the other station (local only field, R17b): neither shown for change nor read here
        self._file_locked = remote
        if remote:
            be_txt_openfile_btn.configure(state='disabled')
        #################
        # Byte Zähler
        call_x = 10
        call_y = self._root_win.win_height - 220
        self._byte_count_var = tk.StringVar(self.own_tab, '')
        ttk.Label(self.own_tab,
                 textvariable=self._byte_count_var,
                 #font=(None, 9),
                 ).place(x=call_x, y=call_y)
        self._update_byte_c_var_fm_text()
        self._cmd_be_change_typ()
        self._init_r_click_menu()

    # =============================================
    def _init_r_click_menu(self):
        """ PRIO 67 stage 2: Cut / Copy / Paste / Select all come from the class menu of every text field
        (guiCL_text_menu); the byte counter follows a paste or cut from the menu or the keys. """
        for seq in ('<<Paste>>', '<<Cut>>'):
            self.b_text_ent.bind(seq, self._after_edit, add='+')

    def _after_edit(self, _event=None):
        """ after Tk's own <<Paste>> / <<Cut>> (class binding, runs after this widget binding) """
        def update():
            try:
                self._update_byte_c_var_bind()
            except tk.TclError:
                pass                    # window closed meanwhile
        self.b_text_ent.after_idle(update)

    def _update_byte_c_var_fm_text(self):
        new_text = f"{len(self.beacon.get('text', ''))}/256 Bytes"
        self._byte_count_var.set(new_text)

    def _update_byte_c_var_bind(self, event=None):
        #ind2 = str(int(float(self.b_text_ent.index(tk.INSERT)))) + '.0'
        text = zeilenumbruch_lines(self.b_text_ent.get(0.0, tk.END)[:-1])
        self.b_text_ent.delete(0.0, tk.END)
        self.b_text_ent.insert(tk.INSERT, text)
        #text = self.b_text_ent.get(0.0, tk.END)[:-1]
        t_len = len(text)
        if t_len > 256:
            ind = t_len - 256
            self.b_text_ent.delete(f'insert-{ind}c', tk.INSERT)
            text = self.b_text_ent.get(0.0, tk.END)[:-1]

        t_len = len(text)
        new_text = f"{t_len}/256 Bytes"
        self._byte_count_var.set(new_text)
        self._need_reinit = True

    def _cmd_be_enabled(self):
        self._need_reinit = True
        self.beacon['is_enabled'] = bool(self.active_check_var.get())

    def _cmd_fm_call_set(self, event):
        self.beacon['own_call'] = str(self.from_select_var.get())
        _label_txt = '{} {}'.format(self.port_select_var.get(), self.from_select_var.get())
        self._root_win.tabControl.tab(self._root_win.tab_list.index(self), text=_label_txt)
        # self._root.change_port(None)
        self._need_reinit = True

    def _on_key_press_filename_ent(self, event):
        # print(event)
        filename = self.be_txt_filename_var.get()
        if filename:
            self.beacon['text_filename'] = filename
            bin_text = get_bin_fm_file(filename)
            if bin_text:
                self.beacon['text'] = bin_text.decode('utf-8', 'ignore')[:256]
                self.b_text_ent.configure(state='normal', background=GUI_DISABLED_CLR)
                self.b_text_ent.delete('1.0', tk.END)
                self.b_text_ent.insert(tk.END, tk_filter_bad_chars(self.beacon['text']))
                self.b_text_ent.configure(state='disabled')
            else:
                self.b_text_ent.configure(state='normal', background=self._b_text_bg_color)
                # self.be_txt_filename_var.set('')
                self.beacon['text_filename'] = ''
        else:
            # self.be_txt_filename_var.set('')
            self.beacon['text_filename'] = ''
            self.b_text_ent.configure(state='normal', background=self._b_text_bg_color)
        self._need_reinit = True
        self._update_byte_c_var_fm_text()

    def _select_files(self):
        # self._root.attributes("-topmost", False)
        # self.root.lower
        filetypes = (
            ('text files', '*.txt'),
            ('All files', '*.*')
        )

        os.makedirs(BEACON_DIR, exist_ok=True)
        filenames = fd.askopenfilenames(
            title='Open files',
            initialdir=BEACON_DIR,
            filetypes=filetypes,
            parent=self._root_win)
        # self._root.lift()
        if filenames:
            name, problem = beacon_file_name(filenames[0])
            if name is None:
                # L6: a file outside data/beacon is never sent; before, the chooser took it with a preview
                logger.info(f"Beacon settings: file refused ({problem})")
                messagebox.showwarning(self._getTabStr('text_fm_file'), self._getTabStr('pl_be_file_outside'),
                                       parent=self._root_win)
                return
            self.be_txt_filename_var.set(name)
            self.beacon['text_filename'] = name
            bin_text = get_bin_fm_file(resolve_beacon_file(name)[0] or filenames[0])
            if bin_text:
                self.beacon['text'] = str(bin_text.decode('utf-8', 'ignore'))[:256]
                self.b_text_ent.configure(state='normal', background=GUI_DISABLED_CLR)
                self.b_text_ent.delete('1.0', tk.END)
                self.b_text_ent.insert(tk.END, tk_filter_bad_chars(self.beacon['text']))
                self.b_text_ent.configure(state='disabled')
            else:
                self.b_text_ent.configure(state='normal', background=self._b_text_bg_color)
                self.be_txt_filename_var.set('')
                self.beacon['text_filename'] = ''
        else:
            self.be_txt_filename_var.set('')
            self.beacon['text_filename'] = ''
            self.b_text_ent.configure(state='normal', background=self._b_text_bg_color)
        self._update_byte_c_var_fm_text()

    def _disable_intervall(self):
        hours = self.schedule_config.get('hours', {})
        minutes = self.schedule_config.get('minutes', {})

        for k in hours:
            if hours[k]:
                self._interv.configure(state='disabled')
                return
        for k in minutes:
            if minutes[k]:
                self._interv.configure(state='disabled')
                return
        self._interv.configure(state='normal')

    def _cmd_be_change_typ(self, event=None):
        if self.beacon_type_var.get() == "Text":
            self.b_text_ent.configure(state='normal', background=self._b_text_bg_color)
            self._be_txt_filename.configure(state='disabled', background=GUI_DISABLED_CLR)
        elif self.beacon_type_var.get() == "File":
            self.b_text_ent.configure(state='disabled', background=GUI_DISABLED_CLR)
            self._be_txt_filename.configure(state='disabled' if getattr(self, '_file_locked', False) else 'normal',
                                            background=self._b_text_bg_color)
        # elif self.beacon_type_var.get() == "MH":
        else:
            self.b_text_ent.configure(state='disabled', background=GUI_DISABLED_CLR)
            self._be_txt_filename.configure(state='disabled', background=GUI_DISABLED_CLR)

    def _open_schedWin(self):
        try:
            self.schedule_config['repeat_min'] = int(float(self.intervall_var.get()))
        except ValueError:
            pass
        try:
            self.schedule_config['move'] = int(float(self.move_var.get()))
        except ValueError:
            pass
        if not self._root_win.schedule_win:
            PoPT_Set_Scheduler(self)

    def scheduler_config_save_task(self):
        """ Task fm PoPT-Scheduler_win"""
        self.move_var.set(str(int(self.schedule_config.get('move', 0))))
        self.intervall_var.set(str(int(self.schedule_config.get('repeat_min', 30))))
        self._disable_intervall()
        self._need_reinit = True

    def _set_need_reinit(self, event=None):
        self._need_reinit = True

    def need_reinit(self):
        return self._need_reinit

class BeaconSettings(ttk.Frame):
    SECTION = 'beacon_tasks'      # P1b: config section of the remote form

    def __init__(self, tabctl, main_win, source=None):
        ttk.Frame.__init__(self, tabctl)
        # P1b: with a remote source (PRP admin) the tab reads the snapshot, never writes, and keeps the
        # list as it is (no new or deleted beacon: those go through the editor)
        self._src = source
        self.is_remote = bool(getattr(source, 'remote', False))
        self._getTabStr    = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self._need_reinit  = False
        self._main_win     = main_win       # R56: the running ports and beacon.reinit over the facade (core_link)
        self.win_height    = 540
        self.win_width     = 1060
        self.schedule_win  = None
        ####################################
        # R50 (user live, KOORDINATION>GUI-159): head row and notebook by grid, not place(). With place() only the
        # page asked for 1x1 px; shown in the settings window at its usual size the grid of the page area did not
        # lay it out again (the area kept its size), so the page stayed 1x1 - empty, no 'new beacon' - until the
        # window was resized (full screen).
        self.columnconfigure(0, weight=1)
        self.rowconfigure(1, weight=1)
        head = ttk.Frame(self)
        head.grid(row=0, column=0, sticky='ew', padx=20, pady=(10, 8))
        head.columnconfigure(1, weight=1)
        # New Station, Del Station Buttons
        new_btn = ttk.Button(head,
                  text=self._getTabStr('new_beacon'),
                  # font=("TkFixedFont", 15),
                  # bg="green",
                  # no fixed width: 10 characters cut 'New Beacon' to 'New Beaco' (screenshot R50)
                  command=self._new_beacon_btn_cmd)
        new_btn.grid(row=0, column=0, sticky='w')
        del_btn = tk.Button(head,
                  text=self._getTabStr('delete'),
                  # font=("TkFixedFont", 15),
                  bg="red3",
                  #height=1,
                  width=10,
                  command=self._del_beacon_btn_cmd,
                  relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                  highlightthickness=0,
                  )
        # right-aligned: a wider text or font must not push it past the page (fit test, all languages, R40)
        del_btn.grid(row=0, column=2, sticky='e')
        if self.is_remote:
            new_btn.configure(state='disabled')
            del_btn.configure(state='disabled')

        ############################################
        # GUI-2>GUI-26: the per-beacon file row sat 5 px below the notebook in classic (+10 % fonts); 20 px more
        # room inside (the page is 610 px high in the small room, the notebook ends well above)
        self.tabControl = ttk.Notebook(self, height=self.win_height - 120, width=self.win_width - 40)
        self.tabControl.grid(row=1, column=0, sticky='nw', padx=20)
        self.tab_list = []
        self._tasks = self._load_tasks()
        # Tab Frames
        for index, beacon in enumerate(self._tasks):
            port_id = beacon.get('port_id', 0)
            own_call = beacon.get('own_call', '')
            if own_call:
                label_txt = '{} {}'.format(own_call, port_id)
                tab = BeaconTab(self, self.tabControl, beacon)
                tab.task_index = index
                self.tabControl.add(tab.own_tab, text=label_txt)
                self.tab_list.append(tab)
        self._remote_base = self._collect_tasks() if self.is_remote else None

    # ------------------------------------------------------------------ P1b source
    def _load_tasks(self) -> list:
        if self.is_remote:
            tasks = self._src.section(self.SECTION)
            return [dict(t) for t in tasks if isinstance(t, dict)] if isinstance(tasks, list) else []
        return copy.deepcopy(mirror_of(self).get_Beacon_tasks())    # the tabs edit them in place (R58)

    def call_options(self) -> list:
        if self.is_remote:      # station configs are local only (L17): the calls the beacons already use
            return sorted({str(t.get('own_call')) for t in self._tasks if t.get('own_call')})
        return list(mirror_of(self).get_stat_CFG_keys())

    def port_options(self) -> list:
        if self.is_remote:
            ports = self._src.port_cfgs() if hasattr(self._src, 'port_cfgs') else {}
            ids = {str(pid) for pid in ports} | {str(t.get('port_id', 0)) for t in self._tasks}
            return sorted(ids, key=lambda x: (len(x), x))
        rows = core_link.snapshot(self._main_win, 'ports')
        if isinstance(rows, dict):
            return radio_row_ids(rows)
        # no core (tests, no main window): the configured ones, from the config mirror
        return radio_cfg_ids(mirror_of(self._main_win or self, module_globals=globals()).get_port_CFGs())

    @staticmethod
    def _task_of(tab) -> dict:
        """ the beacon of a tab from its form, a new dict (the tab's own data stays) """
        beacon = copy.deepcopy(tab.beacon)
        beacon['own_call'] = tab.from_select_var.get()
        beacon['dest_call'] = tab.call.get()
        beacon['via_calls'] = tab.via.get().split()     # B1: double/trailing blanks gave empty digis
        beacon['cmd_poll'] = (bool(tab.aprs_check_var.get()), bool(tab.pool_check_var.get()))
        beacon['port_id'] = int(tab.port_select_var.get())
        sched = beacon.setdefault('scheduler_cfg', getNew_schedule_config())
        try:
            sched['repeat_min'] = float(tab.intervall_var.get())
        except ValueError:
            logger.warning(f"Beacon {beacon['own_call']}>{beacon['dest_call']}: interval "
                           f"{tab.intervall_var.get()!r} is no number, old value {sched.get('repeat_min')} kept")
        try:
            sched['move'] = int(tab.move_var.get())
        except ValueError:
            logger.warning(f"Beacon {beacon['own_call']}>{beacon['dest_call']}: offset "
                           f"{tab.move_var.get()!r} is no whole number, old value {sched.get('move')} kept")
        beacon['text'] = tab.b_text_ent.get(0.0, tk.END)[:-1]
        beacon['text_filename'] = str(tab.be_txt_filename_var.get())
        beacon['typ'] = tab.beacon_type_var.get()
        return beacon

    def _collect_tasks(self) -> dict:
        """ {list index: beacon} of the shown beacons """
        return {tab.task_index: self._task_of(tab) for tab in self.tab_list if hasattr(tab, 'task_index')}

    def remote_changes(self) -> tuple:
        """ P1b: {beacon_tasks.<index>.<key>: value} the user changed in this remote form """
        from gui.settings.port_settings.model import mask_changes
        if not self.is_remote:
            return {}, []
        paths = {}
        for index, beacon in self._collect_tasks().items():
            for key, value in mask_changes(self._remote_base.get(index, {}), beacon).items():
                paths[f'{self.SECTION}.{index}.{key}'] = value
        return paths, []

    def _set_vars(self):
        with cfg_tx(self) as tx:            # the settings window's transaction if one is open
            BeaconSettings._set_beacon_tasks(self, tx)

    def _set_beacon_tasks(self, tx):
        beacon_tasks = []
        for tab in self.tab_list:
            if tab.need_reinit():
                self._need_reinit = True
            tab.beacon['own_call'] = tab.from_select_var.get()
            tab.beacon['dest_call'] = tab.call.get()
            if tab.beacon['own_call'] != 'NOCALL':
                tab.beacon['via_calls'] = tab.via.get().split()   # B1: no empty digis from extra blanks
                cmd_rpt = bool(tab.aprs_check_var.get())
                poll = bool(tab.pool_check_var.get())
                tab.beacon['cmd_poll'] = (cmd_rpt, poll)
                # tab.beacon['is_enabled'] = bool(tab.active_check_var.get())
                tab.beacon['port_id'] = int(tab.port_select_var.get())
                try:
                    tab.beacon['scheduler_cfg']['repeat_min'] = float(tab.intervall_var.get())
                except ValueError:
                    pass
                try:
                    tab.beacon['scheduler_cfg']['move'] = int(tab.move_var.get())
                except ValueError:
                    pass
                tab.beacon['text'] = tab.b_text_ent.get(0.0, tk.END)[:-1]
                tab.beacon['text_filename'] = str(tab.be_txt_filename_var.get())
                tab.beacon['typ'] = tab.beacon_type_var.get()
                port_id = tab.beacon['port_id']
                stat_call = tab.beacon['own_call']
                label_txt = f'{stat_call} {port_id}'
                self.tabControl.tab(self.tab_list.index(tab), text=label_txt)
            # B3: every tab is saved, also one still on NOCALL (a draft; the planner skips it with 'nocall').
            # Before, such a beacon vanished from the config at the next OK.
            beacon_tasks.append(dict(tab.beacon))
        tx.set_Beacon_tasks(beacon_tasks)

    def _re_init_beacons(self):
        core_link.call(self._main_win, 'beacon.reinit')

    def _new_beacon_btn_cmd(self):
        # ax25_frame: AX25Frame, port_id: int, repeat_time: int, move_time: int, aprs_stuff: bool = False
        beacon = getNew_BEACON_cfg()
        own_call = beacon.get('own_call', 'NOCALL')
        port_id = beacon.get('port_id', 0)
        label_txt = '{} {} {}'.format(len(self.tab_list), own_call, port_id)
        tab = BeaconTab(self, self.tabControl, beacon)
        self.tabControl.add(tab.own_tab, text=label_txt)
        self.tabControl.select(len(self.tab_list))
        self.tab_list.append(tab)

    def _del_beacon_btn_cmd(self):
        try:
            ind = self.tabControl.index('current')
        except tk.TclError:
            pass
        else:
            del self.tab_list[ind]
            self.tabControl.forget(ind)
    # ====================================
    def clear_clipboard(self):
        self.clipboard_clear()

    def append_clipboard(self, text: str):
        self.clipboard_append(text)

    def get_clipboard(self):
        try:
            return self.clipboard_get()
        except tk.TclError:
            logger.warning("guiStationSettings: TclError Clipboard no STR")
            return ''

    # ====================================
    def save_config(self):
        # The settings window writes the main config once after all tabs (CONFIG-35);
        # the beacon tasks read POPT_CFG in memory.
        if self.is_remote:
            return False            # P1b: a remote form never writes the local config
        with cfg_tx(self) as tx:
            self._set_vars()
            if not self._need_reinit:
                return False
            # the beacon tasks are built from the stored config: after the core took it
            tx.on_done(lambda _failed: self._re_init_beacons())
            self._need_reinit = False
            return True
