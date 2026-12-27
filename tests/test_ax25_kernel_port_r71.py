"""
KOORDINATION (real test of the AX.25 kernel port on a test server, R71):
1) the CAP_NET_RAW hint named setcap on the system Python - every program started with it would get raw sockets.
   Now: a venv of its own with --copies, the right only on that copy, PoPT as a normal user.
2) '--add-port AX25KERNEL,INTERFACE[,NAME]' (as the GUI: the interface, param2 0). The interface call must differ
   from every PoPT station call (compared without SSID), else a warning.
3) The kernel's MaxFrame is the peer's: 7 I frames in a row while ours is 3 - all acknowledged, no REJ.
Example values only (calls MD<n>xxx, interface names ax0/ax9).
"""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_port as cp
from ax25.ax25_ports import ax25Port_AX25Kernel as kp
from tests.test_ax25_fbb_live_2212 import _Link, _frame, setUpModule, tearDownModule  # noqa: F401
from tests.test_core_console_port_telnet import Base, FakeCfg


class TestRightHint(unittest.TestCase):

    def test_system_python_never(self):
        text = kp.raw_right_hint(executable='/usr/bin/python3.11', prefix='/usr', base_prefix='/usr')
        self.assertIn('Never give it to the system Python', text)
        self.assertIn('python3 -m venv --copies DIR', text)
        self.assertIn('setcap cap_net_raw=ep DIR/bin/python3', text)
        self.assertNotIn('setcap cap_net_raw=ep /usr/bin', text)

    def test_venv_with_links(self):
        """ a normal venv links to the system interpreter: the right there would be the system Python's """
        with mock.patch.object(kp.os.path, 'realpath', side_effect=lambda p: '/usr/bin/python3.11'
                               if p.endswith('python3') else p):
            text = kp.raw_right_hint(executable='/home/u/venv/bin/python3', prefix='/home/u/venv', base_prefix='/usr')
        self.assertIn('--copies', text)
        self.assertNotIn('setcap cap_net_raw=ep /usr/bin', text)

    def test_venv_with_copy(self):
        text = kp.raw_right_hint(executable='/home/u/pv/bin/python3', prefix='/home/u/pv', base_prefix='/usr')
        self.assertIn('sudo setcap cap_net_raw=ep /home/u/pv/bin/python3', text)
        self.assertIn('normal user', text)


class TestCallClash(unittest.TestCase):
    def test_compared_without_ssid(self):
        self.assertEqual(kp.call_clash('MD1ABC-7', ['MD1NOD', 'MD1ABC']), 'MD1ABC')
        self.assertEqual(kp.call_clash('MD1IFC-1', ['MD1NOD', 'MD1ABC']), '')
        self.assertEqual(kp.call_clash('', ['MD1ABC']), '')

    def test_missing_interface(self):
        self.assertEqual(kp.read_interface_call('ax9-none'), '')


class TestParse(unittest.TestCase):
    def test_forms(self):
        self.assertEqual(cp.parse_spec('AX25KERNEL,ax0'), ('AX25KERNEL', 'ax0', 0, 'ax0'))
        self.assertEqual(cp.parse_spec('ax25kernel,ax0,Funk 2m'), ('AX25KERNEL', 'ax0', 0, 'Funk 2m'))
        self.assertEqual(cp.parse_spec('AX25KERNEL,ax0,0,Funk'), ('AX25KERNEL', 'ax0', 0, 'Funk'))

    def test_bad(self):
        for spec in ('AX25KERNEL', 'AX25KERNEL,', 'AX25KERNEL,ax0,5', 'AX25KERNEL,a b', 'AX25KERNEL,ax0,N,x',
                     'AX25KERNEL,' + 'x' * 16):
            with self.assertRaises(cp.PortSpecError, msg=spec):
                cp.parse_spec(spec)


class TestAddKernel(Base):
    def add_with(self, if_call, spec='AX25KERNEL,ax0,Funk'):
        cfg = FakeCfg()
        with mock.patch.object(kp, 'read_interface_call', return_value=if_call), \
                mock.patch.object(cp.sys if hasattr(cp, 'sys') else __import__('sys'), 'platform', 'linux'):
            rc = self.add(cfg, spec)
        return rc, cfg

    def test_added_like_the_gui(self):
        rc, cfg = self.add_with('MD1IFC')
        self.assertEqual(rc, 0, self.text())
        port = list(cfg.ports.values())[0]
        self.assertEqual((port['parm_PortTyp'], tuple(port['parm_PortParm']), port['parm_PortName']),
                         ('AX25KERNEL', ('ax0', 0), 'Funk'))
        self.assertEqual(port['parm_StationCalls'], ['MD1ABC', 'MD1NOD'])
        self.assertIn('interface ax0 has the call MD1IFC', self.text())
        self.assertNotIn('warning', self.text())
        self.assertIn('--copies', self.text())

    def test_warning_on_own_call(self):
        rc, _cfg = self.add_with('MD1NOD-3')
        self.assertEqual(rc, 0)
        self.assertIn('warning: interface ax0 has the call MD1NOD-3, the call of the PoPT station MD1NOD',
                      self.text())

    def test_interface_not_there(self):
        rc, _cfg = self.add_with('')
        self.assertEqual(rc, 0)
        self.assertIn('interface ax0 is not there now', self.text())

    def test_same_interface_twice(self):
        cfg = FakeCfg()
        with mock.patch.object(kp, 'read_interface_call', return_value=''):
            self.assertEqual(self.add(cfg, 'AX25KERNEL,ax0'), 0)
            self.assertNotEqual(self.add(cfg, 'AX25KERNEL,ax0,zwei'), 0)
        self.assertIn('already uses AX25KERNEL ax0', self.text())

    def test_asked(self):
        answers = iter(['AX25KERNEL', 'ax1', ''])
        self.assertEqual(cp.ask_spec(input_fnc=lambda prompt: next(answers), out=lambda *a: None), 'AX25KERNEL,ax1,ax1')


class TestPeerMaxFrame(unittest.TestCase):
    """ 3) the kernel sends 7 I frames in a row (its MaxFrame), ours is 3: every one acknowledged, no REJ """

    def test_seven_in_a_row(self):
        link = _Link(parm_MaxFrame=3)
        self.addCleanup(link.stop)
        link.run(0.01, [(0, _frame('SABM', pf=True, cmd=True))])
        frames = [(0.1 + i * 0.01, _frame('I', ns=i, nr=0, cmd=True, data=b'line %d\r' % i)) for i in range(7)]
        link.run(10.0, frames)
        acks = [o for o in link.out if o[1] in ('RR', 'I') and o[3] is not None]
        self.assertTrue(acks, link.out)
        self.assertEqual(acks[-1][3], 7, link.out)
        self.assertEqual(link.sent('REJ'), [])
        self.assertEqual(link.c.vr, 7)


if __name__ == '__main__':
    unittest.main()
