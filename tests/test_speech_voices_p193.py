"""
PRIO 193 (user 29.12., KOORDINATION>GUI-2-142): voice of the local speech output - sound/speech.py lists the voices
of the program it speaks with (espeak-ng / espeak, spd-say, say, SAPI) and takes voice / variant / tempo as list
arguments; core/ui_port/sound_port.py: sound.voices, sound.voice_set, sound.voice_test. No real program runs: the
listing call and Popen are doubles. Counter-checks: an option or shell text as voice name never reaches a program,
the factory gives the very same commands as before.
"""
import subprocess
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import COMMANDS, QUERIES, LocalClient
from core.ui_port import sound_port as SP
from sound import speech as sp
from test_sound_ui_port import FakeSound
from test_ui_port_s2_facade import fake_core, tasker_round

ESPEAK_VOICES = """Pty Language       Age/Gender VoiceName          File                 Other Languages
 5  af              --/M      Afrikaans          gmw/af
 5  de              --/M      German             gmw/de
 5  en-gb           --/M      English_(Great_Britain) gmw/en           (en 2)
 5  en-us           --/M      English_(America)  gmw/en-US            (en 3)
"""
ESPEAK_VARIANTS = """Pty Language       Age/Gender VoiceName          File                 Other Languages
 5  variant          --/M      Alex               !v/Alex
 5  variant          --/F      f2                 !v/f2
 5  variant          --/M      m3                 !v/m3
"""
SPD = """         NAME     LANGUAGE      VARIANT
    Afrikaans           af         none
 English (Great Britain)   en-GB         none
"""
SAY = """Alex                en_US    # Most people recognize me by my voice.
Anna                de_DE    # Hallo, ich heiße Anna.
Bad News            en_US    # The light you see at the end of the tunnel.
"""
SAPI = "Microsoft Hedda Desktop\tde-DE\nMicrosoft Zira Desktop\ten-US\n"


def runner(outputs):
    """ subprocess.run double: the output by the program's arguments; records every call """
    calls = []

    def run(cmd, **kw):
        calls.append((list(cmd), kw))
        key = tuple(cmd[1:])
        return SimpleNamespace(stdout=outputs.get(key, '').encode('utf-8'), returncode=0)
    run.calls = calls
    return run


class FakeProc:
    def __init__(self):
        self.stdin = SimpleNamespace(data=b'', write=self._write, close=lambda: None)
        self.returncode = None

    def _write(self, data):
        self.stdin.data += data

    def poll(self):
        return None


def speech(platform, progs, outputs=None):
    """ LocalSpeech for platform with these programs 'installed' and a listing double """
    s = sp.LocalSpeech(platform=platform, run=runner(outputs or {}))
    which = mock.patch.object(sp.shutil, 'which', side_effect=lambda p: f'/usr/bin/{p}' if p in progs else None)
    return s, which


class TestParsers(unittest.TestCase):
    def test_espeak(self):
        self.assertEqual([v['id'] for v in sp.parse_espeak_voices(ESPEAK_VOICES)], ['af', 'de', 'en-gb', 'en-us'])
        self.assertEqual(sp.parse_espeak_voices(ESPEAK_VOICES)[2]['name'], 'English (Great Britain)')
        self.assertEqual([v['id'] for v in sp.parse_espeak_variants(ESPEAK_VARIANTS)], ['Alex', 'f2', 'm3'])

    def test_spd_say_mac_sapi(self):
        self.assertEqual([(v['id'], v['lang']) for v in sp.parse_spd_voices(SPD)],
                         [('Afrikaans', 'af'), ('English (Great Britain)', 'en-GB')])
        self.assertEqual([(v['id'], v['lang']) for v in sp.parse_say_voices(SAY)],
                         [('Alex', 'en_US'), ('Anna', 'de_DE'), ('Bad News', 'en_US')])
        self.assertEqual([v['id'] for v in sp.parse_sapi_voices(SAPI)],
                         ['Microsoft Hedda Desktop', 'Microsoft Zira Desktop'])

    def test_bad_names_never_listed(self):
        """ counter-check: a listing with an option or shell text gives no such voice """
        bad = (' 5  -x              --/M      Bad                gmw/x\n'
               ' 5  de;rm           --/M      Bad                gmw/y\n'
               ' 5  $(id)           --/M      Bad                gmw/z\n')
        self.assertEqual(sp.parse_espeak_voices(ESPEAK_VOICES.splitlines()[0] + '\n' + bad), [])
        for name in ('-v', '--help', 'a;b', '$(id)', '`id`', 'a|b', 'a\nb', '', 'x' * 65, None, 3):
            self.assertFalse(sp.good_name(name), name)
        for name in ('de', 'en-gb', 'm3', 'Bad News', 'Microsoft Zira Desktop', 'English (Great Britain)'):
            self.assertTrue(sp.good_name(name), name)

    def test_rate(self):
        self.assertEqual([sp.clamp_rate(r) for r in (10, 50, 100, 200, 300, 'x', None)],
                         [50, 50, 100, 200, 200, 100, 100])


class TestLocalSpeech(unittest.TestCase):
    def speak(self, s, which, *args, **kw):
        procs = []

        def popen(cmd, **pkw):
            procs.append((cmd, pkw))
            return FakeProc()
        with which, mock.patch.object(sp.subprocess, 'Popen', side_effect=popen):
            handle = s.speak(*args, **kw)
        return handle, procs

    def test_factory_is_the_old_command(self):
        for platform, progs, cmd in (('linux', {'espeak-ng'}, ['/usr/bin/espeak-ng', '-v', 'de']),
                                     ('linux', {'spd-say'}, ['/usr/bin/spd-say', '-w', '-e', '-l', 'de']),
                                     ('darwin', {'say'}, ['/usr/bin/say']),
                                     ('win32', {'powershell'},
                                      ['/usr/bin/powershell', '-NoProfile', '-NonInteractive', '-Command',
                                       sp._PS_SCRIPT])):
            with self.subTest(platform=platform, progs=progs):
                s, which = speech(platform, progs)
                _h, procs = self.speak(s, which, 'Hallo Welt', 'de')
                self.assertEqual(procs[0][0], cmd)
                self.assertNotIn('shell', procs[0][1])
                self.assertEqual(s._run.calls, [])            # no listing for the factory voice

    def test_espeak_voice_variant_rate(self):
        s, which = speech('linux', {'espeak-ng'}, {('--voices',): ESPEAK_VOICES,
                                                   ('--voices=variant',): ESPEAK_VARIANTS})
        with which:
            self.assertEqual(s.voices()['program'], 'espeak-ng')
        _h, procs = self.speak(s, which, 'Hallo', 'de', 'en-gb', 'm3', 150)
        self.assertEqual(procs[0][0], ['/usr/bin/espeak-ng', '-v', 'en-gb+m3', '-s', '262'])
        _h, procs = self.speak(s, which, 'Hallo', 'de', '', 'f2', 100)        # variant with the GUI language
        self.assertEqual(procs[0][0], ['/usr/bin/espeak-ng', '-v', 'de+f2'])

    def test_unknown_voice_gives_the_default(self):
        """ counter-check: a name the program did not list - also an option - is never passed on """
        s, which = speech('linux', {'espeak-ng'}, {('--voices',): ESPEAK_VOICES,
                                                   ('--voices=variant',): ESPEAK_VARIANTS})
        for voice, variant in (('xx', ''), ('--help', ''), ('de;id', ''), ('de', '-a 200'), ('de', 'nope')):
            with self.subTest(voice=voice, variant=variant):
                _h, procs = self.speak(s, which, 'Hallo', 'de', voice, variant)
                self.assertEqual(procs[0][0], ['/usr/bin/espeak-ng', '-v', 'de'])

    def test_spd_and_say_voice(self):
        s, which = speech('linux', {'spd-say'}, {('-L',): SPD})
        _h, procs = self.speak(s, which, 'Hi', 'en', 'English (Great Britain)', '', 80)
        self.assertEqual(procs[0][0], ['/usr/bin/spd-say', '-w', '-e', '-l', 'en', '-y', 'English (Great Britain)',
                                       '-r', '-20'])
        s, which = speech('darwin', {'say'}, {('-v', '?'): SAY})
        _h, procs = self.speak(s, which, 'Hi', 'en', 'Bad News', '', 200)
        self.assertEqual(procs[0][0], ['/usr/bin/say', '-v', 'Bad News', '-r', '350'])

    def test_windows_voice_on_stdin(self):
        s, which = speech('win32', {'powershell'}, {('-NoProfile', '-NonInteractive', '-Command', sp._PS_LIST): SAPI})
        procs = []

        def popen(cmd, **kw):
            proc = FakeProc()
            procs.append((cmd, proc))
            return proc
        with which, mock.patch.object(sp.subprocess, 'Popen', side_effect=popen):
            s.speak('Guten Tag', 'de', 'Microsoft Hedda Desktop', '', 150)
        cmd, proc = procs[0]
        self.assertEqual(cmd[-1], sp._PS_SCRIPT_VOICE)
        self.assertNotIn('Hedda', ' '.join(cmd))                  # the name is never in the command
        self.assertEqual(proc.stdin.data.decode('utf-8'), 'Microsoft Hedda Desktop\t5\nGuten Tag')

    def test_listing_call_and_failures(self):
        s, which = speech('linux', {'espeak-ng'}, {('--voices',): ESPEAK_VOICES})
        with which:
            found = s.voices()
            again = s.voices()
        self.assertEqual(len(found['voices']), 4)
        self.assertEqual(found['variants'], [])
        self.assertEqual(len(s._run.calls), 2)                    # kept: the second call asked nothing
        self.assertEqual(again, found)
        cmd, kw = s._run.calls[0]
        self.assertEqual(cmd, ['/usr/bin/espeak-ng', '--voices'])
        self.assertEqual((kw['timeout'], kw['stdin'], kw.get('shell')), (sp.LIST_TIMEOUT, subprocess.DEVNULL, None))

        def boom(cmd, **kw):
            raise subprocess.TimeoutExpired(cmd, 5)
        s2 = sp.LocalSpeech(platform='linux', run=boom)
        with which:
            self.assertEqual(s2.voices(), {'program': 'espeak-ng', 'voices': [], 'variants': []})
        flood = ESPEAK_VOICES + ' 5  xx  --/M  X  gmw/xx\n' * 200000              # ~6 MB of a broken program
        huge = sp.LocalSpeech(platform='linux', run=runner({('--voices',): flood}))
        with which:
            self.assertEqual(len(huge._ask('/usr/bin/espeak-ng', ['--voices'])), sp.LIST_BYTES)     # KANN 1: cut
            self.assertLessEqual(len(huge.voices()['voices']), sp.LIST_MAX)
        s3, which3 = speech('linux', set())
        with which3:
            self.assertEqual(s3.voices(), {'program': None, 'voices': [], 'variants': []})


class VoiceSound(FakeSound):
    """ FakeSound with the voice methods of POPT_Sound """

    def __init__(self):
        super().__init__()
        self.voice = {'voice': '', 'variant': '', 'rate': 100}
        self.probes = []

    def voices(self, fresh=False):
        return {'program': 'espeak-ng', 'voices': [{'id': 'de', 'name': 'German', 'lang': 'de'}],
                'variants': [{'id': 'm3', 'name': 'm3'}]}

    def set_voice(self, voice='', variant='', rate=100):
        self.voice = {'voice': voice, 'variant': variant, 'rate': rate}
        return dict(self.voice)

    def get_voice(self):
        return dict(self.voice)

    def probe_voice(self, text, voice='', variant='', rate=100):
        self.probes.append((text, voice, variant, rate))
        return True


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.core = fake_core()
        self.snd = VoiceSound()
        self.core.get_sound_modul = lambda: self.snd
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.client = LocalClient(self.core, role='operator')
        self.addCleanup(self.client.close)
        cfg = mock.patch('cfg.popt_config.POPT_CFG.set_guiPARM_main')
        self.saved = cfg.start()
        self.addCleanup(cfg.stop)

    def run_job(self, name, **args):
        rec = []
        sub = self.client.subscribe(lambda kind, f: rec.append(f), kinds={'job_done'})
        job = self.client.call(name, **args)
        for _ in range(200):
            tasker_round(self.core)
            sub.drain()
            done = [f for f in rec if f.get('id') == job]
            if done:
                return done[0]
            threading.Event().wait(0.01)
        self.fail(f'{name}: no job_done')

    def test_registered(self):
        q = QUERIES['sound.voices']
        self.assertEqual((q.role, q.local_only, q.slow), ('operator', True, True))
        for name in ('sound.voice_set', 'sound.voice_test'):
            c = COMMANDS[name]
            self.assertEqual((c.role, c.local_only, c.slow), ('operator', True, True), name)

    def test_voices_answer(self):
        got = SP._sound_voices(self.core)
        self.assertEqual(got['program'], 'espeak-ng')
        self.assertEqual((got['voice'], got['variant'], got['rate'], tuple(got['rate_range'])),
                         ('', '', 100, sp.RATE_RANGE))

    def test_set_saves_and_test_speaks(self):
        done = self.run_job('sound.voice_set', voice='de', variant='m3', rate=120)
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.snd.voice, {'voice': 'de', 'variant': 'm3', 'rate': 120})
        self.saved.assert_called_once_with({'gui_cfg_sprech_voice': 'de', 'gui_cfg_sprech_variant': 'm3',
                                            'gui_cfg_sprech_rate': 120})
        done = self.run_job('sound.voice_test', voice='', variant='', rate=80)
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.snd.probes[0][1:], ('', '', 80))
        self.assertTrue(self.snd.probes[0][0])                    # the sample text of the GUI language

    def test_refused_names_and_rate(self):
        """ counter-check: a name outside the program's list or a tempo outside the range changes nothing """
        for args in ({'voice': 'xx'}, {'voice': '--help'}, {'variant': 'm9'}, {'rate': 49}, {'rate': 201}):
            with self.subTest(args=args):
                done = self.run_job('sound.voice_set', **args)
                self.assertFalse(done['ok'])
                done = self.run_job('sound.voice_test', **args)
                self.assertFalse(done['ok'])
        self.saved.assert_not_called()
        self.assertEqual((self.snd.voice, self.snd.probes), ({'voice': '', 'variant': '', 'rate': 100}, []))


class TestPoptSoundVoice(unittest.TestCase):
    def test_set_voice_cleans_bad_stored_values(self):
        from sound.popt_sound import POPT_Sound
        snd = POPT_Sound.__new__(POPT_Sound)
        self.assertEqual(snd.set_voice('de', 'm3', 120), {'voice': 'de', 'variant': 'm3', 'rate': 120})
        self.assertEqual(snd.set_voice('--x', 'a;b', 999), {'voice': '', 'variant': '', 'rate': 200})
        self.assertEqual(snd.set_voice(None, 3, 'x'), {'voice': '', 'variant': '', 'rate': 100})


if __name__ == '__main__':
    unittest.main()
