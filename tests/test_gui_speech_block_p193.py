import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 193 (user 29.12., KOORDINATION>GUI-2-142/146): Settings > General > "Speech output" (gui/settings/speech_block.py)
over sound.state / sound.set / sound.voices / sound.voice_set / sound.voice_test (the facade calls are doubles here:
no core, no program): choices, Test / Default, saving with the settings window (only what changed; the Google voice
asks first), the main window's quick switches follow, errors, a late answer after closing; side frame > gear >
Global > "Read aloud" (was "Sprache") > menu "Voice ..." opens this place. The full fit (11 languages x 6 themes):
test_gui_general_settings_fit_langs. Needs a display (xvfb) for the Tk part.
"""
import gc
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from cfg.string_tab import STR_TABLE
from cfg.string_tab_voice import STR_TABLE_VOICE
from fnc.str_fnc import get_strTab
from gui.settings import speech_block as vd

INFO = {'program': 'espeak-ng', 'voices': [{'id': 'de', 'name': 'German', 'lang': 'de'},
                                           {'id': 'en-gb', 'name': 'English (Great Britain)', 'lang': 'en-gb'},
                                           {'id': 'af', 'name': 'Afrikaans', 'lang': 'af'}],
        'variants': [{'id': 'm3', 'name': 'm3'}, {'id': 'Alex', 'name': 'Alex'}],
        'voice': 'en-gb', 'variant': 'm3', 'rate': 120, 'rate_range': [50, 200]}


def en(key):
    return get_strTab(key, 1)


class TestModel(unittest.TestCase):
    def test_choices(self):
        voices = vd.voice_choices(INFO, en)
        self.assertEqual(voices[0], (en('vc_default'), ''))
        self.assertEqual([i for _t, i in voices], ['', 'af', 'en-gb', 'de'])     # by name: Afrikaans, English, German
        self.assertEqual(voices[2][0], 'English (Great Britain) (en-gb)')
        self.assertEqual([i for _t, i in vd.variant_choices(INFO, en)], ['', 'Alex', 'm3'])
        self.assertEqual(vd.voice_choices({}, en), [(en('vc_default'), '')])
        twice = {'voices': [{'id': 'a', 'name': 'X'}, {'id': 'b', 'name': 'X'}]}
        self.assertEqual(len({t for t, _i in vd.voice_choices(twice, en)}), 3)     # never two equal texts

    def test_args(self):
        self.assertEqual(vd.args_of('de', 'm3', ' 120 '), ({'voice': 'de', 'variant': 'm3', 'rate': 120}, None))
        for bad in ('49', '201', 'x', ''):
            self.assertEqual(vd.args_of('de', '', bad), (None, 'vc_rate'), bad)

    def test_texts(self):
        for key, row in STR_TABLE_VOICE.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in row), key)
            self.assertIs(STR_TABLE[key], row)
        for lang in range(11):
            self.assertIn('{prog}', STR_TABLE['vc_program'][lang])
            self.assertIn('{err}', STR_TABLE['vc_failed'][lang])
        self.assertEqual(STR_TABLE['gtab_glb_speech'][:2], ('Vorlesen', 'Read aloud'))   # not 'Sprache' any more


class TestHelp(unittest.TestCase):
    LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')     # in the order of STR_TABLE

    def test_topic_names_the_real_labels(self):
        """ HELP SPEECH in every language with the texts the GUI shows (the way to the switch and the dialog) """
        import os
        for lang_ind, lang in enumerate(self.LANGS):
            with self.subTest(lang=lang):
                with open(os.path.join('data', 'help', lang, 'topics', 'speech.txt'), encoding='utf-8') as f:
                    text = f.read()
                self.assertTrue(all(len(line) <= 79 for line in text.splitlines()))
                flat = ' '.join(text.split())
                for key in ('gtab_glb_snd_pause', 'gtab_glb_speech', 'sprech', 'gtab_glb_voice_local', 'vc_menu',
                            'vc_test', 'vc_factory', 'settings', 'side_tab_global', 'sprech_gtts'):
                    self.assertIn(get_strTab(key, lang_ind), flat, key)
                self.assertIn('\u2699 ' + get_strTab('settings', lang_ind), flat)      # the gear tab (GUI-2-144)
                way = f"{get_strTab('settings', lang_ind)} › {get_strTab('general_settings', lang_ind).strip()} › "
                self.assertIn(way + get_strTab('gen_tab_speech', lang_ind), flat)      # where "Voice ..." leads


class _Tk(unittest.TestCase):
    STATE = {'sound_on': True, 'speech_on': False, 'player_ok': True, 'speech_ok': True, 'gtts_ok': True,
             'engine': 'local'}

    def setUp(self):
        self.addCleanup(gc.collect)
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self._destroy)
        self.main = SimpleNamespace(main_win=self.root, setting_sprech=tk.BooleanVar(self.root, False),
                                    setting_sprech_gtts=tk.BooleanVar(self.root, False))
        self.owner = SimpleNamespace(get_root_gui=lambda: self.main)            # the settings window
        self.asked, self.sent, self.flags = [], [], []
        self.answer_ticket = 7
        from gui.guiMain import sound_access
        patches = (
            mock.patch.object(vd.core_link, 'query_then',      # R82: slow query, answer with job_done
                              side_effect=lambda owner, name, done, **a: self.asked.append((owner, name, done))
                              or self.answer_ticket),
            mock.patch.object(vd.core_link, 'call_result',
                              side_effect=lambda owner, name, done, **a: self.sent.append((name, a, done)) or (9, '')),
            mock.patch.object(sound_access, 'state', side_effect=lambda owner: dict(self.STATE)),
            mock.patch.object(sound_access, 'set_flags',
                              side_effect=lambda owner, done, **f: self.flags.append((owner, f, done)) or True),
            mock.patch.object(vd.messagebox, 'askyesno', return_value=True))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.ask = vd.messagebox.askyesno

    def _destroy(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def block(self, lang=1):
        b = vd.SpeechBlock(self.root, self.owner, lambda key: get_strTab(key, lang))
        b.pack()
        return b


class TestBlock(_Tk):
    def test_loads_and_selects_the_current_voice(self):
        b = self.block()
        self.assertEqual(self.asked[0][:2], (self.owner, 'sound.voices'))
        self.assertEqual(str(b._voice_box.cget('state')), 'disabled')            # nothing to choose before the list
        self.assertEqual((b._on_var.get(), b._engine_var.get()), (False, 'local'))
        self.asked[0][2](True, '', INFO)
        self.assertEqual(b._program.cget('text'), 'Program: espeak-ng')
        self.assertEqual(b._voice_var.get(), 'English (Great Britain) (en-gb)')
        self.assertEqual((b._variant_var.get(), b._rate_var.get()), ('m3', '120'))
        self.assertEqual(str(b._voice_box.cget('state')), 'readonly')
        self.assertFalse(b.has_changes())                                       # the loaded values are no change
        self.assertFalse(b.save())
        self.assertEqual((self.sent, self.flags), ([], []))

    def test_test_default_and_save_voice(self):
        b = self.block()
        self.asked[0][2](True, '', INFO)
        b._voice_var.set('German (de)')
        b._rate_var.set('80')
        b._test()
        self.assertEqual(self.sent[-1][:2], ('sound.voice_test', {'voice': 'de', 'variant': 'm3', 'rate': 80}))
        self.assertTrue(b.has_changes())                                        # a test saves nothing
        b._factory()
        self.assertEqual((b._voice_var.get(), b._variant_var.get(), b._rate_var.get()),
                         (en('vc_default'), en('vc_variant_none'), '100'))
        self.assertTrue(b.save())
        self.assertEqual(self.sent[-1][:2], ('sound.voice_set', {'voice': '', 'variant': '', 'rate': 100}))
        self.assertEqual(self.flags, [])                                        # on/off and engine unchanged
        self.assertFalse(b.has_changes())

    def test_remote_gui_says_where_the_test_plays(self):
        """ PRIO 193 follow-up: a remote admin's test sounds at the core's computer - the status line says so;
            counter-check: at the core's own GUI the line stays empty """
        from unittest import mock
        b = self.block()
        self.asked[0][2](True, '', INFO)
        with mock.patch.object(vd, 'remote_gui', return_value=True):
            b._test()
        self.assertEqual(b._status.cget('text'), en('vc_test_core'))
        self.assertEqual(self.sent[-1][0], 'sound.voice_test')
        with mock.patch.object(vd, 'remote_gui', return_value=False):
            b._test()
        self.assertEqual(b._status.cget('text'), '')

    def test_remote_gui_from_the_mirror(self):
        from types import SimpleNamespace
        from unittest import mock
        for mirror, want in ((SimpleNamespace(remote=True), True), (SimpleNamespace(remote=False), False),
                             (SimpleNamespace(), False), (None, False)):
            with mock.patch('gui.guiMain.ui_access.mirror_of', return_value=mirror):
                self.assertIs(vd.remote_gui(object()), want)
        with mock.patch('gui.guiMain.ui_access.mirror_of', side_effect=RuntimeError('x')):
            self.assertFalse(vd.remote_gui(object()))

    def test_switches_and_google_asks(self):
        b = self.block()
        self.asked[0][2](True, '', INFO)
        b._on_var.set(True)
        b._engine_var.set('gtts')
        self.ask.return_value = False                                           # privacy question: no
        self.assertTrue(b.save())
        self.assertEqual(self.flags[-1][1], {'speech_on': True})
        self.assertEqual(b._engine_var.get(), 'local')
        self.ask.return_value = True
        b._engine_var.set('gtts')
        b.save()
        self.assertEqual(self.flags[-1][1], {'engine': 'gtts'})
        self.assertEqual(self.flags[-1][0], self.main)
        self.flags[-1][2](dict(self.STATE, speech_on=True, engine='gtts'), '')    # answer of sound.set
        self.assertEqual((self.main.setting_sprech.get(), self.main.setting_sprech_gtts.get()), (True, True))
        self.assertEqual(self.sent, [])

    def test_no_gtts_disables_google(self):
        self.STATE = dict(self.STATE, gtts_ok=False)
        b = self.block()
        self.assertEqual(str(b._gtts_radio.cget('state')), 'disabled')

    def test_errors_and_late_answers(self):
        b = self.block()
        self.asked[0][2](True, '', INFO)
        b._rate_var.set('500')
        self.assertEqual(b.errors(), [('sprech_rate', 'cfg_err_number', (en('vc_rate'), 50, 200))])
        b._test()
        self.assertEqual(self.sent, [])                                         # refused here already
        self.assertIn('50', b._status.cget('text'))
        b._rate_var.set('100')
        self.assertEqual(b.errors(), [])
        b._test()
        self.sent[-1][2](False, 'unknown voice', None)
        self.assertIn('unknown voice', b._status.cget('text'))
        b.destroy()
        self.sent[-1][2](True, '', None)                                        # late: no error
        self.asked[0][2](True, '', INFO)

    def test_no_answer_asks_again(self):
        """ R82 integration (NETMAP-LEER R73): sound.voices without answer is asked again after a growing wait;
            a real answer ends it (also 'no program'); counter-check: an answer asks nothing more """
        again = []
        with mock.patch.object(vd, 'after_again', side_effect=lambda w, a, fnc: again.append(fnc) or True):
            b = self.block()
            self.asked[0][2](False, 'timeout', None)
            self.assertEqual(b._program.cget('text'), en('vc_no_answer'))
            self.assertEqual(len(again), 1)
            again[0]()                                                          # the wait is over
            self.assertEqual(len(self.asked), 2)
            self.asked[1][2](True, '', INFO)
            self.assertEqual(b._program.cget('text'), 'Program: espeak-ng')
            self.assertEqual(len(again), 1)
            self.answer_ticket = 0                                              # not sent at all: also again
            b._ask()
            self.assertEqual(len(again), 2)

    def test_no_core_and_no_program(self):
        self.answer_ticket = 0
        b = self.block()
        self.assertEqual(b._program.cget('text'), en('vc_no_answer'))
        b.destroy()
        self.answer_ticket = 7
        b = self.block()
        self.asked[-1][2](True, '', dict(INFO, program=None, voices=[], variants=[]))
        self.assertEqual(b._program.cget('text'), en('vc_none'))
        self.assertEqual(str(b._test_btn.cget('state')), 'disabled')
        self.assertFalse(b.save())


class TestGeneralPage(unittest.TestCase):
    def test_hooks(self):
        """ General: the block on its own inner tab, its errors / changes / save join the page's (source) """
        import inspect
        from gui.settings import guiGeneralSettings as gs
        src = inspect.getsource(gs.GeneralSettings)
        for line in ("self._speech = SpeechBlock(page(PAGE_KEY), root_win, self._get)",
                     "self.errors += self._speech.errors()",
                     "speech = self._speech is not None and self._speech.save()",
                     "self._speech is not None and self._speech.has_changes()", "if not self._remote:"):
            self.assertIn(line, src)


class TestMenuEntry(unittest.TestCase):
    def test_side_global_menu_opens_general_speech(self):
        import inspect
        from gui.guiMain.frames import side_global as sg
        src = inspect.getsource(sg)
        self.assertIn("menu.add_command(label=self._tr('vc_menu'), command=self._open_voice_dialog)", src)
        side = SimpleNamespace(_root=object(), _tr=en)
        with mock.patch.object(vd, 'open_speech_settings', return_value='block') as opener:
            self.assertEqual(sg.GlobalTab._open_voice_dialog(side), 'block')
        self.assertEqual(opener.call_args[0], (side._root,))

    def test_open_speech_settings(self):
        page = mock.Mock()
        page.show_speech.return_value = 'block'
        win = mock.Mock()
        win.show_tab.return_value = True
        win.page.return_value = page
        manager = mock.Mock()
        manager.get_settings_windows.return_value = [win]
        main = SimpleNamespace(toplevel_manager=manager)
        self.assertEqual(vd.open_speech_settings(main), 'block')
        manager.open_settings_window.assert_called_once_with('all_sett')
        win.show_tab.assert_called_once_with('general_settings')
        self.assertIsNone(vd.open_speech_settings(SimpleNamespace()))


if __name__ == '__main__':
    unittest.main()
