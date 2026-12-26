import cli  # noqa: F401  (test convention: import order like PoPT)
"""
R42 block A (DEV-Koordination / DEV-BBS): bbs_main['auto_conn'] (Allow Outgoing Connects) is the master switch for
outgoing forward calls. Factory value True; a config of schema < 5 gets the stored value True once (it had no
effect before, an installation must not stop forwarding without notice); afterwards the sysop's value stays.
An import never switches it on. Per partner three windows conn_window / pn_window / bl_window, factory value
'always' (all empty), taken over by an import.
"""
import unittest

from cfg import cfg_migrate as M
from cfg import cfg_transfer as T
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg


class AutoConn(unittest.TestCase):

    def test_factory_value(self):
        self.assertIs(getNew_BBS_cfg()['auto_conn'], True)

    def test_migration_never_switches(self):
        # U-5 (KOORDINATION>CONFIG-47): a stored value stays, also from a file before schema 5; with forward
        # partners a stored False gives a WARNING and a monitor notice
        from cfg import cfg_notices
        cfg_notices.reset()
        self.addCleanup(cfg_notices.reset)
        old = {M.SCHEMA_KEY: 4, 'bbs_main': {'user': 'MD1BBS', 'auto_conn': False, 'fwd_bbs_cfg': {'MD2BBS': {}}}}
        with self.assertLogs('PoPT', level='WARNING') as logs:
            M.migrate_main_cfg(old, backup=False)
        self.assertIs(old['bbs_main']['auto_conn'], False)
        self.assertIn('auto_conn', '\n'.join(logs.output))
        self.assertEqual([key for key, _args in cfg_notices.pending()], ['cfg_note_auto_conn_off'])
        self.assertEqual(old[M.SCHEMA_KEY], M.CFG_SCHEMA)

    def test_no_notice_without_partners_or_when_on(self):
        from cfg import cfg_notices
        cfg_notices.reset()
        self.addCleanup(cfg_notices.reset)
        for bbs in ({'auto_conn': False, 'fwd_bbs_cfg': {}}, {'auto_conn': True, 'fwd_bbs_cfg': {'MD2BBS': {}}}):
            M.migrate_main_cfg({M.SCHEMA_KEY: 4, 'bbs_main': dict(bbs)}, backup=False)
        self.assertEqual(cfg_notices.pending(), [])

    def test_downgrade_upgrade_keeps_sysop_value(self):
        # a version that keeps unknown keys lowers only cfg_schema: the step list stays
        cfg = {M.SCHEMA_KEY: 4, 'bbs_main': {'auto_conn': False}}
        M.migrate_main_cfg(cfg, backup=False)
        self.assertEqual(cfg[M.STEPS_KEY], M.all_steps())
        cfg[M.SCHEMA_KEY] = 4
        M.migrate_main_cfg(cfg, backup=False)
        self.assertIs(cfg['bbs_main']['auto_conn'], False)
        self.assertEqual(cfg[M.SCHEMA_KEY], M.CFG_SCHEMA)

    def test_step_list_of_a_newer_version_kept(self):
        cfg = {M.SCHEMA_KEY: 4, M.STEPS_KEY: [1, 2, 3, 4, 5, 6, 7, 'x', True], 'bbs_main': {'auto_conn': False}}
        M.migrate_main_cfg(cfg, backup=False)
        self.assertEqual(cfg[M.STEPS_KEY], [1, 2, 3, 4, 5, 6, 7])

    def test_file_without_list_counts_its_schema(self):
        cfg = {M.SCHEMA_KEY: 5, 'bbs_main': {'auto_conn': False}}  # written by a version before the list
        M.migrate_main_cfg(cfg, backup=False)
        self.assertEqual(cfg[M.STEPS_KEY], M.all_steps())

    def test_failed_step_not_listed(self):
        cfg = {M.SCHEMA_KEY: 1, 'dualPort_cfg': {0: 'broken'}}
        from unittest import mock
        with mock.patch.object(M, '_STEPS', ((2, lambda c: False),) + M._STEPS[2:]):
            M.migrate_main_cfg(cfg, backup=False)
        self.assertNotIn(2, cfg[M.STEPS_KEY])
        self.assertEqual(cfg[M.SCHEMA_KEY], 1)

    def test_migration_without_bbs(self):
        cfg = {M.SCHEMA_KEY: 4}
        M.migrate_main_cfg(cfg, backup=False)
        self.assertNotIn('bbs_main', cfg)                   # the defaults bring the factory value True

    def test_import_never_switches_on(self):
        self.assertIn(('auto_conn',), T.IMPORT_NEVER_SWITCHED_ON['bbs_main'])


class FwdWindows(unittest.TestCase):

    def test_factory_always(self):
        cfg = getNew_BBS_FWD_cfg()
        for key in ('conn_window', 'pn_window', 'bl_window'):
            self.assertEqual(cfg[key], {'window_from': '', 'window_to': '', 'window_days': []}, key)
        cfg['conn_window']['window_days'].append(0)               # every partner has its own dict
        self.assertEqual(getNew_BBS_FWD_cfg()['conn_window']['window_days'], [])

    def test_import_takes_them(self):
        for rules in (T.IMPORT_LOCAL_PATHS, T.IMPORT_NEVER_SWITCHED_ON):
            for path in rules.get('bbs_main', ()):
                self.assertNotIn(path[-1], ('conn_window', 'pn_window', 'bl_window'), path)


if __name__ == '__main__':
    unittest.main()
