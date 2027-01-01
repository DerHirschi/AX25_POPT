""" GCV-68 (KOORDINATION, BBS-311): a mail received over the forward was stored with LF (db_main.bbs_insert_msg_fm_fwd
turned CR LF into LF). Now with CR (fnc.line_end.to_cr); stored mails are not rewritten.
The round trip with the real (memory) DB: received as FBB text and compressed (B1) -> stored -> forwarded on (text
and compressed) -> read at the box (R), in the message center (preview) and over POP3 / NNTP (maildrop.render).
The text stays by the rule; an old mail stored with LF reads and forwards exactly like the same mail with CR.
Calls MD<n>xxx only. """
import logging
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_passive_fwd as pft
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg
from cli_fake import make_cli
from db_fixtures import make_memory_db
from fnc.line_end import to_cr
from fnc.lzhuf import LZHUF_Comp
from test_bbs_fwd_w0rli_flow import link
from test_db_bbs_search import put_in

USER, PARTNER = 'MD6USR', 'MD7BBS'
OWN_ADDR = pft.OWN + '.#TST.DEU.EU'
LINES = [b'Hallo zusammen,', b'', b'zweite Zeile', b'  eingerueckt', b'', b'', b'73 de MD5USR']
ENDS = {'CRLF': b'\r\n', 'LF': b'\n', 'CR': b'\r', 'LFCR': b'\n\r'}       # LFCR: GCV-66


def body(end: bytes) -> bytes:
    return end.join(LINES) + end


def mail_text(bid: str, text: bytes, end: bytes) -> bytes:
    """ a mail as a station with this line end sends it: R: line, From, To, empty line, text """
    head = [f'R:261221/1200z @:MD2AAA.#TST.DEU.EU $:{bid}'.encode(), b'From: MD5USR@MD2AAA.#TST.DEU.EU',
            f'To: {USER}@{pft.OWN}'.encode(), b'']
    return end.join(head) + end + text


class _World(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        p = mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True})
        p.start()
        self.addCleanup(p.stop)
        self.db = make_memory_db(with_data=False)
        self.box = object.__new__(BBS)
        self.box._db = self.db
        self.box._logTag = 'T '
        self.box._pms_cfg = dict(getNew_BBS_cfg(), user=pft.OWN)

    # ---- receive
    def conn(self):
        bbs = mock.MagicMock()
        bbs.is_bid_in_db = self.box.is_bid_in_db
        bbs.check_reject_tab.return_value = ''
        bbs.insert_incoming_fwd_bid.return_value = True
        bbs.get_db.return_value = self.db
        bbs.get_fwdCfg = lambda call: {'dest_call': call, 'port_id': 0}
        bbs.get_pms_cfg.return_value = {'bin_mode': True}
        bbs.features_flag = ['F', 'M', 'H', 'B']
        return BBSConnection(bbs, link(pft.A), tx=False)

    def receive(self, bid: str, text: bytes, end: bytes, compressed: bool) -> bytes:
        c = self.conn()
        kind = 'FA' if compressed else 'FB'
        answer, _ = c._parse_header([f'{kind} P MD5USR {pft.OWN} {USER} {bid} 300'.encode()])
        self.assertEqual(answer, '+', answer)
        mail = mail_text(bid, text, end)
        if compressed:                      # FA, as BBSConnection._get_msg: the title in the binary header
            from bbs.bbs_fnc import decode_bin_mail
            result = decode_bin_mail(pft.bin_mail(mail, title=b'Rundlauf'))
            self.assertTrue(result, bid)
            c._rx_msg_header[bid]['subject'] = result.get('title', b'')
            c._parse_msg_safe(result.get('decompressed', b''))
        else:                               # FBB text: the title is the first line
            c._parse_msg_safe(b'Rundlauf' + end + mail)
        return self.stored(bid)

    def stored(self, bid: str) -> bytes:
        rows = self.db._send_query_bin("SELECT msg FROM pms_in_msg WHERE BID = %s;", (bid,))
        self.assertEqual(len(rows), 1, bid)
        return bytes(rows[0][0])

    def mid(self, bid: str) -> int:
        return int(self.db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (bid,))[0][0])

    # ---- forward on
    def forward_on(self, bid: str, bin_mode: bool) -> bytes:
        """ the stored mail through the forward check and the queue builder: the text the partner gets (the
            compressed one unpacked) """
        box = self.box
        box._own_bbs_address = OWN_ADDR
        box._pms_cfg = dict(box._pms_cfg, bin_mode=bin_mode)
        box._fwd_cfg = {PARTNER: {'dest_call': PARTNER}}
        box._fwd_BBS_q = {PARTNER: {'bbs_fwd_q': {}}}
        row = [r for r in (self.db.bbs_get_msg_fwd_check() or ()) if r[1] == bid]
        self.assertEqual(len(row), 1, bid)
        with mock.patch.object(BBS, '_is_fwd_local', return_value=False), \
                mock.patch.object(BBS, '_check_cc_tab', return_value=None), \
                mock.patch.object(BBS, '_get_fwd_bbs_pn', return_value=PARTNER):
            box._fwd_check_one(row[0], 'T ')
        box._build_new_fwd_Q_task()
        q = box._fwd_BBS_q[PARTNER]['bbs_fwd_q'][bid]
        if not bin_mode:
            return bytes(q['text_msg'])
        fa = bytes(q['comp_msg'])
        i, data = 2 + fa[1], b''
        while fa[i] == 2:
            n = fa[i + 1] or 256
            data += fa[i + 2:i + 2 + n]
            i += 2 + n
        size = int.from_bytes(data[:4], 'little')
        return bytes(LZHUF_Comp().decode(data))[:size]

    # ---- read
    def read_all(self, bid: str) -> dict:
        from bbs.mail_server import maildrop
        from gui.msgcenter.center_win import MessageCenter
        self.db._commit_query_bin("UPDATE pms_in_msg SET new = 1 WHERE BID = %s;", (bid,))    # unread, as at first
        c, _sent = make_cli('BOX', call=USER)
        c._port_handler.get_bbs.return_value = self.box
        with mock.patch.object(type(c), '_call_unproven', return_value=False):
            c._parameter = [str(self.mid(bid)).encode()]
            box_out = c._cmd_box_r()
        row = self.db.bbs_pop3_get(self.mid(bid), USER)
        return {'box': box_out.replace('\n', '\r'),         # cliMain.send_output: LF -> CR on the line
                'center': MessageCenter.preview_text({'msg': self.stored(bid), 'enc': 'Auto'}),
                'pop3': maildrop.render(row, USER, OWN_ADDR, boundary_key='k'),
                'nntp': maildrop.render(row, USER, OWN_ADDR, boundary_key='k', news={'group': 'bbs.test'})}


class TestStoreCr(_World):
    def test_every_line_end_stored_as_cr(self):
        for n, (name, end) in enumerate(ENDS.items()):
            for compressed in (False, True):
                with self.subTest(end=name, compressed=compressed):
                    bid = f'{10 + n}{int(compressed)}_MD2AAA'
                    got = self.receive(bid, body(end), end, compressed)
                    self.assertNotIn(b'\n', got)
                    self.assertTrue(got.startswith(b'\r'.join(LINES)), got)

    def test_old_mails_not_rewritten(self):
        put_in(self.db, 'OLD1_MD2X', to_call=USER, msg=body(b'\n'))
        self.receive('20_MD2AAA', body(b'\r\n'), b'\r\n', False)
        self.assertEqual(self.stored('OLD1_MD2X'), body(b'\n'))


class TestRoundTrip(_World):
    def test_forward_on_keeps_the_text(self):
        for compressed_in in (False, True):
            for bin_mode in (False, True):
                with self.subTest(compressed_in=compressed_in, bin_mode=bin_mode):
                    bid = f'3{int(compressed_in)}{int(bin_mode)}_MD2AAA'
                    self.receive(bid, body(b'\r\n'), b'\r\n', compressed_in)
                    sent = self.forward_on(bid, bin_mode)
                    lines = to_cr(sent).split(b'\r')
                    start = lines.index(LINES[0])
                    self.assertEqual(lines[start:start + len(LINES)], LINES, sent)
                    if bin_mode:            # FA content: CR LF lines for OpenBCM (crlf_lines), no bare CR / LF
                        self.assertEqual(sent.count(b'\r'), sent.count(b'\r\n'), sent)
                        self.assertEqual(sent.count(b'\n'), sent.count(b'\r\n'), sent)

    def test_old_lf_mail_reads_and_forwards_like_the_cr_one(self):
        """ an old mail stored with LF and the same mail stored now (CR): the same at every reader and in the
            forward to the next partner """
        self.receive('40_MD2AAA', body(b'\r\n'), b'\r\n', False)
        new = self.stored('40_MD2AAA')
        self.assertNotIn(b'\n', new)
        new_read = self.read_all('40_MD2AAA')
        self.as_before_gcv68('40_MD2AAA')
        old_read = self.read_all('40_MD2AAA')
        for reader in ('box', 'center', 'pop3', 'nntp'):
            with self.subTest(reader=reader):
                self.assertEqual(old_read[reader], new_read[reader])
                text = new_read[reader] if isinstance(new_read[reader], str) else new_read[reader].decode('latin-1')
                for line in LINES:
                    self.assertIn(line.decode(), text)
        self.receive('41_MD2AAA', body(b'\r\n'), b'\r\n', False)            # the same mail again, stored now
        for bin_mode in (False, True):
            with self.subTest(forward_bin=bin_mode):
                self.unchecked('40_MD2AAA')
                old_fwd = self.forward_on('40_MD2AAA', bin_mode)
                self.unchecked('41_MD2AAA')
                self.assertEqual(norm(old_fwd, '40_'), norm(self.forward_on('41_MD2AAA', bin_mode), '41_'))

    def as_before_gcv68(self, bid):
        new = self.stored(bid)
        self.db._commit_query_bin("UPDATE pms_in_msg SET msg = %s WHERE BID = %s;", (new.replace(b'\r', b'\n'), bid))

    def unchecked(self, bid):
        """ the mail waits for the forward check again ('$'), nothing of it queued """
        self.db._commit_query_bin("UPDATE pms_in_msg SET flag = '$' WHERE BID = %s;", (bid,))
        self.db._commit_query_bin("DELETE FROM pms_out_msg WHERE BID = %s;", (bid,))
        self.db._commit_query_bin("DELETE FROM pms_fwd_q WHERE BID = %s;", (bid,))

def norm(sent: bytes, bid_prefix: str) -> bytes:
    """ the forwarded text without what differs between two mails: BID and the number of the own R: line """
    import re
    return re.sub(rb'#:\d+', b'#:N', sent.replace(bid_prefix.encode(), b'4x_'))


if __name__ == '__main__':
    unittest.main()
