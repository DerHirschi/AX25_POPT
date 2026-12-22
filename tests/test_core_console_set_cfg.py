import cli  # noqa: F401  (import order: avoids circular imports)
"""
R43 --set-cfg PATH VALUE / --get-cfg PATH (gap list LUECKEN_CONFIG_KANDIDAT, KOORDINATION>CONFIG-53, CORE>CONFIG-26,
CLI>CONFIG-14): one setting without a field of its own, checked by the schema; never a local only section, runtime
data, a secret or a local field (listener, program, path). Example values only (MD<n>xxx, 192.0.2.x, 10093).
"""
import os
import tempfile
import unittest
from unittest import mock

from cfg.default_config import getNew_port_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from core import console_cfg as C


def _port(cfg, port_id=0):
    port = getNew_port_cfg()
    port.update(parm_PortNr=port_id, parm_PortName='AXIP', parm_PortTyp='AXIP', parm_PortParm=('192.0.2.10', 10093),
                parm_StationCalls=['MD1ABC'])
    assert cfg.set_port_CFG_fm_id(port_id, port)


class _Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        _port(self.cfg)
        self.lines, self.audit = [], []
        patcher = mock.patch.object(C, '_audit_fnc', return_value=lambda *a, **k: self.audit.append((a, k)) or True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.cfg.close_saves(timeout=30)
        super().tearDown()

    def set(self, path, value, dry_run=False):
        self.lines = []
        return C.set_cfg(self.cfg, path, value, dry_run=dry_run, out=self.lines.append)

    def get(self, path):
        self.lines = []
        return C.get_cfg(self.cfg, path, out=self.lines.append)


class SetCfg(_Base):

    def test_int_of_a_section(self):
        old = self.cfg.get_CFG_by_key('net_inventory')['keep_link_d']
        self.assertEqual(self.set('net_inventory.keep_link_d', '365'), C.EXIT_OK, self.lines)
        self.assertEqual(self.cfg.get_CFG_by_key('net_inventory')['keep_link_d'], 365)
        self.assertEqual(self.lines, [f'net_inventory.keep_link_d: {old} -> 365 - takes effect with the next PoPT start'])
        (args, kw), = self.audit
        self.assertEqual(args[:2], ('console', 'cfg_set'))
        self.assertEqual((kw['by'], kw['path'], kw['old'], kw['new']), ('console', 'net_inventory.keep_link_d',
                                                                       str(old), '365'))
        fresh = Main_CFG()                              # written to the file
        self.assertEqual(fresh.get_CFG_by_key('net_inventory')['keep_link_d'], 365)

    def test_port_field_and_bool_words(self):
        self.assertEqual(self.set('port_cfgs.0.parm_axip_watch', 'off'), C.EXIT_OK, self.lines)
        self.assertIs(self.cfg.get_port_CFG_fm_id(0)['parm_axip_watch'], False)
        self.assertEqual(self.set('port_cfgs.0.parm_axip_watch', 'yes'), C.EXIT_OK, self.lines)
        self.assertIs(Main_CFG().get_port_CFG_fm_id(0)['parm_axip_watch'], True)    # port file written

    def test_dry_run_writes_nothing(self):
        before = self.cfg.get_CFG_by_key('net_inventory')['keep_link_d']
        self.assertEqual(self.set('net_inventory.keep_link_d', '42', dry_run=True), C.EXIT_OK)
        self.assertEqual(self.lines, [f'Dry run: net_inventory.keep_link_d: {before} -> 42. Nothing changed.'])
        self.assertEqual(self.cfg.get_CFG_by_key('net_inventory')['keep_link_d'], before)
        self.assertEqual(self.audit, [])

    def test_invalid_values_rc2(self):
        for path, value, hint in (('net_inventory.keep_link_d', 'abc', 'Links'),
                                  ('net_inventory.keep_link_d', '99999', '3650'),
                                  ('port_cfgs.0.parm_axip_watch', 'maybe', 'on or off'),
                                  ('planner_cfg.catchup', 'always', 'none, once')):
            with self.subTest(path=path, value=value):
                before = C._section_value(self.cfg, path.split('.')[0])
                self.assertEqual(self.set(path, value), C.EXIT_ERROR)
                self.assertIn('not changed', self.lines[0])
                self.assertIn(hint, self.lines[0])
                self.assertEqual(C._section_value(self.cfg, path.split('.')[0]), before)
        self.assertEqual(self.audit, [])

    def test_refused_paths(self):
        for path, hint in (('web.sys.port', 'local only'),            # LOCAL_ONLY section
                           ('security.enabled', 'local only'),
                           ('planner_cfg.cmd_enabled', 'local field'),     # LOCAL_FIELDS
                           ('mcast_cfg.mcast_fixed_add', 'local field'),
                           ('aprs_ais.ais_pass', 'secret'),
                           ('no_such.key', 'no settings field'),
                           ('port_cfgs.7.parm_axip_watch', 'does not exist')):
            with self.subTest(path=path):
                self.assertEqual(self.set(path, '1'), C.EXIT_ERROR, self.lines)
                self.assertIn(hint, self.lines[0])
        self.assertEqual(self.audit, [])

    def test_strict_path_and_value(self):
        # SECURITY>CONFIG-26 SOLL 5/6
        for path, value, hint in (('net_inventory..keep_link_d', '1', 'a path is'),
                                  ('net_inventory.keep link', '1', 'a path is'),
                                  ('net_inventory', '1', 'a path is'),
                                  ('port_cfgs.0.parm_no_such_key', '1', ''),
                                  ('aprs_ais.aprs_msg_path', 'WIDE1-1\nX', 'control characters'),
                                  ('aprs_ais.aprs_msg_path', 'W' * 5000, 'longer than 4096')):
            with self.subTest(path=path):
                self.assertEqual(self.set(path, value), C.EXIT_ERROR, self.lines)
                self.assertIn(hint, self.lines[0])
        self.assertEqual(self.audit, [])

    def test_no_new_entries(self):
        net = self.cfg.get_CFG_by_key('net_inventory')
        del net['keep_link_d']
        self.cfg.set_CFG_by_key('net_inventory', net)
        self.assertEqual(self.set('net_inventory.keep_link_d', '3'), C.EXIT_ERROR)
        self.assertIn('only existing settings', self.lines[0])
        self.assertNotIn('keep_link_d', self.cfg.get_CFG_by_key('net_inventory'))

    def test_opening_warns_and_is_in_the_audit(self):
        # SECURITY>CONFIG-26 MUSS 2: a guest switch going on (and the dry run writes no audit, MUSS 3)
        self.assertEqual(self.set('bbs_main.guest_sp_sysop', 'off'), C.EXIT_OK, self.lines)
        self.audit.clear()
        self.assertEqual(self.set('bbs_main.guest_sp_sysop', 'on', dry_run=True), C.EXIT_OK)
        self.assertIn('WARNING: Switched on: bbs_main.guest_sp_sysop', self.lines)
        self.assertEqual(self.audit, [])
        self.assertEqual(self.set('bbs_main.guest_sp_sysop', 'on'), C.EXIT_OK)
        self.assertIn('WARNING: Switched on: bbs_main.guest_sp_sysop', self.lines)
        (_args, kw), = self.audit
        self.assertEqual(kw['opening'], 1)
        self.audit.clear()
        self.assertEqual(self.set('net_inventory.keep_link_d', '11'), C.EXIT_OK)
        self.assertEqual(self.audit[0][1]['opening'], 0)

    def test_block_list_shortened_warns(self):
        bbs = self.cfg.get_CFG_by_key('bbs_main')
        bbs['fwdneg_block'] = ['MD2BBS', 'MD3BBS']
        self.cfg.set_CFG_by_key('bbs_main', bbs)
        self.assertEqual(self.set('bbs_main.fwdneg_block', 'MD2BBS', dry_run=True), C.EXIT_OK, self.lines)
        self.assertIn('WARNING: Protection list shortened: bbs_main.fwdneg_block (-1)', self.lines)
        self.assertEqual(self.set('bbs_main.fwdneg_block', 'MD2BBS,MD3BBS,MD4BBS', dry_run=True), C.EXIT_OK)
        self.assertFalse([line for line in self.lines if line.startswith('WARNING')], self.lines)

    def test_text_field_stays_text(self):
        # CLI>CONFIG-14 point 5: the type comes from the schema, not from the look of the value
        self.assertEqual(self.set('aprs_ais.aprs_msg_path', 'WIDE1-1'), C.EXIT_OK, self.lines)
        self.assertEqual(self.cfg.get_CFG_by_key('aprs_ais')['aprs_msg_path'], 'WIDE1-1')

    def test_list_value(self):
        entry = {'type': 'list'}
        self.assertEqual(C.parse_value(entry, '1, 2,3'), ['1', '2', '3'])
        self.assertEqual(C.parse_value(entry, '["a", "b"]'), ['a', 'b'])
        self.assertEqual(C.parse_value(entry, ''), [])
        with self.assertRaises(ValueError):
            C.parse_value(entry, '[1,')
        self.assertEqual(C.parse_value({'type': 'int'}, '[1]'), '[1]')

    def test_unchanged_writes_nothing(self):
        value = self.cfg.get_CFG_by_key('net_inventory')['keep_link_d']
        self.assertEqual(self.set('net_inventory.keep_link_d', str(value)), C.EXIT_OK)
        self.assertIn('unchanged, nothing written', self.lines[0])
        self.assertEqual(self.audit, [])

    def test_not_writable_rc2(self):
        with mock.patch.object(C, 'check_writable', return_value='data is not writable'):
            self.assertEqual(self.set('net_inventory.keep_link_d', '17'), C.EXIT_ERROR)
        self.assertIn('data is not writable', self.lines[0])
        self.assertNotEqual(self.cfg.get_CFG_by_key('net_inventory')['keep_link_d'], 17)

    def test_no_secret_settable(self):
        from cfg import cfg_schema
        secrets = [e['path'] for e in cfg_schema.SCHEMA if e['secret']]
        self.assertTrue(secrets)
        for path in secrets:
            self.assertTrue(C.set_refused(path.replace('*', '0')), path)


class GetCfg(_Base):

    def test_value_and_label(self):
        self.assertEqual(self.get('port_cfgs.0.parm_axip_watch'), C.EXIT_OK)
        self.assertTrue(self.lines[0].startswith('port_cfgs.0.parm_axip_watch = '), self.lines)
        self.assertIn('(bool', self.lines[1])

    def test_secrets_masked_in_lists(self):
        # SECURITY>CONFIG-26 MUSS 4: also in lists of dicts below a subtree
        self.assertEqual(C._masked({'a': [{'password': 'x1', 'n': 1}], 'token': 'y2', 'empty_pass': ''}),
                         {'a': [{'password': '***', 'n': 1}], 'token': '***', 'empty_pass': ''})

    def test_secrets_masked(self):
        aprs = self.cfg.get_CFG_by_key('aprs_ais')
        aprs['ais_pass'] = '12345'
        self.cfg.set_CFG_by_key('aprs_ais', aprs)
        self.assertEqual(self.get('aprs_ais'), C.EXIT_OK)
        self.assertNotIn('12345', '\n'.join(self.lines))
        self.assertIn('***', self.lines[0])
        self.assertEqual(self.get('aprs_ais.ais_pass'), C.EXIT_OK)
        self.assertEqual(self.lines[0], 'aprs_ais.ais_pass = "***"')

    def test_local_only_readable_but_marked(self):
        self.assertEqual(self.get('web.sys.port'), C.EXIT_OK)
        self.assertIn('not settable here', self.lines[1])

    def test_unknown_rc2(self):
        for path in ('no_such', 'port_cfgs.9', 'mh_cfg.nope', ''):
            with self.subTest(path=path):
                self.assertEqual(self.get(path), C.EXIT_ERROR)


class EndToEnd(unittest.TestCase):
    """ the real PoPT.py: rc, the instance lock (PoPT running -> rc 2), nothing written then """

    def test_set_get_and_lock(self):
        from test_core_console_cfg import SETUP, MAIN, _run
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(_run(SETUP, tmp).returncode, 0)
            res = _run(MAIN, tmp, ['--set-cfg', 'net_inventory.keep_link_d', '123'])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn('-> 123', res.stdout)
            res = _run(MAIN, tmp, ['--get-cfg', 'net_inventory.keep_link_d'])
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            self.assertIn('net_inventory.keep_link_d = 123', res.stdout)
            res = _run(MAIN, tmp, ['--set-cfg', 'web.sys.port', '10093'])
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            from core.instance_lock import InstanceLock, LOCK_FILE
            lock = InstanceLock(path=os.path.join(tmp, 'data', LOCK_FILE))
            self.assertTrue(lock.acquire())
            try:
                res = _run(MAIN, tmp, ['--set-cfg', 'net_inventory.keep_link_d', '7'])
            finally:
                lock.release()
            self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
            res = _run(MAIN, tmp, ['--get-cfg', 'net_inventory.keep_link_d'])
            self.assertIn('= 123', res.stdout)


if __name__ == '__main__':
    unittest.main()
