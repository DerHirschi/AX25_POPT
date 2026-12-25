"""
R63 (DEV-GUI/berichte/PLAN_R63_GUIMAIN_S2.md 2.): area sound of the S2 facade (core/ui_port/sound_port.py):
sound.state, sound.set, sound.cue, sound.speak; the engine constants in sound.sound_const with aliases in sound.speech.
"""
import threading
import unittest
from unittest import mock

from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient
from core.ui_port import sound_port as SP
from test_ui_port_s2_facade import fake_core, tasker_round
from ui_port_area_check import AreaContract


class FakeSound:
    """ the attributes and methods of sound.popt_sound.POPT_Sound the facade uses """

    def __init__(self, gtts=False, player=True):
        self.master_sound_on = False
        self.master_sprech_on = False
        self._engine = 'local'
        self._gtts = gtts
        self._player = player
        self.played = []
        self.spoken = []

    def set_speech_engine(self, engine):
        if engine == 'gtts' and not self._gtts:
            engine = 'local'
        self._engine = engine
        return engine

    def get_speech_engine(self):
        return self._engine

    def player_available(self):
        return self._player

    def speech_available(self):
        return True

    def is_gTTS(self):
        return self._gtts

    def sprech(self, text, wait=True):
        if not (self.master_sound_on and self.master_sprech_on and text):
            return False
        self.spoken.append((text, wait))
        return True

    def __getattr__(self, name):
        if name.endswith('_sound'):
            return lambda: self.played.append(name)
        raise AttributeError(name)


def _core(snd=None):
    core = fake_core()
    snd = snd or FakeSound()
    core.get_sound_modul = lambda: snd
    return core, snd


class TestSoundUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.sound_port'
    AREA = 'sound'
    SAMPLE_ARGS = {'name': 'bell', 'text': 'test', 'engine': 'local'}

    def make_core(self):
        return _core()[0]


class _Base(unittest.TestCase):

    def setUp(self):
        self.core, self.snd = _core(getattr(self, 'SOUND', None))
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        save = mock.patch.object(SP, '_save')
        self.save = save.start()
        self.addCleanup(save.stop)

    def _client(self, role='operator'):
        client = LocalClient(self.core, role=role)
        self.addCleanup(client.close)
        return client

    def _call(self, cmd, role='operator', **args):
        client = self._client(role)
        rec = []
        sub = client.subscribe(lambda kind, f: rec.append(f), kinds={'job_done'})
        job = client.call(cmd, **args)
        tasker_round(self.core)
        sub.drain()
        return next(f for f in rec if f.get('id') == job)

    def _state(self):
        tasker_round(self.core)
        return self._client().query('sound.state')


class TestSoundState(_Base):

    def test_fields(self):
        self.assertEqual(self._state(), {'sound_on': False, 'speech_on': False, 'player_ok': True,
                                         'speech_ok': True, 'gtts_ok': False, 'engine': 'local'})

    def test_broken_probe_is_false(self):
        self.snd.player_available = mock.Mock(side_effect=OSError('no device'))
        self.assertFalse(self._state()['player_ok'])

    def test_core_without_sound_module(self):
        del self.core.get_sound_modul
        self.assertEqual(self._state(), {'sound_on': False, 'speech_on': False, 'player_ok': False,
                                         'speech_ok': False, 'gtts_ok': False, 'engine': 'local'})

    def test_registered_local_operator(self):
        q = QUERIES['sound.state']
        self.assertEqual((q.kind, q.role, q.local_only, q.refresh_s), ('snapshot', 'operator', True, SP.REFRESH_S))
        for name in ('sound.set', 'sound.cue', 'sound.speak'):
            c = COMMANDS[name]
            self.assertEqual((c.role, c.local_only, c.slow), ('operator', True, False), name)

    def test_viewer_may_not_read_or_call(self):
        tasker_round(self.core)
        with self.assertRaises(Exception):
            self._client('viewer').query('sound.state')
        with self.assertRaises(CommandRefused):
            self._client('viewer').call('sound.cue', name='bell')


class TestSoundSet(_Base):

    def test_switches_answer_new_state_and_mark_dirty(self):
        self.assertFalse(self._state()['sound_on'])             # built once, then cached
        done = self._call('sound.set', sound_on=True, speech_on=True)
        self.assertTrue(done['ok'])
        self.assertEqual((done['result']['sound_on'], done['result']['speech_on']), (True, True))
        self.assertTrue(self.snd.master_sound_on and self.snd.master_sprech_on)
        self.assertTrue(self._state()['sound_on'])              # marked dirty: the next round shows it
        self.save.assert_called_once_with(True, True, None)

    def test_only_given_switches_change(self):
        self.snd.master_sprech_on = True
        done = self._call('sound.set', sound_on=True)
        self.assertEqual((done['result']['sound_on'], done['result']['speech_on']), (True, True))
        self.save.assert_called_once_with(True, None, None)

    def test_explicit_none_keeps(self):
        done = self._call('sound.set', sound_on=None, speech_on=None, engine=None)
        self.assertTrue(done['ok'])
        self.assertFalse(done['result']['sound_on'])

    def test_gtts_missing_answers_real_engine(self):
        done = self._call('sound.set', engine='gtts')
        self.assertTrue(done['ok'])
        self.assertEqual(done['result']['engine'], 'local')
        self.save.assert_called_once_with(None, None, 'local')  # saved as really set

    def test_gtts_missing_not_audited(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self._call('sound.set', engine='gtts')
        sec.audit.assert_not_called()

    def test_unknown_engine_refused_before_run(self):
        with self.assertRaises(CommandRefused):
            self._client().call('sound.set', engine='espeak')
        self.save.assert_not_called()


class TestSoundSetGtts(_Base):
    SOUND = FakeSound(gtts=True)

    def test_logged_and_audited_without_text(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec), \
                self.assertLogs('PoPT', 'INFO') as logs:
            self._call('sound.set', engine='gtts')
        sec.audit.assert_called_once_with('sound', 'engine_gtts')
        self.assertTrue(any('gTTS' in line for line in logs.output))

    def test_audit_failure_never_breaks(self):
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertTrue(self._call('sound.set', engine='gtts')['ok'])

    def test_local_not_audited(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            self._call('sound.set', engine='local')
        sec.audit.assert_not_called()

    def test_gtts_installed(self):
        done = self._call('sound.set', engine='gtts')
        self.assertEqual((done['result']['engine'], done['result']['gtts_ok']), ('gtts', True))


class TestSoundCue(_Base):

    def test_fixed_list(self):
        for name, method in SP.CUES.items():
            with self.subTest(name):
                self.assertTrue(self._call('sound.cue', name=name)['ok'])
                self.assertEqual(self.snd.played[-1], method)
        self.assertEqual(set(SP.CUES), {'bell', 'rx_beep', 'aprs_mail', 'bbs_mail'})

    def test_other_names_refused(self):
        for name in ('disco', '../data/sound/bell.wav', 'BELL', ''):
            with self.subTest(name), self.assertRaises(CommandRefused):
                self._client().call('sound.cue', name=name)
        self.assertEqual(self.snd.played, [])


class TestSoundSpeak(_Base):

    def test_queued_false_when_off(self):
        done = self._call('sound.speak', text='hallo')
        self.assertEqual(done['result'], {'queued': False})

    def test_queued_and_wait(self):
        self.snd.master_sound_on = self.snd.master_sprech_on = True
        self.assertEqual(self._call('sound.speak', text='hallo', wait=False)['result'], {'queued': True})
        self.assertEqual(self.snd.spoken, [('hallo', False)])

    def test_too_long(self):
        self.snd.master_sound_on = self.snd.master_sprech_on = True
        done = self._call('sound.speak', text='x' * (SP.SPEAK_MAX + 1))
        self.assertFalse(done['ok'])
        self.assertEqual(self.snd.spoken, [])


class TestSave(unittest.TestCase):

    def test_writes_gui_parm(self):
        with mock.patch('cfg.popt_config.POPT_CFG') as cfg:
            SP._save(True, None, 'local')
            cfg.set_guiPARM_main.assert_called_once_with({'gui_cfg_sound': True, 'gui_cfg_sprech_engine': 'local'})
            cfg.reset_mock()
            SP._save(None, None, None)
            cfg.set_guiPARM_main.assert_not_called()


class TestEngineConstants(unittest.TestCase):

    def test_aliases(self):
        from sound import sound_const, speech
        self.assertEqual((sound_const.ENGINE_LOCAL, sound_const.ENGINE_GTTS), ('local', 'gtts'))
        self.assertIs(speech.ENGINE_GTTS, sound_const.ENGINE_GTTS)
        self.assertIs(speech.ENGINES, sound_const.ENGINES)


if __name__ == '__main__':
    unittest.main()
