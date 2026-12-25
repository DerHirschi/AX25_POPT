import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import threading
import time
import unittest
from unittest import mock

from cfg import log_helpers
from log_capture import LogCapture
from sound import popt_sound


class _FakeSound:
    """ playsound3.Sound stand-in: plays for `duration` seconds unless stopped """
    def __init__(self, path, duration=0.3):
        self.path = path
        self._end = time.time() + duration
        self.stopped = False

    def is_alive(self):
        return not self.stopped and time.time() < self._end

    def stop(self):
        self.stopped = True


class _Player:
    def __init__(self, duration=0.3, fail=None):
        self.duration, self.fail, self.played = duration, fail, []

    def __call__(self, path):
        if self.fail:
            raise self.fail
        snd = _FakeSound(path, self.duration)
        self.played.append(snd)
        return snd


class _FakeTTS:
    calls = []
    hang = 0.0
    error = None

    def __init__(self, text, lang='en', slow=False, timeout=None):
        _FakeTTS.calls.append((text, timeout))
        self.text = text

    def save(self, path):
        if _FakeTTS.error:
            raise _FakeTTS.error
        time.sleep(_FakeTTS.hang)


def _wait(cond, timeout=3.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


class _Base(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        _FakeTTS.calls, _FakeTTS.hang, _FakeTTS.error = [], 0.0, None
        self.player = _Player()
        self._patches = [mock.patch.object(popt_sound.Player, 'play', lambda _self, path: self.player(path)),
                         mock.patch.object(popt_sound, 'gTTS', _FakeTTS),
                         mock.patch.object(popt_sound, 'GTTS_AVAILABLE', True)]
        for p in self._patches:
            p.start()
        self.snd = popt_sound.POPT_Sound()
        self.snd.master_sound_on = True
        self.snd.master_sprech_on = True
        self.snd.set_speech_engine('gtts')

    def tearDown(self):
        self.snd.close_sound()
        for p in self._patches:
            p.stop()


class TestNoException(_Base):
    def test_no_backend_one_warning(self):
        """ S1: no audio backend/device -> no exception, one WARNING per 60 s """
        self.player.fail = RuntimeError('no audio backend')
        with LogCapture('PoPT') as cap:
            for _ in range(5):
                self.assertFalse(self.snd.sound_play('/x/bell.wav'))
            self.snd.bell_sound()
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)

    def test_player_returns_none(self):
        with mock.patch.object(popt_sound.Player, 'play', lambda _self, path: None):
            self.assertFalse(self.snd.sound_play('/x/bell.wav'))

    def test_sound_off(self):
        self.snd.master_sound_on = False
        self.assertFalse(self.snd.sound_play('/x/bell.wav'))
        self.assertEqual(self.player.played, [])


class TestSpeech(_Base):
    def test_one_worker_daemon_in_order(self):
        """ S2/S5/S6: one daemon worker, texts one after the other, gTTS with timeout """
        self.player.duration = 0.05
        before = set(threading.enumerate())     # daemon workers of earlier tests may still run out
        self.snd.sprech('one\rtwo\rthree')          # S7: split into lines
        self.assertTrue(_wait(lambda: len(_FakeTTS.calls) == 3))
        self.assertEqual([c[0] for c in _FakeTTS.calls], ['one', 'two', 'three'])
        self.assertTrue(all(c[1] == popt_sound.GTTS_TIMEOUT for c in _FakeTTS.calls))
        workers = [t for t in set(threading.enumerate()) - before if t.name == 'PoPT-Speech']
        self.assertEqual(len(workers), 1)
        self.assertTrue(workers[0].daemon)

    def test_prio_text_preempts(self):
        self.player.duration = 5.0
        self.snd.sprech('long normal text')
        self.assertTrue(_wait(lambda: len(self.player.played) == 1))
        self.snd.sprech('channel 3', wait=False)
        self.assertTrue(_wait(lambda: len(self.player.played) == 2))
        self.assertTrue(self.player.played[0].stopped)
        self.assertEqual(_FakeTTS.calls[-1][0], 'channel 3')

    def test_gtts_error_warning_not_error(self):
        _FakeTTS.error = OSError('network unreachable')
        with LogCapture('PoPT') as cap:
            self.snd.sprech('a')
            self.snd.sprech('b')
            self.assertTrue(_wait(lambda: len(_FakeTTS.calls) == 2))
        self.assertEqual(cap.messages(logging.ERROR), [])
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)
        self.assertTrue(self.snd.master_sprech_on)

    def test_close_never_hangs(self):
        """ S2: gTTS hangs (network) -> close_sound returns within the join timeout """
        _FakeTTS.hang = 5.0
        self.snd.sprech('hang')
        self.assertTrue(_wait(lambda: len(_FakeTTS.calls) == 1))
        start = time.time()
        self.snd.close_sound()
        self.assertLess(time.time() - start, popt_sound.JOIN_TIMEOUT + 0.5)

    def test_close_stops_sounds(self):
        """ S8: alarm sounds are kept and stopped """
        self.player.duration = 5.0
        self.snd.bell_sound()
        self.snd.new_conn_sound()
        self.snd.close_sound()
        self.assertTrue(all(s.stopped for s in self.player.played))
        self.assertFalse(self.snd.sound_play('/x/bell.wav'))

    def test_sound_off_stops_everything(self):
        """ S4: switching sound off stops playing sounds via the tasker """
        self.player.duration = 5.0
        self.snd.bell_sound()
        self.snd.master_sound_on = False
        self.snd.sound_tasker()
        self.assertTrue(self.player.played[0].stopped)


class _FakeLocal:
    def __init__(self, duration=0.2):
        self.duration, self.spoken = duration, []

    def speak(self, text, lang='en'):
        self.spoken.append((text, lang))
        return _FakeSound(text, self.duration)


class TestEngine(_Base):
    def test_default_is_local(self):
        """ F1: a new installation (no key) speaks with the local voice, nothing goes to Google """
        with mock.patch.object(popt_sound.POPT_CFG, 'load_guiPARM_main', lambda: {'gui_cfg_sound': True,
                                                                                 'gui_cfg_sprech': True}):
            snd = popt_sound.POPT_Sound()
        try:
            self.assertEqual(snd.get_speech_engine(), 'local')
            snd.master_sound_on = snd.master_sprech_on = True
            snd._local_speech = _FakeLocal()
            snd.sprech('hello')
            self.assertTrue(_wait(lambda: snd._local_speech.spoken))
            self.assertEqual(_FakeTTS.calls, [])
        finally:
            snd.close_sound()

    def test_unknown_and_missing_gtts(self):
        self.assertEqual(self.snd.set_speech_engine('nonsense'), 'local')
        with mock.patch.object(popt_sound, 'GTTS_AVAILABLE', False), LogCapture('PoPT') as cap:
            self.assertEqual(self.snd.set_speech_engine('gtts'), 'local')
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)

    def test_local_stop_on_close(self):
        self.snd.set_speech_engine('local')
        fake = self.snd._local_speech = _FakeLocal(duration=5.0)
        self.snd.sprech('long text')
        self.assertTrue(_wait(lambda: fake.spoken))
        self.snd.close_sound()
        self.assertTrue(_wait(lambda: not self.snd._sounds))

    def test_language_ukrainian(self):
        self.snd.set_speech_engine('local')
        fake = self.snd._local_speech = _FakeLocal(duration=0.01)
        with mock.patch.object(popt_sound.POPT_CFG, 'get_guiCFG_language', lambda: 9):
            self.snd.sprech('x')
            self.assertTrue(_wait(lambda: fake.spoken))
        self.assertEqual(fake.spoken[0][1], 'uk')


class TestSpeechWaitLimit(_Base):
    """ R63 (GUI find): a hanging player or sound server must not block the speech worker for ever """

    def test_limit_by_length_capped(self):
        f = popt_sound.POPT_Sound._speech_wait_s
        self.assertEqual(f(0), popt_sound.SPEECH_WAIT_BASE)
        self.assertLess(f(10), f(100))
        self.assertEqual(f(10 ** 6), popt_sound.SPEECH_WAIT_MAX)
        self.assertLessEqual(popt_sound.SPEECH_WAIT_MAX, 60.0)

    def test_hanging_output_stopped_with_one_warning(self):
        hang = _FakeSound('/x/speech.mp3', duration=3600)
        hang2 = _FakeSound('/x/speech2.mp3', duration=3600)
        with mock.patch.object(popt_sound, 'SPEECH_WAIT_MAX', 0.2), LogCapture('PoPT') as cap:
            start = time.monotonic()
            self.snd._wait_speech(hang, 1000)
            self.snd._wait_speech(hang2, 1000)
            took = time.monotonic() - start
        self.assertTrue(hang.stopped and hang2.stopped)
        self.assertLess(took, 2.0)
        self.assertEqual(len([m for m in cap.messages(logging.WARNING) if 'did not end' in m]), 1)   # throttled

    def test_counter_normal_end_not_stopped(self):
        short = _FakeSound('/x/speech.mp3', duration=0.1)
        with mock.patch.object(popt_sound, 'SPEECH_WAIT_MAX', 5.0), LogCapture('PoPT') as cap:
            self.snd._wait_speech(short, 10)
        self.assertFalse(short.stopped)
        self.assertEqual(cap.messages(logging.WARNING), [])


if __name__ == '__main__':
    unittest.main()
