"""
P159 step 3 (KOORDINATION>WEB-49/50, SECURITY>KOORDINATION-716): config area station_info - which access the CLI
command MAP shows to other users. Fail closed (default home network only), addr only in the pub_addr form, widened()
for the net admin rule (MUSS 2), the audit without the address, never exported or imported.
Host names under example.org, ports from 10093.
"""
import unittest
from unittest import mock

from cfg import station_info_cfg as si
from cfg_tmpdir import TmpDataDirMixin


def area(**access):
    return {'access': access}


class TestNormalize(unittest.TestCase):

    def test_default_is_empty(self):
        self.assertEqual(si.getNew_station_info_cfg(), {'access': {}})
        for raw in (None, {}, [], 'x', {'access': None}, {'access': []}):
            with self.subTest(raw=raw):
                self.assertEqual(si.normalize_station_info_cfg(raw), {'access': {}})

    def test_known_keys_only(self):
        raw = area(**{'tnport_3': {'public': True}, 'web_bbs': {'public': True, 'addr': 'BBS.example.org'},
                      'web_evil': {'public': True}, 'tnport_x': {'public': True}, 'nrip_web_bbs': {'public': True},
                      'nrip_tn_3': {'public': True}, 'mail_pop3': 'yes'})
        self.assertEqual(si.normalize_station_info_cfg(raw), area(**{
            'nrip_tn_3': {'public': True, 'addr': ''}, 'nrip_web_bbs': {'public': True, 'addr': ''},
            'tnport_3': {'public': True, 'addr': ''}, 'web_bbs': {'public': True, 'addr': 'bbs.example.org'}}))

    def test_public_only_if_true(self):
        for value in (1, 'yes', 'True', None, [True]):
            with self.subTest(value=value):
                self.assertEqual(si.normalize_station_info_cfg(area(**{'web_bbs': {'public': value}})), area())

    def test_bad_addr_is_dropped(self):
        for addr in ('192.168.7.3', '10.0.0.5:10093', 'localhost', 'x' * 90 + '.org', 5, None):
            with self.subTest(addr=addr):
                out = si.normalize_station_info_cfg(area(**{'web_bbs': {'public': True, 'addr': addr}}))
                self.assertEqual(out, area(**{'web_bbs': {'public': True, 'addr': ''}}))

    def test_address_without_public_kept(self):
        """ the sysop may prepare an address and switch on later """
        out = si.normalize_station_info_cfg(area(**{'web_bbs': {'public': False, 'addr': 'bbs.example.org'}}))
        self.assertEqual(out, area(**{'web_bbs': {'public': False, 'addr': 'bbs.example.org'}}))

    def test_access_max(self):
        raw = area(**{'tnport_{}'.format(i): {'public': True} for i in range(100)})
        self.assertEqual(len(si.normalize_station_info_cfg(raw)['access']), si.ACCESS_MAX)


class TestKeys(unittest.TestCase):

    def test_no_key_is_an_address_or_secret_name(self):
        """ else a remote read (cfg.get) gives the whole entry as '***' (core/ui_port/leaks) """
        from core.ui_port.leaks import ADDR_KEY, SECRET_KEY
        keys = [key for key, _label in si.ACCESS_LABELS] + ['tnport_3', 'axport_12', 'mcast_4', 'nrip_tn_3',
                                                           'nrip_web_bbs', 'nrip_pop3']
        for key in keys + ['access', 'public']:
            with self.subTest(key=key):
                self.assertIsNone(ADDR_KEY.search(key))
                self.assertIsNone(SECRET_KEY.search(key))
        for key in keys[len(si.ACCESS_LABELS):]:
            with self.subTest(key=key):
                self.assertTrue(si.KEY_RE.match(key))

    def test_ip_key_and_label(self):
        self.assertEqual(si.ip_key('telnet.3'), 'nrip_tn_3')
        self.assertEqual(si.ip_key('web.bbs'), 'nrip_web_bbs')
        self.assertEqual(si.access_label('nrip_tn_3'), 'NET/ROM IP telnet.3')
        self.assertEqual(si.access_label('axport_12'), 'AXIP [12]')


class TestWidened(unittest.TestCase):
    OLD = area(**{'web_bbs': {'public': True, 'addr': 'bbs.example.org'}, 'tnport_3': {'public': False, 'addr': ''}})

    def test_no_change_and_narrowing_are_free(self):
        self.assertEqual(si.widened(self.OLD, self.OLD), [])
        self.assertEqual(si.widened(self.OLD, area()), [])
        self.assertEqual(si.widened(self.OLD, area(**{'web_bbs': {'public': False, 'addr': 'bbs.example.org'}})), [])
        self.assertEqual(si.widened(self.OLD, area(**{'web_bbs': {'public': True, 'addr': ''}})), [])

    def test_public_on(self):
        new = area(**{'web_bbs': {'public': True, 'addr': 'bbs.example.org'}, 'tnport_3': {'public': True}})
        self.assertEqual(si.widened(self.OLD, new), ['station_info.access.tnport_3.public'])

    def test_addr_new_or_changed(self):
        new = area(**{'web_bbs': {'public': True, 'addr': 'web.example.org'},
                      'tnport_3': {'public': False, 'addr': 'telnet.example.org:10094'}})
        self.assertEqual(si.widened(self.OLD, new), ['station_info.access.tnport_3.addr',
                                                     'station_info.access.web_bbs.addr'])

    def test_redacted_addr_is_unchanged(self):
        new = area(**{'web_bbs': {'public': True, 'addr': '***'}})
        self.assertEqual(si.widened(self.OLD, new), [])
        self.assertEqual(si.keep_addr(self.OLD, new)['access']['web_bbs']['addr'], 'bbs.example.org')
        self.assertEqual(si.keep_addr(area(), new)['access']['web_bbs']['addr'], '')

    def test_unknown_keys_count_as_widening(self):
        cases = (({'access': {}, 'extra': 1}, 'station_info.extra'),
                 (area(**{'web_evil': {'public': False}}), 'station_info.access.web_evil'),
                 (area(**{'web_bbs': {'public': True, 'addr': 'bbs.example.org', 'x': 1}}),
                  'station_info.access.web_bbs.x'),
                 (area(**{'web_bbs': {'public': 'yes'}}), 'station_info.access.web_bbs.public'),
                 (area(**{'web_bbs': {'addr': 5}}), 'station_info.access.web_bbs.addr'),
                 ({'access': []}, 'station_info.access'),
                 ('x', 'station_info'))
        for new, path in cases:
            with self.subTest(new=new):
                self.assertIn(path, si.widened(self.OLD, new))

    def test_never_raises(self):
        with mock.patch.object(si, 'normalize_station_info_cfg', side_effect=RuntimeError):
            self.assertEqual(si.widened(self.OLD, self.OLD), ['station_info'])


class TestAudit(unittest.TestCase):

    def test_lines_never_hold_the_address(self):
        old = area(**{'web_bbs': {'public': True, 'addr': 'bbs.example.org'}})
        new = area(**{'tnport_3': {'public': True, 'addr': 'telnet.example.org:10094'}})
        lines = si.audit_lines(old, new)
        self.assertEqual(lines, [('tnport_3', 'public on'), ('tnport_3', 'addr set'),
                                 ('web_bbs', 'public off'), ('web_bbs', 'addr cleared')])
        self.assertNotIn('example', repr(lines))

    def test_no_change_no_line(self):
        self.assertEqual(si.audit_lines(area(), area()), [])


class TestMainCfg(TmpDataDirMixin, unittest.TestCase):

    def test_old_config_shows_nothing(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        cfg._config.pop('station_info', None)
        self.assertEqual(cfg.get_station_info_cfg(), {'access': {}})

    def test_set_normalizes_and_audits(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        sec = mock.MagicMock()
        with mock.patch('core.security.get_security', return_value=sec):
            cfg.set_station_info_cfg(area(**{'web_bbs': {'public': True, 'addr': 'BBS.example.org:10093'},
                                             'web_evil': {'public': True}}))
        self.assertEqual(cfg.get_station_info_cfg(), area(**{'web_bbs': {'public': True,
                                                                         'addr': 'bbs.example.org:10093'}}))
        calls = [c.kwargs for c in sec.audit.call_args_list]
        self.assertEqual(calls, [{'access': 'web_bbs', 'change': 'public on'},
                                 {'access': 'web_bbs', 'change': 'addr set'}])
        self.assertNotIn('example', repr(sec.audit.call_args_list))

    def test_audit_error_keeps_the_setting(self):
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        with mock.patch('core.security.get_security', side_effect=RuntimeError):
            with self.assertLogs('PoPT', 'WARNING'):
                cfg.set_station_info_cfg(area(**{'web_bbs': {'public': True}}))
        self.assertTrue(cfg.get_station_info_cfg()['access']['web_bbs']['public'])

    def test_mirror_setter(self):
        from cfg import cfg_mirror
        self.assertEqual(cfg_mirror.AREA_SETTERS['station_info'], 'set_station_info_cfg')


class TestTransfer(TmpDataDirMixin, unittest.TestCase):

    def test_never_exported(self):
        from cfg import cfg_transfer as T
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        with mock.patch('core.security.get_security'):
            cfg.set_station_info_cfg(area(**{'web_bbs': {'public': True, 'addr': 'bbs.example.org'}}))
        data = T.build_export(cfg, ['general'], with_secrets=False, strip_addresses=False)
        self.assertNotIn('bbs.example.org', repr(data))
        self.assertNotIn("'access'", repr(data.get('sections', data).get('general', {}).get('station_info', {})))

    def test_never_imported(self):
        from cfg import cfg_transfer as T
        cfg = mock.MagicMock()
        cfg.get_CFG_by_key.return_value = {}
        T._write_section(cfg, 'general', {'station_info': area(**{'web_bbs': {'public': True}})})
        cfg.set_station_info_cfg.assert_not_called()
        self.assertNotIn('station_info', [c.args[0] for c in cfg.set_CFG_by_key.call_args_list if c.args])


class TestSchema(unittest.TestCase):

    def test_addr_max_matches(self):
        from cfg.schema import station_info as schema
        self.assertEqual(schema.ADDR_MAX, si.ADDR_MAX)

    def test_entries(self):
        from cfg import cfg_schema
        for path in ('station_info.access.web_bbs.public', 'station_info.access.tnport_3.addr'):
            with self.subTest(path=path):
                self.assertIsNotNone(cfg_schema.find(path))


if __name__ == '__main__':
    unittest.main()
