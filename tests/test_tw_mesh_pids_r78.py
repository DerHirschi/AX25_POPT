"""
    DEV-Testwache R78 (audit C9, KOORDINATION>TESTWACHE-107), blind from doc/protokolle/mesh_envelope.md 3.1 / 6:
    a mesh port never sends NET/ROM 0xCF, IP 0xCC, ARP 0xCD, FlexNet 0xCE or segmented 0x08 frames: refused,
    counted (tx_blocked_pid), not in the monitor; a UI frame with PID 0xF0 goes out. For both mesh port types
    (Meshtastic fake driver, MeshCore real driver on a fake companion). Nothing on air; calls MD<n>xxx,
    addresses RFC 5737.
"""
import unittest

from meshtastic_fake import wait_for
from test_meshcore_port import MeshCorePortCase
from test_meshtastic_port import PortCase, tx_frame

BLOCKED = {0xCF: 'NET/ROM', 0xCC: 'IP', 0xCD: 'ARP', 0xCE: 'FlexNet', 0x08: 'segmented'}


class _Blocked:
    def sent(self):
        raise NotImplementedError

    def test_each_blocked_pid_refused_and_counted(self):
        port = self.connected_port()
        for i, pid in enumerate(BLOCKED, 1):
            port.tx(tx_frame(pid=pid))
            self.assertEqual(port.mesh_status()['tx_blocked_pid'], i, f'{BLOCKED[pid]} 0x{pid:02X} counted')
        self.assertEqual(self.sent(), [], 'nothing of it on the mesh')
        self.assertFalse(self.handler.update_monitor.called, 'a refused frame is not shown as sent')

    def test_blocked_also_on_the_device_way(self):
        port = self.connected_port()
        for pid in BLOCKED:
            port._tx_device(tx_frame(pid=pid))
        self.assertEqual(self.sent(), [])
        self.assertEqual(port.mesh_status()['tx_blocked_pid'], len(BLOCKED))

    def test_plain_ui_goes_out(self):
        port = self.connected_port()
        port.tx(tx_frame(pid=0x08))
        port.tx(tx_frame(pid=0xF0))
        self.assertTrue(wait_for(lambda: len(self.sent()) == 1), 'the 0xF0 frame is sent, the 0x08 one is not')
        self.assertEqual(port.mesh_status()['tx_blocked_pid'], 1)


class MeshtasticBlocked(_Blocked, PortCase):
    def sent(self):
        return self.driver.sent


class MeshCoreBlocked(_Blocked, MeshCorePortCase):
    def sent(self):
        return self.fake.sent


del PortCase, MeshCorePortCase      # imported bases: their own tests run in their own modules

if __name__ == '__main__':
    unittest.main()
