"""
U3 r40 (DEV-Logs LOGS>PRP-5, Koordination): 'PRP Transport: Verbindungstyp ... geändert' came on INFO for every
connection (510 of 968 INFO lines in 9 h). Now DEBUG, English, and only when the type really changes.
"""
import logging
import unittest

import cli  # noqa: F401  (import order: avoids circular imports)
from prp.prp_l3 import prp_transport_layer as tl
from tests.log_assert import assert_no_logs
from tests.test_prp_netrom_l4 import _pair


class TransportLogLevel(unittest.TestCase):

    def test_new_connection_logs_nothing_on_info(self):
        with assert_no_logs(self, tl.logger, level='INFO'):
            _eng, a, _b = _pair()                     # two real PRPremote instances, set_conn_type in __init__
            transport = a.prp._transport
            transport._conn_type = 'ax25_l3'          # as fresh from __init__
            transport.set_conn_type('ax25_l2')        # what every AX.25 connection does (the 510 lines)

    def test_real_change_on_debug_same_type_silent(self):
        _eng, a, _b = _pair()
        transport = a.prp._transport
        with self.assertLogs(tl.logger, level='DEBUG') as cm:
            transport.set_conn_type('aprs')
            transport.set_conn_type('aprs')           # same type: no second line
        lines = [r for r in cm.records if 'connection type' in r.getMessage()]
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].levelno, logging.DEBUG)
        self.assertIn('-> aprs', lines[0].getMessage())
        self.assertEqual(transport._conn_type, 'aprs')


if __name__ == '__main__':
    unittest.main()
