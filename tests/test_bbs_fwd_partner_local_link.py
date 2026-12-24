"""R47 (KOORDINATION>BBS-72, SECURITY>BBS-37 a-e): a forward partner that connects to our node and then 'C <box>'
over the local link of the same host. Before, the local link was never a partner way: every partner coming over
the node lost its forward. Now the link is followed back by object reference (target -> _wire -> LINK_Connection)
to the caller's own connection at the node, which must pass the rules of the direct way.
Invented calls (MD<n>xxx), RFC 5737 addresses only."""
import unittest
from types import SimpleNamespace as NS

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_partner as fp
from tests.log_assert import assert_no_logs

NODE, BOX = 'MD1NOD', 'MD1BOX'
CFGS = {
    'MD6BOX': {'dest_call': 'MD6BOX', 'port_id': 3, 'axip_add': ('192.0.2.7', 10093)},       # AXIP partner
    'MD7BOX': {'dest_call': 'MD7BOX-8', 'port_id': 1, 'axip_add': ('', 0)},                   # radio partner
    'MD4BOX': {'dest_call': 'MD4BOX', 'port_id': 3, 'axip_add': ('', 0)},                     # AXIP, no address
    'MD5BOX': {'dest_call': 'MD5BOX', 'port_id': 4, 'axip_add': ('', 0), 'fwd_in_l4': True},
    'MD3BOX': {'dest_call': 'MD3BOX', 'port_id': 4, 'axip_add': ('', 0)},                     # L4 not allowed
}


class NetRomL4Session:
    """ same class name as ax25.ax25_netrom.l4_session (an L4 origin at the node) """
    def __init__(self, call, port_id=4):
        self.to_call_str, self.port_id, self.circuit = call, port_id, object()
        self._disconnected = False
        self.is_incoming_conn = True
        self.own_port = NS(port_kind='', port_typ='')


def origin(call, port_id=3, typ='AXIP', ip='192.0.2.7', kind='', state=5, incoming=True):
    """ the caller's own AX.25 connection at the node """
    return NS(to_call_str=call, port_id=port_id, axip_add=(ip, 10093 if ip else 0),
              own_port=NS(port_kind=kind, port_typ=typ), _l3_state_exec=NS(stat_index=state), closed=False,
              is_incoming_conn=incoming, LINK_Connection=None)


def wired(orig, call=None, unproven=False, chain=(NODE, BOX)):
    """ target session at the box + uplink session, wired as core/routing/local_link.connect does """
    target = NS(to_call_str=call or orig.to_call_str, port_id=orig.port_id, axip_add=('', 0),
                own_port=NS(port_kind='', port_typ=''), is_local_link=lambda: True, local_chain=chain,
                call_unproven=unproven, _disconnected=False)
    uplink = NS(_wire=target, _wire_end='', cli_uplink=True, _disconnected=False, LINK_Connection=orig,
                is_local_link=lambda: True)
    target._wire = uplink
    orig.LINK_Connection = uplink
    return target


def why(target):
    return fp.why_not_partner(fp.partner_cfg(CFGS, target.to_call_str), target)


class TestAccepted(unittest.TestCase):
    def test_axip_partner_over_the_node(self):
        with assert_no_logs(self, 'PoPT'):
            self.assertEqual(why(wired(origin('MD6BOX'))), '')

    def test_radio_partner_over_the_node(self):
        self.assertEqual(why(wired(origin('MD7BOX-8', port_id=1, typ='KISS', ip=''))), '')

    def test_l4_origin_with_fwd_in_l4(self):
        self.assertEqual(why(wired(NetRomL4Session('MD5BOX'))), '')


class TestRefused(unittest.TestCase):
    def assertRefused(self, target, part):
        reason = why(target)
        self.assertTrue(reason.startswith('way LOCAL'), reason)
        self.assertIn(part, reason)
        return reason

    def test_wrong_ip(self):
        self.assertRefused(wired(origin('MD6BOX', ip='198.51.100.9')), 'via AXIP: AXIP address')

    def test_axip_partner_without_address(self):
        # N148: accepted by default; refused only with axip_no_addr_strict and no S&F password
        self.assertEqual(why(wired(origin('MD4BOX', ip='192.0.2.9'))), '')
        strict = dict(CFGS['MD4BOX'], axip_no_addr_strict=True)
        self.assertEqual(fp.why_not_partner(strict, wired(origin('MD4BOX', ip='192.0.2.9'))),
                         'way LOCAL via AXIP: AXIP partner without address and without password')

    def test_telnet_at_the_node(self):
        self.assertRefused(wired(origin('MD6BOX', kind='TELNET', typ='', ip='')), 'via TELNET')

    def test_other_base_call(self):
        # refused before the link is looked at: the call on the target is not dest_call (any SSID, BBS-76)
        self.assertEqual(why(wired(origin('MD7BOX-9', port_id=1, typ='KISS', ip=''))), '')
        target = wired(origin('MD7BOY-8', port_id=1, typ='KISS', ip=''))
        self.assertIn('is not MD7BOX-8', fp.why_not_partner(CFGS['MD7BOX'], target))

    def test_other_call_on_the_target(self):
        self.assertRefused(wired(origin('MD6BOX-1'), call='MD6BOX'), 'other call at the node')

    def test_l4_not_allowed(self):
        self.assertRefused(wired(NetRomL4Session('MD3BOX')), 'L4 not allowed')

    def test_unproven_call(self):
        self.assertRefused(wired(origin('MD6BOX'), unproven=True), 'call unproven')

    def test_two_hops(self):
        self.assertRefused(wired(origin('MD6BOX'), chain=(NODE, 'MD2NOD', BOX)), 'local chain of 3')

    def test_outgoing_origin(self):
        self.assertRefused(wired(origin('MD6BOX', incoming=False)), 'origin not incoming')

    def test_ended_origin(self):
        self.assertRefused(wired(origin('MD6BOX', state=0)), 'origin ended')
        target = wired(origin('MD6BOX'))
        target._wire.LINK_Connection.closed = True
        self.assertRefused(target, 'origin ended')

    def test_ended_link(self):
        target = wired(origin('MD6BOX'))
        target._wire._wire_end = 'disc'
        self.assertRefused(target, 'link ended')

    def test_same_call_but_other_connection(self):
        # SECURITY>BBS-37 a/e: the wired origin is what counts; another connection with the same call does not
        target = wired(origin('MD6BOX', ip='198.51.100.9'))
        other = origin('MD6BOX')                    # right address, but not wired to this link
        other.LINK_Connection = target._wire        # even claiming the link back
        self.assertRefused(target, 'AXIP address')
        target._wire.LINK_Connection = other        # the origin points elsewhere than the link
        target._wire.LINK_Connection.LINK_Connection = object()
        self.assertRefused(target, 'origin linked elsewhere')

    def test_origin_is_a_local_link(self):
        orig = origin('MD6BOX')
        orig.is_local_link = lambda: True
        self.assertRefused(wired(orig), 'origin is a local link')

    def test_origin_of_unknown_kind(self):
        orig = NS(to_call_str='MD6BOX', port_id=3, _disconnected=False, is_incoming_conn=True, LINK_Connection=None)
        self.assertRefused(wired(orig), 'unknown kind')

    def test_not_wired(self):
        target = wired(origin('MD6BOX'))
        target._wire = None
        self.assertRefused(target, 'link not wired')

    def test_error_while_looking_refuses_with_one_line(self):
        target = wired(origin('MD6BOX'))

        class Broken:
            _wire = target
            _wire_end = ''
            cli_uplink = True
            _disconnected = False

            @property
            def LINK_Connection(self):
                raise RuntimeError('gone')
        target._wire = Broken()
        with self.assertLogs('PoPT', 'ERROR') as logs:
            self.assertRefused(target, 'origin not checked')
        self.assertNotIn('192.0.2', ''.join(logs.output))


class TestSysopHint(unittest.TestCase):
    def test_missing_axip_address(self):
        target = wired(origin('MD4BOX', ip='192.0.2.9'))
        cfg = dict(CFGS['MD4BOX'], axip_no_addr_strict=True)
        hint = fp.sysop_hint(cfg, target, fp.why_not_partner(cfg, target))
        self.assertIn('no AXIP address and no forward password', hint)

    def test_other_address_is_masked(self):
        target = wired(origin('MD6BOX', ip='198.51.100.9'))
        hint = fp.sysop_hint(CFGS['MD6BOX'], target, why(target))
        self.assertIn('not from the AXIP address in forward config', hint)
        self.assertNotIn('198.51.100.9', hint)
        self.assertIn('host-', hint)

    def test_l4_and_port_and_telnet(self):
        target = wired(NetRomL4Session('MD3BOX'))
        self.assertIn('fwd_in_l4', fp.sysop_hint(CFGS['MD3BOX'], target, why(target)))
        target = wired(origin('MD7BOX-8', port_id=2, typ='KISS', ip=''))
        self.assertEqual(fp.sysop_hint(CFGS['MD7BOX'], target, why(target)),
                         'MD7BOX came in on port 2, forward config has port 1')
        target = wired(origin('MD6BOX', kind='TELNET', typ='', ip=''))
        self.assertIn('never accepted', fp.sysop_hint(CFGS['MD6BOX'], target, why(target)))

    def test_hint_never_raises(self):
        self.assertEqual(fp.sysop_hint(None, None, 'AXIP address'), '')


class TestIpRateKind(unittest.TestCase):
    """ SECURITY>BBS-37 c: the FWDNEG IP rate (Telnet only) looks at the origin at the node, not the inner link """
    def kind(self, target):
        from cli.cli_frontends.cliBOX import BoxCLI
        fake = NS(_connection=target, _is_local_link=BoxCLI._is_local_link)
        fake._origin_conn = lambda: BoxCLI._origin_conn(fake)
        return BoxCLI._origin_kind(fake)

    def test_axip_origin_gives_no_ip_rate(self):
        target = wired(origin('MD6BOX', kind='AXIP'))
        self.assertNotEqual(self.kind(target), 'TELNET')
        self.assertEqual(why(target), '')

    def test_telnet_origin_is_seen_and_refused(self):
        target = wired(origin('MD6BOX', kind='TELNET', typ='', ip=''))
        self.assertEqual(self.kind(target), 'TELNET')
        self.assertNotEqual(why(target), '')


class TestNamesOfTheRealClasses(unittest.TestCase):
    """ the fakes use the attribute names of the real sessions (local_link.connect, LocalLinkSession, AX25Conn) """
    def test_names(self):
        import inspect
        from core.routing import local_link as ll
        from ax25.ax25_netrom import local_link as lls
        src = inspect.getsource(ll.connect)
        for name in ('target._wire, uplink._wire = uplink, target', 'uplink.cli_uplink = True',
                     'uplink.LINK_Connection, uplink.is_link = conn, True',
                     'conn.LINK_Connection, conn.is_link = uplink, True', 'target.local_chain = chain'):
            self.assertIn(name, src)
        src = inspect.getsource(lls.LocalLinkSession)
        for name in ('self._wire_end', 'def call_unproven', 'def is_local_link'):
            self.assertIn(name, src)
        from ax25.ax25_l3 import ax25Connection as ac
        src = inspect.getsource(ac)
        for name in ('self._l3_state_exec', 'def is_incoming_conn'):
            self.assertIn(name, src)


if __name__ == '__main__':
    unittest.main()
