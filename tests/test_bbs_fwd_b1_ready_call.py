"""TESTBBS>BBS-56: after a background B1 encoding the call waited ~61 s. The encoder's ready callback queued the
mail (_build_new_fwd_Q) but the call check (_check_new_port_tasks) ran only with the 60 s task. Now the callback
queues both, in this order, so the waiting call starts at the next tasker round."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import patch

from bbs.bbs_main import BBS


class B1Ready(unittest.TestCase):
    def setUp(self):
        self.bbs = object.__new__(BBS)
        self.bbs._tasker_q_prio = []
        self.bbs._tasker_q = []

    def test_ready_queues_build_then_call_check(self):
        self.bbs._b1_ready()
        self.assertEqual(self.bbs._tasker_q_prio, ['_build_new_fwd_Q', '_check_new_port_tasks'])

    def test_encoder_uses_it(self):
        with patch('bbs.bbs_main.BinEncoder') as enc:
            self.bbs._bin_encode('X00001MD1BBS', 'title', b'x')
        self.assertEqual(enc.call_args.kwargs['on_ready'], self.bbs._b1_ready)


if __name__ == '__main__':
    unittest.main()
