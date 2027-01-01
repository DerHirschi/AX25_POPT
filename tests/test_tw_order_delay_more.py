"""
TESTWACHE-206 order matrix, form 'delay' (tests/tw_order/forms.py): the additions (onward L2/L4 -> L2, downlink, box, timeout) of tests/tw_order/ways.py
on three headless instances (U user, N node, Z node + box) over AXIP on 127.0.0.1 through the test relay.
"""
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import WaysMore


class TestOrderMore_delay(WaysMore, unittest.TestCase):
    form = 'delay'

    @classmethod
    def setUpClass(cls):
        cls.net = H.Net(form=cls.form)
        try:
            cls.net.start()
            cls.net.wait_routes()
        except Exception:
            cls.net.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.net.close()


if __name__ == '__main__':
    unittest.main()
