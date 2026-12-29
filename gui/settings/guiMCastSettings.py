import time
import tkinter as tk
from tkinter import ttk

from cfg.bundled import bundled
from cfg.constant import MAX_MCAST_CH
from cfg.default_config import getNew_mcast_channel_cfg
from cfg.popt_config import POPT_CFG
from gui.settings.cfg_write import cfg_tx, mirror_of
from ax25.ax25_ports.mcast.limits import WELCOME_COOLDOWN_MIN, WELCOME_COOLDOWN_MAX, clamp_cooldown, \
    WELCOME_MAX_PER_MIN, MEMBER_MAX_PPS, MEMBER_MAX_PPS_MAX
from cfg.logger_config import logger
from fnc.ax25_fnc import validate_ax25Call
from fnc.str_fnc import get_timedelta_str_fm_sec, get_strTab
from gui.guiError import PoPTModulError
from gui.settings import core_link
from gui.settings.mcast_link import McastLink

def ch_id_from_tab_text(text: str):
    """ 'CH 12' -> 12 (B10: was the first character only); None if it is no channel tab """
    try:
        return int(str(text).replace('CH', '', 1).strip())
    except ValueError:
        return None


WELCOME_MAX_PER_MIN_MAX = 1000     # = cfg/schema/mcast.py range of mcast_welcome_max_per_min
WELCOME_TEXT_MAX = 256             # = cfg/schema/mcast.WELCOME_TEXT_MAX (one UI frame)
DUP_WINDOW_MAX = 60                # s, parm_Multicast_anti_spam of the MCast port (duplicate/loop filter)
DUP_WINDOW_DEFAULT = 2


def mcast_port_cfg(mcast):
    """ (port id, port config) of the port the MCast server runs on, (None, {}) without one """
    port_id = mcast.get_mcast_port_id() if hasattr(mcast, 'get_mcast_port_id') else None
    if port_id is None:
        return None, {}
    # R58: the config mirror of the window the link belongs to (a stand-in without one: this module's POPT_CFG)
    return port_id, mirror_of(getattr(mcast, '_win', None), module_globals=globals()).get_port_CFG_fm_id(port_id) or {}
# fields without a way before the candidate (gap audit 22.12.): key -> default when missing in older configs
_LIMIT_DEFAULTS = (('mcast_welcome_max_per_min', WELCOME_MAX_PER_MIN), ('mcast_member_max_pps', MEMBER_MAX_PPS),
                   ('mcast_welcome_text', ''), ('mcast_welcome_on', True))


def mcast_cfg_changed(old: dict, new: dict) -> bool:
    """ Did the sysop change anything this tab edits? (timeouts, registration, channels and their members) """
    for key in ('mcast_member_timeout', 'mcast_member_init_timeout', 'mcast_new_user_reg', 'mcast_default_ch'):
        if old.get(key) != new.get(key):
            return True
    # missing in older configs = default
    if old.get('mcast_welcome_cooldown', WELCOME_COOLDOWN_MIN) != new.get('mcast_welcome_cooldown', WELCOME_COOLDOWN_MIN):
        return True
    for key, default in _LIMIT_DEFAULTS:
        if old.get(key, default) != new.get(key, default):
            return True
    old_ch, new_ch = old.get('mcast_ch_conf', {}), new.get('mcast_ch_conf', {})
    if set(old_ch) != set(new_ch):
        return True
    for ch_id, ch_cfg in new_ch.items():
        for key in ('ch_name', 'ch_private', 'ch_rx_feed', 'ch_members'):
            old_val, new_val = old_ch[ch_id].get(key), ch_cfg.get(key)
            if key in ('ch_private', 'ch_rx_feed'):
                # missing in older configs = off
                old_val, new_val = bool(old_val), bool(new_val)
            if old_val != new_val:
                return True
    return False


class MCastAddMember(tk.Toplevel):
    def __init__(self, root_win):
        tk.Toplevel.__init__(self, master=root_win)
        self._root_win  = root_win
        self._mcast     = root_win.get_mcast()
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        win_width  = 550
        win_height = 180
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.winfo_x()}+"
                      f"{root_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.resizable(False, False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()
        self.attributes("-topmost", True)
        self.title('Move to Channel')
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ######################################
        ##################################
        f0 = ttk.Frame(main_f)
        f0.pack()
        ttk.Label(f0, text='Call:').pack(side=tk.LEFT, pady=15)
        #
        self._call_ent_var = tk.StringVar(self)
        ent = ttk.Entry(f0, textvariable=self._call_ent_var, width=10)
        ent.pack(side=tk.LEFT, padx=5)
        ##################################
        f1 = ttk.Frame(main_f)
        f1.pack()
        ttk.Label(f1, text='Adress:').pack(side=tk.LEFT, pady=15)
        #
        self._add_ent_var = tk.StringVar(self)
        ent = ttk.Entry(f1, textvariable=self._add_ent_var, width=30)
        ent.pack(side=tk.LEFT, padx=5)
        ##
        ttk.Label(f1, text='Port:').pack(side=tk.LEFT)
        #
        self._port_ent_var = tk.StringVar(self)
        p_ent = ttk.Entry(f1, textvariable=self._port_ent_var, width=6)
        p_ent.pack(side=tk.LEFT, padx=5)

        ###########################################
        ###########################################
        # BTN
        btn_frame = ttk.Frame(main_f)
        btn_frame.pack(expand=True, fill=tk.X, padx=10, pady=5, anchor=tk.S)
        ok_btn = ttk.Button(btn_frame, text=' OK ', command=self._ok_btn)
        ok_btn.pack(side=tk.LEFT)

        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)

    def _set_member_address(self) -> bool:
        """ the core sets the fixed address and puts the member into the default channel (mcast.add_member, it
        resolves the host name); True if sent - the window closes once the core took it """
        call = self._call_ent_var.get().upper()
        if not validate_ax25Call(call):
            return False
        address = self._add_ent_var.get().strip()
        try:
            port = int(self._port_ent_var.get())
        except ValueError:
            return False
        if not address or not 0 < port < 65536:
            return False
        return bool(self._mcast.change('mcast.add_member', self._added, member_call=call, host=address, port=port))

    def _added(self, ok: bool, error: str):
        if not ok:
            logger.warning(f"MCast settings: member not added: {error}")
            return
        if hasattr(self._root_win, 'reinit_MCastGui'):
            self._root_win.reinit_MCastGui()
        self.destroy_win()

    def _ok_btn(self):
        self._set_member_address()

    def _abort_btn(self):
        self.destroy_win()

    def destroy_win(self):
        self._root_win.value_win = None
        self.destroy()


class MCastMoveMember(tk.Toplevel):
    def __init__(self, root_win, member_call: str):
        tk.Toplevel.__init__(self, master=root_win)
        self._root_win      = root_win
        self._member_call   = member_call
        self._mcast         = root_win.get_mcast()
        if not hasattr(self._mcast, 'get_mcast_cfgs'):
            raise PoPTModulError
        self._mcast_cfg: dict = self._mcast.get_mcast_cfgs()
        self._ackt_ch = self._mcast.get_member_channel(member_call)
        if self._ackt_ch is None:
            self.destroy_win()
            return
        self._getTabStr = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        win_width       = 330
        win_height      = 130
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.winfo_x()}+"
                      f"{root_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.resizable(False, False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            try:
                self.iconphoto(False, tk.PhotoImage(file=bundled('popt.png')))
            except Exception as ex:
                logger.warning(ex)
        self.lift()

        self.attributes("-topmost", True)
        self.title('Move to Channel')
        ######################################
        main_f = ttk.Frame(self)
        main_f.pack(fill=tk.BOTH, expand=True)
        ######################################
        f1 = ttk.Frame(main_f)
        f1.pack()
        ttk.Label(f1, text='Channel').pack(side=tk.LEFT, pady=30)
        #
        channels = list(self._mcast_cfg.get('mcast_ch_conf', {}).keys())
        self._ent_var = tk.StringVar(self, str(self._ackt_ch))
        channels = [str(self._ackt_ch)] + channels
        ent = ttk.OptionMenu(f1, self._ent_var, *channels)
        ent.pack(side=tk.LEFT, padx=5)
        ###########################################
        ###########################################
        # BTN
        btn_frame = ttk.Frame(main_f)
        btn_frame.pack(expand=True, fill=tk.X, padx=10, pady=5, anchor=tk.S)
        ok_btn = ttk.Button(btn_frame, text=' OK ', command=self._ok_btn)
        ok_btn.pack(side=tk.LEFT)

        abort_btn = ttk.Button(btn_frame, text=self._getTabStr('cancel'), command=self._abort_btn)
        abort_btn.pack(side=tk.RIGHT, anchor=tk.E)

    def _move_member_to_ch(self):
        channels = list(self._mcast_cfg.get('mcast_ch_conf', {}).keys())
        try:
            sel_ch = int(self._ent_var.get())
        except ValueError:
            return False
        if self._ackt_ch == sel_ch:
            return False
        if sel_ch not in channels:
            return False
        root = self._root_win
        return bool(self._mcast.change('mcast.move_member', lambda ok, _error: ok and hasattr(root, 'reinit_MCastGui')
                                       and root.reinit_MCastGui(), member_call=self._member_call, channel=sel_ch))

    def _ok_btn(self):
        self._move_member_to_ch()       # the member lists follow once the core moved it
        self.destroy_win()

    def _abort_btn(self):
        self.destroy_win()

    def destroy_win(self):
        self._root_win.value_win = None
        self.destroy()

class MCAST_channel_cfg_Tab(ttk.Frame):
    def __init__(self, root_tabctl, channel_cfg: dict, root_win):
        ttk.Frame.__init__(self, root_tabctl)
        self.pack()
        ##################
        # Vars
        self._root_win = root_win
        self._ch_cfg = channel_cfg
        self._ch_id = tk.StringVar(self, value=channel_cfg.get('ch_id', '-1'))
        self._ch_name = tk.StringVar(self, value=channel_cfg.get('ch_name', ''))
        self._ch_private = tk.BooleanVar(self, value=channel_cfg.get('ch_private', False))
        self._ch_rx_feed = tk.BooleanVar(self, value=channel_cfg.get('ch_rx_feed', False))
        self._tree_data = []
        self._member_list = {}
        self._selected_entry = ''
        ##################
        # Channel Name
        opt_frame_0 = ttk.Frame(self)
        opt_frame_0.pack(fill=tk.X, pady=5)
        ttk.Label(opt_frame_0, text='Channel-ID').pack(side=tk.LEFT, padx=5)
        ch_id = ttk.Spinbox(opt_frame_0,
                                          # text='CH-ID',
                                          textvariable=self._ch_id,
                                          from_=0,
                                          to=MAX_MCAST_CH - 1,
                                          increment=1,
                                          width=4
                                  )

        ch_id.pack(side=tk.LEFT, anchor=tk.W, padx=5)
        #########
        # Private
        ch_private_chb = ttk.Checkbutton(opt_frame_0, text='Private', variable=self._ch_private)
        ch_private_chb.pack(side=tk.RIGHT, anchor=tk.E, padx=5)
        # own station / RX echo frames sent on the MCast port are copied to this channel (question 6)
        ttk.Checkbutton(opt_frame_0, text='Own station/RX-Echo', variable=self._ch_rx_feed
                        ).pack(side=tk.RIGHT, anchor=tk.E, padx=5)
        self._private_chb = ch_private_chb
        mcast_cfg: dict = root_win.get_mcast().get_mcast_cfgs()
        self.set_default(str(self._ch_id.get()) == str(mcast_cfg.get('mcast_default_ch', 0)))
        ##################
        # Channel Name
        opt_frame_1 = ttk.Frame(self)
        opt_frame_1.pack(fill=tk.X)
        ttk.Label(opt_frame_1, text='Channel-Name').pack(side=tk.LEFT, padx=5)
        ch_name = ttk.Entry(opt_frame_1, textvariable=self._ch_name, width=10)
        ch_name.pack(side=tk.LEFT, padx=5, pady=5)
        sep = ttk.Separator(self, orient=tk.HORIZONTAL)
        sep.pack(side=tk.TOP, fill=tk.X, padx=5, pady=5, expand=False)
        ##########################################################################################
        # Member List
        opt_frame_2 = ttk.Frame(self)
        opt_frame_2.pack(fill=tk.X)
        ttk.Label(opt_frame_2, text='Channel Members').pack(pady=5)
        ##################
        # TREE
        tree_frame = ttk.Frame(opt_frame_2)
        tree_frame.pack(fill=tk.BOTH, expand=True, pady=5)
        columns = (
            'member',
            'member_axip',
            'member_last_seen',
            'member_fixed',
        )
        # 7 rows (default 10): the page fits without a scroll bar with the limit fields (gap audit 22.12.)
        self._tree = ttk.Treeview(tree_frame, columns=columns, show='headings', height=7)
        self._tree.pack(side=tk.LEFT,fill=tk.BOTH, expand=True)
        scrollbar = ttk.Scrollbar(tree_frame, orient=tk.VERTICAL, command=self._tree.yview)
        self._tree.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.LEFT, fill=tk.Y)
        ###
        self._tree.heading('member', text='Member', ) # command=lambda: self._sort_entry('last')
        self._tree.heading('member_axip', text='AXIP Address', ) # command=lambda: self._sort_entry('first')
        self._tree.heading('member_last_seen', text='Last seen', ) # command=lambda: self._sort_entry('first')
        # gap L-M2: a fixed address (sysop, SETAXIP) drops frames of the call from other IPs (question 3)
        self._tree.heading('member_fixed', text='Fixed')
        ###
        self._tree.column("member", anchor=tk.W, stretch=tk.NO, width=120)
        self._tree.column("member_axip", anchor=tk.W, stretch=tk.YES, width=440)
        self._tree.column("member_last_seen", anchor=tk.W, stretch=tk.NO, width=140)
        self._tree.column("member_fixed", anchor=tk.CENTER, stretch=tk.NO, width=60)
        ###
        self._tree.bind('<<TreeviewSelect>>', self._entry_selected)
        ##################################################################
        # Add / Del Member Btns
        opt_frame_3 = ttk.Frame(self)
        # packed before the member list, at the bottom: with little room the list shrinks, never the buttons
        # (R56 fit test with real channel data, classic theme +10 %)
        opt_frame_3.pack(fill=tk.X, side=tk.BOTTOM, before=opt_frame_2)
        add_member_btn = ttk.Button(
            opt_frame_3,
            text="Add Member",
            command=self._add_member_btn,
        )
        add_member_btn.pack(side=tk.LEFT)

        move_member_btn = ttk.Button(
            opt_frame_3,
            text="Move Member",
            command=self._move_member_btn,
        )
        move_member_btn.pack(side=tk.LEFT, padx=5)
        ttk.Button(opt_frame_3, text='Release fixed', command=self._release_fixed_btn).pack(side=tk.LEFT, padx=5)

        del_member_btn = ttk.Button(
            opt_frame_3,
            text="Del Member",
            command=self._del_member_btn,
        )
        del_member_btn.pack(side=tk.RIGHT, )
        ###################################################################
        # Init stuff
        self.update_member_tree()
        ###################################################################
        ###################################################################
        # self._init_entry_state()

    def set_default(self, is_default: bool):
        """ the default channel is never private (user decision, question 14) """
        if is_default:
            self._ch_private.set(False)
        self._private_chb.configure(state='disabled' if is_default else 'normal')

    def update_member_tree(self):
        self._init_tree_data()
        self._update_tree()

    def _init_tree_data(self):
        self._tree_data = []
        self._member_list = {}
        member_list = self._ch_cfg.get('ch_members', [])
        axip_list: dict = self._root_win.get_axip_list()
        t_o_list: dict = self._root_win.get_timeout_list()
        for member in member_list:
            member_ip = axip_list.get(member, ('', 0))
            member_t_o = get_timedelta_str_fm_sec(time.time() - t_o_list.get(member, time.time()))
            self._tree_data.append(
                (
                    f"{member}",
                    f"{member_ip[0]} - {member_ip[1]}",
                    f"{member_t_o}",
                    '✓' if self._root_win.is_fixed(member) else '',
                )
            )
            self._member_list[member] = member_ip

    def _update_tree(self):
        for i in self._tree.get_children():
            self._tree.delete(i)

        for ret_ent in self._tree_data:
            self._tree.insert('', tk.END, values=ret_ent,)
    ##########################################################
    def _entry_selected(self, event):
        for selected_item in self._tree.selection():
            item = self._tree.item(selected_item)
            call = item.get('values', [])
            if not call:
                self._selected_entry = ''
                return
            try:
                self._selected_entry = call[0]
            except IndexError:
                self._selected_entry = ''
                return


    ################################
    # BTN CMDs
    def _move_member_btn(self):
        if not self._selected_entry:
            return
        self._root_win.open_value_win(str(self._selected_entry))

    def _release_fixed_btn(self):
        if self._selected_entry:
            self._root_win.release_fixed(str(self._selected_entry))

    def _del_member_btn(self):
        if not self._selected_entry:
            return
        if not hasattr(self._root_win, 'del_member'):
            return
        self._root_win.del_member(str(self._selected_entry))

    def _add_member_btn(self):
        self._root_win.open_address_win()

    ##########################################################
    def get_cfg_fm_vars(self):
        ch_id = self._ch_id.get()
        try:
            ch_id = int(ch_id)
        except ValueError:
            return {}
        ch_cfg: dict = getNew_mcast_channel_cfg(ch_id)
        ch_cfg['ch_name'] = str(self._ch_name.get())[:10]
        ch_cfg['ch_private'] = bool(self._ch_private.get())
        ch_cfg['ch_rx_feed'] = bool(self._ch_rx_feed.get())
        member_list = []
        member_add_list = {}
        for member, axip in self._member_list.items():
            if member not in member_list:
                member_list.append(member)
            if member not in member_add_list:
                member_add_list[member] = axip
        ch_cfg['ch_members'] = member_list
        ch_cfg['member_add_list'] = member_add_list
        return ch_cfg

    def set_ch_conf(self, ch_conf: dict):
        if not ch_conf:
            return False
        self._ch_cfg = ch_conf

class MulticastSettings(ttk.Frame):
    def __init__(self, tabctl , root_win):
        ttk.Frame.__init__(self, tabctl)
        # R56: the running server only over the facade (mcast.state / mcast.*, gui/settings/mcast_link.py)
        self._mcast = McastLink(root_win)
        self._lang = POPT_CFG.get_guiCFG_language()
        self._root_win = root_win
        self.value_win = None
        self.errors = []            # input errors of the last save (settings_base contract)
        self._no_server = not self._mcast.available()
        if self._no_server:
            # no MCast server (or no answer of the core): a page that says so instead of an exception the
            # settings navigation does not catch (KOORDINATION>CONFIG-78); nothing to edit, nothing saved
            key = 'stat_mcast_inactive' if core_link.connected(root_win) else 'stat_mcast_no_server'
            self._hint = ttk.Label(self, text=get_strTab(key, self._lang), wraplength=700, justify='left')
            self._hint.pack(anchor=tk.NW, padx=14, pady=14)
            return
        # win_width = 800
        # win_height = 580
        # self.style = root_win.style
        """
        self.geometry(f"{win_width}x"
                      f"{win_height}+"
                      f"{root_win.main_win.winfo_x()}+"
                      f"{root_win.main_win.winfo_y()}")
        self.protocol("WM_DELETE_WINDOW", self.destroy_win)
        self.resizable(True, False)
        try:
            self.iconbitmap(bundled('favicon.ico'))
        except tk.TclError:
            pass
        self.lift()
        self.title('MCast-Settings')
        """
        # self._root_win.toplevel_manager.settings_win = self
        self._mcast_cfg: dict = self._mcast.get_mcast_cfgs()
        #####################################################################
        # Vars
        self._init_to_var = tk.StringVar(self, str(self._mcast_cfg.get('mcast_member_init_timeout', 5)))
        self._member_to_var = tk.StringVar(self, str(self._mcast_cfg.get('mcast_member_timeout', 60)))
        # registration notice to non-members: again after this many minutes per call/IP (N17)
        self._notice_cd_var = tk.StringVar(
            self, str(self._mcast_cfg.get('mcast_welcome_cooldown', WELCOME_COOLDOWN_MIN)))
        self._reg_new_user = tk.BooleanVar(self, bool(self._mcast_cfg.get('mcast_new_user_reg', True)))
        # gap audit 22.12.: total notices per minute, frames per second and member, notice text
        self._notice_max_var = tk.StringVar(
            self, str(self._mcast_cfg.get('mcast_welcome_max_per_min', WELCOME_MAX_PER_MIN)))
        self._member_pps_var = tk.StringVar(self, str(self._mcast_cfg.get('mcast_member_max_pps', MEMBER_MAX_PPS)))
        self._notice_text_var = tk.StringVar(self, str(self._mcast_cfg.get('mcast_welcome_text', '') or ''))
        self._notice_on_var = tk.BooleanVar(self, bool(self._mcast_cfg.get('mcast_welcome_on', True)))
        # duplicate/loop window: a setting of the MCast port (parm_Multicast_anti_spam), edited here
        port_id, port_cfg = mcast_port_cfg(self._mcast)
        self._dup_window_var = tk.StringVar(self, str(port_cfg.get('parm_Multicast_anti_spam', DUP_WINDOW_DEFAULT)))
        # gap L-M1 (22.12.): the default channel (new members) was shown, but not settable
        self._default_ch_var = tk.StringVar(self, str(self._mcast_cfg.get('mcast_default_ch', 0)))
        #####################################################################
        upper_frame_1 = ttk.Frame(self)
        upper_frame_1.pack(fill=tk.X, pady=10)
        ##
        to_frame = ttk.Frame(upper_frame_1)
        to_frame.pack(side=tk.LEFT, anchor=tk.W, padx=5)
        ttk.Label(to_frame, text='Member Timeout').pack(side=tk.LEFT, anchor=tk.W, padx=5)
        member_to = ttk.Spinbox(to_frame,
                           # text='CH-ID',
                           textvariable=self._member_to_var,
                           from_=5,
                           to=120,
                           increment=5,
                           width=4
                           )
        member_to.pack(side=tk.LEFT, anchor=tk.W, padx=5)
        ###
        init_to_frame = ttk.Frame(upper_frame_1)
        # GUI-2-101: 40 px, not 80 - 'Allow new Members' was cut by 8 px (awdark, 10 % wider fonts, vps)
        init_to_frame.pack(side=tk.LEFT, anchor=tk.W, padx=40)
        ttk.Label(init_to_frame, text='Init Timeout').pack(side=tk.LEFT, padx=5)
        init_to = ttk.Spinbox(init_to_frame,
                               # text='CH-ID',
                               textvariable=self._init_to_var,
                               from_=0,
                               to=30,
                               increment=1,
                               width=4
                               )
        init_to.pack(side=tk.LEFT, anchor=tk.W, padx=5)
        ###
        notice_cd_frame = ttk.Frame(upper_frame_1)
        notice_cd_frame.pack(side=tk.LEFT, anchor=tk.W, padx=20)
        ttk.Label(notice_cd_frame, text='Notice Cooldown').pack(side=tk.LEFT, padx=5)
        ttk.Spinbox(notice_cd_frame,
                    textvariable=self._notice_cd_var,
                    from_=0,
                    to=WELCOME_COOLDOWN_MAX,
                    increment=5,
                    width=5
                    ).pack(side=tk.LEFT, anchor=tk.W, padx=5)
        ###
        # reg_new_user_frame = tk.Frame(upper_frame_1)
        # reg_new_user_frame.pack(side=tk.LEFT, anchor=tk.W, padx=80)
        reg_new_user = ttk.Checkbutton(upper_frame_1,
                             text='Allow new Members',
                             variable=self._reg_new_user
                             )
        reg_new_user.pack(side=tk.LEFT, anchor=tk.W, )
        ##########
        # limits: notices in total per minute (0 = off), frames per second and member (0 = off)
        limit_frame = ttk.Frame(self)
        limit_frame.pack(fill=tk.X)
        ttk.Label(limit_frame, text='Notices max/min').pack(side=tk.LEFT, padx=10)
        ttk.Spinbox(limit_frame, textvariable=self._notice_max_var, from_=0, to=WELCOME_MAX_PER_MIN_MAX,
                    increment=5, width=5).pack(side=tk.LEFT, padx=5)
        ttk.Label(limit_frame, text='Member max frames/s').pack(side=tk.LEFT, padx=(30, 5))
        ttk.Spinbox(limit_frame, textvariable=self._member_pps_var, from_=0, to=MEMBER_MAX_PPS_MAX,
                    increment=5, width=5).pack(side=tk.LEFT, padx=5)
        ttk.Label(limit_frame, text='Duplicate window s').pack(side=tk.LEFT, padx=(30, 5))
        ttk.Spinbox(limit_frame, textvariable=self._dup_window_var, from_=0, to=DUP_WINDOW_MAX, increment=1, width=4,
                    state='normal' if port_id is not None else 'disabled').pack(side=tk.LEFT, padx=5)
        ttk.Label(limit_frame, text='(0 = off)').pack(side=tk.LEFT, padx=5)
        text_frame = ttk.Frame(self)
        text_frame.pack(fill=tk.X, pady=(5, 0))
        # CORE-171: the notice 'please register' to non-members on/off (default on)
        ttk.Checkbutton(text_frame, text='Send notice', variable=self._notice_on_var).pack(side=tk.LEFT, padx=10)
        ttk.Label(text_frame, text='Notice text').pack(side=tk.LEFT, padx=(0, 10))
        # the server sends at most one UI frame of WELCOME_TEXT_MAX bytes: no longer input
        fits = (self.register(lambda new: len(new.encode('utf-8', 'replace')) <= WELCOME_TEXT_MAX), '%P')
        ttk.Entry(text_frame, textvariable=self._notice_text_var, validate='key', validatecommand=fits
                  ).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=5)
        ##########
        upper_frame_2 = ttk.Frame(self)
        upper_frame_2.pack(fill=tk.X)
        ##
        add_ch_btn = ttk.Button(
            upper_frame_2,
            text='Add Channel',
            command=self._new_ch_btn,
        )
        add_ch_btn.pack(side=tk.LEFT, anchor=tk.W, padx=10)

        del_ch_btn = ttk.Button(
            upper_frame_2,
            text='Del Channel',
            command=self._del_ch_btn,
        )
        del_ch_btn.pack(side=tk.LEFT, padx=20, pady=5)
        ttk.Label(upper_frame_2, text='Default channel').pack(side=tk.LEFT, padx=(30, 5))
        self._default_ch_box = ttk.Combobox(upper_frame_2, textvariable=self._default_ch_var, state='readonly', width=4,
                                            values=self._channel_choices())
        self._default_ch_box.pack(side=tk.LEFT, padx=5)
        self._default_ch_box.bind('<<ComboboxSelected>>', self._default_ch_selected)

        #####################################################################

        self._tabControl = ttk.Notebook(self)
        self._tabControl.bind('<<NotebookTabChanged>>', self._tab_change)
        self._tabControl.pack(expand=True, fill=tk.BOTH, padx=10, pady=15)
        # Tab Vars
        self._tab_list: {int: MCAST_channel_cfg_Tab} = {}

        all_channels = self._mcast_cfg.get('mcast_ch_conf', {})
        for ch_id, ch_cfg in all_channels.items():
            tab = MCAST_channel_cfg_Tab(self._tabControl, ch_cfg, self)
            self._tab_list[ch_id] = tab
            port_lable_text = f'CH {ch_id}'
            self._tabControl.add(tab, text=port_lable_text)

    def reinit_MCastGui(self):
        if getattr(self, '_no_server', False):
            return
        """ Members changed on the server (tab change, add/move/del member): refresh the member lists.
            The fields keep what the sysop typed: before, every change of the channel tab reset them to the server
            state, unsaved input was lost (gap audit 22.12.). """
        refresh = getattr(self._mcast, 'refresh', None)
        if callable(refresh):
            refresh()                           # the server's state now (mcast.state)
        self._mcast_cfg: dict = self._mcast.get_mcast_cfgs()
        choices = self._channel_choices()
        self._default_ch_box.configure(values=choices)
        if str(self._default_ch_var.get()) not in choices:
            self._default_ch_var.set(str(self._mcast_cfg.get('mcast_default_ch', 0)))
        for ch_id, tab in self._tab_list.items():
            if hasattr(tab, 'set_ch_conf'):
                tab.set_ch_conf(self._mcast_cfg.get('mcast_ch_conf', {}).get(ch_id, getNew_mcast_channel_cfg(ch_id)))
            if hasattr(tab, 'update_member_tree'):
                tab.update_member_tree()

    def _channel_choices(self) -> list:
        return [str(ch_id) for ch_id in sorted(self._mcast_cfg.get('mcast_ch_conf', {}))]

    def _default_ch_selected(self, event=None):
        default = str(self._default_ch_var.get())
        for ch_id, tab in self._tab_list.items():
            if hasattr(tab, 'set_default'):
                tab.set_default(str(ch_id) == default)

    ################################################
    def _new_ch_btn(self):
        last_ch_id = 0
        while last_ch_id in self._mcast_cfg.get('mcast_ch_conf', {}).keys():
            last_ch_id += 1
            if last_ch_id == MAX_MCAST_CH:
                return
        ch_conf = getNew_mcast_channel_cfg(last_ch_id)
        ch_lable_text = f'CH {last_ch_id}'
        ch_conf['ch_name'] = ch_lable_text
        tab = MCAST_channel_cfg_Tab(self._tabControl, ch_conf, self)
        self._tab_list[last_ch_id] = tab
        self._tabControl.add(tab, text=ch_lable_text)
        self._mcast_cfg['mcast_ch_conf'][last_ch_id] = ch_conf
        box = getattr(self, '_default_ch_box', None)     # stand-ins of the tests have none
        if box is not None:
            box.configure(values=[str(ch_id) for ch_id in sorted(self._mcast_cfg.get('mcast_ch_conf', {}))])
        self._set_cfg_to_mcast()        # the server reloads it (after the core took it)
        try:
            self._tabControl.select(last_ch_id)
        except tk.TclError:
            pass

    def _del_ch_btn(self):
        try:
            tab_ind = self._tabControl.index('current')
            ind = self._tabControl.tab('current')
        except tk.TclError as e:
            logger.error(f"guiMcast-Sett: {e}")
            return
        ch_id = ch_id_from_tab_text(ind.get('text', ''))
        if ch_id is None:
            logger.warning(f"guiMcast-Sett: no channel tab: {ind.get('text', '')!r}")
            return
        if ch_id not in self._mcast_cfg.get('mcast_ch_conf', {}):
            self._tabControl.forget(tab_ind)
            del self._tab_list[ch_id]
            return
        if ch_id == self._mcast.get_default_channel():
            # user decision, question 14: the default channel cannot be deleted
            logger.info(f"guiMcast-Sett: CH {ch_id} is the default channel, not deleted")
            return
        # server first: members of the channel move to the default channel; the config follows once it answered
        self._mcast.change('mcast.del_channel', lambda ok, error: self._channel_deleted(ch_id, ok, error),
                           channel=int(ch_id))

    def _channel_deleted(self, ch_id: int, ok: bool, error: str):
        if not ok:
            logger.warning(f"guiMcast-Sett: CH {ch_id} not deleted: {error}")
            return
        ch_cfgs = dict(self._mcast_cfg.get('mcast_ch_conf', {}))
        ch_cfgs.pop(ch_id, None)
        self._mcast_cfg['mcast_ch_conf'] = ch_cfgs
        tab = self._tab_list.pop(ch_id, None)
        try:
            if tab is not None:
                self._tabControl.forget(tab)
        except tk.TclError:
            return                      # window closed meanwhile: the server dropped the channel all the same
        box = getattr(self, '_default_ch_box', None)     # stand-ins of the tests have none
        if box is not None:
            box.configure(values=[str(ch_id) for ch_id in sorted(self._mcast_cfg.get('mcast_ch_conf', {}))])
        self._set_cfg_to_mcast()        # the server reloads it (after the core took it)

    ################################################
    ################################################
    def _tab_change(self, event=None):
        self.reinit_MCastGui()

    ################################################
    def _set_cfg_to_mcast(self):
        """ writes the edited config; the MCast server reloads it once the core took it """
        cfg = self._build_cfg()
        mcast = self._mcast
        if getattr(self, 'errors', None):
            # a tab with an invalid channel id would lose that channel: write nothing, OK shows the error
            mcast.reinit_mcast_cfgs()
            return
        with cfg_tx(self) as tx:
            tx.set_MCast_CFG(cfg)
            tx.on_done(lambda _failed: mcast.reinit_mcast_cfgs())

    def _build_cfg(self):
        """ MCast config as edited in this tab (not yet written).
            Channel name/private and the general settings come from the tab; channel members and their addresses
            from the CURRENT server state: members are moved/removed directly on the server, and somebody may
            have registered since the tab was filled. As before, only addresses of channel members are kept. """
        current = self._get_config()
        cur_channels = current.get('mcast_ch_conf', {})
        cur_addresses = current.get('mcast_axip_list', {})
        ch_configs = {}
        member_add_list = {}
        # invalid or duplicate channel id: before, the channel was skipped without a word and vanished on saving,
        # with its members and their addresses (bug hunt r42, DEV-Cleanup). Now an input error: nothing is written
        errors = []
        id_error = ('ch_id', 'cfg_err_number', ('Channel-ID', 0, MAX_MCAST_CH - 1))
        for tab_id, tab in sorted(self._tab_list.items()):
            ch_cfg: dict = tab.get_cfg_fm_vars()
            ch_id = ch_cfg.get('ch_id', -1) if ch_cfg else -1
            if not ch_cfg or not 0 <= ch_id < MAX_MCAST_CH or ch_id in ch_configs:
                logger.info(f'guiMcast-Sett: tab of CH {tab_id}: channel id invalid or used twice, not saved')
                if id_error not in errors:
                    errors.append(id_error)
                continue
            tab_add_list = ch_cfg.pop('member_add_list', {})
            if ch_id in cur_channels:
                ch_cfg['ch_members'] = list(cur_channels[ch_id].get('ch_members', []))
            for mem_call in ch_cfg['ch_members']:
                axip = cur_addresses.get(mem_call, tab_add_list.get(mem_call))
                if axip and mem_call not in member_add_list:
                    member_add_list[mem_call] = tuple(axip)
            ch_configs[ch_id] = dict(ch_cfg)

        conf: dict = dict(self._mcast_cfg)
        conf['mcast_axip_list'] = member_add_list
        # fixed addresses (sysop/SETAXIP, question 3) also from the current server state
        conf['mcast_fixed_add'] = sorted(call for call in current.get('mcast_fixed_add', []) if call in member_add_list)
        conf['mcast_ch_conf'] = dict(ch_configs)
        MulticastSettings._build_default_ch(self, conf, errors)
        conf['mcast_new_user_reg'] = bool(self._reg_new_user.get())
        notice_on = getattr(self, '_notice_on_var', None)
        conf['mcast_welcome_on'] = bool(notice_on.get()) if notice_on is not None \
            else bool(self._mcast_cfg.get('mcast_welcome_on', True))
        try:
            conf['mcast_member_timeout'] = int(self._member_to_var.get())
        except ValueError:
            conf['mcast_member_timeout'] = int(self._mcast_cfg.get('mcast_member_timeout', 60))
        try:
            conf['mcast_member_init_timeout'] = int(self._init_to_var.get())
        except ValueError:
            conf['mcast_member_init_timeout'] = int(self._mcast_cfg.get('mcast_member_init_timeout', 5))
        notice_cd = getattr(self, '_notice_cd_var', None)
        old_cd = clamp_cooldown(self._mcast_cfg.get('mcast_welcome_cooldown', WELCOME_COOLDOWN_MIN))
        conf['mcast_welcome_cooldown'] = clamp_cooldown(notice_cd.get() if notice_cd else old_cd, default=old_cd)
        MulticastSettings._build_limits(self, conf, errors)     # also on stand-ins of the tests
        conf['mcast_server_call'] = str(mirror_of(self, module_globals=globals()).get_MCast_server_call())
        self.errors = errors
        return conf

    def _build_default_ch(self, conf: dict, errors: list):
        """ mcast_default_ch from the choice: an existing channel, never private (question 14) """
        var = getattr(self, '_default_ch_var', None)
        if var is None:
            return
        try:
            ch_id = int(str(var.get()).strip())
        except ValueError:
            ch_id = -1
        if ch_id not in conf['mcast_ch_conf']:
            if conf['mcast_ch_conf']:       # an id error of a tab is reported already
                errors.append(('mcast_default_ch', 'cfg_err_number', ('Default channel', 0, MAX_MCAST_CH - 1)))
            return
        conf['mcast_default_ch'] = ch_id
        conf['mcast_ch_conf'][ch_id] = dict(conf['mcast_ch_conf'][ch_id], ch_private=False)

    def _build_limits(self, conf: dict, errors: list):
        """ notices max/min, member frames/s (int 0..max, else an input error) and the notice text (one UI frame).
            Stand-ins without the fields keep the stored values. """
        for key, attr, label, top, default in (
                ('mcast_welcome_max_per_min', '_notice_max_var', 'Notices max/min', WELCOME_MAX_PER_MIN_MAX,
                 WELCOME_MAX_PER_MIN),
                ('mcast_member_max_pps', '_member_pps_var', 'Member max frames/s', MEMBER_MAX_PPS_MAX, MEMBER_MAX_PPS)):
            var = getattr(self, attr, None)
            if var is None:
                conf[key] = self._mcast_cfg.get(key, default)
                continue
            try:
                value = int(str(var.get()).strip())
            except ValueError:
                value = -1
            if not 0 <= value <= top:
                errors.append((key, 'cfg_err_number', (label, 0, top)))
                continue
            conf[key] = value
        text_var = getattr(self, '_notice_text_var', None)
        if text_var is None:
            conf['mcast_welcome_text'] = self._mcast_cfg.get('mcast_welcome_text', '')
            return
        # the entry takes no more than WELCOME_TEXT_MAX bytes; cut anyway (pasted text, stand-ins)
        text = str(text_var.get()).strip().encode('utf-8', 'replace')[:WELCOME_TEXT_MAX]
        conf['mcast_welcome_text'] = text.decode('utf-8', 'ignore')

    def _dup_window(self, errors: list):
        """ -> (port id, new port config) if the duplicate window changed, else None; invalid input -> errors """
        var = getattr(self, '_dup_window_var', None)
        port_id, port_cfg = mcast_port_cfg(self._mcast)
        if var is None or port_id is None or not port_cfg:
            return None
        try:
            value = int(str(var.get()).strip())
        except ValueError:
            value = -1
        if not 0 <= value <= DUP_WINDOW_MAX:
            errors.append(('parm_Multicast_anti_spam', 'cfg_err_number', ('Duplicate window s', 0, DUP_WINDOW_MAX)))
            return None
        if port_cfg.get('parm_Multicast_anti_spam', DUP_WINDOW_DEFAULT) == value:
            return None
        return port_id, dict(port_cfg, parm_Multicast_anti_spam=value)

    def _save_cfg(self):
        self._set_cfg_to_mcast()        # the server reloads it (after the core took it)
        # POPT_CFG.save_MAIN_CFG_to_file()

    def get_axip_list(self):
        return self._mcast_cfg.get('mcast_axip_list', {})

    def get_timeout_list(self):
        return self._mcast.get_mcast_timeout_list()

    def get_mcast(self):
        return self._mcast

    def is_fixed(self, member_call: str) -> bool:
        return bool(self._mcast.is_fixed(member_call)) if hasattr(self._mcast, 'is_fixed') else False

    def release_fixed(self, member_call: str):
        """ on the server at once, like Del Member; OK keeps it (mcast_fixed_add comes from the server state) """
        if not member_call:
            return

        def done(ok, _error):
            if not ok:
                return
            for tab in self._tab_list.values():
                if hasattr(tab, 'update_member_tree'):
                    tab.update_member_tree()
        self._mcast.change('mcast.release_fixed', done, member_call=str(member_call))

    def del_member(self, member_call: str ):
        if not member_call:
            return
        self._mcast.change('mcast.del_member', lambda ok, _error: ok and self.reinit_MCastGui(),
                           member_call=str(member_call))

    def open_value_win(self, arg: str):
        if not arg:
            return
        if self.value_win:
            return
        self.value_win = MCastMoveMember(self, member_call=arg)

    def open_address_win(self):
        if self.value_win:
            return
        self.value_win = MCastAddMember(self)

    def destroy_win(self):
        if hasattr(self.value_win, 'destroy_win'):
            self.value_win.destroy_win()
        # self._root_win.toplevel_manager.settings_win = None
        self.destroy()

    def _get_config(self):
        """ the server's config state now (members may have registered since the tab was filled) """
        refresh = getattr(self._mcast, 'refresh', None)
        if callable(refresh):
            refresh()
        return dict(self._mcast.get_mcast_cfgs())

    def save_config(self):
        """ OK/Apply: write and reload the server only if something changed (B5: compared server with server
            before, so changes were never applied and got overwritten on shutdown) """
        if getattr(self, '_no_server', False):       # (the tab tests call it on a namespace double)
            return False
        new_cfg = self._build_cfg()
        port_change = MulticastSettings._dup_window(self, self.errors)
        if self.errors:
            # settings_base contract: with input errors write nothing, keep self.errors, return False
            return False
        cfg_change = mcast_cfg_changed(self._get_config(), new_cfg)
        if not cfg_change and port_change is None:
            return False
        mcast = self._mcast
        with cfg_tx(self) as tx:
            if port_change is not None:
                # the port settings page keeps this value from the live config (port_settings/model.collect)
                tx.set_port_CFG_fm_id(*port_change)
            if cfg_change:
                tx.set_MCast_CFG(new_cfg)
            tx.on_done(lambda _failed: mcast.reinit_mcast_cfgs())     # also takes the duplicate window of the port
        return True
