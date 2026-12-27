import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""DEV-Rechte R71 (SECURITY>KOORDINATION-464, KOORDINATION): devices of port_cfgs from the net.

cfg.set port_cfgs checked no field: a network admin could point a port at a serial device, a kernel interface,
a PTY link or a managed instance (started when the port opens) of this computer without gui.remote_system.
Now net_admin.port_device_hits finds them per port and _cfg_rule asks REMOTE_SYSTEM for a new or other one.
The (host, port) of a network port stays an endpoint, emptying and removing are free. Values invented
(RFC 5737, ports from 10093); nothing is written to data/.
"""
import copy
import types
import unittest
from unittest import mock

from core.ui_port import net_admin

STORED = {
    0: {'parm_PortTyp': 'KISSSER', 'parm_PortParm': ('/dev/ttyUSB0', 9600)},
    1: {'parm_PortTyp': 'KISSTCP', 'parm_PortParm': ('192.0.2.5', 10093), 'parm_ext_instance': ''},
    2: {'parm_PortTyp': 'TNC2-EMU', 'parm_PortParm': ('', 0),
        'parm_tnc2emu': {'transport': 'tcp', 'tcp_bind': '127.0.0.1', 'tcp_port': 10094, 'ser_dev': '',
                         'pty_link': ''}},
    3: {'parm_PortTyp': 'MESHTASTIC', 'parm_PortParm': ('192.0.2.6', 4403), 'parm_meshtastic': {'conn': 'tcp'}},
}


def _entry(name):
    return types.SimpleNamespace(name=name, local_only=True)


class TestPortDevicesFromTheNet(unittest.TestCase):

    def setUp(self):
        self.stored = copy.deepcopy(STORED)
        self.remote_system = False
        for attr, value in (('remote_system_on', lambda: self.remote_system),
                            ('_stored', lambda area: copy.deepcopy(self.stored) if area == 'port_cfgs' else {})):
            p = mock.patch.object(net_admin, attr, value)
            p.start()
            self.addCleanup(p.stop)
        self.rec = types.SimpleNamespace(account='MD1ADM', peer='192.0.2.10')

    def refused(self, change, origin='net'):
        value = copy.deepcopy(self.stored)
        change(value)
        return net_admin.refusal(_entry('cfg.set'), origin, 'admin', {'area': 'port_cfgs', 'value': value},
                                 self.rec)

    def assertRemoteSystem(self, change):
        self.assertEqual(self.refused(change), net_admin.REMOTE_SYSTEM_TEXT)
        self.remote_system = True
        self.assertEqual(self.refused(change), '', 'with the switch on')
        self.remote_system = False
        self.assertEqual(self.refused(change, origin='local'), '', 'at the core itself')

    def test_serial_device_and_kernel_interface(self):
        self.assertRemoteSystem(lambda v: v[0].update(parm_PortParm=('/dev/ttyACM1', 9600)))
        self.assertRemoteSystem(lambda v: v.update({5: {'parm_PortTyp': 'AX25KERNEL', 'parm_PortParm': ('ax0', 0)}}))
        self.assertRemoteSystem(lambda v: v.update({6: {'parm_PortTyp': '6PACK', 'parm_PortParm': ['/dev/ttyS1', 0]}}))

    def test_a_network_port_turned_into_a_device(self):
        """ the same text, another type: it names a device now """
        self.assertRemoteSystem(lambda v: v[1].update(parm_PortTyp='KISSSER', parm_PortParm=('/dev/ttyS0', 9600)))
        self.stored[1]['parm_PortParm'] = ('/dev/ttyS0', 9600)
        self.assertRemoteSystem(lambda v: v[1].update(parm_PortTyp='KISSSER'))

    def test_mesh_serial(self):
        self.assertRemoteSystem(lambda v: v[3].update(parm_PortParm=('/dev/ttyACM0', 0)))
        self.assertRemoteSystem(lambda v: v[3].update(parm_PortParm=('COM4', 0)))
        self.assertRemoteSystem(lambda v: v[3].update(parm_PortParm=('meshnode', 0), parm_meshtastic={'conn': 'serial'}))

    def test_tnc2emu_device_and_pty(self):
        self.assertRemoteSystem(lambda v: v[2]['parm_tnc2emu'].update(transport='serial', ser_dev='/dev/ttyUSB3'))
        self.assertRemoteSystem(lambda v: v[2]['parm_tnc2emu'].update(transport='pty', pty_link='/tmp/md1tnc'))
        self.assertRemoteSystem(lambda v: v[2]['parm_tnc2emu'].update(ser_dev='/dev/ttyUSB3'))     # transport tcp

    def test_managed_instance(self):
        """ parm_ext_instance: port_link starts the instance before the port opens """
        self.assertRemoteSystem(lambda v: v[1].update(parm_ext_instance='direwolf1'))

    def test_gpio_dcd_input(self):
        """ P99 B (SECURITY>KOORDINATION-468, DEV-Direwolf): parm_dcd_source 'gpio' -> the pin is a device here """
        self.assertRemoteSystem(lambda v: v[0].update(parm_dcd_source='gpio', parm_dcd_gpio_pin=26))
        self.stored[0].update(parm_dcd_source='gpio', parm_dcd_gpio_pin=26)
        self.assertRemoteSystem(lambda v: v[0].update(parm_dcd_gpio_pin=21))                  # another pin
        self.assertRemoteSystem(lambda v: v[1].update(parm_dcd_source='gpio', parm_dcd_gpio_pin=26))   # other port
        for change in (lambda v: v[0].update(parm_dcd_source='off'),                            # off: always
                       lambda v: v[0].update(parm_dcd_source='dw_lines'),
                       lambda v: v[0].update(parm_dcd_gpio_pin=-1),                             # emptied
                       lambda v: v[0].update(parm_dcd_gpio_hold_ms=0, parm_T1_hold_dcd=True),
                       lambda v: v[1].update(parm_dcd_gpio_pin=21)):                            # source not gpio
            with self.subTest():
                self.assertEqual(self.refused(change), '')

    def test_network_endpoints_and_other_fields_are_free(self):
        for change in (lambda v: v[1].update(parm_PortParm=('192.0.2.9', 10095)),
                       lambda v: v[3].update(parm_PortParm=('192.0.2.7', 4403)),
                       lambda v: v[0].update(parm_PortParm=('/dev/ttyUSB0', 19200)),     # baud only
                       lambda v: v[0].update(parm_TXD=300, parm_PortName='MD1')):
            with self.subTest():
                self.assertEqual(self.refused(change), '')

    def test_unchanged_emptied_removed_and_redacted(self):
        self.assertEqual(self.refused(lambda v: None), '', 'sent back as it is')
        self.assertEqual(self.refused(lambda v: v.update({str(k): v.pop(k) for k in list(v)})), '', 'str keys')
        self.assertEqual(self.refused(lambda v: v[0].update(parm_PortParm=('', 0))), '', 'emptied')
        self.assertEqual(self.refused(lambda v: v.pop(0)), '', 'port removed')
        self.assertEqual(self.refused(lambda v: v[0].update(parm_PortParm=('***', 9600))), '', 'redact mark')

    def test_odd_values(self):
        """ no dict: no device (cfg.set refuses the value itself); nothing stored: every device is new """
        self.assertEqual(net_admin.refusal(_entry('cfg.set'), 'net', 'admin', {'area': 'port_cfgs', 'value': 7},
                                           self.rec), '')
        self.assertEqual(net_admin.port_device_hits(None, {0: {'parm_PortTyp': 'KISSSER',
                                                                'parm_PortParm': '/dev/ttyS0'}}), ['0.parm_PortParm'])

    def test_cfg_set_many_too(self):
        value = copy.deepcopy(self.stored)
        value[0]['parm_PortParm'] = ('/dev/ttyACM1', 9600)
        why = net_admin.refusal(_entry('cfg.set_many'), 'net', 'admin',
                                {'items': [{'area': 'port_cfgs', 'value': value}]}, self.rec)
        self.assertEqual(why, net_admin.REMOTE_SYSTEM_TEXT)


if __name__ == '__main__':
    unittest.main()
