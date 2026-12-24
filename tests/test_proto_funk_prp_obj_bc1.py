"""
PRP appendix C on the radio channel model: broadcast (C.9), part 1; one test per seed (was one test
with subtests), split from test_proto_funk_prp_obj.py by run time.
"""
import unittest

from tests.funk_prp import FunkPrp
from tests.prp_funk_obj_util import of, data_of, octls_of, _BroadcastBase


class TestBroadcastOnAir1(_BroadcastBase):
    """ C.9: to PRPDAT, unsigned, allow list; union of gaps, NAK suppression """

    # the cases and their history: _BroadcastBase in prp_funk_obj_util.py
    def test_t5_hidden_from_each_other_seed1(self):
        self._hidden_from_each_other(1)

    def test_t5_hidden_from_each_other_seed2(self):
        self._hidden_from_each_other(2)

    def test_no_reception_without_allow_list(self):
        with FunkPrp(['A', 'B'], loss=0.0) as net:
            self.send(net, data_of(2000, 9), dst=of.BC_CALL)
            net.run_until(lambda: self.done, 3600)
            self.assertEqual(self.handed_to(net, 'B'), [])
            self.assertEqual(octls_of(net, 'B'), [], 'listeners never send')


if __name__ == '__main__':
    unittest.main()
