import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import unittest
from unittest import mock

from log_capture import LogCapture
from sound import speech as speech_mod
from sound.speech import LocalSpeech


class _Stdin:
    def __init__(self):
        self.data, self.closed = b'', False

    def write(self, b):
        self.data += b

    def close(self):
        self.closed = True


class _Proc:
    def __init__(self, argv, **kwargs):
        self.argv, self.kwargs, self.stdin = argv, kwargs, _Stdin()

    def poll(self):
        return None


class TestLocalSpeech(unittest.TestCase):
    def setUp(self):
        self.procs = []

    def _popen(self, argv, **kwargs):
        p = _Proc(argv, **kwargs)
        self.procs.append(p)
        return p

    def _which(self, *available):
        return lambda prog: f'/bin/{prog}' if prog in available else None

    def _speak(self, platform, available, text='Hallo MD1ABC', lang='de'):
        sp = LocalSpeech(platform=platform)
        with mock.patch.object(speech_mod.shutil, 'which', self._which(*available)), \
                mock.patch.object(speech_mod.subprocess, 'Popen', self._popen):
            return sp.speak(text, lang)

    def test_linux_text_on_stdin_no_shell(self):
        self.assertIsNotNone(self._speak('linux', ('espeak-ng', 'spd-say'), text='; rm -rf ~ $(x)'))
        p = self.procs[0]
        self.assertEqual(p.argv, ['/bin/espeak-ng', '-v', 'de'])
        self.assertNotIn('shell', p.kwargs)
        self.assertEqual(p.stdin.data, b'; rm -rf ~ $(x)')
        self.assertTrue(p.stdin.closed)

    def test_linux_fallback_order(self):
        self._speak('linux', ('spd-say',))
        self.assertEqual(self.procs[0].argv, ['/bin/spd-say', '-w', '-e', '-l', 'de'])

    def test_macos_and_windows(self):
        self._speak('darwin', ('say',))
        self.assertEqual(self.procs[0].argv, ['/bin/say'])
        self._speak('win32', ('powershell',))
        self.assertEqual(self.procs[1].argv[0], '/bin/powershell')
        self.assertIn('System.Speech', self.procs[1].argv[-1])
        self.assertEqual(self.procs[1].stdin.data, b'Hallo MD1ABC')

    def test_windows_reads_the_text_as_utf8(self):
        """ P17 (platform audit R42): PowerShell reads stdin in the OEM code page - umlauts were spoken wrong. The
            input encoding is set to UTF-8 before the text is read; the text goes as UTF-8 bytes """
        self._speak('win32', ('powershell',), text='Grüße an MD1ÄÖÜ')
        script = self.procs[0].argv[-1]
        self.assertIn('[Console]::InputEncoding = [System.Text.Encoding]::UTF8', script)
        self.assertLess(script.index('InputEncoding'), script.index('[Console]::In.ReadToEnd()'))
        self.assertEqual(self.procs[0].stdin.data, 'Grüße an MD1ÄÖÜ'.encode('utf-8'))

    def test_text_cleaned_and_capped(self):
        self._speak('linux', ('espeak-ng',), text='a\r\nb\t' + 'x' * 900, lang='d;e')
        self.assertEqual(len(self.procs[0].stdin.data), speech_mod.MAX_TEXT)
        self.assertTrue(self.procs[0].stdin.data.startswith(b'a b x'))
        self.assertEqual(self.procs[0].argv[-1], 'en')        # odd language -> en

    def test_nothing_found_one_warning(self):
        with LogCapture('PoPT') as cap:
            sp = LocalSpeech(platform='linux')
            with mock.patch.object(speech_mod.shutil, 'which', self._which()):
                self.assertIsNone(sp.speak('a'))
                self.assertIsNone(sp.speak('b'))
                self.assertFalse(sp.available())
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)

    def test_start_error_next(self):
        sp = LocalSpeech(platform='linux')

        def popen(argv, **kwargs):
            if 'espeak-ng' in argv[0]:
                raise OSError('x')
            return self._popen(argv, **kwargs)
        with mock.patch.object(speech_mod.shutil, 'which', self._which('espeak-ng', 'espeak')), \
                mock.patch.object(speech_mod.subprocess, 'Popen', popen):
            self.assertIsNotNone(sp.speak('a', 'en'))
        self.assertEqual(self.procs[0].argv[0], '/bin/espeak')

    def test_stdin_error_reaps_process(self):
        """ F4: started, but writing the text fails -> the process is ended and reaped, next voice used """
        started = []

        class _BadStdin(_Stdin):
            def write(self, b):
                raise BrokenPipeError('gone')

        class _DyingProc(_Proc):
            def __init__(self, argv, **kwargs):
                super().__init__(argv, **kwargs)
                self.stdin, self.returncode, self.calls = _BadStdin(), None, []

            def poll(self):
                return self.returncode

            def terminate(self):
                self.calls.append('terminate')
                self.returncode = -15

            def wait(self, timeout=None):
                self.calls.append('wait')
                return self.returncode

        def popen(argv, **kwargs):
            if 'espeak-ng' in argv[0]:
                p = _DyingProc(argv, **kwargs)
                started.append(p)
                return p
            return self._popen(argv, **kwargs)
        sp = LocalSpeech(platform='linux')
        with mock.patch.object(speech_mod.shutil, 'which', self._which('espeak-ng', 'espeak')), \
                mock.patch.object(speech_mod.subprocess, 'Popen', popen):
            self.assertIsNotNone(sp.speak('a', 'en'))
        self.assertEqual(started[0].calls, ['terminate', 'wait'])
        self.assertEqual(self.procs[0].argv[0], '/bin/espeak')

    def test_empty_text(self):
        self.assertIsNone(self._speak('linux', ('espeak-ng',), text='  \r\n '))
        self.assertEqual(self.procs, [])


if __name__ == '__main__':
    unittest.main()
