"""
R83-1 C13 (user 02.01.): the web cloud in the alarm/icon bar was green with BBS web and system web off -
web_active() counted every area of web.service.status(), the remote GUI listener 'gui' too, which has its own icon
'rgui'. Now only the web areas (bbs, sys); the tooltip names the areas that run. The remote GUI reads the same
function (web.status is local_only). No layout change.
"""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from cfg.string_tab_mon import STR_TABLE_MON
from gui.guiMain import service_states as ss


def svc(**running):
    return NS(status=lambda: {area: {'running': on} for area, on in running.items()})


class TestWebCloud(unittest.TestCase):

    def test_remote_gui_listener_alone_is_no_web(self):
        self.assertFalse(ss.web_active(svc(bbs=False, sys=False, gui=True)))
        self.assertEqual(ss.web_running(svc(bbs=False, sys=False, gui=True)), [])

    def test_web_areas(self):
        self.assertTrue(ss.web_active(svc(bbs=True, gui=False)))
        self.assertEqual(ss.web_running(svc(gui=True, sys=True, bbs=True)), ['bbs', 'sys'])
        self.assertEqual(ss.web_running(NS(status=lambda: None)), [])

    def test_tip_names_running_areas(self):
        tr = lambda key: STR_TABLE_MON[key][1]      # noqa: E731  (English)
        tip = ss.web_tip(['bbs', 'sys'], {}, tr)
        self.assertEqual(tip.splitlines(), [STR_TABLE_MON['svc_icon_web'][1], 'Running: bbs, sys'])
        tip = ss.web_tip([], {'sys': 'bind failed'}, tr)
        self.assertEqual(tip.splitlines()[1:], ['Not started – sys: bind failed'])
        self.assertEqual(ss.web_tip([], {}, tr), STR_TABLE_MON['svc_icon_web'][1])

    def test_text_in_11_languages(self):
        texts = STR_TABLE_MON['svc_icon_web_running']
        self.assertEqual(len(texts), 11)
        for text in texts:
            self.assertEqual(text.format('bbs').count('bbs'), 1)

    def test_alarm_frame_tooltip_once_per_change(self):
        from gui.guiMain.frames.guiMain_AlarmFrame import AlarmIconFrame as Frame
        frame = Frame.__new__(Frame)
        frame._web_problems = None
        frame._tips = {'web': mock.Mock()}
        frame._tr = lambda key: STR_TABLE_MON[key][0]
        frame._show_web_problems({}, ['bbs'])
        frame._show_web_problems({}, ['bbs'])
        self.assertEqual(frame._tips['web'].set_text.call_count, 1)
        self.assertIn('Läuft: bbs', frame._tips['web'].set_text.call_args[0][0])
        frame._show_web_problems({}, [])
        self.assertEqual(frame._tips['web'].set_text.call_count, 2)


if __name__ == '__main__':
    unittest.main()
