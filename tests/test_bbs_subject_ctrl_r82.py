"""
KOORDINATION>BBS-282 (GUI>KOORDINATION-579, SECURITY>BBS-10 MUSS-1): a control character in the title is refused at
the prompt like on the web - before, cliBOX._s8 took the title as typed and check_text made the ^Z a blank
('Ti tel' stored). Now:
- every way of a human into the BOX (AX.25, AXIP, L4, local, Telnet): the answer bbs_err_subject_ctrl
  in the user's language, the title prompt again; nothing stored; a new title goes on, /ABORT ends the mail;
- every character the web refuses (0x00-0x1F, 0x7F), not only ^Z; a title in Latin-1 / UTF-8 stays as typed;
- end to end over a real AX.25 link (node_e2e_sim, the real BBS.submit_prepared): ^Z in the title, then a good one;
- check_text (the last gate for every way) refuses it without normalize too.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import unittest

from bbs import bbs_submit as submit
from fnc.str_fnc import get_strTab
from test_bbs_conn_matrix import _Base



def title_prompt(lang) -> str:
    """ the title line of the prompt in that language (without the receiver) """
    return get_strTab('box_cmd_sp_local', lang).rstrip('\r').split('\r')[-1].split('{}')[0]


class Prompt(_Base):
    def start(self, way='L2', lang=None):
        c, conn, bbs, _out = self.welcome(way)
        if lang is not None:
            c._session_lang = lang
        c._parameter = [b'MD2XYZ']
        c._cmd_box_sp()
        self.assertEqual(c.state_index, 8)
        return c, conn, bbs

    def test_ctrl_z_every_way(self):
        # a Telnet guest may write only to the sysop (guest_sp_sysop); its title goes the same way (_s8 state 0)
        for way in ('L2', 'L2_P2', 'L2_DIGI', 'AXIP', 'L4', 'LOCAL', 'TELNET'):
            with self.subTest(way=way):
                c, conn, bbs = self.start(way)
                out = self.feed(c, conn, 'Ti\x1atel\r')
                self.assertIn(get_strTab('bbs_err_subject_ctrl', c.cli_lang), out)
                self.assertIn(title_prompt(c.cli_lang), out)
                self.assertEqual((c.state_index, c._send_msg_state), (8, 0))
                self.assertEqual(bbs.stored, [])
                self.feed(c, conn, 'Titel\r')
                self.feed(c, conn, 'Zeile 1\r/EX\r')
                self.assertEqual([m['subject'] for m in bbs.stored], ['Titel'])
                self.assertNotIn(b'Zeile', bbs.stored[0]['subject'].encode('latin-1'))

    def test_every_control_character(self):
        for code in list(range(32)) + [0x7F]:
            if code in (0x0D, 0x0A):
                continue                                # the line end of the title line
            with self.subTest(code=code):
                c, conn, bbs = self.start()
                out = self.feed(c, conn, b'Ti' + bytes([code]) + b'tel\r')
                self.assertIn(get_strTab('bbs_err_subject_ctrl', c.cli_lang), out)
                self.assertEqual(c._send_msg_state, 0)

    def test_in_the_users_language(self):
        for lang in (0, 1, 8):
            with self.subTest(lang=lang):
                c, conn, _bbs = self.start(lang=lang)
                out = self.feed(c, conn, 'Ti\x1btel\r')
                self.assertIn(get_strTab('bbs_err_subject_ctrl', lang), out)
                self.assertIn(title_prompt(lang), out)

    def test_abort_at_the_title(self):
        c, conn, bbs = self.start()
        self.feed(c, conn, 'Ti\x1atel\r')
        self.feed(c, conn, '/abort\r')
        self.assertEqual(c.state_index, 1)
        self.assertEqual(bbs.stored, [])

    def test_counter_plain_titles_pass(self):
        """ Latin-1 / UTF-8 letters and a CRLF line end are no control characters """
        for title in ('Grüße aus Köln'.encode('latin-1'), 'Grüße'.encode('utf-8'), b'Titel'):
            for end in (b'\r', b'\r\n', b'\n'):
                with self.subTest(title=title, end=end):
                    c, conn, bbs = self.start()
                    out = self.feed(c, conn, title + end)
                    self.assertNotIn(get_strTab('bbs_err_subject_ctrl', c.cli_lang), out)
                    self.assertEqual(c._send_msg_state, 1)

    def test_no_title_in_the_log(self):
        c, conn, _bbs = self.start()
        with self.assertLogs('BBS', 'WARNING') as logs:
            self.feed(c, conn, 'Geheim\x1aTitel\r')
        self.assertNotIn('Geheim', '\n'.join(logs.output))


class LastGate(unittest.TestCase):
    def test_check_text_refuses_without_normalize(self):
        self.assertEqual(submit.check_text('Ti\x1atel', b'x')[2], 'bbs_err_subject_ctrl')
        self.assertEqual(submit.check_text(b'Ti\ttel', b'x')[2], 'bbs_err_subject_ctrl')
        self.assertEqual(submit.check_text('Titel', b'x\r')[:3], ('Titel', b'x\r', ''))

    def test_has_ctrl(self):
        self.assertTrue(submit.subject_has_ctrl(b'a\x7fb'))
        self.assertFalse(submit.subject_has_ctrl('Grüße'))
        self.assertFalse(submit.subject_has_ctrl('Grüße'.encode('utf-8')))


class EndToEnd(unittest.TestCase):
    """ over a real AX.25 link to the BOX of a PoPT station (tests/node_e2e_sim, as GUI-307's test) """
    def setUp(self):
        try:
            from test_gui_ctrl_z_bbs_e2e_gui307 import TestEndToEnd
        except ImportError as ex:
            raise unittest.SkipTest(f'e2e harness: {ex}')
        self.e2e = TestEndToEnd('test_ctrl_z_in_the_title')
        self.e2e.setUp()

    def test_ctrl_z_title_refused_then_a_good_one(self):
        new_msg, text = self.e2e.session([b'Ti\x1atel\r', b'Titel\r', b'Zeile 1\r', b'\x1a\r'])
        self.assertIn(get_strTab('bbs_err_subject_ctrl', 1).encode('latin-1'), text)
        self.assertEqual(new_msg.call_count, 1, text[-400:])
        self.assertEqual(new_msg.call_args[0][0]['subject'], 'Titel')


if __name__ == '__main__':
    unittest.main()
