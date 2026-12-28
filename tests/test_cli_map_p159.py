"""
P159 (KOORDINATION>WEB-48/49) step 2: the CLI command MAP (cli/cli_commands/cli_cmd_map.py) and its text
(cli/cli_map_render.py). Every line 7-bit ASCII and at most 79 characters; guests see only public accesses and
no hidden link partner; no address from the configuration in any output (LAN check, WEB-49); the brake.
Calls MD<n>xxx, addresses RFC 5737 / example.org, ports from 10093.
"""
import datetime
import unittest
from types import SimpleNamespace
from unittest import mock

from cli import cli_map_data as md
from cli import cli_map_render as mr
from cli.cli_commands import cli_cmd_map as cm


def sample(sysop=False, links=True):
    peers = [
        dict(call='MD2XYZ-7', soll_typ='N+', quality=192, port_id=0, link_state='up', hidden=False, enabled=True),
        dict(call='MD3QRS-2', soll_typ='I', quality=210, port_id=2, link_state='up', hidden=True, enabled=True),
        dict(call='MD4TUV-1', soll_typ='F', quality=98, port_id=1, link_state='down', hidden=False, enabled=True),
    ]
    fwd = md.fwd_rows(['MD2BBS', 'MD5BOX'], {'MD2BBS': {'port_id': 0}}, 'JO40HD',
                      lambda c: {'MD2BBS': ('JO41AB', 'Nachbarstadt'), 'MD5BOX': ('JN58WX', 'Bergdorf')}[c],
                      {'MD2BBS': {'fail_since': 1000.0}}, sysop)
    access = md.access_rows([('tnport_3', True), ('web_bbs', True), ('web_sys', True)],
                            {'access': {'tnport_3': {'public': True, 'addr': 'telnet.example.org:10094'}}}, sysop)
    return dict(call='MD1NOD-3', alias='NOD', cli='NODE', sysop='Max', loc='JO40HD', qth='Musterstadt',
                version='PoPT 2.x', uptime_s=3 * 86400 + 4 * 3600, clock='28.12.26 20:15', router=True,
                ports=[dict(id=0, name='2m-1200', typ='KISSTCP', kind='radio', up=True),
                       dict(id=1, name='70cm-9k6', typ='KISSSER', kind='radio', up=True),
                       dict(id=2, name='AXIP', typ='AXIP', kind='ip', up=False)],
                links=md.peer_rows(peers, sysop) if links else None, fwd=fwd, access=access)


def check_lines(test, lines):
    for line in lines:
        test.assertLessEqual(len(line), 79, line)
        test.assertTrue(all(' ' <= c <= '~' for c in line), repr(line))


class TestRender(unittest.TestCase):

    def test_overview_fits(self):
        for sysop in (False, True):
            with self.subTest(sysop=sysop):
                lines = mr.overview(sample(sysop), sysop, now=2000.0)
                check_lines(self, lines)
                self.assertTrue(lines[0].startswith('=== MD1NOD-3 (NOD) ='))
                self.assertTrue(lines[0].endswith('28.12.26 20:15 ==='))

    def test_graphic_shape(self):
        lines = mr.graphic(sample(), sysop=False)
        # line 0 is the title; 3 ports, 2 links for other users: the station in the middle row (line 2)
        self.assertEqual(lines[1], ' [0] 2m-1200   up  --+                    +-- MD2XYZ-7  N+ q192 up')
        self.assertEqual(lines[2], ' [1] 70cm-9k6  up  --+---[  MD1NOD-3  ]---+-- MD4TUV-1  F  q 98 down')
        self.assertEqual(lines[3], ' [2] AXIP      off --+')
        self.assertNotIn('MD3QRS', '\n'.join(lines))           # hidden: not for other users

    def test_graphic_sysop_marks_hidden(self):
        text = '\n'.join(mr.graphic(sample(sysop=True), sysop=True))
        self.assertIn('MD3QRS-2  I  q210 up hidden', text)

    def test_graphic_without_links(self):
        data = sample(links=False)
        self.assertIn('(no data yet)', '\n'.join(mr.graphic(data, False)))
        data['router'] = False
        self.assertIn('(router off)', '\n'.join(mr.graphic(data, False)))
        data['links'] = []
        self.assertIn('(no links)', '\n'.join(mr.graphic(data, False)))

    def test_graphic_many_rows(self):
        data = sample()
        data['ports'] = [dict(id=i, name='P{}'.format(i), typ='AXIP', kind='ip', up=True) for i in range(9)]
        lines = mr.graphic(data, False)
        check_lines(self, lines)
        self.assertIn('+3 more (MAP PORTS)', lines[-1])
        self.assertEqual(len(lines), 1 + mr.OVERVIEW_ROWS + 1)

    def test_parts(self):
        for sub in mr.SUBS:
            if sub == 'SCHEMA':                 # its own renderer (cli_map_schema, test_cli_map_schema_p159)
                continue
            for sysop in (False, True):
                with self.subTest(sub=sub, sysop=sysop):
                    lines = mr.part(sub, sample(sysop), sysop, now=2000.0)
                    check_lines(self, lines)
                    self.assertTrue(lines[0].startswith(' MAP {} MD1NOD-3'.format(sub)))

    def test_fwd_columns(self):
        guest = '\n'.join(mr.part('FWD', sample(False), False, now=2000.0))
        self.assertIn('MD2BBS', guest)
        self.assertIn('JO41AB', guest)
        self.assertIn('[0] 2m-1200', guest)
        self.assertNotIn('Fail', guest)
        sysop = '\n'.join(mr.part('FWD', sample(True), True, now=2000.0))
        self.assertIn('Fail', sysop)
        self.assertIn('16m', sysop)

    def test_access_guest_and_sysop(self):
        guest = '\n'.join(mr.part('ACCESS', sample(False), False))
        self.assertIn('telnet.example.org:10094', guest)
        self.assertNotIn('System-Web', guest)
        self.assertNotIn('Shown to', guest)
        sysop = '\n'.join(mr.part('ACCESS', sample(True), True))
        self.assertIn('System-Web', sysop)
        self.assertIn('sysop only', sysop)
        self.assertIn('Settings > General', sysop)

    def test_access_none_public(self):
        data = sample()
        data['access'] = []
        self.assertIn('none public', '\n'.join(mr.part('ACCESS', data, False)))

    def test_hostile_texts(self):
        data = sample()
        data['qth'] = '\x1b[2J' + 'Q' * 200
        data['ports'][0]['name'] = 'x\x07\x1b]0;pwn\x07' * 5
        data['call'] = 'MD1NOD-3\r\nSYS'
        lines = mr.overview(data, False, now=2000.0)
        check_lines(self, lines)
        self.assertNotIn('\x1b', ''.join(lines))

    def test_resolve_sub(self):
        self.assertEqual(mr.resolve_sub(''), '')
        self.assertEqual(mr.resolve_sub('p'), 'PORTS')
        self.assertEqual(mr.resolve_sub('Acc'), 'ACCESS')
        self.assertEqual(mr.resolve_sub('f'), 'FWD')
        self.assertEqual(mr.resolve_sub('sch'), 'SCHEMA')     # step 4
        self.assertIsNone(mr.resolve_sub('X'))


# ---------------------------------------------------------------------------
# the command over fakes

class FakeEngine:
    enabled = True
    node_call = 'MD1NOD-3'
    alias = 'NOD'

    def __init__(self, peers):
        self.peers = peers
        self.wanted = []

    def want_snapshot(self, *parts):
        self.wanted += parts

    def latest_snapshot(self):
        return {'peers': self.peers, 'parts': frozenset({'peers'})}


class FakeBbs:
    def get_fwd_partner_calls(self):
        return ['MD2BBS']

    def fwd_partner_info(self):
        return {'MD2BBS': {'fail_since': None}}


LAN_CFG = dict(
    ports={0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('10.0.0.5', 10093)},
           2: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('192.168.7.3', 10094)},
           3: {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('172.16.0.9', 10095)}},
    web={'bbs': {'enabled': True, 'host': '10.0.0.7', 'port': 10097},
         'sys': {'enabled': True, 'host': '192.168.7.4', 'port': 10098},
         'gui': {'enabled': True, 'host': '172.16.0.11', 'port': 10099}},
    ft={'ftp_lan_enabled': True, 'ftp_lan_bind': '192.168.7.5', 'ftp_lan_port': 10100},
    mail={'pop3': {'on': True, 'bind': '10.0.0.8', 'port': 10101}},
    aprs={'on': True, 'bind': '172.16.0.10', 'port': 10102},
)


def make_map(sysop=False, station_info=None, args=(), peers=None, clock=None):
    port = lambda name, typ, up: SimpleNamespace(portname=name, port_typ=typ, device_is_running=up,  # noqa: E731
                                                 dualPort_primaryPort=None)
    handler = SimpleNamespace(
        port_manager=SimpleNamespace(ax25_ports={0: port('2m-1200', 'KISSTCP', True), 2: port('AXIP', 'AXIP', True),
                                                 3: port('TELNET', 'TELNET', True)}),
        get_routing_engine=lambda: FakeEngine(peers if peers is not None else [
            dict(call='MD2XYZ-7', soll_typ='N+', quality=192, port_id=0, link_state='up', hidden=False,
                 enabled=True, axip=('192.168.7.9', 10093)),
            dict(call='MD3QRS-2', soll_typ='I', quality=210, port_id=2, link_state='up', hidden=True,
                 enabled=True)]),
        get_bbs=lambda: FakeBbs(),
        get_stat_timer=lambda: datetime.datetime.now() - datetime.timedelta(hours=5))
    conn = SimpleNamespace(my_call_str='MD1NOD-3', to_call_str='MD7USR')
    cli_main = SimpleNamespace(cli_name='NODE', connection=conn, popt_handler=handler,
                               userDB=SimpleNamespace(get_locator=lambda c: 'JO41AB', get_qth=lambda c: 'Ort'),
                               userDB_ent=None, cli_encoding=('UTF-8',), cli_lang=1,
                               parameter=[a.encode() for a in args], is_sysop_login=sysop)
    patches = [
        mock.patch.object(cm.POPT_CFG, 'get_port_CFGs', return_value=LAN_CFG['ports'], create=True),
        mock.patch.object(cm.POPT_CFG, 'get_web_cfg', return_value=LAN_CFG['web'], create=True),
        mock.patch.object(cm.POPT_CFG, 'get_ft_cfg', return_value=LAN_CFG['ft'], create=True),
        mock.patch.object(cm.POPT_CFG, 'get_CFG_mail_srv', return_value=LAN_CFG['mail'], create=True),
        mock.patch.object(cm.POPT_CFG, 'get_CFG_aprs_srv', return_value=LAN_CFG['aprs'], create=True),
        mock.patch.object(cm.POPT_CFG, 'get_routing_cfg', return_value={'ip': {'servers': {}}}, create=True),
        mock.patch.object(cm.POPT_CFG, 'get_station_info_cfg', return_value=station_info, create=True),
        mock.patch.object(cm.POPT_CFG, 'get_guiCFG_locator', return_value='JO40HD', create=True),
        mock.patch.object(cm.POPT_CFG, 'get_guiCFG_qth', return_value='Musterstadt', create=True),
        mock.patch.object(cm.POPT_CFG, 'get_unit_cfg', return_value=None, create=True),
        mock.patch.object(cm.POPT_CFG, 'get_BBS_cfg', return_value={'fwd_bbs_cfg': {
            'MD2BBS': {'port_id': 0, 'axip_add': ('10.0.0.9', 10093)}}}, create=True),
        mock.patch.object(cm.POPT_CFG, 'get_stat_CFG_fm_call', return_value={
            'stat_parm_Name': 'Max', 'stat_parm_cli': 'NODE'}, create=True),
    ]
    cmd = cm.CliCmdMap(cli_main)
    if clock is not None:
        cmd._brake = md.MapBrake(clock=clock)
    return cmd, cli_main, patches


def run_map(sysop=False, station_info=None, args=(), peers=None):
    cmd, _cli, patches = make_map(sysop, station_info, args, peers)
    for p in patches:
        p.start()
    try:
        return cmd.cmd_map()
    finally:
        for p in patches:
            p.stop()


class TestCommand(unittest.TestCase):

    def test_declaration(self):
        (decl,) = cm.CliCmdMap.CLI_CMDS
        self.assertEqual((decl.name, decl.min_len, decl.handler), ('MAP', 3, 'cmd_map'))
        self.assertEqual(decl.deny, ('MCAST', 'BOX'))       # BOX: M stays MR

    def test_overview_text(self):
        out = run_map()
        lines = out.split('\r')
        check_lines(self, lines)
        self.assertIn('MD1NOD-3 (NOD)', out)
        self.assertIn('Sysop  : Max', out)
        self.assertIn('MD2XYZ-7', out)
        self.assertNotIn('MD3QRS', out)
        self.assertIn('MD2BBS', out)
        self.assertIn('Access: none public', out)

    def test_lan_check_every_view(self):
        """ WEB-49: no 192.168 / 10 / 172.16 address and no port from the config in any output, also not for
        the sysop, also not when the sysop typed a home address as public address """
        info = {'access': {k: {'public': True, 'addr': 'http://192.168.7.3:10094'} for k in
                           ('tnport_3', 'axport_2', 'web_bbs', 'web_sys', 'web_gui', 'ftp_lan', 'mail_pop3', 'aprs_srv')}}
        for sysop in (False, True):
            for args in ((), ('PORTS',), ('LINKS',), ('FWD',), ('ACCESS',)):
                with self.subTest(sysop=sysop, args=args):
                    out = run_map(sysop, info, args)
                    for part in ('192.168.', '10.0.0.', '172.16.', '127.0.0.1', '10094', '10095', '10097',
                                 '10098', '10099', '10100', '10101', '10102'):
                        self.assertNotIn(part, out)

    def test_public_access_with_good_address(self):
        info = {'access': {'tnport_3': {'public': True, 'addr': 'telnet.example.org:10093'},
                           'web_sys': {'public': False, 'addr': 'sys.example.org'}}}
        out = run_map(False, info, ('ACCESS',))
        self.assertIn('Telnet [3]', out)
        self.assertIn('telnet.example.org:10093', out)
        self.assertNotIn('System-Web', out)
        self.assertNotIn('sys.example.org', out)

    def test_sysop_view(self):
        out = run_map(True, None, ('ACCESS',))
        self.assertIn('System-Web', out)
        self.assertIn('sysop only', out)
        out = run_map(True, None, ('LINKS',))
        self.assertIn('MD3QRS-2', out)
        self.assertIn('hidden', out)

    def test_unknown_sub(self):
        self.assertIn('# MAP [PORTS|LINKS|FWD|ACCESS]', run_map(False, None, ('XYZ',)))

    def test_brake(self):
        now = [100.0]
        cmd, _cli, patches = make_map(clock=lambda: now[0])
        for p in patches:
            p.start()
        try:
            self.assertIn('MD1NOD-3', cmd.cmd_map())
            now[0] += 4
            self.assertEqual(cmd.cmd_map(), '\r # MAP: please wait 6 s\r')
            now[0] += 6
            self.assertIn('MD1NOD-3', cmd.cmd_map())
        finally:
            for p in patches:
                p.stop()

    def test_broken_sources_give_no_data(self):
        cmd, cli_main, patches = make_map()
        cli_main.popt_handler.port_manager = None
        cli_main.popt_handler.get_routing_engine = lambda: 1 / 0
        cli_main.popt_handler.get_bbs = lambda: None
        for p in patches:
            p.start()
        try:
            with self.assertLogs('PoPT', 'WARNING'):
                out = cmd.cmd_map()
        finally:
            for p in patches:
                p.stop()
        self.assertIn('(router off)', out)
        self.assertIn('FWD: no BBS', out)
        check_lines(self, out.split('\r'))


if __name__ == '__main__':
    unittest.main()
