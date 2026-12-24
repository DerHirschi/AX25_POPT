"""MCast CLI (cliMCAST.py) and MCast settings tab (guiMCastSettings.py) - characterisation, DEV-Multicast M0.

The GUI methods are called on a plain stand-in object: no Tk window is created.
"""
import unittest
from types import SimpleNamespace
from unittest import mock

from cli_fake import make_cli
from mcast_fake import McastEnv, make_frame, mcast_cfg, IP_A, IP_B, IP_D


class TestMcastCli(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094)},
                                   channels={0: ['MD1AAA', 'MD2BBB'], 1: []}))

    def cli(self, call='MD1AAA', port_id=None, axip_add=None):
        """ connection of call; by default over the MCast port from the station's stored address """
        c, sent = make_cli('MCAST', call=call)
        c._port_handler = SimpleNamespace(get_mcast_server=lambda: self.srv)
        c._to_call_str = call
        c._connection.port_id = self.port.port_id if port_id is None else port_id
        c._connection.axip_add = self.srv.get_member_ip(call) if axip_add is None else axip_add
        return c

    def call_cmd(self, c, method, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return getattr(c, method)()

    def test_ch_moves_member(self):
        out = self.call_cmd(self.cli(), '_cmd_mcast_move_channel', '1')
        self.assertIn('now in Channel 1', out)
        self.assertIn('Invalid Channel', self.call_cmd(self.cli(), '_cmd_mcast_move_channel', 'x'))

    def test_chlist_chinfo(self):
        self.assertIn('Total Channels: 2', self.call_cmd(self.cli(), '_cmd_mcast_channels'))
        self.assertIn('> MD2BBB', self.call_cmd(self.cli(), '_cmd_mcast_channel_info'))

    def test_setaxip_shows_address(self):
        out = self.call_cmd(self.cli(), '_cmd_mcast_set_member_axip')
        self.assertIn(f'Address: {IP_A}', out)
        self.assertIn('Port: 10093', out)

    def test_setaxip_other_address_refused(self):
        out = self.call_cmd(self.cli(), '_cmd_mcast_set_member_axip', f'{IP_D} 10093')
        self.assertIn('not the same one you called from', out)

    def test_setaxip_fixes_address(self):
        """ Frage 3 (M3): SETAXIP makes the address fixed """
        c = self.cli()
        c._user_db = SimpleNamespace(set_AXIP=lambda *a, **kw: True)
        out = self.call_cmd(c, '_cmd_mcast_set_member_axip', f'{IP_A} 10093')
        self.assertIn('set successfully', out)
        self.assertTrue(self.srv.is_fixed('MD1AAA'))
        self.rx(make_frame('MD1AAA', IP_D, 10093))
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_A, 10093))

    def test_setaxip_without_known_address_shows_error(self):
        """ no address known: refused like any foreign way - the answer does not tell whether one is stored """
        out = self.call_cmd(self.cli('MD7XYZ'), '_cmd_mcast_set_member_axip')
        self.assertIn('Only over the MCast AXIP port', out)

    def test_setaxip_with_args_without_known_address(self):
        """ B11 (M1): IndexError, e.g. connected via a radio port (no AXIP address known) """
        out = self.call_cmd(self.cli('MD7XYZ'), '_cmd_mcast_set_member_axip', 'localhost 10093')
        self.assertIn('Only over the MCast AXIP port', out)

    def test_foreign_way_answer_same_with_and_without_stored_address(self):
        """ DEV-Security NIT: over a foreign way the answer does not tell whether the call has an address """
        known = self.call_cmd(self.cli('MD1AAA', port_id=0, axip_add=('', 0)), '_cmd_mcast_set_member_axip')
        unknown = self.call_cmd(self.cli('MD7XYZ', port_id=0, axip_add=('', 0)), '_cmd_mcast_set_member_axip')
        self.assertEqual(known, unknown)

    def test_own_connection_check_error_refuses(self):
        """ DEV-Security NIT: fail closed - an error in the check refuses and does not raise into the CLI """
        c = self.cli()
        with mock.patch.object(self.srv, 'is_own_connection', side_effect=OSError('resolver')):
            out = self.call_cmd(c, '_cmd_mcast_set_member_axip')
        self.assertIn('Only over the MCast AXIP port', out)
        self.assertNotIn(IP_A, out)

    def foreign_ways(self):
        """ MD1AAA's call over radio, telnet (no AXIP address), and over the MCast port from another IP
            (e.g. an L4 circuit of a neighbour node) """
        return {'radio': self.cli(port_id=0, axip_add=('', 0)),
                'telnet': self.cli(port_id=7, axip_add=()),
                'other ip': self.cli(axip_add=(IP_D, 10093))}

    def test_setaxip_over_foreign_ways_shows_no_address(self):
        """ Bug hunt 22.12.: SETAXIP showed any member's IP to whoever connected with its call """
        for way, c in self.foreign_ways().items():
            with self.subTest(way=way):
                out = self.call_cmd(c, '_cmd_mcast_set_member_axip')
                self.assertNotIn(IP_A, out)
                self.assertIn('Only over the MCast AXIP port', out)

    def test_setaxip_over_foreign_ways_fixes_nothing(self):
        for way, c in self.foreign_ways().items():
            with self.subTest(way=way):
                c._user_db = SimpleNamespace(set_AXIP=lambda *a, **kw: True)
                out = self.call_cmd(c, '_cmd_mcast_set_member_axip', f'{IP_A} 10093')
                self.assertIn('Only over the MCast AXIP port', out)
                self.assertFalse(self.srv.is_fixed('MD1AAA'))

    def test_ch_and_chinfo_over_foreign_ways_refused(self):
        for way, c in self.foreign_ways().items():
            with self.subTest(way=way):
                self.assertIn('Only over the MCast AXIP port', self.call_cmd(c, '_cmd_mcast_move_channel', '1'))
                self.assertEqual(self.srv.get_member_channel('MD1AAA'), 0)
                self.assertNotIn('> MD2BBB', self.call_cmd(c, '_cmd_mcast_channel_info'))

    def test_host_name_member_from_its_resolved_ip(self):
        """ a member stored with a host name connects from the IP the name resolves to """
        self.srv.set_member_ip('MD2BBB', ('mcast-a.example', 10094), fixed=False)
        self.srv._set_member_timeout('MD2BBB')
        out = self.call_cmd(self.cli('MD2BBB', axip_add=(IP_A, 10094)), '_cmd_mcast_set_member_axip')
        self.assertIn('Address: mcast-a.example', out)

    def test_connect_registers(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        c = self.cli('MD7XYZ')
        c._connection.port_id = self.port.port_id                       # connected via the MCast port
        self.assertIn('registered', c._register_mcast_member())
        self.assertEqual(self.srv.get_member_channel('MD7XYZ'), 0)

    def test_connect_via_radio_port_not_registered(self):
        """ review MULTICAST-5 e): an AXIP address heard recently does not allow a registration via radio """
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        c = self.cli('MD7XYZ')
        c._connection.port_id = 0                                       # radio port
        self.assertIn('only via AXIP', c._register_mcast_member())
        self.assertIsNone(self.srv.get_member_channel('MD7XYZ'))


class FakeTabs:
    """ ttk.Notebook stand-in: tabs as list of (text, frame) """
    def __init__(self, texts, current):
        self.texts = list(texts)
        self.current = current
        self.forgotten = []

    def index(self, what):
        return self.current

    def tab(self, what):
        return {'text': self.texts[self.current]}

    def forget(self, what):
        self.forgotten.append(self.texts[what] if isinstance(what, int) else what)


class TestMcastSettingsTab(McastEnv):
    def setUp(self):
        import gui.settings.guiMCastSettings as gm   # tkinter is imported, no window is opened
        self.gm = gm

    def stand_in(self, ch_ids, current_text):
        texts = [f'CH {i}' for i in ch_ids]
        cfg = mcast_cfg(members={}, channels={i: [] for i in ch_ids})
        self.make_server(cfg)
        # R56: the window deletes the channel over the facade (mcast.del_channel), the config follows its answer
        from gui.settings.mcast_link import McastLink
        from mcast_fake import settings_owner
        self.owner = settings_owner(self.srv)
        win = SimpleNamespace(
            _tabControl=FakeTabs(texts, texts.index(current_text)),
            _mcast_cfg=self.srv.get_mcast_cfgs(),
            _tab_list={i: object() for i in ch_ids},
            _mcast=McastLink(self.owner),
            _set_cfg_to_mcast=mock.Mock(),
        )
        win._channel_deleted = lambda ch_id, ok, error: self.gm.MulticastSettings._channel_deleted(win, ch_id, ok, error)
        return win

    def test_del_channel_single_digit(self):
        from mcast_fake import answer_jobs
        win = self.stand_in([0, 1, 2], 'CH 2')
        self.gm.MulticastSettings._del_ch_btn(win)
        self.assertEqual(self.owner.ui_client.calls, [('mcast.del_channel', {'channel': 2})])
        self.assertNotIn(2, self.srv.get_mcast_cfgs()['mcast_ch_conf'])         # the core's handler ran
        self.assertIn(2, win._mcast_cfg['mcast_ch_conf'])                       # the window waits for the answer
        answer_jobs(self.owner)
        self.assertNotIn(2, win._mcast_cfg['mcast_ch_conf'])
        self.assertEqual(sorted(win._tab_list), [0, 1])
        win._set_cfg_to_mcast.assert_called_once_with()

    def test_del_channel_refused_keeps_the_tab(self):
        """ counter-check: the core refused - tab and config stay, nothing is written """
        from mcast_fake import answer_jobs
        win = self.stand_in([0, 1, 2], 'CH 2')
        self.gm.MulticastSettings._del_ch_btn(win)
        answer_jobs(self.owner, ok=False, error='CH 2: no channel')
        self.assertEqual(sorted(win._tab_list), [0, 1, 2])
        win._set_cfg_to_mcast.assert_not_called()

    def test_del_channel_two_digits(self):
        """ B10 (M1): the channel id is read from the first character of 'CH 12' """
        from mcast_fake import answer_jobs
        win = self.stand_in(list(range(13)), 'CH 12')
        self.gm.MulticastSettings._del_ch_btn(win)
        answer_jobs(self.owner)
        self.assertNotIn(12, win._mcast_cfg['mcast_ch_conf'])
        self.assertIn(1, win._mcast_cfg['mcast_ch_conf'])

    def tab_window(self):
        """ MulticastSettings stand-in with the real _build_cfg/_get_config/save_config and fake Tk variables """
        gm = self.gm
        var = lambda v: SimpleNamespace(get=lambda: v)
        win = SimpleNamespace(_mcast=self.srv, _mcast_cfg=self.srv.get_mcast_cfgs(),
                              _reg_new_user=var(True), _member_to_var=var('60'), _init_to_var=var('5'))
        tabs = {}
        for ch_id, ch_cfg in win._mcast_cfg['mcast_ch_conf'].items():
            tab = SimpleNamespace(cfg=dict(ch_cfg, member_add_list={m: win._mcast_cfg['mcast_axip_list'].get(m, ())
                                                                    for m in ch_cfg['ch_members']}))
            tab.get_cfg_fm_vars = (lambda t: lambda: dict(t.cfg, ch_members=list(t.cfg['ch_members'])))(tab)
            tabs[ch_id] = tab
        win._tab_list = tabs
        win._get_config = lambda: gm.MulticastSettings._get_config(win)
        win._build_cfg = lambda: gm.MulticastSettings._build_cfg(win)
        return win

    def test_ok_applies_changed_settings(self):
        """ B5 (M1): OK writes POPT_CFG and reloads the server, shutdown keeps the change """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._member_to_var = SimpleNamespace(get=lambda: '15')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.srv.get_mcast_cfgs()['mcast_member_timeout'], 15)
        self.srv.mcast_save_cfgs()                                   # PoPT shutdown
        self.assertEqual(self.store.cfg['mcast_member_timeout'], 15)

    def test_ok_without_change_does_nothing(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        calls = self.store.set_calls
        self.assertFalse(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.store.set_calls, calls)

    def test_ok_keeps_member_registered_after_opening(self):
        """ members come from the server at save time, not from the snapshot of the open tab """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id)
        win._tab_list[0].cfg['ch_name'] = 'Renamed'
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        cfg = self.srv.get_mcast_cfgs()
        self.assertEqual(cfg['mcast_ch_conf'][0]['ch_name'], 'Renamed')
        self.assertIn('MD7XYZ', cfg['mcast_ch_conf'][0]['ch_members'])
        self.assertEqual(cfg['mcast_axip_list']['MD7XYZ'], (IP_D, 10097))

    def test_ok_keeps_fixed_address_set_after_opening(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        self.srv.set_member_ip('MD1AAA', (IP_B, 10093))
        win._tab_list[0].cfg['ch_name'] = 'Renamed'
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.store.cfg['mcast_fixed_add'], ['MD1AAA'])
        self.assertTrue(self.srv.is_fixed('MD1AAA'))

    def test_invalid_channel_id_is_an_input_error(self):
        """ Bug hunt r42 (DEV-Cleanup, MUSS): a tab with an invalid channel id dropped the channel on OK - with its
            members and their addresses, without a word. Now: nothing written, errors set, window stays open """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD4DDD': (IP_D, 10096)},
                                   channels={0: ['MD1AAA'], 1: ['MD4DDD']}))
        win = self.tab_window()
        win._tab_list[1].get_cfg_fm_vars = lambda: {}          # 'x' typed into the channel id
        win._tab_list[0].cfg['ch_name'] = 'Renamed'
        calls = self.store.set_calls
        self.assertFalse(self.gm.MulticastSettings.save_config(win))
        self.assertTrue(win.errors)
        self.assertEqual(self.store.set_calls, calls)
        self.assertEqual(self.srv.get_member_channel('MD4DDD'), 1)
        self.assertEqual(self.srv.get_member_ip('MD4DDD'), (IP_D, 10096))

    def test_duplicate_channel_id_is_an_input_error(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD4DDD': (IP_D, 10096)},
                                   channels={0: ['MD1AAA'], 1: ['MD4DDD']}))
        win = self.tab_window()
        win._tab_list[1].cfg['ch_id'] = 0                     # CH 1 renumbered to the id of CH 0
        calls = self.store.set_calls
        self.assertFalse(self.gm.MulticastSettings.save_config(win))
        self.assertTrue(win.errors)
        self.assertEqual(self.store.set_calls, calls)
        self.assertEqual(self.srv.get_member_channel('MD4DDD'), 1)

    def test_valid_tabs_have_no_errors(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._member_to_var = SimpleNamespace(get=lambda: '15')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(win.errors, [])

    def test_ok_applies_limits_and_notice_text(self):
        """ gap audit 22.12. (DEV-Config): notices max/min, member frames/s and the notice text had no field """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._notice_max_var = SimpleNamespace(get=lambda: '7')
        win._member_pps_var = SimpleNamespace(get=lambda: ' 50 ')
        win._notice_text_var = SimpleNamespace(get=lambda: 'Hi $destCall, connect $serverCall')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(win.errors, [])
        cfg = self.store.cfg
        self.assertEqual((cfg['mcast_welcome_max_per_min'], cfg['mcast_member_max_pps'], cfg['mcast_welcome_text']),
                         (7, 50, 'Hi $destCall, connect $serverCall'))
        self.assertEqual(self.srv._member_rate.rate, 50)
        self.assertEqual(self.srv._welcome._max_per_min, 7)

    def test_limits_out_of_range_are_input_errors(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        for attr, typed in (('_notice_max_var', '1001'), ('_notice_max_var', 'x'), ('_member_pps_var', '-1'),
                            ('_member_pps_var', '2.5'), ('_member_pps_var', '')):
            win = self.tab_window()
            setattr(win, attr, SimpleNamespace(get=lambda v=typed: v))
            calls = self.store.set_calls
            self.assertFalse(self.gm.MulticastSettings.save_config(win), (attr, typed))
            self.assertEqual([e[1] for e in win.errors], ['cfg_err_number'], (attr, typed))
            self.assertEqual(self.store.set_calls, calls)

    def test_limits_zero_is_allowed(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._notice_max_var = SimpleNamespace(get=lambda: '0')
        win._member_pps_var = SimpleNamespace(get=lambda: '0')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual((self.store.cfg['mcast_welcome_max_per_min'], self.store.cfg['mcast_member_max_pps']), (0, 0))

    def test_notice_text_cut_to_one_ui_frame(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._notice_text_var = SimpleNamespace(get=lambda: 'ä' * 200)        # 400 bytes
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.store.cfg['mcast_welcome_text'], 'ä' * 128)

    def test_cfg_changed_by_limits_missing_keys_are_defaults(self):
        old = mcast_cfg(members={'MD1AAA': (IP_A, 10093)})
        for key in ('mcast_welcome_max_per_min', 'mcast_member_max_pps', 'mcast_welcome_text'):
            old.pop(key)
        new = mcast_cfg(members={'MD1AAA': (IP_A, 10093)})
        self.assertFalse(self.gm.mcast_cfg_changed(old, new))
        for key, value in (('mcast_welcome_max_per_min', 5), ('mcast_member_max_pps', 5), ('mcast_welcome_text', 'x')):
            self.assertTrue(self.gm.mcast_cfg_changed(old, dict(new, **{key: value})), key)

    def test_default_channel_settable(self):
        """ gap L-M1 (22.12.): the default channel was shown, but could only be changed by import or PRP """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD4DDD': (IP_D, 10096)},
                                   channels={0: ['MD1AAA'], 1: ['MD4DDD']}))
        win = self.tab_window()
        win._tab_list[1].cfg['ch_private'] = True
        win._default_ch_var = SimpleNamespace(get=lambda: '1')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(win.errors, [])
        self.assertEqual(self.srv.get_default_channel(), 1)
        self.assertEqual(self.store.cfg['mcast_default_ch'], 1)
        self.assertFalse(self.store.cfg['mcast_ch_conf'][1]['ch_private'])     # default is never private
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        self.srv.register_new_member('MD7XYZ', port_id=self.port.port_id)
        self.assertEqual(self.srv.get_member_channel('MD7XYZ'), 1)

    def test_default_channel_must_exist(self):
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        for typed in ('5', 'x', ''):
            win = self.tab_window()
            win._default_ch_var = SimpleNamespace(get=lambda v=typed: v)
            calls = self.store.set_calls
            self.assertFalse(self.gm.MulticastSettings.save_config(win), typed)
            self.assertEqual([e[0] for e in win.errors], ['mcast_default_ch'], typed)
            self.assertEqual(self.store.set_calls, calls)
            self.assertEqual(self.srv.get_default_channel(), 0)

    def test_release_fixed_address(self):
        """ gap L-M2: the sysop ends a fixed address without deleting the member; OK keeps it """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094)}))
        self.wake_all()
        self.srv.set_member_ip('MD1AAA', (IP_A, 10093))
        self.assertTrue(self.srv.is_fixed('MD1AAA'))
        self.assertTrue(self.srv.release_fixed('MD1AAA-7'))               # SSID: the member
        self.assertFalse(self.srv.is_fixed('MD1AAA'))
        self.assertFalse(self.srv.release_fixed('MD1AAA'))                # not fixed any more
        self.assertFalse(self.srv.release_fixed('MD9ZZZ'))                # no member
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_A, 10093))   # address kept
        # frames from another IP are no longer dropped: the address follows the member again
        self.rx(make_frame('MD1AAA', IP_D, 10099))
        self.assertIn((IP_B, 10094), self.port.tx_targets())
        self.assertEqual(self.srv.get_member_ip('MD1AAA'), (IP_D, 10099))
        win = self.tab_window()
        win._tab_list[0].cfg['ch_name'] = 'Renamed'
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.store.cfg['mcast_fixed_add'], [])

    def test_cfg_changed_by_rx_feed_option(self):
        """ Frage 6: the channel option counts as a change; missing in old configs = off """
        old = mcast_cfg(members={'MD1AAA': (IP_A, 10093)})
        new = mcast_cfg(members={'MD1AAA': (IP_A, 10093)})
        new['mcast_ch_conf'][0]['ch_rx_feed'] = False
        self.assertFalse(self.gm.mcast_cfg_changed(old, new))
        new['mcast_ch_conf'][0]['ch_rx_feed'] = True
        self.assertTrue(self.gm.mcast_cfg_changed(old, new))

    def test_ok_applies_notice_cooldown(self):
        """ N17: cooldown field in the MCast tab """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        win = self.tab_window()
        win._notice_cd_var = SimpleNamespace(get=lambda: '30')
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.store.cfg['mcast_welcome_cooldown'], 30)
        self.assertEqual(self.srv._welcome._interval, 1800)

    def test_cooldown_checked_in_model(self):
        """ DEV-Config (CONFIG>MULTICAST-1): 0..1440 min, invalid input keeps the old value """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        for typed, stored in (('5000', 1440), ('-3', 0), ('abc', 10)):
            win = self.tab_window()
            win._notice_cd_var = SimpleNamespace(get=lambda v=typed: v)
            self.assertEqual(self.gm.MulticastSettings._build_cfg(win)['mcast_welcome_cooldown'], stored)

    def test_missing_cooldown_is_default(self):
        old = mcast_cfg(members={'MD1AAA': (IP_A, 10093)})
        new = dict(old, mcast_welcome_cooldown=10)
        self.assertFalse(self.gm.mcast_cfg_changed(old, new))

    def test_del_default_channel_refused(self):
        win = self.stand_in([0, 1], 'CH 0')
        self.gm.MulticastSettings._del_ch_btn(win)
        self.assertIn(0, win._mcast_cfg['mcast_ch_conf'])
        self.assertEqual(win._tabControl.forgotten, [])

    def test_tab_text_parser(self):
        self.assertEqual(self.gm.ch_id_from_tab_text('CH 12'), 12)
        self.assertEqual(self.gm.ch_id_from_tab_text('CH 0'), 0)
        self.assertIsNone(self.gm.ch_id_from_tab_text('Lobby'))

if __name__ == '__main__':
    unittest.main()
