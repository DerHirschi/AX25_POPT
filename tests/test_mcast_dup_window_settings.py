import cli  # noqa: F401  (import order: avoids circular imports)
"""Duplicate/loop window of the MCast port (parm_Multicast_anti_spam) in the MCast settings (gap audit before the
candidate, DEV-Config 22.12.: no local field before). The value belongs to the port config; the port settings page
has no field for it and keeps the live value (port_settings/model.collect, agreed with DEV-GUI), so the MCast page
wins whatever page saves last.

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx."""
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_port_cfg
from cfg.popt_config import POPT_CFG
from gui.settings.port_settings import model as port_model
from mcast_fake import McastEnv, mcast_cfg, IP_A


def var(value):
    return SimpleNamespace(get=lambda: value)


class TestDupWindowField(McastEnv):
    def setUp(self):
        import gui.settings.guiMCastSettings as gm
        self.gm = gm
        port = getNew_port_cfg()
        port.update(parm_PortNr=3, parm_PortName='MCast', parm_PortTyp='AXIP', parm_PortParm=('0.0.0.0', 10093),
                    parm_axip_Multicast=True, parm_Multicast_anti_spam=2)
        self.ports = {3: port}
        self.make_server(mcast_cfg(members={'MD1AAA': (IP_A, 10093)}))
        for p in (mock.patch.object(POPT_CFG, 'get_port_CFG_fm_id', side_effect=lambda i: dict(self.ports.get(i, {}))),
                  mock.patch.object(POPT_CFG, 'set_port_CFG_fm_id', side_effect=self._set_port)):
            p.start()
            self.addCleanup(p.stop)
        self.port_writes = 0

    def _set_port(self, port_id, cfg):
        self.port_writes += 1
        self.ports[port_id] = dict(cfg)
        return True

    def window(self, typed):
        gm = self.gm
        win = SimpleNamespace(_mcast=self.srv, _mcast_cfg=self.srv.get_mcast_cfgs(), _tab_list={},
                              _reg_new_user=var(True), _member_to_var=var('60'), _init_to_var=var('5'),
                              _dup_window_var=var(typed))
        win._tab_list = {0: SimpleNamespace(get_cfg_fm_vars=lambda: dict(
            win._mcast_cfg['mcast_ch_conf'][0], ch_members=['MD1AAA'], member_add_list={}))}
        win._get_config = lambda: gm.MulticastSettings._get_config(win)
        win._build_cfg = lambda: gm.MulticastSettings._build_cfg(win)
        return win

    def test_ok_writes_the_port_and_the_server_takes_it(self):
        win = self.window('7')
        mcast_writes = self.store.set_calls
        self.assertTrue(self.gm.MulticastSettings.save_config(win))
        self.assertEqual(self.ports[3]['parm_Multicast_anti_spam'], 7)
        self.assertEqual(self.srv._dup.window, 7.0)
        self.assertEqual(self.store.set_calls, mcast_writes)          # mcast_cfg itself unchanged

    def test_unchanged_writes_nothing(self):
        self.assertFalse(self.gm.MulticastSettings.save_config(self.window('2')))
        self.assertEqual(self.port_writes, 0)

    def test_zero_turns_the_filter_off(self):
        self.assertTrue(self.gm.MulticastSettings.save_config(self.window('0')))
        self.assertEqual(self.srv._dup.window, 0.0)

    def test_invalid_is_an_input_error(self):
        for typed in ('61', '-1', 'x', '1.5', ''):
            win = self.window(typed)
            self.assertFalse(self.gm.MulticastSettings.save_config(win), typed)
            self.assertEqual([e[0] for e in win.errors], ['parm_Multicast_anti_spam'], typed)
            self.assertEqual(self.port_writes, 0)

    def test_without_mcast_port_nothing_is_written(self):
        self.srv.del_mcast_port()
        self.assertFalse(self.gm.MulticastSettings.save_config(self.window('7')))
        self.assertEqual(self.port_writes, 0)

    def test_port_page_saving_last_keeps_the_value(self):
        """ DEV-GUI: pages save in _win_tab order (port before MCast); the port page saving after the MCast page
            (snapshot with the old value) must not undo it """
        snapshot = dict(self.ports[3])
        self.assertTrue(self.gm.MulticastSettings.save_config(self.window('9')))
        new, errors = port_model.collect(snapshot, port_model.form_from_cfg(snapshot),
                                         POPT_CFG.get_port_CFG_fm_id)
        self.assertEqual(errors, [])
        self.assertEqual(new['parm_Multicast_anti_spam'], 9)

    def test_port_page_without_live_config(self):
        """ new port never saved: port_cfg_of gives None / {} - the snapshot value stays """
        snapshot = dict(self.ports[3], parm_PortNr=5)
        for live in (None, {}):
            new, _errors = port_model.collect(snapshot, port_model.form_from_cfg(snapshot), lambda _i, v=live: v)
            self.assertEqual(new['parm_Multicast_anti_spam'], 2)
