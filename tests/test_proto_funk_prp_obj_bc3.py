"""
PRP appendix C on the radio channel model: broadcast (C.9), part 3; one test per seed (was one test
with subtests), split from test_proto_funk_prp_obj.py by run time.
"""
import unittest

from tests.prp_funk_obj_util import _BroadcastBase


class TestBroadcastOnAir3(_BroadcastBase):
    """ C.9: to PRPDAT, unsigned, allow list; union of gaps, NAK suppression """

    # the cases and their history: _BroadcastBase in prp_funk_obj_util.py
    def test_t5_more_seeds_versteckt_6(self):
        self._more_seeds('versteckt', 6)

    def test_t5_more_seeds_versteckt_18(self):
        self._more_seeds('versteckt', 18)


if __name__ == '__main__':
    unittest.main()
