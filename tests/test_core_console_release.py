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
        for obj, target, value in ((cr.release_request, 'CFG_data_path', self.dir),
                                   (cr, '_saved_mode', lambda: self.mode)):
            patcher = mock.patch.object(obj, target, value)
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
        kw.setdefault('running', lambda: True)
        kw.setdefault('stdin', NoTty())
        return cr.run_release_ports(out=self.out.append, sleep=sleep or self.tasker(),
                                    clock=lambda: self.now[0], **kw)


class TestNeedsRunningPoPT(Base):
    def test_not_running(self):
        self.assertEqual(self.run_tool(running=lambda: False, yes=True), 2)
        self.assertEqual(self.out, [cr.NOT_RUNNING])
        self.assertFalse(os.path.lexists(self.path))

    def test_real_lock_check(self):
        # popt_running: no lock file -> not running, and the tool never creates one
        from core import instance_lock
        with mock.patch.object(instance_lock, 'CFG_data_path', self.dir):
            self.assertEqual(cr.run_release_ports(yes=True, out=self.out.append), 2)
        self.assertFalse(os.path.lexists(self.dir + 'popt.lock'))


class TestConfirm(Base):
    mode = 'allow'

    def test_allow_needs_yes_without_terminal(self):
        self.assertEqual(self.run_tool(), 2)
        self.assertEqual(self.out, [cr.NOTE_OPENS, cr.NO_TERMINAL])
        self.assertFalse(os.path.lexists(self.path))

    def test_allow_with_yes(self):
        self.assertEqual(self.run_tool(yes=True), 0)
        self.assertIn("saved incoming mode 'allow' applies", self.out[-1])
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
        self.assertIn("'ignore' applies - the ports still take no new connections", self.out[-1])


class TestRequestFile(Base):
    def test_file_new_owner_only_info_only(self):
        self.assertEqual(self.run_tool(yes=True), 0)
        st = self.seen[0]
        self.assertTrue(stat.S_ISREG(st.st_mode))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(st.st_mode), 0o600)
            self.assertEqual(st.st_uid, os.getuid())

    def test_content_is_info(self):
        self.assertEqual(self.run_tool(yes=True, sleep=self.tasker(after=2)), 0)
        import json
        with mock.patch.object(cr.release_request.os, 'getpid', return_value=4711):
            cr.release_request.write_request(by='console', path=self.path)
        with open(self.path, encoding='utf-8') as fh:
            info = json.loads(fh.read())
        self.assertEqual((info['by'], info['pid']), ('console', 4711))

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

    @unittest.skipUnless(hasattr(os, 'symlink') and sys.platform != 'win32', 'symlinks')
    def test_symlink_never_followed(self):
        target = self.dir + 'target'
        os.symlink(target, self.path)
        self.assertEqual(self.run_tool(yes=True), 2)
        self.assertFalse(os.path.exists(target))                # nothing written through the link
        self.assertTrue(os.path.islink(self.path))              # and the link left as it is

    def test_data_not_writable(self):
        with mock.patch.object(cr.release_request.os, 'open', side_effect=PermissionError(13, 'Permission denied')):
            self.assertEqual(self.run_tool(yes=True), 2)
        self.assertIn('not written (Permission denied)', self.out[-1])


class TestWithTheCoreTaker(Base):
    """ the request the tool writes is one DEV-Core's take_request() accepts """
    def test_core_takes_it(self):
        taken = []

        def sleep(sec):
            self.now[0] += sec
            if os.path.lexists(self.path):
                taken.append(cr.release_request.take_request(start_time=0.0, path=self.path))
        self.assertEqual(self.run_tool(yes=True, sleep=sleep), 0)
        self.assertEqual(len(taken), 1)
        self.assertEqual((taken[0]['by'], taken[0]['pid']), ('console', os.getpid()))

    def test_request_from_before_the_start_is_refused(self):
        refused = []

        def sleep(sec):
            self.now[0] += sec
            if os.path.lexists(self.path):
                refused.append(cr.release_request.take_request(start_time=4e9, path=self.path))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.run_tool(yes=True, sleep=sleep), 0)  # the core logs why
        self.assertEqual(refused, [None])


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
