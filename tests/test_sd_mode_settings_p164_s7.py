"""PRIO 164 S7 (DEV-GUI-2): the SD card settings - Tk-free model gui/settings/sd_mode_model.py over cfg/sd_mode
(DEV-Core S2): fields and limits from the one source, round trip, refused values keep the old config, the state
line of sd.status in every language, texts complete. The fourth inner tab "SD card" of the settings page Database
(user 29.12.): its fields, save into sd_mode_cfg, errors, the state line from the answer of sd.status; its fit is
test_db_settings_tab.TestFit (all languages)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from cfg import sd_mode
from cfg.string_tab import STR_TABLE
from fnc.str_fnc import get_strTab
from gui.settings import sd_mode_model as m


def de(key):
    return get_strTab(key, 0)


def en(key):
    return get_strTab(key, 1)


class TestModel(unittest.TestCase):
    def test_fields_are_the_config(self):
        self.assertEqual([k for k, _t in m.FIELDS], list(sd_mode.DEFAULTS))
        self.assertEqual({k for k, t in m.FIELDS if t == 'int'}, set(sd_mode.LIMITS))
        for key in sd_mode.LIMITS:
            self.assertEqual(m.limits(key), sd_mode.LIMITS[key])

    def test_factory_form(self):
        self.assertEqual(m.form_from_cfg(sd_mode.getNew_sd_mode_cfg()),
                         {'mode': 'auto', 'checkpoint_idle_s': '600', 'stat_flush_s': '600', 'autosave_min': '240',
                          'notify_beat_s': '1800', 'fwd_paths_days': '3650'})
        self.assertFalse(m.has_changes(m.form_from_cfg({}), {}))

    def test_round_trip(self):
        old = sd_mode.getNew_sd_mode_cfg()
        form = dict(m.form_from_cfg(old), mode='on', checkpoint_idle_s=' 30 ', stat_flush_s='3600',
                    autosave_min='10', notify_beat_s='7200', fwd_paths_days='30')
        new, errors = m.collect(form, old, de)
        self.assertEqual(errors, [])
        self.assertEqual(new, {'mode': 'on', 'checkpoint_idle_s': 30, 'stat_flush_s': 3600, 'autosave_min': 10,
                               'notify_beat_s': 7200, 'fwd_paths_days': 30})
        self.assertEqual(sd_mode.normalize_sd_mode_cfg(new), new)       # the core takes it as it is
        self.assertFalse(m.has_changes(m.form_from_cfg(new), new))
        self.assertTrue(m.has_changes(form, old))

    def test_refused_values_keep_the_old_config(self):
        old = dict(sd_mode.getNew_sd_mode_cfg(), mode='off')
        for key, bad in (('checkpoint_idle_s', '29'), ('stat_flush_s', '3601'), ('autosave_min', '9'),
                         ('notify_beat_s', 'x'), ('fwd_paths_days', '12.5'), ('fwd_paths_days', '')):
            with self.subTest(key=key, bad=bad):
                form = dict(m.form_from_cfg(old), **{key: bad})
                new, errors = m.collect(form, old, de)
                low, high = sd_mode.LIMITS[key]
                self.assertEqual(errors, [(key, 'db_err_range', (de(m.label_key(key)), low, high))])
                self.assertEqual(new, old)
        new, errors = m.collect(dict(m.form_from_cfg(old), mode='maybe'), old, de)
        self.assertEqual((new, [e[:2] for e in errors]), (old, [('mode', 'db_err_field')]))

    def test_choices(self):
        self.assertEqual(list(m.choice_texts(de).values()), list(sd_mode.MODES))
        self.assertEqual(list(m.choice_texts(en)), ['automatic', 'on', 'off'])


class TestStateLine(unittest.TestCase):
    def test_the_states(self):
        for state, text in (
                ({'mode': 'auto', 'active': True, 'reason': 'auto: mmcblk0'}, 'Now: active (detected: mmcblk0)'),
                ({'mode': 'auto', 'active': True, 'reason': 'auto: Raspberry Pi'},
                 'Now: active (detected: Raspberry Pi)'),
                ({'mode': 'auto', 'active': True, 'reason': 'auto: removable sdb'},
                 'Now: active (detected: USB stick sdb)'),
                ({'mode': 'auto', 'active': False, 'reason': 'auto: unknown'}, 'Now: off (detected: no SD card)'),
                ({'mode': 'auto', 'active': False, 'reason': 'auto: nvme0n1'}, 'Now: off (detected: nvme0n1)'),
                ({'mode': 'on', 'active': True, 'reason': 'on'}, 'Now: active (as set)'),
                ({'mode': 'off', 'active': False, 'reason': 'off'}, 'Now: off (as set)')):
            with self.subTest(state=state):
                self.assertEqual(m.status_text(state, en), text)

    def test_unknown_state(self):
        for state in (None, {}, {'mode': 'x'}, 'on', []):
            self.assertIsNone(m.status_text(state, en))

    def test_core_state_reads(self):
        """ the state of cfg/sd_mode itself (what sd.status answers) gives a line """
        st = sd_mode.init({'mode': 'off'}, '.')
        try:
            self.assertEqual(m.status_text(st, en), 'Now: off (as set)')
        finally:
            sd_mode.init({'mode': 'auto'}, '/nonexistent-p164')


class TestTexts(unittest.TestCase):
    KEYS = (['sd_settings', 'sd_hint_restart', 'sd_state_line', 'sd_state_unknown', 'sd_state_active',
             'sd_state_off', 'sd_state_detected', 'sd_state_set', 'sd_reason_pi', 'sd_reason_unknown',
             'sd_reason_removable'] + [f'sd_mode_{mode}' for mode in sd_mode.MODES]
            + [m.label_key(k) for k, _t in m.FIELDS] + [m.tip_key(k) for k, _t in m.FIELDS])

    def test_every_language(self):
        for key in self.KEYS:
            with self.subTest(key=key):
                row = STR_TABLE[key]
                self.assertEqual(len(row), 11)
                self.assertTrue(all(isinstance(t, str) and t.strip() for t in row))
        for lang in range(11):
            self.assertIn('{state}', STR_TABLE['sd_state_line'][lang])
            self.assertIn('{detail}', STR_TABLE['sd_state_line'][lang])
            self.assertIn('{what}', STR_TABLE['sd_state_detected'][lang])
            self.assertIn('{dev}', STR_TABLE['sd_reason_removable'][lang])

    def test_labels_like_the_schema(self):
        """ DE/EN labels as in cfg/schema/sd_mode.py (DEV-Core) """
        from cfg.schema.sd_mode import ENTRIES
        for entry in ENTRIES:
            key = entry['path'].rsplit('.', 1)[1]
            self.assertEqual((de(m.label_key(key)), en(m.label_key(key))), tuple(entry['label']), key)


class TestHelp(unittest.TestCase):
    LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')

    def test_topic_in_every_language_with_the_values(self):
        """ HELP SD_CARD: defaults and limits as cfg/sd_mode has them (one source - the help must follow) """
        import os
        for lang in self.LANGS:
            with self.subTest(lang=lang):
                path = os.path.join('data', 'help', lang, 'topics', 'sd_card.txt')
                with open(path, encoding='utf-8') as f:
                    text = f.read()
                lines = text.splitlines()
                self.assertTrue(all(len(line) <= 79 for line in lines))
                self.assertTrue(any(line.startswith('@short ') for line in lines))
                flat = ' '.join(text.split())
                for key, (low, high) in sd_mode.LIMITS.items():
                    self.assertIn(f'({sd_mode.DEFAULTS[key]} ', flat, key)
                    self.assertIn(f', {low}-{high})', flat, key)
                self.assertIn('mmcblk0', flat)


from test_db_settings_tab import GuiCase  # noqa: E402  (display check and the db_cfg doubles)


class TestTab(GuiCase):
    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        self.stored['sd'] = dict(sd_mode.getNew_sd_mode_cfg())
        get, put = POPT_CFG.get_CFG_by_key, POPT_CFG.set_CFG_by_key

        def get_key(key):
            return dict(self.stored['sd']) if key == m.CFG_KEY else get(key)

        def set_key(key, value):
            if key != m.CFG_KEY:
                return put(key, value)
            self.stored['sd'] = value
        for patch in (mock.patch.object(POPT_CFG, 'get_CFG_by_key', get_key),
                      mock.patch.object(POPT_CFG, 'set_CFG_by_key', set_key)):
            patch.start()
            self.patches.append(patch)

    def sd_tab_text(self, tab):
        nb = next(w for w in tab.winfo_children() if w.winfo_class() == 'TNotebook')
        return [nb.tab(i, 'text').strip() for i in nb.tabs()]

    def test_fourth_tab_with_the_fields(self):
        tab = self.page()
        self.assertEqual(self.sd_tab_text(tab)[-1], tab._get('sd_settings'))
        self.assertEqual(len(self.sd_tab_text(tab)), 4)
        self.assertEqual(list(tab._sd_vars), [k for k, _t in m.FIELDS])
        self.assertEqual(tab._sd_vars['mode'].get(), tab._get('sd_mode_auto'))
        self.assertEqual(tab._sd_state.cget('text'), tab._get('sd_state_unknown'))     # no core in the test
        self.assertFalse(tab.has_changes())
        tab.destroy_win()

    def test_field_help_behind_info_icons(self):
        """ GUI-2-145 (full fit): every field's help is an ⓘ tooltip, none is a line of the tab (it was the tallest
            page: 22..60 px over the room with the error lines) """
        from gui.gui_classes.guiCL_info import INFO
        tab = self.page()
        nb = next(w for w in tab.winfo_children() if w.winfo_class() == 'TNotebook')
        page = tab.nametowidget(nb.tabs()[-1])
        icons, lines = [], []

        def walk(w):
            if w.winfo_class() == 'TLabel':
                (icons if w.cget('text') == INFO else lines).append(getattr(w, 'info_text', w.cget('text')))
            for c in w.winfo_children():
                walk(c)
        walk(page)
        tips = [tab._get(m.tip_key(k)) for k, _t in m.FIELDS]
        self.assertEqual(icons, tips)
        self.assertFalse(set(tips) & set(lines))
        tab.destroy_win()

    def test_save_and_errors(self):
        tab = self.page()
        tab._sd_vars['mode'].set(tab._get('sd_mode_off'))
        tab._sd_vars['stat_flush_s'].set('900')
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        self.assertEqual(self.stored['sd'], dict(sd_mode.getNew_sd_mode_cfg(), mode='off', stat_flush_s=900))
        self.assertFalse(tab.has_changes())
        tab._sd_vars['notify_beat_s'].set('599')
        self.assertFalse(tab.save_config())
        self.assertIn('600', tab._error_label.cget('text'))
        self.assertEqual(self.stored['sd']['notify_beat_s'], 1800)
        tab.destroy_win()

    def test_db_save_leaves_sd_alone(self):
        tab = self.page()
        tab._vars['keep_daily'].set('5')
        before = self.stored['sd']
        self.assertTrue(tab.save_config())
        self.assertIs(self.stored['sd'], before)                # not written when unchanged
        tab.destroy_win()

    def test_state_line_from_the_answer(self):
        tab = self.page()
        tab._show_sd_state({'mode': 'auto', 'active': True, 'reason': 'auto: mmcblk0'})
        self.assertEqual(tab._sd_state.cget('text'),
                         m.status_text({'mode': 'auto', 'active': True, 'reason': 'auto: mmcblk0'}, tab._get))
        tab._show_sd_state(None)                                # refused / no answer
        self.assertEqual(tab._sd_state.cget('text'), tab._get('sd_state_unknown'))
        tab.destroy_win()
        tab._show_sd_state({'mode': 'on', 'active': True, 'reason': 'on'})       # a late answer: no error

    def test_asks_without_waiting(self):
        with mock.patch('gui.settings.core_link.query_async', return_value=7) as ask, \
                mock.patch('gui.settings.core_link.query', side_effect=AssertionError('waits')):
            tab = self.page()
        self.assertEqual(ask.call_args[0][1], 'sd.status')
        ask.call_args[0][2](True, '', {'mode': 'on', 'active': True, 'reason': 'on'})
        self.assertEqual(tab._sd_state.cget('text'), m.status_text({'mode': 'on', 'active': True}, tab._get))
        tab.destroy_win()


if __name__ == '__main__':
    unittest.main()
