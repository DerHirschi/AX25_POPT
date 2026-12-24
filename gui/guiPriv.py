import tkinter as tk
from tkinter import ttk

from cfg.constant import COLOR_MAP
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.guiToplevelBase import PoPTToplevel
from gui.guiMain.ui_access import core_call, core_query


class PrivilegWin(PoPTToplevel):
    def __init__(self, root):
        # settings slot 'priv_win' (open_settings_window): registers through settings_win
        super().__init__(root, title=get_strTab('priv', POPT_CFG.get_guiCFG_language()), size=(840, 350),
                         offset=(0, 0), resizable=(False, False))
        self._root_cl = root
        root.toplevel_manager.settings_win = self
        ###################################
        self._get_colorMap = lambda: COLOR_MAP.get(self._root_cl.style_name, ('black', '#d9d9d9'))
        ###################################
        # self.attributes("-topmost", True)
        ##########################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ##########################
        # OK, Save, Cancel
        ok_bt = ttk.Button(main_f,
                          text="Login",
                          # font=("TkFixedFont", 15),
                          # bg="green",
                          #height=1,
                          width=6,
                          command=self.ok_btn_cmd)


        cancel_bt = ttk.Button(main_f,
                              text=self._getTabStr('cancel'),
                              # font=("TkFixedFont", 15),
                              # bg="green",
                              #height=1,
                              width=8,
                              command=self.destroy_win)
        ok_bt.place(x=20, y=self.win_height - 50)
        cancel_bt.place(x=self.win_width - 120, y=self.win_height - 50)

        ##############################################
        #
        _x = 20
        _y = 20
        ttk.Label(main_f, text=self._getTabStr('syspassword')).place(x=_x, y=_y)
        # self.sys_password_var = tk.StringVar(self)
        fg, bg = self._get_colorMap()
        self.sys_password_ent = tk.Text(main_f,
                                        height=5,
                                        width=80,
                                        fg=fg,
                                        bg=bg,
                              #relief="flat",  # Flache Optik für ttk-ähnliches Aussehen
                              highlightthickness=0,

                                        )
        x = 15
        y = 60
        self.sys_password_ent.place(x=x, y=y)
        # Fake-Attempts inclusive real attempt
        x = 20
        y = 200
        ttk.Label(main_f, text=self._getTabStr('trys')).place(x=x, y=y)
        self.fake_attempts_var = tk.StringVar(self)
        self.fake_attempts_var.set('5')
        # max_pac_opt = list(range(8))
        self.fake_attempts_ent = ttk.Spinbox(main_f,
                                            textvariable=self.fake_attempts_var,
                                            from_=1,
                                            to=10,
                                            increment=1,
                                            width=3
                                            )
        self.fake_attempts_ent.place(x=x + 140, y=y - 2)
        # Fill Chars
        x = 300
        y = 200
        ttk.Label(main_f, text=self._getTabStr('fillchars')).place(x=x, y=y)
        self.fill_char_var = tk.StringVar(self)
        self.fill_char_var.set('80')
        # max_pac_opt = list(range(8))
        self.fill_chars_ent = ttk.Spinbox(main_f,
                                         textvariable=self.fill_char_var,
                                         from_=0,
                                         to=120,
                                         increment=10,
                                         width=4
                                         )
        self.fill_chars_ent.place(x=x + 140, y=y - 2)
        # Login CMD
        _x = 20
        _y = 240
        ttk.Label(main_f, text=self._getTabStr('login_cmd')).place(x=_x, y=_y)
        self.login_cmd_var = tk.StringVar(self)
        self.login_cmd_var.set('SYS')
        ttk.Entry(main_f, textvariable=self.login_cmd_var, width=20).place(x=_x + 170, y=_y)

        ################################################################
        ################################################################
        ###############
        # VARS
        # S2: query chan_priv - the Priv data of the station on this channel (None: no connection / entry)
        self._ch_id = int(getattr(self._root_cl, 'channel_index', 0) or 0)
        self.db_ent = core_query(self._root_cl, 'chan_priv', ch_id=self._ch_id) if self._ch_id else None
        if not self.db_ent:
            ok_bt.configure(state='disabled')
        else:
            self.sys_password_ent.delete(0.0, tk.END)
            self.sys_password_ent.insert(tk.INSERT, str(self.db_ent['sys_pw']))
            self.fake_attempts_var.set(str(self.db_ent['attempts']))
            self.fill_char_var.set(str(self.db_ent['fill']))
            self.login_cmd_var.set(str(self.db_ent['login_cmd']))   # was always 'SYS': a stored one got lost

    def ok_btn_cmd(self):
        # S2: command chan.priv_login - stores the data in the UserDB entry, with a password the login starts
        if self.db_ent:
            try:
                attempts, fill = int(self.fake_attempts_var.get()), int(self.fill_char_var.get())
            except ValueError:
                return                  # not a number: the window stays open
            core_call(self._root_cl, 'chan.priv_login', ch_id=self._ch_id,
                      sys_pw=self.sys_password_ent.get(0.0, tk.END)[:-1], attempts=attempts, fill=fill,
                      login_cmd=str(self.login_cmd_var.get()))
        self.destroy_win()

    def destroy_win(self):
        self.destroy()
        self._root_cl.toplevel_manager.settings_win = None

    def tasker(self):
        return False

