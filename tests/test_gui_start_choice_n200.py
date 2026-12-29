"""N200 (user, KOORDINATION; sketch DEV-GUI/berichte/SKIZZE_N200_START_REMOTE.md): the start choice of PoPT (local
or a stored remote session), its countdown and switch in remote_gui.json, the menu entries "end the station and
start a remote session" / "end the remote session and start locally" and the restart arguments --start-local /
--remote-start. Fake clients only; values invented (calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n). The Tk
parts need a display (skipped without)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import io
import json
import os
import tempfile
import tkinter as tk
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace as NS
from unittest.mock import MagicMock, patch

import PoPT
from core import restart
from fnc.str_fnc import get_strTab
from gui.guiMain import menubar_model as mb
from gui.remote_connect import connect_dialog as cd
from gui.remote_connect import connect_model as cm
from gui.remote_connect import remote_start as rs
from gui.remote_connect import start_choice as sc
from tests.test_gui_remote_connect_r71 import FakeClient

PW = 'Zx9-test-only-q7'
PROF = {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'}


def tr(key):
    return get_strTab(key, 1)


def args(**kw):
    base = dict(remote=False, start_local=False, start_blocked=False, remote_start=False)
    base.update(kw)
    return NS(**base)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class StoreCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, cm.FILE_NAME)
        self.store = cm.ProfileStore(self.path)

    def with_profile(self):
        self.store.put(PROF)
        self.store.save()
        return self.store


class TestWanted(StoreCase):
    def test_off_from_the_factory_on_always(self):
        """ KOORDINATION>GUI-2-138 (user 29.12.): off from the factory (before N200 F3: on); switched on it comes
        always, also without a stored connection (before: 'no stored connection') """
        self.assertEqual(sc.wanted(args(), True, False, self.store), 'switched off')
        self.with_profile()
        self.assertEqual(sc.wanted(args(), True, False, self.store), 'switched off')    # a profile alone: still off
        self.store.remove(next(iter(self.store.profiles)))
        self.store.set_setting('start_choice', True)
        self.assertEqual(dict(self.store.profiles), {})
        self.assertEqual(sc.wanted(args(), True, False, self.store), '')                # no profile: shown

    def test_counter_check_switches_still_first(self):
        """ the command line and the service stay first, also when it is switched on """
        self.store.set_setting('start_choice', True)
        for a, service, why in ((args(remote=True), False, '--remote'), (args(start_local=True), False,
                                '--start-local'), (args(start_blocked=True), False, '--start-blocked'),
                                (args(), True, 'service')):
            with self.subTest(why=why):
                self.assertEqual(sc.wanted(a, True, False, self.store, service=service), why)

    def test_every_condition_keeps_it_away(self):
        self.with_profile()
        cases = ((args(), False, False, False, 'no GUI'), (args(), True, True, False, 'console tool'),
                 (args(remote=True), True, False, False, '--remote'),
                 (args(start_local=True), True, False, False, '--start-local'),
                 (args(start_blocked=True), True, False, False, '--start-blocked'),
                 (args(), True, False, True, 'service'),
                 (args(start_local=True, remote_start=True), True, False, False, '--start-local'))
        for a, gui, tool, service, why in cases:
            with self.subTest(why=why):
                self.assertEqual(sc.wanted(a, gui, tool, self.store, service=service), why)

    def test_switch_off(self):
        self.with_profile()
        self.store.set_setting('start_choice', False)
        self.assertEqual(sc.wanted(args(), True, False, self.store), 'switched off')

    def test_remote_start_shown_without_profile_and_switch(self):
        self.store.set_setting('start_choice', False)
        self.assertEqual(sc.wanted(args(remote_start=True), True, False, self.store), '')
        self.assertEqual(sc.wanted(args(remote_start=True), True, False, self.store, service=True), 'service')
        self.assertEqual(sc.wanted(args(remote_start=True), False, False, self.store), 'no GUI')


class TestSettings(StoreCase):
    def test_defaults_and_broken_values(self):
        self.assertFalse(self.store.setting('start_choice'))       # GUI-2-138: off from the factory
        self.assertEqual(self.store.setting('start_countdown_s'), 20)
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump({'profiles': {}, 'settings': {'start_choice': 'no', 'start_countdown_s': 'x'}}, f)
        self.assertTrue(self.store.load())
        self.assertFalse(self.store.setting('start_choice'))       # GUI-2-138: a broken value is off (was on)
        for raw in ('yes', 1, 'true', None, [], {}):
            self.assertFalse(cm._start_choice_on(raw), raw)
        self.assertTrue(cm._start_choice_on(True))

    def test_stored_on_stays_on(self):
        """ GUI-2-138 point 3: a value the user stored stays as set """
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump({'profiles': {}, 'settings': {'start_choice': True}}, f)
        self.assertTrue(self.store.load())
        self.assertTrue(self.store.setting('start_choice'))
        self.assertEqual(sc.wanted(args(), True, False, self.store), '')
        self.assertEqual(self.store.setting('start_countdown_s'), 20)
        for raw, want in ((0, 0), (-5, 0), (5, 5), (10 ** 6, cm.START_COUNTDOWN_MAX_S), (True, 20)):
            self.assertEqual(cm._countdown_s(raw), want, raw)

    def test_kept_in_the_file_and_merged_with_another_window(self):
        self.with_profile()
        other = cm.ProfileStore(self.path)
        other.load()
        self.store.set_setting('start_countdown_s', 0)
        self.store.save()
        other.set_setting('start_choice', False)
        other.save()                    # its own change only: the countdown of the first window stays
        data = json.load(open(self.path, encoding='utf-8'))
        self.assertEqual(data['settings'], {'start_choice': False, 'start_countdown_s': 0})
        self.assertNotIn(PW, json.dumps(data))
        self.assertEqual(sorted(os.listdir(self.dir.name)), [cm.FILE_NAME])     # nothing else written


class TestCountdown(unittest.TestCase):
    def test_virtual_clock(self):
        clock = Clock()
        c = sc.Countdown(20, clock=clock)
        self.assertFalse(c.running)
        c.start()
        self.assertEqual(c.left(), 20)
        clock.now += 19.2
        self.assertEqual((c.left(), c.due()), (1, False))
        clock.now += 0.8
        self.assertTrue(c.due())
        c.stop()
        self.assertEqual((c.due(), c.left()), (False, 0))

    def test_zero_is_off(self):
        c = sc.Countdown(0, clock=Clock())
        c.start()
        self.assertFalse(c.running)
        self.assertFalse(c.due())


class TestRestartArguments(unittest.TestCase):
    def setUp(self):
        self.addCleanup(restart.next_start, False)

    def test_restart_always_local(self):
        self.assertEqual(restart.next_args(), [restart.START_LOCAL])
        restart.next_start(remote=True)
        self.assertEqual(restart.next_args(), [restart.REMOTE_START])
        restart.next_start()
        self.assertEqual(restart.next_args(), ['--start-local'])

    def test_both_parsed_kept_out_of_restart_keep(self):
        a = PoPT.parse_args(['--start-local'])
        self.assertTrue(a.start_local)
        self.assertTrue(PoPT.parse_args(['--remote-start']).remote_start)
        self.assertEqual(restart.run_options(['--start-local', '--remote-start', '--nogui']), ['--nogui'])
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            PoPT.parse_args(['--help'])
        self.assertIn('--start-local', out.getvalue())
        self.assertNotIn('--remote-start', out.getvalue())          # internal

    def test_restart_if_requested_appends_the_intention_only(self):
        relaunch = MagicMock(return_value=True)
        with patch.object(restart, 'restart_argv', side_effect=lambda: ['py', 'PoPT.py', '--heartbeat', '5']), \
                patch('logging.shutdown'):
            self.assertEqual(PoPT.restart_if_requested(4, service=False, relaunch=relaunch), 0)
            relaunch.assert_called_once_with(['py', 'PoPT.py', '--heartbeat', '5', '--start-local'])
            restart.next_start(remote=True)
            relaunch.reset_mock()
            PoPT.restart_if_requested(4, service=False, relaunch=relaunch)
        relaunch.assert_called_once_with(['py', 'PoPT.py', '--heartbeat', '5', '--remote-start'])

    def test_dev_core_a_service_never_relaunches(self):
        restart.next_start(remote=True)
        relaunch = MagicMock()
        self.assertEqual(PoPT.restart_if_requested(restart.RESTART_RC, service=True, relaunch=relaunch),
                         restart.RESTART_RC)
        relaunch.assert_not_called()

    def test_dev_core_b_headless_gets_nothing(self):
        restart.next_start(remote=True)
        self.assertEqual(restart.next_args(['py', 'PoPT.py', '--nogui']), [])
        relaunch = MagicMock(return_value=True)
        with patch.object(restart, 'restart_argv', return_value=['py', 'PoPT.py', '--nogui', '--heartbeat', '5']), \
                patch('logging.shutdown'):
            PoPT.restart_if_requested(4, service=False, relaunch=relaunch)
        relaunch.assert_called_once_with(['py', 'PoPT.py', '--nogui', '--heartbeat', '5'])

    def test_dev_core_c_only_the_next_start(self):
        for opt in ('--remote-start', '--start-local', '--remote'):
            self.assertNotIn(opt, restart.RESTART_KEEP)
        # a process started with --remote-start: its own restart is a normal (local) one again
        argv = restart.restart_argv(frozen=False, executable='py', argv=['PoPT.py', '--remote-start'])
        self.assertEqual(argv[2:], [])
        self.assertEqual(restart.next_args(argv), ['--start-local'])

    def test_dev_core_d_one_of_both_never_with_start_blocked(self):
        for remote in (False, True):
            restart.next_start(remote=remote)
            got = restart.next_args(['py', 'PoPT.py'])
            self.assertEqual(len(got), 1)
            self.assertFalse({'--remote-start', '--start-local'} <= set(got))
            self.assertEqual(restart.next_args(['py', 'PoPT.py', '--start-blocked']), [])

    def test_core_command(self):
        from core.ui_port.actions import _core_restart
        from core.ui_port.commands import COMMANDS, JobFailed
        self.assertEqual(COMMANDS['core.restart'].args, {'remote': (bool, False)})
        self.assertTrue(COMMANDS['core.restart'].local_only)
        core = MagicMock()
        core.request_restart.return_value = True
        _core_restart(core, remote=True)
        core.request_restart.assert_called_once_with(by='ui_remote')
        self.assertEqual(restart.next_args(), ['--remote-start'])
        core.request_restart.return_value = False
        with self.assertRaises(JobFailed):
            _core_restart(core, remote=True)
        self.assertEqual(restart.next_args(), ['--start-local'])       # refused: a later restart stays local
        core.request_restart.return_value = True
        _core_restart(core)
        self.assertEqual(restart.next_args(), ['--start-local'])


class TestMain(StoreCase):
    """ the choice comes before the instance lock and the core; headless and tools never see it """

    def with_profile(self):
        """ GUI-2-138: these tests run the start with the choice switched on (off from the factory) """
        store = super().with_profile()
        store.set_setting('start_choice', True)
        store.save()
        return store

    def main(self, argv, picked, gui=True):
        lock = MagicMock()
        lock.return_value.acquire.return_value = True
        store = self.store
        with patch.object(PoPT, 'GUI', gui), patch('core.instance_lock.InstanceLock', lock), \
                patch.object(PoPT, 'init_dir_struct', return_value=False), \
                patch.object(PoPT, '_run_locked', return_value=0) as locked, \
                patch('gui.xft_emoji_guard.apply'), patch.object(cm, 'ProfileStore', lambda: store), \
                patch.object(restart, 'under_service', return_value=False), \
                patch.object(sc, 'run_choice', return_value=picked) as choice, \
                patch.object(rs, 'run_remote', return_value=0) as remote, \
                patch.object(rs, 'tr_of_config', return_value=tr), patch.object(rs, 'net_factory'), \
                patch.object(PoPT, '_local_holder', return_value='') as holder:
            rc = PoPT.main(argv)
        self.holder = holder
        return rc, lock, locked, choice, remote

    def test_local(self):
        self.with_profile()
        rc, lock, locked, choice, remote = self.main([], (sc.LOCAL, None))
        self.assertEqual(rc, 0)
        choice.assert_called_once()
        self.assertEqual(choice.call_args.kwargs['holder'], '')
        self.holder.assert_called_once()                # asked once, the lock itself only after the choice
        lock.assert_called_once()
        locked.assert_called_once()
        remote.assert_not_called()

    def test_closed_and_remote_take_no_lock_and_no_core(self):
        self.with_profile()
        got = (FakeClient(), {'role': 'admin'}, PROF)
        for picked in (None, (sc.REMOTE, got)):
            with self.subTest(picked=picked):
                rc, lock, locked, _choice, remote = self.main([], picked)
                self.assertEqual(rc, 0)
                lock.assert_not_called()
                locked.assert_not_called()
        self.assertIs(remote.call_args.kwargs['got'], got)

    def test_headless_restart_and_no_profile_never_ask(self):
        self.with_profile()
        for argv, gui in ((['--nogui'], True), ([], False), (['--start-local'], True), (['--start-blocked'], True)):
            with self.subTest(argv=argv, gui=gui):
                _rc, lock, locked, choice, _remote = self.main(argv, None, gui=gui)
                choice.assert_not_called()
                locked.assert_called_once()
        self.store.remove(cm.key_of(PROF['host'], PROF['port']))
        self.store.save()
        # GUI-2-138: switched on it asks without a profile too (before: 'no stored connection', never asked)
        _rc, _lock, locked, choice, _remote = self.main([], (sc.LOCAL, None))
        choice.assert_called_once()
        locked.assert_called_once()
        self.store.set_setting('start_choice', False)       # counter-check: switched off, never asked
        self.store.save()
        _rc, _lock, locked, choice, _remote = self.main([], None)
        choice.assert_not_called()
        locked.assert_called_once()


class TestGuiWithoutCore(unittest.TestCase):
    """ the GUI keeps its own copies (S2: no core import): they must stay equal to the core's """

    def test_same_values(self):
        self.assertEqual(rs.RC_BACK_LOCAL, restart.RESTART_RC)
        for env in ({}, {'INVOCATION_ID': ''}, {'INVOCATION_ID': 'abc'}):
            self.assertEqual(sc.under_service(env), restart.under_service(env), env)

    def test_blocked_start_like_the_core(self):
        """ KANN 1 (DEV-Core): the GUI says 'blocked' exactly when the core's restart gives no start choice """
        for args in ([], ['--start-blocked'], ['--start-bl'], ['--start-b'], ['--start-blocked', '--heartbeat', '5'],
                     ['--nogui'], ['--start-local'], ['--heartbeat', '5'], ['--start-blockedx'], ['-v'],
                     ['--remote-start'], ['--start-blocked=1']):
            argv = ['py', 'PoPT.py'] + args
            with self.subTest(args=args):
                core_says = restart.next_args(restart.restart_argv(frozen=False, executable='py', argv=argv)) == []
                if '--nogui' in args:
                    continue                    # no GUI: no menu to ask from
                self.assertEqual(sc.blocked_start(argv), core_says)
        self.assertTrue(sc.blocked_start(['py', 'PoPT.py', '--start-blocked']))
        self.assertFalse(sc.blocked_start(['py', 'PoPT.py', '--start-local']))

    def test_local_check_from_popt(self):
        self.addCleanup(rs.LOCAL_CHECK.__setitem__, slice(None), [lambda: ''])
        self.assertFalse(rs.local_runs())
        rs.LOCAL_CHECK[:] = [lambda: '4711']
        self.assertTrue(rs.local_runs())

        def broken():
            raise OSError('gone')
        rs.LOCAL_CHECK[:] = [broken]
        self.assertTrue(rs.local_runs())            # unknown: never a second local start

    def test_popt_holder(self):
        lock = MagicMock()
        lock.return_value.acquire.return_value = True
        with patch('core.instance_lock.InstanceLock', lock):
            self.assertEqual(PoPT._local_holder(), '')
        lock.return_value.release.assert_called_once()
        lock.return_value.acquire.return_value = False
        lock.return_value.holder_pid.return_value = '4711'
        with patch('core.instance_lock.InstanceLock', lock):
            self.assertEqual(PoPT._local_holder(), '4711')


class TestBackLocal(StoreCase):
    def test_remote_window_back_local_restarts_locally(self):
        def window(_handler, core_boot=None):
            rs.back_local()
        rc = rs.run_remote(factory=FakeClient, tr=tr, store=self.store, window=window,
                           got=(FakeClient(), {'role': 'admin'}, PROF))
        self.assertEqual(rc, restart.RESTART_RC)
        self.addCleanup(rs._BACK_LOCAL.clear)
        rc = rs.run_remote(factory=FakeClient, tr=tr, store=self.store, window=lambda *_a, **_k: None,
                           got=(FakeClient(), {'role': 'admin'}, PROF))
        self.assertEqual(rc, rs.RC_OK)          # a normal end: nothing starts


class TestMenuModel(unittest.TestCase):
    def test_entries_by_window(self):
        acts = mb.actions()
        for action in (mb.REMOTE_SWITCH, mb.REMOTE_BACK, mb.START_SHOW):
            self.assertIn(action, acts)
        self.assertTrue(mb.for_window(mb.REMOTE_SWITCH, False))
        self.assertFalse(mb.for_window(mb.REMOTE_SWITCH, True))
        self.assertTrue(mb.for_window(mb.REMOTE_BACK, True))
        self.assertFalse(mb.for_window(mb.REMOTE_BACK, False))
        self.assertTrue(mb.for_window(mb.START_SHOW, True) and mb.for_window(mb.START_SHOW, False))

    def test_texts_in_eleven_languages(self):
        keys = ('rcon_start_title', 'rcon_start_pick', 'rcon_start_connect', 'rcon_start_new', 'rcon_start_local',
                'rcon_start_countdown', 'rcon_start_local_running', 'rcon_start_countdown_set',
                'rcon_start_countdown_tip', 'rcon_start_show', 'rcon_start_show_menu', 'rcon_switch',
                'rcon_switch_title', 'rcon_switch_ask', 'rcon_switch_service', 'rcon_switch_blocked', 'rcon_back_local',
                'rcon_back_close')
        for key in keys:
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertNotIn(key, texts, key)
            self.assertEqual(len({t.count('{}') for t in texts}), 1, key)
        self.assertEqual(get_strTab('rcon_switch', 0), 'Station beenden und Fernsitzung starten …')
        self.assertEqual(get_strTab('rcon_back_local', 0), 'Fernsitzung beenden und lokal starten')


class TkCase(StoreCase):
    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self._gone)
        self.addCleanup(setattr, cd, '_OPEN', None)

    def _gone(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass


class TestWindow(TkCase):
    def window(self, holder='', remote_start=False, factory=FakeClient):
        self.got, self.clock = [], Clock()
        win = sc.StartChoice(self.root, tr, self.store, factory, self.got.append, remote_start=remote_start,
                             holder=holder, clock=self.clock)
        self.root.quit = MagicMock()
        return win

    def test_countdown_starts_locally(self):
        self.with_profile()
        win = self.window()
        self.assertTrue(win.countdown.running)
        self.assertIn('20', win._left.cget('text'))
        self.clock.now += 20
        win._tick()
        self.assertEqual(self.got, [(sc.LOCAL, None)])

    def test_a_click_stops_it(self):
        self.with_profile()
        win = self.window()
        win.touched()
        self.clock.now += 3600
        win._tick()
        self.assertEqual(self.got, [])
        self.assertEqual(win._left.cget('text'), '')
        win.local()
        self.assertEqual(self.got, [(sc.LOCAL, None)])

    def test_close_starts_nothing(self):
        self.with_profile()
        self.window().close()
        self.assertEqual(self.got, [None])

    def test_cancelled_connect_dialog_starts_the_countdown_again(self):
        self.with_profile()
        win = self.window()
        dlg = win.connect()
        self.assertFalse(win.countdown.running)
        self.assertEqual(dlg._host.get(), PROF['host'])                    # the stored profile, no password
        self.assertEqual(dlg._pw.get(), '')
        self.clock.now += 3600
        win._tick()
        self.assertEqual(self.got, [])                  # never local while the dialog is open
        dlg.destroy()
        self.assertTrue(win.countdown.running)
        self.assertEqual(self.got, [])

    def test_login_ends_with_remote(self):
        self.with_profile()
        win = self.window(factory=lambda *a: FakeClient(*a, answer=(True, '', {'role': 'operator'})))
        dlg = win.connect()
        dlg._pw.insert(0, PW)
        dlg.send()
        client = dlg._client
        client.poll()
        for _ in range(50):
            if self.got:
                break
            self.root.update()
        kind, (got_client, info, prof) = self.got[0]
        self.assertEqual((kind, info['role'], prof['call']), (sc.REMOTE, 'operator', 'MD2ABC'))
        self.assertIs(got_client, client)
        self.assertNotIn(PW, open(self.path, encoding='utf-8').read())

    def test_running_station_greys_local_without_countdown(self):
        self.with_profile()
        win = self.window(holder='4711')
        self.assertIn('disabled', win._local_btn.state())
        self.assertFalse(win.countdown.running)
        self.assertIn('4711', win._left.cget('text'))
        win.local()
        self.assertEqual(self.got, [])

    def test_settings_from_the_window(self):
        self.with_profile()
        win = self.window()
        win._secs.set('0')
        win._show.set(False)
        win._show_changed()
        self.assertFalse(win.countdown.running)         # changing it is a touch
        self.assertEqual((self.store.setting('start_countdown_s'), self.store.setting('start_choice')), (0, False))
        sc.save_settings(self.store)
        self.assertEqual(json.load(open(self.path, encoding='utf-8'))['settings'],
                         {'start_choice': False, 'start_countdown_s': 0})

    def test_remote_start_opens_the_dialog_at_once(self):
        win = self.window(remote_start=True)            # no profile: the empty dialog
        self.assertFalse(win.countdown.running)
        self.root.update()
        self.assertIsNotNone(win._dialog)
        self.assertEqual(win._dialog._host.get(), '')
        win._dialog.destroy()
        self.assertTrue(win.countdown.running)          # cancelled: local after the countdown

    def test_run_choice_without_display_is_local_and_no_lock_in_gui(self):
        with patch('tkinter.Tk', side_effect=tk.TclError('no display')), patch('gui.xft_emoji_guard.apply'):
            self.assertEqual(sc.run_choice(tr, self.store, FakeClient, holder=''), (sc.LOCAL, None))


class TestMenu(TkCase):
    def utils(self, origin='local'):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        u = object.__new__(GuiUtilities)
        u._main_win = self.root
        u._getTabStr = lambda k: get_strTab(k, 0)
        u._toplevelMng = MagicMock()
        u._root_cl = MagicMock(view_mode=None)
        from core.ui_port.client import UiClient
        u._root_cl.ui_client = self.client = MagicMock(spec=UiClient, origin=origin, role='admin')
        u._guiChannels = MagicMock()
        with patch.object(cm, 'ProfileStore', lambda: self.store):
            u.init_menubar()
        return u

    def labels(self, u):
        menu = self.root.nametowidget(u.menubar.entrycget(0, 'menu'))
        return menu, [menu.entrycget(i, 'label') if menu.type(i) != 'separator' else ''
                      for i in range(menu.index('end') + 1)]

    def test_local_window_has_the_switch(self):
        _m, labels = self.labels(self.utils())
        self.assertIn('Station beenden und Fernsitzung starten …', labels)
        self.assertNotIn('Fernsitzung beenden und lokal starten', labels)
        self.assertIn('Startauswahl beim Start', labels)

    def test_remote_window_has_the_way_back(self):
        _m, labels = self.labels(self.utils(origin='net'))
        self.assertIn('Fernsitzung beenden und lokal starten', labels)
        self.assertNotIn('Station beenden und Fernsitzung starten …', labels)

    def test_switch_asks_with_warning_then_restarts_remote(self):
        u = self.utils()
        g = 'gui.guiMain.guiMain_Utilities'
        with patch.object(sc, 'under_service', return_value=False), \
                patch.object(sc, 'blocked_start', return_value=False), \
                patch.object(u, '_core_can_restart', return_value=True), \
                patch('gui.guiMain.quit_ask.active_connections', return_value=3), \
                patch(f'{g}.messagebox.askokcancel', return_value=False) as ask, \
                patch(f'{g}.core_call', return_value=1) as call:
            self.assertFalse(u._remote_switch())
            call.assert_not_called()
            self.assertIn('3 Verbindungen', ask.call_args.args[1])
            self.assertEqual((ask.call_args.kwargs['default'], ask.call_args.kwargs['icon']), ('cancel', 'warning'))
            ask.return_value = True
            self.assertTrue(u._remote_switch())
        call.assert_called_once_with(u._root_cl, 'core.restart', remote=True)

    def test_switch_as_service_only_says_why(self):
        u = self.utils()
        g = 'gui.guiMain.guiMain_Utilities'
        with patch.object(sc, 'under_service', return_value=True), \
                patch(f'{g}.messagebox.showinfo') as info, patch(f'{g}.messagebox.askokcancel') as ask, \
                patch(f'{g}.core_call') as call:
            self.assertFalse(u._remote_switch())
        info.assert_called_once()
        ask.assert_not_called()
        call.assert_not_called()

    def test_switch_with_start_blocked_only_says_why(self):
        """ KANN 1 (DEV-Core): the restart would start blocked and locally again: say so, end nothing """
        u = self.utils()
        g = 'gui.guiMain.guiMain_Utilities'
        with patch.object(sc, 'under_service', return_value=False), \
                patch.object(sc.sys, 'argv', ['PoPT.py', '--start-blocked']), \
                patch.object(u, '_core_can_restart', return_value=True), \
                patch(f'{g}.messagebox.showinfo') as info, patch(f'{g}.messagebox.askokcancel') as ask, \
                patch(f'{g}.core_call') as call:
            self.assertFalse(u._remote_switch())
        info.assert_called_once()
        self.assertIn('--start-blocked', info.call_args.args[1])
        ask.assert_not_called()
        call.assert_not_called()

    def test_back_local(self):
        self.addCleanup(rs._BACK_LOCAL.clear)
        u = self.utils(origin='net')
        with patch.object(u, '_local_runs', return_value=True):
            u._remote_back_local()
        self.assertEqual(rs._BACK_LOCAL, [])            # a local station runs: only the window closes
        u._root_cl._destroy_win.assert_called_once()
        with patch.object(u, '_local_runs', return_value=False):
            u._remote_back_local()
        self.assertEqual(rs._BACK_LOCAL, [True])

    def test_back_entry_label(self):
        u = self.utils(origin='net')
        menu, labels = self.labels(u)
        index = labels.index('Fernsitzung beenden und lokal starten')
        with patch.object(u, '_local_runs', return_value=True):
            u._back_entry_label(menu, index)
        self.assertEqual(menu.entrycget(index, 'label'), 'Fernsitzung beenden')

    def test_check_entry_writes_remote_gui_json(self):
        u = self.utils()
        var = u._check_var(mb.START_SHOW)
        self.assertFalse(var.get())             # GUI-2-138: off from the factory
        real = cm.ProfileStore
        for want in (True, False):              # switched on in the menu, then off again
            var.set(want)
            with patch.object(cm, 'ProfileStore', lambda path='': real(path or self.path)):
                u._start_show_toggled()
            self.assertIs(json.load(open(self.path, encoding='utf-8'))['settings']['start_choice'], want)


class TestHelp(unittest.TestCase):
    def test_start_section_in_every_language(self):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            with self.subTest(lang=lang):
                with open(os.path.join(root, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                    text = f.read()
                part = text.split('@sub START', 1)[1]
                self.assertIn('--start-local', part)
                self.assertIn('--start ', part)             # KANN 2: --start alone is ambiguous
                self.assertIn('20', part)
                self.assertTrue(all(len(line) <= 79 for line in part.splitlines()))


if __name__ == '__main__':
    unittest.main()
