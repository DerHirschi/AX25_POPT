"""
P159 (KOORDINATION>WEB-48/49) step 1: the pure data part of MAP (cli/cli_map_data.py) and the bearing helpers
(fnc/loc_fnc.py). Fail closed, no address from the configuration, no home network address in the output.
Example addresses only from RFC 5737 / RFC 3849 and example.org, ports from 10093.
"""
import unittest
from unittest import mock

from cli import cli_map_data as md
from fnc.loc_fnc import compass_point, locator_bearing


class TestBearing(unittest.TestCase):

    def test_compass_points(self):
        for deg, point in ((0, 'N'), (22.4, 'N'), (22.5, 'NE'), (90, 'E'), (180, 'S'), (247, 'SW'), (315, 'NW'),
                           (359.9, 'N'), (-45, 'NW'), (720, 'N')):
            with self.subTest(deg=deg):
                self.assertEqual(compass_point(deg), point)

    def test_compass_point_of_nothing(self):
        for bad in (None, 'x', object()):
            with self.subTest(bad=bad):
                self.assertEqual(compass_point(bad), '')

    def test_bearing_directions(self):
        # JO40 -> JO60 is due east (same latitude row, a little north of east on the great circle)
        self.assertEqual(compass_point(locator_bearing('JO40', 'JO60')), 'E')
        self.assertEqual(compass_point(locator_bearing('JO40', 'JN40')), 'S')
        self.assertEqual(compass_point(locator_bearing('JO40HD', 'JO41AB')), 'N')
        self.assertEqual(compass_point(locator_bearing('JO40', 'JO20')), 'W')
        self.assertEqual(compass_point(locator_bearing('JO40', 'JO51')), 'NE')

    def test_bearing_range(self):
        value = locator_bearing('JO40HD', 'JN58WX')
        self.assertIsInstance(value, float)
        self.assertTrue(0.0 <= value < 360.0)

    def test_bearing_none(self):
        for a, b in (('', 'JO40'), ('JO40', ''), ('XX99', 'JO40'), ('JO40', 'JO40'), (None, 'JO40'),
                     ('JO40', 12)):
            with self.subTest(a=a, b=b):
                self.assertIsNone(locator_bearing(a, b))


class TestSafeText(unittest.TestCase):

    def test_control_and_escape_never_pass(self):
        out = md.safe_text('Muster\x1b[2Jstadt\r\nX\x00')
        self.assertNotIn('\x1b', out)
        self.assertTrue(all(' ' <= c <= '~' for c in out))

    def test_umlauts_and_width(self):
        self.assertEqual(md.safe_text('Muenchen'), 'Muenchen')
        self.assertEqual(md.safe_text('München  Nord'), 'Muenchen Nord')
        self.assertEqual(md.safe_text('Großstadt', 5), 'Gross')
        self.assertEqual(md.safe_text(None), '')
        self.assertEqual(md.safe_text('中'), '?')


class TestPublicAddr(unittest.TestCase):
    """ SECURITY>KOORDINATION-716 MUSS 1: the shared positive list fnc/pub_addr plus no home network name """

    def test_public_texts_pass(self):
        for text, shown in (('telnet.example.org:10094', 'telnet.example.org:10094'),
                            (' BBS.Example.org ', 'bbs.example.org'), ('axip.example.net:10093', 'axip.example.net:10093')):
            with self.subTest(text=text):
                self.assertEqual(md.public_addr(text), shown)
                self.assertTrue(md.addr_ok(text))

    def test_global_ip_passes(self):
        import ipaddress
        with mock.patch.object(ipaddress.IPv4Address, 'is_global', new=property(lambda self: True)):
            self.assertEqual(md.public_addr('203.0.113.10:10093'), '203.0.113.10:10093')

    def test_refused(self):
        for text in ('10.0.0.5', '172.16.0.9:10094', '192.168.7.3', 'http://192.168.7.3:10094/', '127.0.0.1',
                     '169.254.1.1', '100.64.0.1', '0.0.0.0', '224.0.0.1', '255.255.255.255', 'fd00::1',
                     '[fe80::1%eth0]:10094', '::1', '[::ffff:10.0.0.5]', '010.0.0.5', '10.1', '3232235777',
                     '0xc0a80703', 'nas.local', 'nas.local:10093', 'fritz.box', 'localhost:10094',
                     'router.home.arpa', 'srv.lan:10094', 'x.localhost', '203.0.113.10 (udp 10093)',
                     'https://bbs.example.org', None, '', b'x.example.org', 42, 'a' * 81,
                     'host.example.org\r\nX', 'h\u00f6st.example.org'):
            with self.subTest(text=text):
                self.assertEqual(md.public_addr(text), '')
                self.assertFalse(md.addr_ok(text))


def _cfgs():
    ports = {
        0: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('10.0.0.5', 10093)},
        2: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('192.168.7.3', 10094)},
        3: {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('172.16.0.9', 10095)},
        4: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('10.0.0.6', 10096), 'parm_axip_Multicast': True},
    }
    web = {'bbs': {'enabled': True, 'host': '10.0.0.7', 'port': 10097},
           'sys': {'enabled': True, 'host': '192.168.7.4', 'port': 10098},
           'gui': {'enabled': False, 'host': '127.0.0.1', 'port': 10099}}
    ft = {'ftp_lan_enabled': True, 'ftp_lan_bind': '192.168.7.5', 'ftp_lan_port': 10100}
    mail = {'pop3': {'on': False, 'bind': '10.0.0.8', 'port': 10101}}
    aprs = {'on': True, 'bind': '172.16.0.10', 'port': 10102}
    ip = {'pop3': {'on': True, 'port': 10103}}
    return dict(port_cfgs=ports, web_cfg=web, ft_cfg=ft, mail_cfg=mail, aprs_srv_cfg=aprs, ip_servers=ip)


class TestAccesses(unittest.TestCase):

    def test_keys_in_order(self):
        keys = [key for key, _on in md.accesses(**_cfgs())]
        self.assertEqual(keys, ['tnport_3', 'axport_2', 'mcast_4', 'web_bbs', 'web_sys', 'web_gui', 'ftp_lan',
                                'mail_pop3', 'aprs_srv', 'nrip_pop3'])

    def test_missing_inputs_give_no_rows(self):
        self.assertEqual(md.accesses(), [])
        self.assertEqual(md.accesses(port_cfgs={1: None}, web_cfg='x', mail_cfg=[]), [])

    def test_labels(self):
        self.assertEqual(md.access_label('tnport_3'), 'Telnet [3]')
        self.assertEqual(md.access_label('nrip_pop3'), 'NET/ROM IP pop3')
        self.assertEqual(md.access_label('web_gui'), 'Remote GUI')

    def test_public_of_fail_closed(self):
        for info in (None, {}, {'access': None}, {'access': {'web_bbs': True}},
                     {'access': {'web_bbs': {'public': 'yes'}}}, {'access': {'web_bbs': {'public': 1}}},
                     {'access': {'web_bbs': {}}}, 'x'):
            with self.subTest(info=info):
                self.assertEqual(md.public_of(info, 'web_bbs'), (False, ''))
        self.assertEqual(md.public_of({'access': {'web_bbs': {'public': True, 'addr': 5}}}, 'web_bbs'), (True, ''))

    def test_other_users_see_only_public_and_on(self):
        info = {'access': {'web_bbs': {'public': True, 'addr': 'bbs.example.org'},
                           'web_gui': {'public': True, 'addr': 'gui.example.org'},     # public but off
                           'tnport_3': {'public': False, 'addr': 'telnet.example.org:10094'}}}
        rows = md.access_rows(md.accesses(**_cfgs()), info, sysop=False)
        self.assertEqual([(r['key'], r['addr']) for r in rows], [('web_bbs', 'bbs.example.org')])

    def test_default_shows_nothing(self):
        self.assertEqual(md.access_rows(md.accesses(**_cfgs()), {}, sysop=False), [])
        self.assertEqual(md.access_rows(md.accesses(**_cfgs()), None, sysop=False), [])

    def test_sysop_sees_all_with_public_flag(self):
        info = {'access': {'axport_2': {'public': True, 'addr': 'AXIP.example.org:10093'}}}
        rows = md.access_rows(md.accesses(**_cfgs()), info, sysop=True)
        self.assertEqual(len(rows), 10)
        self.assertEqual([r['key'] for r in rows if r['public']], ['axport_2'])
        self.assertEqual(rows[1]['addr'], 'axip.example.org:10093')

    def test_bad_sysop_addr_is_dropped_but_access_stays(self):
        info = {'access': {'web_bbs': {'public': True, 'addr': 'http://10.0.0.7:10097'}}}
        rows = md.access_rows(md.accesses(**_cfgs()), info, sysop=False)
        self.assertEqual([(r['key'], r['addr']) for r in rows], [('web_bbs', '')])

    def test_lan_check_no_config_address_in_rows(self):
        """ WEB-49: no 192.168 / 10 / 172.16 address and no port from the config ever reaches the rows """
        info = {'access': {key: {'public': True, 'addr': ''} for key, _on in md.accesses(**_cfgs())}}
        for sysop in (False, True):
            text = repr(md.access_rows(md.accesses(**_cfgs()), info, sysop=sysop))
            with self.subTest(sysop=sysop):
                for part in ('192.168.', '10.0.0.', '172.16.', '127.0.0.1', '1009', '1010'):
                    self.assertNotIn(part, text)


class TestPeers(unittest.TestCase):
    PEERS = [
        dict(call='MD2XYZ-7', soll_typ='N+', quality=192, port_id=0, link_state='up', axip=('192.168.7.9', 10093),
             info='MD2XYZ \x1b[31m', hidden=False, enabled=True),
        dict(call='MD3QRS-2', soll_typ='I', quality=210, port_id=2, link_state='up', hidden=True, enabled=True),
        dict(call='MD4TUV-1', soll_typ='F', quality=98, port_id=1, link_state='down', hidden=False, enabled=False),
        'junk',
    ]

    def test_other_users(self):
        rows = md.peer_rows(self.PEERS, sysop=False)
        self.assertEqual([r['call'] for r in rows], ['MD2XYZ-7'])
        self.assertNotIn('192.168', repr(rows))
        self.assertNotIn('info', rows[0])

    def test_sysop_sees_hidden_and_disabled(self):
        rows = md.peer_rows(self.PEERS, sysop=True)
        self.assertEqual([(r['call'], r['hidden'], r['enabled']) for r in rows],
                         [('MD2XYZ-7', False, True), ('MD3QRS-2', True, True), ('MD4TUV-1', False, False)])


class TestFwd(unittest.TestCase):

    def lookup(self, call):
        return {'MD2BBS': ('JO41AB', 'Nachbarstadt'), 'MD5BOX': ('jn58wx', 'Bergä\x1bdorf')}[call]

    def test_rows(self):
        cfgs = {'MD2BBS': {'port_id': 0, 'axip_add': ('192.168.7.8', 10093)}}
        info = {'MD2BBS': {'fail_since': 1000.0}}
        rows = md.fwd_rows(['MD2BBS', 'MD5BOX', 'MD6MBX'], cfgs, 'JO40HD', self.lookup, info)
        self.assertEqual(rows[0]['dir'], 'N')
        self.assertIsNotNone(rows[0]['km'])
        self.assertEqual(rows[0]['port_id'], 0)
        self.assertIsNone(rows[0]['fail'])                  # not for other users
        self.assertEqual(rows[1]['loc'], 'JN58WX')
        self.assertEqual(rows[1]['qth'], 'Bergae?dorf')
        self.assertEqual((rows[2]['loc'], rows[2]['km'], rows[2]['dir']), ('', None, ''))   # lookup failed
        self.assertNotIn('192.168', repr(rows))

    def test_sysop_gets_fail(self):
        rows = md.fwd_rows(['MD2BBS'], {}, 'JO40HD', self.lookup, {'MD2BBS': {'fail_since': 1000.0}}, sysop=True)
        self.assertEqual(rows[0]['fail'], 1000.0)

    def test_no_own_locator(self):
        rows = md.fwd_rows(['MD2BBS'], {}, '', self.lookup)
        self.assertEqual((rows[0]['km'], rows[0]['dir']), (None, ''))

    def test_distance_km(self):
        self.assertIsNone(md.distance_km('JO40', 'XX99'))
        self.assertIsNone(md.distance_km('', 'JO40'))
        self.assertGreater(md.distance_km('JO40', 'JN58'), 100)


class TestBrake(unittest.TestCase):

    def test_one_per_window(self):
        now = [100.0]
        brake = md.MapBrake(clock=lambda: now[0])
        self.assertEqual(brake.wait_s(), 0)
        self.assertTrue(brake.allow())
        now[0] += 3
        self.assertFalse(brake.allow())
        self.assertEqual(brake.wait_s(), 7)
        now[0] += 6.5
        self.assertFalse(brake.allow())                     # a refused call does not move the window
        now[0] += 0.5
        self.assertTrue(brake.allow())

    def test_clock_going_back_allows(self):
        now = [100.0]
        brake = md.MapBrake(clock=lambda: now[0])
        brake.allow()
        now[0] = 50.0
        self.assertTrue(brake.allow())


if __name__ == '__main__':
    unittest.main()
