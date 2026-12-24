"""Testwache hunt R48 final (H48F-BBS-1): N148 switch for a partner forwarded over the own node.

Help fwdnode case 4 / spec 3.7: a partner with fwd_via_node keeps its port (often the AXIP port the node reaches it
on) and gets NO AXIP address. Incoming is "unchanged" (spec 3.7): over that AXIP port, directly or as origin of the
local link at the node, the box takes such a partner without an address check (N148). The only lock for that case
is axip_no_addr_strict - but the editor greys it out as soon as fwd_via_node is on, so the sysop cannot set it.
Invented calls (MD<n>xxx), RFC 5737 addresses, ports 10093+n."""
import importlib.util
import os
import unittest

import cli  # noqa: F401  (import order)
from bbs import bbs_fwd_partner as fp
from tests import test_bbs_fwd_partner_local_link as ll

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'partner_model_h48f', os.path.join(_HERE, 'gui', 'bbs_gui', 'bbs_settings', 'partner_model.py'))
pm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pm)

PORTS = {0: 'KISSSER', 3: 'AXIP'}
VIA_NODE = dict(dest_call='MD6XYZ', port_id=3, axip_add=('', 0), fwd_via_node=True, sf_pw_type='OFF')


def form(**kw):
    base = dict(port_id='3', axip_host='', axip_port='', fwd_via_node=True, axip_no_addr_strict=False,
                fwd_mode='AUTO', noConnect=False)
    base.update(kw)
    return base


class TestRuntimeTakesTheViaNodePartnerWithoutAddress(unittest.TestCase):
    """ the precondition: the runtime applies N148 (and its switch) to a fwd_via_node partner """

    def test_direct_axip_from_any_ip_accepted(self):
        conn = ll.origin('MD6XYZ', port_id=3, ip='203.0.113.66')
        self.assertEqual(fp.why_not_partner(dict(VIA_NODE), conn), '')
        self.assertTrue(fp.axip_without_address(dict(VIA_NODE), conn))

    def test_over_the_node_from_any_ip_accepted(self):
        target = ll.wired(ll.origin('MD6XYZ', port_id=3, ip='203.0.113.67'))
        self.assertEqual(fp.why_not_partner(dict(VIA_NODE), target), '')

    def test_switch_would_refuse_it(self):
        conn = ll.origin('MD6XYZ', port_id=3, ip='203.0.113.66')
        self.assertEqual(fp.why_not_partner(dict(VIA_NODE, axip_no_addr_strict=True), conn),
                         'AXIP partner without address and without password')


class TestEditorKeepsTheSwitchUsable(unittest.TestCase):
    def test_via_node_on_axip_port_switch_usable(self):
        # RED before the fix: field_states greys axip_no_addr_strict out with fwd_via_node (axip_host is off)
        states = pm.field_states(form(), PORTS)
        self.assertTrue(states['axip_no_addr_strict'],
                        'fwd_via_node partner on an AXIP port without address: N148 applies incoming, the switch '
                        'must stay usable')
        self.assertTrue(pm.no_addr_open(form(), states))

    def test_counter_checks(self):
        # radio port: no switch; AXIP with address: no switch; without via_node as before
        self.assertFalse(pm.field_states(form(port_id='0'), PORTS)['axip_no_addr_strict'])
        self.assertFalse(pm.field_states(form(axip_host='192.0.2.10', axip_port='10094'),
                                         PORTS)['axip_no_addr_strict'])
        self.assertTrue(pm.field_states(form(fwd_via_node=False), PORTS)['axip_no_addr_strict'])
        # Via and address stay closed for via_node (unchanged)
        states = pm.field_states(form(), PORTS)
        self.assertFalse(states['axip_host'])
        self.assertFalse(states['via_calls'])

    def test_saved_value_reaches_the_runtime(self):
        cfg = {'user': 'MD1BBS', 'fwd_bbs_cfg': {'MD6XYZ': dict(VIA_NODE)}}
        new, errors = pm.collect(cfg, 'MD6XYZ', form(dest_call='MD6XYZ', axip_no_addr_strict=True), ports=PORTS)
        self.assertEqual(errors, [])
        entry = new['fwd_bbs_cfg']['MD6XYZ']
        self.assertTrue(entry['axip_no_addr_strict'])
        conn = ll.origin('MD6XYZ', port_id=3, ip='203.0.113.66')
        self.assertTrue(fp.why_not_partner(entry, conn))


if __name__ == '__main__':
    unittest.main()
