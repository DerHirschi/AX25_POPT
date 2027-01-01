import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION (GCV-11, Testwache, remote GUI x10): Settings > Port showed 'Port not initialised - check the
settings and save' for a running port when the core gave no answer to settings.port_live in time - a fault the port
does not have, and a reason to change and save what is right. No answer is now 'State unknown - no answer from the
core, asking again', and the page asks again without waiting (query_async, never a blocking query from the Tk thread)
until the core answers; then the real state.
Counter-checks: a core that answers 'no such port' still reads 'not initialised'; without a core (no client) as
before. Tk part needs a display (xvfb-run -a). Documentation addresses, ports 10093+n."""
import unittest
from unittest import mock

from gui.settings import cfg_source
from gui.settings.port_settings import model

OWNER = object()
RUNNING = {'port_id': 1, 'exists': True, 'running': True, 'device_state': 'running'}


class _Core:
    """ core_link with a core that does not answer settings.port_live now; the async answers are kept """
    def __init__(self, row=None, owner=OWNER):
        self.row, self.owner, self.asked = row, owner, []

    def query(self, _win, name, **_args):
        return self.row if name == 'settings.port_live' else None

    def query_async(self, _win, name, done, **args):
        if self.owner is None:
            return 0
        if name == 'settings.port_live':
            self.asked.append((args, done))
        return 1

    def patch(self, case):
        for name in ('query', 'query_async'):
            patcher = mock.patch.object(cfg_source.core_link, name, getattr(self, name))
            patcher.start()
            case.addCleanup(patcher.stop)
        patcher = mock.patch.object(cfg_source.core_link, 'owner_of', lambda _w: self.owner)
        patcher.start()
        case.addCleanup(patcher.stop)


class TestSource(unittest.TestCase):
    def test_no_answer_is_unknown_and_the_answer_comes_later(self):
        core = _Core()
        core.patch(self)
        src = cfg_source.LocalCfgSource(win=object())
        self.assertIsNone(src.port_obj(1))
        self.assertTrue(src.state_unknown(1))
        got = []
        self.assertTrue(src.ask_port_later(1, got.append))
        (args, done), = core.asked
        self.assertEqual(args, {'port_id': 1})
        done(False, 'no answer', None)                  # still none: unknown, nothing handed on
        self.assertEqual((got, src.state_unknown(1)), ([], True))
        done(True, None, dict(RUNNING))
        self.assertTrue(got[0].device_is_running)
        self.assertFalse(src.state_unknown(1))

    def test_the_core_says_no_such_port(self):
        """ counter-check: an answer without the port is 'not set up' as before """
        _Core(row={'port_id': 1, 'exists': False}).patch(self)
        src = cfg_source.LocalCfgSource(win=object())
        self.assertIsNone(src.port_obj(1))
        self.assertFalse(src.state_unknown(1))

    def test_without_a_core_as_before(self):
        _Core(owner=None).patch(self)
        src = cfg_source.LocalCfgSource(win=object())
        self.assertIsNone(src.port_obj(1))
        self.assertFalse(src.state_unknown(1))
        self.assertFalse(src.ask_port_later(1, lambda _p: None))

    def test_model(self):
        self.assertEqual(model.port_state(None, False, True), ('wait', 'pset_state_unknown'))
        self.assertEqual(model.port_state(None), ('down', 'pset_state_not_init'))
        self.assertEqual(model.port_state(None, True, True), ('off', 'pset_state_new'))


try:
    from test_gui_port_settings_scroll import _Tk
except ImportError:             # pragma: no cover - the Tk base needs its modules
    _Tk = unittest.TestCase


class TestPortPage(_Tk):
    def _tab(self, core, lang=1, width=1064):
        from cfg.popt_config import POPT_CFG
        core.patch(self)
        patcher = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang)
        patcher.start()
        self.addCleanup(patcher.stop)
        return self.tab_in(self.window(width, 570), 'KISSTCP')

    def test_header_unknown_then_the_real_state(self):
        from fnc.str_fnc import get_strTab
        core = _Core()
        tab = self._tab(core)
        self.assertTrue(tab._state_full.endswith(get_strTab('pset_state_unknown', 1)), tab._state_full)  # not init
        self.assertEqual(len(core.asked), 1)            # asked again without waiting, once
        tab._show_port_state()                          # the 2 s round while the question is open: not again
        self.assertEqual(len(core.asked), 1)
        core.asked[0][1](True, None, dict(RUNNING))
        self.assertTrue(tab._state_full.endswith(get_strTab('pset_state_running', 1)), tab._state_full)

    def test_a_lost_answer_is_asked_again(self):
        core = _Core()
        tab = self._tab(core)
        tab._ask_timed_out()
        tab._show_port_state()
        self.assertEqual(len(core.asked), 2)

    def test_eleven_languages_fit_the_header(self):
        """ the long text is shortened to the header's room (elide), the whole text kept for the tooltip """
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            for width in (1064, 1280):
                with self.subTest(lang=lang, width=width):
                    tab = self._tab(_Core(), lang, width)
                    self.assertTrue(tab._state_full.endswith(get_strTab('pset_state_unknown', lang)))
                    head, label = tab._head, tab._state_label
                    x, _y, w, _h = head.grid_bbox(0, 0, 3, 0)
                    self.assertLessEqual(label.winfo_reqwidth(), head.winfo_width() - x - w + 2)



from fit_themes import each_theme  # noqa: E402


@each_theme
class TestHeaderFit(TestPortPage):
    """ the unknown state in the header: 11 languages x 6 themes, +10 % fonts, 1280x720 and 1536x810 """
    def _tab(self, core, lang=1, width=1280, height=720):
        from cfg.popt_config import POPT_CFG
        core.patch(self)
        patcher = mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.top = self.window(width, height)
        return self.tab_in(self.top, 'KISSTCP')

    def test_header_fit_every_language(self):
        from test_bbs_settings_bs3 import wider_fonts
        from gui.gui_classes import guiCL_fit
        worst = None
        with wider_fonts(self.root):
            for lang in range(11):
                for width, height in ((1280, 720), (1536, 810)):
                    tab = self._tab(_Core(), lang, width, height)
                    head, label = tab._head, tab._state_label
                    head.update()
                    x, _y, w, _h = head.grid_bbox(0, 0, 3, 0)
                    rest = head.winfo_width() - x - w - label.winfo_reqwidth()
                    self.assertGreaterEqual(rest, -guiCL_fit.TOLERANCE, (lang, width))
                    worst = rest if worst is None else min(worst, rest)
                    self.top.destroy()
        print(f'FIT-REST GCV-11 port state header: tightest rest {worst} px')

    # the functional tests run in TestPortPage once
    test_header_unknown_then_the_real_state = None
    test_a_lost_answer_is_asked_again = None
    test_eleven_languages_fit_the_header = None


if __name__ == '__main__':
    unittest.main()
