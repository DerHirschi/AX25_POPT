""" R63 (SECURITY 316 to Config 4f88cecf5, KOORDINATION): apply_block_list(mode='add') builds the union of the
rights block list UNDER the config lock from the list as it is then - a block set meanwhile (the console) stays.
mode='replace' (the default, rights.block_list_set) takes the given list; the counter-checks show that a union
computed outside the lock, or 'replace', loses the block set in between. """
import copy
import threading
import unittest
from unittest import mock

import UserDB.rights_ui_port as rup
from core.ui_port import COMMANDS
from core.ui_port.jobs import JobFailed
from test_rights_block_list_set_r62b import FakeCfg, FakeSecurity
from test_ui_port_s2_facade import fake_core


class LockedCfg(FakeCfg):
    """ the config double with the RLock of POPT_CFG, also taken by set_global_rights like @_locked """
    def __init__(self, block_list=()):
        super().__init__(block_list)
        self._cfg_lock = threading.RLock()

    def set_global_rights(self, new):
        with self._cfg_lock:
            super().set_global_rights(new)


def console_block(cfg, call):
    """ what the console's --rights-block add does in memory: read, add, set - under the config lock """
    with cfg._cfg_lock:
        glb = copy.deepcopy(cfg.global_rights)
        glb['block_list'] = list(glb.get('block_list') or []) + [call]
        cfg.set_global_rights(glb)


class Base(unittest.TestCase):
    def setUp(self):
        self.cfg = LockedCfg(['MD5AAA'])
        self.sec = FakeSecurity()
        self.core = fake_core()
        self.core.get_security = lambda: self.sec
        for target, value in (('_popt_cfg', {'return_value': self.cfg}), ('_store_glb', {'return_value': ''})):
            p = mock.patch.object(rup, target, **value)
            p.start()
            self.addCleanup(p.stop)

    def apply(self, calls, **kw):
        kw.setdefault('origin', 'cfg_import')
        kw.setdefault('core', self.core)
        return rup.apply_block_list(calls, **kw)


class TestModes(Base):
    def test_add_is_union_never_removes(self):
        got = self.apply(['MD6BBB', 'md5aaa'], mode='add')
        self.assertEqual(got, {'calls': ['MD5AAA', 'MD6BBB'], 'added': ['MD6BBB'], 'removed': []})
        self.assertEqual(self.cfg.glb['block_list'], ['MD5AAA', 'MD6BBB'])
        self.assertEqual(self.apply([], mode='add'), {'calls': ['MD5AAA', 'MD6BBB'], 'added': [], 'removed': []})

    def test_replace_is_default_and_removes(self):
        got = self.apply(['MD6BBB'])
        self.assertEqual(got['removed'], ['MD5AAA'])
        self.assertEqual(self.cfg.glb['block_list'], ['MD6BBB'])

    def test_unknown_mode(self):
        for bad in ('merge', '', None, 'ADD'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.apply(['MD6BBB'], mode=bad)
        self.assertEqual(self.cfg.glb['block_list'], ['MD5AAA'])

    def test_add_union_bounded(self):
        self.cfg.glb['block_list'] = [f'MD5{chr(65 + i // 26 // 26 % 26)}{chr(65 + i // 26 % 26)}{chr(65 + i % 26)}'
                                      for i in range(rup.BLOCK_LIST_MAX)]
        with self.assertRaises(JobFailed) as cm:
            self.apply(['MD6BBB'], mode='add')
        self.assertIn('at most', str(cm.exception))
        self.assertEqual(len(self.cfg.glb['block_list']), rup.BLOCK_LIST_MAX)

    def test_command_stays_replace(self):
        with mock.patch.object(rup, 'apply_block_list', return_value={}) as ap:
            COMMANDS['rights.block_list_set'].fnc(self.core, calls=['MD6BBB'])
        ap.assert_called_once_with(['MD6BBB'], origin='gui', audit_calls=True, core=self.core)   # mode default

    def test_failed_save_takes_back_only_this_change(self):
        def store(cfg, glb):
            console_block(cfg, 'MD8XXX')            # set while the file is written
            return 'main config not written (see log)'
        with mock.patch.object(rup, '_store_glb', side_effect=store), self.assertRaises(JobFailed):
            self.apply(['MD6BBB'], mode='add')
        self.assertEqual(self.cfg.glb['block_list'], ['MD5AAA', 'MD8XXX'])     # own add gone, the console's kept


class TestConcurrent(Base):
    """ a block set between the import's read and its write stays with 'add' """
    def test_block_between_read_and_write_stays(self):
        snapshot = list(self.cfg.glb['block_list'])     # the import read the list (outside, earlier)
        console_block(self.cfg, 'MD8XXX')               # the console blocks meanwhile
        file_list = ['MD6BBB']
        got = self.apply(file_list, mode='add')
        self.assertIn('MD8XXX', self.cfg.glb['block_list'])
        self.assertEqual(got['removed'], [])
        # counter-check: the union of the old read, written with 'replace', loses the console's block
        self.cfg.glb['block_list'] = ['MD5AAA', 'MD8XXX']
        self.apply(snapshot + file_list, mode='replace')
        self.assertNotIn('MD8XXX', self.cfg.glb['block_list'])

    def test_union_is_read_under_the_lock(self):
        """ thread: the console holds the config lock and blocks MD8XXX; the import waits for the lock and then
            reads the list with MD8XXX in it """
        holding, go = threading.Event(), threading.Event()

        def console():
            with self.cfg._cfg_lock:
                holding.set()
                go.wait(5.0)
                console_block(self.cfg, 'MD8XXX')

        t = threading.Thread(target=console, daemon=True)
        t.start()
        self.assertTrue(holding.wait(5.0))
        out = {}
        imp = threading.Thread(target=lambda: out.setdefault('r', self.apply(['MD6BBB'], mode='add')), daemon=True)
        imp.start()
        imp.join(0.3)
        self.assertTrue(imp.is_alive(), 'the import did not wait for the config lock')
        go.set()
        t.join(5.0)
        imp.join(5.0)
        self.assertFalse(imp.is_alive())
        self.assertEqual(self.cfg.glb['block_list'], ['MD5AAA', 'MD8XXX', 'MD6BBB'])
        self.assertEqual(out['r']['removed'], [])


if __name__ == '__main__':
    unittest.main()
