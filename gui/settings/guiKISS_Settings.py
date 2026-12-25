import re
import tkinter as tk
from tkinter import ttk
from tkinter.messagebox import showerror

from ax25.ax25_l2.ax25Kiss import SMACK_MODES
from ax25.ax25_l2.ax25dec_enc import bytearray2hexstr
from ax25.ax25_ports.multi_ch_const import used_channels     # R60: without the port classes
from ax25.ax25_ports.port_limits import PORT_LIMITS, KISS_DEFAULTS as KD

KISS_UNIT_10MS = '×10ms'      # TXD/SLOT/TAIL go to the TNC in 10 ms steps (KISS spec)
from cfg.bundled import bundled
from cfg.constant import TNC_KISS_CMD, TNC_KISS_CMD_END, TNC_KISS_START_CMD, TNC_KISS_END_CMD
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.gui_classes.guiCL_tooltip import Tooltip
from gui.settings.cfg_write import mirror_of
from gui.settings.port_settings.model import SIXPACK_TYPE


class GuiKissSettings(tk.Toplevel):
    def __init__(self, master_toplevel, port_set_tab_root):
        super().__init__(master_toplevel)
        self._port_sett_root = port_set_tab_root
        self.port_setting    = port_set_tab_root.port_setting
        # ================================
        # P1b: the config source of the port tab (remote: the other station's snapshot), else POPT_CFG
        self._src               = getattr(port_set_tab_root, '_src', None)
        self._getTabStr         = lambda str_k: get_strTab(str_k, self._language())
        win_width  = 840
        win_height = 620
        self.style      = master_toplevel.style
        self.style_name = master_toplevel.style_name
        self.title(f"KISS {self._getTabStr('settings')}")
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{master_toplevel.winfo_x()}+"
                      f"{master_toplevel.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.resizable(True, True)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        # ================================
        self._is_multiport_master  = lambda : self._port_sett_root.is_multiport_master()
        # U7-1: a 6PACK port uses TXD, persistence, slot and full duplex only (DEV-AX25 AX25>GUI-2-4)
        type_var = getattr(port_set_tab_root, '_type_var', None)
        self._sixpack = bool(type_var is not None and type_var.get() == SIXPACK_TYPE)
        self._get_multiport_master = lambda : self._port_sett_root.get_multiport_master()

        # ================================
        # GUI Vars

        setting = self.port_setting
        self._kiss_txd_var      = tk.StringVar(self, value=str(setting.get('parm_kiss_TXD', KD['parm_kiss_TXD'])))
        self._kiss_pers_var     = tk.StringVar(self, value=str(setting.get('parm_kiss_Pers', KD['parm_kiss_Pers'])))
        self._kiss_slot_var     = tk.StringVar(self, value=str(setting.get('parm_kiss_Slot', KD['parm_kiss_Slot'])))
        self._kiss_tail_var     = tk.StringVar(self, value=str(setting.get('parm_kiss_Tail', KD['parm_kiss_Tail'])))
        self._kiss_smack_var    = tk.StringVar(self, value=str(self.port_setting.get('parm_kiss_smack', 'auto')))
        self._kiss_fduplex_var  = tk.IntVar(   self, value=int(self.port_setting.get('parm_kiss_F_Duplex', 0)))

        self._kiss_ch_var       = tk.StringVar(self, value=str(self.port_setting.get('parm_kiss_channel', 0)))
        self._kiss_multi_ch_var = tk.BooleanVar(self, value=bool(self.port_setting.get('parm_kiss_multi_ch', False)))

        self._kiss_send_kiss_init_var  = tk.BooleanVar(self, value=bool(self.port_setting.get('parm_kiss_send_init', False)))
        self._kiss_send_kiss_close_var = tk.BooleanVar(self, value=bool(self.port_setting.get('parm_kiss_send_close', False)))
        self._kiss_send_kiss_param_var = tk.BooleanVar(self, value=bool(self.port_setting.get('parm_set_kiss_param', True)))
        tnc_emu = all((
            not self.port_setting.get('parm_kiss_send_init',  False),
            not self.port_setting.get('parm_kiss_send_close', False),
            not self.port_setting.get('parm_set_kiss_param',  False),
        ))
        self._kiss_tnc_emu_var         = tk.BooleanVar(self, value=tnc_emu)
        # ================================
        # VARS
        self._kiss_param_Gui_items = []
        # ================================
        main_f = ttk.Frame(self)
        main_f.pack(fill='both', expand=True)
        # ================================
        upper_opt_f   = ttk.Frame(main_f)
        #upper_f       = ttk.Frame(main_f)
        tnc_cmd_f     = ttk.Frame(main_f)
        btn_f         = ttk.Frame(main_f)
        upper_opt_f.pack(fill='x')
        #upper_f.pack(fill='x', pady=5)
        tnc_cmd_f.pack(fill='both', expand=True, pady=5)
        btn_f.pack(fill='x', padx=5, pady=5)
        # ================================
        # ================================
        init_opt_f  = ttk.LabelFrame(upper_opt_f, text="TNC/KISS Init")
        param_opt_f = ttk.Frame(upper_opt_f)
        init_opt_f.pack(side='left', padx=5, pady=5)
        param_opt_f.pack(side='left', padx=5, anchor='nw')
        # ================================
        self._kiss_init_chk = ttk.Checkbutton(init_opt_f,
                        text="Send KISS Init to TNC",
                        variable=self._kiss_send_kiss_init_var,
                        command=lambda : self._set_kiss_param_ent())
        self._kiss_end_chk = ttk.Checkbutton(init_opt_f,
                        text="Send KISS Close to TNC",
                        variable=self._kiss_send_kiss_close_var,
                        command=lambda : self._set_kiss_param_ent())
        self._kiss_param_chk = ttk.Checkbutton(init_opt_f,
                        text="Set KISS Parameter on TNC Init",
                        variable=self._kiss_send_kiss_param_var,
                        command=lambda : self._set_kiss_param_ent())
        self._kiss_emu_chk = ttk.Checkbutton(init_opt_f,
                        text="Pseudo TNC Emulation (TFPCX/AMIGA-TNC)",
                        variable=self._kiss_tnc_emu_var,
                        command=lambda : self._set_kiss_param_ent())
        self._kiss_init_chk.pack( padx=5, pady=5, fill='x')
        self._kiss_end_chk.pack(  padx=5, pady=5, fill='x')
        self._kiss_param_chk.pack(padx=5, pady=5, fill='x')
        self._kiss_emu_chk.pack(  padx=5, pady=5, fill='x')
        # ================================
        # ================================
        kiss_param_f  = ttk.LabelFrame(param_opt_f, text="KISS Parameter")
        kiss_param_f.pack(padx=5, pady=5)
        # ================================
        # kiss_param_f
        txd_f = ttk.Frame(kiss_param_f)
        txd_f.pack(side='left', padx=10, pady=5)
        ttk.Label(txd_f, text='TXD:').pack(side='left')
        txd_ent = ttk.Entry(txd_f, width=3, textvariable=self._kiss_txd_var)
        txd_ent.pack(side='left')
        self._kiss_param_Gui_items.append(txd_ent)
        ttk.Label(txd_f, text=KISS_UNIT_10MS).pack(side='left')     # R41-3: the value is in 10 ms

        # KISS PERS
        pers_f = ttk.Frame(kiss_param_f)
        pers_f.pack(side='left', padx=10, pady=5)
        ttk.Label(pers_f, text='PERS:').pack(side='left')
        pers_ent = ttk.Entry(pers_f, width=3, textvariable=self._kiss_pers_var)
        pers_ent.pack(side='left')
        self._kiss_param_Gui_items.append(pers_ent)

        # KISS Slot
        slot_f = ttk.Frame(kiss_param_f)
        slot_f.pack(side='left', padx=10, pady=5)
        ttk.Label(slot_f, text='SLOT:').pack(side='left')
        slot_ent = ttk.Entry(slot_f, width=3, textvariable=self._kiss_slot_var)
        slot_ent.pack(side='left')
        self._kiss_param_Gui_items.append(slot_ent)
        ttk.Label(slot_f, text=KISS_UNIT_10MS).pack(side='left')     # R41-3: the value is in 10 ms


        # KISS TAIL
        tail_f = ttk.Frame(kiss_param_f)
        tail_f.pack(side='left', padx=10, pady=5)
        ttk.Label(tail_f, text='TAIL:').pack(side='left')
        tail_ent = self._tail_ent = ttk.Entry(tail_f, width=3, textvariable=self._kiss_tail_var)
        tail_ent.pack(side='left')
        self._kiss_param_Gui_items.append(tail_ent)
        ttk.Label(tail_f, text=KISS_UNIT_10MS).pack(side='left')     # R41-3: the value is in 10 ms

        # Full Duplex
        duplex_f = ttk.Frame(kiss_param_f)
        duplex_f.pack(side='left', padx=10, pady=5)
        duplex_ent = ttk.Checkbutton(duplex_f, text="Full-Duplex", variable=self._kiss_fduplex_var)
        duplex_ent.pack(side='left')
        self._kiss_param_Gui_items.append(duplex_ent)

        # ================================
        # KISS CH frame
        kiss_ch_f = ttk.LabelFrame(param_opt_f, text="KISS/TNC Channel")
        kiss_ch_f.pack(side='left', padx=5)
        # ================================
        channel_f = ttk.Frame(kiss_ch_f)
        channel_f.pack(side='left', padx=10, pady=5)
        ttk.Label(channel_f, text='TNC-Channel:').pack(side='left')
        # L10 (gap audit r42 part 2): channels the master or another slave of the same master has are not offered
        taken = self._taken_channels()
        ch_val = [str(x) for x in range(8) if x not in taken] or ['0']
        if self._kiss_ch_var.get() not in ch_val:
            self._kiss_ch_var.set(ch_val[0])

        self._channel_box = ttk.Spinbox(
            channel_f,
            values=ch_val,
            increment=1,
            width=2,
            textvariable=self._kiss_ch_var,
            #state='disabled'
        )
        self._channel_box.pack(side='left')
        # ================================
        multi_ch_f = ttk.Frame(kiss_ch_f)
        multi_ch_f.pack(side='left', padx=10, pady=5)
        multi_port_ent = ttk.Checkbutton(multi_ch_f,
                        text="Multi Port TNC",
                        variable=self._kiss_multi_ch_var,
                        #state='disabled'
                        )
        multi_port_ent.pack()
        self._multi_port_ent = multi_port_ent
        if self._sixpack:
            multi_port_ent.configure(state="disabled")      # one TNC, channel 0 (no multiport ring for 6PACK)
        elif not self._is_multiport_master():
            multi_port_ent.configure(state="disabled")
            self._kiss_multi_ch_var.set(True)
        # SMACK (G3): auto = TNC starts it (as before), on = PoPT starts it, off = never with CRC
        smack_f = ttk.Frame(kiss_ch_f)
        smack_f.pack(side='left', padx=10, pady=5)
        ttk.Label(smack_f, text='SMACK:').pack(side='left')
        smack_box = ttk.Combobox(smack_f, values=SMACK_MODES, width=5, state='readonly',
                                 textvariable=self._kiss_smack_var)
        smack_box.pack(side='left')
        self._smack_box = smack_box
        Tooltip(smack_box, self._getTabStr('t2e_kiss_smack_tip'))       # R34

        # ================================
        # ================================
        # tnc_cmd_f
        start_cmd_f = ttk.LabelFrame(tnc_cmd_f, text="TNC/KISS Init")
        end_cmd_f   = ttk.LabelFrame(tnc_cmd_f, text="TNC/KISS End")
        start_cmd_f.pack(side='left', fill='both', expand=True, padx=5, pady=5)
        end_cmd_f.pack(  side='left', fill='both', expand=True, padx=5, pady=5)
        start_cmd = self.port_setting.get('parm_kiss_init_cmd', [(TNC_KISS_CMD, True)])
        if type(start_cmd) is not list:
            cr = b'\r' in start_cmd
            if cr:
                cmd = start_cmd[:-1]
            else:
                cmd = start_cmd
            start_cmd = [(cmd, cr)]

        self._start_cmd_vars = self._init_kiss_cmd_frame(start_cmd_f, start_cmd)

        end_cmd = self.port_setting.get('parm_kiss_end_cmd', [(TNC_KISS_CMD_END, False)])
        if type(end_cmd) is not list:
            cr = b'\r' in end_cmd
            if cr:
                cmd = end_cmd[:-1]
            else:
                cmd = end_cmd
            end_cmd = [(cmd, cr)]
        self._end_cmd_vars   = self._init_kiss_cmd_frame(end_cmd_f, end_cmd)

        # ================================
        # ================================
        # btn
        ok_btn = ttk.Button(btn_f, text=' OK ', command=lambda : self._ok_btn_click())
        ok_btn.pack(side='left')

        abort_btn = ttk.Button(btn_f, text=self._getTabStr('cancel'), command=lambda : self.destroy_win())
        abort_btn.pack(side='right', anchor='e')

        # ================================
        self._set_kiss_param_ent()

    # ================================

    def _language(self) -> int:
        src = self._src
        return src.language() if src is not None else POPT_CFG.get_guiCFG_language()

    def _master_cfg(self, port_id) -> dict:
        src = self._src
        return src.port_cfg(port_id) if src is not None else mirror_of(self).get_port_CFG_fm_id(port_id)

    def _taken_channels(self) -> dict:
        """ L10: TNC channel -> port id of the multi channel TNC this port belongs to (master and its slaves),
            this port left out """
        own_id = self.port_setting.get('parm_PortNr', -1)
        master_id = own_id if self._is_multiport_master() else self._get_multiport_master()
        src = self._src
        cfgs = src.port_cfgs() if src is not None else mirror_of(self).get_port_CFGs()
        return used_channels(cfgs, master_id, exclude_port=own_id)
    def _init_kiss_cmd_frame(self, parent_f: ttk.LabelFrame, cmd_lines: list):
        entry_vars = []

        for i in range(8):
            hex_ent_t = False
            try:
                val, cr = cmd_lines[i]
                try:
                    val = val.decode('ASCII')
                except UnicodeDecodeError:
                    val = bytearray2hexstr(val)
                    hex_ent_t = True
            except IndexError:
                val = ''
                cr  = False
            hex_var = tk.BooleanVar(self, value=hex_ent_t)
            cr_var  = tk.BooleanVar(self, value=cr)
            gui_var = tk.StringVar( self, value=val)

            frame = ttk.Frame(parent_f)
            frame.pack(fill='x', padx=5, pady=5)

            values = TNC_KISS_START_CMD + TNC_KISS_END_CMD
            new_val = []
            for el in values:
                el = el.replace(b'\r', b'')
                try:
                    new_val.append(el.decode('ASCII'))
                except UnicodeDecodeError:
                    new_val.append(bytearray2hexstr(el))


            gui_ent = ttk.Combobox(
                frame,
                textvariable=gui_var,
                values=new_val,
                width=30,
            )
            gui_ent.pack(side='left', fill='x', padx=5, pady=5)
            gui_ent.bind(
                "<<ComboboxSelected>>",
                lambda e, gv=gui_var, hv=hex_var: self._on_combobox_select(gv, hv)
            )
            hex_ent = ttk.Checkbutton(frame,
                                      text='HEX ',
                                      variable=hex_var,
                                      command=lambda gv=gui_var, hv=hex_var: self._change_hex_view(gv, hv)
                                      )
            hex_ent.pack(side='left', padx=5, pady=5)
            cr_ent = ttk.Checkbutton(frame,
                                      text='CR ',
                                      variable=cr_var,
                                      #command=lambda gv=gui_var, hv=hex_var: self._change_hex_view(gv, hv)
                                      )
            cr_ent.pack(side='left', padx=5, pady=5)

            entry_vars.append((gui_var, hex_var, cr_var, gui_ent, hex_ent))

        return entry_vars

    # ================================
    # ChkBtn
    def _set_kiss_param_ent(self):
        if self._sixpack:
            self._set_sixpack_ent()
            return
        if not self._is_multiport_master():
            """ Multiport TNC Slave """
            #self._kiss_send_kiss_param_var.set(False)
            self._kiss_send_kiss_init_var.set(False)
            self._kiss_send_kiss_close_var.set(False)
            self._kiss_tnc_emu_var.set(False)
            #self._kiss_param_chk.configure(state='disabled')
            self._kiss_init_chk.configure(state='disabled')
            self._kiss_end_chk.configure(state='disabled')
            self._kiss_emu_chk.configure(state='disabled')
            for el in self._start_cmd_vars:
                el[3].configure(state='disabled')
            for el in self._end_cmd_vars:
                el[3].configure(state='disabled')



        if self._kiss_tnc_emu_var.get() and self._is_multiport_master():
            """ TNC EMU """
            self._kiss_send_kiss_param_var.set(False)
            self._kiss_send_kiss_init_var.set(False)
            self._kiss_send_kiss_close_var.set(False)
            for el in self._kiss_param_Gui_items:
                el.configure(state='disabled')
            for el in self._start_cmd_vars:
                el[3].configure(state='disabled')
            for el in self._end_cmd_vars:
                el[3].configure(state='disabled')
            return

        if self._kiss_send_kiss_param_var.get():
            """ KISS Param"""
            for el in self._kiss_param_Gui_items:
                el.configure(state='normal')
        else:
            for el in self._kiss_param_Gui_items:
                el.configure(state='disabled')

        if self._kiss_send_kiss_init_var.get():
            """ KISS INIT """
            for el in self._start_cmd_vars:
                el[3].configure(state='normal')
        else:
            for el in self._start_cmd_vars:
                el[3].configure(state='disabled')

        if self._kiss_send_kiss_close_var.get():
            """ KISS END """
            for el in self._end_cmd_vars:
                el[3].configure(state='normal')
        else:
            for el in self._end_cmd_vars:
                el[3].configure(state='disabled')


    def _set_sixpack_ent(self):
        """ U7-1: 6PACK sends no KISS init/close/strings, has no tail, SMACK or multiport channel; TXD, PERS,
        SLOT and full duplex are used always (the stored other values are kept, not changed) """
        for widget in (self._kiss_init_chk, self._kiss_end_chk, self._kiss_param_chk, self._kiss_emu_chk,
                       self._tail_ent, self._channel_box, self._multi_port_ent, self._smack_box):
            widget.configure(state='disabled')
        for el in self._kiss_param_Gui_items:
            if el is not self._tail_ent:
                el.configure(state='normal')
        for el in self._start_cmd_vars + self._end_cmd_vars:
            el[3].configure(state='disabled')

    # ================================
    # Set Hex
    @staticmethod
    def _change_hex_view(gui_var: tk.StringVar, hex_var: tk.BooleanVar):
        val = gui_var.get()

        if hex_var.get():
            # ASCII -> HEX
            try:
                b = val.encode('ASCII')
                hex_str = bytearray2hexstr(b)
                gui_var.set(hex_str)
            except UnicodeEncodeError:
                logger.warning("ASCII encoding failed")
        else:
            # HEX -> ASCII
            try:
                # HEX String bereinigen (optional)
                val_clean = val.replace(" ", "")
                b = bytearray.fromhex(val_clean)

                try:
                    ascii_str = b.decode('ASCII')
                    gui_var.set(ascii_str)
                except UnicodeDecodeError:
                    logger.warning("Not ASCII representable")
                    # Optional: wieder zurück auf HEX setzen
                    hex_var.set(True)

            except ValueError:
                logger.warning("Invalid HEX string")
                hex_var.set(True)

    @staticmethod
    def _is_hex_string(val: str):
        val = val.replace(" ", "")
        return bool(re.fullmatch(r"[0-9A-Fa-f]*", val)) and len(val) % 2 == 0

    def _on_combobox_select(self, gui_var: tk.StringVar, hex_var: tk.BooleanVar):
        val = gui_var.get()
        if self._is_hex_string(val):
            hex_var.set(True)
        else:
            hex_var.set(False)

    def _kiss_param_value(self, key: str, var: tk.StringVar) -> int:
        low, high = PORT_LIMITS[key]
        try:
            value = min(high, max(low, int(str(var.get()).strip())))
        except ValueError:
            value = self.port_setting.get(key, low)
            logger.warning(f"KISS settings: {key}={var.get()!r} is not a number, keeping {value}")
        var.set(str(value))
        return value

    # ================================
    def _ok_btn_click(self):
        self.port_setting['parm_kiss_send_init']  = bool(self._kiss_send_kiss_init_var.get())
        self.port_setting['parm_kiss_send_close'] = bool(self._kiss_send_kiss_close_var.get())
        self.port_setting['parm_set_kiss_param']  = bool(self._kiss_send_kiss_param_var.get())

        channel = int(self._kiss_ch_var.get())
        taken = self._taken_channels() if self._kiss_multi_ch_var.get() else {}
        if channel in taken:
            # L10: two ports on one channel of a multi channel TNC - the slave would never get a frame
            showerror(title='KISS', message=self._getTabStr('t2e_multich_ch_taken').format(channel, taken[channel]),
                      parent=self)
            return
        self.port_setting['parm_kiss_multi_ch']   = bool(self._kiss_multi_ch_var.get())
        self.port_setting['parm_kiss_channel']    = channel

        self.port_setting['parm_kiss_F_Duplex']   = int( self._kiss_fduplex_var.get())
        smack = self._kiss_smack_var.get()
        self.port_setting['parm_kiss_smack']      = smack if smack in SMACK_MODES else 'auto'
        # G3: one byte each (PORT_LIMITS); out of range is clamped, not a number keeps the old value
        for key, var in (('parm_kiss_TXD',  self._kiss_txd_var),
                         ('parm_kiss_Pers', self._kiss_pers_var),
                         ('parm_kiss_Slot', self._kiss_slot_var),
                         ('parm_kiss_Tail', self._kiss_tail_var)):
            self.port_setting[key] = self._kiss_param_value(key, var)

        """ Start CMD """
        res = []
        n   = 0
        for gui_var, hex_var, cr_var, gui_ent, hex_ent in self._start_cmd_vars:
            cmd_line = str(gui_var.get())
            is_hex   = bool(hex_var.get())
            w_cr     = bool(cr_var.get())
            n       += 1
            if not is_hex:
                try:
                    encoded_cmd = cmd_line.encode('ASCII')
                except UnicodeEncodeError:
                    showerror("KISS Init CMD Error", f"Error in KISS Init Command line {n} !")
                    self.lift()
                    return
                res.append((encoded_cmd, w_cr))
                continue
            try:
                encoded_cmd = bytes.fromhex(cmd_line)
            except ValueError:
                showerror("KISS Init CMD Error", f"Error in KISS Init Command line {n} ! No Hex Value !")
                self.lift()
                return
            res.append((encoded_cmd, w_cr))


        self.port_setting['parm_kiss_init_cmd'] = res
        """ End CMD """
        res = []
        n = 0
        for gui_var, hex_var, cr_var, gui_ent, hex_ent in self._end_cmd_vars:
            cmd_line = str(gui_var.get())
            is_hex = bool(hex_var.get())
            w_cr = bool(cr_var.get())
            n += 1
            if not is_hex:
                try:
                    encoded_cmd = cmd_line.encode('ASCII')
                except UnicodeEncodeError:
                    showerror("KISS End CMD Error", f"Error in KISS End Command line {n} !")
                    self.lift()
                    return
                res.append((encoded_cmd, w_cr))
                continue
            try:
                encoded_cmd = bytes.fromhex(cmd_line)
            except ValueError:
                showerror("KISS End CMD Error", f"Error in KISS End Command line {n} ! No Hex Value !")
                self.lift()
                return
            res.append((encoded_cmd, w_cr))

        self.port_setting['parm_kiss_end_cmd'] = res
        """"""
        self.destroy_win()

    # ================================
    def destroy_win(self):
        self._port_sett_root.kiss_toplevel = None
        self.destroy()

