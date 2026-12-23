"""PRIO 86 message center: write actions -> calls of DEV-BBS' write facade (gui/msgcenter/write_model), Tk-free.
Calls MD<n>xxx only."""
import unittest
from unittest import mock

from gui.msgcenter import folder_model as fm
from gui.msgcenter import write_model as wm

IN = [{'mid': 2, 'bid': '2_MD2BBS', 'new': True, 'important': False},
      {'mid': 1, 'bid': '1_MD3BBS', 'new': False, 'important': True}]


class TestPlan(unittest.TestCase):
    def test_star_toggles_by_first_row(self):
        self.assertEqual(wm.write_plan(fm.A_STAR, 'pms_in', IN),
                         [('set_flag', ('2_MD2BBS', 'I', True)), ('set_flag', ('1_MD3BBS', 'I', True))])
        self.assertEqual(wm.write_plan(fm.A_STAR, 'important', IN[1:]), [('set_flag', ('1_MD3BBS', 'I', False))])

    def test_unread_and_archive(self):
        self.assertEqual(wm.write_plan(fm.A_UNREAD, 'pms_in', IN[1:]), [('set_new', ('1_MD3BBS', True))])
        self.assertEqual(wm.write_plan(fm.A_UNREAD, 'pms_in', IN[:1]), [('set_new', ('2_MD2BBS', False))])
        self.assertEqual(wm.write_plan(fm.A_ARCHIVE, 'rubric:TECHNIK', IN[:1]), [('set_flag', ('2_MD2BBS', 'A', True))])

    def test_delete_keys_per_folder(self):
        self.assertEqual(wm.write_plan(fm.A_DELETE, 'pms_in', IN), [('delete', ('pms_in', [2, 1]))])
        self.assertEqual(wm.write_plan(fm.A_DELETE, 'hold', [{'bid': '7_MD4BBS'}]),
                         [('delete', ('hold', ['7_MD4BBS']))])
        trash = [{'mid': 5, 'tag': 'IN'}, {'mid': 6, 'tag': 'OUT'}]
        self.assertEqual(wm.write_plan(fm.A_RESTORE, 'trash', trash), [('restore', ([(5, 'IN')],))])
        self.assertEqual(wm.write_plan(fm.A_RESTORE, 'trash', trash[1:]), [])     # sent ones have no way back
        many = [{'mid': i} for i in range(120)]
        plan = wm.write_plan(fm.A_DELETE, 'sent', many)
        self.assertEqual([len(args[1]) for _n, args in plan], [50, 50, 20])         # facade: 50 a call
        self.assertEqual(sum((args[1] for _n, args in plan), []), list(range(120)))

    def test_queue(self):
        rows = [{'bid': '9_MD1BBS', 'fwd_id': 9, 'partner': 'MD2BBS'}, {'bid': '8_MD1BBS', 'fwd_id': 8}]
        self.assertEqual(wm.write_plan(fm.A_DEQUEUE, 'partner:MD2BBS', rows), [('dequeue', ([9, 8],))])
        self.assertEqual(wm.write_plan(fm.A_SEND_NOW, 'partner:MD5BBS', rows[1:]), [('send_now', ('MD5BBS',))])
        self.assertEqual(wm.write_plan(fm.A_SEND_NOW, 'fwd_q', rows[:1]), [('send_now', ('MD2BBS',))])
        self.assertEqual(wm.write_plan(fm.A_RELEASE, 'hold', rows), [('release', (['9_MD1BBS', '8_MD1BBS'],))])

    def test_nothing_selected_nothing_done(self):
        for action in wm.METHOD:
            self.assertEqual(wm.write_plan(action, 'pms_in', []), [], action)
        self.assertEqual(wm.write_plan(fm.A_REPLY, 'pms_in', IN), [])           # compose, not a write
        self.assertEqual(wm.write_plan(fm.A_STAR, 'pms_in', [{'mid': 3}]), [])  # no BID: no flag

    def test_dangerous_ask_first(self):
        self.assertEqual(wm.ASK_FIRST, {fm.A_DELETE, fm.A_DEQUEUE})


class TestRun(unittest.TestCase):
    def test_can_and_run(self):
        writer = mock.Mock(spec=['set_flag'])
        writer.set_flag.side_effect = [(True, ''), (False, 'locked'), (False, 'other')]
        self.assertTrue(wm.can(writer, fm.A_STAR))
        self.assertFalse(wm.can(writer, fm.A_DELETE))
        self.assertFalse(wm.can(None, fm.A_STAR))
        plan = [('set_flag', ('1', 'I', True))] * 3
        self.assertEqual(wm.run_plan(writer, plan), (False, 'locked'))
        self.assertEqual(writer.set_flag.call_count, 3)              # one error does not stop the rest


if __name__ == '__main__':
    unittest.main()
