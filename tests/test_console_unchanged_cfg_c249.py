"""
KOORDINATION>CORE-249 (DEV-GUI, R82 integration): since PRIO 164 S4 an unchanged main config is not rewritten
(cfg/popt_config._write_snapshot: the same bytes in the file). The console tools check their save with
core/console_files.FileWatch (inode/mtime/size changed?) and called an unchanged value an error: '--notify off'
with notify already off ended 'Not changed: ... not written', rc 2 (test_gui_stop_signal red). Now POPT_CFG counts
the saves left out for the same bytes (saves_unchanged) and FileWatch counts such a save as done (watch.unchanged).
The four places of the finding: console_notify, console_rights (glb_rights), bbs_console_partner, rights_ui_port.
Counter-check: without the saves_unchanged branch in FileWatch.not_written test_unchanged_is_done is red.
Calls invented (MD<n>xxx), addresses RFC 5737, ports 10093+n.
"""
import cli  # noqa: F401  (import order)
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from core import console_files as cf


class _Cfg:
    """ the parts of POPT_CFG the tools use: a save leaves the file as it is when nothing changed (as S4) """

    def __init__(self, path, change=False):
        self.path, self.change, self.skipped = path, change, 0
        self.notify = {'enabled': False, 'targets': {}}
        self.glb = {}

    def saves_unchanged(self):
        return self.skipped

    def save_MAIN_CFG_to_file(self):
        if self.change:
            tmp = self.path + '.new'
            with open(tmp, 'wb') as f:
                f.write(os.urandom(16))
            os.replace(tmp, self.path)
        else:
            self.skipped += 1

    def flush_saves(self, _timeout):
        return True

    def get_notify_cfg(self):
        return {'enabled': self.notify['enabled'], 'targets': dict(self.notify['targets'])}

    def set_notify_cfg(self, value):
        self.notify = value

    def set_global_rights(self, value):
        self.glb = value


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_c249_') + os.sep
        self.addCleanup(shutil.rmtree, self.tmp, True)
        from cfg.constant import CFG_MAIN_data_file
        self.main = self.tmp + CFG_MAIN_data_file
        with open(self.main, 'wb') as f:
            f.write(b'popt')
        p = mock.patch.object(cf, 'CFG_data_path', self.tmp)
        p.start()
        self.addCleanup(p.stop)


class TestFileWatch(Base):
    def test_unchanged_is_done(self):
        cfg = _Cfg(self.main)
        watch = cf.FileWatch([self.main], cfg)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(watch.not_written(), [])
        self.assertEqual(watch.unchanged, [self.main])

    def test_written_is_done(self):
        cfg = _Cfg(self.main, change=True)
        watch = cf.FileWatch([self.main], cfg)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(watch.not_written(), [])
        self.assertEqual(watch.unchanged, [])

    def test_nothing_done_is_still_an_error(self):
        cfg = _Cfg(self.main)
        watch = cf.FileWatch([self.main], cfg)          # no save at all: counter stays
        self.assertEqual(watch.not_written(), [self.main])

    def test_other_files_never_unchanged(self):
        other = self.tmp + 'user_db.json'
        with open(other, 'wb') as f:
            f.write(b'{}')
        cfg = _Cfg(self.main)
        watch = cf.FileWatch([other], cfg)
        cfg.save_MAIN_CFG_to_file()
        self.assertEqual(watch.not_written(), [other])  # only the main config has the S4 rule

    def test_missing_file_and_no_counter(self):
        cfg = _Cfg(self.main)
        watch = cf.FileWatch([self.main], cfg)
        cfg.save_MAIN_CFG_to_file()
        os.remove(self.main)
        self.assertEqual(watch.not_written(), [self.main])
        with open(self.main, 'wb') as f:
            f.write(b'popt')
        watch = cf.FileWatch([self.main], object())     # a config without the counter: the old check (fail closed)
        self.assertEqual(watch.not_written(), [self.main])


class TestTools(Base):
    def test_notify_switch_unchanged_rc_ok(self):
        from core import console_notify as cn
        out = []
        cfg = _Cfg(self.main)
        with mock.patch.object(cn, 'CFG_data_path', self.tmp), mock.patch.object(cn, 'check_writable', lambda: ''):
            rc = cn.run_notify_switch(cfg, 'off', out=out.append)
        self.assertEqual(rc, cn.EXIT_OK, out)
        self.assertIn('unchanged', out[-1])
        cfg.change = True
        out.clear()
        with mock.patch.object(cn, 'CFG_data_path', self.tmp), mock.patch.object(cn, 'check_writable', lambda: ''):
            rc = cn.run_notify_switch(cfg, 'on', out=out.append)
        self.assertEqual(rc, cn.EXIT_OK, out)
        self.assertNotIn('unchanged', out[-1])

    def test_global_rights_unchanged(self):
        from core import console_rights as cr
        with mock.patch.object(cr, 'check_writable', lambda *a: ''), \
                mock.patch('cfg.constant.CFG_data_path', self.tmp):
            self.assertEqual(cr._store_global_rights(_Cfg(self.main), {'default_level': 'guest'}), '')

    def test_rights_ui_port_unchanged(self):
        from UserDB import rights_ui_port as rup
        with mock.patch('cfg.constant.CFG_data_path', self.tmp):
            self.assertEqual(rup._store_glb(_Cfg(self.main), {}), '')

    def test_bbs_partner_unchanged(self):
        from bbs import bbs_console_partner as bcp
        from cfg.default_config import getNew_BBS_cfg
        cfg = _Cfg(self.main)
        cfg.get_port_CFGs = lambda: {0: {'parm_PortTyp': 'AXIP'}}
        cfg.get_stat_CFG_keys = lambda: ['MD2ABC']
        cfg.bbs = dict(getNew_BBS_cfg(), user='MD2BBS')
        cfg.get_BBS_cfg = lambda: dict(cfg.bbs)
        cfg.set_BBS_cfg = lambda value: setattr(cfg, 'bbs', dict(value))
        out = []
        with mock.patch.object(bcp, 'CFG_data_path', self.tmp), mock.patch.object(bcp, 'check_writable', lambda: ''), \
                mock.patch.object(bcp, '_audit', return_value=True) as audit:
            rc = bcp.run_bbs_partner(cfg, 'MD3ABC,0,192.0.2.7,10093', out=out.append)
        self.assertEqual(rc, bcp.EXIT_OK, out)
        self.assertIn('unchanged', out[-1])
        audit.assert_not_called()                       # nothing changed: no audit line


class TestPoptCfgCounter(unittest.TestCase):
    def test_same_bytes_counted(self):
        # the S4 branch of _write_snapshot counts a save left out
        from cfg import popt_config as pc
        tmp = tempfile.mkdtemp(prefix='popt_c249b_') + os.sep
        self.addCleanup(shutil.rmtree, tmp, True)
        obj = pc.Main_CFG.__new__(pc.Main_CFG)
        obj._save_lock, obj._saves_discarded, obj._saved_gen, obj._saved_digest = threading.Lock(), False, 0, None
        obj._saves_unchanged, obj._unchanged_lock = 0, threading.Lock()
        with mock.patch.object(pc, 'CFG_data_path', tmp):
            self.assertTrue(obj._write_snapshot(1, b'abc'))
            self.assertEqual(obj.saves_unchanged(), 0)
            self.assertTrue(obj._write_snapshot(2, b'abc'))
            self.assertEqual(obj.saves_unchanged(), 1)
            self.assertTrue(obj._write_snapshot(3, b'abd'))
            self.assertEqual(obj.saves_unchanged(), 1)


if __name__ == '__main__':
    unittest.main()
