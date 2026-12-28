"""KOORDINATION>GUI-249 (2): after saving the port settings one message with a line per changed port, from the
answer of port.apply_cfg (PRIO 157 'effect' / 'keys'): taken over, only for new connections (running links keep
their values) or restarted (with the disconnected stations). Replaces port_disco2. Stub core of
tests/settings_fake.py; no display needed."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.settings import guiPortSettings as gps
from gui.settings.port_settings import effect_model as em
from tests.test_gui_port_settings_t2 import _PM, _Tab, _save, _win


def tr(key):
    return get_strTab(key, 1)


class _ReportPM(_PM):
    """ a port manager with PRIO 157's apply_report """

    def __init__(self, answers, reports, conns=None):
        super().__init__(answers, conns)
        self.reports = reports

    def apply_report(self, port_id):
        return self.reports.get(port_id, {})


class TestModel(unittest.TestCase):
    def test_effect_from_the_answer_or_its_result(self):
        self.assertEqual(em.effect_of({'effect': 'new_conn', 'result': 'live'}), em.NEW_CONN)
        for result, want in (('reinit', em.RESTART), ('reinit_needed', em.RESTART), ('live', em.LIVE),
                             ('none', em.NONE), ('deleted', '')):
            self.assertEqual(em.effect_of({'result': result, 'effect': ''}), want)
        self.assertEqual(em.effect_of(None), '')

    def test_lines(self):
        self.assertEqual(em.line(1, {'effect': 'live', 'keys': {'live': ['parm_PortName']}}, tr),
                         'Port 1: taken over')                              # live: no key list
        got = em.line(2, {'effect': 'new_conn', 'keys': {'new_conn': ['parm_MaxFrame', 'parm_PacLen']}}, tr)
        self.assertEqual(got, 'Port 2: applies to new connections, running links stay as they are '
                              '(parm_MaxFrame, parm_PacLen)')
        got = em.line(3, {'effect': 'restart', 'result': 'reinit', 'connections': 2,
                          'keys': {'restart': ['a', 'b', 'c', 'd', 'e']}}, tr)
        self.assertEqual(got, 'Port 3: restarts (a, b, c, d …) – 2 connection(s) disconnected')
        self.assertEqual(em.line(4, {'effect': 'none'}, tr), '')
        # reinit_needed: nothing restarted yet, nobody disconnected
        self.assertNotIn('disconnected', em.line(5, {'result': 'reinit_needed', 'connections': 3}, tr))

    def test_message_only_when_a_port_did_not_take_everything_live(self):
        live = (1, {'effect': 'live'})
        self.assertEqual(em.message([live, (2, {'effect': 'none'})], tr), '')
        text = em.message([live, (2, {'effect': 'none'}), (3, {'effect': 'new_conn', 'keys': {}})], tr)
        self.assertEqual(text.split('\n'), ['Port 1: taken over',
                                            'Port 3: applies to new connections, running links stay as they are'])

    def test_texts_in_every_language(self):
        for key in ('pset_eff_title', 'pset_eff_live', 'pset_eff_new_conn', 'pset_eff_restart', 'pset_eff_disco'):
            for lang in range(11):
                with self.subTest(key=key, lang=lang):
                    text = get_strTab(key, lang)
                    self.assertTrue(text and text != key)
                    if key != 'pset_eff_title':
                        self.assertIn('{}', text)


class TestWindow(unittest.TestCase):
    def save(self, pm, tabs):
        win, _h = _win(pm, tabs)
        win._lang = 1
        with mock.patch.object(gps, 'messagebox') as box:
            _save(win)
        return box

    def test_one_message_with_every_changed_port(self):
        pm = _ReportPM({0: 'live', 1: 'live', 2: 'reinit'},
                       {0: {'effect': 'live', 'keys': {'live': ['parm_PortName']}},
                        1: {'effect': 'new_conn', 'keys': {'new_conn': ['parm_T2']}},
                        2: {'effect': 'restart', 'keys': {'restart': ['parm_PortTyp']}}},
                       conns={2: {'x': object()}})
        box = self.save(pm, {0: _Tab(), 1: _Tab(), 2: _Tab()})
        box.showinfo.assert_called_once()
        title, text = box.showinfo.call_args.args[:2]
        self.assertEqual(title, tr('pset_eff_title'))
        self.assertEqual(text.split('\n'), [
            'Port 0: taken over',
            'Port 1: applies to new connections, running links stay as they are (parm_T2)',
            'Port 2: restarts (parm_PortTyp) – 1 connection(s) disconnected'])
        self.assertEqual(pm.reinit, [2])

    def test_live_only_no_message(self):
        pm = _ReportPM({0: 'live'}, {0: {'effect': 'live', 'keys': {'live': ['parm_PortName']}}})
        self.save(pm, {0: _Tab()}).showinfo.assert_not_called()

    def test_old_note_gone(self):
        import inspect
        self.assertNotIn('port_disco2', inspect.getsource(gps))

    def test_failed_answer_is_left_out(self):
        win, _h = _win(_PM({}), {})
        win._lang = 1
        with mock.patch.object(gps, 'messagebox') as box, self.assertLogs('PoPT', 'WARNING'):
            gps.PortSettingsWin._port_applied(win, 1, False, 'refused', None, last=False)
            gps.PortSettingsWin._port_applied(win, 2, True, '', {'result': 'live', 'effect': 'new_conn',
                                                                'keys': {}, 'connections': 0}, last=True)
        self.assertEqual(box.showinfo.call_args.args[1],
                         'Port 2: applies to new connections, running links stay as they are')


if __name__ == '__main__':
    unittest.main()
