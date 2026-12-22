"""
TESTBBS #8: a long PN in binary forward (FA) came to OpenBCM mangled, FBB stored it right. The compressed content
had CR LF in the header but a bare CR after every text line (as typed in the box). OpenBCM reads the unpacked
mail with fgets, a line ends only at LF: one long line, read in fixed pieces, only the rest after the last CR of
each piece stored. Now every line of the binary content ends with CR LF, like FBB keeps its messages.
Calls invented (MD<n>xxx).
"""
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
from bbs.bbs_fnc import crlf_lines, encode_fa_header
from fnc.lzhuf import LZHUF_Comp

LINES = [f'Zeile {i:02d} Langtext nur Testnetz. abcdefghijabcdefghijabcdefghij'.encode() for i in range(1, 61)]


def bcm_like_store(content: bytes, maxlen: int = 80) -> list:
    """ OpenBCM's way through an unpacked mail (inout.cpp inputline_file): fgets(maxlen), LF ends a line;
        a piece without LF holding CRs keeps only the rest after the last CR (terminal semantics). """
    out, i = [], 0
    while i < len(content):
        j = content.find(b'\n', i, i + maxlen - 1)
        end = j + 1 if j >= 0 else min(len(content), i + maxlen - 1)
        piece = content[i:end].rstrip(b'\n').rstrip(b'\r')
        out.append(piece.rsplit(b'\r', 1)[-1])
        i = end
    return out


class TestCrlf(unittest.TestCase):

    def test_line_ends(self):
        self.assertEqual(crlf_lines(b'a\rb\r\nc\nd'), b'a\r\nb\r\nc\r\nd')
        self.assertEqual(crlf_lines(b'a\r\n\r\nb\r'), b'a\r\n\r\nb\r\n')         # blank line kept, nothing doubled
        self.assertEqual(crlf_lines(b''), b'')
        self.assertEqual(crlf_lines(crlf_lines(b'x\ry\n')), b'x\r\ny\r\n')       # idempotent

    def test_bcm_reader_gets_every_line(self):
        body = b'\r'.join(LINES) + b'\r'
        self.assertLess(len([x for x in bcm_like_store(body) if x in LINES]), 10)  # the old content: mangled
        self.assertEqual([x for x in bcm_like_store(crlf_lines(body)) if x], LINES)


class TestSendPath(unittest.TestCase):

    def _build(self):
        from bbs.bbs_main import BBS
        bbs = BBS.__new__(BBS)
        bbs._logTag = 'T '
        bbs._pms_cfg = {'bin_mode': True}
        bbs._fwd_cfg = {'MD2BBS': {'dest_call': 'MD2BBS'}}
        bbs._fwd_BBS_q = {'MD2BBS': {'bbs_fwd_q': {}}}
        task = ('F1', '7_MD4BBS', '7', 'MD8TES', 'MD4BBS', 'MD4BBS', 'MD3USR', 'MD2BBS', 'MD2BBS', 'MD2BBS',
                '4400', 'Lang', 'P', 'F', '0', '')
        bbs._db = mock.MagicMock()
        bbs._db.pms_get_active_fwd_q.return_value = [task]
        header = b'Lang\r\nR:261222/0240Z @:MD4BBS.#TST.DEU.EU #:27 $:7_MD4BBS\r\n\r\nFrom: MD8TES\r\nTo  : MD3USR\r\n'
        bbs._db.bbs_get_outMsg_by_BID.return_value = [('7_MD4BBS', 'Lang', header, b'\r'.join(LINES) + b'\r')]
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        bbs._build_new_fwd_Q_task()
        return bbs._fwd_BBS_q['MD2BBS']['bbs_fwd_q']['7_MD4BBS']

    def test_binary_content_crlf_and_complete_at_bcm(self):
        q = self._build()
        fa = bytes(q['comp_msg'])
        i, data = 2 + fa[1], b''
        while fa[i] == 2:
            n = fa[i + 1] or 256
            data += fa[i + 2:i + 2 + n]
            i += 2 + n
        size = int.from_bytes(data[:4], 'little')
        content = bytes(LZHUF_Comp().decode(data))[:size]
        self.assertNotIn(b'\r\r', content.replace(b'\r\n', b''))
        self.assertEqual(content.count(b'\r'), content.count(b'\r\n'))          # no bare CR
        self.assertEqual(content.count(b'\n'), content.count(b'\r\n'))          # no bare LF
        stored = bcm_like_store(content)
        self.assertEqual([x for x in stored if x in LINES], LINES)               # all 60 lines at OpenBCM


if __name__ == '__main__':
    unittest.main()
