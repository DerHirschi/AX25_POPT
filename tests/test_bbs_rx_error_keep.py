""" KOORDINATION>BBS-11: FS offset releases its SW mails, a mail that cannot be stored is kept, never dropped. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import unittest
from unittest import mock
from unittest.mock import MagicMock

from bbs import bbs_fwd_connection
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_rx_error_store import save_rx_error


def _conn():
    c = object.__new__(BBSConnection)
    c._logTag = 'T '
    c._dest_bbs_call = 'MD7BOX'
    c._bbs = MagicMock()
    c._db = MagicMock()
    c._send_next_time = []
    return c


class TestOffsetReleasesSw(unittest.TestCase):
    def test_offset_bids_go_to_send_next_time(self):
        c = _conn()
        c._rx_buff = b'FS +!1234-\r'
        c._tx_msg_BIDs = ['1_MD1BBS', '2_MD1BBS', '3_MD1BBS']
        c._tx_msg_header = b'x'
        c._get_fwd_id = lambda bid: bid + '-MD7BOX'
        c._tx_out_msg_by_bid = MagicMock()
        c.end_conn = MagicMock()
        c._state = 5
        c._wait_f_accept_msg()
        self.assertEqual(['1_MD1BBS-MD7BOX', '2_MD1BBS-MD7BOX', '3_MD1BBS-MD7BOX'], c._send_next_time)

    def test_cleanup_releases_them(self):
        c = _conn()
        c._send_next_time = ['1_MD1BBS-MD7BOX']
        c._ax25_conn = MagicMock()
        c._state = 21
        c._cleanup_and_disco()
        c._db.bbs_outMsg_release_wait_by_list.assert_called_once_with(['1_MD1BBS-MD7BOX'])
        self.assertEqual([], c._send_next_time)


class TestKeepRxError(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self._tmp.name, 'rx_error')

    def tearDown(self):
        self._tmp.cleanup()

    def _save(self, raw, bid, partner, reason):
        return save_rx_error(raw, bid, partner, reason, path=self.dir)

    def test_parser_error_keeps_raw_and_tells_sysop(self):
        c = _conn()
        c._rx_msg_header = {'12_MD7BOX': {'bin_mode': False}}
        c._parse_msg = MagicMock(side_effect=ValueError('boom'))
        with mock.patch.object(bbs_fwd_connection, 'save_rx_error', side_effect=self._save):
            c._parse_msg_safe(b'Test\rR:261219/1200Z @:MD7BOX.#TST.DEU.EU\r\rText\r')
        self.assertEqual({}, c._rx_msg_header)
        files = os.listdir(self.dir)
        self.assertEqual(1, len(files))
        with open(os.path.join(self.dir, files[0]), 'rb') as f:
            data = f.read()
        self.assertIn(b'X-PoPT-RX-Error: parser error: ValueError', data)
        self.assertTrue(data.endswith(b'\r\rText\r'))
        c._bbs.gated_sysop_msg.assert_called_once()       # S7 (R68): through the gate per partner and cause
        partner, cause, _topic, text = c._bbs.gated_sysop_msg.call_args[0]
        self.assertEqual((partner, cause, '12_MD7BOX' in text), ('MD7BOX', 'rx_error', True))

    def test_binary_title_is_kept(self):
        c = _conn()
        c._rx_msg_header = {'12_MD7BOX': {'bin_mode': True, 'subject': b'Gr\x81\xe1e'}}
        with mock.patch.object(bbs_fwd_connection, 'save_rx_error', side_effect=self._save):
            c._keep_rx_error(b'R:261219/1200Z\r\rText\r', '12_MD7BOX', 'x')
        with open(os.path.join(self.dir, os.listdir(self.dir)[0]), 'rb') as f:
            self.assertIn(b'\r\rGr\x81\xe1e\rR:261219', f.read())

    def test_sysop_msg_failure_does_not_raise(self):
        c = _conn()
        c._rx_msg_header = {}
        c._bbs.send_sysop_msg.side_effect = RuntimeError('db down')
        with mock.patch.object(bbs_fwd_connection, 'save_rx_error', side_effect=self._save):
            c._keep_rx_error(b'x', '1_MD7BOX', 'x')

    def test_limits(self):
        self._save(b'a' * 100, '1/..\\MD7', 'MD7BOX', 'x')
        name = os.listdir(self.dir)[0]
        self.assertNotIn('/', name)
        self.assertNotIn('..', name.replace('.mail', ''))
        f = save_rx_error(b'b' * 100, '2', 'MD7BOX', 'x', path=self.dir, file_max=10)
        with open(f, 'rb') as fh:
            data = fh.read()
        self.assertIn(b'(cut)', data)
        self.assertTrue(data.endswith(b'\r\r' + b'b' * 10))
        for i in range(5):
            save_rx_error(b'c', str(i), 'MD7BOX', 'x', path=self.dir, max_files=3)
        self.assertEqual(3, len(os.listdir(self.dir)))

    def test_prune_error_still_returns_name(self):
        from bbs import bbs_rx_error_store
        with mock.patch.object(bbs_rx_error_store, '_prune', side_effect=OSError('gone')):
            f = save_rx_error(b'x', '1', 'MD7BOX', 'x', path=self.dir)
        self.assertTrue(f and os.path.isfile(f))

    def test_unwritable_returns_empty(self):
        blocker = os.path.join(self._tmp.name, 'file')
        open(blocker, 'w').close()
        self.assertEqual('', save_rx_error(b'x', '1', 'MD7BOX', 'x', path=os.path.join(blocker, 'sub')))


if __name__ == '__main__':
    unittest.main()
