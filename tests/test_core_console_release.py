"""
--release-ports (R44, SKIZZE_R44_FREIGABE_START_BLOCKED): the console side. The running PoPT and its tasker are
fakes here (lock held / request taken); the tasker side is DEV-Core's.
"""
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

from core import console_release as cr


class HeldLock:
    """ another process (the running PoPT) holds data/popt.lock """
    def acquire(self, wait=0.0):
        return False

    def release(self):
        raise AssertionError('not ours')


class FreeLock:
    released = 0

    def acquire(self, wait=0.0):
        return True

    def release(self):
        FreeLock.released += 1


class Tty:
    @staticmethod
    def isatty():
        return True


class NoTty:
    @staticmethod
    def isatty():
        return False


class Base(unittest.TestCase):
    mode = 'allow'

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name + os.sep
        self.path = self.dir + cr.REQUEST_NAME
        for target, value in (('CFG_data_path', self.dir), ('_saved_mode', lambda: self.mode)):
            patcher = mock.patch.object(cr, target, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.out = []
        self.now = [0.0]
        self.seen = []          # what the fake tasker found

    def tasker(self, takes=True, after=1):
        """ sleep() stand-in: the core's tasker takes the request on the `after`-th look """
        def sleep(sec):
            self.now[0] += sec
            if os.path.lexists(self.path):
                self.seen.append(os.lstat(self.path))
                if takes and len(self.seen) >= after:
                    os.remove(self.path)
        return sleep

    def run_tool(self, sleep=None, **kw):
        kw.setdefault('lock_cls', HeldLock)
        kw.setdefault('stdin', NoTty())
        return cr.run_release_ports(out=self.out.append, sleep=sleep or self.tasker(),
                                    clock=lambda: self.now[0], **kw)


class TestNeedsRunningPoPT(Base):
    def test_not_running(self):
        FreeLock.released = 0
        self.assertEqual(self.run_tool(lock_cls=FreeLock, yes=True), 2)
        self.assertEqual(self.out, [cr.NOT_RUNNING])
        self.assertEqual(FreeLock.released, 1)                  # our test lock given back at once
        self.assertFalse(os.path.lexists(self.path))


class TestOtherUser(Base):
    @unittest.skipUnless(os.name == 'posix', 'owner check')
    def test_refused_before_writing(self):
        open(self.dir + 'popt.lock', 'w').close()
        with mock.patch.object(cr.os, 'geteuid', return_value=os.geteuid() + 1):
            self.assertEqual(self.run_tool(yes=True), 2)
        self.assertEqual(self.out, [cr.WRONG_USER])
        self.assertFalse(os.path.lexists(self.path))
        self.assertEqual(self.now[0], 0.0)                      # no 6 s wait
        self.assertEqual(self.run_tool(yes=True), 0)            # counter-check: the same user

    def test_no_lock_file_leaves_it_to_the_core(self):
        self.assertFalse(cr._other_user())


class TestConfirm(Base):
    mode = 'allow'

    def test_allow_needs_yes_without_terminal(self):
        self.assertEqual(self.run_tool(), 2)
        self.assertEqual(self.out, [cr.NOTE_OPENS, cr.NO_TERMINAL])
        self.assertFalse(os.path.lexists(self.path))

    def test_allow_with_yes(self):
        self.assertEqual(self.run_tool(yes=True), 0)
        self.assertIn("saved incoming mode 'allow' applies", self.out[-2])
        self.assertIn("'ports released by --release-ports'", self.out[-1])      # NIT: check in the PoPT log
        self.assertFalse(os.path.lexists(self.path))

    def test_terminal_answers(self):
        self.assertEqual(self.run_tool(stdin=Tty(), ask=lambda q: 'y'), 0)
        self.out.clear()
        self.assertEqual(self.run_tool(stdin=Tty(), ask=lambda q: 'n'), 2)
        self.assertEqual(self.out[-1], cr.NOT_CONFIRMED)

        def eof(_q):
            raise EOFError
        self.assertEqual(self.run_tool(stdin=Tty(), ask=eof), 2)
        self.assertFalse(os.path.lexists(self.path))


class TestStrictModeNeedsNoQuestion(Base):
    mode = 'ignore'

    def test_release_keeps_ignore(self):
        self.assertEqual(self.run_tool(), 0)                    # no terminal, no --yes: it opens nothing
        self.assertIn("'ignore' applies - the ports still take no new connections", self.out[-2])


class TestRequestFile(Base):
    def test_file_new_owner_only_info_only(self):
        self.assertEqual(self.run_tool(yes=True), 0)
        st = self.seen[0]
        self.assertTrue(stat.S_ISREG(st.st_mode))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
            self.assertEqual(st.st_uid, os.getuid())

    def test_content_is_info(self):
        with mock.patch.object(cr.time, 'time', return_value=1_800_000_000):
            cr.write_request(self.path, by='console')
        with open(self.path, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), '{"by": "console", "time": 1800000000, "pid": %d}\n' % os.getpid())

    def test_not_taken_is_removed(self):
        self.assertEqual(self.run_tool(yes=True, sleep=self.tasker(takes=False)), 2)
        self.assertEqual(self.out[-1], cr.NOT_TAKEN.format(cr.WAIT_S))
        self.assertFalse(os.path.lexists(self.path))            # nothing left for a later start
        self.assertGreaterEqual(self.now[0], cr.WAIT_S)

    def test_taken_at_the_last_moment(self):
        with mock.patch.object(cr, '_remove_request', return_value=False):
            self.assertEqual(self.run_tool(yes=True, sleep=self.tasker(takes=False)), 0)

    def test_taken_on_the_third_look(self):
        self.assertEqual(self.run_tool(yes=True, sleep=self.tasker(after=3)), 0)
        self.assertEqual(len(self.seen), 3)

    def test_pending_request_untouched(self):
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write('other\n')
        self.assertEqual(self.run_tool(yes=True), 2)
        self.assertEqual(self.out[-1], cr.PENDING.format(cr.REQUEST_NAME))
        with open(self.path, encoding='utf-8') as fh:
            self.assertEqual(fh.read(), 'other\n')

    def test_aborted_wait_removes_our_request(self):
        # SECURITY>PLAN-HEADLESS-20: Ctrl-C (or SIGTERM -> SystemExit) while waiting
        for exc in (KeyboardInterrupt, SystemExit):
            with self.subTest(exc=exc.__name__):
                def sleep(_sec):
                    raise exc()
                with self.assertRaises(exc):
                    self.run_tool(yes=True, sleep=sleep)
                self.assertFalse(os.path.lexists(self.path))
        self.assertEqual(self.run_tool(yes=True), 0)            # counter-check: the next call works

    @unittest.skipUnless(hasattr(cr.signal, 'SIGTERM'), 'SIGTERM')
    def test_sigterm_handler_only_during_the_wait(self):
        before = cr.signal.getsignal(cr.signal.SIGTERM)
        seen = []

        def sleep(sec):
            seen.append(cr.signal.getsignal(cr.signal.SIGTERM))
            self.tasker()(sec)
        self.assertEqual(self.run_tool(yes=True, sleep=sleep), 0)
        self.assertNotEqual(seen[0], before)
        self.assertEqual(cr.signal.getsignal(cr.signal.SIGTERM), before)

    def test_old_request_is_named_not_removed(self):
        with open(self.path, 'w', encoding='utf-8') as fh:
            fh.write('refused\n')
        old = os.lstat(self.path).st_mtime
        self.assertEqual(self.run_tool(yes=True, wall=lambda: old + 60), 2)
        self.assertEqual(self.out[-1], cr.STALE.format(cr.REQUEST_NAME, 60))
        self.assertTrue(os.path.lexists(self.path))             # not ours: left for the user
        self.out.clear()
        self.assertEqual(self.run_tool(yes=True, wall=lambda: old + 2), 2)     # counter-check: fresh -> PENDING
        self.assertEqual(self.out[-1], cr.PENDING.format(cr.REQUEST_NAME))

    @unittest.skipUnless(hasattr(os, 'symlink') and sys.platform != 'win32', 'symlinks')
    def test_symlink_never_followed(self):
        target = self.dir + 'target'
        os.symlink(target, self.path)
        self.assertEqual(self.run_tool(yes=True), 2)
        self.assertFalse(os.path.exists(target))                # nothing written through the link
        self.assertTrue(os.path.islink(self.path))              # and the link left as it is

    def test_data_not_writable(self):
        with mock.patch.object(cr.os, 'open', side_effect=PermissionError(13, 'Permission denied')):
            self.assertEqual(self.run_tool(yes=True), 2)
        self.assertIn('not written (Permission denied)', self.out[-1])


class TestWithTheCoreTaker(Base):
    """ DEV-Core's real take_request(): what the tool writes is taken; a refused request stays and the tool
        reports 'not taken' (SECURITY>PLAN-HEADLESS-19 MUSS 2: a refusal never looks like a success) """
    def core(self, start_time=0.0):
        from core import release_request
        patcher = mock.patch.object(release_request, '_THROTTLE', type(release_request._THROTTLE)())
        patcher.start()                                         # a fresh log throttle per test
        self.addCleanup(patcher.stop)
        taken = []

        def sleep(sec):
            self.now[0] += sec
            if os.path.lexists(self.path):
                taken.append(release_request.take_request(start_time, path=self.path))
        return sleep, taken

    def test_taken(self):
        sleep, taken = self.core()
        self.assertEqual(self.run_tool(yes=True, sleep=sleep), 0)
        self.assertEqual(len(taken), 1)
        self.assertEqual((taken[0]['by'], taken[0]['pid']), ('console', os.getpid()))
        self.assertIn('Ports released', self.out[-2])

    def test_refused_from_before_the_start(self):
        sleep, taken = self.core(start_time=4e9)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.run_tool(yes=True, sleep=sleep), 2)
        self.assertTrue(taken and not any(taken))
        self.assertEqual(self.out[-1], cr.NOT_TAKEN.format(cr.WAIT_S))
        self.assertFalse(os.path.lexists(self.path))

    @unittest.skipUnless(os.name == 'posix', 'owner check')
    def test_refused_other_user(self):
        # sudo case: the request belongs to another user than PoPT's
        from core import release_request
        sleep, taken = self.core()
        with mock.patch.object(release_request.os, 'getuid', return_value=os.getuid() + 1):
            with self.assertLogs('PoPT', level='WARNING') as logs:
                self.assertEqual(self.run_tool(yes=True, sleep=sleep), 2)
        self.assertTrue(any('another user' in line for line in logs.output))
        self.assertTrue(taken and not any(taken))
        self.assertEqual(self.out[-1], cr.NOT_TAKEN.format(cr.WAIT_S))
        self.assertFalse(os.path.lexists(self.path))


class TestSavedMode(unittest.TestCase):
    def test_unreadable_is_ignore(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_security_cfg', side_effect=RuntimeError('broken')):
            self.assertEqual(cr._saved_mode(), 'ignore')

    def test_reads_the_section(self):
        with mock.patch('cfg.popt_config.POPT_CFG.get_security_cfg', return_value={'incoming_mode': 'REJECT'}):
            self.assertEqual(cr._saved_mode(), 'reject')
        with mock.patch('cfg.popt_config.POPT_CFG.get_security_cfg', return_value={}):
            self.assertEqual(cr._saved_mode(), 'allow')


if __name__ == '__main__':
    unittest.main()
