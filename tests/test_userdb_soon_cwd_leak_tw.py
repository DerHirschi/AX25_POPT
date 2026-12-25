"""
DEV-Testwache (KOORDINATION>TESTWACHE-79, R61): UserDB.save_data_soon writes data/UserDB.json from a thread up to
SAVE_SOON_MAX (1 s) later, relative to the cwd at that time. test_userdb_addressbook ('Cleo' at MD1AAA) followed
by test_userdb_save_lock read the old test's user DB ('Name 1' != 'Cleo'). TmpDataDirMixin.tearDown writes a
pending save of every UserDB of the test (flush_soon) and waits for the soon worker. Calls invented (MD<n>xxx).
"""
import os
import tempfile
import unittest

import cli  # noqa: F401  (import order of the PoPT packages)
from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain as udbm


class SoonSaveStaysInItsDirTest(unittest.TestCase):
    def _run(self, settle):
        class Inner(TmpDataDirMixin, unittest.TestCase):
            def runTest(self):
                pass
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        nxt = tempfile.TemporaryDirectory()
        self.addCleanup(nxt.cleanup)
        os.makedirs(os.path.join(nxt.name, 'data', 'userdata'))
        inner = Inner()
        inner.setUp()
        db = udbm.UserDB()
        db.save_soon_delay = 0.3
        db.get_entry('MD1AAA', add_new=True).Name = 'Cleo'
        db.save_data_soon()
        if settle:
            inner.tearDown()
        else:                               # the mixin before R61: chdir back, the worker still asleep
            os.chdir(inner._old_cwd)
            for patcher in inner._init_patches:
                patcher.stop()
        os.chdir(nxt.name)                  # the next test
        try:
            db.flush_soon()                 # as the late worker would (deterministic instead of a sleep)
        finally:
            if not settle:
                inner._tmp.cleanup()
        return os.path.exists(os.path.join(nxt.name, 'data', 'UserDB.json'))

    def test_late_soon_save_lands_in_the_next_dir(self):
        self.assertTrue(self._run(settle=False), 'mechanism not reproduced')

    def test_mixin_keeps_the_next_dir_clean(self):
        self.assertFalse(self._run(settle=True), "the test's user DB reached the next test's dir")


class SingletonSoonSaveTest(unittest.TestCase):
    """ R61: a save_data_soon of the User-DB of the process (userdb_boot, made outside the test) during a mixin test
        is written before the chdir back, not into the next test's dir """

    def test_singleton_settled_by_the_mixin(self):
        class Inner(TmpDataDirMixin, unittest.TestCase):
            def runTest(self):
                pass
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        nxt = tempfile.TemporaryDirectory()
        self.addCleanup(nxt.cleanup)
        os.makedirs(os.path.join(nxt.name, 'data', 'userdata'))
        single = udbm.UserDB()                  # stands for the process User-DB, made before the test
        hold = dict(udbm._HOLD)
        self.addCleanup(lambda: (udbm._HOLD.clear(), udbm._HOLD.update(hold)))
        udbm._HOLD['db'] = single
        inner = Inner()
        inner.setUp()
        single.save_soon_delay = 0.3
        single.get_entry('MD1AAA', add_new=True).Name = 'Cleo'
        single.save_data_soon()
        inner.tearDown()
        os.chdir(nxt.name)                      # the next test
        single.flush_soon()                     # as the late worker would
        self.assertFalse(os.path.exists(os.path.join(nxt.name, 'data', 'UserDB.json')),
                         'the process User-DB reached the next test dir')


if __name__ == '__main__':
    unittest.main()
