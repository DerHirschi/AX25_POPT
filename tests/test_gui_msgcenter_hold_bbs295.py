"""BBS-295 (b) (user, KOORDINATION>BBS-HOLD-FREIGABE / BBS-602): the message center's 'Hold' - the toolbar button
(All PN, All bulletins, forward queue) and the same item in the row menu, only with an open forward in the loaded
rows; greyed with the reason in the label (forward running / no open forward). Both send bbs.hold_by_hand; a
refusal of the core shows its text in the status line. Over the facade stand-in of test_gui_msgcenter_port (Tk,
xvfb). Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from gui.msgcenter import data_model as dm
from gui.msgcenter import folder_model as fm
from gui.msgcenter import port_model as pm
from gui.msgcenter import write_model as wm
from test_gui_msgcenter_r75_114 import _Win


class TestHoldState(unittest.TestCase):
    def test_matrix(self):
        cases = (('fwd_q', 'F', wm.HOLD_OK), ('fwd_q', 'S=', wm.HOLD_OK), ('fwd_q', '$', wm.HOLD_OK),
                 ('fwd_q', 'SW', wm.HOLD_RUNNING), ('fwd_q', 'S+', wm.HOLD_NO_OPEN), ('fwd_q', 'H', wm.HOLD_NO_OPEN),
                 ('partner:MD2BBS', 'F', wm.HOLD_OK), ('partner:MD2BBS', 'SW', wm.HOLD_RUNNING),
                 ('bbs_pn', '$', wm.HOLD_OK), ('bbs_pn', 'S+', wm.HOLD_OK), ('bbs_pn', 'F', wm.HOLD_NO_OPEN),
                 ('bbs_bl', 'S+', wm.HOLD_OK), ('bbs_bl', 'H', wm.HOLD_NO_OPEN),
                 ('pms_in', '$', wm.HOLD_NO_OPEN), ('sent', 'S+', wm.HOLD_NO_OPEN), ('hold', 'H', wm.HOLD_NO_OPEN))
        for folder, flag, want in cases:
            with self.subTest(folder=folder, flag=flag):
                self.assertEqual(wm.hold_state(folder, [{'bid': 'A1', 'flag': flag}]), want)
        self.assertEqual(wm.hold_state('fwd_q', [{'bid': 'A1', 'flag': 'SW'}, {'bid': 'A2', 'flag': 'F'}]),
                         wm.HOLD_OK)                                   # one of several can
        self.assertEqual(wm.hold_state('fwd_q', [{'bid': '', 'flag': 'F'}]), wm.HOLD_NO_OPEN)
        self.assertEqual(wm.hold_state('fwd_q', []), wm.HOLD_NO_OPEN)

    def test_plan_and_command(self):
        self.assertEqual(wm.write_plan(fm.A_HOLD, 'fwd_q', [{'bid': 'A1'}, {'bid': 'A2'}]),
                         [('hold', (['A1', 'A2'],))])
        self.assertEqual(pm.COMMANDS['hold'], ('bbs.hold_by_hand', ('bids',)))
        self.assertTrue(wm.can(pm.PortWriter(None, lambda *_a: None), fm.A_HOLD))     # the button is not grey


class TestHoldWindow(_Win):
    def rows(self, folder, flag, n=1):
        self.win._item = folder
        self.win._rows = [dict(dm.row_of({}), bid=f'A{i}_MD5BBS', flag=flag) for i in range(n)]

    def lines(self, iid='0'):
        return self.menu(iid)

    def test_menu_line_per_state(self):
        t = self.win._getTabStr
        for folder, flag, label, enabled in (('fwd_q', 'F', 'mc_a_hold', True),
                                             ('fwd_q', 'SW', 'mc_rm_hold_running', False),
                                             ('fwd_q', 'S+', 'mc_rm_hold_no_fwd', False),
                                             ('bbs_pn', 'S+', 'mc_a_hold', True),
                                             ('bbs_bl', 'F', 'mc_rm_hold_no_fwd', False)):
            self.rows(folder, flag)
            with self.subTest(folder=folder, flag=flag):
                lines = self.lines()
                shown = [k for k in ('mc_a_hold', 'mc_rm_hold_running', 'mc_rm_hold_no_fwd') if t(k) in lines]
                self.assertEqual(shown, [label])                       # exactly one, the reason in its label
                self.assertEqual(lines[t(label)], enabled)

    def test_no_hold_line_outside_the_bbs_area(self):
        t = self.win._getTabStr
        for folder in ('pms_in', 'drafts', 'sent', 'hold', 'trash'):
            self.rows(folder, '$')
            with self.subTest(folder=folder):
                lines = self.lines()
                for key in ('mc_a_hold', 'mc_rm_hold_running', 'mc_rm_hold_no_fwd'):
                    self.assertNotIn(t(key), lines)

    def test_menu_hold_sends_the_command(self):
        self.rows('fwd_q', 'F')
        self.win._port = True
        with mock.patch.object(pm, 'core_call_then', return_value=True) as call:
            self.assertTrue(self.win.hold_row('0'))
        self.assertEqual(call.call_args[0][1], 'bbs.hold_by_hand')
        self.assertEqual(call.call_args[1], {'bids': ['A0_MD5BBS']})

    def test_greyed_line_sends_nothing(self):
        self.rows('fwd_q', 'SW')
        self.win._port = True
        with mock.patch.object(pm, 'core_call_then', return_value=True) as call:
            self.assertFalse(self.win.hold_row('0'))
            self.assertFalse(self.win.hold_row('9'))
        call.assert_not_called()

    def test_toolbar_button(self):
        for flag, usable in (('F', True), ('SW', False), ('S+', False)):
            self.rows('fwd_q', flag, n=2)
            with self.subTest(flag=flag), mock.patch.object(type(self.win), 'selected_rows',
                                                            lambda s: list(s._rows)):
                self.assertEqual(fm.A_HOLD in self.win.usable_actions(), usable)
                self.assertIn(fm.A_HOLD, self.win.folder_buttons())

    def test_refusal_text_in_the_status_line(self):
        t = self.win._getTabStr
        self.win._write_done((False, 'bbs_hbh_running'), None)
        self.assertEqual(self.win._write_error, t('bbs_hbh_running'))
        self.win._write_done((False, 'other text'), None)
        self.assertEqual(self.win._write_error, 'other text')           # other errors as before


if __name__ == '__main__':
    unittest.main()
