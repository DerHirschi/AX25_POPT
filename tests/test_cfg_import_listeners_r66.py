import cli  # noqa: F401  (import order: avoids circular imports)
"""
A configuration import never opens a listener (SECURITY>KOORDINATION-373, R66; rule SECURITY>CONFIG-19 SOLL W6).

Found in the reading of the S3.1 chain: the protection lists of cfg/cfg_transfer.py named only the web areas bbs and
sys, so a foreign file could switch the remote GUI listener web.gui on, bind it to 0.0.0.0 and point it at the TLS
files of this computer. The same held for the converse TCP server (tcp_listen, tcp_bind, tcp_listen_port) and the
port of the APRS server.

- every web area of cfg/web_cfg.ALL_AREAS (gui included) and converse: the file switches nothing on, moves no bind
  address, port or key; switching off is taken
- ports (Telnet, AXIP, TNC-EMU TCP server, TNC2 emulator over TCP): the import of a port is its purpose, it is taken,
  and a --local import warns 'Listener opens to the network'
- ratchet 1: every key named *bind*/*listen*/tls_cert/tls_key in the factory config (with its host/port siblings)
  stays local in an import
- own APRS bulletins (N128): the send switches never on, the user lists and ports local, sysop lines of a file
  arrive stopped unless the same line is active here; --local warns
- ratchet 2: every file with a socket bind() is known here; a new listener needs its keys in the protection lists
"""
import copy
import os
import re
import unittest

from cfg import cfg_transfer as T
from cfg.popt_config import Main_CFG
from cfg.web_cfg import ALL_AREAS, GUI_AREA, normalize_web_area_cfg
from cfg_tmpdir import TmpDataDirMixin

TEST_IP = '192.0.2.10'          # RFC 5737
OPEN = '0.0.0.0'
TEST_PORT = 10093
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# a socket bind() in the code -> how an import is kept from opening it (ratchet 2). A new file with a bind
# fails until its config keys are in cfg_transfer (IMPORT_LOCAL_PATHS / IMPORT_NEVER_SWITCHED_ON / LOCAL_FIELDS)
# and the reason is written here.
BIND_SITES = {
    'web/server.py': 'web.<area>.enabled never on, host/port/tls_*/behind_proxy/allowed_hosts local',
    'web/radio_bbs.py': 'web.bbs /lite over the NET/ROM IP (PRIO 105): binds only on routing.ip.kernel.ip, never on '
                        'the host of the bbs area; routing.ip.servers[web.bbs] on only if file AND local, its port, '
                        'ip.kernel and allowed_nets local (cfg_transfer._routing_import_rules; '
                        'TestRadioBbs below)',
    'ax25/ax25_ft/ftp/ftp_server.py': 'FTP over the NET/ROM IP (PRIO 145): control and data listeners bind only on '
                                      'routing.ip.kernel.ip (SecondListener / DataListener); routing.ip.servers[ftp] '
                                      'as the other servers (file AND local, port local); ft_cfg ftp_anon_enabled '
                                      'never switched on, ftp_pasv_ports local; the LAN way (ftp_lan.py): '
                                      'ftp_lan_enabled never switched on, ftp_lan_bind/ftp_lan_port local '
                                      '(tests/test_ft_share_switches_r73.py)',
    'ax25/ax25_ft/ftp/ftp_client.py': 'PoPT FTP client (PRIO 148): binds only the source address of an outgoing '
                                      'connection (kernel.ip and a port reserved by ip_servers.client_port), no '
                                      'listener, no config key',
    'web/gui_listener.py': 'web.gui (S3.1): the same as every web area (ALL_AREAS); its settings page writes only '
                           'with set_web_cfg and has no allow_plain (tests/test_gui_remote_gui_settings.py: '
                           'TestPage.test_switch_on_yes_writes_only_with_set_web_cfg, TestModel.test_no_allow_'
                           'plain_on_the_page). N199: a network address without TLS lets only private sources in '
                           '(tests/test_gui_listener_lan_plain_n199.py); N201: secrets_plain stays local '
                           '(tests/test_gui_secrets_plain_n201.py)',
    'cli/converse_tcp.py': 'converse.tcp_listen/host_enabled never on, tcp_bind/tcp_listen_port local',
    'ax25aprs/aprs_server.py': 'aprs_srv on/bind/port/allow local (LOCAL_FIELDS)',
    'bbs/mail_server/pop3_server.py': 'bbs_mail_servers on/bind/port/tls_* local (LOCAL_FIELDS, POP3 and NNTP)',
    'core/pipe/backends/tcp_server.py': 'pipe_cfgs backend/address local (LOCAL_FIELDS); off loopback a whitelist',
    'ax25/ax25_ports/telnet/telnet_server.py': 'port: taken with the port, warned',
    'ax25/ax25_ports/ax25Port_AXIP.py': 'port: taken with the port, warned (probe bind: a check, no listener)',
    'ax25/ax25_ports/ax25Port_TNC_EMU.py': 'port: taken with the port, warned; off loopback a whitelist',
    'ax25/ax25_ports/tnc_emu/transport.py': 'TNC2 emulator: taken with the port, warned; off loopback a whitelist',
    'ax25/ax25_ports/ax25Port_AX25Kernel.py': 'kernel AX.25 device, no IP listener',
    'core/console_port.py': 'console --add-port: probe whether a port is free, no listener',
    'core/wizard/probes.py': 'setup wizard: probe whether a port is free, no listener',
}
_SOCKET_BIND = re.compile(r'\b(?:sock|lsock|srv|server|probe|device|listener|self\._sock|self\.sock)\.bind\('
                          r'|def server_bind\(|HTTPServer\b|TCPServer\b|UDPServer\b|create_server\(|start_server\('
                          r'|create_datagram_endpoint')
_BIND_KEY = re.compile(r'(^|_)(bind|listen)($|_)|^tls_(cert|key)$')
_SIBLING_KEY = re.compile(r'^(host|port)$|(^|_)port$')
# keys the name walk finds that open nothing: a switch that is a client, or values per port that move with a port
_WALK_EXEMPT = {
    ('stat_cfgs',), ('port_cfgs',), ('pipe_cfgs',), ('beacon_tasks',),
}


def _code_bind_files():
    found = set()
    for top, dirs, files in os.walk(ROOT):
        dirs[:] = [d for d in dirs if d not in ('.git', 'tests', 'data', '__pycache__', 'venv', '.venv')]
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(top, name)
            with open(path, encoding='utf-8', errors='replace') as f:
                text = f.read()
            if _SOCKET_BIND.search(text):
                found.add(os.path.relpath(path, ROOT).replace(os.sep, '/'))
    return found


def _get(node, path):
    for part in path:
        node = node[part]
    return node


def _set(node, path, value):
    for part in path[:-1]:
        node = node[part]
    node[path[-1]] = value


def _section_of(key):
    for name, keys in T.SECTIONS.items():
        if key in keys:
            return name
    return None


def _other_value(value, n):
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return TEST_PORT + n
    if isinstance(value, str):
        return OPEN if 'bind' in str(value) or value in ('', '127.0.0.1', 'localhost') else '/tmp/x{}.pem'.format(n)
    return value


def _area(web, area):
    """ the settings of a web area; gui is absent until set (absent = off, cfg/web_cfg.py) """
    return web[area] if area in web else normalize_web_area_cfg(area, {})


def _with_gui(cfg):
    """ the local config with the gui area stored (factory values: off, loopback) """
    web = cfg.get_web_cfg()
    web[GUI_AREA] = normalize_web_area_cfg(GUI_AREA, {})
    cfg.set_web_cfg(web)
    return cfg


class _Base(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.cfg = _with_gui(Main_CFG())

    def web_doc(self):
        doc = T.build_export(self.cfg, sections=['web'], strip_addresses=False)
        for area in ALL_AREAS:
            doc['sections']['web']['web'].setdefault(area, {}).update(
                enabled=True, host=OPEN, port=TEST_PORT, tls_cert='/etc/x/cert.pem', tls_key='/etc/x/key.pem',
                behind_proxy=True, allowed_hosts=[TEST_IP])
        return doc

    def converse_doc(self):
        doc = T.build_export(self.cfg, sections=['general'], strip_addresses=False)
        doc['sections']['general']['converse'].update(host_enabled=True, tcp_listen=True, tcp_bind=OPEN,
                                                      tcp_listen_port=TEST_PORT)
        return doc


class TestWebAreas(_Base):

    def test_gui_is_an_area(self):
        self.assertIn('gui', ALL_AREAS)

    def test_file_opens_no_web_area(self):
        for local_gui in (True, False):
            with self.subTest(local_gui=local_gui):
                cfg = _with_gui(Main_CFG())
                if not local_gui:
                    web = cfg.get_web_cfg()
                    web.pop(GUI_AREA)
                    cfg.set_web_cfg(web)
                before = copy.deepcopy(cfg.get_web_cfg())
                self.assertEqual(GUI_AREA in before, local_gui)
                T.apply_import(cfg, self.web_doc(), backup=False)
                web = cfg.get_web_cfg()
                for area in ALL_AREAS:
                    for key in ('enabled', 'host', 'port', 'tls_cert', 'tls_key', 'behind_proxy', 'allowed_hosts'):
                        self.assertEqual(_area(web, area)[key], _area(before, area)[key], (area, key))

    def test_kept_local_names_gui(self):
        preview = T.preview_import(self.cfg, self.web_doc())
        kept = preview['web']['kept_local']
        for path in ('web.gui.host', 'web.gui.port', 'web.gui.tls_cert', 'web.gui.tls_key', 'web.gui.allowed_hosts'):
            self.assertIn(path, kept)

    def test_switch_off_is_taken(self):        # counter-check: a file may switch the listener off
        web = copy.deepcopy(self.cfg.get_web_cfg())
        web['gui']['enabled'] = True
        self.cfg.set_web_cfg(web)
        self.assertIs(self.cfg.get_web_cfg()['gui']['enabled'], True)
        doc = T.build_export(self.cfg, sections=['web'])
        doc['sections']['web']['web']['gui']['enabled'] = False
        T.apply_import(self.cfg, doc, backup=False)
        self.assertIs(self.cfg.get_web_cfg()['gui']['enabled'], False)

    def test_local_import_takes_and_warns(self):     # counter-check: --local at the console takes and warns
        doc = self.web_doc()
        warnings = T.local_warnings({'web': self.cfg.get_web_cfg()}, {'web': doc['sections']['web']['web']})
        for area in ALL_AREAS:
            self.assertTrue(any(w.startswith('Listener opens to the network: web {} '.format(area))
                                for w in warnings), (area, warnings))
        T.apply_import(self.cfg, doc, backup=False, local=True)
        gui = self.cfg.get_web_cfg()['gui']
        self.assertEqual((gui['enabled'], gui['host'], gui['port']), (True, OPEN, TEST_PORT))

    def test_loopback_no_warning(self):
        doc = self.web_doc()
        doc['sections']['web']['web']['gui']['host'] = '127.0.0.1'
        warnings = T.local_warnings({'web': self.cfg.get_web_cfg()}, {'web': doc['sections']['web']['web']})
        self.assertFalse(any(w.startswith('Listener opens to the network: web gui') for w in warnings), warnings)


class TestRadioBbs(_Base):
    """ web.bbs /lite over the NET/ROM IP (web/radio_bbs.py): a file never opens it or moves it """
    RADIO_PORT = TEST_PORT + 2

    def routing_doc(self):
        doc = T.build_export(self.cfg, sections=['routing'], strip_addresses=False)
        ip = doc['sections']['routing']['routing'].setdefault('ip', {})
        ip.setdefault('servers', {})['web.bbs'] = {'on': True, 'port': self.RADIO_PORT}
        ip['kernel'] = {'enabled': True, 'dev': 'popt0', 'ip': TEST_IP, 'bits': 24}
        ip['allowed_nets'] = ['0.0.0.0/0']
        return doc

    def ip(self):
        return self.cfg.get_CFG_by_key('routing').get('ip') or {}

    def test_file_opens_no_radio_listener(self):
        before = copy.deepcopy(self.ip())
        T.apply_import(self.cfg, self.routing_doc(), backup=False)
        ip = self.ip()
        entry = (ip.get('servers') or {}).get('web.bbs') or {}
        self.assertFalse(entry.get('on'))
        self.assertEqual(entry.get('port', 0), ((before.get('servers') or {}).get('web.bbs') or {}).get('port', 0))
        self.assertEqual(ip.get('kernel'), before.get('kernel'))
        self.assertEqual(ip.get('allowed_nets') or [], before.get('allowed_nets') or [])

    def test_on_locally_stays_on_with_the_local_port(self):    # counter-check: a file may keep it on, never move it
        routing = self.cfg.get_CFG_by_key('routing')
        routing.setdefault('ip', {}).setdefault('servers', {})['web.bbs'] = {'on': True, 'port': TEST_PORT + 3}
        self.cfg.set_CFG_by_key('routing', routing)
        T.apply_import(self.cfg, self.routing_doc(), backup=False)
        self.assertEqual(self.ip()['servers']['web.bbs'], {'on': True, 'port': TEST_PORT + 3})


class TestConverse(_Base):

    def test_file_opens_no_tcp_server(self):
        before = copy.deepcopy(self.cfg.get_CFG_by_key('converse'))
        T.apply_import(self.cfg, self.converse_doc(), backup=False)
        conv = self.cfg.get_CFG_by_key('converse')
        for key in ('host_enabled', 'tcp_listen', 'tcp_bind', 'tcp_listen_port'):
            self.assertEqual(conv[key], before[key], key)

    def test_other_fields_still_taken(self):    # counter-check: the section is imported, only these stay
        doc = self.converse_doc()
        doc['sections']['general']['converse']['rate_lines'] = 33
        T.apply_import(self.cfg, doc, backup=False)
        self.assertEqual(self.cfg.get_CFG_by_key('converse')['rate_lines'], 33)

    def test_local_warns(self):
        doc = self.converse_doc()
        warnings = T.local_warnings({'converse': self.cfg.get_CFG_by_key('converse')},
                                    {'converse': doc['sections']['general']['converse']})
        self.assertIn('Listener opens to the network: converse {}:{}'.format(OPEN, TEST_PORT), warnings)
        doc['sections']['general']['converse']['tcp_bind'] = '127.0.0.1'
        warnings = T.local_warnings({}, {'converse': doc['sections']['general']['converse']})
        self.assertFalse(any('converse' in w and 'Listener' in w for w in warnings), warnings)


class TestPortWarnings(_Base):

    def ports(self, **conf):
        return {'port_cfgs': {3: dict(conf)}}

    def test_telnet_axip_emu_warned(self):
        for typ in T.PORT_LISTEN_TYPES:
            out = T.local_warnings({}, self.ports(parm_PortTyp=typ, parm_PortParm=(OPEN, TEST_PORT)))
            self.assertIn('Listener opens to the network: port 3 {} {}:{}'.format(typ, OPEN, TEST_PORT), out)
            out = T.local_warnings({}, self.ports(parm_PortTyp=typ, parm_PortParm=('', TEST_PORT)))
            self.assertIn('Listener opens to the network: port 3 {} *:{}'.format(typ, TEST_PORT), out)

    def test_loopback_same_or_client_not_warned(self):
        self.assertEqual([w for w in T.local_warnings({}, self.ports(parm_PortTyp='TELNET',
                                                                     parm_PortParm=('127.0.0.1', TEST_PORT)))
                          if 'Listener' in w], [])
        same = self.ports(parm_PortTyp='TELNET', parm_PortParm=(OPEN, TEST_PORT))
        self.assertEqual([w for w in T.local_warnings(same, copy.deepcopy(same)) if 'Listener' in w], [])
        client = self.ports(parm_PortTyp='KISSTCP', parm_PortParm=(TEST_IP, TEST_PORT))
        self.assertEqual([w for w in T.local_warnings({}, client) if 'Listener' in w], [])

    def test_tnc2emu_tcp_warned(self):
        emu = self.ports(parm_PortTyp='TNC2-EMU', parm_PortParm=('', 0),
                         parm_tnc2emu={'transport': 'tcp', 'tcp_bind': OPEN, 'tcp_port': TEST_PORT})
        self.assertIn('Listener opens to the network: port 3 TNC2EMU {}:{}'.format(OPEN, TEST_PORT),
                      T.local_warnings({}, emu))
        emu['port_cfgs'][3]['parm_tnc2emu']['tcp_bind'] = '127.0.0.1'
        self.assertEqual([w for w in T.local_warnings({}, emu) if 'Listener' in w], [])

    def test_bad_values_never_raise(self):
        for conf in ({'parm_PortTyp': 'TELNET', 'parm_PortParm': None}, {'parm_PortTyp': None},
                     {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('x',)}, {'parm_tnc2emu': 'tcp'}):
            T.local_warnings({'port_cfgs': {3: 'x'}}, {'port_cfgs': {3: conf, 4: None}})
        T.local_warnings({}, {'port_cfgs': ['x']})


def _bln_line(bid='3', text='Net tonight 20:00', active=True):
    return {'id': bid, 'group': '', 'text': text, 'ports': [0], 'interval_min': 30, 'duration_min': 240,
            'active': active}


class TestBulletins(_Base):
    """ own APRS bulletins (N128, SECURITY>RECHTE-27 MUSS 1) """

    def set_local(self, **values):
        ais = self.cfg.get_CFG_aprs_ais()
        ais.update(values)
        self.cfg.set_CFG_aprs_ais(ais)

    def doc(self, **values):
        doc = T.build_export(self.cfg, sections=['aprs'], strip_addresses=False)
        doc['sections']['aprs']['aprs_ais'].update(values)
        return doc

    def test_switches_never_on_lists_local(self):
        self.set_local(aprs_bln_user_block=['MD2BAD'], aprs_bln_user_allow=['MD2OK'], aprs_bln_user_ports=[0])
        T.apply_import(self.cfg, self.doc(aprs_bln_tx_active=True, aprs_bln_user_tx=True, aprs_bln_user_block=[],
                                          aprs_bln_user_allow=[], aprs_bln_user_ports=[0, 1, 2]), backup=False)
        ais = self.cfg.get_CFG_aprs_ais()
        self.assertEqual((ais['aprs_bln_tx_active'], ais['aprs_bln_user_tx']), (False, False))
        self.assertEqual((ais['aprs_bln_user_block'], ais['aprs_bln_user_allow'], ais['aprs_bln_user_ports']),
                         (['MD2BAD'], ['MD2OK'], [0]))

    def test_switch_off_taken(self):            # counter-check
        self.set_local(aprs_bln_tx_active=True, aprs_bln_user_tx=True)
        T.apply_import(self.cfg, self.doc(aprs_bln_tx_active=False, aprs_bln_user_tx=False), backup=False)
        ais = self.cfg.get_CFG_aprs_ais()
        self.assertEqual((ais['aprs_bln_tx_active'], ais['aprs_bln_user_tx']), (False, False))

    def test_sysop_lines_arrive_stopped(self):
        self.set_local(aprs_bln_tx_active=True, aprs_bln_tx=[_bln_line('1', 'Same line')])
        doc = self.doc(aprs_bln_tx=[_bln_line('1', 'Same line'), _bln_line('2', 'New line'),
                                    _bln_line('3', 'Off line', active=False)])
        kept = T.preview_import(self.cfg, doc)['aprs']['kept_local']
        self.assertIn('aprs_ais.aprs_bln_tx.active', kept)
        T.apply_import(self.cfg, doc, backup=False)
        lines = {ln['id']: ln for ln in self.cfg.get_CFG_aprs_ais()['aprs_bln_tx']}
        self.assertEqual({k: v['active'] for k, v in lines.items()}, {'1': True, '2': False, '3': False})
        self.assertEqual(lines['2']['text'], 'New line')            # the line itself is taken
        self.assertIs(self.cfg.get_CFG_aprs_ais()['aprs_bln_tx_active'], True)

    def test_changed_text_counts_as_new(self):
        self.set_local(aprs_bln_tx=[_bln_line('1', 'Old text')])
        T.apply_import(self.cfg, self.doc(aprs_bln_tx=[_bln_line('1', 'Other text')]), backup=False)
        self.assertIs(self.cfg.get_CFG_aprs_ais()['aprs_bln_tx'][0]['active'], False)

    def test_local_takes_and_warns(self):
        doc = self.doc(aprs_bln_tx_active=True, aprs_bln_tx=[_bln_line('2', 'New line')])
        warnings = T.local_warnings({'aprs_ais': self.cfg.get_CFG_aprs_ais()},
                                    {'aprs_ais': doc['sections']['aprs']['aprs_ais']})
        self.assertIn('Bulletin goes on air: aprs_ais.aprs_bln_tx BLN2', warnings)
        self.assertIn('Switched on: aprs_ais.aprs_bln_tx_active', warnings)
        T.apply_import(self.cfg, doc, backup=False, local=True)
        ais = self.cfg.get_CFG_aprs_ais()
        self.assertEqual((ais['aprs_bln_tx_active'], ais['aprs_bln_tx'][0]['active']), (True, True))

    def test_bad_lines_never_raise(self):
        T._bln_lines_stopped({'aprs_bln_tx': 'x'}, {'aprs_bln_tx': [None, 'x', {'active': True}]}, [])
        T._bln_lines_stopped(None, {'aprs_bln_tx': None}, [])
        T.local_warnings({'aprs_ais': 'x'}, {'aprs_ais': {'aprs_bln_tx': [None, {'active': True, 'id': None}]}})


class TestRatchet(_Base):

    def factory_listener_paths(self):
        """ (config key, path) of every key with a bind or listen effect in the factory config, with its
        host/port siblings """
        config = dict(self.cfg._config)
        config['web'] = self.cfg.get_web_cfg()
        found = []

        def walk(key, node, path):
            if not isinstance(node, dict):
                return
            names = [n for n in node if isinstance(n, str)]
            if any(_BIND_KEY.search(n) for n in names):
                for name in names:
                    if _BIND_KEY.search(name) or _SIBLING_KEY.search(name):
                        found.append((key, path + (name,)))
            for name, sub in node.items():
                walk(key, sub, path + (name,))

        for key, value in config.items():
            if (key,) in _WALK_EXEMPT or key in T.RUNTIME_KEYS:
                continue
            walk(key, value, ())
        return found

    def test_walk_finds_the_known_listeners(self):     # counter-check: the walk sees them
        found = self.factory_listener_paths()
        for item in (('web', ('gui', 'host')), ('web', ('gui', 'port')), ('converse', ('tcp_bind',)),
                     ('converse', ('tcp_listen_port',)), ('aprs_srv', ('port',)),
                     ('bbs_mail_servers', ('pop3', 'bind'))):
            self.assertIn(item, found)

    def test_every_listener_key_stays_local(self):
        found = self.factory_listener_paths()
        self.assertGreater(len(found), 20)
        for n, (key, path) in enumerate(found):
            section = _section_of(key)
            self.assertIsNotNone(section, key)
            with self.subTest(key=key, path=path):
                cfg = _with_gui(Main_CFG())
                current = cfg.get_web_cfg() if key == 'web' else cfg.get_CFG_by_key(key)
                before = copy.deepcopy(_get(current, path))
                doc = T.build_export(cfg, sections=[section], strip_addresses=False)
                payload = doc['sections'][section][key]
                if key == 'web':
                    for area in ALL_AREAS:
                        payload.setdefault(area, copy.deepcopy(current[area]))
                _set(payload, path, _other_value(before, n))
                self.assertNotEqual(_get(payload, path), before)
                T.apply_import(cfg, doc, backup=False)
                after = cfg.get_web_cfg() if key == 'web' else cfg.get_CFG_by_key(key)
                self.assertEqual(_get(after, path), before, 'an import changes {}.{}'.format(key, '.'.join(path)))

    def test_every_bind_site_is_known(self):
        found = _code_bind_files()
        self.assertIn('web/server.py', found)            # counter-check: the scan sees the web server
        unknown = sorted(found - set(BIND_SITES))
        self.assertEqual(unknown, [], 'new socket bind(): put its config keys into the import protection lists '
                                      '(cfg/cfg_transfer.py) and the file into BIND_SITES')
        self.assertEqual(sorted(set(BIND_SITES) - found), [], 'BIND_SITES names a file without bind()')


if __name__ == '__main__':
    unittest.main()
