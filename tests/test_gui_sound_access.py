"""
R63 S2 (DEV-GUI, plan PLAN_R63_GUIMAIN_S2.md): gui/guiMain/sound_access - the main window's way to the core's
sound (sound.state, sound.set, sound.cue, sound.speak of DEV-Core), here against a fake facade (the core's
entries come with DEV-Core).
"""
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui.guiMain import sound_access as sa
from tests.log_assert import assert_no_logs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeFacade:
    """ snapshot / core_call_result of ui_access: records the commands, answers when told """

    def __init__(self, snap=None):
        self.snap = snap
        self.sent = []          # (name, args, done)
        self.job = 0

    def snapshot(self, _owner, name):
        assert name == 'sound.state', name
        if isinstance(self.snap, Exception):
            raise self.snap
        return self.snap

    def core_call_result(self, _owner, name, done, /, **args):      # as ui_access: sound.cue has name=
        self.job += 1
        self.sent.append((name, args, done))
        return self.job

    def answer(self, index=-1, ok=True, error='', result=None):
        self.sent[index][2](ok, error, result)

    @staticmethod
    def results_ready(_owner):
        return True

    def patch(self, case):
        for name in ('snapshot', 'core_call_result', 'results_ready'):
            p = mock.patch.object(sa, name, getattr(self, name))
            p.start()
            case.addCleanup(p.stop)


class TestState(unittest.TestCase):

    def test_frozen_snapshot_read_as_a_plain_dict(self):
        FakeFacade(freeze({'sound_on': True, 'speech_on': True, 'player_ok': True, 'speech_ok': False,
                           'gtts_ok': True, 'engine': 'gtts'})).patch(self)
        got = sa.state(None)
        self.assertIs(type(got), dict)
        self.assertEqual(got, {'sound_on': True, 'speech_on': True, 'player_ok': True, 'speech_ok': False,
                               'gtts_ok': True, 'engine': sa.ENGINE_GTTS})
        self.assertTrue(sa.sound_on(None))
        self.assertTrue(sa.speech_on(None))

    def test_no_answer_is_off(self):
        FakeFacade(None).patch(self)
        self.assertEqual(sa.state(None), sa.STATE_OFF)
        self.assertFalse(sa.sound_on(None))

    def test_speech_needs_the_sound(self):
        FakeFacade(freeze({'sound_on': False, 'speech_on': True})).patch(self)
        self.assertFalse(sa.speech_on(None))

    def test_unknown_engine_and_missing_keys(self):
        FakeFacade({'sound_on': 1, 'engine': 'espeak'}).patch(self)
        got = sa.state(None)
        self.assertEqual(got['engine'], sa.ENGINE_LOCAL)
        self.assertIs(got['sound_on'], True)
        self.assertIs(got['player_ok'], False)

    def test_a_broken_read_never_raises(self):
        FakeFacade(RuntimeError('boom')).patch(self)
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(sa.state(None), sa.STATE_OFF)

    def test_engine_names_are_the_ones_of_sound_speech(self):
        from sound import speech
        self.assertEqual((sa.ENGINE_LOCAL, sa.ENGINE_GTTS), (speech.ENGINE_LOCAL, speech.ENGINE_GTTS))
        self.assertEqual(set(sa.ENGINES), set(speech.ENGINES))


class TestSetFlags(unittest.TestCase):

    def setUp(self):
        self.f = FakeFacade()
        self.f.patch(self)

    def test_sent_and_answered_with_the_state_in_force(self):
        got = []
        self.assertTrue(sa.set_flags(None, lambda st, err: got.append((st, err)), sound_on=1, engine='gtts'))
        self.assertEqual(self.f.sent[-1][:2], ('sound.set', {'sound_on': True, 'engine': 'gtts'}))
        self.f.answer(result=freeze({'sound_on': True, 'engine': 'local'}))     # no gTTS: the core kept local
        self.assertEqual(got[0][0]['engine'], sa.ENGINE_LOCAL)
        self.assertEqual(got[0][1], '')

    def test_refused(self):
        got = []
        sa.set_flags(None, lambda st, err: got.append((st, err)), speech_on=False)
        self.f.answer(ok=False, error='no sound')
        self.assertEqual(got, [(None, 'no sound')])

    def test_bad_flags(self):
        for bad in ({}, {'volume': 3}, {'engine': 'espeak'}):
            with self.assertRaises(ValueError):
                sa.set_flags(None, None, **bad)
        self.assertEqual(self.f.sent, [])

    def test_without_done(self):
        sa.set_flags(None, sound_on=True)
        self.f.answer(result={'sound_on': True})        # no callback: nothing breaks


class TestCue(unittest.TestCase):

    def test_every_cue(self):
        f = FakeFacade()
        f.patch(self)
        for name in sa.CUES:
            self.assertTrue(sa.cue(None, name))
        self.assertEqual([(n, a) for n, a, _d in f.sent], [('sound.cue', {'name': n}) for n in sa.CUES])
        f.answer(ok=False, error='x')                   # fire and forget

    def test_unknown_cue(self):
        FakeFacade().patch(self)
        with self.assertRaises(ValueError):
            sa.cue(None, 'disco')

    def test_not_sent(self):
        with mock.patch.object(sa, 'core_call_result', return_value=0):
            self.assertFalse(sa.cue(None, sa.CUE_BELL))


class TestSpeechQueue(unittest.TestCase):
    """ R65 F1 (stress run): the core takes one sound.speak per client at a time (job key ''), a second one was
        refused - channel announcements on fast channel switches got lost. The texts wait in the GUI now """

    def setUp(self):
        from tests.gui_sound_fake import CoreSound
        self.core = CoreSound(answer=False)
        self.core.patch(self)
        self.owner = SimpleNamespace()

    def test_fast_channel_switches_lose_no_announcement_and_keep_the_order(self):
        got = []
        texts = [f'Kanal {n}' for n in (1, 2, 3, 4, 5, 6)]
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            for text in texts:          # six switches before the core answers the first one
                self.assertTrue(sa.speak(self.owner, text, wait=False, done=lambda q, t=text: got.append((t, q))))
            self.assertTrue(sa.speaking(self.owner))
            self.core.release()
        self.assertEqual(self.core.refused, [])
        self.assertEqual([t for t, _w in self.core.spoken], texts)
        self.assertEqual(got, [(t, True) for t in texts])
        self.assertFalse(sa.speaking(self.owner))

    def test_one_at_a_time(self):
        for text in ('a', 'b', 'c'):
            sa.speak(self.owner, text)
        self.assertEqual([t for t, _w in self.core.spoken], ['a'])
        self.core.release_one()
        self.assertEqual([t for t, _w in self.core.spoken], ['a', 'b'])

    def test_queue_is_bounded(self):
        sa.speak(self.owner, 'first')
        for n in range(sa.QUEUE_MAX):
            self.assertTrue(sa.speak(self.owner, f't{n}'))
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(sa.speak(self.owner, 'one too many'))

    def test_a_waiting_text_not_sent_gets_false(self):
        got = []
        sa.speak(self.owner, 'a')
        sa.speak(self.owner, 'b', done=got.append)
        with mock.patch.object(sa, 'core_call_result', return_value=0):
            self.core.release_one()
        self.assertEqual(got, [False])
        self.assertFalse(sa.speaking(self.owner))


class TestStartUpWithoutSubscription(unittest.TestCase):
    """ R65 F2 (stress run): at start-up sound.set / sound.speak went out before the result subscription of the
        UiClient - 'not sent, no result subscription' warnings. Before it, nothing is sent and nothing logged """

    def test_nothing_sent_nothing_logged(self):
        from tests.gui_sound_fake import CoreSound
        core = CoreSound(subscribed=False)
        core.patch(self)
        owner = SimpleNamespace()
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            self.assertFalse(sa.speak(owner, 'Kanal 1'))
            self.assertFalse(sa.set_flags(owner, sound_on=True))
            self.assertFalse(sa.cue(owner, sa.CUE_BELL))
        self.assertEqual(core.spoken, [])
        self.assertFalse(sa.speaking(owner))
        core.subscribed = True
        self.assertTrue(sa.speak(owner, 'Kanal 1'))

    def test_results_ready_of_ui_access(self):
        from gui.guiMain import ui_access
        self.assertFalse(ui_access.results_ready(SimpleNamespace()))
        col = SimpleNamespace(result_waiters={}, results_of=lambda client: client == 'c')
        with mock.patch.object(ui_access, 'client_of', return_value='c'):
            self.assertTrue(ui_access.results_ready(SimpleNamespace(ui_collector=col)))
        with mock.patch.object(ui_access, 'client_of', return_value='other'):
            self.assertFalse(ui_access.results_ready(SimpleNamespace(ui_collector=col)))


class TestSpeak(unittest.TestCase):

    def setUp(self):
        self.f = FakeFacade()
        self.f.patch(self)
        self.owner = SimpleNamespace()

    def test_queued_answer(self):
        got = []
        self.assertTrue(sa.speak(self.owner, 'Kanal 1', wait=False, done=got.append))
        self.assertEqual(self.f.sent[-1][:2], ('sound.speak', {'text': 'Kanal 1', 'wait': False}))
        self.f.answer(result=freeze({'queued': True}))
        self.assertEqual(got, [True])

    def test_not_queued_and_refused(self):
        got = []
        sa.speak(self.owner, 'a', done=got.append)
        self.f.answer(result={'queued': False})
        sa.speak(self.owner, 'b', done=got.append)
        self.f.answer(ok=False, error='off')
        self.assertEqual(got, [False, False])

    def test_the_same_text_is_not_sent_twice_before_the_answer(self):
        self.assertTrue(sa.speak(self.owner, 'buf'))
        self.assertFalse(sa.speak(self.owner, 'buf'))
        self.assertTrue(sa.speak(self.owner, 'other'))      # waits behind 'buf' (R65 F1)
        self.assertFalse(sa.speak(self.owner, 'other'))     # waiting: not taken again
        self.assertEqual(len(self.f.sent), 1)
        self.f.answer(index=0, result={'queued': True})
        self.assertEqual(self.f.sent[-1][1]['text'], 'other')
        self.assertTrue(sa.speak(self.owner, 'buf'))        # answered: may go again, behind 'other'
        self.assertEqual(len(self.f.sent), 2)

    def test_not_sent_is_not_pending(self):
        with mock.patch.object(sa, 'core_call_result', return_value=0):
            self.assertFalse(sa.speak(self.owner, 'x'))
        self.assertTrue(sa.speak(self.owner, 'x'))

    def test_an_error_never_raises(self):
        with mock.patch.object(sa, 'core_call_result', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(sa.speak(self.owner, 'x'))


class TestEngineAndSpeaking(unittest.TestCase):

    def test_engine_of_the_snapshot_or_the_fallback(self):
        FakeFacade(freeze({'engine': 'gtts'})).patch(self)
        self.assertEqual(sa.engine(None, 'local'), 'gtts')
        FakeFacade(None).patch(self)
        self.assertEqual(sa.engine(None, 'gtts'), 'gtts')          # no answer yet: the stored choice
        FakeFacade({'engine': 'espeak'}).patch(self)
        self.assertEqual(sa.engine(None, 'gtts'), 'local')         # an unknown engine: local, as state()

    def test_engine_error_logged_never_raised(self):
        with mock.patch.object(sa, 'snapshot', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(sa.engine(None, 'gtts'), 'gtts')

    def test_speaking_while_a_text_is_pending(self):
        f = FakeFacade()
        f.patch(self)
        owner = SimpleNamespace()
        self.assertFalse(sa.speaking(owner))
        sa.speak(owner, 'x')
        self.assertTrue(sa.speaking(owner))
        f.answer(result={'queued': True})
        self.assertFalse(sa.speaking(owner))


class TestTkFreeAndNoCoreImport(unittest.TestCase):

    def test_imports(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'sound_access.py'), encoding='utf-8') as fh:
            tree = ast.parse(fh.read())
        mods = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        mods |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        # sound.sound_const holds constants only (IMPORT_PURE); the rest of sound.* is the core's player. R82
        # (KOORDINATION decision A): the remote GUI's own player sound.popt_sound, lazily in local_player() only
        allowed = {'sound.sound_const', 'sound.popt_sound'}
        self.assertFalse({m for m in mods if m.split('.')[0] in ('tkinter', 'sound') and m not in allowed}, mods)
        self.assertIn('sound.sound_const', mods)
        top = {n.module for n in tree.body if isinstance(n, ast.ImportFrom)}
        self.assertNotIn('sound.popt_sound', top)               # never at import: lazily, in the remote GUI only

    def test_no_log_on_a_quiet_read(self):
        FakeFacade({'sound_on': True}).patch(self)
        with assert_no_logs(self, 'PoPT'):
            sa.state(None)


if __name__ == '__main__':
    unittest.main()
