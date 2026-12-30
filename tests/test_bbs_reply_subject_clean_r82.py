"""
KOORDINATION>BBS-289 (SECURITY>BBS-147 KANN): since e567a17f0 a new subject with a control character is refused on
every way. A subject made from a received one - the reply at the prompt (SR / REPLY: straight to the text, no
title asked) and in the message center (reply, forward) - turns such a character into a blank first, so the
answer to a mail with a ^Z in its title still goes. Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_submit as submit
from bbs import bbs_subject as bs
from bbs.bbs_main import BBS
from gui.msgcenter import compose_model as cm
from test_bbs_b0_cli import _box, _row


class Clean(unittest.TestCase):
    def test_reply_and_forward_subjects(self):
        for old in ('Ti\x1atel', b'Ti\x1atel', 'Re: Ti\x1btel', 'Ti\ttel\x7f'):
            with self.subTest(old=old):
                for new in (bs.reply_subject(old), cm.reply_subject(old), cm.forward_subject(old)):
                    self.assertFalse(submit.subject_has_ctrl(new), repr(new))
                    self.assertEqual(submit.check_text(new, b'x')[2], '', repr(new))
        self.assertEqual(bs.reply_subject('Ti\x1atel'), 'Re: Ti tel')
        self.assertEqual(cm.forward_subject('Re: A\x1aB'), 'Fwd: A B')

    def test_counter_plain_subjects_unchanged(self):
        self.assertEqual(bs.reply_subject(b'Re: \xe4'), 'Re^2: \xe4')
        self.assertEqual(bs.clean_subject('Grüße'), 'Grüße')


class PromptReply(unittest.TestCase):
    """ SR at the prompt to a stored mail with ^Z in its title: the text is typed, the answer is stored """
    def test_sr_to_a_title_with_ctrl_z(self):
        c, _sent = _box()
        bbs = c._port_handler.get_bbs.return_value
        row = list(_row(7, 'P'))
        row[7] = 'Ti\x1atel'
        bbs.get_pn_msg_by_id.return_value = [tuple(row)]
        bbs.get_bl_msg_by_id.return_value = []
        real = BBS.__new__(BBS)
        real._logTag = 'T: '
        real.new_msg = mock.Mock(return_value=42)
        real.add_cli_msg_to_fwd_by_id = mock.Mock(return_value=('42_MD1BBS', []))
        c._bbs.submit_prepared.side_effect = lambda m, **kw: BBS.submit_prepared(real, m, **kw)
        c._parameter = [b'7']
        c._cmd_box_sr()
        self.assertEqual(c._out_msg['subject'], 'Re: Ti tel')
        c._input, c._raw_input = b'', b'Antwort\r/EX\r'
        with mock.patch('bbs.bbs_footer_out.config', return_value={'on': False}):
            c._s8()
        self.assertEqual(real.new_msg.call_count, 1)
        self.assertEqual(real.new_msg.call_args[0][0]['subject'], 'Re: Ti tel')


if __name__ == '__main__':
    unittest.main()
