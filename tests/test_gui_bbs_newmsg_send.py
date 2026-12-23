""" New BBS mail: send must not fail silently (Cleanup hunt r42, CLEANUP>BBS-12 via DEV-BBS). No Tk window. """
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import guiBBS_newMSG as nm

W = nm.BBS_newMSG if hasattr(nm, 'BBS_newMSG') else None


def win(save=True, send=True, cc=True, cc_add=''):
    closed = []
    w = NS(_save_msg=lambda: save, _send_msg=lambda: send, _send_msg_cc=lambda: cc, _close=lambda: closed.append(1),
           _msg_data={'cc_add': cc_add}, _getTabStr=lambda k: k)
    return w, closed


@unittest.skipIf(W is None, 'window class renamed')
class TestSendButton(unittest.TestCase):
    def press(self, w):
        with mock.patch.object(nm.messagebox, 'showerror') as err, \
                mock.patch.object(nm.messagebox, 'showwarning') as warn:
            W._btn_send_msg(w)
        return err.call_count, warn.call_count

    def test_ok_closes(self):
        w, closed = win()
        self.assertEqual(self.press(w), (0, 0))
        self.assertEqual(closed, [1])

    def test_save_failed_is_shown_window_stays(self):
        w, closed = win(save=False)
        self.assertEqual(self.press(w), (1, 0))
        self.assertEqual(closed, [])

    def test_send_failed_is_shown_window_stays(self):
        w, closed = win(send=False)
        self.assertEqual(self.press(w), (1, 0))
        self.assertEqual(closed, [])

    def test_address_warning_only_once(self):
        w, closed = win(send=None)
        self.assertEqual(self.press(w), (0, 0))
        self.assertEqual(closed, [])

    def test_cc_failed_is_shown(self):
        w, closed = win(cc=False, cc_add='MD1ABC')
        self.assertEqual(self.press(w), (0, 1))
        self.assertEqual(closed, [1])


@unittest.skipIf(W is None, 'window class renamed')
class TestDraftReused(unittest.TestCase):
    def test_second_save_updates_the_same_draft(self):
        calls = []
        bbs = NS(get_pms_cfg=lambda: {'regio': 'EU', 'user': 'MD1BBS'},
                 new_msg=lambda d: calls.append(('new', dict(d))) or 'M1',
                 update_msg=lambda d: calls.append(('update', d.get('mid'))) or True)
        var = lambda v: NS(get=lambda: v)          # noqa: E731
        w = NS(_from_call_var=var('MD1USR'), _to_call_var=var('ALL@EU'), _msg_typ_var=var('B'),
               _subject_var=var('Test'), _to_cc_call_var=var(''), _var_encoding=var('UTF-8'),
               _text=NS(get=lambda a, b: 'Hallo\n'), _bbs_obj=bbs, _reply_msg={})
        self.assertTrue(W._save_msg(w))
        self.assertTrue(W._save_msg(w))
        self.assertEqual([c[0] for c in calls], ['new', 'update'])
        self.assertEqual(calls[1][1], 'M1')


if __name__ == '__main__':
    unittest.main()
