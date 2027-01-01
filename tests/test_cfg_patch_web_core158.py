"""KOORDINATION>CORE-158 (WEB>CORE-20/21, SECURITY>KOORDINATION-662): the configuration for forms over the net.

  * cfg.get from the net without reveal: no longer 421 - the answer with '***' for secrets and addresses; an
    admin on a safe transport (PRIO 137 standing) sees the addresses, the secrets only with reveal
  * cfg.patch(area, changes {path: value}, base_version): only the paths given, like cfg.set (stale, schema,
    CORE_FIELDS, audit); the mark '***' is no value; a path must have its parent
  * net_admin compares the real old and new area: '***' of cfg.set are resolved before the rules - a form read
    redacted and sent back unchanged widens nothing (WEB>CORE-21)
  * web.sys / web.bbs / web.gui opened wider from the net: allowed with step-up ('switch'), the notice
    remote_listener ("opens a listener") and an audit line with the keys (no values); narrowing free; the switches
    of the remote control itself (gui.remote_system on, gui.step_up off, gui.secrets_plain) stay core only
Calls and addresses: MD<n>xxx, RFC 5737.
"""
import copy
import threading
import unittest
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from core.ui_port import cfg_port, net_admin, secret_gate
from core.ui_port.cfg_port import PatchError, apply_patch
from core.ui_port.commands import CommandRefused
from core.ui_port.queries import QUERIES, QueryRefused
from cfg_tmpdir import TmpDataDirMixin
from test_ui_port_net_admin_r69 import Base

WEB = {'sys': {'enabled': False, 'host': '127.0.0.1', 'port': 10093, 'allowed_hosts': [], 'sys_actions': False,
               'tls_cert': '', 'max_conn': 16},
       'bbs': {'enabled': True, 'host': '127.0.0.1', 'port': 10094, 'allowed_hosts': ['bbs.example'],
               'send': False, 'max_conn': 16, 'reg_radio': False},     # reg_radio: its default is on
       'gui': {'enabled': True, 'host': '192.0.2.10', 'port': 10095, 'max_gui': 3, 'step_up': True,
               'remote_system': False, 'secrets_plain': False, 'private_nets': ['10.0.0.0/8']}}
DB = {'host': '198.51.100.7', 'password': 'MDpw-db', 'name': 'popt'}


class Patch(unittest.TestCase):
    def test_paths(self):
        cur = {'a': {'b': 1, 'l': [{'x': 1}, {'x': 2}]}, 'c': 'z'}
        out = apply_patch(cur, {'a.b': 2, 'a.l.1.x': 5, 'a.new': [1], 'c': 'y'})
        self.assertEqual(out, {'a': {'b': 2, 'l': [{'x': 1}, {'x': 5}], 'new': [1]}, 'c': 'y'})
        self.assertEqual(cur['a']['b'], 1)                  # a copy: the stored area is untouched

    def test_refused(self):
        cur = {'a': {'b': 1, 'l': [1, 2]}, 'v': 3}
        for changes in ({}, {'x.y': 1}, {'a.l.2': 1}, {'a.l.x': 1}, {'v.w': 1}, {'a.b': '***'},
                        {'a.b': {'pw': '***'}}, {'': 1}, {'a..b': 1}, {'.'.join('a' * 9): 1},
                        {f'k{i}': i for i in range(cfg_port.PATCH_MAX + 1)}, {'a' * 201: 1}, [('a.b', 1)]):
            with self.subTest(changes=str(changes)[:40]), self.assertRaises(PatchError):
                apply_patch(cur, changes)


class _Cfg:
    """ the config facade of DEV-Config as cfg_port uses it """
    def __init__(self, areas):
        self.areas = {k: [1, copy.deepcopy(v)] for k, v in areas.items()}
        self.saved = 0

    def get_area(self, area):
        if area not in self.areas:
            raise ValueError(f'unknown area {area!r}')
        version, value = self.areas[area]
        return version, copy.deepcopy(value)

    def set_area(self, area, value, base_version):
        if self.areas[area][0] != base_version:
            raise ValueError('StaleVersion: ' + area)
        if not isinstance(value, dict):
            raise ValueError('a dict')
        self.areas[area] = [base_version + 1, copy.deepcopy(value)]
        return base_version + 1

    def request_save(self):
        self.saved += 1
        return True


class Facade(Base):
    def setUp(self):
        from cfg import log_helpers
        # cfg_port's throttled lines (ui_cfg_core_field ...): never left used for a later test of them
        self.addCleanup(log_helpers._THROTTLE.reset)
        super().setUp()
        self.cfg = _Cfg({'web': WEB, 'db_cfg': DB, 'glb_rights': {'block_list': ['MD9BAD'], 'x': 1}})
        for target in ('core.ui_port.cfg_port._cfg',):
            p = mock.patch(target, lambda: self.cfg)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(net_admin, '_stored', lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1]))
        p.start()
        self.addCleanup(p.stop)
        self.core.ui_tasker_thread = threading.current_thread()    # queries run here (as in the tasker)

    def area(self, name):
        return self.cfg.areas[name][1]

    # ------------------------------------------------------------------ cfg.get (WEB>CORE-20)
    def test_get_from_the_net_redacted_not_refused(self):
        got = self.adm.query('cfg.get', area='db_cfg')
        self.assertEqual(got['value'], {'host': '***', 'password': '***', 'name': 'popt'})
        self.assertEqual(self.loc.query('cfg.get', area='db_cfg')['value'], DB)    # local unchanged

    def test_get_standing_shows_addresses_not_secrets(self):
        self.rec(self.adm).plain = True                     # PRIO 137: TLS or loopback
        got = self.adm.query('cfg.get', area='db_cfg')
        self.assertEqual(got['value'], {'host': '198.51.100.7', 'password': '***', 'name': 'popt'})

    def test_get_reveal_shows_the_secrets(self):
        got = self.adm.query_reveal('cfg.get', area='db_cfg')
        self.assertEqual(got['value']['password'], 'MDpw-db')

    def test_get_below_admin_refused(self):
        with self.assertRaises(QueryRefused):
            self.op.query('cfg.get', area='db_cfg')

    def test_mode_stays_marked(self):
        self.assertTrue(QUERIES['cfg.get'].secret_result)   # the secret guard test still sees it as marked

    # ------------------------------------------------------------------ cfg.patch (WEB>CORE-21)
    def test_patch_writes_only_the_paths(self):
        self.adm.query('cfg.get', area='web')          # SECURITY-769: read before write
        self.adm.call('cfg.patch', area='web', changes={'bbs.send': True, 'gui.max_gui': 2}, base_version=1)
        self.run_jobs()
        self.assertEqual(self.area('web')['bbs']['send'], True)
        self.assertEqual(self.area('web')['gui']['max_gui'], 2)
        self.assertEqual(self.area('web')['gui']['host'], '192.0.2.10')     # what it did not name stays
        self.assertEqual(self.cfg.areas['web'][0], 2)
        self.assertEqual(self.cfg.saved, 1)

    def test_patch_stale_and_bad_path_write_nothing(self):
        for changes, base in (({'gui.max_gui': 2}, 0), ({'gui.nope.x': 1}, 1), ({'gui.max_gui': '***'}, 1)):
            with self.subTest(changes=changes):
                self.loc.call('cfg.patch', area='web', changes=changes, base_version=base)
                self.run_jobs()
        self.assertEqual(self.cfg.areas['web'], [1, WEB])

    def test_patch_keeps_the_core_fields(self):
        self.loc.call('cfg.patch', area='glb_rights', changes={'block_list': [], 'x': 2}, base_version=1)
        self.run_jobs()
        self.assertEqual(self.area('glb_rights'), {'block_list': ['MD9BAD'], 'x': 2})

    # ------------------------------------------------------------------ net_admin on the real values
    def test_redacted_area_sent_back_widens_nothing(self):
        self.step_up(True)
        sent = self.adm.query('cfg.get', area='web')
        self.assertEqual(sent['value']['gui']['host'], '***')
        self.adm.call('cfg.set', area='web', value=dict(sent['value'], bbs=dict(sent['value']['bbs'], aprs_map=True)),
                      base_version=1)                       # a form changed one field, sent the whole area back
        self.run_jobs()
        self.assertEqual(self.area('web')['gui']['host'], '192.0.2.10')
        self.assertIs(self.area('web')['bbs']['aprs_map'], True)       # a harmless field (WEB_HARMLESS)
        self.assertEqual(self.notices(), [])

    def test_widening_needs_the_step_up_notice_audit(self):
        self.step_up(True)
        for name, args in (('cfg.patch', {'changes': {'sys.enabled': True}, 'base_version': 1}),
                           ('cfg.set', {'value': dict(WEB, sys=dict(WEB['sys'], enabled=True)), 'base_version': 1})):
            with self.subTest(name), self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                self.adm.call(name, area='web', **args)
        self.step_up(False)
        self.adm.query('cfg.get', area='web')          # SECURITY-769: read before write
        self.adm.call('cfg.patch', area='web', changes={'sys.enabled': True, 'gui.host': '0.0.0.0'}, base_version=1)
        self.run_jobs()
        self.assertIs(self.area('web')['sys']['enabled'], True)
        (notice,) = self.notices('remote_listener')
        self.assertIn('opens a listener', notice.kwargs['text'])
        self.assertIn('web.sys.enabled', notice.kwargs['text'])
        audits = [c for c in self.sec.audit.call_args_list if c.args[:2] == ('gui', 'remote_listener')]
        self.assertEqual(len(audits), 1)
        self.assertEqual(sorted(audits[0].kwargs['keys']), ['gui.host', 'sys.enabled'])
        self.assertNotIn('0.0.0.0', str(audits[0]))         # keys, never a value

    def test_what_counts_as_wider(self):
        wide = {'sys.enabled': True, 'sys.sys_actions': True, 'sys.host': '192.0.2.1', 'sys.port': 10096,
                'bbs.allowed_hosts': ['bbs.example', 'other.example'],
                'bbs.max_conn': 32, 'gui.private_nets': ['10.0.0.0/8', '172.16.0.0/12'], 'gui.max_gui': 4,
                'sys.allow_plain': True, 'sys.behind_proxy': True,
                'bbs.send': True, 'bbs.converse': True, 'bbs.reg_radio': True,          # SECURITY>CORE-127 KANN 1
                'sys.neu_x': 'x'}                       # SOLL 1: a key no list knows counts as wider (fail-closed)
        for path, value in wide.items():
            with self.subTest(path):
                self.assertEqual(net_admin.web_widened(WEB, apply_patch(WEB, {path: value})), [path])
        self.assertEqual(net_admin.web_widened(WEB, apply_patch(WEB, {'bbs.allowed_hosts': []})),
                         ['bbs.allowed_hosts'])             # emptied: no limit any more
        narrow = {'bbs.enabled': False, 'gui.host': '127.0.0.1', 'gui.max_gui': 1, 'bbs.max_conn': 4,
                  'bbs.allowed_hosts': ['bbs.example'], 'bbs.aprs_map': False, 'bbs.map_tiles': 'off'}
        for path, value in narrow.items():
            with self.subTest(path):
                self.assertEqual(net_admin.web_widened(WEB, apply_patch(WEB, {path: value})), [])

    def test_a_key_left_out_is_its_default(self):
        """ SECURITY>CORE-131 MUSS 1: cfg.set replaces the area - a key left out of a sub-area becomes its
        default; compared normalized """
        import copy
        old = copy.deepcopy(WEB)
        old['bbs']['max_conn'] = 2
        new = copy.deepcopy(old)
        del new['bbs']['allowed_hosts']                 # [] = no limit any more
        del new['bbs']['max_conn']                      # the default is higher
        self.assertEqual(net_admin.web_widened(old, new), ['bbs.allowed_hosts', 'bbs.max_conn'])
        self.assertEqual(net_admin.web_widened(WEB, copy.deepcopy(WEB)), [])
        # bbs left out: its defaults (off, but another port and no host list - fail-closed, step-up only)
        self.assertEqual(net_admin.web_widened(WEB, {'sys': WEB['sys'], 'gui': WEB['gui']}),
                         ['bbs.allowed_hosts', 'bbs.port', 'bbs.reg_radio'])

    def test_registration_without_approval_is_wider(self):
        old = apply_patch(WEB, {'bbs.reg_approve': True})
        self.assertEqual(net_admin.web_widened(old, apply_patch(old, {'bbs.reg_approve': False})),
                         ['bbs.reg_approve'])
        self.assertEqual(net_admin.web_widened(apply_patch(old, {'bbs.reg_approve': False}), old), [])

    def test_every_web_key_is_classed(self):
        """ SECURITY>CORE-127 SOLL 1: a new key of cfg/web_cfg must be put in a list of net_admin on purpose
        (unlisted it counts as wider: safe, but say what it is) """
        from cfg.web_cfg import ALL_AREAS, getNew_web_area_cfg
        na = net_admin
        known = (set(na.WEB_OPEN_ON) | set(na.WEB_OPEN_OFF) | set(na.WEB_LIMITS_UP) | set(na.WEB_LISTS_WIDER)
                 | set(na.WEB_HARMLESS) | set(na.WEB_TLS_FILES) | set(na.WEB_CORE_ONLY) | {'host', 'port'}
                 | set(na.GUI_META_ON + na.GUI_META_OFF + na.GUI_META_ANY + na.GUI_META_SYSTEM))
        for area in ALL_AREAS:
            with self.subTest(area):
                self.assertEqual(sorted(set(getNew_web_area_cfg(area)) - known), [])

    def test_the_remote_control_switches_stay_core_only(self):
        for changes in ({'gui.remote_system': True}, {'gui.step_up': False}, {'gui.secrets_plain': True},
                        {'gui.result_max': 64 * 1024 * 1024}):
            with self.subTest(changes), self.assertRaisesRegex(CommandRefused, net_admin.CORE_ONLY_TEXT):
                self.adm.call('cfg.patch', area='web', changes=changes, base_version=1)
        self.adm.query('cfg.get', area='web')          # SECURITY-769: read before write
        self.adm.call('cfg.patch', area='web', changes={'gui.enabled': False}, base_version=1)    # off: free
        self.run_jobs()
        self.assertIs(self.area('web')['gui']['enabled'], False)

    def test_tls_file_of_the_gui_needs_remote_system(self):
        with self.assertRaisesRegex(CommandRefused, 'remote system'):
            self.adm.call('cfg.patch', area='web', changes={'gui.tls_cert': '/tmp/x.pem'}, base_version=1)

    def test_patch_secret_needs_the_step_up(self):
        self.step_up(True)
        with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
            self.adm.call('cfg.patch', area='db_cfg', changes={'password': 'MDpw-new'}, base_version=1)

    def test_bad_patch_is_the_commands_refusal(self):
        self.adm.call('cfg.patch', area='web', changes={'gui.x.y': 1}, base_version=1)    # rules: no change
        self.run_jobs()
        self.assertEqual(self.cfg.areas['web'], [1, WEB])



class GuiForcedAtRunTime(TmpDataDirMixin, unittest.TestCase):
    """ SECURITY>CORE-132 KANN: web_widened counts gui allow_plain / behind_proxy as nothing because the listener
    runs the normalized area (web_cfg.GUI_FORCED) - checked on the real config: cfg.set web with them True, the
    value web/service.py hands the gui listener (POPT_CFG.get_web_cfg()['gui']) has them False """
    def setUp(self):
        super().setUp()                 # a temp data dir as cwd, given back in tearDown
        from cfg.popt_config import Main_CFG
        self.cfg = Main_CFG()
        self.cfg.request_save = lambda: True

    def test_set_area_keeps_them_off(self):
        version, web = self.cfg.get_area('web')
        web = dict(web, gui=dict(WEB['gui'], allow_plain=True, behind_proxy=True))
        self.cfg.set_area('web', web, version)
        gui = self.cfg.get_web_cfg()['gui']
        self.assertEqual((gui['allow_plain'], gui['behind_proxy']), (False, False))
        self.assertEqual(gui['port'], WEB['gui']['port'])          # the rest was taken
        self.assertEqual(net_admin.web_widened({'gui': WEB['gui']}, {'gui': web['gui']}), [])


if __name__ == '__main__':
    unittest.main()
