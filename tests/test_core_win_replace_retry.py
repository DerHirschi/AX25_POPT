"""Bug hunt 'Windows paths': os.replace() fails with PermissionError while a synced folder (OneDrive) or a
virus scanner holds the target shortly. fnc.os_fnc.replace_retry tries again; DX mode state and the private
console files (write_private) use it."""
import json
import os
import tempfile
import unittest
from unittest import mock

from fnc import os_fnc


class _Flaky:
    """ os.replace stand-in: PermissionError for the first `fails` calls, then the real replace """
    def __init__(self, fails):
        self.fails, self.calls = fails, 0
        self._real = os.replace

    def __call__(self, src, dst):
        self.calls += 1
        if self.calls <= self.fails:
            raise PermissionError(13, 'The process cannot access the file (simulated OneDrive lock)')
        self._real(src, dst)


class TestReplaceRetry(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, 'a b ä.tmp')      # space and umlaut in the name
        self.dst = os.path.join(self.tmp.name, 'a b ä.json')
        with open(self.src, 'w', encoding='utf-8') as f:
            f.write('new')

    def test_short_lock_is_waited_out(self):
        flaky, sleeps = _Flaky(2), []
        with mock.patch.object(os_fnc.os, 'replace', flaky):
            os_fnc.replace_retry(self.src, self.dst, sleep=sleeps.append)
        self.assertEqual(flaky.calls, 3)
        self.assertEqual(len(sleeps), 2)
        with open(self.dst, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'new')

    def test_long_lock_raises_the_last_error(self):
        flaky = _Flaky(99)
        with mock.patch.object(os_fnc.os, 'replace', flaky), self.assertRaises(PermissionError):
            os_fnc.replace_retry(self.src, self.dst, attempts=3, sleep=lambda _s: None)
        self.assertEqual(flaky.calls, 3)
        self.assertTrue(os.path.exists(self.src))           # the new data is not lost: the caller cleans up

    def test_other_errors_are_not_retried(self):
        calls = []

        def gone(src, dst):
            calls.append(src)
            raise FileNotFoundError(2, 'gone')
        with mock.patch.object(os_fnc.os, 'replace', gone), self.assertRaises(FileNotFoundError):
            os_fnc.replace_retry(self.src, self.dst, sleep=lambda _s: None)
        self.assertEqual(len(calls), 1)


class TestUsers(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_write_private_survives_a_short_lock(self):
        from core.console_files import write_private
        path = os.path.join(self.tmp.name, 'OneDrive - Jörg Müller', 'export.json')
        with mock.patch.object(os_fnc.os, 'replace', _Flaky(2)), mock.patch.object(os_fnc.time, 'sleep'):
            write_private(path, '{"x": 1}')
        with open(path, encoding='utf-8') as f:
            self.assertEqual(json.load(f), {'x': 1})
        self.assertEqual([n for n in os.listdir(os.path.dirname(path)) if n.endswith('.tmp')], [])

    def test_dx_mode_uses_the_retry(self):
        import inspect
        from core import dx_mode
        src = inspect.getsource(dx_mode)
        self.assertIn('replace_retry(tmp, path)', src)
        self.assertNotIn('os.replace(', src)


if __name__ == '__main__':
    unittest.main()
