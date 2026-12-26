""" spec 3.16 (R68) hardening after SECURITY>BBS-63: the 'route changed' note
    - KANN 1: BID and target call come from the foreign mail: control characters replaced, length limited
      (cfg.log_helpers.safe_text, 12 / 40) in the WARNING and in the sysop PN (tested with the BID: the target call
      of a 'direct' pick equals a partner call of the local config)
    - KANN 2: read, check and write of pn_route_change_noted under BBS._APPLY_LOCK: two forward threads with the
      same new pair tell it once. Invented calls only. """
import cli  # noqa: F401  (import order)
import logging
import threading
import unittest
from unittest import mock

from bbs import bbs_main
from tests.test_bbs_pn_route import box, part
from tests.test_proto_bbs_pn_direct_first_tw import lookup, msg, noted

CFG = {'MD2HUB': part(pn_fwd_h_out=['DEU']), 'MD3BBS': part()}


class Sanitized(unittest.TestCase):
    def test_bid_and_target_cleaned(self):
        b = box(CFG, pms={'pn_auto_path': 0})
        m = msg(bid='A1\x1b[2J\r\n\x07FAKE_LINE_LONG_LONG')
        with self.assertLogs('BBS', 'WARNING') as cm:
            self.assertEqual(lookup(b, m), 'MD3BBS')
        line = [r.getMessage() for r in cm.records if 'up to R67' in r.getMessage()][0]
        self.assertNotIn('\x1b', line)
        self.assertNotIn('\n', line)
        self.assertNotIn('\x07', line)
        body = b.send_sysop_msg.call_args[0][1]
        self.assertIn('A1?[2J', body)
        for bad in ('\x1b', '\n', '\x07', 'FAKE_LINE_LONG'):
            self.assertNotIn(bad, body)


class OneLock(unittest.TestCase):
    def test_two_threads_same_pair_one_pn(self):
        b = box(CFG, pms={'pn_auto_path': 0})
        gate = threading.Barrier(2)

        class SlowCfg(dict):               # both threads between the check of the noted pairs and the write
            def get(self, key, default=None):
                value = dict.get(self, key, default)
                if key == bbs_main.BBS.ROUTE_NOTED_KEY:
                    try:
                        gate.wait(0.5)       # read first, then wait: the other thread reads the same state
                    except threading.BrokenBarrierError:
                        pass
                return value

        b._pms_cfg = SlowCfg(b._pms_cfg)
        with mock.patch.object(bbs_main.POPT_CFG, 'set_BBS_cfg'), \
                mock.patch.object(bbs_main.POPT_CFG, 'request_save'), \
                mock.patch.object(b, '_path_and_heard', return_value=[]):
            logging.getLogger('BBS').disabled = True
            try:
                ts = [threading.Thread(target=b._pn_lookup, args=(msg(bid=f'T{i}_MD5BBS'), (), None))
                      for i in range(2)]
                for t in ts:
                    t.start()
                for t in ts:
                    t.join(5)
            finally:
                logging.getLogger('BBS').disabled = False
        self.assertEqual(b.send_sysop_msg.call_count, 1)
        self.assertEqual(noted(b), ['MD2HUB>MD3BBS'])

if __name__ == '__main__':
    unittest.main()
