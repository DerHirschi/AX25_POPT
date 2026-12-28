import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R73 S2 (GUI-2>KOORDINATION-246, SECURITY>KOORDINATION-593): the file area switches share_enabled,
share_upload_enabled and share_private_enabled of ft_cfg; SECURITY>FILETRANSFER-30: the same for the PACSAT
senders pb_tx_enabled / pb_req_enabled (their port lists: net only, shortening free) and share_yapp_ri;
PRIO 145 (B-0578): ftp_anon_enabled like a switch, ftp_pasv_ports net like the PACSAT ports and never taken from
a file (ports of this computer).
- Config import: a file may switch them off, never on (IMPORT_NEVER_SWITCHED_ON).
- Net admin (N172): turning one on needs the step-up 'switch' and sends a notice; turning it off is always free
  (CLOSE_ALWAYS); rx_dir stays a path of this computer (remote_system). Counter checks in every test.
"""
import copy
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core.ui_port import net_admin, secret_gate
from core.ui_port.commands import CommandRefused
from unittest import mock

import test_ui_port_net_admin_r69 as NA

SWITCHES = ('share_enabled', 'share_upload_enabled', 'share_private_enabled', 'share_yapp_ri', 'pb_tx_enabled',
            'pb_req_enabled', 'ftp_anon_enabled', 'ftp_plain_enabled', 'ftp_lan_enabled')
PORTS = ('pb_tx_ports', 'pb_req_ports', 'ftp_pasv_ports')


def _section_of(key):
    return next((name for name, keys in T.SECTIONS.items() if key in keys), None)


class TestImport(TmpDataDirMixin, unittest.TestCase):
    def doc(self, cfg, **values):
        section = _section_of('ft_cfg')
        doc = T.build_export(cfg, sections=[section], strip_addresses=False)
        doc['sections'][section]['ft_cfg'].update(values)
        return doc

    def stored(self, cfg):
        return cfg.get_ft_cfg()

    def test_file_never_switches_on(self):
        cfg = Main_CFG()
        ft = cfg.get_ft_cfg()
        ft.update({k: False for k in SWITCHES})
        cfg.set_ft_cfg(ft)
        T.apply_import(cfg, self.doc(cfg, **{k: True for k in SWITCHES}), backup=False)
        for key in SWITCHES:
            self.assertIs(self.stored(cfg).get(key), False, key)

    def test_file_switches_off_and_keeps_on(self):
        for value in (False, True):
            with self.subTest(file=value):
                cfg = Main_CFG()
                ft = cfg.get_ft_cfg()
                ft.update({k: True for k in SWITCHES})
                cfg.set_ft_cfg(ft)
                T.apply_import(cfg, self.doc(cfg, **{k: value for k in SWITCHES}), backup=False)
                for key in SWITCHES:
                    self.assertIs(self.stored(cfg).get(key), value, key)

    def test_listed(self):
        self.assertEqual({path[0] for path in T.IMPORT_NEVER_SWITCHED_ON['ft_cfg']}, set(SWITCHES))

    def test_ftp_data_ports_stay_local(self):
        cfg = Main_CFG()
        ft = cfg.get_ft_cfg()
        ft['ftp_pasv_ports'] = [10094, 10095]
        cfg.set_ft_cfg(ft)
        T.apply_import(cfg, self.doc(cfg, ftp_pasv_ports=[22, 10096]), backup=False)
        self.assertEqual(self.stored(cfg)['ftp_pasv_ports'], [10094, 10095])
        T.apply_import(cfg, self.doc(cfg, ftp_call_kb_per_hour=99), backup=False)
        self.assertEqual(self.stored(cfg)['ftp_call_kb_per_hour'], 99, 'counter check: a limit comes from the file')

    def test_ftp_lan_address_and_port_stay_local(self):
        """ F5 (B-0580): a file never points the LAN way to another address or port """
        cfg = Main_CFG()
        ft = cfg.get_ft_cfg()
        ft.update(ftp_lan_bind='192.168.1.5', ftp_lan_port=10093)
        cfg.set_ft_cfg(ft)
        T.apply_import(cfg, self.doc(cfg, ftp_lan_bind='0.0.0.0', ftp_lan_port=2121), backup=False)
        self.assertEqual((self.stored(cfg)['ftp_lan_bind'], self.stored(cfg)['ftp_lan_port']),
                         ('192.168.1.5', 10093))


class TestNet(NA.Base):
    def setUp(self):
        super().setUp()
        self.stored = {'ft_cfg': dict({k: False for k in SWITCHES}, rx_dir='/home/md1abc/ft', auto_accept=False,
                                      pb_tx_ports=[0], pb_req_ports=[0, 1], ftp_pasv_ports=[0, 1])}
        p = mock.patch.object(net_admin, '_stored', lambda area: self.stored.get(area, {}))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})

    def value(self, **change):
        v = copy.deepcopy(self.stored['ft_cfg'])
        v.update(change)
        return v

    def test_on_needs_step_up_and_notice(self):
        for key in SWITCHES:
            with self.subTest(key=key):
                self.step_up(True)
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.set, area='ft_cfg', value=self.value(**{key: True}))
                self.step_up(False)                         # gui.step_up off: allowed, the notice comes
                self.sec.notice.reset_mock()
                self.adm.call(self.set, area='ft_cfg', value=self.value(**{key: True}))
                self.run_jobs()
                (notice,) = self.notices('remote_endpoint')
                self.assertIn(f'ft_cfg.{key}', notice.kwargs['text'])

    def test_off_and_unchanged_are_free(self):
        """ counter check: switching off, sending back the same values and another field need nothing """
        self.step_up(True)
        self.stored['ft_cfg'].update({k: True for k in SWITCHES})
        for value in (self.value(**{k: False for k in SWITCHES}), self.value(), self.value(auto_accept=True)):
            self.adm.call(self.set, area='ft_cfg', value=value)
            self.run_jobs()
        self.assertEqual(len(self.ran), 3)
        self.assertEqual(self.notices('remote_endpoint'), [])

    def test_lan_way_and_dele_from_the_net(self):
        """ F5 / F6 (B-0580): LAN address, port and DELE on need the step-up; DELE off is free """
        self.stored['ft_cfg'].update(ftp_lan_bind='127.0.0.1', ftp_lan_port=0, ftp_dele_enabled=False)
        self.step_up(True)
        for change in (dict(ftp_lan_bind='192.168.1.5'), dict(ftp_lan_port=10093), dict(ftp_dele_enabled=True)):
            with self.subTest(change=change):
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.set, area='ft_cfg', value=self.value(**change))
        self.stored['ft_cfg']['ftp_dele_enabled'] = True
        self.adm.call(self.set, area='ft_cfg', value=self.value(ftp_dele_enabled=False))
        self.run_jobs()
        self.assertEqual(len(self.ran), 1, 'counter check: DELE off needs nothing')

    def test_ports_need_step_up_to_grow(self):
        for key in PORTS:
            with self.subTest(key=key):
                self.step_up(True)
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.set, area='ft_cfg', value=self.value(**{key: [0, 1, 2]}))
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.set, area='ft_cfg', value=self.value(**{key: [3]}), )     # another port
                self.ran.clear()
                self.adm.call(self.set, area='ft_cfg', value=self.value(**{key: []}))           # counter: fewer
                self.run_jobs()
                self.assertEqual(len(self.ran), 1)

    def test_import_keeps_the_port_lists(self):
        """ a list is no switch: the file brings its PACSAT ports, without the switch they do nothing """
        self.assertNotIn(('pb_tx_ports',), T.IMPORT_NEVER_SWITCHED_ON['ft_cfg'])
        self.assertNotIn(('pb_tx_ports',), T.IMPORT_LOCAL_PATHS['ft_cfg'])

    def test_rx_dir_stays_a_file_field(self):
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call(self.set, area='ft_cfg', value=self.value(rx_dir='/tmp/other'))
        self.assertEqual(net_admin.cfg_hits('ft_cfg', self.stored['ft_cfg'], self.value(rx_dir='/tmp/x')),
                         (['rx_dir'], []))
        self.assertEqual(net_admin.cfg_hits('ft_cfg', self.stored['ft_cfg'], self.value(share_enabled=True)),
                         ([], ['share_enabled']))

    def test_local_gui_unchanged(self):
        self.step_up(True)
        self.loc.call(self.set, area='ft_cfg', value=self.value(**{k: True for k in SWITCHES}))
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)


if __name__ == '__main__':
    unittest.main()
