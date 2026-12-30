"""Lücken-Audit R42 H4 (KOORDINATION>BBS-57): a forward partner over AXIP had no way without the GUI
(axip_add is a LOCAL_FIELD, the import never takes it). bbs/bbs_console_partner.py sets it from the console.
Addresses from RFC 5737, ports 10093+n, calls invented (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import copy
import os
import subprocess
import sys
import unittest
from unittest import mock

from log_assert import assert_no_logs

from bbs import bbs_console_partner as bcp
from cfg.default_config import getNew_BBS_cfg


class FakeCfg:
    def __init__(self, ports=None, bbs=None):
        self.ports = ports if ports is not None else {0: {'parm_PortTyp': 'AXIP'}, 1: {'parm_PortTyp': 'KISSSER'}}
        self.bbs = bbs if bbs is not None else dict(getNew_BBS_cfg(), user='MD2BBS')
        self.saved = 0

    def get_port_CFGs(self):
        return self.ports

    def get_stat_CFG_keys(self):
        return ['MD2ABC']

    def get_BBS_cfg(self):
        return copy.deepcopy(self.bbs)

    def set_BBS_cfg(self, cfg):
        self.bbs = dict(cfg)

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class _Watch:
    missing = []
    unchanged = []          # KOORDINATION>CORE-249: the same bytes already (S4)

    def __init__(self, _paths, _cfg=None):
        pass

    def not_written(self):
        return list(self.missing)


class Base(unittest.TestCase):

    def setUp(self):
        self.out = []
        _Watch.missing = []
        for target, value in (('check_writable', lambda: ''), ('FileWatch', _Watch)):
            patcher = mock.patch.object(bcp, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.audit = mock.patch.object(bcp, '_audit').start()
        self.addCleanup(mock.patch.stopall)

    def run_spec(self, cfg, spec):
        return bcp.run_bbs_partner(cfg, spec, out=self.out.append)


class AddAndChange(Base):

    def test_add_axip_partner(self):
        cfg = FakeCfg()
        with assert_no_logs(self, level='ERROR'):
            self.assertEqual(self.run_spec(cfg, 'md3bbs,0,192.0.2.10,10094'), bcp.EXIT_OK)
        entry = cfg.bbs['fwd_bbs_cfg']['MD3BBS']
        self.assertEqual((entry['port_id'], tuple(entry['axip_add']), entry['dest_call'], entry['fwd_mode']),
                         (0, ('192.0.2.10', 10094), 'MD3BBS', 'AUTO'))
        self.assertNotIn('NOCALL', cfg.bbs['fwd_bbs_cfg'])
        self.assertEqual(cfg.saved, 1)
        self.audit.assert_called_once()
        self.assertEqual(self.audit.call_args[0][1:], ('MD3BBS', 0, True, True))

    def test_change_keeps_other_fields(self):
        bbs = dict(getNew_BBS_cfg(), user='MD2BBS')
        bbs['fwd_bbs_cfg'] = {'MD3BBS': dict(dest_call='MD3BBS-1', port_id=1, regio='#AB.DEU.EU',
                                             via_calls=['MD4DIG'], axip_add=('', 0), fwd_mode='FBB')}
        cfg = FakeCfg(bbs=bbs)
        self.assertEqual(self.run_spec(cfg, 'MD3BBS,0,198.51.100.7,10095'), bcp.EXIT_OK)
        entry = cfg.bbs['fwd_bbs_cfg']['MD3BBS']
        self.assertEqual((entry['dest_call'], entry['regio'], entry['via_calls'], entry['fwd_mode']),
                         ('MD3BBS-1', '#AB.DEU.EU', ['MD4DIG'], 'FBB'))
        self.assertEqual(tuple(entry['axip_add']), ('198.51.100.7', 10095))
        self.assertEqual(self.audit.call_args[0][4], False)          # not new

    def test_radio_port_without_address(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_spec(cfg, 'MD3BBS,1'), bcp.EXIT_OK)
        self.assertEqual(cfg.bbs['fwd_bbs_cfg']['MD3BBS']['port_id'], 1)

    def test_host_name(self):
        cfg = FakeCfg()
        self.assertEqual(self.run_spec(cfg, 'MD3BBS,0,box.example.net,10094'), bcp.EXIT_OK)

    def test_self_loop_warned_not_refused(self):
        # R48 (BBS-74): 127.0.0.1 with our own AXIP port is set (the sysop decides) but warned as a loop
        cfg = FakeCfg(ports={0: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093)},
                             1: {'parm_PortTyp': 'KISSSER'}})
        self.assertEqual(self.run_spec(cfg, 'MD3BBS,0,127.0.0.1,10093'), bcp.EXIT_OK)
        warn = [line for line in self.out if line.startswith('Warning:')]
        self.assertEqual(len(warn), 1, self.out)
        self.assertIn('127.0.0.1:10093', warn[0])
        self.assertIn('loop', warn[0])
        self.out.clear()
        self.assertEqual(self.run_spec(cfg, 'MD3BBS,0,192.0.2.10,10094'), bcp.EXIT_OK)
        self.assertFalse([line for line in self.out if line.startswith('Warning:')], self.out)


class Refused(Base):

    def refused(self, spec, cfg=None):
        cfg = cfg or FakeCfg()
        before = copy.deepcopy(cfg.bbs)
        self.assertEqual(self.run_spec(cfg, spec), bcp.EXIT_ERROR, spec)
        self.assertEqual(cfg.bbs, before, spec)
        self.assertEqual(cfg.saved, 0, spec)
        self.audit.assert_not_called()
        self.assertTrue(self.out and self.out[-1].startswith('Partner not set'), self.out)

    def test_bad_addresses(self):
        for host in ('0.0.0.0', '::', '255.255.255.255', '224.0.0.1', 'http://x', 'a b', 'host:10094', '1.2.3'):
            with self.subTest(host=host):
                self.out.clear()
                self.refused(f'MD3BBS,0,{host},10094')

    def test_bad_specs(self):
        for spec in ('', 'MD3BBS', 'MD3BBS,0,192.0.2.10', 'MD3BBS-2,0,192.0.2.10,10094', '12/34,0,192.0.2.10,10094',
                     'MD3BBS,x,192.0.2.10,10094', 'MD3BBS,0,192.0.2.10,0', 'MD3BBS,0,192.0.2.10,70000',
                     'MD3BBS,7,192.0.2.10,10094',           # no such port
                     'MD3BBS,0',                            # AXIP port needs the address
                     'MD3BBS,1,192.0.2.10,10094',           # radio port has none
                     'MD2BBS,0,192.0.2.10,10094',           # own BBS call
                     'MD2ABC,0,192.0.2.10,10094'):          # own station call
            with self.subTest(spec=spec):
                self.out.clear()
                self.refused(spec)

    def test_not_written_restores(self):
        cfg = FakeCfg()
        before = copy.deepcopy(cfg.bbs)
        _Watch.missing = ['data/popt_cfg.popt']
        with self.assertLogs(bcp.logger, level='ERROR'):
            self.assertEqual(self.run_spec(cfg, 'MD3BBS,0,192.0.2.10,10094'), bcp.EXIT_ERROR)
        self.assertEqual(cfg.bbs, before)
        self.audit.assert_not_called()

    def test_not_writable(self):
        cfg = FakeCfg()
        with mock.patch.object(bcp, 'check_writable', lambda: 'data/ is read-only'):
            self.refused('MD3BBS,0,192.0.2.10,10094', cfg)


class Audit(unittest.TestCase):

    def test_audit_line_offline(self):
        """ CORE>BBS-11: no engine at the console (NullSecurity): the line goes through audit_offline """
        with mock.patch('core.security.audit_file.audit_offline', return_value=True) as off:
            self.assertTrue(bcp._audit('opuser', 'MD3BBS', 0, True, True))
        off.assert_called_once_with('bbs_partner', 'set', call='opuser', by='console', partner='MD3BBS', port=0,
                                    axip=True, new=True)

    def test_audit_written_to_archive(self):
        import json
        import tempfile
        from core.security import audit_file
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(audit_file, 'default_path', return_value=tmp):
                self.assertTrue(bcp._audit('opuser', 'MD3BBS', 0, True, False))
            names = os.listdir(tmp)
            self.assertEqual(len(names), 1)
            with open(os.path.join(tmp, names[0]), encoding='utf-8') as f:
                ent = json.loads(f.readline())
        self.assertEqual((ent['service'], ent['action']), ('bbs_partner', 'set'))
        self.assertNotIn('192.0.2', json.dumps(ent))

    def test_audit_failure_is_logged_and_told(self):
        with mock.patch('core.security.audit_file.audit_offline', side_effect=RuntimeError('x')):
            with self.assertLogs(bcp.logger, level='WARNING'):
                self.assertFalse(bcp._audit('', 'MD3BBS', 0, True, True))
        cfg, out = FakeCfg(), []
        with mock.patch.object(bcp, 'check_writable', lambda: ''), mock.patch.object(bcp, 'FileWatch', _Watch), \
                mock.patch.object(bcp, '_audit', return_value=False):
            self.assertEqual(bcp.run_bbs_partner(cfg, 'MD3BBS,0,192.0.2.10,10094', out=out.append), bcp.EXIT_OK)
        self.assertTrue(any('audit line' in line for line in out), out)


class NoTk(unittest.TestCase):

    def test_loads_without_tk(self):
        code = ('import sys, cli, bbs.bbs_console_partner; '
                'bad = [m for m in ("tkinter", "matplotlib", "gui") if m in sys.modules]; '
                'print(bad); sys.exit(1 if bad else 0)')
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        res = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=60, cwd=root)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)


if __name__ == '__main__':
    unittest.main()
