"""PRIO 112 (doc/protokolle/linkprobe_lmin.md 3.4, 6): the facade linkprobe.* (core/link_probe_ui_port.py), classes
SECURITY>CORE-118: role admin, also over the net, no remote_system, no step-up, audited, strict arguments."""
import os
import tempfile
import unittest
from unittest import mock

import core.link_probe_ui_port as F
from core import link_probe as lpm
from core import link_probe_proto as lp
from core.link_probe import LinkProbe
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.commands import CommandRefused, check
from core.ui_port.jobs import JobFailed
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

NAMES_Q = ('linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings')
NAMES_C = ('linkprobe.request_accept', 'linkprobe.request_reject', 'linkprobe.request_block', 'linkprobe.unblock',
           'linkprobe.known_add', 'linkprobe.known_del', 'linkprobe.status_set')
SAMPLE = {'call': 'MD1ABC-15', 'port_id': 1, 'on': True}


def _store(case, audit=None):
    case._dir = tempfile.TemporaryDirectory()
    case.addCleanup(case._dir.cleanup)
    store = LinkProbe(os.path.join(case._dir.name, lpm.FILE_NAME))
    audit = audit if audit is not None else []
    for target, name, value in ((F, '_store', lambda: store), (F, '_ports', lambda: {0, 1, 2}),
                                (lpm, '_audit', lambda action, call='', **d: audit.append((action, call, d)))):
        p = mock.patch.object(target, name, value)
        p.start()
        case.addCleanup(p.stop)
    return store


class TestContract(AreaContract, unittest.TestCase):
    MODULE = 'core.link_probe_ui_port'
    AREA = 'linkprobe'
    SAMPLE_ARGS = SAMPLE

    def make_core(self):
        _store(self)
        return fake_core()


class TestClasses(unittest.TestCase):
    def test_admin_and_open_to_the_net(self):
        for table, names in ((QUERIES, NAMES_Q), (COMMANDS, NAMES_C)):
            for name in names:
                with self.subTest(name):
                    self.assertEqual(table[name].role, 'admin')
                    self.assertFalse(table[name].local_only)

    def test_operator_refused_admin_passes_also_from_the_net(self):
        for name in NAMES_C:
            args = {k: SAMPLE[k] for k in COMMANDS[name].args}
            with self.subTest(name):
                for origin in ('local', 'net'):
                    with self.assertRaises(CommandRefused):
                        check(origin, 'operator', name, args)
                    check(origin, 'admin', name, args)          # counter-check

    def test_routing_link_put_stays_local(self):
        import core.routing.routing_ui_port  # noqa: F401 - registers routing.*
        self.assertTrue(COMMANDS['routing.link_put'].local_only)


class TestCommands(unittest.TestCase):
    def setUp(self):
        self.audit = []
        self.store = _store(self, self.audit)
        self.core = fake_core()

    def run_c(self, name, **args):
        return COMMANDS[name].fnc(self.core, client=None, **args)

    def run_q(self, name, **args):
        return QUERIES[name].fnc(self.core, **args)

    def _request(self, call='MD1ABC-15'):
        from tests.test_linkprobe_receiver_p112 import fake_conn
        with mock.patch.object(LinkProbe, '_call_blocked', staticmethod(lambda conn: False)):
            base = call.split('-')[0]
            self.assertEqual(self.store.first_line(fake_conn(call=call), lp.req_line(base, call, 180)), 'req')

    def test_accept_gives_the_request_for_a_counter_link(self):
        self._request()
        rows = self.run_q('linkprobe.requests')
        self.assertEqual([(r['call'], r['port_id'], r['mess']) for r in rows], [('MD1ABC-15', 1, 180)])
        with self.assertRaises(JobFailed):
            self.run_c('linkprobe.request_accept', call='MD1ABC-15', port_id=2)     # another port
        with self.assertRaises(JobFailed):
            self.run_c('linkprobe.request_accept', call='MD1ABC-14', port_id=1)     # another SSID
        req = self.run_c('linkprobe.request_accept', call='MD1ABC-15', port_id=1)
        self.assertEqual((req['call'], req['port_id']), ('MD1ABC-15', 1))
        self.assertEqual([(k['call'], k['port_id']) for k in self.run_q('linkprobe.known')], [('MD1ABC-15', 1)])
        with self.assertRaises(JobFailed):
            self.run_c('linkprobe.request_accept', call='MD1ABC-15', port_id=1)
        self.assertEqual(self.run_q('linkprobe.requests'), [])
        accept = [d for a, _c, d in self.audit if a == 'linkprobe_request_accept']
        self.assertEqual(accept, [{'port_id': 1, 'by': 'local'}])

    def test_accept_adds_no_routing_link(self):
        self._request()
        with mock.patch('core.routing.routing_ui_port._link_put') as link_put:
            self.run_c('linkprobe.request_accept', call='MD1ABC-15', port_id=1)
        link_put.assert_not_called()

    def test_reject_and_block_only_an_open_request(self):
        for name in ('linkprobe.request_reject', 'linkprobe.request_block'):
            with self.subTest(name):
                with self.assertRaises(JobFailed):
                    self.run_c(name, call='MD1ABC-15', port_id=1)
        self._request()
        self.assertTrue(self.run_c('linkprobe.request_reject', call='MD1ABC-15', port_id=1))
        self.store._rejected.clear()
        self._request()
        self.assertTrue(self.run_c('linkprobe.request_block', call='MD1ABC-15', port_id=1))
        self.assertEqual([b['call'] for b in self.run_q('linkprobe.blocked')], ['MD1ABC'])
        self.assertTrue(self.run_c('linkprobe.unblock', call='MD1ABC'))
        self.assertEqual(self.run_q('linkprobe.blocked'), [])
        with self.assertRaises(JobFailed):
            self.run_c('linkprobe.unblock', call='MD1ABC')

    def test_block_with_a_full_block_list(self):
        """ SECURITY>CORE-119 KANN: a clear reason, the request stays open """
        self._request()
        self.store._blocked.update({f'MD9A{i:02d}': 4e9 for i in range(lpm.BLOCKED_MAX)})
        with self.assertRaises(JobFailed) as cm:
            self.run_c('linkprobe.request_block', call='MD1ABC-15', port_id=1)
        self.assertIn('block list full', str(cm.exception))
        self.assertEqual([r['call'] for r in self.run_q('linkprobe.requests')], ['MD1ABC-15'])

    def test_known_by_hand_and_status(self):
        self.assertTrue(self.run_c('linkprobe.known_add', call='MD1ABC-15', port_id=1))
        self.assertFalse(self.run_c('linkprobe.known_add', call='MD1ABC-15', port_id=1))
        self.assertTrue(self.run_c('linkprobe.known_del', call='MD1ABC-15', port_id=1))
        with self.assertRaises(JobFailed):
            self.run_c('linkprobe.known_del', call='MD1ABC-15', port_id=1)
        self.assertFalse(self.run_c('linkprobe.status_set', on=False))
        self.assertFalse(self.run_q('linkprobe.settings')['status_on'])
        self.assertEqual(self.run_q('linkprobe.settings')['requests_max'], lpm.REQ_MAX)
        self.assertEqual([a for a, _c, _d in self.audit],
                         ['linkprobe_known_add', 'linkprobe_known_del', 'linkprobe_status_set'])

    def test_arguments_strict(self):
        for name, args in (('linkprobe.known_add', dict(call='M', port_id=1)),
                           ('linkprobe.known_add', dict(call='MD1ABC-16', port_id=1)),
                           ('linkprobe.known_add', dict(call='md1abc-15', port_id=1)),
                           ('linkprobe.known_add', dict(call=' MD1ABC', port_id=1)),
                           ('linkprobe.known_add', dict(call='MD1ABC-0', port_id=1)),
                           ('linkprobe.known_add', dict(call='MD1ABC', port_id=7)),           # no such port
                           ('linkprobe.known_add', dict(call='MD1ABC', port_id=True)),
                           ('linkprobe.request_block', dict(call='MD1 ABC', port_id=1)),
                           ('linkprobe.request_accept', dict(call='', port_id=1)),
                           ('linkprobe.status_set', dict(on=1))):
            with self.subTest(name=name, args=args):
                with self.assertRaises(ValueError):
                    self.run_c(name, **args)
        self.assertEqual(self.run_q('linkprobe.known'), [])

    def test_by_names_the_account(self):
        from types import SimpleNamespace
        reg = SimpleNamespace(get=lambda cid: SimpleNamespace(origin='net', account='MD2XYZ') if cid == 'c1' else None)
        with mock.patch('core.ui_port.clients.registry', lambda core: reg):
            COMMANDS['linkprobe.known_add'].fnc(self.core, client='c1', call='MD1ABC-15', port_id=1)
            COMMANDS['linkprobe.known_del'].fnc(self.core, client='c2', call='MD1ABC-15', port_id=1)
        self.assertEqual([d['by'] for _a, _c, d in self.audit], ['net:MD2XYZ', 'local'])


if __name__ == '__main__':
    unittest.main()
