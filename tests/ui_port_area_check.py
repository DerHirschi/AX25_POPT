"""
Contract test for an area module of the S2 facade (core/ui_port/REGISTRIEREN.md): the owner of the area derives
his test from AreaContract and says which module, which sample arguments and which fake core.

    class TestMyAreaContract(AreaContract, unittest.TestCase):
        MODULE = 'bbs.bbs_ui_port'
        AREA = 'bbs'
        SAMPLE_ARGS = {'name': 'x.7pl'}
        def make_core(self):          # the fake core with what the handlers read (default: fake_core())
            core = fake_core(); core.get_bbs = lambda: FakeBbs(); return core

What it checks for every query and command the module registers: the name belongs to the area, a docstring, a known
role, local only (a network release is DEV-Security's: NET_RELEASED), the arguments typed; every query answers
plain data that survives the JSON wire; below admin nothing that looks secret.
"""
import importlib
import threading
import time

from core.ui_port import COMMANDS, QUERIES, LocalClient, leaks, wire
from core.ui_port.plain import plain, thaw
from core.ui_port.roles import ROLES
from test_ui_port_s2_facade import fake_core, tasker_round

NET_RELEASED = frozenset((     # names DEV-Security released for the network (S3)
    'onewire.available', 'onewire.sensors',         # SECURITY>CONFIG-36 (read only, operator, cached)
    'converse.user_store', 'converse.user_store_set', 'converse.user_store_del',    # SECURITY>CORE-116 (admin)
    # SECURITY>CORE-118 (PRIO 112, admin, audited)
    'linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings',
    'linkprobe.request_accept', 'linkprobe.request_reject', 'linkprobe.request_block', 'linkprobe.unblock',
    'linkprobe.known_add', 'linkprobe.known_del', 'linkprobe.status_set',
    'netrep.list', 'netrep.get',                    # SECURITY>BBS-105 (NETX S2, admin, address values masked)
    'bbs.mailsrv_state',                            # KOORDINATION>BBS-226 (Security 770, admin, addresses masked)
    'ext.gpio_state',                               # SECURITY>DIREWOLF-39 (P182 F6, viewer, no pins, no program)
    'ext.txlock', 'ext.txlock_set',                 # KOORDINATION DW-150 (R83 N2, admin, audited; Security R84)
    # R83 user bug (KOORDINATION release, Security reads R84): the connect dialog's lists, operator
    'newconn.lists', 'newconn.favs_store', 'newconn.history_add', 'newconn.history_del', 'newconn.history_clear',
    # PRIO 184 rest b (DEV-GUI, sketch answer 2): text variant of the own stations, operator - release by
    # DEV-Security asked before the pick (as in test_ui_port_failclosed_r66 NET_NAMES)
    'text.variants', 'text.variant_set', 'text.sysop_active',
    # KOORDINATION>BBS-588 (P120 diagnostics, admin; rx read / delete audited by file name; Security reads it in R84)
    'bbs.hold_log', 'bbs.rx_errors', 'bbs.rx_error_read', 'bbs.rx_error_delete', 'bbs.fwdneg_log',
    'bbs.route_auto_undo',                          # KOORDINATION>BBS-587 F3 (NETX stage 2, admin, audited)
    'ext.carrier', 'ext.carrier_release',           # KOORDINATION R83 N3 (admin, audited; Security R84)
    'gpio.remote_sensors', 'gpio.live',             # R83 GCV-29 (admin, read only; Security review asked)
    'pre.get', 'pre.set',       # A12 / PRIO 169 (Security review D1-D4, KOORDINATION>CORE-271 picked): operator
))


class AreaContract:
    MODULE = ''
    AREA = ''
    SAMPLE_ARGS = {}

    def make_core(self):
        return fake_core()

    def _names(self, table):
        importlib.import_module(self.MODULE)
        return {n: c for n, c in table.items() if c.fnc.__module__ == self.MODULE}

    def test_module_registers_something(self):
        self.assertTrue(self._names(QUERIES) or self._names(COMMANDS), f'{self.MODULE} registers nothing')

    def test_names_roles_docs_local_only(self):
        for table in (QUERIES, COMMANDS):
            for name, c in self._names(table).items():
                with self.subTest(name):
                    self.assertTrue(name.startswith(self.AREA + '.') or name == self.AREA, name)
                    self.assertRegex(name, r'^[a-z]+\.[a-z][a-z0-9_]*$')        # as core/ui_port's own names
                    self.assertTrue(c.doc, f'{name}: no docstring')
                    self.assertIn(c.role, ROLES)
                    if name not in NET_RELEASED:
                        self.assertTrue(c.local_only, f'{name}: local_only=True until DEV-Security releases it')
                    for arg, spec in c.args.items():
                        typ = spec[0] if isinstance(spec, tuple) else spec
                        self.assertIsInstance(typ, type, f'{name}.{arg}')

    def _slow_result(self, core, client, name, args, timeout: float = 10.0):
        """ a slow query (KOORDINATION>CORE-94): its answer is job_done.result, not what query() returns
        (SECURITY>KOORDINATION-261 M1) - wait for it and check that """
        got = []
        sub = client.subscribe(lambda kind, fields: got.append(fields), kinds={'job_done'})
        try:
            job_id = client.query(name, **args)
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                sub.drain()
                done = [f for f in got if f.get('id') == job_id]
                if done:
                    self.assertTrue(done[0]['ok'], f"{name}: {done[0].get('error')}")
                    return done[0].get('result')
                time.sleep(0.01)
            self.fail(f'{name}: no job_done within {timeout} s')
        finally:
            client.unsubscribe(sub)

    def test_queries_answer_plain_and_wire_data(self):
        core = self.make_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        tasker_round(core)
        client = LocalClient(core)
        for name, q in self._names(QUERIES).items():
            with self.subTest(name):
                missing = [a for a in q.args if a not in self.SAMPLE_ARGS and not isinstance(q.args[a], tuple)]
                self.assertEqual(missing, [], f'{name}: add sample values to SAMPLE_ARGS')
                args = {a: self.SAMPLE_ARGS[a] for a in q.args if a in self.SAMPLE_ARGS}
                if getattr(q, 'slow', False):
                    value = thaw(self._slow_result(core, client, name, args))
                else:
                    value = thaw(client.query(name, **args))
                self.assertEqual(plain(value), value)
                self.assertEqual(wire.loads(wire.dumps(value)), value)
                if q.role != 'admin':
                    self.assertEqual(leaks.find_secrets(value), [], f'{name}: looks secret below admin')
