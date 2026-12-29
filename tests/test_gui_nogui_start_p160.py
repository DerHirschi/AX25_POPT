"""PRIO 160 / GUI-247 (user 28.12., SECURITY>KOORDINATION-719, KOORDINATION>GUI-248/250): "start without GUI" in
the start choice - the model (addresses, log lines, the remembered pick), the window (button, countdown, dialog,
switch on for this start) and PoPT.py (the switch to --nogui in this process, the checks of MUSS 6, the listener
check of SOLL 2). Stand-ins only; values invented (calls MD<n>xxx, addresses 192.0.2.x / 10.x, ports 10093+n).
The Tk parts need a display (skipped without)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import subprocess
import sys
import tkinter as tk
from types import SimpleNamespace as NS
from unittest import mock
import unittest

import PoPT
from fnc.str_fnc import get_strTab
from gui.remote_connect import connect_model as cm
from gui.remote_connect import nogui_model as nm
from gui.remote_connect import start_choice as sc
from tests.test_gui_start_choice_n200 import Clock, StoreCase, TkCase, PROF, args, tr
from tests.test_gui_remote_connect_r71 import FakeClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STORED_ON = {'enabled': True, 'host': '0.0.0.0', 'port': 10093}
IFACES = ['192.0.2.10', '10.0.0.7']


def info(on=True, host='0.0.0.0', port=10093, tls=True, problem=''):
    return nm.info_of({'enabled': on, 'host': host, 'port': port}, problem, tls=tls)


class TestModel(unittest.TestCase):
    def test_pick_normalised(self):
        self.assertEqual(nm.start_pick('headless'), nm.HEADLESS)
        for bad in (None, 'local', 'HEADLESS', 1, True, ''):
            self.assertEqual(nm.start_pick(bad), nm.LOCAL)
        self.assertIs(cm.SETTINGS['start_pick'], nm.start_pick)

    def test_info_and_usable(self):
        self.assertTrue(nm.usable(info()))
        self.assertEqual(info(on=False)['problem'], nm.OFF)
        self.assertFalse(nm.usable(info(on=False)))
        self.assertFalse(nm.usable(info(problem='listener outside loopback needs TLS')))
        self.assertFalse(nm.usable(nm.info_of(STORED_ON, unreadable='config not readable (OSError)')))
        self.assertFalse(nm.usable(info(port=0)))
        self.assertFalse(nm.usable(None))

    def test_any_address_becomes_the_interfaces_and_loopback(self):
        self.assertEqual(nm.addresses('0.0.0.0', 10093, interfaces=IFACES),
                         ['192.0.2.10:10093', '10.0.0.7:10093', '127.0.0.1:10093'])
        self.assertEqual(nm.addresses('', 10094, interfaces=[]), ['127.0.0.1:10094'])
        self.assertEqual(nm.addresses('::', 10094, interfaces=[]), ['[::1]:10094'])
        self.assertEqual(nm.addresses('192.0.2.10', 10093), ['192.0.2.10:10093'])
        self.assertEqual(nm.addresses('2001:db8::5', 10093), ['[2001:db8::5]:10093'])
        self.assertEqual(nm.addresses('popt.example', 10093), ['popt.example:10093'])

    def test_interface_addresses_filtered(self):
        def resolve(_name, *_a):
            return [(0, 0, 0, '', (a, 0)) for a in ('127.0.1.1', '192.0.2.10', '169.254.3.4', '192.0.2.10')]
        got = nm.interface_addresses(hostname='md1abc', resolve=resolve, route=lambda: '10.0.0.7')
        self.assertEqual(got, ['192.0.2.10', '10.0.0.7'])

        def broken(*_a):
            raise OSError('no resolver')

        def no_route():
            raise OSError('unreachable')
        self.assertEqual(nm.interface_addresses(hostname='x', resolve=broken, route=no_route), [])

    def test_plain_text_no_home_network_any_more(self):
        """ GUI-2-137 / WEB-68 (user 29.12.): without TLS public addresses get in too - no language says 'home
        network only' (counter-check: the reach of TLS and loopback unchanged) """
        from fnc.str_fnc import get_strTab
        texts = [get_strTab('rcon_nogui_reach_plain', lang) for lang in range(11)]
        self.assertEqual(len(set(texts)), 11)
        for word in ('Heimnetz', 'home network', 'thuisnet', 'domestique', 'domácí', 'domowa', 'doméstica',
                     'domestica', 'домашн'):
            self.assertFalse([t for t in texts if word in t], word)
        self.assertEqual(nm.REACH_LOG['tls'], 'TLS')
        self.assertEqual(nm.REACH_LOG['loopback'], 'this computer only')

    def test_reach(self):
        self.assertEqual(nm.reach(info(host='127.0.0.1', tls=False)), 'loopback')
        self.assertEqual(nm.reach(info(tls=True)), 'tls')
        self.assertEqual(nm.reach(info(tls=False)), 'plain')

    def test_log_lines(self):
        line = nm.log_line(info(tls=False), interfaces=IFACES)
        self.assertIn('192.0.2.10:10093, 10.0.0.7:10093, 127.0.0.1:10093', line)
        self.assertIn('clear text, public addresses with a warning', line)   # GUI-2-137 / WEB-68
        self.assertNotIn('home network', line)
        self.assertIn('not available (off)', nm.log_line(info(on=False)))
        self.assertIn('console', nm.log_line(info(on=False)))
        stop = nm.stop_line(4242)
        for part in ("'end station'", 'Ctrl+C', 'SIGTERM to PID 4242'):
            self.assertIn(part, stop)

    def test_running_info(self):
        got = nm.running_info({'running': True, 'address': ['0.0.0.0', 10095], 'tls': True})
        self.assertTrue(nm.usable(got))
        self.assertEqual((got['host'], got['port'], got['tls']), ('0.0.0.0', 10095, True))
        self.assertEqual(nm.running_info({'running': False, 'problem': 'bind: in use'})['problem'], 'bind: in use')
        self.assertEqual(nm.running_info(None)['problem'], 'off')

    def test_ready_of(self):
        self.assertEqual(nm.ready_of({'ready': lambda: ''}), '')
        self.assertEqual(nm.ready_of({'ready': lambda: nm.NO_ADMIN}), nm.NO_ADMIN)

        def boom():
            raise RuntimeError('x')
        self.assertIn('check failed', nm.ready_of({'ready': boom}))          # never a start without a check
        self.assertEqual(nm.ready_of({'info': info()}), '')
        self.assertEqual(nm.ready_of({'info': info(on=False)}), nm.OFF)

    def test_model_without_tkinter(self):
        """ PoPT.py uses it with --nogui, where tkinter may be missing """
        code = ("import sys; sys.modules['tkinter'] = None; "
                "import gui.remote_connect.nogui_model as m; print(m.stop_line(1))")
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=60)
        self.assertEqual(out.returncode, 0, out.stderr)

    def test_texts_in_every_language(self):
        keys = ('rcon_start_nogui', 'rcon_start_countdown_nogui', 'rcon_nogui_setup', 'rcon_nogui_title',
                'rcon_nogui_addr', 'rcon_nogui_reach_loopback', 'rcon_nogui_reach_tls', 'rcon_nogui_reach_plain',
                'rcon_nogui_off', 'rcon_nogui_problem', 'rcon_nogui_stop', 'rcon_nogui_copy', 'rcon_nogui_anyway',
                'rcon_nogui_back', 'rcon_nogui_no_admin', 'rcon_nogui_port_busy', 'rcon_nogui_on_stored',
                'rcon_nogui_on_loopback', 'rcon_nogui_runtime_note')
        for key in keys:
            for lang in range(11):
                with self.subTest(key=key, lang=lang):
                    text = get_strTab(key, lang)
                    self.assertTrue(text and text != key)
        for lang in range(11):
            self.assertIn('{}', get_strTab('rcon_nogui_stop', lang))
            self.assertIn('{}', get_strTab('rcon_start_countdown_nogui', lang))


class TestWanted(StoreCase):
    def test_a_remembered_pick_shows_the_choice_without_profiles(self):
        """ GUI-2-138: the switch decides (off from the factory); on, it comes without profiles too """
        self.store.set_setting('start_pick', nm.HEADLESS)
        self.assertEqual(sc.wanted(args(), True, False, self.store), 'switched off')
        self.store.set_setting('start_choice', True)
        self.assertEqual(sc.wanted(args(), True, False, self.store), '')
        self.store.set_setting('start_choice', False)
        self.assertEqual(sc.wanted(args(), True, False, self.store), 'switched off')

    def test_kept_in_the_file(self):
        self.store.set_setting('start_pick', nm.HEADLESS)
        self.store.save()
        again = cm.ProfileStore(self.path)
        again.load()
        self.assertEqual(again.setting('start_pick'), nm.HEADLESS)


class Runtime:
    """ stand-in for DEV-Core's web/gui_runtime (CORE>GUI-45) """
    NO_ADMIN, ALREADY_ON = 'no usable admin login', 'already on'

    def __init__(self, problems=None, choose_why=''):
        self.problems = problems or {}
        self.choose_why = choose_why
        self.chosen = []

    def choice_problem(self, variant):
        return self.problems.get(variant, '')

    def choose(self, variant):
        self.chosen.append(variant)
        return self.choose_why


def offer(inf=None, ready='', setup_missing=False, runtime=None):
    inf = info() if inf is None else inf
    got = {'info': inf, 'setup_missing': setup_missing, 'ready': lambda: ready}
    if runtime is not None:
        got.update(choice_problem=runtime.choice_problem, choose=runtime.choose,
                   effective=lambda v: nm.info_of({'enabled': True, 'host': '127.0.0.1' if v == nm.LOOPBACK
                                                   else inf['host'], 'port': inf['port']}, '', tls=inf['tls']))
    return got


class TestWindow(TkCase):
    def window(self, nogui, holder=''):
        self.got, self.clock = [], Clock()
        win = sc.StartChoice(self.root, tr, self.store, FakeClient, self.got.append, holder=holder,
                             clock=self.clock, nogui=nogui)
        self.root.quit = mock.MagicMock()
        return win

    def test_no_offer_no_button(self):
        self.with_profile()
        self.assertIsNone(self.window(None)._nogui_btn)

    def test_button_and_grey_without_first_setup(self):
        self.with_profile()
        self.store.set_setting('start_pick', nm.HEADLESS)
        win = self.window(offer(setup_missing=True))
        self.assertIn('disabled', win._nogui_btn.state())
        self.assertFalse(win.headless_picked)                   # a remembered pick is ignored then
        self.assertIsNone(win.nogui())
        self.clock.now += 20
        win._tick()
        self.assertEqual(self.got, [(sc.LOCAL, None)])

    def test_grey_while_a_local_station_runs(self):
        self.with_profile()
        win = self.window(offer(), holder='4242')
        self.assertIn('disabled', win._nogui_btn.state())

    def test_countdown_on_a_remembered_pick_starts_without_gui(self):
        self.with_profile()
        self.store.set_setting('start_pick', nm.HEADLESS)
        win = self.window(offer())
        self.assertIn(tr('rcon_start_countdown_nogui').format(20), win._left.cget('text'))
        self.clock.now += 20
        win._tick()
        self.assertEqual(self.got, [(sc.HEADLESS, None)])

    def test_countdown_falls_back_to_local_with_gui(self):
        """ MUSS 6 / GUI-250 a: a condition missing - locally WITH GUI, a log line, the pick stays """
        self.with_profile()
        self.store.set_setting('start_pick', nm.HEADLESS)
        for why in (nm.OFF, nm.NO_ADMIN, nm.PORT_BUSY, 'listener outside loopback needs TLS'):
            with self.subTest(why=why):
                runtime = Runtime()
                win = self.window(offer(info(on=why != nm.OFF), ready=why, runtime=runtime))
                self.clock.now += 20
                with self.assertLogs('PoPT', 'WARNING') as logs:
                    win._tick()
                self.assertEqual(self.got, [(sc.LOCAL, None)])
                self.assertIn(why, '\n'.join(logs.output))
                self.assertEqual(runtime.chosen, [])            # the countdown never switches anything on
                self.assertEqual(self.store.setting('start_pick'), nm.HEADLESS)

    def test_picks_are_remembered(self):
        self.with_profile()
        win = self.window(offer())
        win.nogui().go()
        self.assertEqual(self.got, [(sc.HEADLESS, None)])
        self.assertEqual(self.store.setting('start_pick'), nm.HEADLESS)
        self.window(offer()).local()
        self.assertEqual(self.store.setting('start_pick'), nm.LOCAL)

    def test_without_gui_stores_the_start_choice_on(self):
        """ GUI-2-140 (user 29.12.): "without GUI" writes start_choice=True too - the choice comes at the next start
        (off from the factory, GUI-2-138); by the button and by the countdown on a remembered pick """
        path = self.store.path
        self.store.put(PROF)
        self.store.save()                                   # start_choice not stored: off
        self.assertFalse(self.store.setting('start_choice'))
        self.window(offer()).nogui().go()
        self.assertEqual(self.got, [(sc.HEADLESS, None)])
        self.assertIs(self.store.setting('start_choice'), True)
        self.store.save()
        again = cm.ProfileStore(path)
        again.load()
        self.assertIs(again.setting('start_choice'), True)
        self.assertEqual(sc.wanted(args(), True, False, again), '')         # the next start asks again
        self.store.settings.pop('start_choice')
        win = self.window(offer())                          # the countdown on the remembered pick
        self.clock.now += 20
        win._tick()
        self.assertIs(self.store.setting('start_choice'), True)

    def test_counter_check_box_switched_off_and_local_stay(self):
        """ a box the user switched off in the dialog stays off; starting locally writes nothing """
        self.with_profile()
        self.store.set_setting('start_choice', True)
        win = self.window(offer())
        win._show.set(False)
        win._show_changed()
        win.nogui().go()
        self.assertIs(self.store.setting('start_choice'), False)
        self.store.settings.pop('start_choice')
        self.window(offer()).local()
        self.assertFalse(self.store.setting('start_choice'))
        self.assertNotIn('start_choice', self.store.settings)

    def test_dialog_with_addresses_copy_and_back(self):
        self.with_profile()
        win = self.window(offer(info(tls=False)))
        win.countdown.start()
        dlg = win.nogui()
        self.assertFalse(win.countdown.running)             # the user is there
        self.assertEqual(dlg.why, '')
        self.assertTrue(all('(' + tr('rcon_nogui_reach_plain') + ')' in line for line in dlg.lines))
        self.assertTrue(dlg.lines[-1].startswith('127.0.0.1:10093'))
        self.assertIn(str(os.getpid()), dlg.stop_text)
        self.assertEqual(dlg.go_btn.cget('text'), tr('rcon_start_nogui'))
        dlg.copy()
        self.assertEqual(self.root.clipboard_get(), '\n'.join(dlg.lines))
        self.assertIsNone(win.connect())                    # one dialog at a time
        dlg.back()
        self.assertIsNone(win._nogui_win)
        self.assertEqual(self.got, [])
        self.clock.now += 3600
        win._tick()
        self.assertEqual(self.got, [])                      # no countdown after the dialog

    def test_warning_without_runtime_layer(self):
        self.with_profile()
        dlg = self.window(offer(info(on=False), ready=nm.OFF)).nogui()
        self.assertEqual(dlg.lines, [])
        self.assertIsNone(dlg.copy_btn)
        self.assertEqual(dlg.switch_btns, {})
        self.assertEqual(dlg.go_btn.cget('text'), tr('rcon_nogui_anyway'))
        dlg.go()
        self.assertEqual(self.got, [(sc.HEADLESS, None)])

    def test_no_admin_and_port_busy_warn_without_switch(self):
        self.with_profile()
        for why in (nm.NO_ADMIN, nm.PORT_BUSY):
            with self.subTest(why=why):
                dlg = self.window(offer(ready=why, runtime=Runtime())).nogui()
                self.assertEqual(dlg.why, why)
                self.assertEqual(dlg.switch_btns, {})           # stored on already: no switch for this start
                self.assertEqual(sc.why_text(tr, why), tr('rcon_nogui_' + why))

    def test_switch_on_stored_address(self):
        self.with_profile()
        runtime = Runtime()
        win = self.window(offer(info(on=False, host='192.0.2.10'), ready=nm.OFF, runtime=runtime))
        dlg = win.nogui()
        self.assertEqual(list(dlg.switch_btns), [nm.STORED])
        self.assertNotIn('disabled', dlg.switch_btns[nm.STORED].state())
        dlg.switch_on(nm.STORED)
        self.assertEqual(runtime.chosen, [])                # a preview only
        self.assertEqual(dlg.lines, [f"192.0.2.10:10093  ({tr('rcon_nogui_reach_tls')})"])
        dlg.go()
        self.assertEqual(runtime.chosen, [nm.STORED])
        self.assertEqual(self.got, [(sc.HEADLESS, None)])

    def test_back_after_the_preview_switches_nothing(self):
        self.with_profile()
        runtime = Runtime()
        dlg = self.window(offer(info(on=False), ready=nm.OFF, runtime=runtime)).nogui()
        dlg.switch_on(nm.STORED)
        dlg.back()
        self.assertEqual(runtime.chosen, [])
        self.assertEqual(self.got, [])

    def test_stored_address_with_a_problem_offers_loopback_only(self):
        self.with_profile()
        why = 'listener outside loopback needs TLS'
        runtime = Runtime(problems={nm.STORED: why})
        dlg = self.window(offer(info(on=False, host='192.0.2.10', tls=False), ready=nm.OFF, runtime=runtime)).nogui()
        self.assertEqual(list(dlg.switch_btns), [nm.STORED, nm.LOOPBACK])
        self.assertIn('disabled', dlg.switch_btns[nm.STORED].state())
        self.assertNotIn('disabled', dlg.switch_btns[nm.LOOPBACK].state())
        dlg.switch_on(nm.LOOPBACK)
        self.assertEqual(dlg.lines, [f"127.0.0.1:10093  ({tr('rcon_nogui_reach_loopback')})"])
        dlg.go()
        self.assertEqual(runtime.chosen, [nm.LOOPBACK])

    def test_refused_switch_stays_in_the_dialog(self):
        self.with_profile()
        runtime = Runtime(choose_why='sealed')
        win = self.window(offer(info(on=False), ready=nm.OFF, runtime=runtime))
        dlg = win.nogui()
        dlg.switch_on(nm.STORED)
        with self.assertLogs('PoPT', 'WARNING'):
            dlg.go()
        self.assertEqual(self.got, [])
        self.assertEqual(dlg.why, 'sealed')
        self.assertEqual(dlg.runtime, '')

    def test_fits_in_every_language(self):
        self.with_profile()
        runtime = Runtime(problems={nm.STORED: 'listener outside loopback needs TLS'})
        for lang in range(11):
            with self.subTest(lang=lang):
                win = self.window(offer(info(on=False, host='192.0.2.10'), ready=nm.NO_ADMIN, runtime=runtime))
                win._tr = lambda key, lang=lang: get_strTab(key, lang)
                dlg = sc.NoGuiDialog(win, win._tr, win._nogui, on_go=lambda: None, on_back=lambda: None)
                dlg.update_idletasks()
                self.assertLessEqual(dlg.winfo_reqwidth(), 1280)
                self.assertLessEqual(dlg.winfo_reqheight(), 720)
                win.update_idletasks()
                self.assertLessEqual(win.winfo_reqwidth(), 1280)
                dlg.destroy()
                win.close()


class TestPoPT(StoreCase):
    def with_profile(self):
        """ GUI-2-138: these tests run the start with the choice switched on (off from the factory) """
        store = super().with_profile()
        store.set_setting('start_choice', True)
        store.save()
        return store

    def test_main_goes_on_without_gui(self):
        lock = mock.MagicMock()
        lock.return_value.acquire.return_value = True
        with mock.patch.object(PoPT, 'GUI', True), mock.patch('core.instance_lock.InstanceLock', lock), \
                mock.patch.object(PoPT, 'init_dir_struct', return_value=False), \
                mock.patch.object(PoPT, '_run_locked', return_value=0) as locked, \
                mock.patch('gui.xft_emoji_guard.apply'), \
                mock.patch.object(PoPT, '_start_choice', return_value=PoPT.CHOICE_NOGUI), \
                mock.patch('gc.collect') as collect:
            rc = PoPT.main([])
        self.assertEqual(rc, 0)
        self.assertIs(locked.call_args.args[1], False)          # gui False from here on
        collect.assert_called()                                 # Tk rests freed in the main thread

    def start_choice(self, picked, ready='', chosen=()):
        from core import restart
        from gui.remote_connect import remote_start as rs
        self.with_profile()
        got = {'info': info(), 'setup_missing': False, 'chosen': list(chosen), 'ready': lambda: ready}
        a = args(nogui=False)
        with mock.patch.object(cm, 'ProfileStore', lambda: self.store), \
                mock.patch.object(restart, 'under_service', return_value=False), \
                mock.patch.object(sc, 'run_choice', return_value=picked) as choice, \
                mock.patch.object(rs, 'tr_of_config', return_value=tr), mock.patch.object(rs, 'net_factory'), \
                mock.patch.object(PoPT, '_local_holder', return_value=''), \
                mock.patch.object(PoPT, '_nogui_offer', return_value=got):
            rc = PoPT._start_choice(a, True, False, False)
        return rc, a, choice

    def test_start_choice_hands_in_the_offer_and_answers_nogui(self):
        rc, a, choice = self.start_choice((sc.HEADLESS, None))
        self.assertEqual(rc, PoPT.CHOICE_NOGUI)
        self.assertIn('nogui', choice.call_args.kwargs)
        self.assertTrue(a.nogui_remote)                         # a remote GUI is expected (SOLL 2)
        _rc, a, _c = self.start_choice((sc.HEADLESS, None), ready=nm.OFF)
        self.assertFalse(a.nogui_remote)                        # "without GUI anyway": nothing expected
        _rc, a, _c = self.start_choice((sc.HEADLESS, None), ready=nm.OFF, chosen=[nm.LOOPBACK])
        self.assertTrue(a.nogui_remote)

    def test_no_offer_while_a_local_station_runs(self):
        from core import restart
        from gui.remote_connect import remote_start as rs
        self.with_profile()
        with mock.patch.object(cm, 'ProfileStore', lambda: self.store), \
                mock.patch.object(restart, 'under_service', return_value=False), \
                mock.patch.object(sc, 'run_choice', return_value=None) as choice, \
                mock.patch.object(rs, 'tr_of_config', return_value=tr), mock.patch.object(rs, 'net_factory'), \
                mock.patch.object(PoPT, '_local_holder', return_value='4242'), \
                mock.patch.object(PoPT, '_nogui_offer') as make:
            PoPT._start_choice(args(), True, False, False)
        make.assert_not_called()
        self.assertIsNone(choice.call_args.kwargs['nogui'])

    def test_ready_checks_of_muss_6(self):
        rt = NS(admin_login_exists=lambda: True)
        with mock.patch('core.console_web.port_in_use', return_value=False) as busy:
            self.assertEqual(PoPT._headless_ready(info(), rt), '')
        busy.assert_called_once_with('127.0.0.1', 10093)
        self.assertEqual(PoPT._headless_ready(info(on=False), rt), nm.OFF)
        self.assertEqual(PoPT._headless_ready(info(problem='bad'), rt), 'bad')
        self.assertEqual(PoPT._headless_ready(info(), NS(admin_login_exists=lambda: False)), nm.NO_ADMIN)
        with mock.patch('core.console_web.port_in_use', return_value=True):
            self.assertEqual(PoPT._headless_ready(info(host='192.0.2.10'), rt), nm.PORT_BUSY)
        with mock.patch('UserDB.rights_manager.gui_admins', return_value=frozenset()):
            self.assertEqual(PoPT._headless_ready(info(), None), nm.NO_ADMIN)      # without the layer

    def test_ready_through_the_layer(self):
        """ CORE-180: the layer's headless_ready() is the one check; its reasons get the own texts """
        rt = NS(headless_ready=lambda: '', NOT_ON='off in the settings', NO_ADMIN='no admin',
                PORT_BUSY='port {port} busy', ALREADY_ON='already on')
        self.assertEqual(PoPT._headless_ready(info(), rt), '')
        for why, want in (('no admin', nm.NO_ADMIN), ('port 10093 busy', nm.PORT_BUSY),
                          ('off in the settings', nm.OFF), ('TLS key file unreadable', 'TLS key file unreadable')):
            with self.subTest(why=why):
                rt.headless_ready = lambda why=why: why
                self.assertEqual(PoPT._headless_ready(info(), rt), want)

    def test_offer_wraps_the_runtime_layer(self):
        runtime = Runtime(problems={nm.STORED: Runtime.ALREADY_ON, nm.LOOPBACK: Runtime.NO_ADMIN})
        runtime.effective_area = lambda area, v: dict(area, host='127.0.0.1') if v == nm.LOOPBACK else area
        area = {'enabled': False, 'host': '192.0.2.10', 'port': 10093}
        with mock.patch.object(PoPT, '_gui_area_stored', return_value=(area, '', True)), \
                mock.patch.object(PoPT, '_gui_runtime', return_value=runtime), \
                mock.patch('cfg.popt_config.POPT_CFG.get_first_setup', return_value=True):
            got = PoPT._nogui_offer(False)
        self.assertEqual(got['info']['problem'], nm.OFF)
        self.assertEqual(got['choice_problem'](nm.STORED), nm.OFF)          # 'already on' -> the stored state
        self.assertEqual(got['choice_problem'](nm.LOOPBACK), nm.NO_ADMIN)
        self.assertEqual(got['effective'](nm.LOOPBACK)['host'], '127.0.0.1')
        self.assertEqual(got['choose'](nm.LOOPBACK), '')
        self.assertEqual(got['chosen'], [nm.LOOPBACK])
        with mock.patch.object(PoPT, '_gui_area_stored', side_effect=OSError('x')), \
                mock.patch.object(PoPT, '_gui_runtime', return_value=None), \
                mock.patch('cfg.popt_config.POPT_CFG.get_first_setup', return_value=False):
            with self.assertLogs('PoPT', 'WARNING'):
                got = PoPT._nogui_offer(False)
        self.assertTrue(got['setup_missing'])
        self.assertIn('config not readable', got['info']['problem'])
        self.assertNotIn('choose', got)

    def test_lines_and_soll_2(self):
        shutdown = mock.MagicMock()
        running = {'running': True, 'address': ['127.0.0.1', 10093], 'tls': False}
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertTrue(PoPT._remote_gui_lines(shutdown, expect=True, status=running))
        text = '\n'.join(logs.output)
        self.assertIn('remote GUI: 127.0.0.1:10093 (this computer only)', text)
        self.assertIn(f'SIGTERM to PID {os.getpid()}', text)
        shutdown.request.assert_not_called()
        # --nogui without remote GUI: only the lines
        self.assertTrue(PoPT._remote_gui_lines(shutdown, expect=False, status={'running': False}))
        shutdown.request.assert_not_called()
        # expected but not running: ERROR, the core ends the normal way
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertFalse(PoPT._remote_gui_lines(shutdown, expect=True,
                                                    status={'running': False, 'problem': 'bind: in use'}))
        self.assertIn('bind: in use', '\n'.join(logs.output))
        self.assertIn('Start it with GUI', '\n'.join(logs.output))
        shutdown.request.assert_called_once()


try:
    from web import gui_runtime as GR
except ImportError:         # a build before CORE-180
    GR = None


@unittest.skipUnless(GR is not None, 'web/gui_runtime (DEV-Core CORE-180) not in this build')
class TestWithTheCoreLayer(unittest.TestCase):
    """ the real layer: its reasons reach the start choice as the own texts """

    def setUp(self):
        GR.reset_for_tests()
        self.addCleanup(GR.reset_for_tests)

    def web(self, **kw):
        return {'gui': dict({'enabled': True, 'host': '127.0.0.1', 'port': 10093}, **kw)}

    def test_reasons_mapped(self):
        inf = info(host='127.0.0.1')
        cases = ((GR.headless_ready(self.web(), admin_ok=False), nm.NO_ADMIN),
                 (GR.headless_ready(self.web(), admin_ok=True, in_use=lambda _h, _p: True), nm.PORT_BUSY),
                 (GR.headless_ready(self.web(enabled=False), admin_ok=True), nm.OFF),
                 (GR.headless_ready(self.web(), admin_ok=True, in_use=lambda _h, _p: False), ''))
        for why, want in cases:
            with self.subTest(why=why):
                self.assertEqual(PoPT._nogui_reason(GR, why, inf), want)
        self.assertEqual(PoPT._nogui_reason(GR, GR.choice_problem(nm.STORED, self.web(), admin_ok=True),
                                            info(problem='bad')), 'bad')
        self.assertEqual(GR.choice_problem(nm.LOOPBACK, self.web(enabled=False), admin_ok=True), '')
        self.assertEqual((GR.STORED, GR.LOOPBACK), (nm.STORED, nm.LOOPBACK))

    def test_effective_area_for_the_addresses(self):
        area = GR.effective_area({'enabled': False, 'host': '192.0.2.10', 'port': 10094}, nm.LOOPBACK)
        got = nm.info_of(dict(area, enabled=True), '', tls=False)
        self.assertEqual(nm.addresses(got['host'], got['port']), ['127.0.0.1:10094'])


@unittest.skipUnless(GR is not None, 'web/gui_runtime (DEV-Core CORE-180) not in this build')
class TestSwitchButtonsWithTheCoreLayer(TkCase):
    """ KOORDINATION>GUI-251: with the layer in the build the dialog offers "switch on for this start" """

    def setUp(self):
        super().setUp()
        GR.reset_for_tests()
        self.addCleanup(GR.reset_for_tests)

    def dialog(self, area, admin=True):
        web = {'gui': area}
        with mock.patch.object(PoPT, '_gui_area_stored', return_value=(area, '', False)), \
                mock.patch('cfg.popt_config.POPT_CFG.get_first_setup', return_value=True), \
                mock.patch.object(GR, '_saved_web_cfg', return_value=web), \
                mock.patch.object(GR, 'admin_login_exists', return_value=admin):
            got = PoPT._nogui_offer(False)
            self.with_profile()
            self.root.quit = mock.MagicMock()
            win = sc.StartChoice(self.root, tr, self.store, FakeClient, lambda _r: None, nogui=got)
            return win.nogui()

    def test_stored_address_without_problem(self):
        dlg = self.dialog({'enabled': False, 'host': '127.0.0.1', 'port': 10093})
        self.assertEqual(list(dlg.switch_btns), [nm.STORED])
        self.assertNotIn('disabled', dlg.switch_btns[nm.STORED].state())

    def test_without_admin_login_greyed(self):
        dlg = self.dialog({'enabled': False, 'host': '127.0.0.1', 'port': 10093}, admin=False)
        self.assertIn('disabled', dlg.switch_btns[nm.STORED].state())


if __name__ == '__main__':
    unittest.main()
