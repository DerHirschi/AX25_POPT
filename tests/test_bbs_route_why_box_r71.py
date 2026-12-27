"""R71 (PRIO 101 c, KOORDINATION>BBS-402): BBS.route_why_box(address) and the facade query bbs.route_why_box -
which partner a PN to a box would take and why, read only (the lookup of pn_route with its trace): steps,
alternatives, blocked (held / down / block rules). Only BBS calls, H addresses, text keys and numbers in the
answer. Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import json
import unittest
from unittest import mock

from bbs.bbs_status import BBSStatus
from core.ui_port import leaks
from fnc.str_fnc import get_strTab
from test_bbs_pn_route import box, part
from tests.log_assert import assert_no_logs

NOW = 1.9e9
FIELDS = {'at', 'box', 'kind', 'partner', 'reason', 'refused', 'steps', 'alternatives', 'blocked'}


def wbox(**kw):
    b = box(**kw)
    b._status = BBSStatus()
    b._pms_cfg['fwd_balance_fail_h'] = 6
    return b


@mock.patch('bbs.bbs_main.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD1ABC'])
class TestRouteWhyBox(unittest.TestCase):
    def ask(self, b, address):
        with assert_no_logs(self, 'BBS', 'INFO'):
            res = b.route_why_box(address, now=NOW)
        b.send_sysop_msg.assert_not_called()
        for name in ('bbs_insert_new_msg', 'bbs_insert_local_msg_to_fwd', 'bbs_insert_msg_fm_fwd', 'bbs_fwd_q_move'):
            getattr(b._db, name).assert_not_called()
        self.assertEqual(set(res), FIELDS)
        json.dumps(res)
        self.assertEqual(leaks.find_secrets(res), [])
        return res

    def test_direct(self, _sys):
        res = self.ask(wbox(), 'md3bbs')
        self.assertEqual((res['box'], res['partner'], res['reason'], res['at']),
                         ('MD3BBS', 'MD3BBS', 'direct', 'MD3BBS.#HH.DEU.EU'))
        self.assertEqual(res['steps'][0], {'partner': 'MD3BBS', 'reason': 'direct', 'arg': 'MD3BBS'})

    def test_rule_with_alternative_and_blocks(self, _sys):
        # the lookup stops at its first hit (after_pick): the blocked partner comes first in the list
        cfg = {'MD7BLK': part(pn_fwd_not_h_out=['BY'], pn_fwd_h_out=['DEU']), 'MD2OFF': part(pn_fwd=False),
               'MD4HUB': part(pn_fwd_h_out=['DEU']), 'MD6HUB': part(pn_fwd_h_out=['DEU'])}
        b = wbox(fwd_cfg=cfg)
        b._status.block('MD6HUB')
        b._status.note_error('MD2OFF', 'timeout', now=NOW - 7 * 3600)
        res = self.ask(b, 'MD5BBS.#BY.DEU.EU')
        self.assertEqual(res['box'], 'MD5BBS')
        self.assertTrue(res['partner'])
        self.assertTrue(res['reason'].startswith('rule_'), res)
        why = {(x['partner'], x['why']) for x in res['blocked']}
        self.assertIn(('MD6HUB', 'held'), why)
        self.assertIn(('MD2OFF', 'down'), why)
        self.assertIn(('MD7BLK', 'h_block'), why)
        self.assertNotIn(res['partner'], {a['partner'] for a in res['alternatives']})
        # MD4HUB takes it; MD6HUB (held), MD2OFF (pn off, down) and MD7BLK (H block) are no alternative
        self.assertEqual(res['alternatives'], [])
        b._status.unblock('MD6HUB')
        res = self.ask(b, 'MD5BBS.#BY.DEU.EU')
        self.assertEqual(res['alternatives'], [{'partner': 'MD6HUB', 'reason': 'reroute', 'arg': ''}])

    def test_no_route_and_bad_address(self, _sys):
        res = self.ask(wbox(fwd_cfg={'MD2OFF': part(pn_fwd=False)}), 'MD5BBS.#BY.DEU.EU')
        self.assertEqual((res['partner'], res['reason']), ('', 'no_route'))
        res = self.ask(wbox(), 'X')
        self.assertEqual(res['reason'], 'bad_address')
        self.assertTrue(res['refused'])

    def test_every_reason_has_a_text(self, _sys):
        for reason in ('direct', 'rule_h', 'rule_bbs', 'rule_call', 'auto_path', 'balance', 'local', 'no_route',
                       'retry', 'bad_address', 'held', 'down', 'h_block', 'call_block', 'bbs_block', 'global_block',
                       'pn_off', 'reroute'):
            for lang in range(11):
                self.assertNotEqual(get_strTab('bbs_rw_' + reason, lang), 'bbs_rw_' + reason, (reason, lang))


class TestFacade(unittest.TestCase):
    def ask(self, bbs, **args):
        from bbs_facade_world import FacadeWorld
        from core.ui_port.queries import QueryRefused
        from bbs import bbs_ui_port_paths  # noqa: F401  (registers the query; 'import bbs.x' would hide the arg)
        world = FacadeWorld(self, bbs, role='operator')
        seen = []
        sub = world.client.subscribe(lambda kind, fields: seen.append(dict(fields)), kinds={'job_done'})
        try:
            job = world.client.query('bbs.route_why_box', **args)
        except QueryRefused as ex:
            return {'ok': False, 'error': str(ex)}
        world.pump()
        sub.drain()
        [got] = [f for f in seen if f['id'] == job]
        return got

    def test_registered_operator_local_slow(self):
        from core.ui_port.queries import QUERIES
        from bbs import bbs_ui_port_paths  # noqa: F401
        q = QUERIES['bbs.route_why_box']
        self.assertEqual((q.role, q.local_only, q.slow), ('operator', True, True))

    def test_answer_and_bad_args(self):
        bbs = mock.MagicMock()
        bbs.route_why_box.side_effect = lambda a: {'at': a, 'box': a.split('.')[0], 'kind': 'pn', 'partner': '',
                                                   'reason': 'no_route', 'refused': '', 'steps': [],
                                                   'alternatives': [], 'blocked': []}
        got = self.ask(bbs, address='md5bbs.#by.deu.eu')
        self.assertTrue(got['ok'], got)
        self.assertEqual(got['result']['at'], 'MD5BBS.#BY.DEU.EU')
        self.assertEqual(leaks.find_secrets(got['result']), [])     # no address key: a network client sees it
        with self.assertLogs('PoPT', 'ERROR'):
            for bad in ('', 'x' * 41, 'MD5 BBS', 'a@b'):
                self.assertFalse(self.ask(bbs, address=bad)['ok'], bad)
        self.assertEqual(bbs.route_why_box.call_count, 1)


if __name__ == '__main__':
    unittest.main()
