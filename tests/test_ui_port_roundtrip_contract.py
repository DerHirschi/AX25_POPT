"""
Fern-GUI S2 contract tests (SKIZZE_FERN_GUI §7, DEV-Testwache with DEV-Core): the facade answers the same directly
(LocalClient / NetSession) and through the JSON wire (tests/ui_port_roundtrip.RoundTripClient) - answers, events,
commands, errors and their classes, roles, versions of cfg.set. Plus the M1 type check (no object of ax25/, core/,
bbs/ crosses the facade) and the checksum test (a cfg.get answer is a copy, DEV-Core S2).

Fake core from tests/test_ui_port_s2_facade (no Tk). Calls MD<n>xxx, addresses RFC 5737, ports 10093+n.
"""
import hashlib
import threading
import time
import unittest
from types import MappingProxyType
from unittest import mock

from core.ui_port import commands, queries
from core.ui_port.client import LocalClient, NetSession
from core.ui_port.clients import MAX_OPEN_QUERIES, registry
from core.ui_port.commands import NET_MAX_STR, CommandRefused
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from core.ui_port.queries import QUERIES, QueryRefused, QueryTimeout
from tests.log_assert import assert_no_logs
from tests.test_ui_port_s2_facade import Conn, FakeCfg, Rec, fake_core, tasker_round
from tests.ui_port_roundtrip import RoundTripClient

FOREIGN_PREFIXES = ('ax25', 'core', 'bbs')
SCALARS = (type(None), bool, int, float, str)
JSON_CONTAINERS = (dict, list)


def foreign(value, path='$', frozen_ok=True) -> list:
    """ paths of values that are no plain data: an object of ax25/, core/, bbs/ or any other non-plain type.
    frozen_ok: MappingProxyType/tuple allowed (snapshots before the wire), else only JSON types (after it) """
    containers = JSON_CONTAINERS + ((MappingProxyType, tuple) if frozen_ok else ())
    t = type(value)
    if t in SCALARS:
        return []
    if t not in containers:
        mod = getattr(t, '__module__', '') or ''
        tag = 'FOREIGN ' if mod.split('.')[0] in FOREIGN_PREFIXES else ''
        return [f'{path}: {tag}{mod}.{t.__name__}']
    out = []
    if isinstance(value, (dict, MappingProxyType)):
        for k, v in value.items():
            if type(k) not in (str, int):
                out.append(f'{path}: key {type(k).__module__}.{type(k).__name__}')
            out += foreign(v, f'{path}[{k!r}]', frozen_ok)
    else:
        for i, v in enumerate(value):
            out += foreign(v, f'{path}[{i}]', frozen_ok)
    return out


def int_keys(value) -> set:
    """ every int key anywhere in value """
    out = set()
    if isinstance(value, (dict, MappingProxyType)):
        for k, v in value.items():
            if type(k) is int:
                out.add(k)
            out |= int_keys(v)
    elif isinstance(value, (list, tuple)):
        for v in value:
            out |= int_keys(v)
    return out


def outcome(fnc):
    """ ('ok', value) or ('error', exception) """
    try:
        return 'ok', fnc()
    except Exception as ex:
        return 'error', ex


class Base(unittest.TestCase):
    def setUp(self):
        from cfg import log_helpers
        p = mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle())     # own log throttle: the
        p.start()                                                                   # expected ERROR lines come
        self.addCleanup(p.stop)
        self.c3, self.c5 = Conn(3), Conn(5, to_call='MD3ABC', port_id=1)
        self.core = fake_core({3: self.c3, 5: self.c5})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # job queries answer at once

    def pairs(self):
        """ (label, direct client, round-trip client over another client of the same origin and role) """
        return (('local admin', LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))),
                ('net viewer', NetSession(self.core, 'viewer'), RoundTripClient(self.core, 'viewer')),
                ('net admin', NetSession(self.core, 'admin'), RoundTripClient(self.core, 'admin')))

    def assertSameOutcome(self, direct, rt, label=''):
        """ same answer (after thaw) or the same error class with the same text """
        self.assertEqual(direct[0], rt[0], f'{label}: direct {direct!r}, round trip {rt!r}')
        if direct[0] == 'ok':
            self.assertEqual(thaw(direct[1]), rt[1], label)
            self.assertEqual(int_keys(direct[1]), int_keys(rt[1]), f'{label}: int keys lost')
            self.assertEqual(foreign(rt[1], frozen_ok=False), [], label)
        else:
            self.assertIs(type(rt[1]), type(direct[1]), f'{label}: {direct[1]!r} came back as {rt[1]!r}')
            self.assertEqual(str(rt[1]), str(direct[1]), label)


class TestSameAnswers(Base):
    def test_snapshots_and_channel_before_and_after_the_round(self):
        for label, direct, rt in self.pairs():
            with self.subTest(label):
                for name, args in (('channels', {}), ('ports', {})):
                    got = (outcome(lambda: direct.query(name, **args)), outcome(lambda: rt.query(name, **args)))
                    self.assertEqual(got[0], ('ok', None), f'{label} {name} before the first round')
                    self.assertSameOutcome(*got, label=f'{label} {name} before')
        tasker_round(self.core)
        for label, direct, rt in self.pairs():
            for name, args in (('channels', {}), ('ports', {}), ('channel', {'ch_id': 3}),
                               ('channel', {'ch_id': 5}), ('channel', {'ch_id': 9})):
                with self.subTest(label, query=name, args=args):
                    self.assertSameOutcome(outcome(lambda: direct.query(name, **args)),
                                           outcome(lambda: rt.query(name, **args)), f'{label} {name} {args}')
            with self.subTest(label, check='int keys'):
                self.assertEqual(set(rt.query('channels')), {3, 5})
                self.assertEqual(set(rt.query('ports')), {1})
                self.assertIn('__int_keys__', rt.last_answer)           # tagged on the wire, int again after it

    def test_cfg_get_real_areas_local(self):
        from cfg.cfg_mirror import GUI_AREAS
        from cfg.popt_config import POPT_CFG
        areas = sorted(set(POPT_CFG.cfg_areas()) - GUI_AREAS)
        some = [a for a in ('port_cfgs', 'stat_cfgs') if a in areas] + [a for a in areas
                                                                         if a not in ('port_cfgs', 'stat_cfgs')][:6]
        self.assertTrue(some)
        direct, rt = LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))
        for area in some:
            with self.subTest(area):
                self.assertSameOutcome(outcome(lambda: direct.query('cfg.get', area=area)),
                                       outcome(lambda: rt.query('cfg.get', area=area)), area)

    def test_cfg_get_int_keys_stay_int(self):
        cfg = FakeCfg()
        cfg.data['port_cfgs'] = {1: {'parm_PortTyp': 'AXIP', 'parm_axip_Port': 10093,
                                     'parm_axip_hosts': [['192.0.2.1', 10094]]},
                                 2: {'parm_PortTyp': 'KISS', 'calls': {7: 'MD2ABC'}}}
        cfg.versions['port_cfgs'] = 5
        from core.ui_port import cfg_port
        with mock.patch.object(cfg_port, '_cfg', return_value=cfg):
            direct, rt = LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))
            d, r = outcome(lambda: direct.query('cfg.get', area='port_cfgs')), \
                outcome(lambda: rt.query('cfg.get', area='port_cfgs'))
        self.assertSameOutcome(d, r, 'port_cfgs')
        self.assertEqual(set(r[1]['value']), {1, 2})
        self.assertEqual(r[1]['value'][2]['calls'], {7: 'MD2ABC'})
        self.assertEqual(r[1]['value'][1]['parm_axip_hosts'], [['192.0.2.1', 10094]])


def _area_module(q) -> str:
    """ the area module that registered a query or command ('' for the core's own, core/ui_port/*) """
    mod = getattr(q.fnc, '__module__', '') or ''
    return '' if mod.startswith('core.ui_port') or mod.startswith('tests.') or mod == __name__ else mod


def _has_default(q, arg) -> bool:
    return isinstance(q.args.get(arg), tuple)


def _area_contracts() -> dict:
    """ {area module: (test module, class name)} of every AreaContract test under tests/, found by reading the
        sources (ast), not by importing them all """
    import ast
    import os
    found = {}
    here = os.path.dirname(os.path.abspath(__file__))
    for fn in sorted(os.listdir(here)):
        if not (fn.startswith('test') and fn.endswith('.py')):
            continue
        try:
            with open(os.path.join(here, fn), encoding='utf-8') as f:
                tree = ast.parse(f.read())
        except (OSError, SyntaxError, ValueError):
            continue
        for node in tree.body:
            if not isinstance(node, ast.ClassDef):
                continue
            if not any(getattr(b, 'id', getattr(b, 'attr', '')) == 'AreaContract' for b in node.bases):
                continue
            for st in node.body:
                if (isinstance(st, ast.Assign) and any(getattr(t, 'id', '') == 'MODULE' for t in st.targets)
                        and isinstance(st.value, ast.Constant) and isinstance(st.value.value, str)):
                    found[st.value.value] = ('tests.' + fn[:-3], node.name)
    return found


def _registered_area_modules() -> list:
    try:
        from core.ui_port import areas
    except ImportError:                                 # facade before the area modules
        return []
    areas.load()
    mods = set(areas.AREA_MODULES)
    for table in (QUERIES, commands.COMMANDS):
        mods |= {_area_module(c) for c in table.values()} - {''}
    return sorted(mods)


class TestAreaModulesOverTheWire(unittest.TestCase):
    """ every area module (core/ui_port/areas.py AREA_MODULES) has an AreaContract test with its own sample values;
        its queries answer the same plain data directly and through the round-trip client (JSON wire) """

    def test_every_area_module_has_a_contract_test(self):
        contracts = _area_contracts()
        for mod in _registered_area_modules():
            with self.subTest(mod):
                self.assertIn(mod, contracts, f'{mod}: no AreaContract test (core/ui_port/REGISTRIEREN.md 3)')

    def _answer(self, client, name, q, args, timeout: float = 10.0):
        """ the answer of a query. A slow query (slow=True, KOORDINATION>CORE-94) returns only its job id; its
            answer is job_done.result - over the round-trip client that event crossed the JSON wire too. Waits for
            it, so no slow job stays open (M3 'too many open queries') and two calls compare answers, not ids """
        if not getattr(q, 'slow', False):
            return client.query(name, **args)
        got = []
        sub = client.subscribe(lambda kind, fields: got.append(fields), kinds={'job_done'})
        try:
            job_id = client.query(name, **args)
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                if hasattr(sub, 'drain'):
                    sub.drain()
                done = [f for f in got if f.get('id') == job_id]
                if done:
                    self.assertTrue(done[0]['ok'], f"{name}: {done[0].get('error')}")
                    return done[0].get('result')
                time.sleep(0.01)
            self.fail(f'{name}: no job_done within {timeout} s')
        finally:
            client.unsubscribe(sub)

    def _settled(self, core, client, name, q, args, timeout: float = 10.0):
        """ the direct answer once it is final: a query that answers {'pending': True} while its data is still being
            built (routeaudit.report_preview) is asked again, so both sides compare the same, finished answer
            (R54 full run, ws2 under load: 'changed on the wire' with a pending answer on one side) """
        end = time.monotonic() + timeout
        while True:
            d = self._answer(client, name, q, args)
            if not (isinstance(d, dict) and d.get('pending') is True) or time.monotonic() >= end:
                return d
            tasker_round(core)
            time.sleep(0.05)

    def test_area_queries_over_the_wire(self):
        import importlib
        contracts = _area_contracts()
        for mod in _registered_area_modules():
            if mod not in contracts:
                continue                                # reported by the test above
            test_mod, cls_name = contracts[mod]
            cls = getattr(importlib.import_module(test_mod), cls_name)
            inst = cls('test_module_registers_something')
            inst.setUp()                                # mixins of the contract (e.g. a temporary data dir)
            self.addCleanup(inst.doCleanups)
            self.addCleanup(inst.tearDown)
            core = inst.make_core()
            jobs = getattr(core, 'ui_jobs', None)
            if jobs is not None and hasattr(jobs, 'stop'):
                self.addCleanup(jobs.stop, 2.0)
            if hasattr(core, 'ui_tasker_thread'):
                core.ui_tasker_thread = threading.current_thread()
            tasker_round(core)
            sample = dict(cls.SAMPLE_ARGS)
            direct, rt = LocalClient(core), RoundTripClient(inner=LocalClient(core))
            for name, q in sorted(QUERIES.items()):
                if _area_module(q) != mod:
                    continue
                with self.subTest(name):
                    missing = [a for a in q.args if a not in sample and not _has_default(q, a)]
                    self.assertEqual(missing, [], f'{name}: SAMPLE_ARGS of {test_mod}.{cls_name} lacks them')
                    args = {a: sample[a] for a in q.args if a in sample}
                    d = self._settled(core, direct, name, q, args)
                    self.assertEqual(foreign(d), [], f'{name}: direct answer')
                    r = self._answer(rt, name, q, args)
                    self.assertEqual(foreign(r, frozen_ok=False), [], f'{name}: after the wire')
                    self.assertEqual(thaw(r), thaw(d), f'{name}: changed on the wire')
            self.assertEqual(rt.event_errors, [])


def job_name(client_id, name, args) -> str:
    """ the job name of a command: '<client>:<name>', since DEV-Core 1260db010 with its target
        ('net1:chan.set_rnr:3', CONFIG>KOORDINATION-141 24) - the facade's own rule where it has one """
    cmd = commands.COMMANDS.get(name)
    if cmd is None or not hasattr(cmd, 'job_name'):
        return f'{client_id}:{name}'                    # facade before 1260db010
    # own reading of the rule (not the facade's code): the first of ch_id, port_id, area, call that is given
    target = next((args[k] for k in ('ch_id', 'port_id', 'area', 'call') if k in args), None)
    expected = f'{client_id}:{name}' if target is None else f'{client_id}:{name}:{target}'
    assert cmd.job_name(client_id, args) == expected, (cmd.job_name(client_id, args), expected)
    return expected


class TestTypeCheckM1(Base):
    def _state_for_order3_queries(self):
        """ what the Fern-S2 order 3 queries read (free_ssids, mh_axip, port_groups, dualport_monitor; as
            test_ui_port_s2_facade.TestJobQueries): harmless on a facade without them """
        core = self.core
        core.ui_tasker_thread = threading.current_thread()
        core.connection_manager = mock.Mock(**{'get_free_ssid_s_fm_call.return_value': [0, 1]})
        core.get_MH = mock.Mock(**{'get_AXIP_fm_DB_MH.return_value': ('192.0.2.1', 10093)})
        core.get_userDB = mock.Mock(return_value=mock.Mock(db={}, **{               # rights.* (DEV-Rechte)
            'get_calls_by_right_level.return_value': ['MD1XYZ']}))
        api = getattr(core, 'api', None)
        if isinstance(api, mock.Mock):
            api.get_stat_calls_fm_port.return_value = ['MD1XYZ']        # port_calls (R54 part 1-5)
        ports = getattr(getattr(core, 'port_manager', None), 'ax25_ports', None)
        port = ports.get(1) if isinstance(ports, dict) else None
        if port is None:
            return
        port.port_id, port.check_dualPort = 1, (lambda: True)
        port.dualPort_primaryPort, port.dualPort_secondaryPort = port, None
        port.dualPort_monitor_take = lambda: [[{'tx': True, 'ax25frame': {}, 'frame_rawData': b'\x01'}, {}]]
        core.port_manager.get_all_dualPorts_primary = lambda: {1: port}

    def test_every_query_answer_is_plain_before_and_json_after_the_wire(self):
        from cfg.cfg_mirror import GUI_AREAS
        from cfg.popt_config import POPT_CFG
        self._state_for_order3_queries()
        tasker_round(self.core)
        # sample values for every query argument (as SAMPLE_ARGS of test_ui_port_s2_facade); a new argument without
        # one fails with its name, not with a bare KeyError (CORE>TESTWACHE-7, Fern-S2 order 3)
        samples = {'ch_id': 3, 'area': sorted(set(POPT_CFG.cfg_areas()) - GUI_AREAS)[0],
                   'call': 'MD1XYZ', 'port_id': 1, 'since': 0, 'text': 'Hallo',
                   'level': 'basic', 'levels': {'basic': {'no_login': [], 'with_login': []}},
                   'glb_rights': {'default_level': 'basic'}}
        # only the core's own queries here; an area module brings its sample values in its AreaContract test
        # (core/ui_port/REGISTRIEREN.md 3) and runs over the wire in TestAreaModulesOverTheWire (KOORDINATION, DEV-BBS)
        own = {n: q for n, q in QUERIES.items() if not _area_module(q)}
        missing = sorted({a for q in own.values() for a in q.args if not _has_default(q, a)} - set(samples))
        self.assertEqual(missing, [], 'core query arguments without a sample value: add them to samples')
        direct, rt = LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))
        for name, q in sorted(own.items()):
            args = {a: samples[a] for a in q.args if a in samples}
            with self.subTest(name):
                d = direct.query(name, **args)
                self.assertEqual(foreign(d), [], f'{name}: direct answer')
                r = rt.query(name, **args)
                self.assertEqual(foreign(r, frozen_ok=False), [], f'{name}: after the wire')

    def test_every_real_cfg_area_after_the_wire(self):
        from cfg.cfg_mirror import GUI_AREAS
        from cfg.popt_config import POPT_CFG
        rt = RoundTripClient(inner=LocalClient(self.core))
        for area in sorted(set(POPT_CFG.cfg_areas()) - GUI_AREAS):
            with self.subTest(area):
                self.assertEqual(foreign(rt.query('cfg.get', area=area), frozen_ok=False), [])

    def test_events_same_and_plain(self):
        cfg = FakeCfg()
        from core.ui_port import cfg_port
        detach = cfg_port.attach(self.core.ui_events, cfg)
        self.addCleanup(detach)
        direct, rt = LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))
        d_rec, r_rec = Rec(), Rec()
        direct.subscribe(d_rec)
        rt.subscribe(r_rec)
        ev = self.core.ui_events
        tasker_round(self.core)                                     # snapshot_changed
        ev.publish('alarm', name='bell', on=True, ch_id=3, text='MD2ABC')
        ev.publish('channel_changed', what='status')
        ev.publish('livepath', ch_id=3, node='MD4ABC', port_id=1, path=('MD5ABC', 'MD6ABC'))
        ev.publish('port_block_hit', port_id=1)
        ev.publish('sysmsg', text='MD2ABC connected', target='qso', ch_id=3)
        cfg.set_area('web_cfg', {'port': 10095, 'hosts': ['198.51.100.1']}, 3)
        self.assertEqual(rt.event_errors, [])
        self.assertTrue(d_rec.got)
        for kind, fields in d_rec.got:
            self.assertEqual(foreign(fields), [], kind)
        for kind, fields in r_rec.got:
            self.assertEqual(foreign(fields, frozen_ok=False), [], kind)
        self.assertEqual([(k, thaw(f)) for k, f in d_rec.got], r_rec.got)
        self.assertIn(('cfg_changed', {'area': 'web_cfg', 'version': 4}), r_rec.got)
        self.assertIn(('livepath', {'ch_id': 3, 'node': 'MD4ABC', 'port_id': 1, 'path': ['MD5ABC', 'MD6ABC']}),
                      r_rec.got)
        self.assertEqual(rt.stats['events'], len(r_rec.got))


class TestCommands(Base):
    def setUp(self):
        super().setUp()
        # PRIO 108 (net_chan): from the net an operator uses only connections of its login account
        self.a = RoundTripClient(inner=NetSession(self.core, 'operator', 'MD2OPS'))
        self.c3.built_by_client = commands.owner_key(self.core, self.a.client_id)   # its own (CORE-86, R72)
        self.c3.cli_type = 'USER'
        p = mock.patch('core.ui_port.net_chan._peer_level', return_value='basic')     # a plain user (UserDB)
        p.start()
        self.addCleanup(p.stop)
        self.b = RoundTripClient(self.core, 'operator')
        self.b_direct = NetSession(self.core, 'operator')
        self.got_a, self.got_b, self.got_bd = Rec(), Rec(), Rec()
        self.a.subscribe(self.got_a, kinds={'job_done'})
        self.b.subscribe(self.got_b, kinds={'job_done'})
        self.b_direct.subscribe(self.got_bd, kinds={'job_done'})

    def run_a(self, name, /, **args):
        job_id = self.a.call(name, **args)
        self.assertIs(type(job_id), int)
        tasker_round(self.core)
        done = [f for k, f in self.got_a.got if k == 'job_done']
        self.assertEqual(done[-1]['id'], job_id)
        return done[-1]

    def test_commands_and_job_done_only_to_the_own_subscription(self):
        self.c3.noty_bell = True
        for name, args in (('alarm.reset', {'name': 'dx'}), ('chan.bell_ack', {'ch_id': 3}),
                           ('chan.set_rnr', {'ch_id': 3, 'on': True})):
            with self.subTest(name):
                done = self.run_a(name, **args)
                self.assertEqual(done, {'name': job_name(self.a.client_id, name, args), 'ok': True, 'error': '',
                                        'id': done['id'], 'tag': self.a.client_id})
                self.assertEqual(foreign(done, frozen_ok=False), [])
        self.core.api.set_dxAlarm.assert_called_once_with(False)
        self.core.api.reset_noty_bell_PH.assert_called_once_with()
        self.assertFalse(self.c3.noty_bell)
        self.assertTrue(self.c3.is_RNR)
        self.assertEqual(self.got_b.got, [])
        self.assertEqual(self.got_bd.got, [])

    def test_failed_net_command_general_text_as_direct(self):
        # an error inside the core (R78 F5: an empty channel is WRITE_DENIED for a net operator now, not an error)
        broken = mock.patch.object(self.core, 'get_all_connections', side_effect=OSError('channel 9: inner detail'))
        with broken, self.assertLogs('PoPT', 'ERROR'):
            done = self.run_a('chan.set_rnr', ch_id=9, on=True)
        self.b_direct.call('chan.set_rnr', ch_id=9, on=True)
        with broken, self.assertLogs('PoPT', 'ERROR'):
            tasker_round(self.core)
        direct = [f for k, f in self.got_bd.got if k == 'job_done'][-1]
        # S1 off (user decision 29.12., KOORDINATION>CORE-205): the text as locally
        self.assertEqual((done['ok'], done['error']), (False, 'OSError: channel 9: inner detail'))
        self.assertEqual((direct['ok'], direct['error']), (done['ok'], done['error']))


class TestCfgOverTheWire(Base):
    def setUp(self):
        super().setUp()
        from core.ui_port import cfg_port
        self.cfg = FakeCfg()
        p = mock.patch.object(cfg_port, '_cfg', return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(cfg_port.attach(self.core.ui_events, self.cfg))
        self.rt = RoundTripClient(inner=LocalClient(self.core))
        self.got = Rec()
        self.rt.subscribe(self.got, kinds={'job_done', 'cfg_changed'})

    def done(self):
        return [f for k, f in self.got.got if k == 'job_done'][-1]

    def test_set_with_current_version_then_stale(self):
        got = self.rt.query('cfg.get', area='web_cfg')
        self.assertEqual(got, {'area': 'web_cfg', 'version': 3, 'value': {'port': 10093, 'hosts': ['192.0.2.1']}})
        value = dict(got['value'], port=10094)
        self.rt.call('cfg.set', area='web_cfg', value=value, base_version=got['version'])
        tasker_round(self.core)
        self.assertTrue(self.done()['ok'], self.done())
        self.assertIn(('cfg_changed', {'area': 'web_cfg', 'version': 4}), self.got.got)
        self.assertEqual(self.rt.query('cfg.get', area='web_cfg')['version'], 4)
        self.rt.call('cfg.set', area='web_cfg', value=value, base_version=got['version'])    # old version
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            tasker_round(self.core)
        done = self.done()
        self.assertFalse(done['ok'])
        self.assertTrue(done['error'].startswith('StaleVersion: '), done['error'])
        self.assertEqual((self.cfg.versions['web_cfg'], self.cfg.saves), (4, 1))

    def test_invalid_value(self):
        self.rt.call('cfg.set', area='nope', value=1, base_version=0)
        tasker_round(self.core)
        self.assertEqual(self.done()['error'], "ValueError: unknown config area 'nope'")

    def test_save(self):
        self.rt.call('cfg.save')
        tasker_round(self.core)
        self.assertTrue(self.done()['ok'])
        self.assertEqual(self.cfg.saves, 1)

    def test_gui_areas_refused(self):
        from cfg.cfg_mirror import GUI_AREAS
        direct = LocalClient(self.core)
        for area in sorted(GUI_AREAS):
            with self.subTest(area):
                d, r = outcome(lambda: direct.query('cfg.get', area=area)), \
                    outcome(lambda: self.rt.query('cfg.get', area=area))
                self.assertSameOutcome(d, r, area)
                self.assertIs(type(r[1]), JobFailed)
                self.assertIn('belongs to the user interface', str(r[1]))

    def test_role_and_origin_refusals_same_class(self):
        cases = []
        for role in ('viewer', 'operator'):
            cases.append((f'local {role}', LocalClient(self.core, role=role),
                          RoundTripClient(inner=LocalClient(self.core, role=role))))
        for role in ('viewer', 'operator'):     # cfg.* local_only over the net (an admin: S4 core_only, net_admin.py)
            cases.append((f'net {role}', NetSession(self.core, role), RoundTripClient(self.core, role)))
        for label, direct, rt in cases:
            for op, name, args in (('query', 'cfg.get', {'area': 'web_cfg'}),
                                   ('call', 'cfg.set', {'area': 'web_cfg', 'value': {}, 'base_version': 3}),
                                   ('call', 'cfg.save', {})):
                with self.subTest(label, name=name):
                    d = outcome(lambda: getattr(direct, op)(name, **args))
                    r = outcome(lambda: getattr(rt, op)(name, **args))
                    self.assertSameOutcome(d, r, f'{label} {name}')
                    self.assertIs(type(r[1]), QueryRefused if op == 'query' else CommandRefused)
                    if label.startswith('net operator'):
                        self.assertIn("needs role 'admin'", str(r[1]))
        self.assertEqual(self.core.ui_jobs.waiting(), 0)


class TestCfgRealConfigRefusals(Base):
    """ the real POPT_CFG, only paths that change nothing (refusals); request_save never written """

    def setUp(self):
        super().setUp()
        from cfg.popt_config import POPT_CFG
        self.cfg = POPT_CFG
        p = mock.patch.object(POPT_CFG, 'request_save', return_value=True)
        self.save = p.start()
        self.addCleanup(p.stop)
        self.rt = RoundTripClient(inner=LocalClient(self.core))
        self.got = Rec()
        self.rt.subscribe(self.got, kinds={'job_done'})

    def done(self):
        return [f for k, f in self.got.got if k == 'job_done'][-1]

    def test_gui_area_set_refused(self):
        from cfg.cfg_mirror import GUI_AREAS
        for area in sorted(GUI_AREAS):
            with self.subTest(area):
                before = self.cfg.versions.get(area)
                self.rt.call('cfg.set', area=area, value={}, base_version=before or 0)
                tasker_round(self.core)
                done = self.done()
                self.assertFalse(done['ok'])
                self.assertTrue(done['error'].startswith('ValueError: '), done['error'])
                self.assertEqual(self.cfg.versions.get(area), before)
        self.save.assert_not_called()

    def test_wrong_kind_is_value_error(self):
        from cfg.cfg_mirror import GUI_AREAS
        areas = [a for a in sorted(set(self.cfg.cfg_areas()) - GUI_AREAS)
                 if isinstance(self.rt.query('cfg.get', area=a)['value'], dict)]
        self.assertTrue(areas)
        area = areas[0]
        got = self.rt.query('cfg.get', area=area)
        self.rt.call('cfg.set', area=area, value=1, base_version=got['version'])
        tasker_round(self.core)
        done = self.done()
        self.assertFalse(done['ok'])
        self.assertTrue(done['error'].startswith('ValueError: '), done['error'])
        self.assertEqual(self.rt.query('cfg.get', area=area), got)
        self.save.assert_not_called()


class TestErrorsOverTheWire(Base):
    def test_unknown_names(self):
        for label, direct, rt in self.pairs():
            with self.subTest(label):
                self.assertSameOutcome(outcome(lambda: direct.query('nope')), outcome(lambda: rt.query('nope')),
                                       label)
                r = outcome(lambda: rt.call('nope.cmd'))
                self.assertSameOutcome(outcome(lambda: direct.call('nope.cmd')), r, label)
                self.assertIs(type(r[1]), CommandRefused)
                self.assertIs(type(outcome(lambda: rt.query('nope'))[1]), QueryRefused)

    def test_wrong_arguments(self):
        tasker_round(self.core)
        for label, direct, rt in self.pairs():
            for op, name, args in (('query', 'channel', {}), ('query', 'channel', {'ch_id': 'x'}),
                                   ('query', 'channel', {'ch_id': True}), ('query', 'channels', {'x': 1}),
                                   ('call', 'chan.set_rnr', {'ch_id': 3}), ('call', 'chan.set_rnr',
                                                                            {'ch_id': 3, 'on': 1})):
                with self.subTest(label, name=name, args=args):
                    d = outcome(lambda: getattr(direct, op)(name, **args))
                    r = outcome(lambda: getattr(rt, op)(name, **args))
                    self.assertSameOutcome(d, r, f'{label} {name} {args}')
                    self.assertIs(type(r[1]), QueryRefused if op == 'query' else CommandRefused)

    def test_too_large_arguments_from_the_net(self):
        rt, direct = RoundTripClient(self.core, 'operator'), NetSession(self.core, 'operator')
        big = 'x' * (NET_MAX_STR + 1)
        for op, name, args in (('call', 'alarm.reset', {'name': big}),
                               ('query', 'channel', {'ch_id': 3, 'pad': big}),
                               ('call', 'chan.set_rnr', {'ch_id': 3, 'on': True, 'pad': list(range(1001))})):
            with self.subTest(name=name):
                d = outcome(lambda: getattr(direct, op)(name, **args))
                r = outcome(lambda: getattr(rt, op)(name, **args))
                self.assertSameOutcome(d, r, name)
                self.assertIs(type(r[1]), QueryRefused if op == 'query' else CommandRefused)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_invalid_client_ids(self):
        rt = RoundTripClient(self.core, 'operator')
        rt.inner.client_id = LocalClient(self.core).client_id          # another client's id (origin local)
        for op, name, args in (('call', 'chan.set_rnr', {'ch_id': 3, 'on': True}), ('query', 'channels', {})):
            with self.subTest('foreign id', name=name):
                r = outcome(lambda: getattr(rt, op)(name, **args))
                self.assertIs(type(r[1]), QueryRefused if op == 'query' else CommandRefused)
                self.assertIn('unknown client', str(r[1]))
        closed = RoundTripClient(self.core, 'operator')
        closed.close()
        for op, name, args in (('call', 'chan.set_rnr', {'ch_id': 3, 'on': True}), ('query', 'channel', {'ch_id': 3})):
            with self.subTest('closed', name=name):
                r = outcome(lambda: getattr(closed, op)(name, **args))
                self.assertIs(type(r[1]), QueryRefused if op == 'query' else CommandRefused)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_more_than_two_open_queries(self):
        self.core.ui_tasker_thread = None                               # the tasker does not run
        rt = RoundTripClient(self.core, 'viewer')
        with mock.patch.object(queries, 'JOB_WAIT_S', 0.02):
            for _ in range(MAX_OPEN_QUERIES):
                r = outcome(lambda: rt.query('channel', ch_id=3))
                self.assertIs(type(r[1]), QueryTimeout)
            r = outcome(lambda: rt.query('channel', ch_id=3))
        # KOORDINATION>CORE-109: a query that gave up frees its place at once - the next one is no refusal but
        # times out as well (the limit itself: test_ui_port_query_async_r66.TestServerLimits)
        self.assertIs(type(r[1]), QueryTimeout)
        self.core.ui_jobs.run_fast()
        self.assertEqual(registry(self.core).get(rt.client_id).open_queries, 0)

    def test_failing_query_net_general_local_named(self):
        q = QUERIES['channel']
        with mock.patch.object(q, 'fnc', side_effect=KeyError('/secret/path')):
            rt_net = RoundTripClient(self.core, 'viewer')
            with self.assertLogs('PoPT', 'ERROR'):
                r = outcome(lambda: rt_net.query('channel', ch_id=3))
            self.assertIs(type(r[1]), JobFailed)
            self.assertEqual(str(r[1]), "KeyError: '/secret/path'")     # S1 off: as locally (CORE-205)
            r = outcome(lambda: RoundTripClient(inner=LocalClient(self.core)).query('channel', ch_id=3))
        self.assertIs(type(r[1]), RuntimeError)                         # not a facade error: named, not the class
        self.assertIn('KeyError', str(r[1]))


class TestChecksumCopy(Base):
    """ sketch §7 / DEV-Core S2: what cfg.get hands out is a copy - changing it in place leaves the config alone """

    @staticmethod
    def digest(cfg, area) -> str:
        from cfg.cfg_mirror import _area_value
        return hashlib.sha256(repr(_area_value(cfg, area)).encode('utf-8')).hexdigest()

    @classmethod
    def scribble(cls, value):
        """ changes every container of value in place """
        if isinstance(value, dict):
            for k in list(value):
                value[k] = cls.scribble(value[k])
            value['__scribbled__'] = 'MD9XYZ'
            return value
        if isinstance(value, list):
            for i, v in enumerate(value):
                value[i] = cls.scribble(v)
            value.append('MD9XYZ')
            return value
        if isinstance(value, bool):
            return not value
        if isinstance(value, (int, float)):
            return value + 1
        if isinstance(value, str):
            return value + 'X'
        return 'MD9XYZ'

    def test_changing_the_answer_leaves_the_config(self):
        from cfg.cfg_mirror import GUI_AREAS
        from cfg.popt_config import POPT_CFG
        direct, rt = LocalClient(self.core), RoundTripClient(inner=LocalClient(self.core))
        for area in sorted(set(POPT_CFG.cfg_areas()) - GUI_AREAS):
            for label, client in (('direct', direct), ('round trip', rt)):
                with self.subTest(area, client=label):
                    before = self.digest(POPT_CFG, area)
                    got = client.query('cfg.get', area=area)
                    self.scribble(got['value'])
                    self.scribble(got)
                    self.assertEqual(self.digest(POPT_CFG, area), before, f'{area}: changed through a cfg.get answer')


class TestWireRefusesWhatCannotTravel(Base):
    def test_nan_answer_visible(self):
        q = QUERIES['channel']
        with mock.patch.object(q, 'fnc', return_value={'snr': float('nan')}):
            for label, rt in (('local', RoundTripClient(inner=LocalClient(self.core))),
                              ('net', RoundTripClient(self.core, 'viewer'))):
                with self.subTest(label):
                    r = outcome(lambda: rt.query('channel', ch_id=3))
                    self.assertIs(type(r[1]), RuntimeError)
                    self.assertIn('ValueError', str(r[1]))

    def test_bytes_answer_visible(self):
        q = QUERIES['channel']
        with mock.patch.object(q, 'fnc', return_value={'raw': b'\x00MD2ABC'}):
            r = outcome(lambda: RoundTripClient(inner=LocalClient(self.core)).query('channel', ch_id=3))
            self.assertIs(type(r[1]), RuntimeError)                     # plain() refuses it in the core already
            self.assertIn('TypeError', str(r[1]))
            with self.assertLogs('PoPT', 'ERROR'):
                r = outcome(lambda: RoundTripClient(self.core, 'viewer').query('channel', ch_id=3))
            self.assertIs(type(r[1]), JobFailed)

    def test_nan_event_never_reaches_the_handler(self):
        rt = RoundTripClient(self.core, 'viewer')
        got = Rec()
        rt.subscribe(got, kinds={'alarm'})
        with self.assertLogs('PoPT', 'ERROR'):
            self.core.ui_events.publish('alarm', name='dx', on=float('nan'))
        self.assertEqual(got.got, [])
        self.assertEqual([k for k, _ in rt.event_errors], ['alarm'])

    def test_request_with_a_live_object_refused_at_the_client(self):
        rt = RoundTripClient(self.core, 'operator')
        with self.assertRaises(TypeError):
            rt.call('chan.set_rnr', ch_id=Conn(3), on=True)
        self.assertEqual(rt.stats['bytes_to_core'], 0)
        self.assertEqual(self.core.ui_jobs.waiting(), 0)

    def test_counters(self):
        tasker_round(self.core)
        rt = RoundTripClient(self.core, 'viewer')
        rt.query('channels')
        outcome(lambda: rt.query('nope'))
        self.assertEqual((rt.stats['requests'], rt.stats['answers'], rt.stats['errors']), (2, 2, 1))
        self.assertGreater(rt.stats['bytes_to_core'], 0)
        self.assertGreater(rt.stats['bytes_from_core'], rt.stats['bytes_to_core'])


if __name__ == '__main__':
    unittest.main()
