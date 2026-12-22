"""KOORDINATION, gap check of the setup (DEV-TNC) E2: the port settings refuse a TCP port, PTY link or serial
device that another PoPT port already uses. Before, this was only seen at the start (bind/open error).
Counter checks: other address, other port, own port, ports that do not listen (AXIP UDP, KISS TCP client).
"""
import unittest

from gui.settings.port_settings import tnc2emu_model as m

RADIO = {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'Radio', 'parm_PortParm': ('127.0.0.1', 10094)}


def emu(**kw):
    cfg = dict(transport='tcp', tcp_bind='127.0.0.1', tcp_port=10093, radio_port=1, mycalls=['MD1ABC'])
    cfg.update(kw)
    return {'parm_PortTyp': 'TNC2-EMU', 'parm_PortName': 'Emu', 'parm_tnc2emu': cfg}


def form(**kw):
    f = m.tnc2emu_form({'radio_port': 1, 'mycalls': ['MD2ABC'], 'tcp_port': 10093},
                       {1: RADIO})
    f.update(kw)
    return f


def collect(f, ports, own_id=5):
    return m.collect(f, port_ids=(1,), own_id=own_id, whitelist_active=True, port_cfgs=ports)


class TestClash(unittest.TestCase):
    def test_tcp_port_of_telnet_and_other_emulator(self):
        for other in ({'parm_PortTyp': 'TELNET', 'parm_PortName': 'Tn', 'parm_PortParm': ('0.0.0.0', 10093)},
                      {'parm_PortTyp': 'TNC-EMU-TCP-SRV', 'parm_PortName': 'K', 'parm_PortParm': ('', 10093)},
                      emu()):
            _cfg, errors = collect(form(), {1: RADIO, 3: other})
            self.assertEqual(errors, [('tcp_port', 't2e_err_clash', (f"3: {other['parm_PortName']}",))], other)

    def test_tcp_counter_checks(self):
        ports = {1: RADIO, 2: {'parm_PortTyp': 'AXIP', 'parm_PortParm': ('0.0.0.0', 10093)},
                 3: emu(tcp_port=10095), 4: emu(tcp_bind='192.0.2.1'), 5: emu()}
        self.assertEqual(collect(form(), ports)[1], [])         # 5 is the port itself
        self.assertEqual(collect(form(tcp_bind='0.0.0.0'), {4: emu(tcp_bind='192.0.2.1')})[1],
                         [('tcp_port', 't2e_err_clash', ('4: Emu',))])

    def test_pty_link(self):
        ports = {3: emu(transport='pty', pty_link='/tmp/popt-md1')}
        errors = collect(form(transport='pty', pty_link='/tmp/./popt-md1'), ports)[1]
        self.assertEqual(errors, [('pty_link', 't2e_err_clash', ('3: Emu',))])
        self.assertEqual(collect(form(transport='pty', pty_link='/tmp/popt-md2'), ports)[1], [])
        self.assertEqual(collect(form(transport='pty', pty_link=''), {3: emu(transport='pty')})[1], [])

    def test_serial_device(self):
        ports = {2: {'parm_PortTyp': 'KISSSER', 'parm_PortName': 'TNC', 'parm_PortParm': ('/dev/ttyUSB0', 9600)},
                 3: emu(transport='serial', ser_dev='/dev/ttyS1')}
        for dev, label in (('/dev/ttyUSB0', '2: TNC'), ('/dev/ttyS1', '3: Emu')):
            errors = collect(form(transport='serial', ser_dev=dev, ser_baud='9600'), ports)[1]
            self.assertEqual(errors, [('ser_dev', 't2e_err_clash', (label,))])
        self.assertEqual(collect(form(transport='serial', ser_dev='/dev/ttyS2', ser_baud='9600'), ports)[1], [])

    def test_no_saved_config(self):
        self.assertEqual(m.clash_errors({'transport': 'tcp', 'tcp_port': 10093}, {}), [])


if __name__ == '__main__':
    unittest.main()
