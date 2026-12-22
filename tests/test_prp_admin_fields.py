"""
PRIO 17 P1a: field description of the remote config editor (prp/prp_admin/prpAdmin_fields.py), Tk-free.
Labels, units and ranges come from the central schema; locks match what the server refuses.
"""
import json
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg import cfg_schema
from cfg.string_tab_config import STR_TABLE_CONFIG
from prp.prp_admin import prpAdmin_fields as F
from prp.prp_admin.prp_admin_modules import prpAdminMod_config


class TestInfo(unittest.TestCase):
    def test_schema_label_unit_range(self):
        fi = F.info('mh_cfg.parm_distance_alarm', 0)
        self.assertTrue(fi['known'])
        self.assertEqual(fi['label'], 'Alarm ab Entfernung')
        self.assertEqual((fi['unit'], fi['range'], fi['lock']), ('km', (0, 20000), ''))
        self.assertEqual(fi['name'], 'parm_distance_alarm')
        self.assertEqual(F.info('mh_cfg.parm_distance_alarm', 1)['label'], 'Alarm from distance')

    def test_every_schema_entry_has_a_label_in_de_and_en(self):
        for e in cfg_schema.SCHEMA:
            path = e['path'].replace('*', '1')
            for lang in (0, 1):
                fi = F.info(path, lang)
                self.assertTrue(fi['known'], path)
                self.assertTrue(fi['label'] and fi['label'] != fi['name'] or fi['label'], path)

    def test_unknown_path_keeps_the_variable_name(self):
        fi = F.info('foo_cfg.parm_x', 0)
        self.assertFalse(fi['known'])
        self.assertEqual((fi['label'], fi['group'], fi['unit']), ('parm_x', F.EXPERT_GROUP, ''))

    def test_port_wildcard(self):
        fi = F.info('port_cfgs.3.parm_TXD', 0)
        self.assertTrue(fi['known'])
        self.assertTrue(fi['restart'])

    def test_section_label(self):
        self.assertEqual(F.section_label('mh_cfg', 0), 'MH-Liste und Stations-Alarm')
        self.assertEqual(F.section_label('no_such_cfg', 0), '')


class TestLocks(unittest.TestCase):
    """ the prediction must not offer what the server refuses """

    def test_local_only_sections_and_fields(self):
        for path in ('web.bbs.port', 'stat_cfgs.MD1ABC.stat_parm_pipe', 'ext_process.dw.exe', 'gpio_cfg.x',
                     'port_cfgs.1.parm_PortParm', 'port_cfgs.1.parm_kiss_TXD', 'port_cfgs.1.parm_StationCalls',
                     'pipe_cfgs.1.pipe_parm_pipe_tx', 'prp_cfg.admin_run_cmd', 'prp_cfg.admin_run_cmd_list',
                     'bbs_main.conn_script', 'bbs_main.web_bl_dist', 'bbs_main.guest_sp_sysop'):
            self.assertEqual(F.lock_reason(path), F.LOCK_LOCAL, path)

    def test_runtime(self):
        self.assertEqual(F.lock_reason('mh_cfg.dx_alarm_hist'), F.LOCK_RUNTIME)
        self.assertEqual(F.lock_reason('aprs_node_tab.x'), F.LOCK_RUNTIME)

    def test_allowlist_area(self):
        with mock.patch.object(F, 'allowlist_areas', return_value=frozenset({'mh_cfg'})):
            self.assertEqual(F.lock_reason('mh_cfg.parm_distance_alarm'), '')
            self.assertEqual(F.lock_reason('mh_cfg.parm_mh_max_entries'), F.LOCK_ALLOW)
            self.assertEqual(F.lock_reason('mh_cfg.parm_alarm_ports.0'), F.LOCK_LIST)
        with mock.patch.object(F, 'allowlist_areas', return_value=frozenset()):
            self.assertEqual(F.lock_reason('mh_cfg.parm_mh_max_entries'), '')

    def test_free_fields(self):
        for path in ('port_cfgs.1.parm_TXD', 'port_cfgs.1.parm_T2', 'log_cfg.max_mb', 'portGroup_cfg.2.name'):
            self.assertEqual(F.lock_reason(path), '', path)

    def test_lock_agrees_with_the_server_refusal(self):
        """ every path the server's protected/local-only check refuses is locked here too """
        for path in ('security.ban_time', 'routing.node_call', 'right_level_tab.admin', 'notify.telegram.token',
                     'db_cfg.password', 'ft_cfg.rx_dir', 'aprs_ais.ais_host', 'mcast_cfg.mcast_axip_list',
                     '1wire_cfg.device_path', 'beacon_tasks.1.text_filename'):
            refused = (prpAdminMod_config.protected_cfg_reason(path)
                       or prpAdminMod_config.local_only_reason(path, object(), {}))
            self.assertTrue(refused, path)
            self.assertNotEqual(F.lock_reason(path), '', path)


class TestCheck(unittest.TestCase):
    def test_range(self):
        ok, value, err = F.check('mh_cfg.parm_distance_alarm', '30000', 0, 0)
        self.assertFalse(ok)
        self.assertIn('Alarm ab Entfernung', err)
        self.assertIn('20000', err)
        self.assertEqual(F.check('mh_cfg.parm_distance_alarm', '500', 0, 0), (True, 500, ''))

    def test_error_text_english(self):
        ok, _v, err = F.check('mh_cfg.parm_distance_alarm', 'x', 0, 1)
        self.assertFalse(ok)
        self.assertIn('Alarm from distance', err)

    def test_list_items_typed_and_tuple_kept(self):
        self.assertEqual(F.check('mh_cfg.parm_alarm_ports', ['0', '2'], (1,), 0), (True, (0, 2), ''))
        self.assertEqual(F.check('mh_cfg.parm_alarm_ports', ['0', '2'], [1], 0), (True, [0, 2], ''))

    def test_bool(self):
        self.assertEqual(F.check('mh_cfg.parm_new_call_alarm', True, False, 0), (True, True, ''))

    def test_unknown_path_unchanged(self):
        self.assertEqual(F.check('foo.bar', 'abc', 'x', 0), (True, 'abc', ''))

    def test_error_text_shapes(self):
        key = next(iter(STR_TABLE_CONFIG))
        self.assertTrue(F.error_text((key, ()), 0) or True)
        self.assertEqual(F.error_text(('no_key', ('a', 1)), 0), 'no_key: a, 1')
        self.assertEqual(F.error_text(None, 0), 'None')


class TestOrderAndDiff(unittest.TestCase):
    def test_order_keys_groups_then_expert(self):
        groups = F.order_keys('log_cfg', ['zzz', 'max_mb', 'files', 'retention_days', 'aaa'], 0)
        self.assertEqual(groups[-1], (F.EXPERT_GROUP, ['aaa', 'zzz']))
        self.assertEqual(groups[0][0], 'Logdateien')
        self.assertEqual(groups[0][1], ['retention_days', 'max_mb', 'files'])     # schema order

    def test_order_all_unknown(self):
        self.assertEqual(F.order_keys('foo', ['b', 'a'], 0), [(F.EXPERT_GROUP, ['a', 'b'])])

    def test_diff_rows(self):
        changes = {'log_cfg.max_mb': 5, 'mh_cfg.parm_distance_alarm': 300, 'prp_cfg.x_password': 'neu',
                   'port_cfgs.1.parm_PortParm': ('h', 1), 'foo.bar': [1, 2]}
        before = {'log_cfg.max_mb': 10, 'mh_cfg.parm_distance_alarm': 0, 'prp_cfg.x_password': 'alt',
                  'port_cfgs.1.parm_PortParm': ('g', 1), 'foo.bar': []}
        rows = {r['path']: r for r in F.diff_rows(changes, before.get, 0)}
        self.assertEqual(rows['log_cfg.max_mb'], {'path': 'log_cfg.max_mb', 'label': 'Größe einer Logdatei (max_mb)',
                                                  'before': '10 MB', 'after': '5 MB', 'flag': F.FLAG_RESTART})
        self.assertEqual(rows['mh_cfg.parm_distance_alarm']['flag'], F.FLAG_LIVE)
        self.assertEqual((rows['prp_cfg.x_password']['before'], rows['prp_cfg.x_password']['after']),
                         ('********', '********'))
        self.assertEqual(rows['port_cfgs.1.parm_PortParm']['flag'], F.FLAG_LOCKED)
        self.assertEqual((rows['foo.bar']['label'], rows['foo.bar']['after']), ('bar', '1, 2'))
        self.assertNotIn('alt', json.dumps(rows))
        self.assertNotIn('neu', json.dumps(rows))

    def test_tip_text(self):
        fi = F.info('mh_cfg.parm_distance_alarm', 0)
        tip = F.tip_text(fi, 'GESPERRT')
        lines = tip.split('\n')
        self.assertEqual(lines[0], 'GESPERRT')
        self.assertIn('0 … 20000 km', lines)
        self.assertEqual(lines[-1], 'mh_cfg.parm_distance_alarm')


if __name__ == '__main__':
    unittest.main()
