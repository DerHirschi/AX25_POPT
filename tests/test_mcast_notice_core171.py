"""
KOORDINATION>CORE-171 (R78): the notice "please register" of the MCast server to non-members (dev branch: on every
frame, no switch). Now: switch mcast_welcome_on (default on, as in the dev branch); the cooldown per station (base
call, all SSIDs and addresses) instead of per call/IP; never a notice on a UI response to our server call or to
CH2ALL - the notice or channel text of another server - so two servers do not answer each other's notices (no
loop). Real AX.25 frames (encode/decode) for the C bits; addresses RFC 5737, ports 10093+n, calls MD<n>xxx.
"""
import unittest

import cli  # noqa: F401  (import order)
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_ports.ax25Multicast import _is_server_notice
from ax25.ax25_ports.mcast.limits import partner_source
from cfg import cfg_schema
from cfg.default_config import getNew_mcast_cfg
from mcast_fake import McastEnv, make_frame, mcast_cfg, IP_A, IP_C, IP_D

OTHER_SERVER = 'MD8MCS'


def wire_frame(from_call, to_call, cmd, ip=IP_D, port=10094, flag='UI', text=b'please register'):
    """ a frame as it comes from the AXIP port: encoded like send_UI_frame does, decoded again """
    tx = AX25Frame(dict(from_call_str=from_call, to_call_str=to_call, via_calls=[], axip_add=(ip, port)))
    if flag == 'UI':
        tx.ctl_byte.UIcByte()
        tx.pid_byte.pac_types[0xF0]()
        tx.payload = text
    else:
        tx.ctl_byte.SABMcByte()
    tx.ctl_byte.cmd, tx.ctl_byte.pf = cmd, False
    tx.encode_ax25frame()
    rx = AX25Frame()
    rx.decode_ax25frame(tx.data_bytes)
    rx.axip_add = (ip, port)
    rx.addr_uid = f'{from_call}:{to_call}'
    return rx


class TestUiResponse(unittest.TestCase):
    def test_bits(self):
        def notice(frame):
            return _is_server_notice(frame, 'MD0MCS')
        self.assertTrue(notice(wire_frame(OTHER_SERVER, 'MD0MCS', cmd=False)))        # a notice to us
        self.assertTrue(notice(wire_frame(OTHER_SERVER, 'CH2ALL', cmd=False)))        # channel text
        self.assertFalse(notice(wire_frame('MD7XYZ', 'MD9ALL', cmd=False)))           # PoPT UI: response, too
        self.assertFalse(notice(wire_frame('MD7XYZ', 'MD0MCS', cmd=True)))            # a command to us
        self.assertFalse(notice(wire_frame('MD7XYZ', 'MD0MCS', cmd=False, flag='SABM')))
        self.assertFalse(notice(make_frame('MD7XYZ', IP_D, to_call='MD0MCS')))        # no control field
        self.assertFalse(_is_server_notice(wire_frame(OTHER_SERVER, 'MD0MCS', cmd=False), ''))

    def test_default_and_schema(self):
        self.assertIs(getNew_mcast_cfg()['mcast_welcome_on'], True)
        entry = cfg_schema.find('mcast_cfg.mcast_welcome_on')
        self.assertIsNotNone(entry)
        self.assertEqual(entry['type'], 'bool')


class TestPartners(unittest.TestCase):
    """ coordination decision (KOORDINATION>CORE-172): UserDB AXIP entries get the notice again, routing links
    over AXIP stay partners (no learning, no notice) """
    def test_partner_source(self):
        from types import SimpleNamespace
        cfg = SimpleNamespace(get_stat_CFGs=lambda: {'MD1OWN': {}},
                              get_routing_cfg=lambda: {'links': [{'call': 'MD6LNK-2', 'axip_ip': '198.51.100.9'},
                                                                 {'call': 'MD6RF', 'axip_ip': ''}]})
        user_db = SimpleNamespace(db={'MD7USR': SimpleNamespace(AXIP=('203.0.113.7', 10093))})
        calls, ips, own = partner_source(cfg, user_db)()
        self.assertEqual((calls, ips, own), ({'MD6LNK-2', 'MD6LNK'}, {'198.51.100.9'}, {'MD1OWN'}))


class TestNotice(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg({'MD2AAA': (IP_A, 10093)}))

    def test_notice_of_another_server_gets_no_notice(self):
        """ server A's notice to server B (a non-member of A) - B does not answer it: no loop """
        self.rx(wire_frame(OTHER_SERVER, 'MD0MCS', cmd=False))
        self.rx(wire_frame(OTHER_SERVER, 'CH2ALL', cmd=False, text=b'channel text'))
        self.assertEqual(self.port.ui, [])
        self.assertNotIn('mcast_new_member', [a[2] for a, _kw in self.reports])

    def test_beacon_and_connect_of_a_new_station_get_the_notice(self):
        self.rx(wire_frame('MD7XYZ', 'BEACON', cmd=True))
        self.assertEqual(len(self.port.ui), 1)
        self.assertEqual(self.port.ui[0][1], 'MD7XYZ')
        self.rx(wire_frame('MD7XYW', 'MD0MCS', cmd=True, flag='SABM', ip=IP_C, port=10095))
        self.assertEqual(len(self.port.ui), 2)
        self.rx(wire_frame('MD7XYV', 'MD9ALL', cmd=False, ip=IP_C, port=10096))   # a PoPT UI frame (response)
        self.assertEqual(len(self.port.ui), 3)

    def test_own_notice_back_from_the_wire_is_ignored(self):
        """ the notice this server sends, sent back by a station (echo): a UI response, no notice on it """
        self.rx(make_frame('MD7XYZ', IP_D, 10094))
        own, to, add, text = self.port.ui[0]
        self.rx(wire_frame(to, own, cmd=False, ip=add[0], port=add[1], text=text))
        self.assertEqual(len(self.port.ui), 1)

    def test_cooldown_per_station(self):
        """ SSIDs and other addresses of one station share the cooldown """
        self.rx(make_frame('MD7XYZ', IP_D, 10094))
        self.rx(make_frame('MD7XYZ', IP_D, 10094, ssid=5))
        self.rx(make_frame('MD7XYZ', IP_C, 10095, ssid=7))
        self.assertEqual(len(self.port.ui), 1)
        self.rx(make_frame('MD7XYV', IP_D, 10094))                   # another station: its own notice
        self.assertEqual(len(self.port.ui), 2)

    def test_switch_off(self):
        self.store.cfg['mcast_welcome_on'] = False
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10094))
        self.rx(wire_frame('MD7XYV', 'BEACON', cmd=True))
        self.assertEqual(self.port.ui, [])
        self.store.cfg['mcast_welcome_on'] = True
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10094, payload='again'))
        self.assertEqual(len(self.port.ui), 1)

    def test_old_config_without_the_key_is_on(self):
        self.store.cfg.pop('mcast_welcome_on', None)
        self.srv.reinit_mcast_cfgs()
        self.rx(make_frame('MD7XYZ', IP_D, 10094))
        self.assertEqual(len(self.port.ui), 1)


if __name__ == '__main__':
    unittest.main()
