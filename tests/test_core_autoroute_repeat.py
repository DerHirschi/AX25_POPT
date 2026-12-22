"""R41 (live capture, AX25>KOORDINATION-127 3b): the MH autoroute of new_outgoing_connection skips digi paths
in which the same call with SSID comes twice; otherwise such a path, once used, is heard back, saved by the MH
and chosen again. Calls are inventions (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.connection_manager import ERR_DUP_DIGI, ConnectionManager, mh_auto_route, route_has_repeat


def _ent(route, all_routes):
    return SimpleNamespace(route=list(route), all_routes=[list(r) for r in all_routes])


class TestRouteHasRepeat(unittest.TestCase):
    def test_cases(self):
        self.assertFalse(route_has_repeat([]))
        self.assertFalse(route_has_repeat(None))
        self.assertFalse(route_has_repeat(['MD1AAA', 'MD2BBB-3']))
        self.assertFalse(route_has_repeat(['MD1AAA', 'MD1AAA-1']))        # other SSID: another digi
        self.assertTrue(route_has_repeat(['MD1AAA', 'MD2BBB', 'MD1AAA']))
        self.assertTrue(route_has_repeat(['MD1AAA-2', 'md1aaa-2 ']))
        self.assertTrue(route_has_repeat(['MD1AAA-0', 'MD2BBB', 'MD1AAA*']))   # SSID 0 = none, '*' ignored


class TestMhAutoRoute(unittest.TestCase):
    def test_clean_last_route_is_used(self):
        ent = _ent(['MD1AAA', 'MD2BBB'], [[], ['MD1AAA', 'MD2BBB']])
        self.assertEqual(mh_auto_route(ent), ['MD1AAA', 'MD2BBB'])

    def test_repeat_skipped_newest_clean_route(self):
        loop = ['MD1AAA', 'MD2BBB', 'MD1AAA']
        ent = _ent(loop, [['MD3CCC'], ['MD1AAA'], loop])
        self.assertEqual(mh_auto_route(ent), ['MD1AAA'])

    def test_only_repeats_gives_direct(self):
        loop = ['MD1AAA', 'MD2BBB', 'MD1AAA']
        self.assertEqual(mh_auto_route(_ent(loop, [loop])), [])

    def test_direct_heard_after_loop(self):
        loop = ['MD1AAA', 'MD2BBB', 'MD1AAA']
        self.assertEqual(mh_auto_route(_ent(loop, [[], loop])), [])

    def test_result_is_a_copy(self):
        ent = _ent(['MD1AAA'], [['MD1AAA']])
        mh_auto_route(ent).reverse()
        self.assertEqual(ent.route, ['MD1AAA'])



class TestNewOutgoingConnection(unittest.TestCase):
    """ the wiring: new_outgoing_connection gives build_new_connection the reversed clean route """
    def _run(self, ent, port=None, ret=None, **kw):
        port = port or SimpleNamespace(dualPort_primaryPort=None, port_typ='KISS', build_new_connection=mock.Mock(
            return_value=None))
        mh = SimpleNamespace(mh_get_data_fm_call=lambda call, port_id: ent,
                             get_AXIP_fm_DB_MH=lambda call: ('', 0))
        cm = ConnectionManager.__new__(ConnectionManager)
        cm._mh = lambda: mh
        cm._popt_handler = SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: port}))
        with mock.patch('core.connection_manager.USER_DB') as udb:
            udb.get_AXIP.return_value = ('', 0)
            res = cm.new_outgoing_connection('MD9DST', 'MD1OWN', **kw)
        if ret is not None:
            ret.append(res)
        call = port.build_new_connection.call_args
        return call.kwargs['via_calls'] if call else None

    def test_loop_route_not_used(self):
        loop = ['MD1AAA', 'MD2BBB', 'MD1AAA']
        ent = SimpleNamespace(route=list(loop), all_routes=[['MD3CCC', 'MD4DDD'], loop], port_id=0)
        self.assertEqual(self._run(ent), ['MD4DDD', 'MD3CCC'])

    def test_given_via_calls_stay(self):
        ent = SimpleNamespace(route=['MD1AAA'], all_routes=[['MD1AAA']], port_id=0)
        self.assertEqual(self._run(ent, via_calls=['MD5EEE']), ['MD5EEE'])


    def test_given_repeat_refused_clearly(self):
        ent = SimpleNamespace(route=[], all_routes=[[]], port_id=0)
        ret = []
        self.assertIsNone(self._run(ent, ret=ret, via_calls=['MD1AAA', 'MD2BBB', 'MD1AAA-0']))
        self.assertEqual(ret, [(False, f'{ERR_DUP_DIGI} MD1AAA')])

    def test_link_digi_in_front_counts(self):
        """ AX25Port.outgoing_path (DEV-AX25) puts the link digi in front; a via with it is a repeat """
        port = SimpleNamespace(dualPort_primaryPort=None, port_typ='KISS',
                               build_new_connection=mock.Mock(return_value=None),
                               outgoing_path=lambda link, via: ['MD1OWN-1'] + list(via))
        ent = SimpleNamespace(route=[], all_routes=[[]], port_id=0)
        ret = []
        self.assertIsNone(self._run(ent, port=port, ret=ret, via_calls=['MD1OWN-1']))
        self.assertEqual(ret[0][0], False)
        self.assertTrue(ret[0][1].startswith(ERR_DUP_DIGI))


if __name__ == '__main__':
    unittest.main()
