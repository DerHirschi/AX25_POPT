import cli  # noqa: F401  (import order: avoids circular imports)
""" R72 PRIO 106 (sketch SKIZZE_FERN_GPIO.md 1 and 7, PRP_GPIO.md 5 and 6): the frame "Remote GPIO" of the settings
page GPIO - releases per pin for remote GPIO and MQTT, the switch prp_cfg.ui_gpio_enabled, the reasons of
remote_gpio.release_problems with the slow queries gpio.pin_live / ext.dw_gpio_pins asked asynchronously over the real
facade way (answers frozen as the real client hands them over), 'unknown' confirmed only at the core's computer, the
remote GUI only closing, the page in module 'auto' (N194 b) """
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from core.ui_port.plain import freeze, plain
from log_assert import assert_no_logs

import gui.settings.gpio_remote_model as model
from tests.display_ok import display_ok

PIN = 17


def pin_conf(pin=PIN, **extra):
    conf = {'pin': pin, 'pin_dir_in': False, 'polarity_high': 1, 'value': False, 'task_name': '', 'task_timer': 1,
            'blink': 1, 'hold_timer': 0}
    conf.update(extra)
    return conf


class TestModel(unittest.TestCase):
    def test_pins_by_bcm_frozen_too(self):
        cfg = freeze({'pin_22': pin_conf(22), 'pin_4': pin_conf(4), 'remote_sensors': {'x': True}, 'pin_x': 'bad'})
        self.assertEqual(model.pins(cfg), [('pin_4', 4), ('pin_22', 22)])
        self.assertEqual(model.pins(None), [])

    def test_form_fail_closed(self):
        form = model.form_of(pin_conf(remote_set=True, remote_max_s='99', mqtt_switch=True, mqtt_read=1,
                                      remote_name='ok'))
        self.assertFalse(form['remote_set'])                    # without remote_read
        self.assertFalse(form['mqtt_read'])                     # only exactly True
        self.assertFalse(form['mqtt_switch'])
        self.assertEqual(form['remote_max_s'], '3600')          # unreadable number: the default
        self.assertEqual(form['remote_pulse_ms'], '5000')
        self.assertEqual(form['mqtt_max_s'], '0')
        self.assertEqual(form['remote_name'], 'ok')

    def form(self, **kw):
        form = model.form_of(pin_conf())
        form.update(kw)
        return form

    def test_check_values_and_errors(self):
        values, errors = model.check(self.form(remote_read=True, remote_set=True, remote_max_s='600',
                                               remote_name='Lüfter'), PIN, pin_conf())
        self.assertEqual(errors, [])
        self.assertEqual(values['remote_max_s'], 600)
        self.assertEqual(values['remote_name'], 'Lüfter')
        _v, errors = model.check(self.form(remote_max_s='70000', remote_pulse_ms='x', remote_name='ÄÄÄÄÄ',
                                           remote_set=True, mqtt_switch=True, mqtt_read=True), PIN, pin_conf())
        keys = [e[1] for e in errors]
        self.assertEqual(keys.count('rg_s_err_number'), 2)
        self.assertIn('rg_s_err_name', keys)                    # 10 bytes UTF-8
        self.assertIn('rg_s_err_set_read', keys)
        self.assertIn('rg_s_err_mqtt_max', keys)                # MQTT switch with 0 s: not switchable
        _v, errors = model.check(self.form(remote_name='a\x1bb'), PIN, pin_conf())
        self.assertEqual([e[1] for e in errors], ['rg_s_err_name'])

    def test_remote_only_closes(self):
        old = pin_conf(remote_read=True, remote_set=True, remote_max_s=600, remote_pulse_ms=500, mqtt_read=False)
        base = model.form_of(old)
        _v, errors = model.check(dict(base, remote_max_s='60', remote_pulse_ms='0', remote_set=False), PIN, old,
                                 remote=True)
        self.assertEqual(errors, [])                            # lower, switch off: open
        for change in ({'remote_max_s': '601'}, {'remote_max_s': '0'}, {'remote_pulse_ms': '501'},
                       {'mqtt_read': True}):
            _v, errors = model.check(dict(base, **change), PIN, old, remote=True)
            self.assertEqual([e[1] for e in errors], ['rg_s_err_remote'], change)
        _v, errors = model.check(dict(base, remote_max_s='0'), PIN, old)
        self.assertEqual(errors, [])                            # at the core's computer: open

    def test_merged_keeps_every_other_key(self):
        old = freeze(pin_conf(taken_despite=('alt',), task_name=''))
        values, _e = model.check(self.form(remote_read=True), PIN, old)
        new = model.merged(old, values)
        self.assertIs(new['taken_despite'], old['taken_despite'])     # compared by the core as stored
        self.assertIs(new['remote_read'], True)
        self.assertTrue(model.changed(old, values))
        self.assertFalse(model.changed(old, model.check(model.form_of(old), PIN, old)[0]))

    def test_unlimited_question(self):
        values = {'remote_set': True, 'remote_max_s': 0}
        self.assertTrue(model.unlimited_question(pin_conf(), values))
        self.assertFalse(model.unlimited_question(pin_conf(remote_read=True, remote_set=True, remote_max_s=0),
                                                  values))     # already so
        self.assertFalse(model.unlimited_question(pin_conf(), {'remote_set': True, 'remote_max_s': 10}))

    def problems(self, conf=None, live='gpio', report=freeze({'by': {}, 'unread': ()}), ext=(), **values):
        conf = conf if conf is not None else pin_conf()
        values = dict({'remote_read': True}, **values)
        gpio = {'pin_17': model.merged(conf, values)}
        return model.problems(conf, values, gpio, {}, {}, list(ext), report, live, onewire=())

    def test_problems_live_and_dire_wolf(self):
        self.assertEqual(self.problems(), (False, [], ['mqtt_no_read']))
        pending, why, _m = self.problems(live=model.LIVE_PENDING)
        self.assertTrue(pending)
        self.assertEqual(why, [])                               # not known yet: not refused for it
        self.assertEqual(self.problems(live=None)[1], ['unknown'])
        self.assertEqual(self.problems(live='a0 PWM0')[1], ['alt'])
        self.assertEqual(self.problems(conf=pin_conf(taken_despite=['unknown']), live=None)[1], [])
        report = freeze({'by': {'17': ('dw-vhf',)}, 'unread': ()})
        self.assertEqual(self.problems(report=report)[1], ['dire_wolf'])     # the own conf's pin
        pending, why, _m = self.problems(report=None)
        self.assertTrue(pending)
        ext = [{'name': 'dw', 'profile': 'direwolf', 'gen': {'ptt_type': 'gpio', 'ptt_gpio': PIN}}]
        self.assertEqual(self.problems(report='no connection to the core', ext=ext)[1], ['dire_wolf'])
        self.assertEqual(self.problems(conf=pin_conf(value=None))[1], ['no_rest'])
        self.assertEqual(self.problems(conf=pin_conf(pin_dir_in=True))[1], ['input'])
        _p, why, mqtt = self.problems(remote_read=False, mqtt_read=True)
        self.assertEqual((why, mqtt), (['no_read'], []))

    def test_why_text_every_reason(self):
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            get = lambda k, lang=lang: get_strTab(k, lang)      # noqa: E731
            for why in ('pin', 'no_read', 'no_rest', 'bus', 'input', 'task', 'not_set_up', 'popt_gpio: rule A',
                        'dire_wolf', 'port 3', 'id_eeprom', 'alt', 'onewire', 'busy', 'unknown', 'mqtt_no_read'):
                text = model.why_text([why], get)
                self.assertNotIn('rg_s_', text, (lang, why))
                self.assertNotIn('{}', text, (lang, why))
            self.assertIn('rule A', model.why_text(['popt_gpio: rule A'], get))
            self.assertIn('3', model.why_text(['port 3'], get))
        self.assertEqual(model.why_text(['new_reason'], lambda k: k), 'new_reason')
        self.assertEqual(model.why_text(['unknown'], lambda k: get_strTab(k, 0)), 'Pin-Zustand nicht lesbar')

    def test_limits_as_the_protocol(self):
        from prp.prp_gpio import proto
        self.assertEqual((model.NAME_MAX, model.U16_MAX), (proto.NAME_MAX, proto.U16_MAX))

    def test_bus_pins_and_rest(self):
        self.assertEqual(model.bus_of(2), 'I2C')
        self.assertEqual(model.bus_of(10), 'SPI')
        self.assertEqual(model.bus_of(17), '')
        self.assertEqual(model.rest_key(pin_conf(value=True)), 'rg_s_rest_on')
        self.assertEqual(model.rest_key(pin_conf(value=None)), 'rg_s_rest_none')

    def test_page_in_module_auto(self):
        from gui import gui_modules as gm
        self.assertEqual(gm.OWNER['page']['GPIO'], 'auto')
        self.assertIn('GPIO', gm.off_keys('page', gm.make_cfg(gm.PROFILES['term'])))
        self.assertNotIn('GPIO', gm.off_keys('page', gm.make_cfg(gm.PROFILES['sysop'])))


class _Tk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()


class _FacadePage(_Tk):
    """ the page with the frame on the real facade way: a stand-in client that answers slow queries with a job id
        like the core, the REAL handlers of gpio.pin_live and ext.dw_gpio_pins, job_done.result frozen """

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        self.conf = os.path.join(tmp, 'direwolf.conf')
        self.prp = dict(POPT_CFG.prp_cfg, ui_enabled=True, ui_gpio_enabled=False)
        self.gpio = {'pin_17': pin_conf(), 'pin_2': pin_conf(2), 'pin_22': pin_conf(22, pin_dir_in=True)}
        p = patch.dict(POPT_CFG._config, {
            'gpio_cfg': self.gpio, 'automation_rules_cfg': {}, 'prp_cfg': self.prp,
            'ext_process': [{'name': 'dw-vhf', 'profile': 'direwolf', 'conf': self.conf}]})
        p.start()
        self.addCleanup(p.stop)
        q = patch('poptGPIO.remote_gpio.onewire_pins', return_value=[])
        q.start()
        self.addCleanup(q.stop)
        # no hardware read in the page's table on a Pi (pinctrl there knows BCM 2 as ALT; DIREWOLF>GUI-2-19)
        r = patch('gui.settings.guiGPIO_Settings.GPIOSettings.read_pin', staticmethod(lambda pin: None))
        r.start()
        self.addCleanup(r.stop)
        self.live = {PIN: 'gpio', 2: None, 22: 'gpio'}

    def page(self, remote=False, conf_text='MYCALL MD3PI\nPTT GPIO 27\n'):
        from aprs_ui_client import AprsUiClient, aprs_gui
        from test_ui_port_s2_facade import fake_core
        import core.ext_process.ext_ui_port  # noqa: F401  (registers ext.dw_gpio_pins)
        import poptGPIO.gpio_ui_port  # noqa: F401  (registers gpio.pin_live)
        from gui.settings.guiGPIO_Settings import GPIOSettings
        if conf_text is not None:
            with open(self.conf, 'w') as fh:
                fh.write(conf_text)
        core = fake_core()
        core.get_GPIO = lambda: SimpleNamespace(pin_live=lambda pin: self.live.get(pin))

        class Frozen(AprsUiClient):
            def deliver(self, gui):                     # job_done.result as the real client hands it over
                self.slow_results = {j: (ok, e, freeze(plain(r)) if isinstance(r, dict) else r)
                                     for j, (ok, e, r) in self.slow_results.items()}
                super().deliver(gui)
        self.client = Frozen(core, slow_jobs=True)
        if remote:
            self.client.origin = 'remote'
        self.opened, self.shown = [], []
        manager = SimpleNamespace(open_window=self.opened.append,
                                  open_user_db_win=lambda **kw: self.opened.append(('user_db', kw)))
        self.gui = aprs_gui(self.client, toplevel_manager=manager)
        for name, value in (('owner_of', lambda _w: self.gui), ('connected', lambda _w: True)):
            q = patch(f'gui.settings.core_link.{name}', value)
            q.start()
            self.addCleanup(q.stop)
        owner = SimpleNamespace(gpio_state=lambda fresh=False: {'device': True, 'levels': {}},
                                show_tab=self.shown.append, _root_win=SimpleNamespace(toplevel_manager=manager))
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        page = GPIOSettings(top, owner)
        page.pack()
        top.update()
        return page, page.remote_frame

    def slow(self, name):
        return [a for n, a in self.client.queries if n == name]


class TestFrameRealFacade(_FacadePage):

    def test_asked_asynchronously_then_checked(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            page, frame = self.page()
            self.assertEqual(self.slow('ext.dw_gpio_pins'), [{}])
            self.assertEqual(self.slow('gpio.pin_live'), [{'pin': 2}])     # the first pin shown, once
            self.assertIn(frame._get('rg_s_wait'), frame._status.cget('text'))
            self.client.deliver(self.gui)
            self.assertEqual(frame._live[2], None)                          # not known: 'unknown'
            self.assertIn('BCM 2', frame._pin_box.get())
            self.assertIn(frame._get('rg_s_why_unknown'), frame._status.cget('text'))
            self.assertNotIn(frame._get('rg_s_wait'), frame._status.cget('text'))
            self.assertEqual(frame._confirm_btn.winfo_manager(), 'grid')
            frame.select_bcm(PIN)
            self.assertEqual(self.slow('gpio.pin_live'), [{'pin': 2}, {'pin': PIN}])
            self.client.deliver(self.gui)
            self.assertEqual(frame._live[PIN], 'gpio')
            frame._vars['remote_set'].set(True)
            frame._switch_clicked('remote_set')
            self.assertTrue(frame._vars['remote_read'].get())               # switch needs read: ticked with it
            self.assertTrue(frame._vars['remote_set'].get())
            self.assertIn(frame._get('rg_s_free'), frame._status.cget('text'))
            self.assertEqual(frame._confirm_btn.winfo_manager(), '')

    def test_dire_wolf_pin_of_own_conf_refused(self):
        self.gpio['pin_27'] = pin_conf(27)
        self.live[27] = 'gpio'
        _page, frame = self.page()
        frame.select_bcm(27)
        frame._vars['remote_set'].set(True)
        frame._switch_clicked('remote_set')
        self.assertTrue(frame._vars['remote_set'].get())                    # Dire Wolf's pins not known yet
        self.client.deliver(self.gui)
        self.assertEqual(dict(frame._dw_report['by']), {'27': ('dw-vhf',)})
        self.assertIn('Dire Wolf', frame._status.cget('text'))
        frame._vars['remote_set'].set(False)
        frame._vars['remote_set'].set(True)
        frame._switch_clicked('remote_set')
        self.assertFalse(frame._vars['remote_set'].get())                   # now a known reason: not ticked
        self.assertTrue(frame._vars['remote_read'].get())                   # read as it was (ticked before)
        frame._vars['remote_read'].set(False)
        frame._vars['remote_set'].set(True)
        frame._switch_clicked('remote_set')
        self.assertEqual((frame._vars['remote_set'].get(), frame._vars['remote_read'].get()), (False, False))

    def test_save_writes_entry_switch_and_reinit(self):
        from cfg.popt_config import POPT_CFG
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame.select_bcm(PIN)
        self.client.deliver(self.gui)
        for key, value in (('remote_read', True), ('remote_set', True), ('remote_max_s', '120'),
                           ('remote_name', 'Relais'), ('mqtt_read', True)):
            frame._vars[key].set(value)
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=True) as ask:
            frame._enable_var.set(True)
            frame._enable_clicked()
        self.assertIn(frame._get('rg_s_enable_warn'), ask.call_args[0][1])
        self.assertTrue(page.has_changes())
        self.assertTrue(page.save_config(), page.error_lines())
        entry = POPT_CFG._config['gpio_cfg']['pin_17']
        self.assertEqual({k: entry[k] for k in ('remote_read', 'remote_set', 'remote_max_s', 'remote_name',
                                                'mqtt_read', 'mqtt_switch', 'value', 'pin')},
                         {'remote_read': True, 'remote_set': True, 'remote_max_s': 120, 'remote_name': 'Relais',
                          'mqtt_read': True, 'mqtt_switch': False, 'value': False, 'pin': PIN})
        self.assertIs(POPT_CFG._config['prp_cfg']['ui_gpio_enabled'], True)
        self.assertEqual(POPT_CFG._config['gpio_cfg']['pin_2'], pin_conf(2))  # not looked at: unchanged
        self.assertTrue(frame.reinit_sent)
        self.assertFalse(page.has_changes())

    def test_enable_declined_stays_off(self):
        _page, frame = self.page()
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=False):
            frame._enable_var.set(True)
            frame._enable_clicked()
        self.assertFalse(frame._enable_var.get())

    def test_unknown_confirmed_with_bus_warning_kept_on_save(self):
        from cfg.popt_config import POPT_CFG
        self.gpio['pin_2'] = pin_conf(2, taken_despite=['alt'])
        page, frame = self.page()
        self.client.deliver(self.gui)                                       # BCM 2: state not readable
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=True) as ask:
            frame._confirm_btn.invoke()
        text = ask.call_args[0][1]
        self.assertIn('I2C', text)                                          # the usual bus of BCM 2
        self.assertIn(frame._get('rg_s_confirm_warn').format(pin=2), text)
        self.assertNotIn(frame._get('rg_s_why_unknown'), frame._status.cget('text'))
        frame._vars['remote_read'].set(True)
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertEqual(POPT_CFG._config['gpio_cfg']['pin_2']['taken_despite'], ['alt', 'unknown'])

    def test_refused_at_save_without_tick_check(self):
        """ the box ticked bypassing the click (keyboard, a test): saving refuses with the reason """
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame.select_bcm(22)                                                # an input
        self.client.deliver(self.gui)
        frame._vars['remote_read'].set(True)
        frame._vars['remote_set'].set(True)
        self.assertFalse(page.save_config())
        self.assertIn(frame._get('rg_s_why_input'), ' '.join(page.error_lines()))
        self.assertIn(frame._get('rg_s_why_input'), frame._errors.cget('text'))

    def test_unlimited_asks(self):
        from cfg.popt_config import POPT_CFG
        page, frame = self.page()
        self.client.deliver(self.gui)
        frame.select_bcm(PIN)
        self.client.deliver(self.gui)
        for key, value in (('remote_read', True), ('remote_set', True), ('remote_max_s', '0')):
            frame._vars[key].set(value)
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=False):
            self.assertFalse(page.save_config())
        self.assertIn('rg_s_err_unlimited', [e[1] for e in page.errors])
        self.assertNotIn('remote_set', POPT_CFG._config['gpio_cfg']['pin_17'])
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=True):
            self.assertTrue(page.save_config())
        self.assertEqual(POPT_CFG._config['gpio_cfg']['pin_17']['remote_max_s'], 0)

    def test_remote_gui_greys_and_only_closes(self):
        from cfg.popt_config import POPT_CFG
        self.gpio['pin_17'] = pin_conf(remote_read=True, remote_set=True, remote_max_s=600)
        self.prp['ui_gpio_enabled'] = True
        page, frame = self.page(remote=True)
        self.assertTrue(frame._remote)
        frame.select_bcm(PIN)
        self.assertIn('disabled', frame._checks['mqtt_read'].state())         # off: cannot go on from remote
        self.assertNotIn('disabled', frame._checks['remote_set'].state())     # on: may go off
        self.assertNotIn('disabled', frame._enable_chk.state())
        self.assertIn('disabled', frame._confirm_btn.state())
        frame._vars['remote_max_s'].set('900')
        self.assertFalse(page.save_config())
        self.assertIn('rg_s_err_remote', [e[1] for e in page.errors])
        frame._vars['remote_max_s'].set('60')
        frame._vars['remote_set'].set(False)
        frame._enable_var.set(False)
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertIs(POPT_CFG._config['gpio_cfg']['pin_17']['remote_set'], False)
        self.assertEqual(POPT_CFG._config['gpio_cfg']['pin_17']['remote_max_s'], 60)
        self.assertIs(POPT_CFG._config['prp_cfg']['ui_gpio_enabled'], False)

    def test_keys_and_rights_buttons(self):
        _page, frame = self.page()
        frame._open_keys()
        frame._open_rights()
        # gpio.read / gpio.set exist only on the UserDB tab "Remote Rights", never in the level editor (#4/D2)
        self.assertEqual((self.shown, self.opened), (['prp_settings'], [('user_db', {'tab': 'rights'})]))

    def test_prp_tab_keeps_switch_of_same_transaction(self):
        """ the PRP tab saves prp_cfg from the mirror: in the same OK it must not undo the GPIO page's switch """
        from cfg.popt_config import POPT_CFG
        from gui.settings.cfg_write import cfg_tx
        page, frame = self.page()
        with patch('gui.settings.gpio_remote_frame.messagebox.askyesno', return_value=True):
            frame._enable_var.set(True)
            frame._enable_clicked()
        with cfg_tx(page) as tx:
            self.assertTrue(frame.save())
            cfg = dict(self.prp, ui_gpio_enabled=False)                     # the PRP tab's older copy
            cfg['ui_gpio_enabled'] = dict(tx.prp_cfg or {}).get('ui_gpio_enabled', cfg['ui_gpio_enabled'])
            tx.set_prp_cfg(cfg)
        self.assertIs(POPT_CFG._config['prp_cfg']['ui_gpio_enabled'], True)

    def test_no_pins(self):
        self.gpio.clear()
        _page, frame = self.page()
        self.assertEqual(frame._pin_box.get(), frame._get('rg_s_no_pins'))
        self.assertIn('disabled', frame._checks['remote_read'].state())
        self.assertFalse(_page.has_changes())


class TestRightsTabWay(unittest.TestCase):
    """ #4/D2: "Rights ..." leads to the UserDB tab "Remote Rights" - the only place of gpio.read / gpio.set """

    def manager(self, win):
        from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
        tm = ToplevelManager.__new__(ToplevelManager)
        tm.userdb_win = win
        tm._gui_root = SimpleNamespace(channel_index=1)
        return tm

    def test_open_window_shows_the_rights_tab(self):
        calls = []
        win = SimpleNamespace(lift=lambda key='': calls.append(('lift', key)),
                              show_rights=lambda: calls.append('rights'))
        tm = self.manager(win)
        tm.open_user_db_win(tab='rights')
        self.assertEqual(calls, [('lift', ''), 'rights'])
        calls.clear()
        tm.open_user_db_win()                       # without tab: as before, the tab stays
        self.assertEqual(calls, [('lift', '')])

    def test_new_window_shows_the_rights_tab(self):
        made = []

        class FakeUserDB:
            def __init__(self, root, key):
                made.append(key)
                self.shown = False

            def show_rights(self):
                self.shown = True
        tm = self.manager(None)
        with patch('gui.guiMain.guiMain_ToplevelManager.UserDB', FakeUserDB), \
                patch('gui.guiMain.guiMain_ToplevelManager.channel_snap', lambda root, ch: {'to_call': 'MD3ABC'}):
            tm.open_user_db_win(tab='rights')
        self.assertEqual(made, ['MD3ABC'])
        self.assertTrue(tm.userdb_win.shown)

    def test_userdb_window_selects_its_rights_page(self):
        from gui.UserDB.guiUserDB import UserDB
        sel = []
        win = UserDB.__new__(UserDB)
        win._tab_ctl = SimpleNamespace(select=sel.append)
        win._rights_page = 'tab5'
        win.show_rights()
        self.assertEqual(sel, ['tab5'])
        src = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                'gui', 'UserDB', 'guiUserDB.py'), encoding='utf-8').read()
        self.assertIn("self._tab_ctl, self._rights_page = tabControl, tab5", src)
        self.assertIn("GUI_PRP_Rights(tab5, self)", src)   # the page shown is the rights tab


class TestPrpTabSource(unittest.TestCase):
    def test_prp_tab_takes_switch_from_transaction(self):
        with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'gui', 'settings',
                               'guiPRPSettings.py'), encoding='utf-8') as fh:
            src = fh.read()
        self.assertIn("cfg['ui_gpio_enabled'] = dict(tx.prp_cfg or {}).get('ui_gpio_enabled'", src)


class TestLimitsAsProto(unittest.TestCase):
    """ R72 full run 5 (S2 guard): gpio_remote_model holds copies of the PRP limits, they must equal proto's """

    def test_same_as_proto(self):
        from gui.settings import gpio_remote_model as m
        from prp.prp_gpio import proto
        self.assertEqual((m.NSENS_MAX, m.PIN_COUNT, m.PIN_NONE), (proto.NSENS_MAX, proto.PIN_COUNT, proto.PIN_NONE))


class TestSensorModel(unittest.TestCase):
    """ #6/D3: the sensor rows from the answer of gpio.remote_sensors (frozen as the client may hand it over) or from
        the config alone, the stored form of a release and the new gpio_cfg['remote_sensors'] """

    ANSWER = {'sensors': [
        {'name': '1wire-28-000000000001', 'kind': 1, 'value': 21.0, 'released': True, 'pin': 4},
        {'name': 'cpuTemp', 'kind': 5, 'value': 48.5, 'released': True, 'pin': 255},
        {'name': 'sens.bme280.hum', 'kind': 3, 'value': 40, 'released': False, 'pin': 255}],
        'max': 12, 'onewire_pins': [4, 26]}

    def test_rows_of_a_frozen_answer(self):
        rows, top, one, complete = model.sensor_rows(freeze(plain(self.ANSWER)), {})
        self.assertEqual(([r['name'] for r in rows], top, one, complete),
                         (['1wire-28-000000000001', 'cpuTemp', 'sens.bme280.hum'], 12, [4, 26], True))
        rows[0]['released'] = False                         # the rows are the frame's own (no frozen mapping)
        self.assertIsNone(model.sensor_rows(dict(self.ANSWER, onewire_pins=None), {})[2])

    def test_rows_without_answer_only_released_of_the_config(self):
        raw = {'cpuTemp': True, '1wire-28-000000000001': {'remote_read': True, 'pin': 4}, 'sens.x.hum': False,
               'gpio.17': True, 'sens.y.temp': {'remote_read': 'yes'}}
        rows, top, one, complete = model.sensor_rows(None, raw)
        self.assertEqual([(r['name'], r['pin']) for r in rows], [('1wire-28-000000000001', 4), ('cpuTemp', 255)])
        self.assertEqual((top, one, complete), (model.NSENS_MAX, None, False))
        self.assertEqual(model.sensor_rows(None, 'kaputt')[0], [])

    def test_pin_choices_only_for_one_wire(self):
        one, cpu = self.ANSWER['sensors'][0], self.ANSWER['sensors'][1]
        self.assertEqual(model.pin_choices(one, [26]), [4, 26])          # the stored pin is kept
        self.assertEqual(model.pin_choices(dict(one, pin=255), None), [])
        self.assertEqual(model.pin_choices(cpu, [4]), [])

    def test_entry_and_new(self):
        self.assertIs(model.sensor_entry(True), True)
        self.assertEqual(model.sensor_entry(True, 4), {'remote_read': True, 'pin': 4})
        self.assertIs(model.sensor_entry(False, 4), False)
        raw = {'cpuTemp': True, '1wire-28-000000000001': {'remote_read': True, 'pin': 4}}
        self.assertIsNone(model.sensors_new(raw, {'cpuTemp': (True, 255)}))      # the same: untouched
        self.assertIsNone(model.sensors_new(raw, {'sens.x.hum': (False, 255)}))  # off and never stored
        self.assertIsNone(model.sensors_new({'cpuTemp': {'remote_read': True}}, {'cpuTemp': (True, 255)}))
        self.assertEqual(model.sensors_new(raw, {'cpuTemp': (False, 255), 'sens.x.hum': (True, 255)}),
                         {'cpuTemp': False, '1wire-28-000000000001': {'remote_read': True, 'pin': 4},
                          'sens.x.hum': True})
        self.assertEqual(model.sensors_new(raw, {'1wire-28-000000000001': (True, 26)})['1wire-28-000000000001'],
                         {'remote_read': True, 'pin': 26})
        self.assertEqual(model.sensors_new(None, {'cpuTemp': (True, 255)}), {'cpuTemp': True})

    def test_count(self):
        rows = [dict(r) for r in self.ANSWER['sensors']]
        self.assertEqual(model.released_count(rows, {}), 2)
        self.assertEqual(model.released_count(rows, {'sens.bme280.hum': (True, 255), 'cpuTemp': (False, 255)}), 2)


class TestSensorsInTheFrame(_FacadePage):
    """ #6/D3 in the frame on the real facade way: gpio.remote_sensors asked once, release, 1-Wire pin, the limit,
        saved into gpio_cfg['remote_sensors'] without a GPIO reinit; the remote GUI only withdraws """

    def setUp(self):
        super().setUp()
        from automation.sensors import SensorStore
        store = SensorStore()
        store.set('cpuTemp', 48.5, 'temp', 'cpu')
        store.set('1wire-28-000000000001', 21.0, 'temp', '1wire')
        store.set('sens.bme280.hum', 40, 'hum', 'iio')
        store.set('gpio.17', 1, 'gpio', 'gpio')                      # never offered
        self.gpio['remote_sensors'] = {'cpuTemp': True}
        for p in (patch('automation.sensors.STORE', store),
                  patch('poptGPIO.remote_gpio.onewire_pins', return_value=[4])):
            p.start()
            self.addCleanup(p.stop)

    def choose(self, frame, name):
        frame._sens_box.set(name)
        frame._sens_chosen()

    def test_release_one_wire_with_its_pin_saved_without_reinit(self):
        from cfg.popt_config import POPT_CFG
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            page, frame = self.page()
        self.assertEqual(self.slow('gpio.remote_sensors'), [{}])
        self.assertEqual(list(frame._sens_box.cget('values')),
                         ['1wire-28-000000000001', 'cpuTemp', 'sens.bme280.hum'])
        self.choose(frame, '1wire-28-000000000001')
        self.assertEqual(list(frame._sens_pin.cget('values')), ['-', '4'])
        self.assertIn(frame._get('rg_s_sens_value').format(21.0), frame._sens_info.cget('text'))
        self.assertIn(frame._get('rg_s_sens_count').format(1, 12), frame._sens_info.cget('text'))
        frame._sens_var.set(True)
        frame._sens_clicked()
        frame._sens_pin.set('4')
        frame._sens_pin_chosen()
        self.assertIn(frame._get('rg_s_sens_count').format(2, 12), frame._sens_info.cget('text'))
        self.choose(frame, 'cpuTemp')
        self.assertEqual(list(frame._sens_pin.cget('values')), ['-'])           # no pin for other sensors
        self.assertIn('disabled', frame._sens_pin.state())
        frame._sens_var.set(False)
        frame._sens_clicked()                                                     # withdrawn
        self.assertTrue(page.has_changes())
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertEqual(POPT_CFG._config['gpio_cfg']['remote_sensors'],
                         {'cpuTemp': False, '1wire-28-000000000001': {'remote_read': True, 'pin': 4}})
        self.assertFalse(frame.reinit_sent)                     # the layout follows by its crc, no GPIO reinit
        self.assertFalse(page.has_changes())
        self.assertEqual(POPT_CFG._config['gpio_cfg']['pin_17'], pin_conf())      # the pins untouched

    def test_at_most_max(self):
        _page, frame = self.page()
        frame._sens_max = 1                                     # cpuTemp is released already
        self.choose(frame, 'sens.bme280.hum')
        frame._sens_var.set(True)
        frame._sens_clicked()
        self.assertFalse(frame._sens_var.get())
        self.assertIn(frame._get('rg_s_sens_full').format(1), frame._sens_info.cget('text'))
        self.assertFalse(frame.has_changes())

    def test_remote_gui_only_withdraws(self):
        from cfg.popt_config import POPT_CFG
        page, frame = self.page(remote=True)
        self.assertTrue(frame._remote)
        self.assertEqual(self.slow('gpio.remote_sensors'), [])                   # local only: not asked
        self.assertEqual(list(frame._sens_box.cget('values')), ['cpuTemp'])      # the released ones of the config
        self.assertIn(frame._get('rg_s_sens_partial'), frame._sens_info.cget('text'))   # R73 (gap audit R6)
        self.assertEqual(frame._sens_tip.text, frame._get('rg_s_sens_partial_tip'))      # why: in the tooltip
        self.assertNotIn('disabled', frame._sens_chk.state())
        frame._sens_var.set(False)
        frame._sens_clicked()
        self.assertTrue(page.save_config(), page.error_lines())
        self.assertEqual(POPT_CFG._config['gpio_cfg']['remote_sensors'], {'cpuTemp': False})
        frame._fill_sensors()
        self.assertIn('disabled', frame._sens_chk.state())                       # off: not again from afar

    def test_no_sensors(self):
        self.gpio.pop('remote_sensors')
        from automation.sensors import SensorStore
        with patch('automation.sensors.STORE', SensorStore()):
            _page, frame = self.page()
        self.assertEqual(frame._sens_box.get(), frame._get('rg_s_sens_none'))
        self.assertIn('disabled', frame._sens_chk.state())
        self.assertIn('disabled', frame._sens_box.state())


class TestFit(__import__('settings_fit_base').PageFitTest):
    """ kein Scroll: the page with the frame and 10 pins fits both rooms, every language, +10 % fonts, the themes;
        remote GUI with its extra line too """

    maxDiff = None

    def owner(self):
        return SimpleNamespace(gpio_state=lambda fresh=False: {'device': True, 'levels': {}})

    def prepare(self, page):
        frame = page.remote_frame
        frame._status.configure(text=' '.join([frame._get('rg_s_why').format(model.why_text(
            ['no_rest', 'popt_gpio: Regel Lüfter', 'dire_wolf', 'port 3', 'unknown'], frame._get)),
            frame._get('rg_s_confirmed'), frame._get('rg_s_wait')]))
        frame._confirm_btn.grid()
        frame._errors.configure(text=frame._get('rg_s_err_why').format(17, frame._get('rg_s_why_unknown')))
        # #6/D3: the sensor row with its longest texts (a 1-Wire name, a value, the count and the full note)
        frame._sens_rows = [{'name': '1wire-28-000000000001', 'kind': 1, 'value': -12.5, 'released': True, 'pin': 4}]
        frame._sens_one = [4]
        frame._fill_sensors()
        frame._sens_complete = False                # R73: the remote note too (longest line)
        frame._sens_note = frame._get('rg_s_sens_full').format(12)
        frame._sens_show()

    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        gpio = {f'pin_{n}': pin_conf(n, task_name='dx_alarm') for n in (4, 5, 6, 12, 13, 16, 17, 22, 23, 27)}
        p = patch.dict(POPT_CFG._config, {'gpio_cfg': gpio, 'prp_cfg': dict(POPT_CFG.prp_cfg, ui_enabled=False)})
        p.start()
        self.addCleanup(p.stop)
        q = patch('poptGPIO.remote_gpio.onewire_pins', return_value=[])
        q.start()
        self.addCleanup(q.stop)
        # no hardware read in the page's table on a Pi (pinctrl there knows BCM 2 as ALT; DIREWOLF>GUI-2-19)
        r = patch('gui.settings.guiGPIO_Settings.GPIOSettings.read_pin', staticmethod(lambda pin: None))
        r.start()
        self.addCleanup(r.stop)

    def test_fits(self):
        from settings_fit_base import THEMES, all_langs
        from gui.settings.guiGPIO_Settings import GPIOSettings
        self.assertFitsWiderFonts(GPIOSettings, self.owner(), prepare=self.prepare, langs=all_langs(),
                                  themes=THEMES)

    def test_fits_remote(self):
        from settings_fit_base import all_langs
        from gui.settings.guiGPIO_Settings import GPIOSettings
        with patch('gui.settings.core_link.remote', return_value=True):
            self.assertFitsWiderFonts(GPIOSettings, self.owner(), prepare=self.prepare, langs=all_langs())


if __name__ == '__main__':
    unittest.main()
