import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 173 (user 29.12.): the main window shows in its icon bar when a remote GUI is logged in - its own icon,
grey without, red with at least one; tooltip with the number, port and TLS; a monitor line when the number
changes. Data as the box REMOTE GUI of the system schema (web.status -> area 'gui', sessions), over query_async,
at most every RGUI_POLL_S, never waiting in the tasker. No icon in the remote GUI itself."""
import sys
import unittest
from types import ModuleType, SimpleNamespace as NS
from unittest import mock

from gui.guiMain import service_states as ss
from test_gui_service_icons import TestIconFrame


def tr(key):
    return {'svc_icon_rgui_clients': 'n={}', 'svc_icon_rgui_port': 'port={} tls={}', 'svc_rgui_msg_more': '+{}',
            'svc_rgui_msg_less': '-{}'}.get(key, key)


def status(n, running=True, tls=True, port=10093):
    return {'bbs': {'running': False}, 'gui': {'running': running, 'address': ['10.0.0.5', port],
                                               'sessions': n, 'tls': tls}}


class TestRguiModel(unittest.TestCase):
    def test_rgui_of(self):
        self.assertEqual(ss.rgui_of(status(2)), {'known': True, 'running': True, 'n': 2, 'port': 10093, 'tls': True})
        self.assertEqual(ss.rgui_of(status(2, running=False))['n'], 0)          # off: no clients counted
        self.assertEqual(ss.rgui_of({'bbs': {}})['running'], False)              # no gui area configured
        self.assertFalse(ss.rgui_of(None)['known'])                              # web service not running
        self.assertEqual(ss.rgui_of(dict(status(0), gui={'running': True, 'sessions': 'x'}))['n'], 0)
        self.assertNotIn('10.0.0.5', repr(ss.rgui_of(status(1))))                # never the address

    def test_tip(self):
        self.assertEqual(ss.rgui_tip(ss.rgui_of(status(1)), tr).split('\n'),
                         ['svc_icon_rgui', 'n=1', 'port=10093 tls=svc_icon_rgui_yes'])
        self.assertIn('tls=svc_icon_rgui_no', ss.rgui_tip(ss.rgui_of(status(0, tls=False)), tr))
        self.assertEqual(ss.rgui_tip(ss.rgui_of(status(1, running=False)), tr).split('\n'),
                         ['svc_icon_rgui', 'svc_icon_rgui_off'])
        self.assertEqual(ss.rgui_tip(ss.rgui_of(None), tr), 'svc_icon_rgui')

    def test_change_msg(self):
        self.assertEqual(ss.rgui_change_msg(None, 0, tr), '')                    # first answer, nobody there
        self.assertEqual(ss.rgui_change_msg(None, 1, tr), '+1')                  # first answer, one there
        self.assertEqual(ss.rgui_change_msg(1, 1, tr), '')
        self.assertEqual(ss.rgui_change_msg(1, 2, tr), '+2')
        self.assertEqual(ss.rgui_change_msg(2, 0, tr), '-0')

    def test_strings_in_all_languages(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in ('svc_icon_rgui', 'svc_icon_rgui_clients', 'svc_icon_rgui_port', 'svc_icon_rgui_yes',
                    'svc_icon_rgui_no', 'svc_icon_rgui_off', 'svc_rgui_msg_more', 'svc_rgui_msg_less'):
            texts = STR_TABLE_MON[key]
            self.assertEqual(len(texts), 11, key)
            self.assertEqual(len(set(texts[2:])) > 1 or key == 'svc_icon_rgui_port', True, key)

    def test_help_in_all_languages(self):
        import os
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        for lang in ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp'):
            with open(os.path.join(root, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                text = f.read()
            self.assertIn('⌨', text, lang)
            par = text.splitlines()[-7:]                                         # the new paragraph at the end
            self.assertTrue(any('⌨' in line for line in par), lang)
            self.assertTrue(all(len(line) <= 79 for line in par), lang)


class TestRguiIcon(unittest.TestCase):
    setUp = TestIconFrame.setUp
    tearDown = TestIconFrame.tearDown

    def icon(self):
        return self.frame._status_frame.icon_tab['rgui']

    def test_grey_red_grey_tip_and_lines(self):
        said = []
        self.frame._main_gui.sysMsg_to_monitor = said.append
        icon = self.icon()
        self.assertFalse(icon.icon_state)                                        # grey before any answer
        shown = []
        for n in (0, 1, 2, 2, 0):
            self.frame.show_rgui(ss.rgui_of(status(n)))
            shown.append((icon.icon_state, icon.icon.cget('foreground')))
        self.assertEqual(shown, [(False, '#fa2020'), (True, '#fa2020'), (True, '#fa2020'), (True, '#fa2020'),
                                 (False, '#fa2020')])
        self.assertEqual(len(said), 3)                                           # 0->1, 1->2, 2->0
        self.assertIn('2', said[1])
        self.frame.show_rgui(ss.rgui_of(status(1, tls=False)))
        tip = self.frame._tips['rgui']._text
        self.assertIn('10093', tip)
        self.assertNotIn('10.0.0.5', tip)
        self.assertEqual(icon.icon.winfo_manager(), 'pack')                      # shown in the local main window

    def test_counter_check_same_state_no_tk_call(self):
        self.frame.show_rgui(ss.rgui_of(status(1)))
        icons = self.frame._status_frame
        with mock.patch.object(icons, 'set_icon_state') as setter:
            self.frame.show_rgui(ss.rgui_of(status(1)))
            self.assertEqual(setter.call_count, 0)

    def test_over_web_status_async_every_two_seconds(self):
        import core.ui_port.settings_port  # noqa: F401  (registers web.status)
        svc = NS(status=lambda: status(1))
        mod = ModuleType('web.service')
        mod.get_web_service = lambda: svc
        asked = []
        real = self.frame._main_gui.ui_client.query_async

        def query_async(name, *a, **k):
            asked.append(name)
            return real(name, *a, **k)
        self.frame._main_gui.ui_client.query_async = query_async
        with mock.patch.dict(sys.modules, {'web.service': mod}), \
                mock.patch('gui.guiMain.ui_access.core_query', side_effect=AssertionError('waits')):
            self.frame.rgui_tasker(now=100.0)
            self.frame.rgui_tasker(now=100.5)                                    # on its way: not twice
            for _ in range(20):
                self.pump()
                self.frame._main_gui.ui_client.poll()
                if self.icon().icon_state:
                    break
            self.assertTrue(self.icon().icon_state)                              # red
            self.frame.rgui_tasker(now=101.0)                                    # within RGUI_POLL_S: not asked
            self.frame.rgui_tasker(now=102.1)
        self.assertEqual(asked, ['web.status', 'web.status'])

    def test_late_answer_after_the_bar_is_gone(self):
        self.frame.destroy()
        from log_assert import assert_no_logs
        with assert_no_logs(self, None, 'ERROR'):
            self.frame._rgui_came(True, '', status(1))                       # no TclError, nothing shown
        self.assertIsNone(self.frame._rgui)

    def test_no_icon_in_the_remote_gui(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame
        self.frame._main_gui.ui_client.origin = 'net'
        try:
            frame = AlarmIconFrame(self.root, self.frame._main_gui)
        finally:
            self.frame._main_gui.ui_client.origin = 'local'
        self.assertEqual(frame._status_frame.icon_tab['rgui'].icon.winfo_manager(), '')
        frame.show_module_icons([])                                              # N131: module views again
        self.assertEqual(frame._status_frame.icon_tab['rgui'].icon.winfo_manager(), '')
        self.frame.show_module_icons(['web'])                                    # local: a mandatory module
        self.assertEqual(self.icon().icon.winfo_manager(), 'pack')
        frame.rgui_tasker(now=1000.0)
        self.assertEqual(frame._rgui_ticket, 0)                                  # never asks there


if __name__ == '__main__':
    unittest.main()
