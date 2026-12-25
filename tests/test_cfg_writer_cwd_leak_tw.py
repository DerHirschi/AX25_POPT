"""
DEV-Testwache (KOORDINATION, R59 timing finding of DEV-UserDB): the background CFG-Writer writes the main config to
the RELATIVE path data/popt_cfg.popt and resolves it only when it writes. A test with TmpDataDirMixin whose
Main_CFG still has a save in the writer when the next test has chdir'ed into its own temp dir writes the old
config into the NEW test's data/ - the next Main_CFG() loads it (test_gui_web_settings: save_config() False,
nothing changed). This test shows the mechanism with a held writer; the fix in the tests: flush_saves() of the
test's own Main_CFG before the chdir back (tests/cfg_tmpdir.py, gui web settings tearDown).
"""
import os
import tempfile
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  (import order of the PoPT packages)
from cfg import cfg_fnc
from cfg.popt_config import Main_CFG


class WriterFollowsCwdTest(unittest.TestCase):
    def setUp(self):
        self._old = os.getcwd()
        self.addCleanup(os.chdir, self._old)
        self.d1, self.d2 = tempfile.TemporaryDirectory(), tempfile.TemporaryDirectory()
        self.addCleanup(self.d1.cleanup)
        self.addCleanup(self.d2.cleanup)
        for d in (self.d1, self.d2):
            os.makedirs(os.path.join(d.name, 'data', 'userdata'))

    def _held_save(self, flush_before_chdir):
        gate, entered = threading.Event(), threading.Event()
        real = cfg_fnc.write_file_atomic

        def held(path, write, **kw):
            entered.set()
            gate.wait(5)
            return real(path, write, **kw)
        os.chdir(self.d1.name)
        cfg1 = Main_CFG()
        web = cfg1.get_web_cfg()
        web.setdefault('bbs', {})['enabled'] = True
        cfg1.set_web_cfg(web)
        with mock.patch('cfg.popt_config.write_file_atomic', side_effect=held):
            self.assertTrue(cfg1.request_save())
            if flush_before_chdir:
                gate.set()
                self.assertTrue(cfg1.flush_saves(5))
            else:
                self.assertTrue(entered.wait(5))
            os.chdir(self.d2.name)              # the next test
            gate.set()
            cfg1.flush_saves(5)
        return os.path.exists(os.path.join(self.d2.name, 'data', 'popt_cfg.popt'))

    def test_late_writer_lands_in_the_next_dir(self):
        self.assertTrue(self._held_save(flush_before_chdir=False),
                        'the late write did not follow the cwd (mechanism not reproduced)')

    def test_flush_before_chdir_keeps_the_next_dir_clean(self):
        self.assertFalse(self._held_save(flush_before_chdir=True))


class MixinTearDownTest(unittest.TestCase):
    """ the central fix: TmpDataDirMixin.tearDown waits for the saves of a Main_CFG of the test - a held write never
    lands in the next test's dir """

    def test_mixin_waits_for_pending_save(self):
        from cfg_tmpdir import TmpDataDirMixin

        class Inner(TmpDataDirMixin, unittest.TestCase):
            def runTest(self):
                pass
        gate, entered = threading.Event(), threading.Event()
        real = cfg_fnc.write_file_atomic

        def held(path, write, **kw):
            entered.set()
            gate.wait(5)
            return real(path, write, **kw)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        nxt = tempfile.TemporaryDirectory()
        self.addCleanup(nxt.cleanup)
        os.makedirs(os.path.join(nxt.name, 'data', 'userdata'))
        inner = Inner()
        inner.setUp()
        cfg = Main_CFG()
        web = cfg.get_web_cfg()
        web.setdefault('bbs', {})['enabled'] = True
        cfg.set_web_cfg(web)
        with mock.patch('cfg.popt_config.write_file_atomic', side_effect=held):
            self.assertTrue(cfg.request_save())
            self.assertTrue(entered.wait(5))
            threading.Timer(0.3, gate.set).start()      # the held write ends while tearDown runs
            inner.tearDown()
            os.chdir(nxt.name)                  # the next test
            gate.set()
            cfg.flush_saves(5)
        self.assertFalse(os.path.exists(os.path.join(nxt.name, 'data', 'popt_cfg.popt')),
                         'a save of the test reached the next test dir')


if __name__ == '__main__':
    unittest.main()
