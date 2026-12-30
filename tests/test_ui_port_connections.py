""" KOORDINATION>CORE-100: snapshot connections (side tab 'Connects'), every connection, also all on channel 0 """
import datetime
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import QUERIES, QueryRefused
from core.ui_port import connections_port as P
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import fake_core, rq, tasker_round
from ui_port_area_check import AreaContract

START = datetime.datetime(2026, 12, 24, 12, 0, 0)


def conn(ch, to='MD2ABC', my='MD1XYZ', port=1, **kw):
    fields = dict(ch_index=ch, to_call_str=to, my_call_str=my, port_id=port, cli_type='', is_link=False,
                  pipe=None, noty_bell=False, time_start=START)
    fields.update(kw)
    return SimpleNamespace(**fields)


def core_with(conns, by_channel=None):
    core = fake_core(by_channel or {})
    core.connection_manager = SimpleNamespace(all_connections=lambda: list(conns))
    return core


def rows(core, role='operator'):
    rq(core, role, 'connections')              # the role check of the snapshot (QueryRefused)
    core.ui_snapshots.mark_dirty('connections')
    tasker_round(core)
    return thaw(core.ui_snapshots.get('connections')[1])


class TestConnectionsContract(AreaContract, unittest.TestCase):
    MODULE = 'core.ui_port.connections_port'
    AREA = 'connections'

    def make_core(self):
        return core_with([conn(1), conn(0, to='MD3ABC')])

    def test_names_roles_docs_local_only(self):
        # a core snapshot like channels / channel_states: no area prefix ('<area>.<name>'), the rest as the contract
        q = QUERIES['connections']
        self.assertEqual(q.fnc.__module__, self.MODULE)
        self.assertTrue((q.fnc.__doc__ or '').strip())
        self.assertEqual((q.role, q.local_only), ('operator', True))


class TestConnections(unittest.TestCase):
    def test_operator_local_only(self):
        q = QUERIES['connections']
        self.assertEqual((q.role, q.local_only), ('operator', True))
        with self.assertRaises(QueryRefused):
            rows(core_with([conn(1)]), role='viewer')

    def test_every_connection_on_channel_0_gets_a_row(self):
        a, b, c = conn(0, to='MD2AAA'), conn(0, to='MD2BBB'), conn(2, to='MD2CCC')
        got = rows(core_with([c, a, b], by_channel={0: a, 2: c}))
        self.assertEqual([r['to_call'] for r in got], ['MD2AAA', 'MD2BBB', 'MD2CCC'])
        self.assertEqual([r['ch'] for r in got], [0, 0, 2])
        self.assertEqual(got[2]['key'], '2')
        self.assertTrue(got[0]['key'].startswith('0:') and got[1]['key'].startswith('0:'))
        self.assertNotEqual(got[0]['key'], got[1]['key'])

    def test_key_stays_while_the_connection_lives(self):
        a, b = conn(0, to='MD2AAA'), conn(0, to='MD2BBB')
        core = core_with([a, b])
        first = {r['to_call']: r['key'] for r in rows(core)}
        core.connection_manager.all_connections = lambda: [b, a]
        self.assertEqual({r['to_call']: r['key'] for r in rows(core)}, first)

    def test_channel_0_order_by_first_sight_not_by_address(self):
        # CORE-101: the rows of channel 0 come oldest first, whatever the memory address of the objects
        for _ in range(20):
            a = conn(0, to='MD2AAA')
            core = core_with([a])
            rows(core)
            b = conn(0, to='MD2BBB')
            core.connection_manager.all_connections = lambda: [b, a]
            self.assertEqual([r['to_call'] for r in rows(core)], ['MD2AAA', 'MD2BBB'])

    def test_gone_connection_frees_its_number(self):
        a, b = conn(0, to='MD2AAA'), conn(0, to='MD2BBB')
        core = core_with([a, b])
        rows(core)
        core.connection_manager.all_connections = lambda: [b]
        rows(core)
        self.assertEqual(set(P._KEYS), {id(b)})

    def test_same_channel_twice_both_rows(self):
        got = rows(core_with([conn(3, to='MD2AAA'), conn(3, to='MD2BBB')]))
        self.assertEqual([r['to_call'] for r in got], ['MD2AAA', 'MD2BBB'])
        self.assertEqual(len({r['key'] for r in got}), 2)

    def test_fields(self):
        row = rows(core_with([conn(1, cli_type='NODE', noty_bell=True)]))[0]
        self.assertEqual(row, {'key': '1', 'ch': 1, 'to_call': 'MD2ABC', 'my_call': 'MD1XYZ', 'port_id': 1,
                               'typ': 'NODE', 'link': False, 'router': False, 'digi': False, 'bell': True,
                               'conn_start': START.timestamp()})

    def test_typ_digi_pipe_link(self):
        other = SimpleNamespace(to_call_str='MD4ABC')
        digi, pipe = conn(1, is_link=True, LINK_Connection=other), conn(2, pipe=object())
        l4 = conn(3, circuit=object())
        got = {r['ch']: r for r in rows(core_with([digi, pipe, l4]))}
        self.assertEqual((got[1]['typ'], got[1]['digi']), ('DIGI MD4ABC', True))
        self.assertEqual(got[2]['typ'], 'PIPE')
        self.assertTrue(got[3]['link'])
        self.assertFalse(got[1]['link'])

    def test_box_with_forward_config(self):
        from cfg.constant import CLI_TYP_BOX, CLI_TYP_TASK_FWD
        with mock.patch('cfg.popt_config.POPT_CFG.get_BBS_FWD_cfg', side_effect=lambda c: c == 'MD5ABC'):
            got = rows(core_with([conn(1, to='MD5ABC-1', cli_type=CLI_TYP_BOX),
                                  conn(2, to='MD6ABC', cli_type=CLI_TYP_BOX)]))
        self.assertEqual([r['typ'] for r in got], [CLI_TYP_TASK_FWD, CLI_TYP_BOX])

    def test_no_address(self):
        got = rows(core_with([conn(1, axip_add=('192.0.2.7', 10093))]))
        self.assertNotIn('192.0.2.7', repr(got))

    def test_connection_manager_without_a_list_the_channel_dict(self):
        core = fake_core({1: conn(1)})
        core.connection_manager = mock.Mock()          # as other tests' fake cores have it
        self.assertEqual([r['key'] for r in rows(core)], ['1'])

    def test_without_connection_manager_the_channel_dict(self):
        core = fake_core({1: conn(1), 2: None})
        self.assertEqual([r['key'] for r in rows(core)], ['1'])


if __name__ == '__main__':
    unittest.main()
