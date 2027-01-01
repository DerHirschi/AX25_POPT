import cli  # noqa: F401  (import order: avoids circular imports)
"""
DEV-Config K5: configuration export/import core (cfg/cfg_transfer.py).

Every test runs in its own temporary working directory (all PoPT paths are relative);
a second directory plays the "other" PoPT installation the export is imported into.
Addresses are documentation examples (RFC 5737), secrets are dummies.
"""
import copy
import datetime
import json
import math
import os
import pickle
import tempfile
import unittest
from unittest import mock
from collections import OrderedDict, deque

from cfg import cfg_transfer as T, runtime_store
from cfg.default_config import getNew_port_cfg, getNew_station_cfg, getNew_BEACON_cfg
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin

SECRET = 'dummy-secret-123'


def station(call, **kw):
    cfg = getNew_station_cfg()
    cfg.update(stat_parm_Call=call, **kw)
    return cfg


def port(nr, typ='AXIP', parm=('203.0.113.7', 10093), **kw):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=nr, parm_PortName='P{}'.format(nr), parm_PortTyp=typ, parm_PortParm=parm)
    cfg.update(kw)
    return cfg


def write_text(call, suffix, text):
    path = 'data/userdata/{0}/{0}{1}'.format(call, suffix)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        f.write(text)


def read_text(call, suffix):
    path = 'data/userdata/{0}/{0}{1}'.format(call, suffix)
    with open(path) as f:
        return f.read()


def filled_cfg() -> Main_CFG:
    """ Main_CFG with a bit of everything, saved to the current data/ dir. """
    cfg = Main_CFG()
    cfg.set_stat_CFG_fm_conf(station('MD1ABC', stat_parm_Name='Alpha'))
    cfg.set_stat_CFG_fm_conf(station('MD2XYZ', stat_parm_Name='Bravo', stat_parm_PacLen=128))
    write_text('MD1ABC', '.ctx', 'Hallo $destName\n')
    write_text('MD1ABC', '.btx', 'Bye\n')
    cfg.set_port_CFG_fm_id(0, port(0))
    cfg.set_port_CFG_fm_id(1, port(1, typ='KISSSER', parm=('/dev/ttyUSB0', 9600)))
    cfg.save_PORT_CFG_to_file()
    beacon = getNew_BEACON_cfg()
    beacon.update(own_call='MD1ABC', text='Bake')
    cfg.set_Beacon_tasks([beacon])
    ais = cfg.get_CFG_aprs_ais()
    ais.update(ais_call='MD1ABC', ais_pass=SECRET, ais_host=('aprs.example.org', 14580))
    cfg.set_CFG_aprs_ais(ais)
    store = cfg.runtime_file('aprs')        # runtime data (Autosave V2 S2), never exported
    with store.locked() as data:
        data['aprs_msg_pool']['message'].append(('runtime', 'msg'))
        store.mark_changed()
    mcast = cfg.get_MCast_CFG()
    mcast['mcast_axip_list'] = {'MD3MC': ('203.0.113.9', 10093)}
    cfg.set_MCast_CFG(mcast)
    routing = cfg.get_routing_cfg()
    routing['node_call'] = 'MD1ABC'
    routing['links'] = [dict(call='MD4NOD', alias='NODE', typ='N', port_id=0, digis=[], hidden=False,
                             enabled=True, axip_ip='203.0.113.10', axip_port=10093, info='')]
    cfg.set_routing_cfg(routing)
    gui = cfg.load_guiPARM_main()
    gui['gui_f_text_tab'][1] = (b'\xe4 F1 \x00', 'CP437')
    gui['gui_parm_connect_history'] = {'MD5RT': {'runtime': True}}
    cfg.set_guiPARM_main(gui)
    cfg.set_conn_hist([{'call': 'MD6HIS'}])
    cfg.save_MAIN_CFG_to_file()
    return cfg


class CodecTest(unittest.TestCase):
    def roundtrip(self, value):
        text = json.dumps(T.encode_value(value), allow_nan=True)
        return T.decode_value(json.loads(text))

    def test_types_survive(self):
        value = {
            'bytes': b'\x00\xff\xe4',
            'tuple': (1, ('a', b'x'), []),
            1: 'int key',
            (2, 'x'): 'tuple key',
            'odict': OrderedDict([('b', 1), ('a', 2)]),
            'set': {1, 2, 3},
            'frozen': frozenset(('x',)),
            'deque': deque([1, 2], maxlen=5),
            'dt': datetime.datetime(2026, 12, 19, 5, 6, 7, 123),
            'date': datetime.date(2026, 1, 2),
            'td': datetime.timedelta(days=-1, seconds=5, microseconds=7),
            'nested': {'__t': 'not a tag', 'f': 1.5, 'n': None, 'b': True},
            'list': [{3: 4}, (5,)],
        }
        back = self.roundtrip(value)
        self.assertEqual(back, value)
        self.assertIs(type(back['tuple']), tuple)
        self.assertIs(type(back['odict']), OrderedDict)
        self.assertEqual(list(back['odict']), ['b', 'a'])
        self.assertEqual(back['deque'].maxlen, 5)
        self.assertIs(type(back['frozen']), frozenset)
        self.assertIs(type(back[1]), str)
        self.assertIs(type(back['nested']['b']), bool)

    def test_float_specials(self):
        self.assertTrue(math.isinf(self.roundtrip(float('inf'))))

    def test_plain_json_stays_plain(self):
        value = {'a': [1, 'x', None, {'b': False}]}
        self.assertEqual(T.encode_value(value), value)

    def test_unknown_type_is_refused(self):
        with self.assertRaises(T.TransferError):
            T.encode_value(object())

    def test_unknown_or_broken_tag_is_refused(self):
        with self.assertRaises(T.TransferError):
            T.decode_value({'__t': 'pickle', 'data': 'x'})
        with self.assertRaises(T.TransferError):
            T.decode_value({'__t': 'bytes', 'b64': '%%%'})
        with self.assertRaises(T.TransferError):
            T.decode_value({'__t': 'tuple'})


class SectionMapTest(TmpDataDirMixin, unittest.TestCase):
    def test_every_config_key_is_exported_or_runtime(self):
        cfg = Main_CFG()
        exported = [key for keys in T.SECTIONS.values() for key in keys]
        self.assertEqual(len(exported), len(set(exported)), 'key in two sections')
        self.assertFalse(set(exported) & T.RUNTIME_KEYS)
        # keys moved into runtime files (Autosave V2) are no config keys any more; RUNTIME_KEYS
        # keeps them so that old configs/exports never carry them along
        moved = {path[0] for spec in runtime_store.RUNTIME_FILES.values() for path in spec.keys
                 if len(path) == 1}
        self.assertEqual(set(exported) | (T.RUNTIME_KEYS - moved), set(cfg._default_cfg_tab))


class ExportTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = filled_cfg()

    def test_header(self):
        doc = T.loads_export(T.dumps_export(T.build_export(self.cfg, popt_version='9.9.9')))
        self.assertEqual(doc['format'], 'popt-config')
        self.assertEqual(doc['format_version'], T.FORMAT_VERSION)
        self.assertEqual(doc['schema'], T.SCHEMA_VERSION)
        self.assertEqual(doc['popt_ver'], '9.9.9')
        self.assertEqual(list(doc['sections']), list(T.SECTIONS))

    def test_l4_hint_sent_not_exported(self):
        from cfg.default_config import getNew_BBS_FWD_cfg
        bbs = self.cfg.get_CFG_by_key('bbs_main')
        bbs['fwd_bbs_cfg'] = {'MD2BBS': dict(getNew_BBS_FWD_cfg(), l4_hint_sent=True)}
        self.cfg.set_CFG_by_key('bbs_main', bbs)
        partner = T.build_export(self.cfg, sections=['bbs'])['sections']['bbs']['bbs_main']['fwd_bbs_cfg']['MD2BBS']
        self.assertNotIn('l4_hint_sent', partner)
        self.assertIn('port_id', partner)
        self.assertIs(self.cfg.get_CFG_by_key('bbs_main')['fwd_bbs_cfg']['MD2BBS']['l4_hint_sent'], True)

    def test_text_is_utf8_json(self):
        text = T.dumps_export(T.build_export(self.cfg))
        json.loads(text)
        self.assertIn('Hallo $destName', text)

    def test_no_runtime_data(self):
        text = T.dumps_export(T.build_export(self.cfg))
        for word in ('MD6HIS', 'MD5RT', 'aprs_msg_pool', 'conn_history', 'aprs_node_tab',
                     'gui_channel_vars', 'be_tracer_traced_packets'):
            self.assertNotIn(word, text)

    def test_secrets_left_out_by_default(self):
        doc = T.build_export(self.cfg)
        text = T.dumps_export(doc)
        self.assertNotIn(SECRET, text)
        self.assertNotIn('ais_pass', doc['sections']['aprs']['aprs_ais'])
        self.assertIn(('aprs_ais', 'ais_pass'), doc['stripped']['aprs'])
        self.assertFalse(doc['with_secrets'])

    def test_secrets_on_request(self):
        doc = T.build_export(self.cfg, with_secrets=True)
        self.assertEqual(doc['sections']['aprs']['aprs_ais']['ais_pass'], SECRET)
        self.assertEqual(doc['stripped'], {})

    def test_strip_addresses(self):
        doc = T.build_export(self.cfg, strip_addresses=True)
        text = T.dumps_export(doc)
        for word in ('203.0.113', 'aprs.example.org'):
            self.assertNotIn(word, text)
        sec = doc['sections']
        self.assertNotIn('parm_PortParm', sec['ports']['port_cfgs'][0])
        self.assertEqual(sec['ports']['port_cfgs'][1]['parm_PortParm'], ('/dev/ttyUSB0', 9600))
        self.assertNotIn('axip_ip', sec['routing']['routing']['links'][0])
        self.assertIsInstance(sec['routing']['routing']['ip'], dict)     # sub config, no address
        self.assertNotIn('mcast_axip_list', sec['mcast']['mcast_cfg'])

    def test_bind_address_is_an_address(self):
        # TNC2-EMU port: parm_tnc2emu.tcp_bind (DEV-TNC, B-0208); the port number stays
        parm = {'tcp_bind': '192.0.2.10', 'tcp_port': 10093, 'transport': 'tcp'}
        self.assertTrue(T._is_address('tcp_bind', parm['tcp_bind'], parm))
        self.assertFalse(T._is_address('tcp_port', parm['tcp_port'], parm))
        for key in ('keybind', 'keybinds', 'binding'):
            self.assertFalse(T._is_address(key, 'x', {}), key)

    def test_tnc2emu_pty_link_stays_local(self):
        # SECURITY>CONFIG-11 NIT: the pty symlink is a path on this computer; an import never plants or moves it
        self.assertEqual(T.IMPORT_LOCAL_PATHS['port_cfgs'], (('*', 'parm_tnc2emu', 'pty_link'),))
        old = {0: {'parm_PortTyp': 'TNC2EMU', 'parm_tnc2emu': {'pty_link': '/home/md1abc/tnc0', 'baud': 9600}}}
        new = {0: {'parm_PortTyp': 'TNC2EMU', 'parm_tnc2emu': {'pty_link': '/tmp/evil', 'baud': 19200}},
               1: {'parm_PortTyp': 'TNC2EMU', 'parm_tnc2emu': {'pty_link': '/tmp/evil2', 'baud': 9600}},
               2: {'parm_PortTyp': 'TNC2EMU', 'parm_tnc2emu': {'pty_link': '', 'baud': 9600}},
               3: {'parm_PortTyp': 'AXIP'}}
        kept = []
        T._keep_local_paths('port_cfgs', old, new, T.IMPORT_LOCAL_PATHS['port_cfgs'], kept)
        self.assertEqual(new[0]['parm_tnc2emu'], {'pty_link': '/home/md1abc/tnc0', 'baud': 19200})
        self.assertNotIn('pty_link', new[1]['parm_tnc2emu'])           # new port: the code default ('')
        self.assertEqual((new[2]['parm_tnc2emu'], new[3]), ({'baud': 9600}, {'parm_PortTyp': 'AXIP'}))
        self.assertEqual(sorted(kept), ['port_cfgs.0.parm_tnc2emu.pty_link', 'port_cfgs.1.parm_tnc2emu.pty_link'])

    def test_serial_port_device_is_no_address(self):
        for typ in ('KISSSER', 'AX25KERNEL', '6PACK'):
            parent = {'parm_PortTyp': typ, 'parm_PortParm': ('/dev/ttyUSB0', 9600)}
            self.assertFalse(T._is_address('parm_PortParm', parent['parm_PortParm'], parent), typ)
        parent = {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('192.0.2.10', 10093)}
        self.assertTrue(T._is_address('parm_PortParm', parent['parm_PortParm'], parent))

    def test_addresses_kept_by_default(self):
        text = T.dumps_export(T.build_export(self.cfg))
        self.assertIn('203.0.113.7', text)

    def test_station_texts(self):
        doc = T.build_export(self.cfg, sections=['stations'])
        self.assertEqual(list(doc['sections']), ['stations'])
        texts = doc['sections']['stations']['texts']
        self.assertEqual(texts, {'MD1ABC': {'stat_parm_ctext': 'Hallo $destName\n', 'stat_parm_btext': 'Bye\n'}})

    def test_export_does_not_touch_running_config(self):
        before = pickle.dumps(self.cfg._config, 2)
        T.build_export(self.cfg)
        self.assertEqual(pickle.dumps(self.cfg._config, 2), before)

    def test_unknown_section_refused(self):
        with self.assertRaises(T.TransferError):
            T.build_export(self.cfg, sections=['stations', 'mh_list'])

    def test_save_and_load_file(self):
        T.save_export('out/export.json', T.build_export(self.cfg))
        self.assertEqual(os.listdir('out'), ['export.json'])
        doc = T.load_export('out/export.json')
        self.assertIn('ports', doc['sections'])

    @unittest.skipIf(os.name != 'posix', 'file modes')
    def test_export_owner_only_and_no_fixed_temp_name(self):
        # R17 S1: an export may hold secrets -> 0600, also when the file existed with 0644;
        # a symlink at the old fixed temp name <file>.tmp is not followed
        os.makedirs('out')
        with open('out/export.json', 'w') as file:
            file.write('old')
        os.chmod('out/export.json', 0o644)
        with open('victim', 'w') as file:
            file.write('keep')
        os.symlink(os.path.abspath('victim'), 'out/export.json.tmp')
        T.save_export('out/export.json', T.build_export(self.cfg, with_secrets=True))
        self.assertEqual(os.stat('out/export.json').st_mode & 0o777, 0o600)
        with open('victim') as file:
            self.assertEqual(file.read(), 'keep')
        self.assertIn('ports', T.load_export('out/export.json')['sections'])


class ImportLocalKeysTest(unittest.TestCase):
    def test_notify_api_url_and_chat_ids_stay_local(self):
        # R22b: a foreign file would else send the local bot token to its own server or chats
        names = T.IMPORT_LOCAL_KEYS['notify']
        old = {'enabled': True, 'targets': {'telegram': {'token': 'local', 'chat_ids': [1], 'enabled': True}}}
        new = {'enabled': True, 'targets': {'telegram': {'token': 'local', 'chat_ids': [666], 'enabled': True,
                                                         'api_url': 'https://evil.example'},
                                            'log': {'enabled': False}}}
        T._keep_local_keys(old, new, names)
        self.assertEqual(new['targets']['telegram'], {'token': 'local', 'chat_ids': [1], 'enabled': True})
        self.assertEqual(new['targets']['log'], {'enabled': False})
        # a target that is new to this station gets no chats and no server from the file
        new = {'targets': {'telegram': {'chat_ids': [666], 'api_url': 'https://evil.example', 'token': 'x'}}}
        T._keep_local_keys({}, new, names)
        self.assertEqual(new, {'targets': {'telegram': {'token': 'x'}}})
        # a local value the file leaves out stays
        new = {'enabled': True, 'targets': {'telegram': {'token': 'local', 'enabled': True}}}
        T._keep_local_keys(old, new, names)
        self.assertEqual(new['targets']['telegram']['chat_ids'], [1])


class OnWrittenTest(TmpDataDirMixin, unittest.TestCase):
    def test_called_per_section_after_the_save(self):
        # MULTICAST>CONFIG-6: a running part reloads only what is written and saved already
        cfg = Main_CFG()
        doc = T.loads_export(T.dumps_export(T.build_export(cfg, sections=['mcast', 'gui'])))
        seen = []
        save = cfg.save_MAIN_CFG_to_file
        cfg.save_MAIN_CFG_to_file = lambda: (seen.append('saved'), save())
        result = T.apply_import(cfg, doc, backup=False, on_written=seen.append)
        self.assertEqual(seen, ['saved', 'mcast', 'gui'])
        self.assertEqual(result['sections'], ['mcast', 'gui'])


class ImportNeverSwitchedOnTest(unittest.TestCase):
    def test_mail_beacon_and_fwd_on_beacon(self):
        # B-0293 / CONFIG>BBS-1: a foreign file must not make the BBS send beacons or start forwards
        old = {'mail_beacon': {0: {'enabled': True, 'text': 'a'}, 1: {'enabled': False}},
               'fwd_bbs_cfg': {'MD2BBS': {'fwd_on_beacon': True}, 'MD3BBS': {'fwd_on_beacon': False}}}
        new = {'mail_beacon': {0: {'enabled': True, 'text': 'b'}, 1: {'enabled': True}, 2: {'enabled': True},
                               3: {'enabled': 1}},
               'fwd_bbs_cfg': {'MD2BBS': {'fwd_on_beacon': True}, 'MD3BBS': {'fwd_on_beacon': True},
                               'MD4BBS': {'fwd_on_beacon': True}, 'MD5BBS': {}},
               'mail_beacon_rx': False}
        for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
            T._never_switched_on(old, new, path)
        self.assertEqual({k: v['enabled'] for k, v in new['mail_beacon'].items()},
                         {0: True, 1: False, 2: False, 3: False})
        self.assertEqual(new['mail_beacon'][0]['text'], 'b')               # everything else from the file
        self.assertEqual({k: v.get('fwd_on_beacon') for k, v in new['fwd_bbs_cfg'].items()},
                         {'MD2BBS': True, 'MD3BBS': False, 'MD4BBS': False, 'MD5BBS': None})
        self.assertFalse(new['mail_beacon_rx'])
        # the file may switch off
        new = {'mail_beacon': {0: {'enabled': False}}, 'fwd_bbs_cfg': {'MD2BBS': {'fwd_on_beacon': False}}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
            T._never_switched_on(old, new, path)
        self.assertFalse(new['mail_beacon'][0]['enabled'])
        self.assertFalse(new['fwd_bbs_cfg']['MD2BBS']['fwd_on_beacon'])
        # port id as str in the file, int locally (older stands): same entry
        new = {'mail_beacon': {'0': {'enabled': True}, '1': {'enabled': True}}}
        T._never_switched_on(old, new, ('mail_beacon', '*', 'enabled'))
        self.assertEqual({k: v['enabled'] for k, v in new['mail_beacon'].items()}, {'0': True, '1': False})
        # no local config / no such sub dicts: nothing breaks, nothing switches on
        new = {'mail_beacon': {0: {'enabled': True}}, 'fwd_bbs_cfg': None}
        for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
            T._never_switched_on(None, new, path)
        self.assertFalse(new['mail_beacon'][0]['enabled'])

    def test_guest_sp_sysop(self):
        # BBS>CONFIG-4: a guest without login writing to the sysop is a decision of this sysop
        from cfg.default_config import getNew_BBS_cfg
        self.assertIs(getNew_BBS_cfg()['guest_sp_sysop'], False)
        for local, file_value, expected in ((False, True, False), ({}, True, False), (True, True, True),
                                            (True, False, False)):
            old = local if isinstance(local, dict) else {'guest_sp_sysop': local}
            new = {'guest_sp_sysop': file_value, 'user': 'MD1BBS'}
            for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
                T._never_switched_on(old, new, path)
            self.assertEqual((new['guest_sp_sysop'], new['user']), (expected, 'MD1BBS'), (local, file_value))

    def test_fwd_balance_pn(self):
        # BBS>CONFIG-6 (58d): the PN distribution is off by default and an import never switches a partner in
        from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
        self.assertIs(getNew_BBS_FWD_cfg()['fwd_balance_pn'], False)
        self.assertEqual(getNew_BBS_cfg()['fwd_balance_fail_h'], 6)
        old = {'fwd_bbs_cfg': {'MD2BBS': {'fwd_balance_pn': True}, 'MD3BBS': {'fwd_balance_pn': False}}}
        new = {'fwd_bbs_cfg': {'MD2BBS': {'fwd_balance_pn': True}, 'MD3BBS': {'fwd_balance_pn': True},
                               'MD4BBS': {'fwd_balance_pn': True}}, 'fwd_balance_fail_h': 12}
        for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
            T._never_switched_on(old, new, path)
        self.assertEqual({call: cfg['fwd_balance_pn'] for call, cfg in new['fwd_bbs_cfg'].items()},
                         {'MD2BBS': True, 'MD3BBS': False, 'MD4BBS': False})
        self.assertEqual(new['fwd_balance_fail_h'], 12)          # a time, no switch: taken from the file

    def test_dama_switches_only_locally(self):
        # KOORDINATION>PLAN-PROTOKOLL (DAMA): an import never makes PoPT a DAMA master or slave
        old = {0: {'parm_dama_master': True, 'parm_dama_slave_mode': 'off'},
               1: {'parm_dama_master': False, 'parm_dama_slave_mode': 'fixed'},
               2: {'parm_dama_master': False, 'parm_dama_slave_mode': 'off'}}
        new = {0: {'parm_dama_master': True, 'parm_dama_slave_mode': 'auto'},
               1: {'parm_dama_master': True, 'parm_dama_slave_mode': 'auto'},
               2: {'parm_dama_master': True, 'parm_dama_slave_mode': ' Fixed '},
               3: {'parm_dama_master': True, 'parm_dama_slave_mode': 'auto', 'parm_PortName': 'P3'},
               4: {'parm_PortName': 'P4'}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertEqual({k: (v.get('parm_dama_master'), v.get('parm_dama_slave_mode')) for k, v in new.items()},
                         {0: (True, 'off'), 1: (False, 'auto'), 2: (False, 'off'), 3: (False, 'off'),
                          4: (None, None)})
        self.assertEqual(new[3]['parm_PortName'], 'P3')                   # everything else from the file
        # the file may switch off
        new = {0: {'parm_dama_master': False}, 1: {'parm_dama_slave_mode': 'OFF'}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['port_cfgs']:
            T._never_switched_on(old, new, path)
        self.assertEqual((new[0]['parm_dama_master'], new[1]['parm_dama_slave_mode']), (False, 'OFF'))


class ImportDamaTest(TmpDataDirMixin, unittest.TestCase):
    def test_dama_import_end_to_end(self):
        src, dst = Main_CFG(), Main_CFG()
        conf = port(0)
        conf.update(parm_dama_master=True, parm_dama_slave_mode='auto')
        src.set_port_CFG_fm_id(0, conf)
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['ports'])))
        for mode in T.MODES:
            dst.set_port_CFG_fm_id(0, port(0))
            T.apply_import(dst, doc, modes={'ports': mode}, sections=['ports'], backup=False)
            got = dst.get_port_CFG_fm_id(0)
            self.assertEqual((got.get('parm_dama_master'), got.get('parm_dama_slave_mode')), (False, 'off'), mode)


class RoutingImportRulesTest(unittest.TestCase):
    """ KOORDINATION>CONFIG-50, rules NETROM>CONFIG-5: a foreign file never makes the node send or
    connect by itself and never lifts a protection the station has """

    @staticmethod
    def link(call, port_id=0, **kw):
        link = dict(call=call, alias='', typ='N', port_id=port_id, digis=[], hidden=False, enabled=True,
                    axip_ip='', axip_port=0, constatus=True, no_export_via=[], no_transit_with=[],
                    export_self_only=False, transit_self_only=False)
        link.update(kw)
        return link

    def test_links(self):
        old = {'links': [self.link('MD2NOD'), self.link('MD3NOD', enabled=False),
                         self.link('MD4NOD', axip_ip='192.0.2.1', axip_port=10093),
                         self.link('MD5NOD', port_id=1, export_self_only=True, hidden=True, constatus=True,
                                   no_export_via=['MD9TST'])]}
        new = {'links': [self.link('MD2NOD-0'),                                  # same link: stays on
                         self.link('MD3NOD'),                                    # off locally: off
                         self.link('MD4NOD', axip_ip='192.0.2.2', axip_port=10093),   # endpoint changed
                         self.link('MD6NEW'),                                    # new: off
                         self.link('MD5NOD', port_id=2, constatus=False, no_export_via=['MD8TST']),
                         self.link('MD2NOD', port_id=0, typ='I')]}               # type changed: off
        _routing = T._routing_import_rules
        _routing(old, new)
        self.assertEqual([l['enabled'] for l in new['links']], [True, False, False, False, False, False])
        md5 = new['links'][4]
        # protections per call, on any local link: stay; lock lists joined
        self.assertEqual((md5['export_self_only'], md5['hidden'], md5['constatus'], md5['transit_self_only']),
                         (True, True, True, False))
        self.assertEqual(sorted(md5['no_export_via']), ['MD8TST', 'MD9TST'])
        # NETROM>CONFIG-6: a protection counts by its truth value; constatus missing locally = True
        legacy = {k: v for k, v in self.link('MD7NOD', hidden=1).items() if k != 'constatus'}
        new = {'links': [self.link('MD7NOD', constatus=False, hidden=False)]}
        _routing({'links': [legacy]}, new)
        self.assertEqual((new['links'][0]['constatus'], new['links'][0]['hidden']), (True, True))
        # the file may set a protection and switch a link off
        new = {'links': [self.link('MD2NOD', enabled=False, transit_self_only=True)]}
        _routing(old, new)
        self.assertEqual((new['links'][0]['enabled'], new['links'][0]['transit_self_only']), (False, True))

    def test_switches_lists_and_autorouting(self):
        old = {'enabled': False, 'local': [{'call': 'MD1ABC', 'hidden': True}],
               'check': {'on_demand': True, 'cyclic': False, 'effect': False, 'blocked': [['MD7X', 'MD2NOD']]},
               'ip': {'kernel': {'enabled': False}, 'no_ip_links': ['MD2NOD']},
               'bridge': {'net': {'test': False, 'net': True}},
               'auto': {'unknown': False, 'lock_export': True, 'lock_transit': False, 'max_links': 10,
                        'max_km': 0, 'ports': {0: 1, 1: 2}}}
        new = {'enabled': True, 'local': [{'call': 'MD1ABC', 'hidden': False}, {'call': 'MD1NEW', 'hidden': False}],
               'check': {'on_demand': True, 'cyclic': True, 'effect': True, 'blocked': [['MD8X', 'MD3NOD']]},
               'ip': {'kernel': {'enabled': True, 'dev': 'popt9'}, 'no_ip_links': []},
               'bridge': {'net': {'test': True, 'net': True}, 'test': {'net': True}},
               'auto': {'unknown': True, 'lock_export': False, 'lock_transit': True, 'max_links': 50,
                        'max_km': 300, 'ports': {'0': 4, '1': 0, '2': 3, '3': 0}}}
        T._routing_import_rules(old, new)
        self.assertFalse(new['enabled'])
        self.assertEqual([item['hidden'] for item in new['local']], [True, False])
        self.assertEqual((new['check']['on_demand'], new['check']['cyclic'], new['check']['effect']),
                         (True, False, False))
        self.assertEqual(new['check']['blocked'], [['MD8X', 'MD3NOD'], ['MD7X', 'MD2NOD']])
        self.assertEqual(new['ip']['kernel'], {'enabled': False})      # PRIO 105: the device stays local too
        self.assertEqual(new['ip']['no_ip_links'], ['MD2NOD'])
        # bridges: closed locally stays closed; missing locally: the default (open) applies
        self.assertEqual(new['bridge'], {'net': {'test': False, 'net': True}, 'test': {'net': True}})
        auto = new['auto']
        self.assertEqual((auto['unknown'], auto['lock_export'], auto['lock_transit'], auto['max_links'],
                          auto['max_km']), (False, True, True, 10, 300))
        # per port: the file may switch off, not on or to another mode (str keys from JSON)
        self.assertEqual(auto['ports'], {'0': 1, '1': 0, '3': 0})
        # max_km: 0 = no limit, the lower limit wins; both 0 stays 0
        for local, file, result in ((100, 0, 100), (0, 0, 0), (100, 50, 50)):
            new = {'auto': {'max_km': file}}
            T._routing_import_rules({'auto': {'max_km': local}}, new)
            self.assertEqual(new['auto']['max_km'], result)
        # PRIO 105: a server on the NET/ROM IP stays on only if it was on locally; allowed senders stay local
        new = {'ip': {'servers': {'pop3': {'on': True, 'port': 10094}, 'nntp': {'on': True, 'port': 10095},
                                  'smtp': {'on': False, 'port': 10096}}, 'allowed_nets': ['0.0.0.0/0']}}
        T._routing_import_rules({'ip': {'servers': {'nntp': {'on': True}, 'smtp': {'on': True}},
                                        'allowed_nets': ['10.0.0.0/24']}}, new)
        self.assertEqual({k: v['on'] for k, v in new['ip']['servers'].items()},
                         {'pop3': False, 'nntp': True, 'smtp': False})
        # SECURITY>CORE-79 1, Testwache MUSS 1: the ports always stay local (also of a server off locally or new)
        moved = {'ip': {'servers': {'nntp': {'on': True, 'port': 22}, 'smtp': {'on': False, 'port': 22},
                                    'pop3': {'on': True, 'port': 22}},
                        'kernel': {'enabled': True, 'ip': '172.16.0.1', 'bits': 16}}}
        T._routing_import_rules({'ip': {'servers': {'nntp': {'on': True, 'port': 10095},
                                                    'smtp': {'on': False, 'port': 10099}},
                                        'kernel': {'enabled': True, 'ip': '10.0.0.2', 'bits': 32}}}, moved)
        self.assertEqual(moved['ip']['servers'], {'nntp': {'on': True, 'port': 10095},
                                                  'smtp': {'on': False, 'port': 10099},
                                                  'pop3': {'on': False, 'port': 0}})
        # Testwache MUSS 2: ip.kernel stays local as a whole (ip, bits, dev); none locally: nothing from the file
        self.assertEqual(moved['ip']['kernel'], {'enabled': True, 'ip': '10.0.0.2', 'bits': 32})
        fresh = {'ip': {'kernel': {'enabled': True, 'ip': '172.16.0.1', 'bits': 16, 'dev': 'eth0'}}}
        T._routing_import_rules({}, fresh)
        self.assertEqual(fresh['ip']['kernel'], {'enabled': False})
        local = {'ip': {'kernel': {'enabled': True, 'dev': 'popt0', 'ip': '10.0.0.2', 'bits': 32}}}
        dev = {'ip': {'kernel': {'enabled': True, 'dev': 'eth0', 'ip': '10.0.0.2', 'bits': 32}}}
        T._routing_import_rules(local, dev)
        self.assertEqual(dev['ip']['kernel'], {'enabled': True, 'dev': 'popt0', 'ip': '10.0.0.2', 'bits': 32})
        self.assertEqual(new['ip']['allowed_nets'], ['10.0.0.0/24'])
        new = {'ip': {'allowed_nets': ['0.0.0.0/0']}}
        T._routing_import_rules({}, new)
        self.assertEqual(new['ip']['allowed_nets'], [])
        # no local routing, keys missing: nothing breaks, nothing switches on
        new = {'enabled': True, 'links': [self.link('MD2NOD')], 'check': {'cyclic': True}}
        T._routing_import_rules(None, new)
        self.assertEqual((new['enabled'], new['links'][0]['enabled'], new['check']['cyclic']), (False, False, False))


class SecurityImportTest(unittest.TestCase):
    """ SECURITY>CONFIG-1/-2, decision DEV-Koordination R27: a foreign export neither makes networks trusted
    nor switches the protection off; weaker rule modes are taken but reported """

    def test_local_paths(self):
        old = {'enabled': True, 'tx_block': True, 'protect': [{'net': '192.0.2.0/24', 'note': ''}],
               'trusted_proxies': {}, 'own_call_guard': {'known': ['MD1ABC'], 'measure': False},
               'ban_base_min': 10}
        new = {'enabled': False, 'tx_block': True, 'protect': [], 'whitelist': {'tnc_emu': {'enabled': True}},
               'trusted_proxies': {'web_bbs': [{'net': '198.51.100.0/24', 'note': ''}]},
               'own_call_guard': {'known': ['MD6EVL'], 'measure': True}, 'ban_base_min': 5}
        kept = []
        T._keep_local_paths('security', old, new, T.IMPORT_LOCAL_PATHS['security'], kept)
        self.assertEqual(new, {'enabled': True, 'tx_block': True, 'protect': [{'net': '192.0.2.0/24', 'note': ''}],
                               'trusted_proxies': {}, 'own_call_guard': {'known': ['MD1ABC'], 'measure': True},
                               'ban_base_min': 5})                       # whitelist: no local value -> default
        # switching off and an empty list count as changes too
        self.assertEqual(sorted(kept), ['security.enabled', 'security.own_call_guard.known', 'security.protect',
                                        'security.trusted_proxies', 'security.whitelist'])
        # the same values: no note; missing in the file: the local value stays
        new = {'enabled': True, 'own_call_guard': {'measure': False}}
        kept = []
        T._keep_local_paths('security', old, new, T.IMPORT_LOCAL_PATHS['security'], kept)
        self.assertEqual((kept, new['protect'], new['own_call_guard']['known']),
                         ([], [{'net': '192.0.2.0/24', 'note': ''}], ['MD1ABC']))

    def test_web_bl_dist_stays_local(self):
        # CONFIG>BBS-3: the web bulletin distributors are a permission; a file never widens or sets them
        for local, file_value in (([], ['WW', 'EU']), (['DEU'], ['DEU', 'WW']), (None, ['WW'])):
            old = {'user': 'MD1BBS', 'local_dist': ['HOME']}
            if local is not None:
                old['web_bl_dist'] = local
            new = {'user': 'MD1BBS', 'local_dist': ['LOKAL'], 'web_bl_dist': file_value}
            kept = []
            T._keep_local_paths('bbs_main', old, new, T.IMPORT_LOCAL_PATHS['bbs_main'], kept)
            self.assertEqual((new.get('web_bl_dist'), new['local_dist'], kept),
                             (local, ['LOKAL'], ['bbs_main.web_bl_dist']), local)

    def test_fwd_paused_stays_local(self):
        # BBS>CONFIG-9: the quick switch 'FWD active' is the state of this BBS; default off
        from cfg.default_config import getNew_BBS_cfg
        self.assertIs(getNew_BBS_cfg()['fwd_paused'], False)
        for local, file_value in ((False, True), (True, False)):
            old = {'user': 'MD1BBS', 'fwd_paused': local}
            new = {'user': 'MD2BBS', 'fwd_paused': file_value}
            kept = []
            T._keep_local_paths('bbs_main', old, new, T.IMPORT_LOCAL_PATHS['bbs_main'], kept)
            self.assertEqual((new['fwd_paused'], new['user'], kept), (local, 'MD2BBS', ['bbs_main.fwd_paused']))

    def test_l4_hint_sent_runtime_only(self):
        # KOORDINATION>CONFIG-53 (gap list): the one-time hint flag of the running BBS is neither exported nor
        # taken from a file; the BBS keeps its own list of such fields
        from bbs.bbs_cfg_check import RUNTIME_PARTNER_FIELDS
        self.assertEqual({p[-1] for p in T.NOT_EXPORTED_PATHS['bbs_main']}, set(RUNTIME_PARTNER_FIELDS))
        old = {'user': 'MD1BBS', 'fwd_bbs_cfg': {'MD2BBS': {'l4_hint_sent': True, 'port_id': 1}}}
        new = {'user': 'MD1BBS', 'fwd_bbs_cfg': {'MD2BBS': {'l4_hint_sent': False, 'port_id': 2},
                                                 'MD3BBS': {'l4_hint_sent': True, 'port_id': 3}}}
        T._keep_local_paths('bbs_main', old, new, T.IMPORT_LOCAL_PATHS['bbs_main'], [])
        self.assertIs(new['fwd_bbs_cfg']['MD2BBS']['l4_hint_sent'], True)       # local value stays
        self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['port_id'], 2)            # the rest comes from the file
        self.assertNotEqual(new['fwd_bbs_cfg']['MD3BBS'].get('l4_hint_sent'), True)   # a file never sets it
        data = {'fwd_bbs_cfg': {'MD2BBS': {'l4_hint_sent': True, 'port_id': 1}}, 'user': 'MD1BBS'}
        T._drop_path(data, ('fwd_bbs_cfg', '*', 'l4_hint_sent'))
        self.assertEqual(data, {'fwd_bbs_cfg': {'MD2BBS': {'port_id': 1}}, 'user': 'MD1BBS'})

    def weaker(self, old, new):
        weaker = []
        rules_path, order, normalizer = T.IMPORT_WEAKER_MODES['security']
        T._weaker_modes('security', old, new, rules_path, order, normalizer, weaker)
        return weaker

    def test_weaker_modes(self):
        # effective modes after normalization (rule ids from core/security/rules.RULE_DEFS)
        old = {'rules': {'protocol_probe': {'mode': 'ban'}, 'login_fail': {'mode': 'warn'},
                         'flood': {'mode': 'ban', 'per_service': {'web_sys': {'mode': 'ban'}}}}}
        new = {'rules': {'protocol_probe': {'mode': 'off'}, 'login_fail': {'mode': 'ban'},
                         'flood': {'mode': 'warn', 'per_service': {'web_sys': {'mode': 'off'},
                                                                   'web_bbs': {'mode': 'ban'}}}}}
        self.assertEqual(sorted(self.weaker(old, new)), ['security.rules.flood.mode: ban -> warn',
                                                         'security.rules.flood.per_service.web_sys.mode: ban -> off',
                                                         'security.rules.protocol_probe.mode: ban -> off'])
        self.assertEqual(new['rules']['protocol_probe']['mode'], 'off')     # taken, only reported
        # same rules, an invalid mode (normalized to the default ban): no note
        same = copy.deepcopy(old)
        same['rules']['protocol_probe']['mode'] = 'x'
        self.assertEqual(self.weaker(old, same), [])
        # a rule the file leaves out falls back to the default: weaker than a stricter local one
        self.assertIn('security.rules.flood.mode: ban -> warn', self.weaker(old, {'rules': {}}))

    def test_deleted_service_mode_is_weaker(self):
        # SECURITY>CONFIG-4 MUSS-1: a stored per_service replaces the defaults; a file without web_sys
        # lets login_fail on web_sys fall back to the rule mode warn (user N47: ban)
        old = {'rules': {'login_fail': {'mode': 'warn', 'per_service': {'web_sys': {'mode': 'ban'}}}}}
        for per_service in ({}, {'web_bbs': {'mode': 'warn'}}):
            with self.subTest(per_service=per_service):
                new = {'rules': {'login_fail': {'mode': 'warn', 'per_service': per_service}}}
                self.assertEqual(self.weaker(old, new), ['security.rules.login_fail.per_service.web_sys.mode: ban -> warn'])

    def test_missing_node_and_measure(self):
        # SECURITY>CONFIG-4 NIT-1: the file without own_call_guard keeps the local list; measure only
        # switches on locally
        old = {'own_call_guard': {'known': ['MD1ABC'], 'measure': False}}
        new = {'enabled': True}
        T._keep_local_paths('security', old, new, T.IMPORT_LOCAL_PATHS['security'], [])
        self.assertEqual(new['own_call_guard'], {'known': ['MD1ABC']})
        new = {'own_call_guard': {'measure': True}}
        for path in T.IMPORT_NEVER_SWITCHED_ON['security']:
            T._never_switched_on(old, new, path)
        self.assertFalse(new['own_call_guard']['measure'])
        new = {'own_call_guard': {'measure': True}}
        T._never_switched_on({'own_call_guard': {'measure': True}}, new, ('own_call_guard', 'measure'))
        self.assertTrue(new['own_call_guard']['measure'])

    def test_prp_switches_never_on(self):
        # CONFIG>PRP-18: a foreign file does not switch on PRP over UI or RUN_COMMAND; switching off is taken
        new = {'ui_enabled': True, 'admin_run_cmd': True, 'ui_mode': 'aggressive'}
        for path in T.IMPORT_NEVER_SWITCHED_ON['prp_cfg']:
            T._never_switched_on({'ui_enabled': False}, new, path)
        self.assertEqual(new, {'ui_enabled': False, 'admin_run_cmd': False, 'ui_mode': 'aggressive'})
        new = {'ui_enabled': False, 'admin_run_cmd': True}
        for path in T.IMPORT_NEVER_SWITCHED_ON['prp_cfg']:
            T._never_switched_on({'ui_enabled': True, 'admin_run_cmd': True}, new, path)
        self.assertEqual(new, {'ui_enabled': False, 'admin_run_cmd': True})


class LocalFieldsTest(unittest.TestCase):
    """ pipe finding M10: files, devices, programs and network endpoints never come from the file """

    def keep(self, key, old, new, defaults=None):
        kept = []
        T._keep_local_fields(key, old, new, T.LOCAL_FIELDS[key], defaults or {}, kept, key)
        return kept

    def test_dict_entries(self):
        old = {'0-MD1ABC': {'pipe_parm_pipe_tx': 'local_tx.txt', 'pipe_be_address': ('127.0.0.1', 10093),
                            'pipe_parm_MaxPacDelay': 30}}
        new = {'0-MD1ABC': {'pipe_parm_pipe_tx': 'other_tx.txt', 'pipe_be_address': ['192.0.2.5', 10093],
                            'pipe_parm_MaxPacDelay': 5, 'pipe_parm_backend': 'tcp-server'},
               '1-MD2XYZ': {'pipe_parm_pipe_rx': 'rx.txt', 'pipe_be_address': ['192.0.2.5', 10094],
                            'pipe_be_send_at_init': 'AT', 'pipe_parm_MaxPacDelay': 7}}
        kept = self.keep('pipe_cfgs', old, new, {'pipe_parm_pipe_rx': '', 'pipe_be_send_at_init': ''})
        # known entry: the local values, the rest from the file; a field the file has but not the
        # local entry and without default is dropped (backend: the code default)
        self.assertEqual(new['0-MD1ABC'], {'pipe_parm_pipe_tx': 'local_tx.txt', 'pipe_be_address': ('127.0.0.1', 10093),
                                           'pipe_parm_MaxPacDelay': 5})
        # new entry: defaults, no address (code default: loopback, SECURITY-57)
        self.assertEqual(new['1-MD2XYZ'], {'pipe_parm_pipe_rx': '', 'pipe_be_send_at_init': '',
                                           'pipe_parm_MaxPacDelay': 7})
        self.assertEqual(sorted(kept), ['pipe_cfgs.0-MD1ABC.pipe_be_address', 'pipe_cfgs.0-MD1ABC.pipe_parm_backend',
                                        'pipe_cfgs.0-MD1ABC.pipe_parm_pipe_tx', 'pipe_cfgs.1-MD2XYZ.pipe_be_address',
                                        'pipe_cfgs.1-MD2XYZ.pipe_be_send_at_init',
                                        'pipe_cfgs.1-MD2XYZ.pipe_parm_pipe_rx'])

    def test_same_or_empty_value_is_no_note(self):
        # own export (tuple locally, list in the file) and an export without addresses: nothing to check
        old = {'ais_host': ('aprs.example.org', 10093), 'ais_call': 'MD1ABC'}
        for value in (['aprs.example.org', 10093], ['', 0], '', None):
            with self.subTest(value=value):
                new = {'ais_host': value, 'ais_call': 'MD2XYZ'}
                self.assertEqual(self.keep('aprs_ais', old, new), [])
                self.assertEqual(new, {'ais_host': ('aprs.example.org', 10093), 'ais_call': 'MD2XYZ'})
        # a local value the file leaves out stays
        new = {'ais_call': 'MD2XYZ'}
        self.assertEqual(self.keep('aprs_ais', old, new), [])
        self.assertEqual(new['ais_host'], ('aprs.example.org', 10093))

    def test_list_entries_by_name(self):
        old = [{'name': 'dw1', 'exe': 'direwolf', 'conf': 'dw1.conf', 'extra_args': ['-t', '0'], 'kiss_port': 10093}]
        new = [{'name': 'dw1', 'exe': 'evil', 'conf': 'other.conf', 'extra_args': ['-x'], 'kiss_port': 10094},
               {'name': 'dw2', 'exe': 'direwolf', 'conf': '/etc/passwd', 'extra_args': [], 'kiss_port': 10095}]
        kept = self.keep('ext_process', old, new, {'exe': '', 'conf': '', 'extra_args': [], 'kiss_port': 0})
        self.assertEqual(new, [{'name': 'dw1', 'exe': 'direwolf', 'conf': 'dw1.conf', 'extra_args': ['-t', '0'],
                                'kiss_port': 10093},
                               {'name': 'dw2', 'exe': '', 'conf': '', 'extra_args': [], 'kiss_port': 0}])
        self.assertEqual(kept, ['ext_process[dw1].exe', 'ext_process[dw1].conf', 'ext_process[dw1].extra_args',
                                'ext_process[dw1].kiss_port', 'ext_process[dw2].exe', 'ext_process[dw2].conf',
                                'ext_process[dw2].kiss_port'])
        # autostart: an imported instance never starts by itself, a local one keeps its setting
        new = [{'name': 'dw1', 'autostart': False}, {'name': 'dw2', 'autostart': False}]
        old = [{'name': 'dw1', 'autostart': True}]
        self.assertEqual(self.keep('ext_process', old, new, {'autostart': False}), [])
        self.assertEqual([item['autostart'] for item in new], [True, False])

    def test_beacon_by_port_and_calls(self):
        local = dict(port_id=0, own_call='MD1ABC', dest_call='BEACON', typ='File', text_filename='local.txt')
        new = [dict(local, text_filename='/etc/shadow', text='a'), dict(local, port_id=1, text_filename='b.txt')]
        kept = self.keep('beacon_tasks', [local], new, {'text_filename': ''})
        self.assertEqual([b['text_filename'] for b in new], ['local.txt', ''])
        self.assertEqual(new[0]['text'], 'a')
        self.assertEqual(kept, ['beacon_tasks[0].text_filename', 'beacon_tasks[1].text_filename'])

    def test_every_key_is_imported(self):
        # a key not in SECTIONS would make the table protect nothing
        keys = {key for keys in T.SECTIONS.values() for key in keys}
        self.assertLessEqual(set(T.LOCAL_FIELDS), keys)

    def test_nested_and_prefix(self):
        old = {'fwd_bbs_cfg': {'MD2BBS': {'axip_add': ('192.0.2.6', 10093)}}}
        new = {'fwd_bbs_cfg': {'MD2BBS': {'axip_add': ['192.0.2.7', 10093]}, 'MD3BBS': {'axip_add': ['192.0.2.8', 1]}}}
        kept = self.keep('bbs_main', old, new, {'axip_add': ('', 0)})
        self.assertEqual(new['fwd_bbs_cfg'], {'MD2BBS': {'axip_add': ('192.0.2.6', 10093)},
                                              'MD3BBS': {'axip_add': ('', 0)}})
        self.assertEqual(len(kept), 2)
        new = {'sensor_cfg': {'28-0001': {'device_path': '../../etc/x', 'device_value': 1}}}
        kept = self.keep('1wire_cfg', {}, new, {'device_path': ''})
        self.assertEqual(new['sensor_cfg']['28-0001'], {'device_path': '', 'device_value': 1})
        self.assertEqual(kept, ['1wire_cfg.sensor_cfg.28-0001.device_path'])
        self.assertTrue(T.is_local_field('parm_serial_dev', frozenset(('parm_serial_*',))))
        self.assertFalse(T.is_local_field('parm_serial', frozenset(('parm_serial_*',))))
        self.assertFalse(T.is_local_field(0, frozenset(('exe',))))


class ValidateTest(unittest.TestCase):
    def doc(self, **kw):
        doc = {'format': 'popt-config', 'format_version': 1, 'schema': 1, 'sections': {}}
        doc.update(kw)
        return json.dumps(doc)

    def assertRefused(self, text):
        with self.assertRaises(T.TransferError):
            T.loads_export(text)

    def test_minimal_ok(self):
        self.assertEqual(T.loads_export(self.doc())['sections'], {})

    def test_refused(self):
        self.assertRefused('no json')
        self.assertRefused(pickle.dumps({'format': 'popt-config'}, 2))
        self.assertRefused(json.dumps([1, 2]))
        self.assertRefused(self.doc(format='other'))
        self.assertRefused(self.doc(format_version=2))
        self.assertRefused(self.doc(format_version=True))
        self.assertRefused(self.doc(format_version='1'))
        self.assertRefused(self.doc(schema=T.SCHEMA_VERSION + 1))
        self.assertRefused(self.doc(schema=None))
        self.assertRefused(self.doc(sections=[]))

    def test_section_content_checked(self):
        self.assertRefused(self.doc(sections={'stations': {'stat_cfgs': {'../etc': {}}}}))
        self.assertRefused(self.doc(sections={'stations': {'stat_cfgs': {'NOCALL': {}}}}))
        self.assertRefused(self.doc(sections={'stations': {'texts': {'MD1ABC': {'stat_parm_Name': 'x'}}}}))
        bad_port = T.encode_value({'port_cfgs': {99: {'parm_PortTyp': 'AXIP'}}})
        self.assertRefused(self.doc(sections={'ports': bad_port}))
        no_typ = T.encode_value({'port_cfgs': {0: {'parm_PortTyp': ''}}})
        self.assertRefused(self.doc(sections={'ports': no_typ}))
        self.assertRefused(self.doc(sections={'gui': {'gui_main_parm': {'__t': 'pickle'}}}))

    def test_unknown_section_ignored(self):
        doc = T.loads_export(self.doc(sections={'future': {'x': 1}}))
        self.assertEqual(doc['ignored'], ['future'])
        self.assertEqual(doc['sections'], {})

    def test_unknown_key_of_a_section_ignored(self):
        # a newer PoPT adds a config key to a section: that key is skipped, the file is still imported
        # (before: the whole file refused); a key of another section is never taken either
        doc = T.loads_export(self.doc(sections={'ports': {'mh_cfg': {}}, 'general': {'zz_newer_cfg': {'a': 1}}}))
        self.assertEqual(doc['ignored'], ['ports.mh_cfg', 'general.zz_newer_cfg'])
        self.assertEqual(doc['sections'], {'ports': {}, 'general': {}})

    def test_too_big(self):
        self.assertRefused(b' ' * (T.MAX_IMPORT_SIZE + 1))


class ImportTest(TmpDataDirMixin, unittest.TestCase):
    """ Export from installation A, import into installation B (second temp dir). """

    def setUp(self):
        super().setUp()
        self.src = filled_cfg()
        self.text_full = T.dumps_export(T.build_export(self.src, with_secrets=True))
        self.text = T.dumps_export(T.build_export(self.src))
        self.src_sections = {name: T._read_section(self.src, name) for name in T.SECTIONS}
        self._dst_tmp = tempfile.TemporaryDirectory()
        os.chdir(self._dst_tmp.name)
        os.makedirs(os.path.join('data', 'userdata'))
        self.dst = Main_CFG()

    def tearDown(self):
        super().tearDown()
        self._dst_tmp.cleanup()

    def all_replace(self, doc):
        return {name: T.MODE_REPLACE for name in doc['sections']}

    def test_full_roundtrip_into_empty_installation(self):
        doc = T.loads_export(self.text_full)
        expected = {name: T._read_section(self.dst, name) for name in ('aprs', 'mcast')}
        result = T.apply_import(self.dst, doc, modes=self.all_replace(doc))
        self.assertTrue(result['restart'])
        # local fields (pipe M10) keep the value of the empty installation, everything else is the source
        self.assertEqual(sorted(result['kept_local']), ['aprs_ais.ais_host', 'beacon_tasks.is_enabled',
                                                        'mcast_cfg.mcast_axip_list'])
        for key, field, name in (('aprs_ais', 'ais_host', 'aprs'), ('mcast_cfg', 'mcast_axip_list', 'mcast')):
            self.src_sections[name][key][field] = expected[name][key][field]
        # beacons come switched off into an installation where they were not on (D13.28)
        for task in self.src_sections['beacons']['beacon_tasks']:
            task['is_enabled'] = False
        # node links come switched off into an installation where they were not on (CONFIG-50)
        for link in self.src_sections['routing']['routing']['links']:
            link['enabled'] = False
        for name in T.SECTIONS:
            self.assertEqual(T._read_section(self.dst, name), self.src_sections[name], name)
        # and the same after a restart from the files
        reloaded = Main_CFG()
        for name in T.SECTIONS:
            self.assertEqual(T._read_section(reloaded, name), self.src_sections[name], name)
        self.assertEqual(read_text('MD1ABC', '.ctx'), 'Hallo $destName\n')

    def test_newer_file_with_unknown_keys_imported(self):
        raw = json.loads(self.text)
        raw['sections']['bbs']['zz_newer_bbs_cfg'] = {'x': 1}
        raw['sections']['bbs']['bbs_main']['zz_newer_field'] = 5
        doc = T.loads_export(json.dumps(raw))
        self.assertEqual(doc['ignored'], ['bbs.zz_newer_bbs_cfg'])
        result = T.apply_import(self.dst, doc, modes={'bbs': T.MODE_REPLACE}, sections=['bbs'], backup=False)
        self.assertEqual(result['sections'], ['bbs'])
        self.assertNotIn('zz_newer_bbs_cfg', self.dst._config)

    def test_broken_value_refused_not_crashed(self):
        # fuzz find: a value a normalizer cannot read (security.trusted_proxies = true) gave an AttributeError
        # in preview (--local) and could stop apply_import after some sections were already written
        raw = json.loads(self.text)
        raw['sections']['security']['security']['trusted_proxies'] = True
        raw['sections']['security']['security']['whitelist'] = [1, 2]
        doc = T.loads_export(json.dumps(raw))
        with self.assertRaises(T.TransferError) as ctx:
            T.preview_import(self.dst, doc, local=True)
        self.assertIn('security', str(ctx.exception))
        # a normal import keeps these local fields (nothing to read); --local takes them
        T.preview_import(self.dst, doc)
        before = copy.deepcopy(self.dst._config)
        with self.assertRaises(T.TransferError):
            T.apply_import(self.dst, doc, modes=self.all_replace(doc), backup=True, local=True)
        # nothing written, no backup made, the other sections of the file untouched too
        self.assertEqual(self.dst._config, before)
        self.assertFalse(os.path.isdir(os.path.join('data', 'backup')) and
                         os.listdir(os.path.join('data', 'backup')))

    def test_setter_failure_refuses_before_writing(self):
        # fuzz find: log_cfg as text passed the planning and stopped apply_import in set_logging_cfg, with the
        # sections before it already written; now every setter runs once on a copy before anything is written
        raw = json.loads(self.text)
        section = next(name for name, keys in T.SECTIONS.items() if 'log_cfg' in keys)
        raw['sections'][section]['log_cfg'] = 'kaputt'
        doc = T.loads_export(json.dumps(raw))
        before = copy.deepcopy(self.dst._config)
        with self.assertRaises(T.TransferError) as ctx:
            T.apply_import(self.dst, doc, modes=self.all_replace(doc), backup=True)
        self.assertIn(section, str(ctx.exception))
        self.assertEqual(self.dst._config, before)
        self.assertFalse(os.path.isdir(os.path.join('data', 'backup')) and
                         os.listdir(os.path.join('data', 'backup')))

    def test_probe_does_not_touch_the_live_log_handler_or_the_config(self):
        from cfg import logger_config
        logger_config.setup_logging('test')                           # CONFIG-86: the live handler exists
        section = next(name for name, keys in T.SECTIONS.items() if 'log_cfg' in keys)
        new = {key: copy.deepcopy(self.dst.get_CFG_by_key(key)) for key in T.SECTIONS[section]}
        new['log_cfg'] = dict(new['log_cfg'] or {}, max_mb=(new['log_cfg'] or {}).get('max_mb', 1) % 50 + 1)
        before_cfg = copy.deepcopy(self.dst._config)
        before_log = logger_config.main_log_handler.maxBytes
        T._probe_writes(self.dst, [(section, {}, new)])
        self.assertEqual(logger_config.main_log_handler.maxBytes, before_log)
        self.assertEqual(self.dst._config, before_cfg)

    def test_dx_mode_ports_stay_local(self):
        # GUI>CONFIG-24 (R43): port ids of the file's station mean other ports here
        src_dx = dict(self.src.get_dx_mode_cfg(), ports=[1], port_params={1: {'paclen': 64}}, tail_min=33)
        self.src.set_dx_mode_cfg(src_dx)
        self.dst.set_dx_mode_cfg(dict(self.dst.get_dx_mode_cfg(), ports=[0], port_params={0: {'maxframe': 2}}))
        section = next(name for name, keys in T.SECTIONS.items() if 'dx_mode_cfg' in keys)
        for local in (False, True):
            with self.subTest(local=local):
                dst_before = self.dst.get_dx_mode_cfg()
                doc = T.loads_export(T.dumps_export(T.build_export(self.src, sections=[section])))
                result = T.apply_import(self.dst, doc, modes={section: T.MODE_REPLACE}, sections=[section],
                                        backup=False, local=local)
                dx = self.dst.get_dx_mode_cfg()
                self.assertEqual(dx['tail_min'], 33)
                if local:
                    self.assertEqual((dx['ports'], dx['port_params']), ([1], {1: {'paclen': 64}}))
                else:
                    self.assertEqual((dx['ports'], dx['port_params']),
                                     (dst_before['ports'], dst_before['port_params']))
                    self.assertIn('dx_mode_cfg.ports', result['kept_local'])
                    self.assertIn('dx_mode_cfg.port_params', result['kept_local'])

    def test_run_cmd_whitelist_stays_local(self):
        # CONFIG>PRP-19 / SECURITY>PRP-27: the list of programs is never taken from the file, in no mode
        for foreign in (['*'], [], ['sh', 'ls']):
            src_prp = dict(self.src.prp_cfg, admin_run_cmd=True, admin_run_cmd_whitelist=foreign)
            self.src.set_prp_cfg(src_prp)
            doc = T.loads_export(T.dumps_export(T.build_export(self.src, with_secrets=True)))
            for mode in T.MODES:
                self.dst.set_prp_cfg(dict(self.dst.prp_cfg, admin_run_cmd=True, admin_run_cmd_whitelist=['ls']))
                result = T.apply_import(self.dst, doc, modes={'rights': mode}, sections=['rights'], backup=False)
                self.assertEqual(self.dst.prp_cfg['admin_run_cmd_whitelist'], ['ls'], (foreign, mode))
                if foreign != ['ls']:
                    self.assertIn('prp_cfg.admin_run_cmd_whitelist', result['kept_local'], (foreign, mode))

    def test_preview_of_own_export_is_empty(self):
        os.chdir(self._tmp.name)
        doc = T.loads_export(self.text_full)
        for modes in (None, self.all_replace(doc)):
            preview = T.preview_import(self.src, doc, modes)
            for name, info in preview.items():
                self.assertEqual(info['changes'], [], name)
                self.assertFalse(info['restart'])

    def test_preview_shows_changes_and_restart(self):
        doc = T.loads_export(self.text)
        preview = T.preview_import(self.dst, doc)
        self.assertIn(('added', ('port_cfgs', 0)), preview['ports']['changes'])
        self.assertTrue(preview['ports']['restart'])
        self.assertFalse(preview['beacons']['restart'])
        self.assertIn(('changed', ('aprs_ais', 'ais_call')), preview['aprs']['changes'])

    def test_preview_writes_nothing(self):
        before = sorted(os.listdir('data'))
        T.preview_import(self.dst, T.loads_export(self.text))
        self.assertEqual(sorted(os.listdir('data')), before)

    def test_local_secret_kept_when_not_exported(self):
        ais = self.dst.get_CFG_aprs_ais()
        ais['ais_pass'] = 'local-secret'
        self.dst.set_CFG_aprs_ais(ais)
        doc = T.loads_export(self.text)
        for mode in T.MODES:
            T.apply_import(self.dst, doc, modes={'aprs': mode}, sections=['aprs'], backup=False)
            self.assertEqual(self.dst.get_CFG_aprs_ais()['ais_pass'], 'local-secret')
            self.assertEqual(self.dst.get_CFG_aprs_ais()['ais_call'], 'MD1ABC')

    def test_stripped_address_keeps_local_value(self):
        os.chdir(self._tmp.name)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src, strip_addresses=True)))
        os.chdir(self._dst_tmp.name)
        self.dst.set_port_CFG_fm_id(0, port(0, parm=('198.51.100.1', 8000)))
        T.apply_import(self.dst, doc, modes={'ports': T.MODE_REPLACE}, sections=['ports'])
        self.assertEqual(self.dst.get_port_CFG_fm_id(0)['parm_PortParm'], ('198.51.100.1', 8000))
        self.assertEqual(self.dst.get_port_CFG_fm_id(0)['parm_PortName'], 'P0')

    def test_runtime_subkeys_stay_local(self):
        # APRS runtime data is in data/aprs_runtime.popt since Autosave V2 S2: an import of the
        # aprs section neither touches it nor brings runtime sub keys into aprs_ais
        store = self.dst.runtime_file('aprs')
        with store.locked() as data:
            data['aprs_msg_pool']['bulletin'].append(('local', 'bln'))
        T.apply_import(self.dst, T.loads_export(self.text_full), modes={'aprs': T.MODE_REPLACE},
                       sections=['aprs'], backup=False)
        self.assertNotIn('aprs_msg_pool', self.dst.get_CFG_aprs_ais())
        with store.locked() as data:
            self.assertEqual(data['aprs_msg_pool']['bulletin'], [('local', 'bln')])
            self.assertEqual(data['aprs_msg_pool']['message'], [])

    def test_mh_runtime_and_rx_dir(self):
        # central tables (cfg/schema): mh_cfg alarm history and last_alive are runtime data (not exported,
        # the local ones stay); ft_cfg.rx_dir is a local field that is not even exported (R17 SOLL-5)
        os.chdir(self._tmp.name)
        mh = dict(self.src.get_CFG_MH(), dx_alarm_hist=['MD6HIS'], last_alive=1234, parm_distance_alarm=77)
        self.src.set_CFG_MH(mh)
        self.src.set_ft_cfg(dict(self.src.get_ft_cfg(), rx_dir='src_dir'))
        doc = T.build_export(self.src, sections=['general'])
        os.chdir(self._dst_tmp.name)
        self.assertFalse({'dx_alarm_hist', 'dx_alarm_perma_hist', 'last_alive'} & set(doc['sections']['general']['mh_cfg']))
        self.assertNotIn('rx_dir', doc['sections']['general']['ft_cfg'])
        self.dst.set_CFG_MH(dict(self.dst.get_CFG_MH(), dx_alarm_hist=['MD7LOC'], last_alive=99))
        dst_dir = os.path.join(self._tmp.name, 'dst_dir')     # R83 (cfg/dir_rule): outside the PoPT folder
        self.dst.set_ft_cfg(dict(self.dst.get_ft_cfg(), rx_dir=dst_dir))
        doc = T.loads_export(T.dumps_export(doc))
        doc['sections']['general']['mh_cfg']['last_alive'] = 0          # a hand-made file
        doc['sections']['general']['ft_cfg']['rx_dir'] = 'foreign_dir'
        for mode in T.MODES:
            with self.subTest(mode):
                result = T.apply_import(self.dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                got = self.dst.get_CFG_MH()
                self.assertEqual((got['dx_alarm_hist'], got['last_alive'], got['parm_distance_alarm']),
                                 (['MD7LOC'], 99, 77))
                self.assertEqual(self.dst.get_ft_cfg()['rx_dir'], dst_dir)
                self.assertIn('ft_cfg.rx_dir', result['kept_local'])
        os.chdir(self._tmp.name)

    def test_old_runtime_subkeys_in_import_stay_out(self):
        doc = T.loads_export(self.text_full)
        doc['sections']['aprs']['aprs_ais']['aprs_msg_pool'] = {'message': [('old', 'msg')]}
        T.apply_import(self.dst, doc, modes={'aprs': T.MODE_REPLACE}, sections=['aprs'], backup=False)
        self.assertNotIn('aprs_msg_pool', self.dst.get_CFG_aprs_ais())

    def test_merge_and_replace(self):
        mcast = self.dst.get_MCast_CFG()
        mcast['mcast_axip_list'] = {'MD7LOC': ('198.51.100.2', 10093)}
        mcast['mcast_fixed_add'] = ['MD7LOC']
        self.dst.set_MCast_CFG(mcast)
        local_beacon = getNew_BEACON_cfg()
        local_beacon.update(own_call='MD7LOC')
        self.dst.set_Beacon_tasks([local_beacon])
        doc = T.loads_export(self.text)
        T.apply_import(self.dst, doc, sections=['mcast', 'beacons'], backup=False)
        # the AXIP addresses of the MCast members are local (pipe M10, R17b): never from the file
        self.assertEqual(set(self.dst.get_MCast_CFG()['mcast_axip_list']), {'MD7LOC'})
        self.assertEqual([b['own_call'] for b in self.dst.get_Beacon_tasks()], ['MD7LOC', 'MD1ABC'])
        T.apply_import(self.dst, doc, modes={'mcast': T.MODE_REPLACE, 'beacons': T.MODE_REPLACE},
                       sections=['mcast', 'beacons'], backup=False)
        self.assertEqual(set(self.dst.get_MCast_CFG()['mcast_axip_list']), {'MD7LOC'})
        # the fixed marks belong to the addresses: local too (MULTICAST>CONFIG-8 a)
        self.assertEqual(self.dst.get_MCast_CFG()['mcast_fixed_add'], ['MD7LOC'])
        self.assertEqual([b['own_call'] for b in self.dst.get_Beacon_tasks()], ['MD1ABC'])

    def test_converse_host_links_merged_by_name(self):
        def link(name, call, port_id=0):
            return {'name': name, 'call': call, 'mode': 'l2', 'port_id': port_id, 'via': [], 'enabled': True}
        os.chdir(self._tmp.name)
        conv = self.src.get_converse_cfg()
        conv.update(rate_lines=30, host_links=[link('md2nod', 'MD2NOD-3', 1), link('md3new', 'MD3NEW')])
        self.src.set_converse_cfg(conv)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        conv = self.dst.get_converse_cfg()
        conv['host_links'] = [link('md7loc', 'MD7LOC'), link('md2nod', 'MD2NOD-1')]
        self.dst.set_converse_cfg(conv)
        T.apply_import(self.dst, doc, sections=['general'], backup=False)
        conv = self.dst.get_converse_cfg()
        self.assertEqual(conv['rate_lines'], 30)
        self.assertEqual([(l['name'], l['call'], l['port_id']) for l in conv['host_links']],
                         [('md7loc', 'MD7LOC', 0), ('md2nod', 'MD2NOD-3', 1), ('md3new', 'MD3NEW', 0)])
        T.apply_import(self.dst, doc, modes={'general': T.MODE_REPLACE}, sections=['general'], backup=False)
        self.assertEqual([l['name'] for l in self.dst.get_converse_cfg()['host_links']], ['md2nod', 'md3new'])

    def test_import_never_switches_station_dump_on(self):
        os.chdir(self._tmp.name)
        log_cfg = self.src.get_logging_cfg()
        log_cfg.update(dump_on=True, dump_min=30)
        self.src.set_logging_cfg(log_cfg)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        for mode in (T.MODE_MERGE, T.MODE_REPLACE):
            with self.subTest(mode=mode):
                T.apply_import(self.dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                cfg = self.dst.get_logging_cfg()
                self.assertFalse(cfg['dump_on'])                # the file never switches it on
                self.assertEqual(cfg['dump_min'], 30)           # the rest comes from the file
        # switched on locally: an import with the dump off may switch it off
        cfg = self.dst.get_logging_cfg()
        cfg['dump_on'] = True
        self.dst.set_logging_cfg(cfg)
        log_cfg['dump_on'] = False
        self.src.set_logging_cfg(log_cfg)
        os.chdir(self._tmp.name)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        T.apply_import(self.dst, doc, modes={'general': T.MODE_REPLACE}, sections=['general'], backup=False)
        self.assertFalse(self.dst.get_logging_cfg()['dump_on'])

    def test_import_never_switches_mail_beacon_on(self):
        # B-0293: MAIL beacon per port and forward on a partner's beacon only stay on if they were on locally
        os.chdir(self._tmp.name)
        bbs = self.src.get_BBS_cfg()
        bbs['mail_beacon'] = {0: {'enabled': True, 'text': '%30', 'send_if_empty': True}, 1: {'enabled': True}}
        bbs['mail_beacon_days'] = 3
        bbs['fwd_bbs_cfg'] = {'MD2BBS': {'fwd_on_beacon': True}, 'MD3BBS': {'fwd_on_beacon': True}}
        self.src.set_BBS_cfg(bbs)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        for mode in T.MODES:
            with self.subTest(mode):
                bbs = self.dst.get_BBS_cfg()
                bbs['mail_beacon'] = {1: {'enabled': True}}
                bbs['fwd_bbs_cfg'] = {'MD3BBS': {'fwd_on_beacon': True}}
                self.dst.set_BBS_cfg(bbs)
                T.apply_import(self.dst, doc, modes={'bbs': mode}, sections=['bbs'], backup=False)
                bbs = self.dst.get_BBS_cfg()
                self.assertEqual({k: v['enabled'] for k, v in bbs['mail_beacon'].items()}, {0: False, 1: True})
                self.assertEqual(bbs['mail_beacon'][0]['text'], '%30')
                self.assertEqual(bbs['mail_beacon_days'], 3)
                self.assertEqual({k: v['fwd_on_beacon'] for k, v in bbs['fwd_bbs_cfg'].items()},
                                 {'MD2BBS': False, 'MD3BBS': True})
        os.chdir(self._tmp.name)

    def test_import_keeps_local_fields(self):
        # pipe finding M10: a foreign file names no files, devices, programs or endpoints of this station
        from cfg.default_config import getNew_pipe_cfg
        os.chdir(self._tmp.name)
        pipe = getNew_pipe_cfg()
        pipe.update(pipe_parm_own_call='MD1ABC', pipe_parm_port=0, pipe_parm_backend='tcp-server',
                    pipe_parm_pipe_tx='tx.txt', pipe_be_address=('192.0.2.5', 10093), pipe_parm_MaxPacDelay=5,
                    pipe_parm_Proto=True, pipe_parm_permanent=True)
        self.src.set_pipe_CFG(pipe)
        self.src.set_ext_process_cfg([dict(name='dw1', exe='direwolf', conf='dw1.conf', extra_args=['-t', '0'])])
        beacon = getNew_BEACON_cfg()
        beacon.update(own_call='MD1ABC', typ='File', text_filename='bake.txt', text='file beacon')
        self.src.set_Beacon_tasks([beacon])
        self.src.save_MAIN_CFG_to_file()
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        sections = ['pipes', 'extproc', 'beacons', 'aprs', 'mcast']
        os.chdir(self._dst_tmp.name)
        for mode in T.MODES:
            with self.subTest(mode):
                modes = {name: mode for name in sections}
                preview = T.preview_import(self.dst, doc, modes)
                self.assertIn('pipe_cfgs.0-MD1ABC.pipe_be_address', preview['pipes']['kept_local'])
                result = T.apply_import(self.dst, doc, modes=modes, sections=sections, backup=False)
                pipe = self.dst.get_pipe_CFG()['0-MD1ABC']
                self.assertEqual(pipe['pipe_parm_MaxPacDelay'], 5)          # the rest comes from the file
                self.assertEqual((pipe['pipe_parm_backend'], pipe['pipe_parm_pipe_tx']), ('file', ''))
                self.assertNotIn('pipe_be_address', pipe)
                self.assertEqual(pipe['pipe_parm_own_call'], '')     # PIPE S9: no foreign call from a file
                # SECURITY>CONFIG-11 SOLL-4: kind of pipe and permanence stay with this sysop; a new pipe from a
                # file is a UI pipe, not permanent, until set up here (SECURITY>CONFIG-12)
                self.assertEqual((pipe['pipe_parm_Proto'], pipe['pipe_parm_permanent']), (False, False))
                ext = {item['name']: item for item in self.dst.get_ext_process_cfg()}
                self.assertEqual((ext['dw1']['exe'], ext['dw1']['conf'], ext['dw1']['extra_args']), ('', '', []))
                self.assertFalse(ext['dw1']['autostart'])
                beacons = self.dst.get_Beacon_tasks()
                self.assertEqual((beacons[0]['text'], beacons[0]['text_filename']), ('file beacon', ''))
                self.assertNotEqual(self.dst.get_CFG_aprs_ais()['ais_host'], ['aprs.example.org', 14580])
                self.assertEqual(self.dst.get_MCast_CFG()['mcast_axip_list'], {})
                self.assertEqual(sorted(result['kept_local']), sorted(
                    ['pipe_cfgs.0-MD1ABC.pipe_parm_backend', 'pipe_cfgs.0-MD1ABC.pipe_parm_pipe_tx',
                     'pipe_cfgs.0-MD1ABC.pipe_parm_own_call', 'pipe_cfgs.0-MD1ABC.pipe_parm_permanent',
                     'pipe_cfgs.0-MD1ABC.pipe_parm_Proto',
                     'pipe_cfgs.0-MD1ABC.pipe_be_address', 'ext_process[dw1].exe', 'ext_process[dw1].conf',
                     'ext_process[dw1].extra_args', 'beacon_tasks[0].text_filename', 'aprs_ais.ais_host',
                     'mcast_cfg.mcast_axip_list', 'beacon_tasks.is_enabled']))     # D13.28: beacons arrive off
                # the local values stay on the next import
                pipe['pipe_be_address'] = ('127.0.0.1', 10095)
                pipe['pipe_parm_backend'] = 'tcp-server'
                self.dst.set_pipe_CFG(pipe)
                T.apply_import(self.dst, doc, modes=modes, sections=['pipes'], backup=False)
                pipe = self.dst.get_pipe_CFG()['0-MD1ABC']
                self.assertEqual((pipe['pipe_be_address'], pipe['pipe_parm_backend']),
                                 (('127.0.0.1', 10095), 'tcp-server'))
                self.dst.del_pipe_CFG('0-MD1ABC')
        os.chdir(self._tmp.name)

    def test_import_never_switches_routing_on(self):
        # KOORDINATION>CONFIG-50: a foreign file must not start the node or open node links
        os.chdir(self._tmp.name)
        routing = self.src.get_routing_cfg()
        routing['enabled'] = True
        routing['links'] = [RoutingImportRulesTest.link('MD4NOD', axip_ip='203.0.113.10', axip_port=10093),
                            RoutingImportRulesTest.link('MD5NOD')]
        routing['auto']['ports'] = {0: 2}
        self.src.set_routing_cfg(routing)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src, sections=['routing'])))
        os.chdir(self._dst_tmp.name)
        for mode in T.MODES:
            with self.subTest(mode):
                routing = self.dst.get_routing_cfg()
                routing['enabled'] = False
                routing['links'] = [RoutingImportRulesTest.link('MD5NOD')]
                routing['auto']['ports'] = {}
                self.dst.set_routing_cfg(routing)
                T.apply_import(self.dst, doc, modes={'routing': mode}, sections=['routing'], backup=False)
                routing = self.dst.get_routing_cfg()
                self.assertFalse(routing['enabled'])
                self.assertEqual({l['call']: l['enabled'] for l in routing['links']}, {'MD4NOD': False, 'MD5NOD': True})
                self.assertEqual(routing['links'][0]['axip_ip'], '203.0.113.10')     # the link itself comes
                self.assertEqual({str(k): v for k, v in routing['auto']['ports'].items() if v}, {})
        os.chdir(self._tmp.name)

    def test_import_keeps_security_protection(self):
        # R27: protection list, proxies, whitelist and the switches stay; a weaker rule is reported
        os.chdir(self._tmp.name)
        sec = self.src.get_security_cfg()
        sec.update(enabled=False, tx_block=False, protect=[{'net': '198.51.100.0/24', 'note': 'foreign'}],
                   trusted_proxies={'web_bbs': [{'net': '198.51.100.7', 'note': ''}]}, ban_base_min=20)
        rule_id = next(iter(sec['rules']))
        sec['rules'][rule_id]['mode'] = 'off'
        self.src.set_security_cfg(sec)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src, sections=['security'])))
        os.chdir(self._dst_tmp.name)
        for mode in T.MODES:
            with self.subTest(mode):
                local = self.dst.get_security_cfg()
                local.update(enabled=True, tx_block=True, protect=[{'net': '192.0.2.0/24', 'note': 'local'}],
                             trusted_proxies={})
                local['rules'][rule_id]['mode'] = 'ban'
                self.dst.set_security_cfg(local)
                preview = T.preview_import(self.dst, doc, {'security': mode})
                self.assertIn(f'security.rules.{rule_id}.mode: ban -> off', preview['security']['weaker'])
                result = T.apply_import(self.dst, doc, modes={'security': mode}, sections=['security'], backup=False)
                got = self.dst.get_security_cfg()
                self.assertEqual((got['enabled'], got['tx_block'], got['trusted_proxies']), (True, True, {}))
                self.assertEqual([p['net'] for p in got['protect']], ['192.0.2.0/24'])
                self.assertEqual(got['ban_base_min'], 20)                   # times come from the file
                self.assertEqual(got['rules'][rule_id]['mode'], 'off')       # taken ...
                self.assertIn(f'security.rules.{rule_id}.mode: ban -> off', result['weaker'])   # ... and reported
                self.assertIn('security.enabled', result['kept_local'])
        os.chdir(self._tmp.name)

    def test_import_never_switches_host_links_on(self):
        # review R21c: a foreign file must not open conversd links by itself
        def link(name, call, enabled=True):
            return {'name': name, 'call': call, 'mode': 'l2', 'port_id': 0, 'via': [], 'enabled': enabled}
        os.chdir(self._tmp.name)
        conv = self.src.get_converse_cfg()
        conv.update(host_enabled=True, host_links=[link('md2nod', 'MD2NOD'), link('md3new', 'MD3NEW'),
                                                   link('md4kep', 'MD4KEP'), link('md5off', 'MD5OFF')])
        self.src.set_converse_cfg(conv)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        for mode in T.MODES:
            with self.subTest(mode):
                conv = self.dst.get_converse_cfg()
                conv.update(host_enabled=False, host_links=[link('md2nod', 'MD2NOD-1'), link('md4kep', 'MD4KEP'),
                                                            link('md5off', 'MD5OFF', False)])
                self.dst.set_converse_cfg(conv)
                T.apply_import(self.dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                conv = self.dst.get_converse_cfg()
                self.assertFalse(conv['host_enabled'])
                # only the unchanged link that was on locally stays on
                self.assertEqual({l['name']: l['enabled'] for l in conv['host_links']},
                                 {'md2nod': False, 'md3new': False, 'md4kep': True, 'md5off': False})
        # the master switch stays on when it was on locally; the file may switch it off
        conv = self.dst.get_converse_cfg()
        conv['host_enabled'] = True
        self.dst.set_converse_cfg(conv)
        T.apply_import(self.dst, doc, sections=['general'], backup=False)
        self.assertTrue(self.dst.get_converse_cfg()['host_enabled'])
        os.chdir(self._tmp.name)
        conv = self.src.get_converse_cfg()
        conv['host_enabled'] = False
        self.src.set_converse_cfg(conv)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        T.apply_import(self.dst, doc, sections=['general'], backup=False)
        self.assertFalse(self.dst.get_converse_cfg()['host_enabled'])

    def test_import_local_keys_stay_local(self):
        # notify (R22b): api_url and chat_ids never from a file; checked through the converse section,
        # notify itself comes with feature/headless
        os.chdir(self._tmp.name)
        conv = self.src.get_converse_cfg()
        conv.update(hostname='md9far', rate_lines=33)
        self.src.set_converse_cfg(conv)
        doc = T.loads_export(T.dumps_export(T.build_export(self.src)))
        os.chdir(self._dst_tmp.name)
        conv = self.dst.get_converse_cfg()
        conv['hostname'] = 'md1loc'
        self.dst.set_converse_cfg(conv)
        with mock.patch.dict(T.IMPORT_LOCAL_KEYS, {'converse': frozenset(('hostname',))}):
            for mode in T.MODES:
                T.apply_import(self.dst, doc, modes={'general': mode}, sections=['general'], backup=False)
                conv = self.dst.get_converse_cfg()
                self.assertEqual((conv['hostname'], conv['rate_lines']), ('md1loc', 33), mode)

    def test_station_merge_keeps_local_fields_replace_does_not(self):
        self.dst.set_stat_CFG_fm_conf(station('MD2XYZ', stat_parm_Name='Lokal', stat_parm_MaxFrame=5,
                                              local_extra='x'))
        self.dst.set_stat_CFG_fm_conf(station('MD8OWN'))
        doc = T.loads_export(self.text)
        T.apply_import(self.dst, doc, sections=['stations'], backup=False)
        conf = self.dst.get_stat_CFG_fm_call('MD2XYZ')
        self.assertEqual((conf['stat_parm_Name'], conf['stat_parm_PacLen']), ('Bravo', 128))
        self.assertEqual(conf['local_extra'], 'x')
        T.apply_import(self.dst, doc, modes={'stations': T.MODE_REPLACE}, sections=['stations'], backup=False)
        conf = self.dst.get_stat_CFG_fm_call('MD2XYZ')
        self.assertNotIn('local_extra', conf)
        self.assertEqual(conf['stat_parm_MaxFrame'], getNew_station_cfg()['stat_parm_MaxFrame'])
        # stations that are not in the file are never deleted
        self.assertIn('MD8OWN', self.dst.get_stat_CFG_keys())

    def test_only_selected_sections(self):
        doc = T.loads_export(self.text)
        result = T.apply_import(self.dst, doc, sections=['beacons'], backup=False)
        self.assertEqual(result['sections'], ['beacons'])
        self.assertFalse(result['restart'])
        self.assertEqual(self.dst.get_port_CFGs(), {})
        self.assertEqual(self.dst.get_stat_CFGs(), {})
        with self.assertRaises(T.TransferError):
            T.apply_import(self.dst, T.loads_export(T.dumps_export(T.build_export(self.dst, ['gui']))),
                           sections=['ports'])

    def test_bad_mode_refused_before_anything_is_written(self):
        doc = T.loads_export(self.text)
        with self.assertRaises(T.TransferError):
            T.apply_import(self.dst, doc, modes={'ports': 'overwrite'})
        self.assertFalse(os.path.exists('data/backup'))
        self.assertEqual(self.dst.get_port_CFGs(), {})

    def test_backup_before_import(self):
        self.dst.set_stat_CFG_fm_conf(station('MD8OWN'))
        write_text('MD8OWN', '.itx', 'Info')
        self.dst.set_port_CFG_fm_id(3, port(3))
        self.dst.save_PORT_CFG_to_file()
        self.dst.save_MAIN_CFG_to_file()
        files = ['popt_cfg.popt', 'port3.popt', 'userdata/MD8OWN/statMD8OWN.popt', 'userdata/MD8OWN/MD8OWN.itx']
        before = {f: TmpDataDirMixin.read_bytes(os.path.join('data', f)) for f in files}
        result = T.apply_import(self.dst, T.loads_export(self.text))
        self.assertTrue(result['backup'].startswith(os.path.join('data', 'backup')))
        for f in files:
            self.assertEqual(TmpDataDirMixin.read_bytes(os.path.join(result['backup'], f)), before[f], f)
        self.assertNotEqual(TmpDataDirMixin.read_bytes('data/popt_cfg.popt'), before['popt_cfg.popt'])

    def test_backup_dir_not_overwritten(self):
        now = datetime.datetime(2026, 12, 19, 6, 0, 0)
        first = T.make_backup(now)
        second = T.make_backup(now)
        self.assertNotEqual(first, second)
        self.assertTrue(os.path.isdir(first) and os.path.isdir(second))


if __name__ == '__main__':
    unittest.main()


class AutomationRulesImportTest(TmpDataDirMixin, unittest.TestCase):
    """ Own automation rules (automation/rules_store.py): own section, checked import (SECURITY>PLAN-AUTOMATION-1) """

    @staticmethod
    def rule(rid, **kw):
        rule = {'id': rid, 'name': 'Regel', 'enabled': True,
                'trigger': {'type': 'time', 'at': '22:00'}, 'actions': [{'type': 'var', 'name': 'v'}]}
        rule.update(kw)
        return rule

    def setUp(self):
        super().setUp()
        self.cfg = Main_CFG()
        self.cfg.set_port_CFG_fm_id(0, port(0))
        self.cfg.set_automation_rules_cfg({'version': 1, 'rules': [self.rule('lokal')]})

    def doc(self, *rules):
        doc = T.build_export(self.cfg, sections=['automation'])
        doc['sections']['automation']['automation_rules_cfg'] = {'version': 1, 'rules': list(rules)}
        return T.loads_export(T.dumps_export(doc))

    def test_export_has_section(self):
        doc = T.build_export(self.cfg)
        self.assertIn('automation', doc['sections'])
        self.assertEqual(doc['sections']['automation']['automation_rules_cfg']['rules'][0]['id'], 'lokal')
        self.assertNotIn('automation', T.RESTART_SECTIONS)

    def test_import_checks_rules(self):
        gpio = self.rule('pin', actions=[{'type': 'gpio_pulse', 'pin': 24}])
        far = self.rule('fern', actions=[{'type': 'beacon', 'beacon_id': '7:MD1ABC>ID'}])
        here = self.rule('bake', actions=[{'type': 'beacon', 'beacon_id': '0:MD1ABC>ID'}])
        with self.assertLogs(level='WARNING'):
            result = T.apply_import(self.cfg, self.doc(gpio, far, here), backup=False)
        self.assertEqual(sorted(r.split(':')[0] for r in result['refused']),
                         ['automation_rules_cfg.rules.fern', 'automation_rules_cfg.rules.pin'])
        rules = {r['id']: r for r in self.cfg.get_automation_rules_cfg()['rules']}
        self.assertEqual(sorted(rules), ['bake', 'lokal'])              # merge keeps the local rule
        self.assertEqual((rules['bake']['enabled'], rules['bake']['imported']), (False, True))
        self.assertTrue(rules['lokal']['enabled'])
        self.assertEqual([r['id'] for r in result['automation_taken']], ['bake'])
        self.assertEqual(result['kept_local'], [])

    def test_port_from_the_same_import(self):
        # R41: a rule for a port that comes with the same file is taken; without the ports section refused
        src = Main_CFG()
        src.set_port_CFG_fm_id(0, port(0))
        src.set_port_CFG_fm_id(7, port(7, parm=('203.0.113.8', 10094)))
        src.set_automation_rules_cfg({'version': 1, 'rules': [
            self.rule('sieben', actions=[{'type': 'beacon', 'beacon_id': '7:MD1ABC>ID'}])]})
        doc = T.loads_export(T.dumps_export(T.build_export(src, sections=['ports', 'automation'])))
        preview = T.preview_import(self.cfg, doc)
        self.assertEqual(preview['automation']['refused'], [])
        # the preview follows the choice of sections (PLAN-AUTOMATION>CONFIG-9 KANN 1)
        with self.assertLogs(level='WARNING'):
            preview = T.preview_import(self.cfg, doc, sections=['automation'])
        self.assertEqual(len(preview['automation']['refused']), 1)
        self.assertEqual(list(preview), ['ports', 'automation'])           # every section still shown
        self.assertEqual(T.preview_import(self.cfg, doc, sections=['ports', 'automation'])['automation']
                         ['refused'], [])
        result = T.apply_import(self.cfg, doc, sections=['automation'], backup=False)   # log throttled: as above
        self.assertEqual([r.split(':')[0] for r in result['refused']], ['automation_rules_cfg.rules.sieben'])
        result = T.apply_import(self.cfg, doc, backup=False)
        self.assertEqual(result['refused'], [])
        self.assertEqual([r['id'] for r in result['automation_taken']], ['sieben'])
        self.assertIn('sieben', [r['id'] for r in self.cfg.get_automation_rules_cfg()['rules']])

    def test_replace_only_file(self):
        T.apply_import(self.cfg, self.doc(self.rule('neu')), modes={'automation': T.MODE_REPLACE}, backup=False)
        self.assertEqual([r['id'] for r in self.cfg.get_automation_rules_cfg()['rules']], ['neu'])

    def test_preview_reports_refused(self):
        gpio = self.rule('pin_vorschau', actions=[{'type': 'gpio_set', 'pin': 5}])     # own id: log is throttled
        with self.assertLogs(level='WARNING'):
            preview = T.preview_import(self.cfg, self.doc(gpio))
        self.assertEqual(len(preview['automation']['refused']), 1)

    def test_refused_lines_are_short(self):
        long_id = 'x' * 70
        rule = self.rule(long_id, actions=[{'type': 'gpio_set', 'pin': 5, 'f' * 300: 1}])
        with self.assertLogs(level='WARNING'):
            preview = T.preview_import(self.cfg, self.doc(rule))
        for line in preview['automation']['refused']:
            self.assertLessEqual(len(line), len('automation_rules_cfg.rules.') + 40 + 2 + 120)

    def test_local_only(self):
        from cfg.schema import remote_write_refused
        self.assertTrue(remote_write_refused('automation_rules_cfg.rules'))
