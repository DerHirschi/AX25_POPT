import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 36: status icons for security, router and web server in the main window's icon bar - cheap reads, on
only when the service runs, a click opens its window, no exception from a failing read."""
import sys
import tkinter as tk
import unittest
from types import ModuleType, SimpleNamespace as NS
from unittest import mock

from gui.guiMain import service_states as ss


def core(sec=None, engine=None):
    return NS(get_security=lambda: NS(snapshot=lambda: sec) if sec is not False else None,
              get_routing_engine=lambda: engine, get_aprs_ais=lambda: None)


class TestStates(unittest.TestCase):
    def test_security(self):
        self.assertTrue(ss.security_active(core({'status': {'running': True, 'enabled': True}})))
        self.assertFalse(ss.security_active(core({'status': {'running': True, 'enabled': False}})))
        self.assertFalse(ss.security_active(core({'status': {'running': False}})))
        self.assertFalse(ss.security_active(core({})))                  # API without engine: empty snapshot
        self.assertFalse(ss.security_active(core(False)))               # no security object

    def test_router(self):
        self.assertTrue(ss.router_active(core(engine=NS(enabled=True))))
        self.assertFalse(ss.router_active(core(engine=NS(enabled=False))))
        self.assertFalse(ss.router_active(core(engine=None)))

    def test_web(self):
        running = NS(status=lambda: {'bbs': {'running': False}, 'sys': {'running': True}})
        self.assertTrue(ss.web_active(running))
        self.assertFalse(ss.web_active(NS(status=lambda: {'bbs': {'running': False}})))
        mod = ModuleType('web.service')
        mod.get_web_service = lambda: running
        with mock.patch.dict(sys.modules, {'web': ModuleType('web'), 'web.service': mod}):
            self.assertTrue(ss.web_active())
        with mock.patch.dict(sys.modules, {'web': None, 'web.service': None}):
            self.assertFalse(ss.web_active())                           # no web package (before feature/web)

    def test_web_problems(self):
        svc = NS(status=lambda: {'bbs': {'running': False, 'problem': 'bind: Address already in use'},
                                 'sys': {'running': False, 'problem': 'off'}})
        self.assertEqual(ss.web_problems(svc), {'bbs': 'bind: Address already in use'})
        self.assertEqual(ss.web_problems(NS(status=lambda: {'bbs': {'running': True, 'problem': ''}})), {})
        with mock.patch.dict(sys.modules, {'web': None, 'web.service': None}):
            self.assertEqual(ss.web_problems(), {})                    # no web package

    def test_security_level_from_state(self):
        def with_state(st):
            return NS(get_security=lambda: NS(state=lambda: st, snapshot=lambda: {}))
        self.assertEqual(ss.security_level(with_state({'level': 'alarm', 'notices_open': 2})), ('alarm', 2))
        self.assertEqual(ss.security_level(with_state({'level': 'warn', 'notices_open': 'x'})), ('warn', 0))
        self.assertEqual(ss.security_level(with_state({'level': 'none'})), ('off', 0))        # NullSecurity
        self.assertEqual(ss.security_level(core({'status': {'running': True}})), ('ok', 0))  # core without state()
        self.assertEqual(ss.security_level(core(False)), ('off', 0))

    def test_router_health(self):
        def engine(status=None, enabled=True, published=True):
            wanted = []
            eng = NS(enabled=enabled, want_snapshot=lambda *parts: wanted.extend(parts),
                     latest_snapshot=lambda: {'status': status} if published else None)
            return eng, wanted
        self.assertEqual(ss.router_health(core(engine=None))['level'], 'off')
        eng, wanted = engine(enabled=False)
        self.assertEqual(ss.router_health(core(engine=eng))['level'], 'off')
        self.assertEqual(wanted, [])                                    # off: no snapshot asked for
        eng, wanted = engine(published=False)
        self.assertEqual(ss.router_health(core(engine=eng)),
                         {'level': 'ok', 'links_up': None, 'links_total': None, 'problem': None})
        self.assertEqual(wanted, ['status'])
        eng, _ = engine({'links_up': 2, 'links_total': 3, 'auto_up': 0, 'problem': None})
        self.assertEqual(ss.router_health(core(engine=eng)),
                         {'level': 'ok', 'links_up': 2, 'links_total': 3, 'problem': None})
        eng, _ = engine({'links_up': 0, 'links_total': 3, 'problem': 'no_links_up'})
        self.assertEqual(ss.router_health(core(engine=eng))['level'], 'warn')
        eng, _ = engine({'enabled': True})                              # older core: no fields, no guess
        self.assertEqual(ss.router_health(core(engine=eng))['level'], 'ok')
        self.assertEqual(ss.router_health(core(engine=NS(enabled=True)))['level'], 'ok')    # no snapshot API

    def test_router_tip(self):
        tr = lambda key: key + '{}{}' if key in ('svc_router_links',) else key     # noqa: E731
        self.assertEqual(ss.router_tip({'level': 'ok'}, tr), 'svc_icon_router')
        tip = ss.router_tip({'level': 'warn', 'links_up': 1, 'links_total': 3, 'problem': 'neighbour_lost'}, tr)
        self.assertEqual(tip.split('\n'), ['svc_icon_router', 'svc_router_links13', 'svc_router_neighbour_lost'])
        unknown = lambda k: k + ' {}' if k == 'svc_router_problem' else k     # noqa: E731
        tip = ss.router_tip({'level': 'warn', 'problem': 'new_code'}, unknown)
        self.assertTrue(tip.endswith('svc_router_problem new_code'))
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in ['svc_router_links', 'svc_router_problem'] + ['svc_router_' + p for p in ss.ROUTER_PROBLEMS]:
            self.assertEqual(len(STR_TABLE_MON[key]), 11, key)

    def test_a_failing_read_is_off(self):
        def boom():
            raise RuntimeError('core going down')
        bad = NS(get_security=boom, get_routing_engine=boom)
        self.assertEqual(ss.service_states(bad, NS(status=boom)), {'security': False, 'router': False, 'web': False})


class TestIconFrame(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        self.lock = {'locked': False, 'by': '', 'since': 0.0, 'error': ''}
        # R62b: the lock comes with the snapshot security.icon - the core's read of remote_lock is patched
        patcher = mock.patch('core.security.remote_lock.lock_state', side_effect=lambda: dict(self.lock))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.opened = []
        self.settings = NS(show_tab=lambda key: self.opened.append(('tab', key)))
        tm = NS(open_security_win=lambda tab='': self.opened.append('security' + tab),
                open_RoutingTab_win=lambda: self.opened.append('routing'),
                open_settings_window=lambda key: self.opened.append(key),
                get_settings_windows=lambda: [self.settings],
                open_BlockList_win=lambda: None, open_MH_win=lambda: None, open_window=lambda k: None)
        # GUI-177: the frame reads security.icon / routing.health through a real client over the fake core
        import threading
        import core.routing.routing_ui_port  # noqa: F401  (registers routing.health)
        import core.security.security_ui_port  # noqa: F401  (registers security.icon)
        from core.ui_port import LocalClient
        from test_ui_port_s2_facade import fake_core, tasker_round
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        sec = NS(snapshot=lambda: {'status': {'running': True, 'enabled': True}}, state=lambda: {'level': 'ok'})
        self.core.get_security, self.core.get_routing_engine = lambda: sec, lambda: NS(enabled=False)
        client = LocalClient(self.core, role='admin')
        self.addCleanup(client.close)
        self.pump = lambda: (tasker_round(self.core), tasker_round(self.core))
        self.pump()

        def no_core():
            raise AssertionError('direct core access')
        gui = NS(get_PH_mainGUI=no_core, toplevel_manager=tm, ui_client=client)
        self.frame = AlarmIconFrame(self.root, gui)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_states_set_on_change_only(self):
        icons = self.frame._status_frame
        with mock.patch.object(icons, 'set_icon_state', wraps=icons.set_icon_state) as setter:
            self.frame.service_icons_tasker()
            self.assertEqual(sorted(c.args for c in setter.call_args_list),
                             [('remote_lock', False), ('router', False), ('security', True), ('web', False)])
            setter.reset_mock()
            self.frame.service_icons_tasker()                           # nothing changed: no Tk call
            self.assertEqual(setter.call_count, 0)
            self.core.get_routing_engine = lambda: NS(enabled=True, want_snapshot=lambda *_p: None,
                                                      latest_snapshot=lambda: None)
            self.core.ui_snapshots.mark_dirty('routing.health_state')     # S3.4b: a snapshot, built again within
            self.pump()                                                   # HEALTH_REFRESH_S (here: at once)
            self.frame.service_icons_tasker()
            self.assertEqual([c.args for c in setter.call_args_list], [('router', True)])

    def test_security_levels_colour_and_blink(self):
        icon = self.frame._status_frame.icon_tab['security']
        alarms = self.frame._status_frame._active_alarms
        shown = []
        for level, notices in (('ok', 0), ('warn', 1), ('alarm', 2), ('off', 0)):
            self.frame.show_security_level(level, notices)
            blinking = any('security' in icons for icons in alarms.values())
            shown.append((icon.icon.cget('foreground'), icon.icon_state, blinking))
        self.assertEqual(shown, [('#18e002', True, False), ('orange', True, False), ('#fa2020', True, True),
                                 ('#18e002', False, False)])
        self.frame.show_security_level('warn', 3)
        self.assertIn('3', self.frame._tips['security']._text)

    def test_router_colours_and_tooltip(self):
        icon = self.frame._status_frame.icon_tab['router']
        shown = []
        for health in ({'level': 'ok', 'links_up': 2, 'links_total': 2, 'problem': None},
                       {'level': 'warn', 'links_up': 0, 'links_total': 2, 'problem': 'no_links_up'},
                       {'level': 'ok', 'links_up': 2, 'links_total': 2, 'problem': None},
                       {'level': 'off', 'links_up': None, 'links_total': None, 'problem': None}):
            self.frame.show_router_health(health)
            shown.append((icon.icon.cget('foreground'), icon.icon_state))
        self.assertEqual(shown, [('#18e002', True), ('yellow', True), ('#18e002', True), ('#18e002', False)])
        self.frame.show_router_health({'level': 'warn', 'links_up': 1, 'links_total': 4, 'problem': 'neighbour_lost'})
        self.assertIn('4', self.frame._tips['router']._text)
        icons = self.frame._status_frame
        with mock.patch.object(icons, 'set_icon_state') as setter:      # only the counts changed: tip, no Tk icon call
            self.frame.show_router_health({'level': 'warn', 'links_up': 2, 'links_total': 4,
                                           'problem': 'neighbour_lost'})
            self.assertEqual(setter.call_count, 0)

    def test_remote_lock_icon(self):
        """ GUI-103 / SECURITY>GUI-18: red lock while locked, tooltip since / by / error, a click opens Security """
        icon = self.frame._status_frame.icon_tab['remote_lock']
        self.frame.service_icons_tasker()
        self.assertFalse(icon.icon_state)
        self.lock.update(locked=True, by='gui', since=1.0e9, error='not saved (OSError)')
        self.core.ui_snapshots.mark_dirty('security.icon')     # the core builds the snapshot again
        self.pump()
        self.frame.service_icons_tasker()
        self.assertTrue(icon.icon_state)
        self.assertEqual(icon.icon.cget('foreground'), '#fa2020')
        tip = self.frame._tips['remote_lock']._text
        self.assertIn('gui', tip)
        self.assertIn('not saved (OSError)', tip)
        icon.icon.event_generate('<Button-1>', x=2, y=2)
        self.root.update()
        self.assertEqual(self.opened, ['security'])

    def test_click_goes_to_notices_when_open(self):
        seen = []
        self.frame._toplevel_manager.open_security_win = lambda t='': seen.append(t)
        self.frame.show_security_level('warn', 1)
        self.frame.open_security()
        self.frame.show_security_level('ok', 0)
        self.frame.open_security()
        self.assertEqual(seen, ['notices', ''])

    def test_clicks_open_the_windows(self):
        tab = self.frame._status_frame.icon_tab
        for name in ('security', 'router', 'web'):
            tab[name].icon.event_generate('<Button-1>', x=2, y=2)
        self.root.update()
        self.assertEqual(self.opened, ['security', 'routing', 'all_sett', ('tab', 'web_settings')])


if __name__ == '__main__':
    unittest.main()
