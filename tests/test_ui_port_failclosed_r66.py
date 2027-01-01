"""
R66 order 0 (fern_gui.md SOLL 5, SECURITY>CORE-40 MUSS): fail-closed defaults of the S2 facade.

  * a command without a role is admin;
  * local_only=None means local only for commands, queries and snapshots alike; only an explicit local_only=False
    reaches the network (never in the areas of LOCAL_ONLY_PREFIXES);
  * against the real registry (core/ui_port and every area module): a viewer is refused every command and query
    above viewer, from 'local' and from 'net', before anything runs; the names open to the network are frozen
    (ratchet: a new one needs DEV-Security and a change here).
"""
import importlib
import pkgutil
import unittest

import core.ui_port as ui_port
from core.ui_port import areas, commands, queries
from core.ui_port.commands import COMMANDS, CommandRefused, check
from core.ui_port.queries import QUERIES, SNAPSHOTS, QueryRefused, run_query
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.roles import rank
from test_ui_port_s2_facade import fake_core

# SECURITY>CORE-40: the names a network client may reach today (8). Grows only with a release of DEV-Security.
NET_NAMES = frozenset((
    'alarm.reset', 'chan.bell_ack', 'chan.set_rnr',         # commands, operator
    'channels', 'ports',                                    # snapshots, viewer (net variants: fern_gui.md O7)
    'channel',                                              # query, viewer
    'onewire.available', 'onewire.sensors',                 # queries, operator (SECURITY>CONFIG-36)
    'gui.own_password_set',     # command, viewer: the login's own password with the old one (S4, RECHTE>CORE-9 D)
    # PRIO 108 (N196, SECURITY>CORE-106): the QSO of an operator - below admin only its own channels (net_chan)
    # (the four link setters and conn.comp_set stay local only: grey in the remote GUI, KOORDINATION 27.12.)
    'chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.linkholder', 'chan.cli_remote',   # commands, operator
    'qso',                                                  # query, operator
    'qso.history_index',                                    # A12 (PRIO 169, F2): query, admin only
    'monitor',                  # A12 (KOORDINATION>CORE-271, N172): query, admin, audited, addresses masked
    'pre.get', 'pre.set',                                   # A12: operator, net_chan + own connection
    'chan.mine',        # query, viewer: G1, the channels of the PRIO 108 rule (SECURITY>CORE-110)
    'chan.connect',     # command, operator: PRIO 108 c, below admin only the account's call with remote_system
    # SECURITY>CORE-116 (R73): the stored converse nicks / personal texts, admin (N172), audited, no addresses
    'converse.user_store', 'converse.user_store_set', 'converse.user_store_del',
    # SECURITY>CORE-118 (PRIO 112): link requests and known measurers, admin (N172), audited, no addresses
    'linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings',
    'linkprobe.request_accept', 'linkprobe.request_reject', 'linkprobe.request_block', 'linkprobe.unblock',
    'linkprobe.known_add', 'linkprobe.known_del', 'linkprobe.status_set',
    # SECURITY>BBS-105 (NETX S2): the report store, admin, read only, address values masked for the network
    'netrep.list', 'netrep.get',
    # KOORDINATION>BBS-226 (Security 770, P176): the mail server state, admin, read only, addresses masked
    'bbs.mailsrv_state',
    # GUI-287 (KOORDINATION, SECURITY conditions via DEV-GUI): the remote GUI icon, read only, viewer; the login rows
    # (call, role, since) only for an admin by the asker's own client record, no addresses
    'rgui.status',
    # SECURITY>DIREWOLF-39 (P182 F6): the GPIO status without pin numbers, viewer, never a program
    'ext.gpio_state',
    # KOORDINATION R83 N3: the carrier protection's state and the release of a locked port, admin, audited
    # (Security reads R84)
    'ext.carrier', 'ext.carrier_release',
    'gpio.live', 'gpio.remote_sensors',   # snapshot + query, admin, read only (R83 GCV-29, poptGPIO/gpio_ui_port)
    # GUI-315 (user bug, KOORDINATION>CORE-256, Security reads): the own stations' QSO colours only, viewer
    'stat.qso_colors',
    # R83 user bug (KOORDINATION release, DEV-Security reads in R84): the connect dialog's favourites / history of
    # the station, operator (viewer nothing), each entry checked - calls, ports, SSIDs, no secret
    'newconn.lists', 'newconn.favs_store', 'newconn.history_add', 'newconn.history_del', 'newconn.history_clear',
    # KOORDINATION DW-150 (R83 N2): the TX lock rules of the Dire Wolf ports, admin, audited (Security reads R84)
    'ext.txlock', 'ext.txlock_set',
    # PRIO 184 rest b1 (KOORDINATION, sketch DEV-GUI/SKIZZE_P184_REST.md; release of DEV-Security asked before the
    # pick): the active station text variant of an own station, operator, logged and audited, no addresses
    'text.variants', 'text.variant_set',
    # PRIO 184 rest b2 (sketch answer 2: a remote operator or admin counts as there; Security release asked): no
    # arguments, ends an AFK text variant
    'text.sysop_active',
    # PRIO 120 BBS window (cut 1-3, KOORDINATION>BBS-588/590, Security reads R84) and R83 A6: admin, the diagnose
    # tables over the net (hold log, receive errors, FWDNEG steps); deleting a receive error file and undoing an
    # automatic route change audited
    'bbs.hold_log', 'bbs.rx_errors', 'bbs.rx_error_read', 'bbs.rx_error_delete', 'bbs.fwdneg_log',
    'bbs.route_auto_undo',
))
LINKPROBE = tuple(n for n in NET_NAMES if n.startswith('linkprobe.'))
PRIO108 = ('chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.linkholder', 'chan.cli_remote')
NET_ROLES = {'alarm.reset': 'operator', 'chan.bell_ack': 'operator', 'chan.set_rnr': 'operator',
             'ext.carrier': 'admin', 'ext.carrier_release': 'admin',      # KOORDINATION R83 N3
             'gpio.live': 'admin', 'gpio.remote_sensors': 'admin',     # R83 GCV-29 (KOORDINATION 31.12.)
             'channels': 'viewer', 'ports': 'viewer', 'channel': 'viewer',
             'onewire.available': 'operator', 'onewire.sensors': 'operator', 'gui.own_password_set': 'viewer',
             'qso': 'operator', 'qso.history_index': 'admin', 'monitor': 'admin', 'pre.get': 'operator',
             'pre.set': 'operator',
             'chan.connect': 'operator', 'chan.mine': 'viewer', **{n: 'operator' for n in PRIO108},
             'converse.user_store': 'admin', 'converse.user_store_set': 'admin', 'converse.user_store_del': 'admin',
             **{n: 'admin' for n in LINKPROBE}, 'netrep.list': 'admin', 'netrep.get': 'admin',
             'bbs.mailsrv_state': 'admin', 'rgui.status': 'viewer', 'ext.gpio_state': 'viewer',
             'stat.qso_colors': 'viewer', 'text.variants': 'operator', 'text.variant_set': 'operator',
             'ext.txlock': 'admin', 'ext.txlock_set': 'admin',     # KOORDINATION DW-150 (R83 N2)
             **{n: 'operator' for n in NET_NAMES if n.startswith('newconn.')},
             'text.sysop_active': 'operator',
             **{n: 'admin' for n in NET_NAMES if n.startswith(('bbs.hold_log', 'bbs.rx_error', 'bbs.fwdneg_log',
                                                               'bbs.route_auto_undo'))}}


def _load_registry():
    for mod in pkgutil.iter_modules(ui_port.__path__):
        importlib.import_module('core.ui_port.' + mod.name)
    return {name: err for name, err in areas.load().items() if err}


class _Temp:
    """ registers test names and removes them again """

    def __init__(self):
        self.names = []

    def command(self, name, **kw):
        commands.command(name, **kw)(lambda core: None)
        self.names.append(name)
        return COMMANDS[name]

    def query(self, name, **kw):
        queries.query(name, **kw)(lambda core: None)
        self.names.append(name)
        return QUERIES[name]

    def snapshot(self, name, **kw):
        queries.snapshot(name, **kw)(lambda core: {})
        self.names.append(name)
        return QUERIES[name]

    def clear(self):
        for name in self.names:
            COMMANDS.pop(name, None)
            QUERIES.pop(name, None)
            SNAPSHOTS.pop(name, None)


class TestDefaults(unittest.TestCase):
    def setUp(self):
        self.tmp = _Temp()
        self.addCleanup(self.tmp.clear)

    def test_command_without_role_is_admin(self):
        self.assertEqual(self.tmp.command('zztest.norole').role, 'admin')

    def test_command_with_role_keeps_it(self):
        self.assertEqual(self.tmp.command('zztest.oper', role='operator').role, 'operator')

    def test_command_local_only_default_true(self):
        self.assertTrue(self.tmp.command('zztest.c', role='viewer').local_only)

    def test_query_local_only_default_true(self):
        self.assertTrue(self.tmp.query('zztest.q').local_only)

    def test_snapshot_local_only_default_true(self):
        self.assertTrue(self.tmp.snapshot('zztest.s').local_only)

    def test_explicit_false_opens(self):
        self.assertFalse(self.tmp.command('zztest.open', role='viewer', local_only=False).local_only)
        self.assertFalse(self.tmp.query('zztest.qopen', local_only=False).local_only)

    def test_explicit_false_refused_in_local_areas(self):
        for prefix in commands.LOCAL_ONLY_PREFIXES:
            with self.subTest(prefix):
                with self.assertRaises(ValueError):
                    commands.local_only_for(prefix + 'zztest', False)

    def test_default_is_refused_from_net(self):
        self.tmp.command('zztest.netc', role='viewer')
        for role in ('viewer', 'operator'):
            with self.assertRaises(CommandRefused):
                check('net', role, 'zztest.netc', {})
        check('local', 'viewer', 'zztest.netc', {})        # local stays as it was
        check('net', 'admin', 'zztest.netc', {})           # S4 core_only: a network admin, but for net_admin's table

    def test_norole_refused_for_operator_locally(self):
        self.tmp.command('zztest.adm')
        with self.assertRaises(CommandRefused):
            check('local', 'operator', 'zztest.adm', {})
        check('local', 'admin', 'zztest.adm', {})


class TestRealRegistry(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.broken = _load_registry()

    def test_all_area_modules_load(self):
        self.assertEqual(self.broken, {})

    def test_registry_not_empty(self):
        self.assertGreater(len(COMMANDS), 100)
        self.assertGreater(len(QUERIES), 100)

    def test_net_names_frozen(self):
        net = {n for n, c in COMMANDS.items() if not c.local_only} | {n for n, q in QUERIES.items() if not q.local_only}
        self.assertEqual(net, set(NET_NAMES), 'a name open to the network needs DEV-Security (SECURITY>CORE-40)')

    def test_net_roles_frozen(self):
        """ SECURITY>CORE-44 KANN 1: lowering the role of a net name opens it as much as a new name """
        roles = {n: c.role for n, c in COMMANDS.items() if not c.local_only}
        roles.update({n: q.role for n, q in QUERIES.items() if not q.local_only})
        self.assertEqual(roles, NET_ROLES)

    def test_net_names_outside_local_areas(self):
        for name in NET_NAMES:
            self.assertFalse(name.startswith(commands.LOCAL_ONLY_PREFIXES), name)

    def test_every_command_as_viewer(self):
        """ every command above viewer is refused for a viewer, locally and from the net, by its role """
        for name, cmd in sorted(COMMANDS.items()):
            if rank(cmd.role) <= rank('viewer'):
                continue
            for origin in ('local', 'net'):
                with self.subTest(name=name, origin=origin):
                    with self.assertRaises(CommandRefused) as cm:
                        check(origin, 'viewer', name, {})
                    self.assertIn('needs role', str(cm.exception))

    def test_every_command_from_net_as_operator(self):
        """ from the net an operator reaches only the frozen names; a network admin: local_only is open but for
        core/ui_port/net_admin.py (S4 core_only, SECURITY>CORE-70; tests/test_ui_port_net_admin_r69.py) """
        for name, cmd in sorted(COMMANDS.items()):
            if name in NET_NAMES:
                continue
            with self.subTest(name):
                with self.assertRaises(CommandRefused):
                    check('net', 'operator', name, {})

    def test_every_query_as_viewer(self):
        """ every query and snapshot above viewer is refused for a viewer (local client and network session)
        before anything runs """
        core = fake_core()
        clients = [LocalClient(core, role='viewer'), NetSession(core, 'viewer')]
        try:
            for name, q in sorted(QUERIES.items()):
                if rank(q.role) <= rank('viewer'):
                    continue
                for client in clients:
                    with self.subTest(name=name, origin=client.origin):
                        with self.assertRaises(QueryRefused) as cm:
                            run_query(core, client.origin, 'viewer', name, {}, client=client.client_id)
                        self.assertIn('needs role', str(cm.exception))
        finally:
            for client in clients:
                client.close()

    def test_every_query_from_net_as_operator(self):
        core = fake_core()
        client = NetSession(core, 'operator')
        try:
            for name in sorted(QUERIES):
                if name in NET_NAMES:
                    continue
                with self.subTest(name):
                    with self.assertRaises(QueryRefused):
                        run_query(core, 'net', 'operator', name, {}, client=client.client_id)
        finally:
            client.close()

    def test_viewer_commands_listed(self):
        """ the commands a viewer may run at all (locally): a new one shows up here """
        viewer = sorted(n for n, c in COMMANDS.items() if rank(c.role) <= rank('viewer'))
        for name in viewer:
            with self.subTest(name):
                self.assertTrue(COMMANDS[name].local_only or name in NET_NAMES)


if __name__ == '__main__':
    unittest.main()
