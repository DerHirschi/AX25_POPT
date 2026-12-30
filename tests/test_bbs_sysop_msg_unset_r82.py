"""
KOORDINATION>BBS-288 (interop L3): a BBS whose --setup was broken off has no box call or no sysop. A sysop note
could not be stored (bbs_insert_msg_fm_fwd needs sender and receiver) and every note logged
'ERROR ... local mail not stored'. Now send_sysop_msg stores nothing and says it once an hour as WARNING.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from bbs.bbs_main import BBS
from cfg.log_helpers import Throttle
from log_assert import assert_no_logs


def _box(user, sysop):
    box = BBS.__new__(BBS)
    box._logTag = 'T: '
    box._pms_cfg = {'user': user, 'sysop': sysop}
    box._own_bbs_address = 'MD2BBS.#TS1.DEU.EU' if user else ''
    box.new_own_msg = mock.Mock(return_value=5)
    box.add_local_msg_to_fwd_by_id = mock.Mock()
    box._sysop_copy = mock.Mock()
    box._port_handler = mock.Mock()
    return box


class Unset(unittest.TestCase):
    def test_half_set_up_stores_nothing_one_warning(self):
        for user, sysop in (('', ''), ('MD2BBS', ''), ('', 'MD2ABC'), (' ', 'MD2ABC')):
            with self.subTest(user=user, sysop=sysop):
                box = _box(user, sysop)
                box._UNSET_LOG = Throttle(interval=3600)          # instance attribute: the class one stays
                with self.assertLogs('BBS', logging.WARNING) as logs:
                    box.send_sysop_msg('Topic', 'text')
                    box.send_sysop_msg('Topic', 'text')
                box.new_own_msg.assert_not_called()
                box.add_local_msg_to_fwd_by_id.assert_not_called()
                self.assertEqual(len(logs.records), 1)
                self.assertEqual(logs.records[0].levelno, logging.WARNING)
                self.assertIn('not set up', logs.output[0])

    def test_counter_set_up_box_sends_as_before(self):
        box = _box('MD2BBS', 'MD2ABC')
        with assert_no_logs(self, 'BBS', logging.WARNING):
            box.send_sysop_msg('Topic', 'text')
        box.new_own_msg.assert_called_once()
        self.assertEqual(box.new_own_msg.call_args[0][0]['receiver'], 'MD2ABC')
        box.add_local_msg_to_fwd_by_id.assert_called_once_with(mid=5)


if __name__ == '__main__':
    unittest.main()
