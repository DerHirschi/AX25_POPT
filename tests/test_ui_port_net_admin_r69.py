"""R69 S4 core_only (SKIZZE_FERN_ADMIN_TRANSPORT §4/§5, N172/N173, SECURITY>CORE-70, RECHTE>CORE-9/10): what
local_only means for a network client - core/ui_port/net_admin.py.

  * viewer/operator over the net: local_only stays shut; admin over the net: open but for the core's table
  * CORE_ONLY never from the net; REMOTE_SYSTEM only with gui.remote_system (a read error = off)
  * argument rules both ways (remote lock on/off, PRP RUN_COMMAND, web.gui only narrower, accounts: the last admin,
    one's own account); an error in a rule, a missing rights helper: core_only, nothing ran
  * step-up: STEP_UP with gui.step_up on, STEP_UP_ALWAYS (F5) whatever the switch
  * events (M5, SOLL B): save_all to a network admin, station_dump_done only with the switch, net payloads redacted
  * notices (M4): quit/restart each time, the first REMOTE_SYSTEM command of a login once
  * guard (SOLL A): every local_only entry that looks like a file or program command is in REMOTE_SYSTEM, CORE_ONLY
    or SAFE_REMOTE - with a counter check
  * gui.own_password_set: the login's account, the old password, the login brake
Calls and addresses: MD<n>xxx, RFC 5737.
"""
import ast
import os
import re
import time
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import commands, net_admin, queries, roles, secret_gate
from core.ui_port.clients import registry
from core.ui_port.commands import COMMANDS, CommandRefused, command, local_only_for
from core.ui_port.events import UiEvents
from core.ui_port.queries import QUERIES, SNAPSHOTS, QueryRefused, query, snapshot
from core.ui_port.client import LocalClient, NetSession
from test_ui_port_s2_facade import Rec, fake_core, tasker_round

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Base(unittest.TestCase):
    def setUp(self):
        for table in (COMMANDS, QUERIES, SNAPSHOTS):
            patch = mock.patch.dict(table)
            patch.start()
            self.addCleanup(patch.stop)
        self.ran = []
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.adm = NetSession(self.core, 'admin', 'MD1ADM')
        self.op = NetSession(self.core, 'operator', 'MD2OPR')
        self.loc = LocalClient(self.core, role='admin')
        self.sec = mock.MagicMock()
        self.sec.login_wait.return_value = 0
        for target in ('core.security.get_security',):
            p = mock.patch(target, lambda: self.sec)
            p.start()
            self.addCleanup(p.stop)
        self.system(False)
        self.step_up(False)
        net_admin._remote_system_said.clear()
        from core.ui_port import cfg_port
        cfg_port._read_by.clear()           # SECURITY-769: the client ids of a fake core start at 1 again
        self.addCleanup(cfg_port._read_by.clear)

    def system(self, on):
        p = mock.patch.object(net_admin, 'remote_system_on', lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def step_up(self, on):
        p = mock.patch.object(secret_gate, 'step_up_on', lambda: on)
        p.start()
        self.addCleanup(p.stop)

    def cmd(self, name, **kw):
        kw.setdefault('role', 'admin')
        kw.setdefault('local_only', True)
        COMMANDS.pop(name, None)                         # the real entry (the tables are patched copies)
        command(name, **kw)(lambda core, **a: self.ran.append((name, a)))
        return name

    def run_jobs(self):
        for _ in range(10):
            tasker_round(self.core)
            time.sleep(0.02)

    def rec(self, client):
        return registry(self.core).get(client.client_id)

    def notices(self, kind=None):
        return [c for c in self.sec.notice.call_args_list if kind is None or c.args[1] == kind]


class TestOpening(Base):
    def test_net_admin_runs_local_only(self):
        name = self.cmd('test_na.plain', args={'n': int})
        self.adm.call(name, n=3)
        self.run_jobs()
        self.assertEqual(self.ran, [(name, {'n': 3})])

    def test_operator_and_viewer_stay_shut(self):
        name = self.cmd('test_na.plain2', role='viewer')
        with self.assertRaisesRegex(CommandRefused, net_admin.LOCAL_TEXT):
            self.op.call(name)
        viewer = NetSession(self.core, 'viewer', 'MD3VWR')
        with self.assertRaisesRegex(CommandRefused, net_admin.LOCAL_TEXT):
            viewer.call(name)
        self.run_jobs()
        self.assertEqual(self.ran, [])

    def test_query_and_snapshot(self):
        query('test_na.q', role='admin', local_only=True)(lambda core: 'v')
        snapshot('test_na.s', role='admin', local_only=True)(lambda core: {'v': 1})
        tasker_round(self.core)
        self.assertEqual(self.adm.query('test_na.q'), 'v')
        with self.assertRaises(QueryRefused):
            self.op.query('test_na.q')
        self.assertIn('test_na.s', queries.snapshot_versions(self.core, 'net', 'admin', ['test_na.s']))
        self.assertNotIn('test_na.s', queries.snapshot_versions(self.core, 'net', 'operator', ['test_na.s']))

    def test_core_only(self):
        name = self.cmd('test_na.core')
        with mock.patch.object(net_admin, 'CORE_ONLY', frozenset({name})):
            with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call(name)
            self.loc.call(name)
        self.run_jobs()
        self.assertEqual(self.ran, [(name, {})])

    def test_remote_system_needs_the_switch(self):
        name = self.cmd('test_na.sys')
        with mock.patch.object(net_admin, 'REMOTE_SYSTEM', frozenset({name})):
            with self.assertRaisesRegex(CommandRefused, 'remote system'):
                self.adm.call(name)
            self.run_jobs()
            self.assertEqual(self.ran, [])
            self.system(True)
            self.adm.call(name)
            self.run_jobs()
        self.assertEqual(self.ran, [(name, {})])

    def test_remote_system_switch_read_error_is_off(self):
        mock.patch.stopall()
        with mock.patch('cfg.popt_config.POPT_CFG') as cfg:
            cfg.get_web_cfg.side_effect = RuntimeError('broken')
            self.assertFalse(net_admin.remote_system_on())
            cfg.get_web_cfg.side_effect = None
            cfg.get_web_cfg.return_value = {'gui': {'remote_system': 1}}
            self.assertFalse(net_admin.remote_system_on())            # only True itself
            cfg.get_web_cfg.return_value = {'gui': {'remote_system': True}}
            self.assertTrue(net_admin.remote_system_on())

    def test_error_in_the_decision_is_core_only(self):
        name = self.cmd('test_na.err', args={'x': int})

        def boom(args, rec):
            raise RuntimeError('rule broke')
        with mock.patch.dict(net_admin.ARG_RULES, {name: boom}):
            with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call(name, x=1)
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.assertEqual(net_admin.refusal(object(), 'net', 'admin'), net_admin.CORE_ONLY_TEXT)
        self.assertEqual(net_admin.refusal(COMMANDS[name], 'net', 'nobody'), net_admin.CORE_ONLY_TEXT)


class TestArgRules(Base):
    def test_remote_lock_on_from_afar_off_only_at_the_core(self):
        name = self.cmd('security.remote_lock_set', args={'on': bool})
        self.adm.call(name, on=True)
        with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
            self.adm.call(name, on=False)
        self.loc.call(name, on=False)
        self.run_jobs()
        self.assertEqual(sorted(a['on'] for _, a in self.ran), [False, True])

    def test_prp_run_command_needs_the_switch(self):
        name = self.cmd('prp.admin_request', args={'sub_op': str})
        self.adm.call(name, sub_op='GET_STATS')
        for sub_op in ('RUN_COMMAND', 'REBOOT', 'SHUTDOWN', 'FILE_DOWNLOAD'):
            with self.assertRaisesRegex(CommandRefused, 'remote system'):
                self.adm.call(name, sub_op=sub_op)
        self.run_jobs()
        self.system(True)
        self.adm.call(name, sub_op='RUN_COMMAND')
        self.run_jobs()
        self.assertEqual([a['sub_op'] for _, a in self.ran], ['GET_STATS', 'RUN_COMMAND'])

    def test_gui_change_only_the_remote_control_switches(self):
        """ CORE-158 (SECURITY>KOORDINATION-662, N172): a wider gui listener is no longer core only - web_widened
        (step-up, notice, audit); core only stay remote_system on, step_up off, secrets_plain """
        old = {'enabled': True, 'host': '127.0.0.1', 'max_gui': 3, 'public_ok': False, 'step_up': True,
               'remote_system': False, 'private_nets': ['10.0.0.0/8']}
        free = [dict(old, enabled=False), dict(old, max_gui=2), dict(old, remote_system=False), dict(old),
                dict(old, host='0.0.0.0'), dict(old, max_gui=4), dict(old, public_ok=True),
                dict(old, private_nets=['10.0.0.0/8', '172.16.0.0/12']), dict(old, port=10094),
                dict(old, allow_plain=True), dict(old, behind_proxy=True)]
        for new in free:
            self.assertEqual(net_admin.gui_change(old, new), '', new)
        for new in (dict(old, remote_system=True), dict(old, step_up=False), dict(old, step_up=None),
                    dict(old, secrets_plain=True)):
            self.assertEqual(net_admin.gui_change(old, new), net_admin.CORE_ONLY_TEXT, new)
        wide = {'host': '0.0.0.0', 'max_gui': 4, 'public_ok': True, 'private_nets': ['10.0.0.0/8', '172.16.0.0/12'],
                'port': 10094}
        for key, value in wide.items():
            self.assertEqual(net_admin.web_widened({'gui': old}, {'gui': dict(old, **{key: value})}), [f'gui.{key}'])
        # SECURITY>CORE-131 MUSS 1: compared as the core runs it - the gui listener has allow_plain and behind_proxy
        # always off (web_cfg.GUI_FORCED), so asking for them opens nothing
        for key in ('allow_plain', 'behind_proxy'):
            self.assertEqual(net_admin.web_widened({'gui': old}, {'gui': dict(old, **{key: True})}), [])
        for new in free[:4]:
            self.assertEqual(net_admin.web_widened({'gui': old}, {'gui': new}), [], new)

    def test_cfg_set_web_gui(self):
        name = self.cmd('cfg.set', args={'area': str, 'value': dict})
        stored = {'gui': {'enabled': True, 'max_gui': 3, 'step_up': True}, 'bbs': {'enabled': False}}
        fake = mock.MagicMock()
        fake.get_area.return_value = (1, stored)
        with mock.patch('core.ui_port.cfg_port._cfg', lambda: fake), \
                mock.patch.object(net_admin, '_stored', lambda area: stored if area == 'web' else {}):
            self.adm.call(name, area='web', value={'gui': {'enabled': True, 'max_gui': 2, 'step_up': True},
                                                   'bbs': {'enabled': True}})
            self.run_jobs()                     # the same command waits only once (the queue)
            with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call(name, area='web', value={'gui': {'enabled': True, 'max_gui': 3, 'step_up': False}})
            self.adm.call(name, area='web', value={'gui': {'enabled': True, 'max_gui': 8, 'step_up': True}})
            self.run_jobs()
            self.adm.call(name, area='beacon', value={'x': 1})
            self.run_jobs()
        self.assertEqual(len(self.ran), 3)
        self.assertEqual(len(self.notices('remote_listener')), 2)     # bbs.enabled on, gui.max_gui up


class TestCfgLocalFields(Base):
    """ SECURITY>CORE-72 MUSS 1: cfg.set is no way around REMOTE_SYSTEM """
    def setUp(self):
        super().setUp()
        self.stored = {'ext_process': {'dw1': {'exe': '/usr/bin/direwolf', 'extra_args': '', 'name': 'dw1'}},
                       'aprs_srv': {'on': False, 'bind': '127.0.0.1', 'port': 10093},
                       'db_cfg': {'host': 'db', 'password': 'MDpw-db'},
                       'web': {'sys': {'enabled': True, 'tls_cert': '/etc/x.pem'}, 'gui': {'enabled': False}},
                       'beacon': {'text': 'x'}}
        p = mock.patch.object(net_admin, '_stored', lambda area: self.stored.get(area, {}))
        p.start()
        self.addCleanup(p.stop)
        self.set = self.cmd('cfg.set', args={'area': str, 'value': dict})
        self.many = self.cmd('cfg.set_many', args={'items': list})

    def value(self, area, **change):
        import copy
        v = copy.deepcopy(self.stored[area])
        for path, item in change.items():
            node = v
            *head, last = path.split('__')
            for key in head:
                node = node[key]
            node[last] = item
        return v

    def test_program_needs_the_switch(self):
        bad = self.value('ext_process', dw1__exe='/tmp/evil')
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call(self.set, area='ext_process', value=bad)
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call(self.many, items=[{'area': 'beacon', 'value': {'text': 'y'}},
                                            {'area': 'ext_process', 'value': bad}])
        new_entry = self.value('ext_process')
        new_entry['dw2'] = {'exe': '/usr/bin/direwolf', 'name': 'dw2'}           # a second one, same program
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call(self.set, area='ext_process', value=new_entry)
        self.run_jobs()
        self.assertEqual(self.ran, [])
        self.system(True)
        self.adm.call(self.set, area='ext_process', value=bad)
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_unchanged_and_redacted_are_no_hit(self):
        self.adm.call(self.set, area='ext_process', value=self.value('ext_process', dw1__name='dw-x'))
        self.run_jobs()
        self.adm.call(self.set, area='ext_process', value=self.value('ext_process', dw1__exe='***'))
        self.run_jobs()
        self.adm.call(self.set, area='beacon', value={'text': 'z'})
        self.run_jobs()
        self.assertEqual(len(self.ran), 3)
        self.assertEqual(self.notices(), [])

    def test_every_file_area(self):
        from cfg.schema import LOCAL_FIELDS
        for area in sorted(net_admin.FILE_AREAS):
            field = sorted(f.rstrip('*') for f in LOCAL_FIELDS[area])[0]
            with self.subTest(area):
                old = {'one': {field: 'a'}}
                self.assertEqual(net_admin.cfg_hits(area, old, {'one': {field: 'b'}})[0], [field])
                self.assertEqual(net_admin.cfg_hits(area, old, {'one': {field: 'a'}}), ([], []))     # counter

    def test_web_tls_files(self):
        bad = self.value('web', sys__tls_cert='/tmp/other.pem')
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call(self.set, area='web', value=bad)
        self.adm.call(self.set, area='web', value=self.value('web', sys__enabled=False))
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_endpoint_step_up_and_notice(self):
        wide = self.value('aprs_srv', on=True, bind='0.0.0.0')
        self.adm.call(self.set, area='aprs_srv', value=wide)                  # gui.step_up off: allowed
        self.run_jobs()
        (notice,) = self.notices('remote_endpoint')
        self.assertIn('aprs_srv.on', notice.kwargs['text'])
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.set, area='aprs_srv', value=wide)

    def test_secret_step_up(self):
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.set, area='db_cfg', value=self.value('db_cfg', password='MDpw-new'))
        # the redact mark keeps the stored password: no step-up (host would be an endpoint now, CORE-148 3)
        self.adm.call(self.set, area='db_cfg', value=self.value('db_cfg', password='***'))
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_error_in_the_compare_is_core_only(self):
        with mock.patch.object(net_admin, '_stored', side_effect=RuntimeError('cfg broken')):
            with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call(self.set, area='beacon', value={'text': 'q'})

    def test_rule_without_args_needs_probe(self):
        cmd = COMMANDS[self.set]
        self.assertEqual(net_admin.refusal(cmd, 'net', 'admin'), net_admin.CORE_ONLY_TEXT)
        self.assertEqual(net_admin.refusal(cmd, 'net', 'admin', probe=True), '')

    def test_every_local_field_area_sorted(self):
        from cfg.schema import LOCAL_FIELDS
        self.assertEqual(set(LOCAL_FIELDS) - net_admin.FILE_AREAS - net_admin.NET_AREAS, set())
        fake = dict(LOCAL_FIELDS, new_area=frozenset({'x'}))                  # counter check
        self.assertEqual(set(fake) - net_admin.FILE_AREAS - net_admin.NET_AREAS, {'new_area'})


class TestCore73(Base):
    def test_combo_of_two_entries_is_new(self):
        match = net_admin._local_field_match('ext_process')
        old = {'list': [{'exe': '/usr/bin/a', 'extra_args': '-x'}, {'exe': '/usr/bin/b', 'extra_args': '-y'}]}
        mixed = {'list': [{'exe': '/usr/bin/a', 'extra_args': '-y'}]}
        self.assertEqual(net_admin.cfg_hits('ext_process', old, mixed)[0], ['exe', 'extra_args'])
        same = {'list': [{'exe': '/usr/bin/b', 'extra_args': '-y'}, {'exe': '/usr/bin/a', 'extra_args': '-x'}]}
        self.assertEqual(net_admin.cfg_hits('ext_process', old, same), ([], []))           # order only
        masked = {'list': [{'exe': '/usr/bin/a', 'extra_args': '***'}]}
        self.assertEqual(net_admin.cfg_hits('ext_process', old, masked), ([], []))
        self.assertEqual(net_admin.combo_hits(old, same, match), [])

    def test_audit_keeps_secret_args_out(self):
        from core.ui_port import commands as c
        self.assertEqual(c._audit_args('udbsync.key_set', {'call': 'MD2BBS', 'key': 'MDkey-123'}),
                         {'call': 'MD2BBS', 'key': '***'})
        self.assertEqual(c._audit_args('bbs.fwdneg_start', {'call': 'MD2BBS', 'code': '4711'})['code'], '***')
        self.assertEqual(c._audit_args('gui.own_password_set', {'old_password': 'x'}), {})
        command('test_na.secret', role='admin', local_only=True, result=True, secret_result=True,
                args={'call': str, 'note': str})(lambda core, call, note: None)
        self.assertEqual(c._audit_args('test_na.secret', {'call': 'MD2BBS', 'note': 'MDsecret'}),
                         {'call': '***', 'note': '***'})

    def test_notice_decided_before_the_job_runs(self):
        """ CORE-73 SOLL 4: a job that ran at once leaves the stored state changed - the notice comes anyway """
        import UserDB.rights_manager as rm
        state = {'done': False}
        name = 'userdb.sysweb_access_set'
        COMMANDS.pop(name, None)
        command(name, role='admin', local_only=True, args={'call': str, 'role': str})(
            lambda core, call, role: state.update(done=True))
        for helper, fnc in (('gui_admins', lambda *a, **k: frozenset({'MD1ADM'})),
                            ('gui_admins_after', lambda *a, **k: frozenset({'MD1ADM', 'MD5OPR'})),
                            ('own_account_hit', lambda *a, **k: False),
                            ('f5_action', lambda *a, **k: '' if state['done'] else 'admin_grant'),
                            ('rights_opening', lambda *a, **k: '')):
            p = mock.patch.object(rm, helper, fnc, create=True)
            p.start()
            self.addCleanup(p.stop)
        jobs = self.core.ui_jobs
        submit = jobs.submit

        def at_once(job_name, fnc, **kw):
            fnc()
            return submit(job_name, lambda: None, **kw)
        self.rec(self.adm).mark_step_up()
        with mock.patch.object(jobs, 'submit', at_once):
            self.adm.call(name, call='MD5OPR', role='admin')
        self.assertTrue(state['done'])
        self.assertEqual([c.args[1] for c in self.notices()], ['remote_admin_grant'])


# --------------------------------------------------------------------------- audit guard (CORE-73 MUSS 2)
SECRET_ARG = re.compile(r'(?i)(^|_)(key|code|passcode|psk|secret\w*|pw|pass\w*|token\w*|hash\w*)($|_)')
NOT_SECRET_ARGS = {
    'ft.abort': 'key is the id of a transfer', 'ft.pause': 'key is the id of a transfer',
    'ft.wait': 'key is the id of a transfer', 'pipe.remove': 'key is the id of a pipe',
    'pipe.status': 'key is the id of a pipe (B27, read only)',
    'prp.admin_request': 'cache_key names a cache entry', 'prp.cache_put': 'key names a cache entry',
    'prp.cache': 'cache_key names a cache entry', 'pipe.save': 'old_key is the id of the pipe before the change',
    'security.stats': 'range_key is the time range (24h, 7d ...)',
}


class TestAuditGuard(unittest.TestCase):
    def test_every_secret_looking_argument_is_covered(self):
        from core.ui_port.leaks import SECRET_KEY
        bad = []
        for name, _lo, args, rel in registered_entries():
            for arg in args:
                if not SECRET_ARG.search(arg) or SECRET_KEY.search(arg):
                    continue
                if name in commands.ARGS_NOT_AUDITED or arg in commands.AUDIT_REDACT.get(name, ()) \
                        or name in NOT_SECRET_ARGS:
                    continue
                bad.append(f'{name}.{arg} ({rel})')
        self.assertEqual(bad, [])

    def test_counter_check(self):
        self.assertTrue(SECRET_ARG.search('key') and SECRET_ARG.search('fwd_code'))
        self.assertFalse(SECRET_ARG.search('keyboard') or SECRET_ARG.search('barcode'))


class Accounts(Base):
    """ the rights helpers of DEV-Rechte (UserDB.rights_manager, RECHTE>CORE-10), faked """
    def helpers(self, before, after, own_hit=False, f5='', opening=''):
        import UserDB.rights_manager as rm
        self.seen = []
        for helper, fnc in (('gui_admins', lambda *a, **k: frozenset(before)),
                            ('gui_admins_after', lambda *a, **k: frozenset(after)),
                            ('own_account_hit', lambda cmd, args, own, **k: self.seen.append(own) or own_hit),
                            ('f5_action', lambda cmd, args, own, **k: f5),
                            ('rights_opening', lambda *a, **k: opening)):
            p = mock.patch.object(rm, helper, fnc, create=True)
            p.start()
            self.addCleanup(p.stop)


class TestAccountRules(Accounts):
    def setUp(self):
        super().setUp()
        self.name = self.cmd('userdb.sysweb_access_set', args={'call': str, 'role': str, 'password': (str, '')})

    def test_last_admin_only_at_the_core(self):
        self.helpers({'MD4ADM'}, set())
        with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
            self.adm.call(self.name, call='MD4ADM', role='viewer')
        self.loc.call(self.name, call='MD4ADM', role='viewer')
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_no_admin_before_blocks_nothing(self):
        self.helpers(set(), set())
        self.adm.call(self.name, call='MD5OPR', role='viewer')
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_own_account(self):
        """ own_account_hit (SECURITY>RECHTE-40 MUSS 1): core_only even when the admin set stays """
        self.helpers({'MD1ADM', 'MD4ADM'}, {'MD1ADM', 'MD4ADM'}, own_hit=True)
        with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
            self.adm.call(self.name, call='MD1ADM', role='admin', password='MDpw-new-9')
        self.assertEqual(self.seen, ['MD1ADM'])                          # the login's account, not an argument
        self.run_jobs()
        self.assertEqual(self.ran, [])

    def test_other_account_admin_is_step_up_always(self):
        self.helpers({'MD1ADM'}, {'MD1ADM', 'MD5OPR'}, f5='admin_grant')
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.name, call='MD5OPR', role='admin')           # gui.step_up is off: F5 anyway
        self.helpers({'MD1ADM', 'MD4ADM'}, {'MD1ADM', 'MD4ADM'}, f5='admin_pw')
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.name, call='MD4ADM', role='admin', password='MDpw-new-1')
        self.rec(self.adm).mark_step_up()
        self.adm.call(self.name, call='MD4ADM', role='admin', password='MDpw-new-1')
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_operator_password_step_up_with_the_switch(self):
        self.helpers({'MD1ADM'}, {'MD1ADM'})
        self.adm.call(self.name, call='MD5OPR', role='operator', password='MDpw-new-2')
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(self.name, call='MD5OPR', role='operator', password='MDpw-new-3')
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_opening_step_up_with_the_switch(self):
        name = self.cmd('rights.block_list_set', args={'calls': list})
        self.helpers({'MD1ADM'}, {'MD1ADM'}, opening='block_list_shorter')
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(name, calls=[])
        self.helpers({'MD1ADM'}, {'MD1ADM'}, opening='')
        self.adm.call(name, calls=['MD6BAD'])
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)

    def test_missing_helper_is_core_only(self):
        import UserDB.rights_manager as rm
        with mock.patch.object(rm, 'gui_admins_after', None, create=True):
            with self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call(self.name, call='MD5OPR', role='viewer')
        self.run_jobs()
        self.assertEqual(self.ran, [])


class TestStepUp(Base):
    def test_step_up_list_with_the_switch(self):
        name = self.cmd('core.quit')
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call(name)
        self.loc.call(name)                                               # local: never
        self.rec(self.adm).mark_step_up()
        self.adm.call(name)
        self.run_jobs()
        self.assertEqual(len(self.ran), 2)

    def test_always(self):
        name = self.cmd('test_na.f5')
        with mock.patch.object(net_admin, 'STEP_UP_ALWAYS', frozenset({name})):
            with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                self.adm.call(name)
            self.assertEqual(net_admin.step_up_need(object()), 'always')    # an error: ask


class TestNotices(Base):
    def test_quit_and_restart_each_time(self):
        quit_, restart = self.cmd('core.quit'), self.cmd('core.restart')
        self.adm.call(quit_)
        self.run_jobs()
        self.adm.call(restart)
        self.loc.call(restart)
        self.run_jobs()
        kinds = [c.args[1] for c in self.notices()]
        self.assertEqual(kinds, ['remote_quit', 'remote_restart'])
        self.assertEqual({c.kwargs['severity'] for c in self.notices()}, {'warn'})

    def test_first_remote_system_once_per_login(self):
        self.system(True)
        a, b = self.cmd('test_na.sys_a'), self.cmd('test_na.sys_b')
        with mock.patch.object(net_admin, 'REMOTE_SYSTEM', frozenset({a, b})):
            self.adm.call(a)
            self.run_jobs()
            self.adm.call(b)
            other = NetSession(self.core, 'admin', 'MD4ADM')
            other.call(a)
        self.assertEqual(len(self.notices('remote_system_used')), 2)

    def test_f5_security_cfg_and_own_unban(self):
        import UserDB.rights_manager as rm
        f5 = self.cmd('userdb.sysweb_access_set', args={'call': str, 'role': str, 'password': (str, '')})
        for helper, fnc in (('gui_admins', lambda *a, **k: frozenset({'MD1ADM'})),
                            ('gui_admins_after', lambda *a, **k: frozenset({'MD1ADM', 'MD5OPR'})),
                            ('own_account_hit', lambda *a, **k: False),
                            ('f5_action', lambda cmd, *a, **k: 'admin_grant' if cmd == 'userdb.sysweb_access_set'
                             else ''),       # like the real one: '' for every other name (asked for all, R71)
                            ('rights_opening', lambda *a, **k: '')):
            p = mock.patch.object(rm, helper, fnc, create=True)
            p.start()
            self.addCleanup(p.stop)
        self.rec(self.adm).mark_step_up()
        self.adm.call(f5, call='MD5OPR', role='admin')
        cfg = self.cmd('security.cfg_set', args={'edit': dict})
        self.adm.call(cfg, edit={'enabled': False})
        unban = self.cmd('security.unban', args={'target': str})
        self.rec(self.adm).peer = '198.51.100.7'
        self.adm.call(unban, target='203.0.113.9')
        self.run_jobs()
        self.adm.call(unban, target='198.51.100.7')
        self.run_jobs()
        self.assertEqual([c.args[1] for c in self.notices()],
                         ['remote_admin_grant', 'remote_security_cfg', 'remote_own_unban'])
        self.assertIn('MD5OPR', self.notices()[0].kwargs['text'])

    def test_own_address_forms(self):
        hit = net_admin.own_address_hit
        self.assertTrue(hit('2001:db8::7', '2001:0db8:0000:0000:0000:0000:0000:0007'))
        self.assertTrue(hit('::ffff:198.51.100.7', '198.51.100.7'))
        self.assertTrue(hit('198.51.100.0/24', '198.51.100.7'))
        self.assertTrue(hit('[2001:db8::7]', '2001:db8::7'))
        self.assertFalse(hit('203.0.113.9', '198.51.100.7'))
        self.assertFalse(hit('203.0.113.0/24', '198.51.100.7'))
        self.assertFalse(hit('MD6BAD', '198.51.100.7'))
        self.assertFalse(hit('198.51.100.7', ''))
        self.assertTrue(hit('198.51.100.0/99', '198.51.100.7'))                 # a broken net: in doubt yes

    def test_lost_notice_never_raises(self):
        self.sec.notice.side_effect = RuntimeError('down')
        name = self.cmd('core.restart')
        self.adm.call(name)
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)


class TestEvents(unittest.TestCase):
    def test_local_kinds(self):
        with mock.patch.object(net_admin, 'remote_system_on', lambda: False):
            self.assertTrue(roles.may_receive('admin', 'save_all', 'net'))
            self.assertFalse(roles.may_receive('operator', 'save_all', 'net'))
            self.assertFalse(roles.may_receive('admin', 'station_dump_done', 'net'))
            self.assertTrue(roles.may_receive('viewer', 'station_dump_done', 'local'))
        with mock.patch.object(net_admin, 'remote_system_on', lambda: True):
            self.assertTrue(roles.may_receive('admin', 'station_dump_done', 'net'))
            self.assertFalse(roles.may_receive('operator', 'station_dump_done', 'net'))

    def test_net_payloads_redacted(self):
        bus = UiEvents()
        net_got, loc_got = Rec(), Rec()
        net = bus.subscribe(net_got, kinds={'sysmsg'}, role='admin', client='c-net', origin='net')
        loc = bus.subscribe(loc_got, kinds={'sysmsg'}, role='admin', client='c-loc', origin='local')
        bus.publish('sysmsg', text='x', ip='192.0.2.7', password='MDpw-9')
        net.drain()
        loc.drain()
        self.assertEqual(loc_got.got[0][1]['ip'], '192.0.2.7')
        self.assertEqual(net_got.got[0][1]['ip'], '***')
        self.assertEqual(net_got.got[0][1]['password'], '***')
        self.assertEqual(net_got.got[0][1]['text'], 'x')


# --------------------------------------------------------------------------- guard (SECURITY>CORE-70 SOLL A)
ARG_FLAG = ('path', 'file', 'dir', 'folder', 'cmd', 'command', 'program', 'exe', 'script')
NAME_FLAG = ('dump', 'debug', 'bundle', 'export', 'import', 'run', 'exec', 'shell', 'start', 'file', 'browse')


def _arg_flagged(arg: str) -> bool:
    arg = arg.lower()
    return arg in ('path', 'folder', 'cmd', 'command', 'program') or arg.startswith(('file', 'dir', 'exe', 'script')) \
        or arg.endswith(('_path', '_file', '_dir', '_cmd', '_script', '_program'))


def _name_flagged(name: str) -> bool:
    """ a word of the name (split at . and _), also with a plural s: files, dumps """
    words = name.lower().replace('.', '_').split('_')
    return any(w in NAME_FLAG or (w.endswith('s') and w[:-1] in NAME_FLAG) for w in words)


def _args_of(node):
    """ the argument names of an args= literal: {...} or dict(X, a=..) """
    if isinstance(node, ast.Dict):
        return [k.value for k in node.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
    if isinstance(node, ast.Call) and getattr(node.func, 'id', '') == 'dict':
        return [k.arg for k in node.keywords if k.arg]
    return []


def registered_entries(root=ROOT):
    """ (name, local_only, [args], file) of every @command/@query/@snapshot with a literal name in the repo """
    out = []
    for top, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(('.', '__')) and d not in ('tests', 'venv', 'data')]
        out += [os.path.relpath(os.path.join(top, f), root) for f in files if f.endswith('.py')]
    found = []
    for rel in out:
        if rel.startswith('tests/'):
            continue
        try:
            with open(os.path.join(root, rel), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
        except (OSError, SyntaxError, ValueError):
            continue
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            kind = fn.id if isinstance(fn, ast.Name) else (fn.attr if isinstance(fn, ast.Attribute) else '')
            if kind not in ('command', 'query', 'snapshot') or not node.args:
                continue
            first = node.args[0]
            if not (isinstance(first, ast.Constant) and isinstance(first.value, str) and '.' in first.value):
                continue
            kw = {k.arg: k.value for k in node.keywords}
            lo = kw.get('local_only')
            local_only = None if lo is None else (lo.value if isinstance(lo, ast.Constant) else True)
            found.append((first.value, local_only_for(first.value, local_only), _args_of(kw.get('args')), rel))
    return found


def unguarded(entries):
    allowed = net_admin.REMOTE_SYSTEM | net_admin.CORE_ONLY | set(net_admin.SAFE_REMOTE) | set(net_admin.ARG_RULES)
    bad = []
    for name, local_only, args, rel in entries:
        if not local_only or name in allowed:
            continue
        hits = [a for a in args if _arg_flagged(a)]
        if hits or _name_flagged(name):
            bad.append(f'{name} ({rel}): {hits or "name"}')
    return bad


class TestGuard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.entries = registered_entries()

    def test_found_the_known_ones(self):
        names = {n for n, *_ in self.entries}
        for name in ('cfg.export', 'cfg.import', 'ext.dw_conf', 'core.quit', 'station.dump'):
            self.assertIn(name, names)
        self.assertGreater(len(self.entries), 400)

    def test_every_file_or_program_entry_is_listed(self):
        self.assertEqual(unguarded(self.entries), [])

    def test_counter_check_a_new_entry_falls_out(self):
        fake = self.entries + [('newarea.load', True, ['path'], 'x.py'), ('newarea.shell_go', True, [], 'x.py'),
                               ('newarea.open', False, ['path'], 'x.py')]
        self.assertEqual(len(unguarded(fake)), 2)

    def test_safe_remote_has_reasons_and_exists(self):
        names = {n for n, *_ in self.entries}
        for name, why in net_admin.SAFE_REMOTE.items():
            self.assertIn(name, names)
            self.assertGreater(len(why), 10)
        for name in net_admin.REMOTE_SYSTEM | set(net_admin.ARG_RULES) | set(net_admin.NOTICE_ALWAYS):
            self.assertIn(name, names, name)


class TestOwnPassword(Base):
    def setUp(self):
        super().setUp()
        import core.ui_port.actions  # noqa: F401
        from core.ui_port import actions
        COMMANDS['gui.own_password_set'] = commands.Command(
            'gui.own_password_set', actions._own_password_set, 'viewer', True, False,
            {'old_password': str, 'new_password': str},
            key='', with_client=True)
        import UserDB.rights_manager as rm
        self.change = mock.MagicMock(return_value='')
        p = mock.patch.object(rm, 'change_own_gui_password', self.change, create=True)
        p.start()
        self.addCleanup(p.stop)

    def done(self, client, **args):
        from test_ui_port_secret_result_r69 import Base as SB
        return SB.done_of(self, client, lambda: client.call('gui.own_password_set', **args))

    def test_account_from_the_login(self):
        got = self.done(self.op, old_password='MDpw-old-1', new_password='MDpw-new-1')
        self.assertTrue(got['ok'], got)
        self.assertEqual(self.change.call_args.args[:3], ('MD2OPR', 'MDpw-old-1', 'MDpw-new-1'))

    def test_audit_has_the_name_only(self):
        hooked = []
        with mock.patch.dict(commands._audit, {'hook': lambda *a: hooked.append(a)}):
            self.done(self.op, old_password='MDpw-old-1', new_password='MDpw-new-1')
        (entry,) = [a for a in hooked if a[2] == 'gui.own_password_set']
        self.assertEqual(entry[3], {})
        self.assertNotIn('MDpw', repr(hooked))

    def test_hook_ends_other_logins(self):
        from core.ui_port import clients
        got = []
        clients.set_password_changed_hook(lambda account, cid: got.append((account, cid)))
        self.addCleanup(clients.set_password_changed_hook, None)
        self.done(self.op, old_password='MDpw-old-1', new_password='MDpw-new-1')
        self.assertEqual(got, [('MD2OPR', self.op.client_id)])
        clients.set_password_changed_hook(lambda *a: 1 / 0)          # a failing hook: the command still ok
        self.assertTrue(self.done(self.op, old_password='MDpw-old-1', new_password='MDpw-new-2')['ok'])

    def test_wrong_old_feeds_the_brake(self):
        self.change.return_value = 'gui_err_old'
        got = self.done(self.op, old_password='x', new_password='MDpw-new-1')
        self.assertFalse(got['ok'])
        self.assertEqual(self.sec.report.call_args.args[2], 'login_fail')
        self.assertEqual(self.sec.report.call_args.kwargs['call'], 'MD2OPR')

    def test_brake_waits(self):
        self.sec.login_wait.return_value = 5.0
        got = self.done(self.op, old_password='MDpw-old-1', new_password='MDpw-new-1')
        self.assertFalse(got['ok'])
        self.change.assert_not_called()

    def test_local_has_no_account(self):
        got = self.done(self.loc, old_password='MDpw-old-1', new_password='MDpw-new-1')
        self.assertFalse(got['ok'])
        self.change.assert_not_called()


if __name__ == '__main__':
    unittest.main()
