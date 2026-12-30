"""BBS-243 a) (live 2.127.97, hardening): a forward typed to an alias ('C BOX') takes any call of the node's
'connected to' answer (target_matches: the node resolved the alias). An answer naming one of OUR OWN calls (a
forward over the own node ending at the node) must never make us our own next hop - on an AX.25 link
(AX25Conn._set_dest_call_fm_data_inp) and on a local link (LocalLinkSession._onward_rx). A typed call is not affected:
target_matches already wants exactly that call. Counter-check: alias_hop_is_own always False - the two
'own call' tests are red. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import logging
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_l3 import ax25Connection
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_l3.fwd_connect import alias_hop_is_own, fwd_state
from ax25.ax25_netrom.local_link import LocalLinkSession as LocalLink

OWN = ['MD2DIG', 'MD2DIG-7', 'MD2NOD']


def _conn():
    return SimpleNamespace(is_incoming_conn=False, rx_buf_last_data=bytearray(), to_call_str='MD6NOD',
                           _to_call_alias='', tx_byte_count=0, rx_byte_count=0, rx_buf_rawData=bytearray(),
                           _set_user_db_ent=mock.Mock(), _reinit_cli=mock.Mock(), ch_index=1, my_call_str='MD2DIG',
                           uid='MD2DIG:MD6NOD', port_id=0, _popt_handler=SimpleNamespace(get_gui=lambda: None))


class Rule(unittest.TestCase):
    def test_only_alias_targets_and_own_calls(self):
        self.assertTrue(alias_hop_is_own('BOX', 'MD2NOD', OWN))
        self.assertTrue(alias_hop_is_own('NOD:BOX', 'md2dig-7', OWN))
        self.assertTrue(alias_hop_is_own('BOX', 'MD2DIG-0', OWN))        # -0 is no SSID
        self.assertFalse(alias_hop_is_own('BOX', 'MD4BOX', OWN))
        self.assertFalse(alias_hop_is_own('MD2NOD', 'MD2NOD', OWN))      # a typed call: target_matches decides
        self.assertFalse(alias_hop_is_own('BOX', 'MD2DIG-3', OWN))       # exact SSID, as get_own_calls

    def test_unreadable_config_refuses_nothing(self):
        with mock.patch('core.routing.config.get_own_calls', side_effect=RuntimeError('x')):
            self.assertFalse(alias_hop_is_own('BOX', 'MD2NOD'))


class Ax25Link(unittest.TestCase):
    def setUp(self):
        logging.disable(logging.NOTSET)
        for target, name, value in ((ax25Connection, 'LOG_BOOK', mock.MagicMock()),
                                    ('core.routing.config', 'get_own_calls', lambda cfg: OWN)):
            p = mock.patch.object(target, name, value) if not isinstance(target, str) else \
                mock.patch(f'{target}.{name}', value)
            p.start()
            self.addCleanup(p.stop)
        self.conn = _conn()

    def _rx(self, typed: bytes, answer: bytes):
        fwd_state(self.conn).note_tx(typed, time.time())
        return AX25Conn._set_dest_call_fm_data_inp(self.conn, answer)

    def test_alias_to_own_call_not_taken(self):
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.assertFalse(self._rx(b'C BOX\r', b'*** connected to BOX:MD2NOD\r'))
        self.assertEqual(self.conn.to_call_str, 'MD6NOD')
        self.assertIn('names an own call', '\n'.join(cm.output))

    def test_alias_to_a_foreign_call_as_before(self):
        self.assertTrue(self._rx(b'C BOX\r', b'*** connected to BOX:MD4BOX\r'))
        self.assertEqual(self.conn.to_call_str, 'MD4BOX')


class LocalOnward(unittest.TestCase):
    def setUp(self):
        p = mock.patch('core.routing.config.get_own_calls', lambda cfg: OWN)
        p.start()
        self.addCleanup(p.stop)
        self.link = SimpleNamespace(onward_detect=True, bbs_connection=None, to_call_str='MD6NOD',
                                    to_call_str_add='MD6NOD', call_by_alias=False, rx_buf_rawData=bytearray(),
                                    rx_buf_last_data=bytearray(), my_call_str='MD2DIG',
                                    _log_ctx=lambda: 'Local link MD2DIG>MD6NOD:')

    def _rx(self, answer: bytes):
        LocalLink.expect_onward_connect(self.link, 'BOX')
        LocalLink._onward_rx(self.link, answer)

    def test_alias_to_own_call_not_taken(self):
        with self.assertLogs('PoPT', 'INFO'):
            self._rx(b'*** connected to BOX:MD2DIG-7\r')
        self.assertEqual(self.link.to_call_str, 'MD6NOD')
        self.assertFalse(getattr(self.link, '_onward_taken', False))

    def test_alias_to_a_foreign_call_as_before(self):
        self._rx(b'*** connected to BOX:MD4BOX\r')
        self.assertEqual(self.link.to_call_str, 'MD4BOX')


if __name__ == '__main__':
    unittest.main()
