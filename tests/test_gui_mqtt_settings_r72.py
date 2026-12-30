import cli  # noqa: F401  (import order: avoids circular imports)
"""
R72 PRIO 107 step 6 (user decision N195): settings page "MQTT / Home Assistant" - model gui/settings/mqtt_model.py,
texts cfg/string_tab_mqtt.py, page gui/settings/guiMqttSettings.py (module auto, navigation group services).
"""
import os
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import patch

from cfg.mqtt_cfg import ENTITY_GROUPS, PASS_MAX, getNew_mqtt_cfg, normalize_mqtt_cfg
from cfg.popt_config import Main_CFG
from cfg.string_tab import STR_TABLE
from cfg.string_tab_mqtt import STR_TABLE_MQTT
from cfg_tmpdir import TmpDataDirMixin
from gui.settings import mqtt_model as mm
from tests.display_ok import display_ok

SECRET = 'pw-' + 'x' * 6        # a stand-in password, never real


def cfg_with(**kw):
    cfg = getNew_mqtt_cfg()
    cfg.update(kw)
    return normalize_mqtt_cfg(cfg)


class TestForm(unittest.TestCase):
    def test_round_trip_without_changes(self):
        cfg = cfg_with(enabled=True, host='broker.example', user='u', mqtt_pass=SECRET, prefix='popt/md1abc')
        form = mm.form_from_cfg(cfg)
        self.assertFalse(mm.has_changes(cfg, form))
        self.assertEqual(mm.collect(cfg, form), (cfg, []))

    def test_password_never_in_the_form(self):
        form = mm.form_from_cfg(cfg_with(mqtt_pass=SECRET))
        self.assertNotIn('mqtt_pass', form)
        self.assertNotIn(SECRET, repr(form))

    def test_password_keep_new_delete(self):
        cfg = cfg_with(host='broker.example', mqtt_pass=SECRET)
        form = mm.form_from_cfg(cfg)
        self.assertEqual(mm.collect(cfg, form, mm.KEEP)[0]['mqtt_pass'], SECRET)
        self.assertEqual(mm.collect(cfg, form, ' new pass ')[0]['mqtt_pass'], ' new pass ')    # spaces belong to it
        self.assertEqual(mm.collect(cfg, form, mm.DELETE)[0]['mqtt_pass'], '')
        self.assertTrue(mm.password_set(cfg))
        self.assertFalse(mm.password_set(getNew_mqtt_cfg()))

    def test_bad_password_is_an_error_not_dropped(self):
        """ WEB-54 KANN 1: a control character or a too long password is reported, nothing is saved """
        cfg = cfg_with(host='broker.example', mqtt_pass=SECRET)
        for bad in ('a\nb', 'a\x00', 'x' * (PASS_MAX + 1)):
            new, errors = mm.collect(cfg, mm.form_from_cfg(cfg), bad)
            self.assertEqual(new, cfg)
            self.assertEqual(errors, [('mqtt_pass', 'mqtt_s_err_pass', (PASS_MAX,))])

    def test_field_errors(self):
        cfg = getNew_mqtt_cfg()
        cases = {
            'host': ('bad host!', 'mqtt_s_err_text'),
            'port': ('0', 'mqtt_s_err_range'),
            'publish_interval_s': ('5', 'mqtt_s_err_range'),
            'client_id': ('popt id', 'mqtt_s_err_text'),
            'prefix': ('popt/#', 'mqtt_s_err_prefix'),
            'discovery_prefix': ('/ha', 'mqtt_s_err_prefix'),
            'user': ('a\tb', 'mqtt_s_err_text'),
        }
        for field, (value, key) in cases.items():
            with self.subTest(field=field):
                form = mm.form_from_cfg(cfg)
                form[field] = value
                new, errors = mm.collect(cfg, form)
                self.assertEqual(new, normalize_mqtt_cfg(cfg))
                self.assertEqual([(e[0], e[1]) for e in errors], [(field, key)])

    def test_on_needs_a_broker(self):
        form = mm.form_from_cfg(getNew_mqtt_cfg())
        form['enabled'] = True
        self.assertEqual(mm.collect(getNew_mqtt_cfg(), form)[1], [('host', 'mqtt_s_err_no_host', ())])
        form['host'] = 'broker.example'
        self.assertTrue(mm.collect(getNew_mqtt_cfg(), form)[0]['enabled'])

    def test_values_taken(self):
        form = mm.form_from_cfg(getNew_mqtt_cfg())
        form.update(host=' broker.example ', port='8883', tls=True, prefix='popt/md2xyz', discovery_prefix='',
                    publish_interval_s='120', commands=True)
        form['entities'] = dict(form['entities'], gpio_in=True, sensors=False)
        new, errors = mm.collect(getNew_mqtt_cfg(), form)
        self.assertEqual(errors, [])
        self.assertEqual((new['host'], new['port'], new['tls'], new['prefix'], new['publish_interval_s']),
                         ('broker.example', 8883, True, 'popt/md2xyz', 120))
        self.assertEqual(new['discovery_prefix'], 'homeassistant')      # empty: the default
        self.assertTrue(new['commands'])
        self.assertEqual((new['entities']['gpio_in'], new['entities']['sensors']), (True, False))

    def test_stations_not_offered_and_kept(self):
        """ KOORDINATION (R72 gap audit): 'stations' is not built - not on the page; a stored value stays """
        self.assertNotIn('stations', mm.ENTITIES)
        self.assertEqual(set(mm.ENTITIES) | set(mm.NOT_BUILT), set(ENTITY_GROUPS))
        cfg = cfg_with(host='broker.example')
        cfg['entities'] = dict(cfg['entities'], stations=True)
        form = mm.form_from_cfg(cfg)
        self.assertNotIn('stations', form['entities'])
        form['entities'] = dict(form['entities'], stations=False)       # not offered: never taken from a form
        new, errors = mm.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertIs(new['entities']['stations'], True)

    def test_has_changes_ignores_spaces_around(self):
        cfg = cfg_with(host='broker.example')
        form = mm.form_from_cfg(cfg)
        form['host'] = 'broker.example  '
        self.assertFalse(mm.has_changes(cfg, form))
        form['entities'] = dict(form['entities'], notify=True)
        self.assertTrue(mm.has_changes(cfg, form))

    def test_port_follows_tls_only_from_the_usual_port(self):
        self.assertEqual(mm.port_for_tls('1883', True), '8883')
        self.assertEqual(mm.port_for_tls('8883', False), '1883')
        self.assertEqual(mm.port_for_tls('1884', True), '1884')
        self.assertEqual(mm.port_for_tls('8883', True), '8883')

    def test_remote_gui_greys_what_is_off(self):
        self.assertEqual(mm.locked_on(getNew_mqtt_cfg(), False), frozenset())
        self.assertEqual(mm.locked_on(getNew_mqtt_cfg(), True), frozenset({'enabled', 'commands'}))
        self.assertEqual(mm.locked_on(cfg_with(enabled=True, host='h'), True), frozenset({'commands'}))
        self.assertEqual(mm.locked_on(cfg_with(enabled=True, host='h', commands=True), True), frozenset())

    def test_open_local_only_as_the_core(self):
        from core.ui_port import net_admin
        self.assertEqual(set(mm.OPEN_LOCAL_ONLY), set(net_admin.OPEN_LOCAL_ONLY['mqtt_cfg']))

    def test_commands_on_asks(self):
        form = mm.form_from_cfg(getNew_mqtt_cfg())
        self.assertFalse(mm.needs_confirm_commands(getNew_mqtt_cfg(), form))
        form['commands'] = True
        self.assertTrue(mm.needs_confirm_commands(getNew_mqtt_cfg(), form))
        self.assertFalse(mm.needs_confirm_commands(cfg_with(commands=True), form))

    def test_hints(self):
        form = mm.form_from_cfg(getNew_mqtt_cfg())
        self.assertEqual(mm.hints(getNew_mqtt_cfg(), form, call='MD1ABC-7'), [('mqtt_s_prefix_now', ('popt/md1abc',))])
        form['user'] = 'u'
        self.assertIn(('mqtt_s_plain_warn', ()), mm.hints(getNew_mqtt_cfg(), form))
        form.update(user='', tls=False)
        self.assertIn(('mqtt_s_plain_warn', ()), mm.hints(getNew_mqtt_cfg(), form, password=SECRET))
        self.assertNotIn(('mqtt_s_plain_warn', ()), mm.hints(getNew_mqtt_cfg(), form, password=mm.DELETE))
        form.update(user='u', tls=True, prefix='own/x')
        self.assertEqual(mm.hints(getNew_mqtt_cfg(), form), [('mqtt_s_prefix_now', ('own/x',))])


class TestNumbersAsciiOnly(unittest.TestCase):
    """ R72 bug hunt: port and interval take ASCII digits only (int() alone took '1_883', '+1883', '\u0663') """
    def test_strange_numbers_refused(self):
        cfg = dict(getNew_mqtt_cfg(), host='broker.example')
        for field in ('port', 'publish_interval_s'):
            for text in ('1_883', '+1883', '\u0663\u0660', '18 83', '0x50', '-1'):
                form = mm.form_from_cfg(cfg)
                form[field] = text
                new, errors = mm.collect(cfg, form)
                self.assertEqual([e[:2] for e in errors], [(field, 'mqtt_s_err_range')], (field, text))
                self.assertEqual(new, cfg)
            form = mm.form_from_cfg(cfg)
            form[field] = ' 60 '
            self.assertEqual(mm.collect(cfg, form)[1], [], field)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_and_merged(self):
        for key, row in STR_TABLE_MQTT.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(isinstance(t, str) and t.strip() for t in row), key)
            self.assertIs(STR_TABLE[key], row, key)

    def test_labels_and_help_as_the_schema(self):
        """ DE/EN of every field are the schema's (cfg/schema/mqtt.py) """
        from cfg.schema.mqtt import ENTRIES
        for entry in ENTRIES:
            field = entry['path'].split('.', 1)[1]
            with self.subTest(field=field):
                self.assertEqual(STR_TABLE_MQTT[mm.label_key(field)][:2], tuple(entry['label']))
                if entry['help']:
                    self.assertEqual(STR_TABLE_MQTT[mm.help_key(field)][:2], tuple(entry['help']))
                else:
                    self.assertNotIn(mm.help_key(field), STR_TABLE_MQTT)

    def test_every_entity_group_has_texts(self):
        for name in ENTITY_GROUPS:
            self.assertIn(mm.label_key(f'entities.{name}'), STR_TABLE_MQTT)
            self.assertIn(mm.help_key(f'entities.{name}'), STR_TABLE_MQTT)
        self.assertEqual(mm.ENTITIES + mm.NOT_BUILT, tuple(g for g in ENTITY_GROUPS if g not in mm.NOT_BUILT)
                         + mm.NOT_BUILT)

    def test_placeholders_kept(self):
        for key, row in STR_TABLE_MQTT.items():
            self.assertEqual({t.count('{}') for t in row}, {row[0].count('{}')}, key)

    def test_every_used_key_exists(self):
        import re
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        used = set()
        for rel in ('gui/settings/guiMqttSettings.py', 'gui/settings/mqtt_model.py'):
            with open(os.path.join(here, rel), encoding='utf-8') as f:
                used |= set(re.findall(r"'(mqtt_s_[a-z_]+)'", f.read()))
        self.assertEqual(sorted(k for k in used if k not in STR_TABLE_MQTT), [])


class TestPlaces(unittest.TestCase):
    def test_module_auto_and_group_services(self):
        from gui import gui_modules
        from gui.settings import settings_nav
        self.assertEqual(gui_modules.OWNER['page']['mqtt_settings'], 'auto')
        services = dict(settings_nav.GROUPS)['services']
        self.assertEqual(services.index('mqtt_settings'), services.index('notify_settings') + 1)

    def test_in_the_settings_window_with_a_help_topic(self):
        here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with open(os.path.join(here, 'gui', 'settings', 'guiSettingsMain.py'), encoding='utf-8') as f:
            self.assertIn("'mqtt_settings'     : MqttSettings", f.read())
        # help topic MQTT in every language (its form: test_cli_help_files)
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            self.assertTrue(os.path.isfile(os.path.join(here, 'data', 'help', lang, 'topics', 'mqtt.txt')), lang)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestPage(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.root = tk.Tk()
        self.root.withdraw()
        self.cfg = Main_CFG()
        self._patches = [patch('gui.settings.guiMqttSettings.POPT_CFG', self.cfg),
                         patch('gui.settings.settings_base.POPT_CFG', self.cfg)]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        self.root.destroy()
        super().tearDown()

    def build(self, remote=False):
        from gui.settings.guiMqttSettings import MqttSettings
        notebook = ttk.Notebook(self.root)
        notebook.pack()
        with patch('gui.settings.core_link.remote', return_value=remote):
            tab = MqttSettings(notebook, None)
        notebook.add(tab, text='x')
        self.root.update()
        return tab

    def labels(self, widget):
        out = []
        for child in widget.winfo_children():
            try:
                out.append(str(child.cget('text')))
            except tk.TclError:
                pass
            out += self.labels(child)
        return out

    def test_three_inner_tabs(self):
        tab = self.build()
        self.assertEqual(list(tab._inner_pages), ['mqtt_s_tab_conn', 'mqtt_s_tab_ha', 'mqtt_s_tab_cmd'])

    def test_save_and_password_never_shown(self):
        tab = self.build()
        tab._vars['host'].set('broker.example')
        tab._vars['enabled'].set(True)
        tab._password = SECRET
        self.assertTrue(tab.has_changes())
        self.assertTrue(tab.save_config())
        stored = self.cfg.get_mqtt_cfg()
        self.assertEqual((stored['enabled'], stored['host'], stored['mqtt_pass']), (True, 'broker.example', SECRET))
        self.assertFalse(tab.has_changes())
        self.assertNotIn(SECRET, ' '.join(self.labels(tab)))
        self.assertEqual(tab._pass_label.cget('text'), tab._get('mqtt_s_pass_set'))

    def test_errors_keep_the_config(self):
        tab = self.build()
        tab._vars['port'].set('99999')
        self.assertFalse(tab.save_config())
        self.assertEqual(self.cfg.get_mqtt_cfg(), getNew_mqtt_cfg())
        self.assertTrue(tab._error_label.cget('text'))
        self.assertTrue(tab.error_lines()[0].startswith(tab._get('mqtt_s_port') + ': '))

    def test_tls_sets_the_usual_port(self):
        tab = self.build()
        tab._vars['tls'].set(True)
        tab._tls_clicked()
        self.assertEqual(tab._vars['port'].get(), '8883')

    def test_commands_ask_first(self):
        tab = self.build()
        tab._vars['commands'].set(True)
        with patch('gui.settings.guiMqttSettings.messagebox.askyesno', return_value=False) as ask:
            tab._commands_clicked()
        ask.assert_called_once()
        self.assertFalse(tab._vars['commands'].get())

    def test_remote_gui_greys_switches_that_are_off(self):
        tab = self.build(remote=True)
        self.assertTrue(tab._widgets['enabled'].instate(['disabled']))
        self.assertTrue(tab._widgets['commands'].instate(['disabled']))
        self.assertIn(tab._get('mqtt_s_remote') + ' ' + tab._get('mqtt_s_remote_net'), self.labels(tab))
        local = self.build(remote=False)
        self.assertFalse(local._widgets['enabled'].instate(['disabled']))
        self.assertNotIn(local._get('mqtt_s_remote'), self.labels(local))

    def test_remote_gui_may_switch_off(self):
        self.cfg.set_mqtt_cfg(cfg_with(enabled=True, host='broker.example', commands=True))
        tab = self.build(remote=True)
        self.assertFalse(tab._widgets['enabled'].instate(['disabled']))
        self.assertFalse(tab._widgets['commands'].instate(['disabled']))


if __name__ == '__main__':
    unittest.main()
