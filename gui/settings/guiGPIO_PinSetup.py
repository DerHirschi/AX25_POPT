"""
GPIO pin setup window (from the GPIO settings tab). R56 (KOORDINATION>CONFIG-76): the running GPIO part only over
the facade - pin check (gpio.check_pin, slow), set up (gpio.init_pin, slow) and value (gpio.pin_val) through the
main window's client (gui/settings/core_link.py, poptGPIO/gpio_ui_port.py).
"""
import tkinter as tk
from tkinter import ttk, messagebox

from cfg.bundled import bundled
from cfg.constant import GPIO_RANGE
from cfg.default_config import getNew_gpio_pin_cfg
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from gui.settings import core_link
from gui.settings.cfg_write import cfg_tx, mirror_of
from fnc.str_fnc import get_strTab
from poptGPIO.pin_check import refused, taken_despite, warning_text


class GPIO_pinSetup(tk.Toplevel):
    def __init__(self, root_win, pin_id=1):
        tk.Toplevel.__init__(self)
        win_width = 600
        win_height = 400
        # self.style = root_win.style
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.winfo_x()}+"
                      f"{root_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        # self.attributes("-topmost", True)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        self.title('GPIO')
        #####################################################
        self._root_win = root_win
        self._gpio = root_win.get_gpio()        # the GPIO tab's gpio.state (None without a device)
        ###############
        self._gpio_cfg = mirror_of(self).get_gpio_cfg()
        self._pin_cfg = '', {}
        self._is_pin_init = False
        self._pin_fnc_opt = dict(
            dx_alarm        =self._setup_output_pins,
            conn_alarm      =self._setup_output_pins,
            pms_alarm       =self._setup_output_pins,
            aprs_alarm      =self._setup_output_pins,
            sysop_alarm     =self._setup_output_pins,
            #custom_cli_cmd  =self._setup_output_pins,
        )
        self._output_task_names = []
        for el_k, el_fnc in self._pin_fnc_opt.items():
            if el_fnc.__name__ == '_setup_output_pins':
                self._output_task_names.append(str(el_k))

        self._pol_opt = dict(
            normal=True,
            inverted=False
        )
        ###############
        self._pin_id_var    = tk.StringVar(self, value=str(pin_id))
        self._pin_fnc_var   = tk.StringVar(self)
        self._blink_var     = tk.StringVar(self, value=str(1))
        self._hold_var      = tk.IntVar(self,    value=0)
        self._hold_off_var  = tk.BooleanVar(self,value=True)
        self._pol_var       = tk.StringVar(self, value='normal')

        self._init_lable_var = tk.StringVar(self,value='! Not initialised !')
        self._dir_lable_var = tk.StringVar(self, value='Direction Input: n.a')
        self._val_lable_var = tk.StringVar(self, value='Value: n.a')
        self._pol_lable_var = tk.StringVar(self, value='Polarity: n.a')
        #####################################################
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        #####################################################
        upper_frame = ttk.Frame(main_f)
        upper_frame.pack(expand=False, fill='x')
        # Pin Sel
        pin_opt_frame = ttk.Frame(upper_frame)
        pin_opt_frame.pack(side='left', padx=10, pady=10)
        ttk.Label(pin_opt_frame, text='PIN: ').pack(side='left', padx=5)
        min_pin = GPIO_RANGE[0]
        max_pin = GPIO_RANGE[1]
        pin_selector = ttk.Spinbox(pin_opt_frame,
                                  from_=min_pin,
                                  to=max_pin,
                                  increment=1,
                                  width=3,
                                  textvariable=self._pin_id_var,
                                  command=self._switch_pin_id,
                                  state='normal')

        pin_selector.pack(side='left', padx=10)
        # Init Btn

        setup_btn = ttk.Button(
            upper_frame,
            text='Setup',
            command=self.setup_pin_btn
        )
        setup_btn.pack(side='left', padx=70,)

        del_btn = ttk.Button(
            upper_frame,
            text=self._getTabStr('delete'),
            command=self._del_pin
        )
        del_btn.pack(side='left', )

        ###########################################
        # Parameter Frame
        param_frame = ttk.Frame(main_f)
        param_frame.pack(expand=True, fill='both', padx=10, pady=10)
        ####
        param_frame_l = ttk.Frame(param_frame)
        param_frame_l.pack(expand=True, fill='both', padx=10, pady=10, side='left')
        #
        ttk.Separator(param_frame, orient='vertical').pack(side='left', fill='y', expand=True)
        #
        param_frame_r = ttk.Frame(param_frame, )
        param_frame_r.pack(expand=True, fill='both', padx=5, pady=10, side='left')
        ###########################################
        # param_frame_l
        ## FNC
        fnc_sel_frame = ttk.Frame(param_frame_l)
        fnc_sel_frame.pack(fill='x', pady=15)
        ttk.Label(fnc_sel_frame, text='Function: ').pack(side='left', padx=5)
        opt = [self._pin_fnc_var.get()] + list(self._pin_fnc_opt.keys())
        if not opt:
            opt = ['', '']
        fnc_selector = ttk.OptionMenu(
            fnc_sel_frame,
            self._pin_fnc_var,
            *opt,
            command=self._select_pin_fnc,
        )
        fnc_selector.pack(side='left', padx=5)

        ############ Blink
        blink_t_frame = ttk.Frame(param_frame_l)
        blink_t_frame.pack(fill='x', pady=10)
        ttk.Label(blink_t_frame, text='Blink Timer s').pack(side='left', padx=5)
        self._blink_sel = ttk.Spinbox(blink_t_frame,
                                      textvariable=self._blink_var,
                                      from_=0,
                                      to=11,
                                      increment=1,
                                      width=3
                                      )
        self._blink_sel.pack(side='left', padx=5)
        self._blink_var.set('1')

        ############ Hold
        hold_t_frame = ttk.Frame(param_frame_l)
        hold_t_frame.pack(fill='x', pady=10)
        ttk.Label(hold_t_frame, text='Hold Timer s').pack(side='left', padx=5)
        # opt = ['OFF'] + list(range(0, 600))
        # self._hold_sel = tk.OptionMenu(hold_t_frame, self._hold_var, *opt)
        self._hold_sel = ttk.Spinbox(hold_t_frame,
                                     from_=0,
                                     to=7200,
                                     increment=10,
                                     width=5,
                                     textvariable=self._hold_var,
                                     # command=self._set_max_frame,
                                     state='normal')

        self._hold_sel.pack(side='left', padx=5)

        self._hold_off_sel = ttk.Checkbutton(hold_t_frame, text='On/Off', variable=self._hold_off_var)
        self._hold_off_sel.pack(side='left', padx=15)

        ############ POL
        pol_t_frame = ttk.Frame(param_frame_l)
        pol_t_frame.pack(fill='x', pady=10)
        ttk.Label(pol_t_frame, text='Polarity').pack(side='left', padx=5)

        opt = list(self._pol_opt.keys())
        self._pol_var.set('normal')
        opt = [self._pin_fnc_var.get()] + opt
        self._pol_sel = ttk.OptionMenu(pol_t_frame, self._pol_var, *opt)
        self._pol_sel.pack(side='left', padx=5)
        ###########################################
        # Custom CLI CMD's
        #cli_cmd_f = ttk.Frame(param_frame_l)
        #cli_cmd_f.pack(fill='x', pady=10)

        ###########################################
        # param_frame_r
        lable_frame_1 = ttk.Frame(param_frame_r)
        lable_frame_2 = ttk.Frame(param_frame_r)
        lable_frame_3 = ttk.Frame(param_frame_r)
        lable_frame_4 = ttk.Frame(param_frame_r)
        lable_frame_1.pack(fill='x')
        lable_frame_2.pack(fill='x')
        lable_frame_3.pack(fill='x')
        lable_frame_4.pack(fill='x')

        ttk.Label(lable_frame_1, textvariable=self._init_lable_var).pack(pady=5, fill='x', side='left')
        ttk.Label(lable_frame_2, textvariable=self._dir_lable_var).pack(pady=5, fill='x', side='left')
        ttk.Label(lable_frame_3, textvariable=self._val_lable_var).pack(pady=5, fill='x', side='left')
        ttk.Label(lable_frame_4, textvariable=self._pol_lable_var).pack(pady=5, fill='x', side='left')

        ###########################################
        # BTN
        btn_frame = ttk.Frame(main_f, height=50)
        btn_frame.pack(expand=False, fill='x', padx=10, pady=10)
        ok_btn = ttk.Button(btn_frame, text=' OK ', command=self._save_btn)
        ok_btn.pack(side='left')

        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        abort_btn.pack(side='right', anchor='e')

    ######################################################
    def setup_pin_btn(self):
        try:
            pin_id = int(self._pin_id_var.get())
        except ValueError:
            return
        if not pin_id:
            return
        pin_name = f"pin_{pin_id}"
        if pin_name in self._gpio_cfg:

            self._pin_cfg = pin_name, dict(self._gpio_cfg[pin_name])
            self._update_lable_fm_cfg(self._pin_cfg[1])
            return
        # the core checks the pin (hardware thread), the answer comes later; then ask and set it up
        if not core_link.query_then(self._root_win, 'gpio.check_pin',
                                    lambda ok, error, warnings: self._checked(pin_id, ok, error, warnings),
                                    pin=pin_id):
            logger.warning(f"GPIO pin setup: pin {pin_id} not checked, no connection to the core")
        """
        pin_fnc = self._pin_fnc_var.get()
        if pin_fnc not in self._pin_fnc_opt.keys():
            return
        pin_cfg = getNew_gpio_pin_cfg(pin_id)
        setup_fnc = self._pin_fnc_opt[pin_fnc]
        ret = setup_fnc(pin_id=pin_id)
        """

    def _checked(self, pin_id: int, ok: bool, error: str, warnings):
        """ the core's gpio.check_pin answered: set the pin up (after a yes when something speaks against it) """
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return                          # window closed meanwhile
        if not ok:
            logger.warning(f"GPIO pin setup: pin {pin_id} not checked: {error}")
            return
        warnings = [tuple(w) for w in warnings or ()]
        if not self._confirm_pin(pin_id, warnings):
            return
        self._pin_cfg = getNew_gpio_pin_cfg(pin_id)
        if taken_despite(warnings):         # R72: never switched from remote (SECURITY>DIREWOLF-8 MUSS 1)
            self._pin_cfg[1]['taken_despite'] = taken_despite(warnings)
        self._setup_pin(self._pin_cfg[1])

    def _confirm_pin(self, pin_id: int, warnings) -> bool:
        """ A new pin on a bus (I²C/SPI/UART/HAT EEPROM), with an ALT function or held by
        another user is only taken after a yes (DEV-Automation pin check). """
        if not warnings:
            return True
        if refused(warnings):           # P99 B: the GPIO DCD input of a port - no, not 'take it anyway?'
            messagebox.showerror(self._getTabStr('gpio_pinwarn_title'), warning_text(pin_id, warnings, self._getTabStr),
                                 parent=self)
            return False
        return bool(messagebox.askyesno(self._getTabStr('gpio_pinwarn_title'),
                                        warning_text(pin_id, warnings, self._getTabStr),
                                        icon='warning', default='no', parent=self))

    def _setup_pin(self, pin_cfg: dict):
        """ the core sets the pin up (hardware thread); the labels follow its answer """
        if not pin_cfg:
            self._reset_pin_lable()
            return
        if not core_link.call_then(self._root_win, 'gpio.init_pin',
                                   lambda ok, error: self._pin_set_up(pin_cfg, ok, error),
                                   pin_conf={k: v for k, v in pin_cfg.items() if k != 'taken_despite'}):
            self._reset_pin_lable()

    def _pin_set_up(self, pin_cfg: dict, ok: bool, error: str):
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return                          # window closed meanwhile
        if not ok:
            logger.warning(f"GPIO pin setup: {error}")
            self._reset_pin_lable()
            return
        self._update_lable_fm_cfg(pin_cfg)

    def _del_pin(self):
        pin_name, pin_cfg = self._pin_cfg
        gpio_cfg: dict = dict(mirror_of(self).get_gpio_cfg())       # changed below: the mirror's copy is shared
        if pin_name in gpio_cfg:
            del gpio_cfg[pin_name]
            root = getattr(self, '_root_win', None)
            with cfg_tx(self) as tx:
                tx.set_gpio_cfg(gpio_cfg)
                if root is not None:
                    tx.on_done(lambda _failed: root.update_gpio_tree())    # reads the stored pins
            self.destroy_win()

    #################################################################
    def _switch_pin_id(self):
        self._is_pin_init = False

        # self._setup_pin_btn()

    #################################################################
    def _select_pin_fnc(self, event=None):
        pin_fnc = self._pin_fnc_var.get()
        if pin_fnc not in self._pin_fnc_opt:
            return
        self._pin_fnc_opt[pin_fnc]()

    def _setup_output_pins(self):
        self._pol_sel.configure(state='normal')
        self._hold_sel.configure(state='normal')
        self._blink_sel.configure(state='normal')

    def _update_lable_fm_cfg(self, pin_cfg: dict):
        if not pin_cfg:
            self._reset_pin_lable()
            return
        pin_id = pin_cfg.get('pin', 0)
        pin_val = core_link.query(self._root_win, 'gpio.pin_val', pin=int(pin_id or 0)) if pin_id else None
        pin_pol = pin_cfg.get('polarity_high', 1)
        pin_dir = pin_cfg.get('pin_dir_in', '')
        blink = pin_cfg.get('blink', 1)
        hold = pin_cfg.get('hold_timer', 1)
        pin_fnc_name = pin_cfg.get('task_name', '')
        if pin_val is None:
            self._reset_pin_lable()
            return
        self._pin_fnc_var.set(value=pin_fnc_name)
        if pin_pol:
            self._pol_var.set('normal')
        else:
            self._pol_var.set('inverted')
        self._blink_var.set(str(blink))
        if hold is None:
            self._hold_off_var.set(False)
            self._hold_var.set(0)
        else:
            self._hold_off_var.set(True)
            self._hold_var.set(hold)
        self._init_lable_var.set(value='Init OK')
        self._is_pin_init = True
        self._dir_lable_var.set(value=f'Direction Input: {pin_dir}')
        self._val_lable_var.set(value=f'Value: {pin_val}')
        pol_str = 'n.a.'
        for opt_str, val in self._pol_opt.items():
            if val == bool(pin_pol):
                pol_str = val
                break
        self._pol_lable_var.set(value=f'Polarity: {pol_str}')

    ######################################################
    def _reset_pin_lable(self):
        self._init_lable_var.set(value='! Not initialised !')
        self._dir_lable_var.set(value='Direction Input: n.a')
        self._val_lable_var.set(value='Value: n.a')
        self._pol_lable_var.set(value='Polarity: n.a')
        self._pin_fnc_var.set(value='')

    ######################################################
    def _save_cfg(self):
        if not self._is_pin_init:
            return False
        try:
            # pin_id = int(self._pin_id_var.get())
            blink_timer = int(self._blink_var.get())
            pin_fnc     = self._pin_fnc_var.get()
        except ValueError:
            return False
        hold_timer = self._hold_var.get()
        hold_off   = self._hold_off_var.get()
        if not hold_off:
            hold_timer = None
        else:
            try:
                hold_timer = int(hold_timer)
            except ValueError:
                return False
        if not pin_fnc:
            messagebox.showerror(
                self._getTabStr('gpio_fnc_setting_error_1'),
                self._getTabStr('gpio_fnc_setting_error_2'),
                parent=self
            )
            return False        # was missing: the pin was saved with task_name='' and the window closed

        pol_high = dict(
            normal=1,
            inverted=0
        ).get(self._pol_var.get(), 1)
        pin_name, pin_cfg = self._pin_cfg
        if pin_fnc in self._output_task_names:
            pin_cfg['pin_dir_in'] = False
        else:
            pin_cfg['pin_dir_in'] = True
        pin_cfg['value'] = False
        pin_cfg['task_name'] = pin_fnc
        pin_cfg['blink'] = blink_timer
        pin_cfg['hold_timer'] = hold_timer
        pin_cfg['polarity_high'] = int(pol_high)
        gpio_cfg: dict = dict(mirror_of(self).get_gpio_cfg())       # changed below: the mirror's copy is shared
        gpio_cfg[pin_name] = dict(pin_cfg)
        root = getattr(self, '_root_win', None)
        with cfg_tx(self) as tx:
            tx.set_gpio_cfg(gpio_cfg)
            if root is not None:
                tx.on_done(lambda _failed: root.update_gpio_tree())    # reads the stored pins
        return True

    ######################################################
    def _save_btn(self):
        if not self._save_cfg():
            return
        self.destroy_win()          # the tree is redrawn once the core took the pins (_save_cfg)

    def _abort_btn(self):
        self.destroy_win()

    def destroy_win(self):
        self._root_win.pin_setup_win = None
        self.destroy()

