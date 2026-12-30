import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""KOORDINATION>USERDB-142: the answers of ext.rx_own_fec (slow) and ext.rx_quality come after the User-DB window
closed - the frame "Learned link parameters" is gone then. The late done draws nothing: no TclError (bad window path
name), no log line. Counter check: the same answers while the frame lives still show the hint. Calls invented."""
import unittest

from tests import test_gui_userdb_peer_params as tp
from tests.log_assert import assert_no_logs
from tests.test_gui_userdb_peer_rx_p99 import rx_record

OFF = {'fx25tx': 0, 'il2ptx': -1}       # own transmit off: the hint would show
ON = {'fx25tx': 16, 'il2ptx': -1}       # own transmit on: no hint (the grid_remove way)


class TestLateAnswer(tp._Base):
    def frame(self):
        from gui.UserDB.guiUserDB_peer_params import GuiPeerParams
        self.pending = []
        rec = rx_record([50, 52, 54, 55], [1, 1, 1, 0], port=2)

        def read(_call, done):
            done(True, '', [rec])
            return 1

        def ask_live(_call, _port, done):
            self.pending.append(('live', done))
            return 2

        def ask_own(_port, done):
            self.pending.append(('own', done))
            return 3
        frame = GuiPeerParams(self.root, read, 1, ask_live=ask_live, ask_own=ask_own,
                              open_setting=lambda port, field: None)
        frame.pack()
        frame.show('MD2ABC')
        self.root.update_idletasks()
        self.assertEqual(['live', 'own'], [k for k, _d in self.pending])
        return frame

    def answer(self, own):
        for kind, done in self.pending:
            done(True, '', {'rx_il2p': {'n': 3}} if kind == 'live' else own)

    def test_answers_after_close_draw_nothing(self):
        for own in (OFF, ON):
            with self.subTest(own=own):
                frame = self.frame()
                frame.destroy()
                self.root.update()
                with assert_no_logs(self, level='WARNING'):
                    self.answer(own)
                    self.root.update()

    def test_parent_window_closed(self):
        import tkinter as tk
        top = tk.Toplevel(self.root)
        old_root, self.root = self.root, top
        try:
            frame = self.frame()
        finally:
            self.root = old_root
        top.destroy()
        self.root.update()
        with assert_no_logs(self, level='WARNING'):
            self.answer(OFF)
        self.assertFalse(frame._alive())

    def test_counter_check_alive_frame_shows_the_hint(self):
        frame = self.frame()
        self.answer(OFF)
        self.root.update_idletasks()
        self.assertEqual('grid', frame._hint_box.winfo_manager())
        self.assertIn('FX.25', frame._hint_var.get())
        frame.destroy()


if __name__ == '__main__':
    unittest.main()
