""" R67 (KOORDINATION, like SECURITY KANN 1 at Core): a MAIL beacon that fails is logged throttled by (port, reason),
    never by the heard call - beacons with changing senders keep one key in the shared throttle table, the call
    (control characters replaced) only in the text. Invented calls only. """
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from bbs import bbs_main
from bbs.bbs_main import BBS
from cfg import log_helpers
from tests import test_bbs_mail_beacon_rx as base   # module import: its tests are not collected twice


class KeyWithoutCall(unittest.TestCase):
    setUp = base.Rx.setUp
    rx = base.Rx.rx

    def test_changing_senders_one_key(self):
        throttle = log_helpers.Throttle(60)
        self.bbs._pms_cfg['mail_beacon_rx_known_only'] = False
        with patch.object(log_helpers, '_THROTTLE', throttle), \
                patch.object(self.bbs, '_on_mail_beacon', side_effect=ValueError('bad')), \
                self.assertLogs(bbs_main.logger, 'ERROR') as cm:
            bbs_main.logger.disabled = False
            for n in range(40):
                self.rx(base.frame(frm=f'MD9F{n:02d}'), now=1000.0 + n * 10 * BBS.MB_RX_GROUP_MAX_S)
        keys = [k for k in throttle._last if k and k[0] == 'mb_rx']
        self.assertEqual(keys, [('mb_rx', 1, 'ValueError')])
        self.assertEqual(len(cm.records), 1, 'one line, the other 39 swallowed')
        self.assertIn('MD9F00', cm.records[0].getMessage())

    def test_sender_cleaned_in_the_text(self):
        throttle = log_helpers.Throttle(60)
        with patch.object(log_helpers, '_THROTTLE', throttle), \
                patch.object(self.bbs, '_on_mail_beacon', side_effect=ValueError('x\x1b[2J')), \
                patch('bbs.bbs_main.log_throttled') as lt:
            self.bbs._mb_rx_groups = {(1, 'MD2BBS'): [0.0, FBB_TEXT, 0.0, set(), 'MD2BBS\x1b']}
            self.bbs._mail_beacon_rx_task(now=10 ** 6)
        lt.assert_called_once()
        self.assertNotIn('\x1b', lt.call_args[0][3])


FBB_TEXT = b'Messages for\r MD3USR\r'


if __name__ == '__main__':
    unittest.main()
