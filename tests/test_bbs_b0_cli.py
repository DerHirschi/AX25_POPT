""" B0 fixes in the BOX CLI: SR on PN (F6), SP/SB with blanks (B7), locator Enter (B0.16). """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest.mock import MagicMock

from bbs import bbs_submit as submit
from bbs.bbs_fnc import reply_subject
from cli_fake import make_cli


def _row(msg_id, typ, subject='Hallo'):
    """ pms_in_msg row as SELECT * returns it (16 columns). """
    return (msg_id, f'{msg_id}_MD2BBS', 'MD2XYZ', 'MD2BBS.#SAW.SAA.DEU.EU', 'MD1USR', 'MD1BBS',
            10, subject, b'', b'text', b'', '', '', 1, 'E', typ)


def _box():
    c, sent = make_cli('BOX')
    c._bbs = MagicMock()
    c._bbs.get_pms_cfg.return_value = {'local_theme': [], 'local_dist': []}
    c._user_db = MagicMock()
    c._user_db.get_PRmail.return_value = ''
    # SP/SB check through the BBS (webmail N1, bbs/bbs_submit.py): the real rules, not a mock
    c._bbs.check_address.side_effect = lambda typ, call, at='': submit.check_address(
        typ, call, at, 'MD1BBS', c._user_db, [], [])
    return c, sent


class TestSR(unittest.TestCase):

    def _sr(self, pn, bl):
        c, _ = _box()
        bbs = c._port_handler.get_bbs.return_value
        bbs.get_pn_msg_by_id.return_value = pn
        bbs.get_bl_msg_by_id.return_value = bl
        c._parameter = [b'7']
        c._cmd_box_sr()
        return c._out_msg

    def test_reply_to_pn(self):
        out = self._sr([_row(7, 'P')], [])
        self.assertEqual('P', out['message_type'])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])
        self.assertEqual('Re: Hallo', out['subject'])

    def test_reply_to_bulletin(self):
        out = self._sr([], [_row(7, 'B', 'Re: Hallo')])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('Re^2: Hallo', out['subject'])     # PRIO 174: counts up


class TestSendAddress(unittest.TestCase):

    def _send(self, cmd, params):
        c, _ = _box()
        c._parameter = [p.encode() for p in params]
        getattr(c, f'_cmd_box_{cmd}')()
        return c._out_msg

    def test_sp_with_blanks(self):
        out = self._send('sp', ['md2xyz', '@', 'MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual('MD2XYZ', out['receiver'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])

    def test_sp_without_blanks(self):
        out = self._send('sp', ['MD2XYZ@MD2BBS.#SAW.SAA.DEU.EU'])
        self.assertEqual('MD2BBS.#SAW.SAA.DEU.EU', out['recipient_bbs'])

    def test_sb_with_blanks(self):
        out = self._send('sb', ['TEST', '@', 'EU'])
        self.assertEqual(('TEST', 'EU'), (out['receiver'], out['recipient_bbs']))

    def test_sp_routes_by_user_db(self):
        # webmail N1: the prompt routes through bbs.check_address like before (PR mail address of the user DB)
        c, _ = _box()
        c._user_db.get_PRmail.side_effect = lambda call: {'MD4FAR': 'MD4FAR@MD5BBS.#ABC.DEU.EU'}.get(call, '')
        c._parameter = [b'MD4FAR']
        text = c._cmd_box_sp()
        self.assertEqual(('P', 'MD5BBS.#ABC.DEU.EU'), (c._out_msg['message_type'], c._out_msg['recipient_bbs']))
        self.assertEqual(c._getTabStr_CLI('box_cmd_sp_routing_to').format('MD5BBS.#ABC.DEU.EU', 'MD4FAR'), text)

    def test_sp_invalid_call_old_wording(self):
        c, _ = _box()
        c._parameter = [b'MD!X']
        self.assertEqual("\r # Error: Invalid Call > MD!X !\r\r", c._cmd_box_sp())

    def test_sp_without_address(self):
        c, _ = _box()
        c._parameter = []
        self.assertEqual(c._getTabStr_CLI('box_error_no_address'), c._cmd_box_sp())


class TestLocatorEnter(unittest.TestCase):

    def test_enter_keeps_locator(self):
        c, _ = _box()
        c._user_db_ent.LOC, c._user_db_ent.PRmail, c._user_db_ent.QTH = 'JO52AA', '', ''
        c._s9_state = 3
        c._raw_input = b'\r'
        c._s9()
        self.assertEqual('JO52AA', c._user_db_ent.LOC)

    def test_new_locator(self):
        c, _ = _box()
        c._user_db_ent.LOC, c._user_db_ent.PRmail, c._user_db_ent.QTH = 'JO52AA', '', ''
        c._s9_state = 3
        c._raw_input = b'jo62bb\r'
        c._s9()
        self.assertEqual('JO62BB', c._user_db_ent.LOC)


class TestReplySubject(unittest.TestCase):

    def test_no_stacking(self):
        self.assertEqual('Re: x', reply_subject('x'))
        self.assertEqual('Re^2: x', reply_subject('RE: x'))      # PRIO 174: counts up (BBS-218)
        self.assertEqual('Re: \xe4', reply_subject(b'\xe4'))


class TestRegistrationIsSelfEntry(unittest.TestCase):
    """ B-0419 UserDB model v2: name, QTH, locator and home BBS typed at the registration are self entries """
    def _reg(self, state, text):
        c, _ = _box()
        c._user_db_ent = MagicMock(Name='', QTH='', LOC='', PRmail='')
        c._user_db.get_entry.return_value = None          # home BBS not in the user DB (state 5)
        c._s9_state = state
        c._raw_input = text
        c._s9()
        return c

    def test_each_field_noted_as_u(self):
        for state, text in ((1, b'Max\r'), (2, b'Somewhere\r'), (3, b'jo40ab\r'), (5, b'MD9BBS.#AB.DEU.EU\r')):
            c = self._reg(state, text)
            c._user_db.note_local_edit.assert_called_with(c._to_call, 'U')

    def test_confirm_without_change_not_noted(self):
        c, _ = _box()
        c._user_db_ent = MagicMock(Name='Max', QTH='', LOC='', PRmail='')
        c._s9_state = 1
        c._raw_input = b'\r'
        c._s9()
        c._user_db.note_local_edit.assert_not_called()

    def test_old_userdb_without_method(self):
        c, _ = _box()
        del c._user_db.note_local_edit
        c._user_db_ent = MagicMock(Name='', QTH='', LOC='', PRmail='')
        c._s9_state, c._raw_input = 1, b'Max\r'
        c._s9()                                            # no error
        self.assertEqual(c._user_db_ent.Name, 'Max')


class TestGuestSeesNoPN(unittest.TestCase):
    """ U4 (privacy, DEV-Koordination): a Telnet guest without login only claims its call: no PN of it """
    def _box(self, guest, passed=False):
        c, _ = _box()
        c.is_unproven_guest = lambda: guest
        c._user_login_passed = passed
        c._port_handler = MagicMock()
        self.bbs = c._port_handler.get_bbs.return_value
        self.bbs.get_new_pn_count_by_call.return_value = 3
        return c

    def test_guest_queries_find_nothing(self):
        c = self._box(True)
        self.assertEqual(c._pn_call(), c.NO_PN_CALL)
        c._new_pn_count()
        c._cmd_box_km()
        c._cmd_box_mr()
        c._parameter = [b'7']
        c._cmd_box_r()
        self.bbs.get_new_pn_count_by_call.assert_not_called()      # a fake/DB that counts anything: still 0
        self.assertEqual(c._new_pn_count(), 0)
        calls = [m for m in self.bbs.mock_calls if 'pn' in m[0]]
        self.assertTrue(calls)
        for name, args, kw in calls:
            self.assertNotIn(c._to_call, tuple(args) + tuple(kw.values()), name)

    def test_user_and_proven_guest_see_their_pn(self):
        for guest, passed in ((False, False), (True, True)):
            c = self._box(guest, passed)
            self.assertEqual(c._pn_call(), c._to_call)
            c._cmd_box_km()
            self.bbs.del_old_pn_msg_by_call.assert_called_with(c._to_call)

    def test_guest_check_error_is_guest(self):
        c = self._box(False)
        c.is_unproven_guest = MagicMock(side_effect=RuntimeError('x'))
        self.assertEqual(c._pn_call(), c.NO_PN_CALL)


class TestPromptEndMarks(unittest.TestCase):
    """ DEV-Koordination 21.12.: at the prompt '/EX' in any case and Ctrl-Z end the text like FBB/OpenBCM;
        nothing typed is refused or lost """
    def _send(self, *chunks):
        c, _ = _box()
        got = []
        c._bbs.submit_prepared.side_effect = lambda m, **kw: got.append(dict(m)) or dict(
            ok=False, mid=0, text_key='bbs_err_store', args=())
        c._out_msg.update(dict(message_type='P', receiver='MD4FAR', subject='S'))
        c._send_msg_state = 1
        c._input = b''
        for chunk in chunks:
            c._raw_input = chunk
            c._s8()
        return c, got

    def test_ends(self):
        for chunks, msg in (((b'one\rtwo\r/EX\r',), b'one\rtwo\r'),
                            ((b'one\r', b'/ex\r'), b'one\r'),
                            ((b'one\r', b' /Ex \r'), b'one\r'),
                            ((b'one\r\n/eX\r\n',), b'one\r\n'),
                            ((b'one\rtw\x1a\r',), b'one\rtw'),
                            ((b'one\r\x1a\r',), b'one\r'),
                            ((b'one\rtwo\x1a',), b'one\rtwo'),
                            # B5 (DEV-Plan-Wizard): the frame border lies inside a line
                            ((b'one\r/EX', b'\r'), b'one\r'),
                            ((b'one\r/e', b'x\r'), b'one\r'),
                            ((b'one\rtw', b'o\r/EX\r'), b'one\rtwo\r'),
                            ((b'one\rtw', b'o\x1a'), b'one\rtwo')):
            _c, got = self._send(*chunks)
            self.assertEqual([m['msg'] for m in got], [msg], chunks)

    def test_abort_while_writing(self):
        # U3 (DEV-Koordination 22.12., like FBB): nothing sent or stored, back at the prompt
        for chunks in ((b'one\r/ABORT\r',), (b'one\r', b' /abort \r'), (b'one\r/ABO', b'RT\r/EX\r')):
            with self.subTest(chunks=chunks):
                with self.assertLogs('BBS', level='INFO') as logs:
                    c, got = self._send(*chunks)
                self.assertEqual(got, [])
                self.assertEqual((c._send_msg_state, c._input, c._out_msg.get('msg', b'')), (0, b'', b''))
                self.assertTrue(any('/ABORT' in line for line in logs.output))

    def test_abort_only_as_whole_line(self):
        for chunks, msg in (((b'one /ABORT\r/EX\r',), b'one /ABORT\r'),
                            ((b'/ABORTED\r/EX\r',), b'/ABORTED\r')):
            _c, got = self._send(*chunks)
            self.assertEqual([m['msg'] for m in got], [msg], chunks)

    def test_no_end_yet(self):
        c, got = self._send(b'one\r/EXIT\r', b'/EX')
        self.assertEqual((got, c._send_msg_state), ([], 1))
        # a line without its end is held back, not taken into the text yet (B5)
        self.assertEqual((c._out_msg['msg'], c._input), (b'one\r/EXIT\r', b'/EX'))


if __name__ == '__main__':
    unittest.main()
