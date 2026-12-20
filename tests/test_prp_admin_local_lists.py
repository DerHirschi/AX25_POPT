import cli  # noqa: F401  (import order: avoids circular imports)
"""
R18 (KOORDINATION>PRP-25):
- P4-M1: the file of a 'File' beacon is set locally only - by path and inside the beacon list
  (entry by entry; moving/deleting entries with their stored file stays possible).
- P4-S1: APRS-IS server, AXIP addresses of MCast members and the AXIP address of a BBS forward local only.
- P4-S3: a local-only field left out of a new value keeps the stored value.
- block_list: writable after login, but our own calls cannot be blocked.
"""
import copy
import json
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.default_config import getNew_BEACON_cfg, getNew_port_cfg, getNew_station_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin
from prp.prp_admin import cfg_apply
from prp.prp_admin.prp_admin_modules import prpAdminMod_config
from prp.prp_admin.prp_admin_modules.prpAdminMod_config import AdminConfigModule, _cfg_encode


def _beacon(text='', filename='', typ='Text'):
    b = getNew_BEACON_cfg()
    b.update(text=text, text_filename=filename, typ=typ)
    return b


class _Core:
    def __init__(self):
        self.calls = []

    def reinit_beacon_task(self):
        self.calls.append('beacon')


class LocalListsTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        patcher = patch.object(prpAdminMod_config, 'POPT_CFG', self.cfg)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg.set_Beacon_tasks([_beacon('eins'), _beacon(filename='data/bake.txt', typ='File'), _beacon('drei')])
        self.core = _Core()
        root = SimpleNamespace(prp_rights=None, port_handler=self.core)
        handler = SimpleNamespace(prp_root=root, uid='TEST1:TEST2', has_admin_access=True, remote_logged_in=True)
        self.mod = AdminConfigModule(handler)

    def _set(self, key, value):
        req = {'op': 'set', 'key': key, 'value': _cfg_encode(value)}
        return json.loads(self.mod.handle(json.dumps(req).encode('utf-8')).decode('utf-8'))

    def _files(self):
        return [b.get('text_filename') for b in copy.deepcopy(self.cfg.get_Beacon_tasks())]

    def _refused(self, key, value):
        ret = self._set(key, value)
        self.assertEqual(ret['status'], 'error', key)
        return ret['reason']

    # -- P4-M1 beacon file --------------------------------------------------------------------
    def test_beacon_file_by_path_refused(self):
        self.assertIn('text_filename', self._refused('beacon_tasks.0.text_filename', 'data/UserDB.json'))
        self._refused('beacon_tasks.1.text_filename', '/etc/shadow')
        self.assertEqual(self._files(), ['', 'data/bake.txt', ''])
        self.assertEqual(self.core.calls, [])

    def test_beacon_entry_with_file_refused(self):
        self._refused('beacon_tasks.0', _beacon(filename='data/UserDB.json', typ='File'))
        self.assertEqual(self._files(), ['', 'data/bake.txt', ''])

    def test_whole_list_new_file_refused(self):
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks())
        tasks[0]['text_filename'], tasks[0]['typ'] = '/etc/shadow', 'File'
        self._refused('beacon_tasks', tasks)
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks()) + [_beacon(filename='popt_cfg.popt', typ='File')]
        self._refused('beacon_tasks', tasks)                     # new entry with a file
        self.assertEqual(self._files(), ['', 'data/bake.txt', ''])

    def test_whole_list_other_changes_allowed(self):
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks())
        tasks[1]['text'] = 'neu'
        tasks.append(_beacon('vier'))                              # new entry without a file
        self.assertEqual(self._set('beacon_tasks', tasks)['status'], 'ok')
        self.assertEqual(self._files(), ['', 'data/bake.txt', '', ''])
        self.assertEqual(self.core.calls, ['beacon'])

    def test_delete_and_move_entries_with_their_file(self):
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks())
        del tasks[0]                                               # file beacon moves to index 0
        self.assertEqual(self._set('beacon_tasks', tasks)['status'], 'ok')
        self.assertEqual(self._files(), ['data/bake.txt', ''])

    def test_missing_file_kept_but_never_moved(self):
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks())
        del tasks[1]['text_filename']                              # older client without the field
        self.assertEqual(self._set('beacon_tasks', tasks)['status'], 'ok')
        self.assertEqual(self._files(), ['', 'data/bake.txt', ''])
        tasks = copy.deepcopy(self.cfg.get_Beacon_tasks())[1:]
        for t in tasks:
            t.pop('text_filename')
        self.assertEqual(self._set('beacon_tasks', tasks)['status'], 'ok')    # length changed: no fill
        self.assertEqual(self._files(), [None, None])

    # -- P4-S1 network endpoints --------------------------------------------------------------
    def test_network_endpoints_local_only(self):
        self._refused('aprs_ais.ais_host', ['198.51.100.7', 14580])
        ais = copy.deepcopy(self.cfg.get_CFG_by_key('aprs_ais'))
        ais['ais_host'] = ('198.51.100.7', 14580)
        self._refused('aprs_ais', ais)
        self._refused('mcast_cfg.mcast_axip_list.MD1XXX', ['198.51.100.7', 10093])
        mcast = copy.deepcopy(self.cfg.get_MCast_CFG())
        mcast['mcast_axip_list'] = {'MD1XXX': ('198.51.100.7', 10093)}
        self._refused('mcast_cfg', mcast)
        bbs = copy.deepcopy(self.cfg.get_BBS_cfg())
        bbs['fwd_bbs_cfg'] = {'MD2BBS': {'axip_add': ('198.51.100.7', 10093)}}
        self._refused('bbs_main', bbs)
        self.assertEqual(self.cfg.get_MCast_CFG()['mcast_axip_list'], {})

    def test_other_fields_of_these_sections_stay_writable(self):
        ais = copy.deepcopy(self.cfg.get_CFG_by_key('aprs_ais'))
        host = tuple(ais['ais_host'])
        ais.pop('ais_host')                                        # left out -> stays
        ais['ais_filter'] = 'r/1/2/50'
        self.assertEqual(self._set('aprs_ais', ais)['status'], 'ok')
        self.assertEqual(tuple(self.cfg.get_CFG_by_key('aprs_ais')['ais_host']), host)
        self.assertEqual(self._set('mcast_cfg.mcast_default_ch', 2)['status'], 'ok')

    # -- P4-S3 port without device ------------------------------------------------------------
    def test_port_without_local_fields_keeps_them(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_PortName='P0', parm_PortTyp='AXIP', parm_PortParm=('192.0.2.1', 10093))
        self.cfg.set_port_CFG_fm_id(0, port)
        new = {k: v for k, v in copy.deepcopy(port).items() if k not in ('parm_PortParm', 'parm_PortTyp')}
        new['parm_PortName'] = 'Neu'
        self.assertEqual(self._set('port_cfgs.0', new)['status'], 'ok')
        stored = self.cfg.get_port_CFG_fm_id(0)
        self.assertEqual((stored['parm_PortName'], tuple(stored['parm_PortParm']), stored['parm_PortTyp']),
                         ('Neu', ('192.0.2.1', 10093), 'AXIP'))

    # -- R19d (KOORDINATION>PRP-29, CONFIG>PRP-5): web and security wholly local -----------------
    def test_web_and_security_local_only(self):
        for key, value in (('security', {}), ('security.enabled', False), ('security.rules', {}),
                           ('web', {}), ('web.sys.allow_plain', True), ('web.bbs.port', 8080)):
            self.assertIn('not writable remotely', self._refused(key, value), key)

    def test_same_list_as_the_central_one(self):
        from cfg.schema import LOCAL_ONLY_SECTIONS
        self.assertEqual(prpAdminMod_config._PROTECTED_TOP_KEYS, frozenset(LOCAL_ONLY_SECTIONS))
        for section in LOCAL_ONLY_SECTIONS:
            self.assertIn('not writable remotely', self._refused(section, {}), section)

    # -- block list -----------------------------------------------------------------------------
    def test_block_list_writable_but_not_against_own_calls(self):
        st = getNew_station_cfg()
        st['stat_parm_Call'] = 'MD1OWN'
        self.cfg._config['stat_cfgs']['MD1OWN'] = st
        self.assertEqual(self._set('block_list', {0: {'MD9BAD': 2}})['status'], 'ok')
        self.assertEqual(self.cfg.get_block_list_by_id(0), {'MD9BAD': 2})
        self.assertIn('MD1OWN', self._refused('block_list', {0: {'MD9BAD': 2, 'MD1OWN-7': 1}}))
        self._refused('block_list.1', {'MD1OWN': 2})
        self.assertEqual(self.cfg.get_block_list(), {0: {'MD9BAD': 2}})
        self.assertEqual(self._set('block_list.0.MD9BAD', 0)['status'], 'ok')       # unblock

    def test_own_calls(self):
        port = getNew_port_cfg()
        port.update(parm_PortNr=0, parm_StationCalls=['MD3STA-2'])
        self.cfg._config['port_cfgs'][0] = port
        self.cfg._config['stat_cfgs']['MD1OWN-1'] = getNew_station_cfg()
        self.assertTrue({'MD1OWN', 'MD3STA'} <= cfg_apply.own_calls(self.cfg))


if __name__ == '__main__':
    unittest.main()
