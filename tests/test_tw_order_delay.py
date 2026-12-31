"""
TESTWACHE-206 order matrix, form 'delay' (tests/tw_order/forms.py): the core ways (L2 direct, C <node> over NET/ROM L4, reconnected, ends by peer and user) of tests/tw_order/ways.py
on three headless instances (U user, N node, Z node + box) over AXIP on 127.0.0.1 through the test relay.
"""
import unittest

from tests.tw_order import harness as H
from tests.tw_order.ways import WaysCore


class TestOrder_delay(WaysCore, unittest.TestCase):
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
