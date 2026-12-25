"""KOORDINATION>GUI-163 (user): in the message center an unread mail that stays selected alone for a while (default
1.5 s, 0 = at once, never) is marked read the way the button 'read/unread' does it (write facade set_new); the dot
of the row and the counts follow. A selection that moves on before, several selected mails or 'never' mark nothing.
Fake facades as in test_gui_msgcenter_window; calls MD<n>xxx only. Needs a display (xvfb)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import unittest
from unittest import mock

from log_assert import assert_no_logs
import test_gui_msgcenter_window as _w
from gui.msgcenter import center_win as cw

SHORT = 0.15            # seconds: a test delay, not one of the offered ones


class _Read(_w._Base):
    def setUp(self):
        super().setUp()
        self.writer = mock.Mock(spec=['set_flag', 'set_new', 'delete'])
        self.writer.set_new.return_value = (True, '')

    def open_with(self, delay):
        win = self.open()
        win._write_facade = self.writer
        win._read_names[delay] = cw.read_delay_text(delay, win._getTabStr)
        win._read_delay_var.set(win._read_names[delay])
        win._refresh_tree = mock.Mock(wraps=win._refresh_tree)
        return win

    def wait(self, win, seconds):
        end = time.time() + seconds
        while time.time() < end:
            win.update()
            time.sleep(0.01)
        self.pump(win)


class TestReadDelay(_Read):
    def test_selection_stays_marks_read(self):
        win = self.open_with(SHORT)
        win._list.selection_set('0')                    # MD2ABC 'Treffen', new
        win.update()
        self.assertEqual(_w.cell(win, '0', 'new'), cw.NEW_MARK)
        self.writer.set_new.assert_not_called()         # not before the delay
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.wait(win, SHORT + 0.3)
        self.writer.set_new.assert_called_once_with('2_MD2BBS', False)
        self.assertEqual(_w.cell(win, '0', 'new'), '')  # the dot goes
        self.assertFalse(win._rows[0]['new'])
        win._refresh_tree.assert_called()               # counts: tree and status line again
        self.bbs.set_in_msg_notNew.assert_not_called()  # the button's way, not the old one

    def test_selection_moves_on_before(self):
        win = self.open_with(SHORT)
        win._list.selection_set('0')
        win.update()
        win._list.selection_set('1')                    # an old mail: nothing to mark there
        win.update()
        self.wait(win, SHORT + 0.3)
        self.writer.set_new.assert_not_called()
        self.assertEqual(_w.cell(win, '0', 'new'), cw.NEW_MARK)

    def test_arrow_keys_move_on_before(self):
        win = self.open_with(SHORT)
        win._list.selection_set('0')
        win._list.focus('0')
        win._list.focus_force()
        win.update()
        win._list.event_generate('<Down>', when='tail')    # paging with the arrow keys
        win.update()
        self.assertEqual(win._list.selection(), ('1',))
        self.wait(win, SHORT + 0.3)
        self.writer.set_new.assert_not_called()

    def test_several_selected_mark_nothing(self):
        win = self.open_with(SHORT)
        win._list.selection_set(('0', '1'))
        win.update()
        self.wait(win, SHORT + 0.3)
        self.writer.set_new.assert_not_called()

    def test_never(self):
        win = self.open_with(cw.READ_NEVER)
        win._list.selection_set('0')
        self.wait(win, 0.3)
        self.writer.set_new.assert_not_called()
        self.assertIsNone(win._read_timer)

    def test_at_once(self):
        win = self.open_with(0.0)
        win._list.selection_set('0')
        win.update()
        self.pump(win, until=lambda: self.writer.set_new.called)
        self.writer.set_new.assert_called_once_with('2_MD2BBS', False)

    def test_without_write_facade_the_dot_stays(self):
        """ R65 S2 rest B2: the old way set the mail read on the BBS object itself; without a write facade (no
            client) nothing is set, the window never reaches the BBS """
        win = self.open_with(0.0)
        win._write_facade = None
        win._list.selection_set('0')
        win.update()
        self.wait(win, 0.2)
        self.bbs.set_in_msg_notNew.assert_not_called()
        self.assertEqual(_w.cell(win, '0', 'new'), cw.NEW_MARK)
        self.assertFalse(hasattr(win, '_get_bbs') or hasattr(win, '_mark_read'))

    def test_refused_keeps_the_dot(self):
        self.writer.set_new.return_value = (False, 'mail not found')
        win = self.open_with(0.0)
        win._list.selection_set('0')
        win.update()
        self.pump(win, until=lambda: self.writer.set_new.called)
        self.assertEqual(_w.cell(win, '0', 'new'), cw.NEW_MARK)

    def test_closing_cancels_the_timer(self):
        win = self.open_with(SHORT)
        win._list.selection_set('0')
        win.update()
        self.assertIsNotNone(win._read_timer)
        win.destroy_win()
        self.wait_root(SHORT + 0.2)
        self.writer.set_new.assert_not_called()

    def wait_root(self, seconds):
        end = time.time() + seconds
        while time.time() < end:
            self.root.update()
            time.sleep(0.01)


class TestReadDelaySetting(_Read):
    def test_default_and_offered_values(self):
        win = self.open()
        self.assertEqual(win.read_delay(), cw.READ_DELAY_DEF)
        self.assertEqual(cw.READ_DELAY_DEF, 1.5)
        self.assertIn(cw.READ_NEVER, cw.READ_DELAYS)
        self.assertIn(0.0, cw.READ_DELAYS)

    def test_choice_goes_to_the_gui_config_area(self):
        win = self.open()
        with mock.patch('gui.guiMain.ui_access.gui_cfg_set') as cfg_set:
            win._read_delay_var.set(win._read_names[cw.READ_NEVER])
            win._read_delay_chosen()
        owner, area, value = cfg_set.call_args[0]
        self.assertEqual((owner, area, value[cw.READ_DELAY_KEY]), (self.root_win, 'gui_main_parm', -1.0))

    def test_stored_value_read_back(self):
        with mock.patch.object(cw.POPT_CFG, 'load_guiPARM_main', return_value={cw.READ_DELAY_KEY: 3.0}):
            self.assertEqual(cw.read_delay_cfg(), 3.0)
        with mock.patch.object(cw.POPT_CFG, 'load_guiPARM_main', return_value={cw.READ_DELAY_KEY: 'x'}):
            self.assertEqual(cw.read_delay_cfg(), cw.READ_DELAY_DEF)
        with mock.patch.object(cw.POPT_CFG, 'load_guiPARM_main', return_value={}):
            self.assertEqual(cw.read_delay_cfg(), cw.READ_DELAY_DEF)

    def test_texts(self):
        tr = lambda k: {'mc_read_now': 'sofort', 'mc_read_never': 'nie', 'mc_dec_sep': ','}[k]  # noqa: E731
        self.assertEqual([cw.read_delay_text(d, tr) for d in cw.READ_DELAYS],
                         ['nie', 'sofort', '1 s', '1,5 s', '2 s', '3 s', '5 s'])

    def test_every_language_has_the_texts(self):
        from cfg.string_tab_msgcenter import STR_TABLE_MC
        for key in ('mc_read_after', 'mc_read_now', 'mc_read_never', 'mc_dec_sep', 'mc_tip_read_after'):
            self.assertEqual(len(STR_TABLE_MC[key]), 11, key)


if __name__ == '__main__':
    unittest.main()
