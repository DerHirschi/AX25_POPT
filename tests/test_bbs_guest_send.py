""" DEV-Koordination 22.12. (MUSS, DEV-Security, like FBB): a Telnet guest without login creates no mail.
    S, SP, SB and SR are refused with 'login first'; the store step checks again. Only exception, off by
    default (pms_cfg 'guest_sp_sysop'): SP to the sysop of this BBS, local only, subject '[unverified] ...'. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock
from unittest.mock import MagicMock

from bbs import bbs_submit as submit
from cli_fake import make_cli

REFUSED = 'guests cannot send'
PR = {'MD7SYP': 'MD7SYP@MD1BBS.#TST.DEU.EU', 'MD7FAR': 'MD7FAR@MD5BBS.#ABC.DEU.EU'}


def _user_db():
    db = MagicMock()
    db.get_PRmail.side_effect = lambda call: PR.get(call, '')
    return db


def _box(guest=True, passed=False, exception=False, sysop='MD7SYP'):
    c, sent = make_cli('BOX', call='MD2GST', allowed=['SP', 'SB', 'SR', 'LL'])
    bbs = c._port_handler.get_bbs.return_value
    c._bbs = bbs
    cfg = {'user': 'MD1BBS', 'regio': 'TEST', 'sysop': sysop, 'guest_sp_sysop': exception}
    bbs.get_pms_cfg.return_value = cfg
    c._bbs_call = 'MD1BBS'
    c._bbs_address = 'MD1BBS.#TST.DEU.EU'
    bbs.check_address.side_effect = lambda typ, call, at: submit.check_address(
        typ, call, at, own_call='MD1BBS', user_db=_user_db())
    bbs.submit_prepared.return_value = dict(ok=True, mid=5, bid='A00001MD1BBS', fwd_bbs=[], queued=False,
                                            text_key='', args=(), size=4)
    row = (7, '7_MD3XYZ', 'MD3XYZ', 'MD3BBS', 'ALL', 'EU', 10, b'Hi', b'', b'x', '', '2026-12-22 10:00:00',
           '2026-12-22 10:00:01', 0, 'F', 'B')
    bbs.get_pn_msg_by_id.return_value = []
    bbs.get_bl_msg_by_id.return_value = [row]
    c._to_call = 'MD2GST'
    c.is_unproven_guest = MagicMock(return_value=guest)
    c._user_login_passed = passed
    return c, bbs, sent


def _cmd(c, handler, words):
    c._parameter = [w.encode() for w in words.split()]
    return getattr(c, handler)()


def _write(c, subject=b'Subject\r', text=b'text\r/EX\r'):
    for chunk in (subject, text):
        c._raw_input = chunk
        c._s8()


class TestGuestRefused(unittest.TestCase):

    def test_every_send_command(self):
        for handler, words in (('_cmd_box_sp', 'MD4ABC'), ('_cmd_box_sp', 'MD7SYP'), ('_cmd_box_sp', 'MD!X'),
                               ('_cmd_box_sb', 'ALL@EU'), ('_cmd_box_sr', '7'),
                               ('_cmd_box_s', 'MD4ABC'), ('_cmd_box_s', 'ALL@EU')):
            with self.subTest(cmd=handler, words=words):
                c, bbs, _ = _box()
                with self.assertLogs('BBS', level='INFO'):
                    out = _cmd(c, handler, words)
                self.assertIn(REFUSED, out)
                self.assertFalse(c._out_msg.get('receiver'))
                _write(c)
                bbs.submit_prepared.assert_not_called()

    def test_guest_check_error_is_guest(self):
        c, bbs, _ = _box()
        c.is_unproven_guest = MagicMock(side_effect=RuntimeError('x'))
        self.assertIn(REFUSED, _cmd(c, '_cmd_box_sb', 'ALL@EU'))

    def test_store_step_checks_again(self):
        # a mail prepared some other way (e.g. a later code path) is never stored for a guest
        c, bbs, sent = _box()
        c._out_msg.update(dict(message_type='B', sender='MD2GST', receiver='ALL', recipient_bbs='EU'))
        c.change_cli_state(8)
        c._send_msg_state = 0
        _write(c)
        bbs.submit_prepared.assert_not_called()
        self.assertIn(REFUSED, b''.join(sent).decode())


class TestGuestException(unittest.TestCase):

    def test_off_by_default(self):
        c, bbs, _ = _box(exception=False)
        self.assertIn(REFUSED, _cmd(c, '_cmd_box_sp', 'MD7SYP'))

    def test_sp_to_sysop_local_marked(self):
        for to in ('MD7SYP', 'md7syp', 'MD1BBS', 'MD7SYP@MD1BBS'):
            with self.subTest(to=to):
                c, bbs, _ = _box(exception=True)
                self.assertNotIn(REFUSED, _cmd(c, '_cmd_box_sp', to))
                _write(c)
                (msg,), _kw = bbs.submit_prepared.call_args
                self.assertTrue(msg['subject'].startswith('[unverified] Subject'))
                self.assertIn(msg['recipient_bbs'].split('.')[0], ('', 'MD1BBS'))
                self.assertNotIn('guest_unverified', msg)

    def test_only_sysop_only_local(self):
        for to, sysop in (('MD4ABC', 'MD7SYP'), ('MD7SYP@MD5BBS.#ABC.DEU.EU', 'MD7SYP'),   # typed @ wins: forward
                          ('MD7FAR', 'MD7FAR')):         # a sysop whose learned home BBS would forward it
            with self.subTest(to=to):
                c, bbs, _ = _box(exception=True, sysop=sysop)
                self.assertIn(REFUSED, _cmd(c, '_cmd_box_sp', to))
        for handler, words in (('_cmd_box_sb', 'ALL@EU'), ('_cmd_box_sr', '7')):
            c, bbs, _ = _box(exception=True)
            self.assertIn(REFUSED, _cmd(c, handler, words))

    def test_switched_off_while_writing(self):
        c, bbs, _ = _box(exception=True)
        _cmd(c, '_cmd_box_sp', 'MD7SYP')
        bbs.get_pms_cfg.return_value['guest_sp_sysop'] = False
        _write(c)
        bbs.submit_prepared.assert_not_called()


class TestUsersUnchanged(unittest.TestCase):

    def test_user_and_proven_guest_send(self):
        for guest, passed in ((False, False), (True, True)):
            for handler, words in (('_cmd_box_sp', 'MD4ABC'), ('_cmd_box_sb', 'ALL@EU'), ('_cmd_box_sr', '7')):
                with self.subTest(guest=guest, passed=passed, cmd=handler):
                    c, bbs, _ = _box(guest=guest, passed=passed)
                    self.assertNotIn(REFUSED, _cmd(c, handler, words))
                    self.assertTrue(c._out_msg.get('receiver'))
                    _write(c)
                    (msg,), _kw = bbs.submit_prepared.call_args
                    self.assertFalse(msg['subject'].startswith('[unverified]'))
                    self.assertNotIn('guest_unverified', msg)


class TestCallFromANodeLine(unittest.TestCase):
    """ R66 BBS hunt (live ways over a node): a call a node's line gave (conn.call_unproven: alias, 'reconnected
        to', RECHTE-96 any line; over a local link the origin's state) is only claimed in the BOX too, as in
        cliMain.call_unproven: no mail under it, no PN of it - until a BBS password login proves it. """

    def box(self, passed=False):
        c, bbs, sent = _box(guest=False, passed=passed)
        c._connection.call_unproven = True
        return c, bbs, sent

    def test_refused_and_no_pn(self):
        for handler, words in (('_cmd_box_sp', 'MD4ABC'), ('_cmd_box_sb', 'ALL@EU'), ('_cmd_box_sr', '7')):
            with self.subTest(cmd=handler):
                c, bbs, _ = self.box()
                with self.assertLogs('BBS', level='INFO'):
                    self.assertIn(REFUSED, _cmd(c, handler, words))
                _write(c)
                bbs.submit_prepared.assert_not_called()
        c, bbs, _ = self.box()
        self.assertEqual(c._pn_call(), c.NO_PN_CALL)
        self.assertEqual(c._pn_count(bbs), 0)
        bbs.get_new_pn_count_by_call.assert_not_called()

    def test_password_login_proves_it(self):
        c, bbs, _ = self.box(passed=True)
        self.assertNotIn(REFUSED, _cmd(c, '_cmd_box_sp', 'MD4ABC'))
        self.assertEqual(c._pn_call(), 'MD2GST')

    def test_proven_connection_unchanged(self):
        c, bbs, _ = _box(guest=False)
        c._connection.call_unproven = False
        self.assertNotIn(REFUSED, _cmd(c, '_cmd_box_sp', 'MD4ABC'))

    def test_check_error_is_unproven(self):
        c, bbs, _ = _box(guest=False)
        c.conn_call_unproven = mock.Mock(side_effect=RuntimeError('x'))
        self.assertTrue(c._call_unproven())


class TestTypedBBSWins(unittest.TestCase):
    """ TESTBBS>BBS-28 at the prompt: SP CALL@BBS keeps the typed BBS, the text names the way """

    def test_sp_prompt(self):
        for to, bbs, text in (('MD7FAR@MD9BBS.#AB.DEU.EU', 'MD9BBS.#AB.DEU.EU', '# Routing: MD9BBS.#AB.DEU.EU'),
                              ('MD7FAR', 'MD5BBS.#ABC.DEU.EU', '# Routing: MD5BBS.#ABC.DEU.EU'),
                              ('MD7FAR@MD1BBS.#TST.DEU.EU', 'MD1BBS.#TST.DEU.EU', '# Local message.')):
            with self.subTest(to=to):
                c, bbs_obj, _ = _box(guest=False)
                out = _cmd(c, '_cmd_box_sp', to)
                self.assertIn(text, out)
                self.assertEqual(c._out_msg['recipient_bbs'], bbs)
                _write(c)
                (msg,), _kw = bbs_obj.submit_prepared.call_args
                self.assertEqual((msg['receiver'], msg['recipient_bbs']), ('MD7FAR', bbs))



class TestOneFrame(unittest.TestCase):
    """ TESTBBS>BBS-32: subject, text and /EX in one frame are stored and confirmed at once """

    def test_subject_text_end_in_one_frame(self):
        for chunks in ([b'Subj\rtext\r/EX\r'], [b'Subj\rtext\r', b'/EX\r'], [b'Subj\r', b'text\r/EX\r'],
                       [b'Subj\rtext\r\x1a\r']):
            with self.subTest(chunks=chunks):
                c, bbs_obj, sent = _box(guest=False)
                bbs_obj.submit_prepared.return_value = dict(ok=True, mid=5, bid='A0000KMD1BBS', fwd_bbs=['MD3BBS'],
                                                            queued=True, text_key='', args=(), size=5)
                _cmd(c, '_cmd_box_sp', 'MD7FAR@MD9BBS.#AB.DEU.EU')
                n = len(sent)
                for chunk in chunks:
                    c._raw_input = chunk
                    c._s8()
                (msg,), _kw = bbs_obj.submit_prepared.call_args
                self.assertEqual((msg['subject'], msg['msg']), ('Subj', b'text\r'))
                out = b''.join(sent[n:])
                self.assertIn(b'MD7FAR @ MD9BBS.#AB.DEU.EU', out)
                self.assertIn(b'A0000KMD1BBS', out)

    def test_subject_alone_waits_for_text(self):
        c, bbs_obj, _sent = _box(guest=False)
        _cmd(c, '_cmd_box_sp', 'MD7FAR@MD9BBS.#AB.DEU.EU')
        c._raw_input = b'Subj\r'
        c._s8()
        bbs_obj.submit_prepared.assert_not_called()
        self.assertEqual(c._send_msg_state, 1)


if __name__ == '__main__':
    unittest.main()
