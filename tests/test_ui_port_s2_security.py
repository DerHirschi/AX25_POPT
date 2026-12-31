"""
S2 Fern-GUI facade, security review SECURITY>KOORDINATION-250 (R53): M1 events per role and client, M2 client ids
issued by the core, M3 limits per client and lanes, M4 origin as class constant (+ architecture probe), S1 general
error texts for 'net', S2 exact plain types, S3 size limits for 'net', S4 leak scan of every query, S5 audit,
S6 local_only by area. Fake core, no Tk. Calls and addresses are free inventions (MD<n>xxx, RFC 5737).
"""
import enum
import inspect
import os
import re
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import commands, leaks, queries, roles
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.clients import MAX_OPEN_QUERIES, RATE_BURST, ClientRecord, registry
from core.ui_port.commands import COMMANDS, CommandRefused, command, dispatch
from core.ui_port.events import KINDS, UiEvents
from core.ui_port.jobs import NET_JOBS_MAX, JobFailed, JobRunner
from core.ui_port.plain import plain, thaw
from core.ui_port.queries import QUERIES, QueryRefused, run_query
from core.ui_port.roles import KIND_ROLE, LOCAL_KINDS, NOT_FOR_CLIENTS
from tests.log_assert import assert_no_logs
from tests.test_ui_port_s2_facade import SAMPLE_ARGS, Conn, core_only, Rec, fake_core, in_thread, tasker_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# S6: what a network client may send / read. A new entry is a decision with DEV-Security.
NET_COMMANDS = {'alarm.reset', 'chan.bell_ack', 'chan.set_rnr',
                'gui.own_password_set',     # S4: the login's own password with the old one (RECHTE>CORE-9 D)
                # PRIO 108: the QSO of an operator, below admin only its own channels (core/ui_port/net_chan.py)
                # (not the four link setters and conn.comp_set: local only, KOORDINATION 27.12.)
                'chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.linkholder', 'chan.cli_remote',
                'chan.connect',     # PRIO 108 c: only the account's own call, with remote_system (net_chan)
                'converse.user_store_set', 'converse.user_store_del',     # SECURITY>CORE-116: admin, audited
                'ext.carrier_release',      # KOORDINATION R83 N3: admin, audited, Security reads R84
                # SECURITY>CORE-118 (PRIO 112): admin, audited, no remote_system, no step-up
                'linkprobe.request_accept', 'linkprobe.request_reject', 'linkprobe.request_block',
                'linkprobe.unblock', 'linkprobe.known_add', 'linkprobe.known_del', 'linkprobe.status_set',
                # R83 user bug (KOORDINATION release, Security reads R84): the connect dialog's lists, operator
                'newconn.favs_store', 'newconn.history_add', 'newconn.history_del', 'newconn.history_clear',
                'ext.txlock_set',       # KOORDINATION DW-150 (R83 N2): admin, audited, Security reads R84
                # PRIO 184 rest b1 (DEV-GUI, Security release asked over the coordination): operator, as TEXT VAR
                'text.variant_set',
                'pre.set',              # A12 (PRIO 169): operator, net_chan + own connection, own bucket
                'text.sysop_active',    # PRIO 184 rest b2 (Security release asked): operator, idle reset only
                # PRIO 120 / R83 A6 (KOORDINATION>BBS-588/590, Security reads R84): admin, audited
                'bbs.rx_error_delete', 'bbs.route_auto_undo'}
NET_QUERIES = {'channels', 'ports', 'channel',
               'onewire.available', 'onewire.sensors',     # SECURITY>CONFIG-36: read only, operator
               'qso', 'chan.mine',                         # PRIO 108, as above (chan.mine: G1)
               'qso.history_index', 'pre.get',             # A12 (PRIO 169): admin only / net_chan
               'monitor',                                  # A12 (CORE-271): admin, audited, addresses masked
               'converse.user_store',                      # SECURITY>CORE-116: admin
               'ext.carrier',                              # KOORDINATION R83 N3: admin
               'linkprobe.requests', 'linkprobe.known', 'linkprobe.blocked', 'linkprobe.settings',  # SECURITY>CORE-118
               'netrep.list', 'netrep.get',                # SECURITY>BBS-105
               'bbs.mailsrv_state',                        # KOORDINATION>BBS-226 (Security 770): admin, masked
               'rgui.status',                              # GUI-287 (SECURITY via DEV-GUI): calls only for admins
               'ext.gpio_state',                           # SECURITY>DIREWOLF-39 (P182 F6): viewer, no pins
               'gpio.remote_sensors', 'gpio.live',         # KOORDINATION>AUTO-GCV29-FREIGABE: admin, read only
               'stat.qso_colors',                          # GUI-315: viewer, calls and colours only
               'ext.txlock',                               # KOORDINATION DW-150 (R83 N2): admin
               'newconn.lists',                            # R83 user bug (KOORDINATION, Security R84): operator
               'text.variants',                            # PRIO 184 rest b1 (Security release asked): operator
               # PRIO 120 BBS window (KOORDINATION>BBS-588/590, Security reads R84): admin, read only
               'bbs.hold_log', 'bbs.rx_errors', 'bbs.rx_error_read', 'bbs.fwdneg_log'}


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)


class TestM1EventsPerRole(Base):
    def test_every_kind_decided(self):
        self.assertEqual(set(KIND_ROLE) | NOT_FOR_CLIENTS | LOCAL_KINDS, set(KINDS))
        self.assertFalse(set(KIND_ROLE) & NOT_FOR_CLIENTS)
        self.assertFalse((set(KIND_ROLE) | NOT_FOR_CLIENTS) & LOCAL_KINDS)

    def test_aprs_to_clients_in_wire_form(self):
        """ GCV-30 (before: NOT_FOR_CLIENTS until U8d): the packs in the APRS wire form, rx_time tagged """
        got = Rec()
        NetSession(self.core, 'admin').subscribe(got)
        import datetime
        now = datetime.datetime.now()
        self.core.ui_events.publish('aprs_monitor', pack={'from': 'MD2ABC', 'rx_time': now})
        self.core.ui_events.publish('aprs_msg', pack={'from': 'MD2ABC'})
        self.assertEqual([k for k, _f in got.got], ['aprs_monitor', 'aprs_msg'])
        self.assertEqual(got.got[0][1]['pack']['rx_time'], {'__time__': now.timestamp()})

    def test_client_subscription_needs_a_role(self):
        with self.assertRaises(ValueError):
            self.core.ui_events.subscribe(Rec(), client='net1')

    def test_viewer_gets_only_its_kinds(self):
        viewer, admin, tk = Rec(), Rec(), Rec()
        NetSession(self.core, 'viewer').subscribe(viewer)
        NetSession(self.core, 'admin').subscribe(admin)
        self.core.ui_events.subscribe(tk, name='tk')
        ev = self.core.ui_events
        with self.assertLogs('PoPT', 'WARNING'):            # an unknown kind is logged by the bus
            for kind, fields in (('alarm', {'name': 'dx', 'on': True}), ('sysmsg', {'text': 'x', 'target': 'qso'}),
                                 ('prp', {'kind': 'init', 'uid': 'u'}), ('cfg_changed', {'area': 'a', 'version': 1}),
                                 ('save_all', {}), ('made_up', {})):
                ev.publish(kind, **fields)
        self.assertEqual([k for k, _ in viewer.got], ['alarm'])
        # save_all: also to a network admin (S4 core_only, SECURITY>CORE-70 M5)
        self.assertEqual([k for k, _ in admin.got], ['alarm', 'sysmsg', 'prp', 'cfg_changed', 'save_all'])
        self.assertEqual([k for k, _ in tk.got], ['alarm', 'sysmsg', 'prp', 'cfg_changed', 'save_all', 'made_up'])

    def test_kinds_filter_cannot_widen(self):
        got = Rec()
        NetSession(self.core, 'viewer').subscribe(got, kinds={'prp', 'alarm'})
        self.core.ui_events.publish('prp', kind='init', uid='u')
        self.assertEqual(got.got, [])


class TestM2ClientIds(Base):
    def test_ids_are_issued_and_unique(self):
        a, b = LocalClient(self.core), NetSession(self.core, 'viewer')
        self.assertNotEqual(a.client_id, b.client_id)
        self.assertRegex(b.client_id, r'^net\d+$')
        self.assertNotIn('client_id', inspect.signature(LocalClient).parameters)      # not to be chosen
        self.assertNotIn('client_id', inspect.signature(NetSession).parameters)

    def test_foreign_or_wrong_ids_refused(self):
        net = NetSession(self.core, 'operator')
        for origin, role, client in (('local', 'admin', 'local99'), ('local', 'operator', net.client_id),
                                     ('net', 'admin', net.client_id), ('net', 'operator', 'gui1'),
                                     ('net', 'operator', None)):
            with self.subTest(origin=origin, role=role, client=client), self.assertRaises(CommandRefused):
                dispatch(self.core, origin, role, 'chan.set_rnr', {'ch_id': 3, 'on': True}, client=client)
            with self.subTest(query=client), self.assertRaises(QueryRefused):
                run_query(self.core, origin, role, 'channels', client=client)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_closed_client_is_gone(self):
        net = NetSession(self.core, 'operator')
        net.close()
        with self.assertRaises(CommandRefused):
            net.call('chan.set_rnr', ch_id=3, on=True)


class TestM3Limits(Base):
    def test_open_queries_per_client_and_expired_jobs_dropped(self):
        net = NetSession(self.core, 'viewer')
        ran = []
        orig = QUERIES['channel'].fnc
        with mock.patch.object(QUERIES['channel'], 'fnc', side_effect=lambda core, **a: ran.append(1) or orig(core, **a)), \
                mock.patch.object(queries, 'JOB_WAIT_S', 0.02):
            for _ in range(MAX_OPEN_QUERIES):
                with self.assertRaises(queries.QueryTimeout):       # the tasker does not run
                    net.query('channel', ch_id=3)
            # KOORDINATION>CORE-109: a query that gave up frees its place at once, the next one times out as well
            # (the limit itself: test_ui_port_query_async_r66.TestServerLimits)
            self.assertEqual(registry(self.core).get(net.client_id).open_queries, 0)
            with self.assertRaises(queries.QueryTimeout):
                net.query('channel', ch_id=3)
            self.core.ui_jobs.run_fast()                            # the expired jobs are dropped, not run
            self.assertEqual(ran, [])
            self.assertEqual(registry(self.core).get(net.client_id).open_queries, 0)

    def test_rate(self):
        rec = registry(self.core).register('net', 'viewer')
        now = time.monotonic()
        results = [rec.take_rate(now) for _ in range(int(RATE_BURST) + 5)]
        self.assertEqual(results.count(''), int(RATE_BURST))
        self.assertEqual(results[-1], 'too many queries')
        self.assertEqual(rec.take_rate(now + 1.0), '')              # refilled

    def test_snapshot_query_rate_limited(self):
        net = NetSession(self.core, 'viewer')
        with mock.patch.object(ClientRecord, 'take_rate', return_value='too many queries'):
            with self.assertRaises(QueryRefused):
                net.query('channels')

    def test_local_lane_first_and_net_lane_bounded(self):
        jobs = JobRunner(UiEvents())
        order = []
        for i in range(NET_JOBS_MAX):
            self.assertTrue(jobs.submit(f'net{i}', lambda i=i: order.append(f'n{i}'), lane='net'))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(jobs.submit('net_more', lambda: None, lane='net'))
        self.assertTrue(jobs.submit('local', lambda: order.append('local')))      # the sysop keeps room
        jobs.run_fast(budget_s=5)
        self.assertEqual(order[0], 'local')
        with self.assertRaises(ValueError):
            jobs.submit('x', lambda: None, lane='lan')
        jobs.stop(1.0)

    def test_net_commands_in_the_net_lane(self):
        order = []
        net = NetSession(self.core, 'operator')
        loc = LocalClient(self.core)
        with mock.patch.dict(COMMANDS):
            command('t.mark', role='viewer', local_only=False, args={'who': str})(lambda core, who: order.append(who))
            net.call('t.mark', who='net')
            loc.call('t.mark', who='local')
            tasker_round(self.core)
        self.assertEqual(order, ['local', 'net'])


class TestM4Origin(Base):
    def test_origin_is_a_class_constant(self):
        self.assertEqual((LocalClient.origin, NetSession.origin), ('local', 'net'))
        self.assertNotIn('origin', NetSession.__init__.__code__.co_varnames)
        net = NetSession(self.core, 'admin')
        with self.assertRaises(CommandRefused):
            net.call('station.dump', call='MD1ABC')     # REMOTE_SYSTEM: also for an admin from the net (S4, switch off)
        with self.assertRaises(CommandRefused):
            NetSession(self.core, 'operator').call('dx.start')    # local_only for an operator from the net
        with self.assertRaises(ValueError):
            NetSession(self.core, 'root')

    def test_network_code_never_acts_as_local(self):
        """ architecture probe: web/ and network modules never build a LocalClient; only core/ui_port/client.py
        passes origin 'local' to dispatch/run_query """
        bad = []
        local_call = re.compile(r"\b(dispatch|run_query)\([^)]*['\"]local['\"]")
        # SECURITY>KOORDINATION-252 (1, 2): a 'local' record (high rate, save_all) only from LocalClient
        local_register = re.compile(r"\bregister\(\s*['\"]local['\"]")
        remote_dirs = ('web/', 'cli/', 'prp/', 'bbs/')
        for dirpath, dirnames, filenames in os.walk(ROOT):
            dirnames[:] = [d for d in dirnames if d not in {'.git', 'data', 'venv', '.venv', '__pycache__', 'tests',
                                                            'doc'}]
            for fn in filenames:
                if not fn.endswith('.py'):
                    continue
                path = os.path.join(dirpath, fn)
                rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
                with open(path, encoding='utf-8', errors='replace') as f:
                    src = f.read()
                net_module = rel.startswith(remote_dirs) or re.search(r'(^|/)(net|remote)\w*\.py$', rel)
                if net_module and re.search(r'\bLocalClient\b', src):
                    bad.append(f'{rel}: LocalClient')
                if rel != 'core/ui_port/client.py' and local_call.search(src):
                    bad.append(f"{rel}: dispatch/run_query with 'local'")
                if rel != 'core/ui_port/client.py' and local_register.search(src):
                    bad.append(f"{rel}: registers a 'local' client")
        self.assertEqual(bad, [])


class TestS1ErrorTexts(Base):
    """ S1 is off (user decision 29.12., KOORDINATION>CORE-205/206): a network client gets the error text as the
    local user interface, only secret values in it '***' (leaks.error_text) """

    def test_net_command_failure_as_local(self):
        # admin: below admin the net gets WRITE_DENIED for an empty channel before the lookup (R78 F5)
        net, loc = NetSession(self.core, 'admin'), LocalClient(self.core)
        got_net, got_loc = Rec(), Rec()
        net.subscribe(got_net, kinds={'job_done'})
        loc.subscribe(got_loc, kinds={'job_done'})
        with self.assertLogs('PoPT', 'ERROR') as cm:
            net.call('chan.set_rnr', ch_id=9, on=True)              # no connection on channel 9
            loc.call('chan.set_rnr', ch_id=9, on=True)
            tasker_round(self.core)
        self.assertIn('channel 9', got_loc.got[0][1]['error'])
        self.assertEqual(got_net.got[0][1]['error'], got_loc.got[0][1]['error'])
        self.assertTrue(any('channel 9' in line for line in cm.output))     # the detail stays in the local log

    def test_error_text_masks_secret_values(self):
        from core.ui_port import leaks
        cases = (
            (ValueError('password=Geheim1 is too short'), 'ValueError: password=*** is too short'),
            (ValueError("bad pw: 'Geheim 2' for MD1ABC"), "ValueError: bad pw: *** for MD1ABC"),
            (KeyError('api_key=abc123'), "KeyError: 'api_key=***'"),
            (ValueError('db.password: "x y", host 192.0.2.7'), 'ValueError: db.password: ***, host ***'),
            (ValueError('token "t0k3n" expired'), 'ValueError: token *** expired'),
            (OSError('/home/sysop/x: no such file'), 'OSError: /home/sysop/x: no such file'),
            (ValueError('max_buff=12 out of range'), 'ValueError: max_buff=12 out of range'),
            (ValueError("{'pw': 'abc', 'call': 'MD1A'}"), "ValueError: {'pw': ***, 'call': 'MD1A'}"),
            (ValueError('{"secret": "s3", "n": 1}'), 'ValueError: {"secret": ***, "n": 1}'),
            (ValueError('passport 5 ok, spin=3'), 'ValueError: passport 5 ok, spin=3'),
        )
        for ex, want in cases:
            with self.subTest(want):
                self.assertEqual(leaks.error_text(ex), want)
        self.assertEqual(len(leaks.error_text(ValueError('x' * 2000))), leaks.ERROR_TEXT_MAX)

    def test_error_text_addresses_only_with_a_gate(self):
        """ SECURITY>CORE-162: without a gate (no standing, no reveal) addresses and host names '***' """
        from core.ui_port import leaks
        cases = (
            (ConnectionRefusedError(111, '203.0.113.7:10093'), 'ConnectionRefusedError: [Errno 111] ***'),
            (OSError('gw.example.org nicht erreichbar'), 'OSError: *** nicht erreichbar'),
            (OSError('[2001:db8::7]:10093 down, net 198.51.100.0/24'), 'OSError: *** down, net ***'),
            (OSError('/home/sysop/x.txt: no such file'), 'OSError: /home/sysop/x.txt: no such file'),
            (ValueError('12:30:45 at 999.1.1.1'), 'ValueError: 12:30:45 at 999.1.1.1'),
            # SECURITY>CORE-169 KANN: file names are no host names (FILE_EXTS), paths are allowed (user)
            (FileNotFoundError(2, 'No such file', 'data/back_route.json'),
             "FileNotFoundError: [Errno 2] No such file: 'data/back_route.json'"),
            (OSError('popt_cfg.popt, user.db, main.py, a.txt, popt.log: locked'),
             'OSError: popt_cfg.popt, user.db, main.py, a.txt, popt.log: locked'),
            (OSError('mail.example.org/back.json'), 'OSError: ***/back.json'),
        )
        for ex, want in cases:
            with self.subTest(want):
                self.assertEqual(leaks.error_text(ex), want)
                self.assertEqual(leaks.error_text(ex, plain=True), f'{type(ex).__name__}: {ex}')
        self.assertEqual(leaks.error_text(ValueError("b'pw=Geheim1' at 192.0.2.7"), plain=True),
                         "ValueError: b'pw=***' at 192.0.2.7")       # the secret stays masked with a gate

    def test_answer_plain_with_a_gate(self):
        """ gui.error_addresses_plain off: addresses '***' without a gate, plain with one """
        from core.ui_port import net_admin
        off = mock.patch.object(net_admin, 'error_addresses_plain', return_value=False)
        off.start()
        self.addCleanup(off.stop)
        boom = mock.Mock(side_effect=OSError('203.0.113.7:10093 refused'))
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            queries._answer('net', 's1-a', boom)
        self.assertEqual(str(cm.exception), 'OSError: *** refused')
        gate = mock.Mock(out=lambda v: v)
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            queries._answer('net', 's1-b', boom, gate)
        self.assertEqual(str(cm.exception), 'OSError: 203.0.113.7:10093 refused')
        run = commands._net_guard('s1-c', boom)
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            run()
        self.assertEqual(str(cm.exception), 'OSError: *** refused')
        run = commands._net_guard('s1-d', boom, plain=True)
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            run()
        self.assertEqual(str(cm.exception), 'OSError: 203.0.113.7:10093 refused')

    def test_addresses_plain_by_default(self):
        """ KOORDINATION>CORE-216 (user decision): the switch gui.error_addresses_plain is on by default - the
        addresses stay, also without a gate; secrets stay '***' """
        from core.ui_port import net_admin
        boom = mock.Mock(side_effect=OSError('pw=Geheim1 at 203.0.113.7:10093'))
        with mock.patch.object(net_admin, 'error_addresses_plain', return_value=True):
            with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
                queries._answer('net', 's1-e', boom)
            self.assertEqual(str(cm.exception), 'OSError: pw=*** at 203.0.113.7:10093')
            with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
                commands._net_guard('s1-f', boom)()
            self.assertEqual(str(cm.exception), 'OSError: pw=*** at 203.0.113.7:10093')

    def test_the_switch(self):
        from cfg.web_cfg import getNew_web_area_cfg
        from core.ui_port import net_admin
        self.assertIs(getNew_web_area_cfg('gui')['error_addresses_plain'], True)
        key = 'error_addresses_plain'
        for gui, want in (({}, True), ({key: True}, True), ({key: False}, False), ({key: 0}, True)):
            with self.subTest(gui=gui), mock.patch('cfg.popt_config.POPT_CFG') as cfg:
                cfg.get_web_cfg.return_value = {'gui': gui}
                self.assertIs(net_admin.error_addresses_plain(), want)
        with mock.patch('cfg.popt_config.POPT_CFG') as cfg, self.assertLogs('PoPT', 'WARNING'):
            cfg.get_web_cfg.side_effect = OSError('x')
            self.assertIs(net_admin.error_addresses_plain(), False)           # a read error: masked

    def test_the_switch_from_the_net_is_remote_system(self):
        from core.ui_port import net_admin
        self.assertEqual(net_admin.gui_change({'error_addresses_plain': True}, {'error_addresses_plain': False}),
                         net_admin.REMOTE_SYSTEM_TEXT)
        self.assertEqual(net_admin.gui_change({}, {'error_addresses_plain': False}), net_admin.REMOTE_SYSTEM_TEXT)
        self.assertEqual(net_admin.gui_change({'error_addresses_plain': False}, {'error_addresses_plain': False}), '')
        self.assertEqual(net_admin.web_widened({'gui': {'error_addresses_plain': True}},
                                               {'gui': {'error_addresses_plain': False}}), [])

    def test_error_text_of_a_broken_str(self):
        from core.ui_port import leaks

        class Bad(Exception):
            def __str__(self):
                raise RuntimeError('no')
        self.assertEqual(leaks.error_text(Bad()), 'Bad')

    def test_net_query_failure_as_local(self):
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_all_connections = mock.Mock(side_effect=OSError('/home/sysop/secret path'))
        net = NetSession(self.core, 'viewer')
        with self.assertLogs('PoPT', 'ERROR'), self.assertRaises(JobFailed) as cm:
            net.query('channel', ch_id=3)
        self.assertEqual(str(cm.exception), 'OSError: /home/sysop/secret path')
        with self.assertRaises(OSError):
            LocalClient(self.core).query('channel', ch_id=3)        # the local sysop sees it

    def test_base_exception_not_raised_in_the_caller(self):
        self.core.get_all_connections = mock.Mock(side_effect=KeyboardInterrupt)
        loc = LocalClient(self.core)
        th, box = in_thread(lambda: loc.query('channel', ch_id=3))
        end = time.monotonic() + 2
        while th.is_alive() and time.monotonic() < end:
            try:
                self.core.ui_jobs.run_fast()
            except KeyboardInterrupt:
                pass
            time.sleep(0.005)
        th.join(2)
        self.assertIsInstance(box.get('error'), QueryRefused)


class TestS2ExactTypes(unittest.TestCase):
    def test_subclasses_refused(self):
        class Num(enum.IntEnum):
            A = 1

        class Text(str):
            pass
        for bad in (Num.A, Text('x'), {'k': Num.A}, {Text('k'): 1}):
            with self.subTest(bad=repr(bad)), self.assertRaises(TypeError):
                plain(bad)


class TestS3Sizes(Base):
    def test_net_limits_local_not(self):
        with mock.patch.dict(COMMANDS):
            command('t.any', role='viewer', local_only=False, args={'v': object})(lambda core, v: None)
            net, loc = NetSession(self.core, 'viewer'), LocalClient(self.core)
            deep = 'x'
            for _ in range(commands.NET_MAX_DEPTH + 2):
                deep = [deep]
            for bad in ('x' * (commands.NET_MAX_STR + 1), list(range(commands.NET_MAX_ITEMS + 1)), deep,
                        ['y' * 4000] * 20):
                with self.subTest(size=len(str(bad))), self.assertRaises(CommandRefused):
                    net.call('t.any', v=bad)
                self.assertGreater(loc.call('t.any', v=bad), 0)
                tasker_round(self.core)


class TestS4Leaks(Base):
    def test_hierarchical_bbs_address_is_no_host_name(self):
        """ USERDB>CORE-12: the region part after '#' of a BBS address is radio data; a flat one stays a host """
        self.assertEqual(leaks.find_secrets({'prmail': 'MD3OPS@MD4BBS.#XX.DEU.EU',
                                             'r': 'R:261224/1600z @:MD4BBS.#XX.DEU.EU [Test] #12'}), [])
        self.assertEqual(leaks.find_secrets({'prmail': 'MD3OPS@mail.example.org'}), [('prmail', 'host name')])
        self.assertEqual(leaks.find_secrets({'x': 'see mail.example.org #XX.DEU.EU'}), [('x', 'host name')])

    def test_file_names_are_no_host_names(self):
        """ KOORDINATION>CORE-75 (BBS>CORE-15): received file names under a file name key are free """
        free = {'name83': 'DATEI.7PL', 'file_name': 'logbook.adi', 'files': ['a.adi', 'MD2ABC.7pl'],
                'rows': [{'file': 'qso.adif'}], 'attach_file': 'x.y',
                'unpacked_files': ['logbook_zip/a.adi', 'logbook_zip/sub dir/b.adi']}    # BBS>CORE-19
        self.assertEqual(leaks.find_secrets(free), [])
        for path in ('mail.example.org/x.adi', '../mail.example.org', '/srv/mail.example.org',
                     'a/../mail.example.org', 'C:x/mail.example.org', 'a.b/mail.example.org'):
            with self.subTest(path):                   # not a plain file below a folder: still a host name
                self.assertEqual(leaks.find_secrets({'files': [path]}), [('files[0]', 'host name')])
        still = {'name': 'logbook.adi', 'file': '192.0.2.7', 'file_name': 'mail.example.org/x.adi',
                 'files': {'x': 'logbook.adi'}, 'path': 'pop.example.org', 'filed': 'logbook.adi'}
        self.assertEqual(sorted(leaks.find_secrets(still)),
                         [('file', 'IPv4 address'), ('file_name', 'host name'), ('filed', 'host name'),
                          ('files.x', 'host name'), ('name', 'host name'), ('path', 'host name')])

    def test_scanner(self):
        found = leaks.find_secrets({'web': {'password': 'x', 'host': '192.0.2.7', 'list': ['2001:db8::1']},
                                    'call': 'MD1XYZ', 'api_key': 'k', 'keys': 3, 'version': '2.127.69'})
        self.assertEqual(sorted(p for p, _ in found), ['api_key', 'web.host', 'web.host', 'web.list[0]',
                                                       'web.password'])     # web.host: the key and the value
        self.assertEqual(leaks.redact({'pw': 'x', 'a': {'token': 'y', 'b': 1}}), {'pw': '***', 'a': {'token': '***',
                                                                                                      'b': 1}})

    def test_no_query_below_admin_leaks(self):
        """ every query a network client below admin may run, with sample data: nothing that looks secret """
        self.core.ui_tasker_thread = threading.current_thread()
        tasker_round(self.core)
        for name, q in core_only(QUERIES).items():
            if q.local_only or q.role == 'admin':
                continue
            with self.subTest(name):
                net = NetSession(self.core, q.role)
                if name in ('qso', 'pre.get'):      # PRIO 108 / A12: no own connection, no channel at all
                    from core.ui_port.jobs import JobFailed
                    with self.assertRaisesRegex(JobFailed, 'channel not readable'):
                        net.query(name, **{a: SAMPLE_ARGS[a] for a in q.args})
                    continue
                value = net.query(name, **{a: SAMPLE_ARGS[a] for a in q.args})
                self.assertEqual(leaks.find_secrets(thaw(value)), [])


class TestS5Audit(Base):
    def test_net_commands_audited_redacted(self):
        seen = []
        commands.set_audit_hook(lambda *a: seen.append(a))
        self.addCleanup(commands.set_audit_hook, None)
        with mock.patch.dict(COMMANDS):
            command('t.login', role='viewer', local_only=False, args={'user': str, 'password': str})(lambda core, **a: None)
            net = NetSession(self.core, 'viewer')
            net.call('t.login', user='MD2ABC', password='geheim')
            LocalClient(self.core).call('t.login', user='MD2ABC', password='geheim')
        self.assertEqual(seen, [(net.client_id, 'viewer', 't.login', {'user': 'MD2ABC', 'password': '***'})])

    def test_refused_net_commands_logged(self):
        from cfg.log_helpers import Throttle
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)
        net = NetSession(self.core, 'viewer')
        with self.assertLogs('PoPT', 'WARNING') as cm, self.assertRaises(CommandRefused):
            net.call('chan.set_rnr', ch_id=3, on=True)
        self.assertIn(net.client_id, cm.output[0])

    def test_default_hook_logs(self):
        net = NetSession(self.core, 'operator')
        with self.assertLogs('PoPT', 'INFO') as cm:
            net.call('alarm.reset', name='dx')
        self.assertTrue(any('UI audit' in line and 'alarm.reset' in line for line in cm.output))


class TestS6LocalOnly(unittest.TestCase):
    def test_net_lists(self):
        # every area module registered (CONFIG-90): alone, this test saw only what other tests had imported
        from core.ui_port import areas
        areas.load()
        self.assertEqual({m: e for m, e in areas._loaded.items() if e}, {})     # none failed to load
        self.assertEqual({n for n, c in COMMANDS.items() if not c.local_only}, NET_COMMANDS)
        self.assertEqual({n for n, q in QUERIES.items() if not q.local_only}, NET_QUERIES)

    def test_qso_colors_every_role(self):
        # KOORDINATION>GUI-318: the remote QSO window colours (GUI-315) - viewer level, so all three roles read them
        from core.ui_port import areas
        areas.load()
        q = QUERIES['stat.qso_colors']
        self.assertEqual((q.role, q.local_only), ('viewer', False))
        self.assertEqual([r for r in ('viewer', 'operator', 'admin') if roles.rank(r) >= roles.rank(q.role)],
                         ['viewer', 'operator', 'admin'])

    def test_restricted_areas(self):
        with mock.patch.dict(COMMANDS):
            for prefix in commands.LOCAL_ONLY_PREFIXES:
                with self.subTest(prefix):
                    command(prefix + 'x')(lambda core: None)
                    self.assertTrue(COMMANDS[prefix + 'x'].local_only)
                    with self.assertRaises(ValueError):
                        command(prefix + 'y', local_only=False)(lambda core: None)
        for name in ('cfg.get', 'cfg.set', 'cfg.save'):
            self.assertTrue((QUERIES.get(name) or COMMANDS.get(name)).local_only, name)


class TestR53Recheck(Base):
    """ SECURITY>KOORDINATION-251 (recheck of 25c9e843b): M5 and SOLL 1-5 """

    def test_m5_net_commands_cost_rate(self):
        net = NetSession(self.core, 'operator')
        accepted = 0
        with self.assertLogs('PoPT', 'INFO'):
            for _ in range(int(RATE_BURST) + 10):
                try:
                    net.call('chan.bell_ack', ch_id=3)
                    accepted += 1
                except CommandRefused as ex:
                    self.assertIn('too many', str(ex))
                self.core.ui_jobs.run_fast()
        self.assertLessEqual(accepted, int(RATE_BURST) + 1)
        loc = LocalClient(self.core)
        for _ in range(int(RATE_BURST) + 10):                     # the local sysop has no rate
            loc.call('chan.bell_ack', ch_id=3)
            self.core.ui_jobs.run_fast()

    def test_s1_client_events_are_plain_copies(self):
        got = Rec()
        NetSession(self.core, 'viewer').subscribe(got)
        fields = {'name': 'dx', 'on': True}
        th, _ = in_thread(lambda: self.core.ui_events.publish('alarm', **fields))
        th.join(5)
        fields['on'] = False                                      # the publisher changes its dict afterwards
        for sub in self.core.ui_events.subscribers():
            if sub.owner is threading.current_thread():
                sub.drain()
        self.assertEqual(got.got, [('alarm', {'name': 'dx', 'on': True})])
        with self.assertLogs('PoPT', 'ERROR'):
            self.core.ui_events.publish('alarm', name='dx', on=True, conn=Conn(3))   # a live object: not delivered
        self.assertEqual(len(got.got), 1)

    def test_s2_wire_refuses_nan_depth_size_and_bad_int_keys(self):
        from core.ui_port import wire
        for text in ('{"a": NaN}', '[Infinity]', '-Infinity', '[' * (wire.MAX_DEPTH + 1) + ']' * (wire.MAX_DEPTH + 1),
                     '{"__int_keys__": [[[1], 1]]}', '{"__int_keys__": [[true, 1]]}', 'x' * 10,
                     '"' + 'x' * wire.MAX_TEXT_BYTES + '"', b'\xff', 5):
            with self.subTest(text=repr(text)[:40]), self.assertRaises(ValueError):
                wire.loads(text)
        deep_text = '{"a": "' + '[' * 100 + '"}'                    # brackets in a string are text
        self.assertEqual(wire.loads(deep_text), {'a': '[' * 100})
        self.assertEqual(wire.loads(b'{"__int_keys__": [[3, "x"]]}'), {3: 'x'})

    def test_s3_audit_with_any_client_value(self):
        from cfg.log_helpers import Throttle
        p = mock.patch('cfg.log_helpers._THROTTLE', Throttle(interval=60))
        p.start()
        self.addCleanup(p.stop)
        for bad in (['net1'], {'a': 1}, b'net1', 'x' * 500 + '\n\x00'):
            with self.subTest(bad=repr(bad)[:20]), self.assertLogs('PoPT', 'WARNING') as cm, \
                    self.assertRaises(CommandRefused):
                dispatch(self.core, 'net', 'admin', 'x' * 300, {}, client=bad)
            self.assertLess(len(cm.output[0]), 400)
            self.assertNotIn('\x00', cm.output[0])

    def test_s4_host_names_in_the_leak_scan(self):
        found = leaks.find_secrets({'link': 'db0xyz.ampr.org', 'peer': 'node.example.net:10093', 'me': 'localhost',
                                    'file': 'popt_cfg.popt', 'call': 'MD1XYZ', 'ver': '2.127.69'})
        self.assertEqual(sorted(p for p, _ in found), ['link', 'me', 'peer'])


class TestR54LocalOrigin(Base):
    """ SECURITY>KOORDINATION-252: the rate and save_all for origin 'local', bound to what the registry issued """

    def test_local_rate_high_but_bounded(self):
        from core.ui_port.clients import LOCAL_RATE_BURST
        loc = registry(self.core).register('local', 'admin')
        net = registry(self.core).register('net', 'admin')
        now = time.monotonic()
        self.assertEqual([loc.take_rate(now) for _ in range(int(LOCAL_RATE_BURST))].count(''), int(LOCAL_RATE_BURST))
        self.assertEqual(loc.take_rate(now), 'too many queries')            # still a limit
        self.assertEqual([net.take_rate(now) for _ in range(int(RATE_BURST) + 5)].count(''), int(RATE_BURST))
        self.assertGreater(LOCAL_RATE_BURST, RATE_BURST * 5)

    def test_local_window_polls_without_refusal(self):
        """ a window polling snapshots at the Tk rate and sending commands is not refused; the queue still
            folds a waiting job of the same name """
        loc = LocalClient(self.core)
        self.core.ui_tasker_thread = threading.current_thread()
        tasker_round(self.core)
        for _ in range(150):
            loc.query('channels')
        self.assertGreater(loc.call('chan.bell_ack', ch_id=3), 0)
        with self.assertRaises(CommandRefused):                   # the queue: one waiting job per name
            loc.call('chan.bell_ack', ch_id=3)
        self.core.ui_jobs.run_fast()
        self.assertGreater(loc.call('chan.bell_ack', ch_id=3), 0)

    def test_net_stays_at_the_net_rate(self):
        net = NetSession(self.core, 'viewer')
        self.core.ui_tasker_thread = threading.current_thread()
        tasker_round(self.core)
        refused = 0
        for _ in range(int(RATE_BURST) + 10):
            try:
                net.query('channels')
            except QueryRefused:
                refused += 1
        self.assertGreaterEqual(refused, 9)

    def test_save_all_only_to_local(self):
        loc_got, net_got = Rec(), Rec()
        LocalClient(self.core, role='viewer').subscribe(loc_got)
        NetSession(self.core, 'operator').subscribe(net_got)      # a network admin gets it (S4 core_only, M5)
        self.core.ui_events.publish('save_all')
        self.assertEqual([k for k, _ in loc_got.got], ['save_all'])
        self.assertEqual(net_got.got, [])

    def test_origin_is_the_registry_s(self):
        """ a subscription with origin 'local' but a net client id: the client's subscribe takes the record's """
        net = NetSession(self.core, 'admin')
        got = Rec()
        net.subscribe(got)
        sub = self.core.ui_events.subscribers()[-1]
        self.assertEqual(sub.origin, 'net')
        self.assertFalse(roles.may_receive('operator', 'save_all', 'net'))
        self.assertTrue(roles.may_receive('viewer', 'save_all', 'local'))
        self.assertFalse(roles.may_receive('operator', 'save_all'))          # default: net

    def test_address_keys_found_and_redacted(self):
        found = leaks.find_secrets({'axip_addr': 'x', 'host': 'y', 'telnet_port': 1, 'ip': 'z', 'call': 'MD1XYZ',
                                    'tcp_port_count': 2, 'ship': 1})
        self.assertEqual(sorted(p for p, _ in found), ['axip_addr', 'host', 'ip', 'telnet_port'])
        self.assertEqual(leaks.redact({'host': 'y', 'n': 1}), {'host': '***', 'n': 1})
        for text in ('x.y.cloud', 'node.example.dev', 'a.xyz'):
            self.assertTrue(leaks.find_secrets(text), text)
        for text in ('popt_cfg.popt', 'see x.txt', 'MD1XYZ', '2.127.69'):
            self.assertFalse(leaks.find_secrets(text), text)


if __name__ == '__main__':
    unittest.main()
