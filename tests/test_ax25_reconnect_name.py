"""
MX-2 (KOORDINATION): the reconnect text after an onward AX.25 link names ALIAS:NODECALL like TNN, but only
when the user's station is the node call and the routing engine has an alias (AX25Conn._reconnect_name).
The black-box case is tests/test_node_conn_matrix.py test_l2_onward_end_names_alias_and_node_like_tnn.
Calls are free inventions (MD<n>xxx).
"""
import unittest
from types import SimpleNamespace

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25_l3.ax25Connection import AX25Conn


def _link(call, engine):
    return SimpleNamespace(my_call_str=call, _popt_handler=SimpleNamespace(get_routing_engine=lambda: engine))


class TestReconnectName(unittest.TestCase):
    def test_node_call_with_alias(self):
        eng = SimpleNamespace(alias='MDNODE', node_call='MD1NOD')
        self.assertEqual(AX25Conn._reconnect_name(_link('MD1NOD', eng)), 'MDNODE:MD1NOD')

    def test_spelling_of_the_node_call(self):
        """ PLAN-PROTOKOLL>AX25-13 SOLL 2: compared as engine.ctext_hold does (upper case, '-0' = no SSID) """
        for call, node in (('MD1NOD-0', 'MD1NOD'), ('md1nod', 'MD1NOD'), ('MD1NOD', 'MD1NOD-0')):
            with self.subTest(call=call, node=node):
                eng = SimpleNamespace(alias='MDNODE', node_call=node)
                self.assertEqual(AX25Conn._reconnect_name(_link(call, eng)), f'MDNODE:{node}')

    def test_station_call_as_before(self):
        cases = (('MD1NOD-3', SimpleNamespace(alias='MDNODE', node_call='MD1NOD')),   # another station call
                 ('MD1NOD', SimpleNamespace(alias='', node_call='MD1NOD')),           # no alias
                 ('MD1NOD', None),                                                     # routing off
                 ('MD1NOD', SimpleNamespace()))                                        # engine without the fields
        for call, eng in cases:
            with self.subTest(call=call, engine=eng):
                self.assertEqual(AX25Conn._reconnect_name(_link(call, eng)), call)

    def test_no_handler_and_engine_error(self):
        self.assertEqual(AX25Conn._reconnect_name(SimpleNamespace(my_call_str='MD1NOD')), 'MD1NOD')

        def boom():
            raise RuntimeError('test')
        link = SimpleNamespace(my_call_str='MD1NOD', _popt_handler=SimpleNamespace(get_routing_engine=boom))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(AX25Conn._reconnect_name(link), 'MD1NOD')


if __name__ == '__main__':
    unittest.main()
