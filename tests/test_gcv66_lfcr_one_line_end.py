"""
GCV-66 (KOORDINATION>CORE-290, doc/protokolle/zeilenende.md 4.1): LF CR is ONE line end, as CR LF. The places that
counted it as two (replace CR LF / LF -> CR, regexes '\\r\\n|\\r|\\n') now use fnc/line_end (or the same regex with
'\\n\\r'). Each test: an input with LF CR gives the same lines as with CR LF (the counter-check form, unchanged).
Places where an extra empty line had no effect (the empty lines are dropped there: converse lines, chat lines of a
file transfer, fwd_connect's answer lines, AutoConnTask's script watch, FWDNEG) are changed alike, without a test
that could be red before.
"""
import unittest

import cli  # noqa: F401  (import order)

R1 = b'R:261231/1010Z @:MD3BBS.#NI.DEU.EU #:12 $:A01MD3BBS'
R2 = b'R:261231/1000Z @:MD2BBS.#HH.DEU.EU #:7 $:A01MD2BBS'
FORMS = (b'\r\n', b'\n\r')          # counter-check, target


def each(test, fn, make):
    """ fn(make(eol)) is the same for CR LF and LF CR; returns the result of the CR LF form """
    got = [fn(make(eol)) for eol in FORMS]
    test.assertEqual(got[1], got[0], 'LF CR differs from CR LF')
    return got[0]


class TestBbs(unittest.TestCase):

    def test_submit_lines(self):
        from bbs.bbs_submit import _lines
        self.assertEqual(each(self, _lines, lambda e: b'a' + e + b'b'), [b'a', b'b'])

    def test_crlf_lines_of_fa_content(self):
        from bbs.bbs_fnc import crlf_lines
        self.assertEqual(each(self, crlf_lines, lambda e: b'a' + e + b'b' + e), b'a\r\nb\r\n')

    def test_origin_bbs(self):
        from bbs.bbs_mail_import import origin_bbs
        self.assertEqual(each(self, origin_bbs, lambda e: R1 + e + R2 + e + b'Hallo' + e), 'MD2BBS.#HH.DEU.EU')

    def test_r_block(self):
        from bbs.bbs_mail_import import r_block
        moved = each(self, lambda t: r_block(t)[0], lambda e: R1 + e + R2 + e + e + b'Hallo' + e)
        self.assertEqual(len(moved), 2)

    def test_hold_view_text(self):
        from bbs.bbs_hold_cli import format_view
        texts = dict(view_head='{reason}{since}', view_addr='{frm}{to}{bid}{size}', view_subj='{subject}',
                     view_foot='{nr}')
        mail = dict(frm='MD1AAA', to='MD2BBB', bid='X1', size=3, subject='s', rx_ts=0)
        out = each(self, lambda b: format_view(1, dict(mail, body=b), texts), lambda e: b'a' + e + b'b')
        self.assertIn('\ra\rb\r', out)

    def test_hk_archive_body(self):
        from bbs.bbs_hk_archive import _body
        out = each(self, lambda t: _body(b'', t), lambda e: b'a' + e + b'b' + e)
        self.assertEqual(out.count(b'a'), 1)
        self.assertNotIn(b'a\r\r', out.replace(b'\r\n', b'\r'))

    def test_fwd_end_of_mail_takes_the_whole_line_end(self):
        from bbs.bbs_fwd_connection import _EOM_RE, _EOL_RE
        end = each(self, lambda t: _EOM_RE.search(t).end(), lambda e: b'text' + e + b'/EX' + e + b'NEXT')
        self.assertEqual(end, len(b'text') + 2 + 3 + 2)
        self.assertEqual(each(self, lambda t: _EOL_RE.search(t).end(), lambda e: b'F> ' + e + b'x'), 5)

    def test_balance_stamps(self):
        """ no effect before either (split_fwd_message skips blank lines between R: lines) """
        from bbs.bbs_main import BBS
        got = each(self, lambda t: BBS._balance_msg(None, dict(text_msg=t))['path'],
                   lambda e: b'subject' + e + R1 + e + R2 + e + e + b'text' + e)
        self.assertEqual(len(got), 2)


class TestOthers(unittest.TestCase):

    def test_split_cmd_line(self):
        from cli.cli_main.cliMain import split_cmd_line
        self.assertEqual(each(self, split_cmd_line, lambda e: b'MH' + e + b'TI'), (b'MH', b'TI'))

    def test_split_frame_lines_rest(self):
        from cli.cli_main.cliMain import split_frame_lines
        # the rest after the first line starts with the next command, not with the half line end
        self.assertEqual(split_frame_lines(b'MH\n\rTI\n\r')[0], (b'MH\n\r', b'TI\n\r'))
        self.assertEqual(split_frame_lines(b'MH\r\nTI\r\n')[0], (b'MH\r\n', b'TI\r\n'))

    def test_telnet_output(self):
        from ax25.ax25_ports.telnet.telnet_proto import encode_output
        self.assertEqual(each(self, encode_output, lambda e: b'a' + e + b'b'), b'a\r\nb')

    def test_route_model_header_lines(self):
        from gui.msgcenter.route_model import header_lines
        self.assertEqual(each(self, header_lines, lambda e: R1 + e + R2), [R1, R2])

    def test_conv_lines_unchanged(self):
        """ no effect before either (empty lines dropped): the converse line assembler """
        from cli.cli_frontends.cliConvLink import LineAssembler
        self.assertEqual(each(self, lambda d: LineAssembler().feed(d), lambda e: b'a' + e + b'b' + e), [b'a', b'b'])


if __name__ == '__main__':
    unittest.main()
