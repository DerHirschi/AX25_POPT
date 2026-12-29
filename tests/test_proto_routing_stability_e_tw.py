"""
PRIO 96 stage E (doc/protokolle/ROUTING_STABILITAET.md 9.1, 9.3, 9.4, 9.5), core part. Independent tests of
DEV-Testwache, black box against the spec text, not against DEV-Core's own tests:
- snapshot 'stability' (9.1): fields, follows the counters, read only (changing the snapshot changes nothing,
  taking it changes nothing), {} with mode off;
- audit columns (9.3): sums over hours with a record, '–' (None) when no hour of the range has one, per
  neighbour (call AND port);
- no remote way writes routing.stability (9.4): PRP remote admin (real AdminConfigModule on a test config),
  remote GUI (commands.check from 'net'), system web (no write path in web/): refused, nothing changed,
  no audit entry as a change;
- audit (9.4): one entry per changed key with who, key, old, new; for trusted the calls added and removed;
  none at start and none for an unchanged save.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order)
import ast
import copy
import glob
import json
import os
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
from core.routing import stability as st

H = 3600
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATHS = ('routing.stability.mode', 'routing.stability.trusted', 'routing.stability.echo_hold_s',
         'routing.stability', 'routing')


def stab(mode='active', clock=None, **kw):
    s = st.Stability(clock=clock or (lambda: 9 * H + 5))
    with mock.patch('core.security.get_security'):
        s.configure(dict(mode=mode, **kw))
    return s


def add(s, call, port, key, n=1):
    from core.routing.routing_db import Peer
    s._add(Peer(dict(call=call, port_id=port)), key, n)


def stab_audits(sec):
    return [c for c in sec.audit.call_args_list if c.args[:2] == ('routing', 'stability_set')]


class TestSnapshot(unittest.TestCase):
    def test_fields_of_9_1(self):
        s = stab(demote_hits=1000)
        add(s, 'MD2NBA', 1, 'p4', 3)
        snap = s.snapshot()
        self.assertEqual(set(snap), {'mode', 'nbr', 'held', 'demoted'})
        self.assertEqual(snap['mode'], 'active')
        row = snap['nbr']['MD2NBA|1']
        self.assertTrue({'tnn64', 'p3', 'p4', 'p5', 'out_refused', 'flood', 'hold_unreach', 'hold_s',
                         'demoted'} <= set(row), row)
        self.assertEqual(row['p4'], 3)
        self.assertIs(row['demoted'], False)

    def test_follows_the_counters(self):
        s = stab(demote_hits=1000)
        add(s, 'MD2NBA', 1, 'p3')
        self.assertEqual(s.snapshot()['nbr']['MD2NBA|1']['p3'], 1)
        add(s, 'MD2NBA', 1, 'p3', 4)
        add(s, 'MD3NBB', 2, 'tnn64')
        snap = s.snapshot()
        self.assertEqual((snap['nbr']['MD2NBA|1']['p3'], snap['nbr']['MD3NBB|2']['tnn64']), (5, 1))

    def test_only_neighbours_with_a_count(self):
        s = stab()
        add(s, 'MD2NBA', 1, 'p3')
        self.assertEqual(set(s.snapshot()['nbr']), {'MD2NBA|1'})

    def test_changing_the_snapshot_changes_nothing(self):
        s = stab(demote_hits=1000)
        add(s, 'MD2NBA', 1, 'p3', 2)
        snap = s.snapshot()
        snap['nbr']['MD2NBA|1']['p3'] = 999
        snap['nbr']['MD9BAD|0'] = {'p3': 7}
        snap['mode'] = 'off'
        again = s.snapshot()
        self.assertEqual(again['nbr']['MD2NBA|1']['p3'], 2)
        self.assertNotIn('MD9BAD|0', again['nbr'])
        self.assertEqual((again['mode'], s.cfg['mode']), ('active', 'active'))
        self.assertEqual(s.count('MD2NBA', 1, 'p3'), 2)

    def test_taking_it_changes_nothing(self):
        s = stab(demote_hits=1000)
        add(s, 'MD2NBA', 1, 'p3', 2)
        before = (copy.deepcopy(s.counts()), copy.deepcopy(s.record_for(9)))
        for _ in range(5):
            s.snapshot()
        self.assertEqual((s.counts(), s.record_for(9)), before)

    def test_demoted_true_while_demoted(self):
        s = stab(demote_hits=2)
        add(s, 'MD2NBA', 1, 'p3', 2)
        snap = s.snapshot()
        self.assertEqual((snap['nbr']['MD2NBA|1']['demoted'], snap['demoted']), (True, 1))

    def test_off_is_empty(self):
        s = stab('off')
        add(s, 'MD2NBA', 1, 'p3')
        self.assertEqual(s.snapshot(), {})

    def test_observe_says_observe(self):
        self.assertEqual(stab('observe').snapshot()['mode'], 'observe')


class TestAuditColumns(unittest.TestCase):
    def sums(self, records):
        from core.routing.route_stat_provider import NetRomRoutesProvider
        prov = NetRomRoutesProvider.__new__(NetRomRoutesProvider)
        prov._engine = lambda: None
        return prov._stab_sums(records)

    def cols(self):
        from core.statistics.route_findings import STAB_COLUMNS
        return STAB_COLUMNS

    def test_nine_columns(self):
        self.assertEqual(self.cols(), ('tnn64', 'p3', 'p4', 'p5', 'out_refused', 'flood', 'hold_unreach',
                                       'hold_s', 'demoted_h'))

    def test_two_hours_with_records_and_one_before_r68(self):
        recs = [dict(t=7 * H),
                dict(t=8 * H, stability=dict(nbr={'MD2NBA|1': dict(tnn64=1, out_refused=10, flood=2,
                                                                   hold_unreach=1, hold_s=60, demoted=1)})),
                dict(t=9 * H, stability=dict(nbr={'MD2NBA|1': dict(tnn64=2, p5=1, out_refused=5,
                                                                   demoted=1)}))]
        got = dict(zip(self.cols(), self.sums(recs)('MD2NBA', 1)))
        self.assertEqual(got, dict(tnn64=3, p3=0, p4=0, p5=1, out_refused=15, flood=2, hold_unreach=1,
                                   hold_s=60, demoted_h=2))

    def test_only_hours_before_r68_is_dash_not_zero(self):
        vals = self.sums([dict(t=7 * H), dict(t=8 * H)])('MD2NBA', 1)
        self.assertEqual(vals, [None] * 9, '– (None), not 0')

    def test_row_per_call_sums_its_ports(self):
        # the neighbour table of the route audit has one row per call (its port a column): both ports summed
        recs = [dict(t=8 * H, stability=dict(nbr={'MD2NBA|1': dict(p3=4), 'MD2NBA|2': dict(p3=1),
                                                  'MD3NBB|1': dict(p3=7)}))]
        fn = self.sums(recs)
        self.assertEqual((fn('MD2NBA', 1)[1], fn('MD3NBB', 1)[1], fn('MD9NIX', 1)[1]), (5, 7, 0))


class TestAuditEntry(unittest.TestCase):
    def setUp(self):
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.s = st.Stability(clock=lambda: 9 * H)
        self.s.configure(dict(mode='observe', trusted=['MD2NBA', 'MD3NBB']))

    def entries(self):
        return {c.kwargs['key']: c.kwargs for c in stab_audits(self.sec)}

    def test_start_is_no_change(self):
        self.assertEqual(stab_audits(self.sec), [])

    def test_unchanged_save_no_entry(self):
        self.s.configure(dict(mode='observe', trusted=['MD3NBB', 'MD2NBA']))
        self.assertEqual(stab_audits(self.sec), [])

    def test_mode_who_key_old_new(self):
        self.s.configure(dict(mode='active', trusted=['MD2NBA', 'MD3NBB']))
        e = self.entries()
        self.assertEqual(set(e), {'mode'})
        self.assertEqual((e['mode']['old'], e['mode']['new']), ('observe', 'active'))
        self.assertTrue(e['mode'].get('by'), 'who')
        self.assertEqual(len(stab_audits(self.sec)), 1)

    def test_trusted_added_and_removed(self):
        self.s.configure(dict(mode='observe', trusted=['MD3NBB', 'MD4NBD', 'MD5NBE']))
        e = self.entries()
        self.assertEqual(set(e), {'trusted'})
        self.assertEqual(sorted(e['trusted']['added'].split()), ['MD4NBD', 'MD5NBE'])
        self.assertEqual(e['trusted']['removed'].split(), ['MD2NBA'])
        self.assertTrue(e['trusted'].get('by'), 'who')

    def test_one_entry_per_key(self):
        self.s.configure(dict(mode='active', trusted=['MD2NBA'], echo_hold_s=120))
        self.assertEqual(set(self.entries()), {'mode', 'trusted', 'echo_hold_s'})
        self.assertEqual(len(stab_audits(self.sec)), 3)
        self.assertEqual((self.entries()['echo_hold_s']['old'], self.entries()['echo_hold_s']['new']),
                         ('60', '120'))


class TestRemotePrpAdmin(TmpDataDirMixin, unittest.TestCase):
    """ the real AdminConfigModule on a test config: SET of routing.stability.* is refused """
    def setUp(self):
        super().setUp()
        from cfg.popt_config import Main_CFG
        from prp.prp_admin.prp_admin_modules import prpAdminMod_config as mod
        from types import SimpleNamespace
        self.cfg = Main_CFG()
        routing = self.cfg.get_routing_cfg()
        routing['stability'] = dict(mode='observe', trusted=['MD2NBA'])
        self.cfg.set_routing_cfg(routing)
        self.before = self.cfg.get_routing_cfg()['stability']
        for target in (mock.patch.object(mod, 'POPT_CFG', self.cfg),):
            target.start()
            self.addCleanup(target.stop)
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        handler = SimpleNamespace(prp_root=SimpleNamespace(prp_rights=None), uid='MD1ABC:MD2ABC',
                                  has_admin_access=True, has_admin_rights=True, remote_logged_in=True)
        self.mod = mod.AdminConfigModule(handler)
        self.enc = mod._cfg_encode

    def set(self, key, value):
        req = {'op': 'set', 'key': key, 'value': self.enc(value)}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def test_refused_nothing_changed_no_audit(self):
        values = {'routing.stability.mode': 'active', 'routing.stability.trusted': ['MD6NBC'],
                  'routing.stability.echo_hold_s': 0,
                  'routing.stability': dict(mode='off', trusted=[]),
                  'routing': dict(self.cfg.get_routing_cfg(), stability=dict(mode='off'))}
        for key in PATHS:
            with self.subTest(key=key):
                ret = self.set(key, values[key])
                self.assertEqual(ret.get('status'), 'error', ret)
                self.assertEqual(self.cfg.get_routing_cfg()['stability'], self.before)
        self.assertEqual(stab_audits(self.sec), [])


class TestRemoteGui(unittest.TestCase):
    def setUp(self):
        from core.ui_port import commands
        import core.ui_port.cfg_port  # noqa: F401  (registers cfg.*)
        import core.routing.routing_ui_port  # noqa: F401  (registers routing.*)
        self.c = commands

    def args(self, name):
        if name == 'cfg.set':
            return {'area': 'routing', 'value': {'stability': {'mode': 'off'}}, 'base_version': 0}
        return {'areas': {'routing': {'stability': {'mode': 'off'}}}, 'base_versions': {'routing': 0}}

    def test_cfg_set_from_net_refused_even_admin(self):
        names = [n for n in ('cfg.set', 'cfg.set_many') if n in self.c.COMMANDS]
        self.assertIn('cfg.set', names)
        for name in names:
            with self.subTest(name=name):
                with self.assertRaises(self.c.CommandRefused):     # a network admin: S4 core_only (net_admin)
                    self.c.check('net', 'operator', name, self.args(name))
                self.assertTrue(self.c.COMMANDS[name].local_only)

    def test_no_net_command_writes_routing_cfg(self):
        """ every command the network may call: its function never reaches set_routing_cfg / configure of
        the stability (source of the function) """
        import inspect
        bad = ('set_routing_cfg', 'stability.configure', "'routing'", '"routing"')
        for name, cmd in self.c.COMMANDS.items():
            if cmd.local_only:
                continue
            try:
                src = inspect.getsource(cmd.fnc)
            except (TypeError, OSError):
                continue
            for word in bad[:2]:
                with self.subTest(command=name, word=word):
                    self.assertNotIn(word, src)


class TestSystemWeb(unittest.TestCase):
    # web/service.py writes its own section web (set_web_cfg + request_save, local settings): allowed
    WRITE_CALLS = {'set_routing_cfg', 'set_many', 'configure', 'apply_cfg', 'save_MAIN_CFG_to_file'}
    SETTERS_ALLOWED = {'set_web_cfg', 'set_active', 'set_wait_limits'}

    def test_no_config_write_in_web(self):
        found = []
        for path in glob.glob(os.path.join(ROOT, 'web', '**', '*.py'), recursive=True):
            with open(path, encoding='utf-8') as f:
                tree = ast.parse(f.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    fn = node.func
                    name = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, 'id', '')
                    if name in self.WRITE_CALLS or (name.startswith('set_') and name.endswith('_cfg')
                                                    and name not in self.SETTERS_ALLOWED):
                        found.append((os.path.relpath(path, ROOT), node.lineno, name))
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and \
                        node.value in ('cfg.set', 'cfg.set_many', 'cfg.patch'):
                    found.append((os.path.relpath(path, ROOT), node.lineno, node.value))
        # KOORDINATION>WEB-44 (R76, P100 W2): System-Web's settings form SENDS cfg.patch (CORE-158) as a facade
        # command - the one name at the one place web/sys_bridge.FORM_COMMAND; the way is checked below (never a
        # direct write); cfg.set / cfg.set_many stay refused everywhere in web/
        allowed = self.form_command_place()
        self.assertEqual([f for f in found if (f[0], f[1]) != allowed], [])

    @staticmethod
    def form_command_place():
        """ (file, line) of FORM_COMMAND = 'cfg.patch' in web/sys_bridge.py, or None """
        path = os.path.join(ROOT, 'web', 'sys_bridge.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        for node in tree.body:
            if isinstance(node, ast.Assign) and [getattr(t, 'id', '') for t in node.targets] == ['FORM_COMMAND'] \
                    and isinstance(node.value, ast.Constant) and node.value.value == 'cfg.patch':
                return os.path.join('web', 'sys_bridge.py'), node.value.lineno
        return None

    def test_form_command_only_through_the_facade(self):
        """ KOORDINATION>WEB-44: the only config write of web/ goes facade + ActionGate (+ the core's net admin
        rules and step-up): admitted as admin, then sent as a 'call' of the remote GUI API - no writer in web/ """
        from web import sys_bridge
        self.assertEqual(sys_bridge.FORM_COMMAND, 'cfg.patch')    # only the changed paths, never a whole area
        self.assertEqual(sys_bridge.CALLS.get(sys_bridge.FORM_COMMAND), 'admin')
        with open(os.path.join(ROOT, 'web', 'sys_bridge.py'), encoding='utf-8') as f:
            src = f.read()
        # sent at one place ... (PRIO 172: the args are built first - they carry the epoch)
        self.assertEqual(src.count('self._send(req, entry, FORM_COMMAND'), 1)
        save = src[src.index('    def form_save('):src.index('    def step_up(')]
        self.assertLess(save.index("gate.admit(req, 'ui:' + FORM_COMMAND"), save.index('self._send(req, entry, '
                                                                                         'FORM_COMMAND'))
        send = src[src.index('    def _send('):src.index('    # ---', src.index('    def _send('))]
        self.assertIn("self.api.request('call', ", send)                   # ... as a facade command only
        for word in ('POPT_CFG', 'set_web_cfg', 'save_MAIN_CFG', 'cfg_write', 'request_save'):
            self.assertNotIn(word, src)

    def test_web_area_is_local_only(self):
        from core.ui_port import commands
        self.assertIn('cfg.', commands.LOCAL_ONLY_PREFIXES)
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertIn('routing', LOCAL_ONLY_SECTIONS)


if __name__ == '__main__':
    unittest.main()
