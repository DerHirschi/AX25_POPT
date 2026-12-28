""" PRIO 123 (R75): the planner shows an AutoMail as sender > receiver (type) subject, never 'port ?' """
import cli  # noqa: F401  (test convention: import cli first)
import unittest

from cfg.constant import TASK_TYP_MAIL
from cfg.default_config import getNew_AUTOMAIL_task
from schedule.popt_sched_tasker import PoPTSchedule_Tasker as T


def _mail(**mc):
    task = getNew_AUTOMAIL_task()
    task['msg_conf'].update(mc)
    return task


class AutoMailTitleTest(unittest.TestCase):
    def test_title_sender_receiver_subject(self):
        t = _mail(sender='MD1ABC', receiver='MD2XYZ', recipient_bbs='MD3BBS', message_type='B', subject='Wetter')
        title = T._task_name(t)
        self.assertEqual(title, f'{TASK_TYP_MAIL} MD1ABC>MD2XYZ@MD3BBS (B) Wetter')
        self.assertNotIn('port', title)
        self.assertEqual(T._task_target(TASK_TYP_MAIL, t), 'MD2XYZ@MD3BBS')

    def test_new_empty_task(self):
        title = T._task_name(getNew_AUTOMAIL_task())
        self.assertEqual(title, f'{TASK_TYP_MAIL} ->- (P)')
        self.assertNotIn('?', title)

    def test_old_config_forms(self):
        old = {'task_typ': TASK_TYP_MAIL, 'msg_conf': {'sender': b'MD1ABC', 'receiver': b'MD2XYZ',
                                                       'subject': b'Test\r\nZeile', 'message_type': 'P'}}
        self.assertEqual(T._task_name(old), f'{TASK_TYP_MAIL} MD1ABC>MD2XYZ (P) Test Zeile')
        for broken in ({'task_typ': TASK_TYP_MAIL}, {'task_typ': TASK_TYP_MAIL, 'msg_conf': None}):
            self.assertNotIn('?', T._task_name(broken))
            self.assertEqual(T._task_target(TASK_TYP_MAIL, broken), '-')

    def test_other_types_unchanged(self):
        self.assertEqual(T._task_name({'task_typ': 'BEACON', 'own_call': 'MD1ABC', 'dest_call': 'ID', 'port_id': 2}),
                         'BEACON MD1ABC>ID port 2')


if __name__ == '__main__':
    unittest.main()
