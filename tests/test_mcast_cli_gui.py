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

    def cli(self, call='MD1AAA'):
        c, sent = make_cli('MCAST', call=call)
        c._port_handler = SimpleNamespace(get_mcast_server=lambda: self.srv)
        c._to_call_str = call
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

    def test_setaxip_without_known_address_shows_error(self):
        out = self.call_cmd(self.cli('MD7XYZ'), '_cmd_mcast_set_member_axip')
        self.assertIn('No Address found', out)

    @unittest.expectedFailure
    def test_setaxip_with_args_without_known_address(self):
        """ B11 (M1): IndexError, e.g. connected via a radio port (no AXIP address known) """
        out = self.call_cmd(self.cli('MD7XYZ'), '_cmd_mcast_set_member_axip', 'localhost 10093')
        self.assertIn('No Address found', out)

    def test_connect_registers(self):
        self.rx(make_frame('MD7XYZ', IP_D, 10097))
        c = self.cli('MD7XYZ')
        self.assertIn('registered', c._register_mcast_member())
        self.assertEqual(self.srv.get_member_channel('MD7XYZ'), 0)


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

    def forget(self, ind):
        self.forgotten.append(self.texts[ind])


class TestMcastSettingsTab(McastEnv):
    def setUp(self):
        import gui.settings.guiMCastSettings as gm   # tkinter is imported, no window is opened
        self.gm = gm

    def stand_in(self, ch_ids, current_text):
        texts = [f'CH {i}' for i in ch_ids]
        cfg = mcast_cfg(members={}, channels={i: [] for i in ch_ids})
        self.make_server(cfg)
        win = SimpleNamespace(
            _tabControl=FakeTabs(texts, texts.index(current_text)),
            _mcast_cfg=self.srv.get_mcast_cfgs(),
            _tab_list={i: object() for i in ch_ids},
            _mcast=self.srv,
            _set_cfg_to_mcast=mock.Mock(),
        )
        return win

    def test_del_channel_single_digit(self):
        win = self.stand_in([0, 1, 2], 'CH 2')
        self.gm.MulticastSettings._del_ch_btn(win)
        self.assertNotIn(2, win._mcast_cfg['mcast_ch_conf'])
        self.assertEqual(sorted(win._tab_list), [0, 1])

    @unittest.expectedFailure
    def test_del_channel_two_digits(self):
        """ B10 (M1): the channel id is read from the first character of 'CH 12' """
        win = self.stand_in(list(range(13)), 'CH 12')
        self.gm.MulticastSettings._del_ch_btn(win)
        self.assertNotIn(12, win._mcast_cfg['mcast_ch_conf'])
        self.assertIn(1, win._mcast_cfg['mcast_ch_conf'])

    @unittest.expectedFailure
    def test_ok_applies_changed_settings(self):
        """ B5 (M1): OK writes POPT_CFG, but the server is not reloaded (and overwrites it on shutdown) """
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))

        def set_cfg():
            new = dict(self.store.cfg)
            new['mcast_member_timeout'] = 15
            self.store.set(new)

        win = SimpleNamespace(_mcast=self.srv, _set_cfg_to_mcast=set_cfg)
        win._get_config = lambda: self.gm.MulticastSettings._get_config(win)
        self.gm.MulticastSettings.save_config(win)
        self.srv.mcast_save_cfgs()                                   # PoPT shutdown
        self.assertEqual(self.store.cfg['mcast_member_timeout'], 15)


if __name__ == '__main__':
    unittest.main()
