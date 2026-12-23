"""R43 E5/E6 (DEV-TNC): setting up a TNC2-EMU port without the GUI, the core for the console (--add-port
TNC2EMU, DEV-Plan-Headless) and the port wizard (DEV-Plan-Wizard). Same checks as the port settings; with
errors or dry_run nothing is stored. The GUI model takes the moved helpers from the core (same objects).
"""
import unittest

from ax25.ax25_ports.tnc_emu import setup
from ax25.ax25_ports.tnc_emu.setup import add_tnc2emu_port, error_texts, free_tcp_port, radio_ports
from cfg.constant import CLI_TYP_TNC
from gui.settings.port_settings import tnc2emu_model as m


def new_port_cfg():
    return {'parm_PortNr': -1, 'parm_PortTyp': '', 'parm_PortName': '', 'parm_StationCalls': []}


def new_station_cfg():
    return {'stat_parm_Call': '', 'stat_parm_Name': '', 'stat_parm_cli': 'USER'}


class Store:
    """ the five methods of POPT_CFG the core uses """
    def __init__(self, ports=None, stations=None):
        self.ports = {k: dict(v) for k, v in (ports or {}).items()}
        self.stations = {k: dict(v) for k, v in (stations or {}).items()}

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id, {}))

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def get_stat_CFGs(self):
        return dict(self.stations)

    def set_stat_CFG_fm_conf(self, conf):
        self.stations[conf['stat_parm_Call']] = dict(conf)


RADIO = {'parm_PortTyp': 'KISSTCP', 'parm_PortName': 'Radio', 'parm_PortParm': ('127.0.0.1', 8001),
         'parm_StationCalls': ['MD1NOD']}
TELNET = {'parm_PortTyp': 'TELNET', 'parm_PortName': 'Tn', 'parm_PortParm': ('0.0.0.0', 10093)}
NODE = {'MD1NOD': {'stat_parm_Call': 'MD1NOD', 'stat_parm_cli': 'NODE'}}


def add(store, *args, **kw):
    kw.setdefault('new_port_cfg', new_port_cfg)
    kw.setdefault('new_station_cfg', new_station_cfg)
    return add_tnc2emu_port(store, *args, **kw)


class TestAdd(unittest.TestCase):
    def test_tcp_with_call(self):
        store = Store({0: RADIO}, NODE)
        res = add(store, 0, 'tcp', '10095', ['md2abc'], name='Emu')
        self.assertEqual((res.port_id, res.errors, res.stations, res.intern_ids), (1, [], ['MD2ABC'], None))
        port = store.ports[1]
        self.assertEqual((port['parm_PortTyp'], port['parm_PortName'], port['parm_kiss_is_on']), ('TNC2-EMU', 'Emu', False))
        emu = port['parm_tnc2emu']
        self.assertEqual((emu['transport'], emu['tcp_bind'], emu['tcp_port'], emu['radio_port'], emu['mycalls']),
                         ('tcp', '127.0.0.1', 10095, 0, ['MD2ABC']))
        self.assertEqual(store.stations['MD2ABC']['stat_parm_cli'], CLI_TYP_TNC)
        self.assertEqual(store.ports[0]['parm_StationCalls'], ['MD1NOD', 'MD2ABC'])

    def test_free_tcp_port_and_note(self):
        store = Store({0: RADIO, 2: TELNET}, NODE)
        self.assertEqual(free_tcp_port(store.get_port_CFGs()), 10094)
        res = add(store, 0, 'tcp', '', ['MD2ABC'])
        self.assertEqual(res.errors, [])
        self.assertIn(('tcp_port', 't2e_note_tcp_port', (10094,)), res.notes)
        self.assertEqual(store.ports[res.port_id]['parm_tnc2emu']['tcp_port'], 10094)

    def test_dry_run_stores_nothing(self):
        store = Store({0: RADIO}, NODE)
        res = add(store, 0, 'tcp', '10095', ['MD2ABC'], dry_run=True)
        self.assertEqual((res.port_id, res.errors, res.stations), (None, [], ['MD2ABC']))
        self.assertEqual(res.cfg['parm_tnc2emu']['tcp_port'], 10095)
        self.assertEqual((sorted(store.ports), sorted(store.stations)), ([0], ['MD1NOD']))

    def test_clash_refused(self):
        store = Store({0: RADIO, 2: TELNET}, NODE)
        res = add(store, 0, 'tcp', '10093', ['MD2ABC'])
        self.assertEqual(res.errors, [('tcp_port', 't2e_err_clash', ('2: Tn',))])
        self.assertEqual((res.port_id, sorted(store.ports)), (None, [0, 2]))

    def test_intern_pair(self):
        store = Store({0: RADIO}, NODE)
        res = add(store, 'intern', 'tcp', '10095')
        self.assertEqual(res.errors, [])
        self.assertIn(('radio_port', 't2e_note_intern', ()), res.notes)
        a, b = res.intern_ids
        self.assertNotIn(res.port_id, (a, b))
        self.assertEqual(len({res.port_id, a, b, 0}), 4)
        self.assertEqual(store.ports[res.port_id]['parm_tnc2emu']['radio_port'], b)
        self.assertEqual(store.ports[b]['parm_StationCalls'], ['TNC2'])
        self.assertEqual((store.ports[a]['parm_PortTyp'], store.ports[a]['parm_intern_peer']), ('INTERN', b))

    def test_call_of_other_station_refused(self):
        res = add(Store({0: RADIO}, NODE), 0, 'tcp', '10095', ['MD1NOD'])
        self.assertEqual(res.errors, [('mycalls', 't2e_err_call_used', ('MD1NOD', 'NODE'))])

    def test_bad_radio_port(self):
        for radio in (7, 'x', 1):
            store = Store({0: RADIO, 1: {'parm_PortTyp': 'TELNET'}}, NODE)
            res = add(store, radio, 'tcp', '10095', ['MD2ABC'], port_id=5)
            self.assertIn(('radio_port', 't2e_err_radio', ()), res.errors, radio)
            self.assertNotIn(5, store.ports)

    def test_serial_and_pty(self):
        store = Store({0: RADIO, 3: {'parm_PortTyp': 'KISSSER', 'parm_PortParm': ('/dev/ttyS1', 9600)}}, NODE)
        res = add(store, 0, 'serial', '/dev/ttyUSB0:19200', ['MD2ABC'], dry_run=True)
        self.assertEqual((res.errors, res.cfg['parm_tnc2emu']['ser_dev'], res.cfg['parm_tnc2emu']['ser_baud']),
                         ([], '/dev/ttyUSB0', 19200))
        self.assertIn(('ser_baud', 't2e_err_baud', ()), add(store, 0, 'serial', '/dev/ttyUSB0:1234', ['MD2ABC']).errors)
        self.assertEqual(add(store, 0, 'serial', '/dev/ttyS1', ['MD2ABC']).errors[0][1], 't2e_err_clash')
        if setup.pty_available():
            self.assertIn(('pty_link', 't2e_err_pty_link', ()), add(store, 0, 'pty', 'rel/link', ['MD2ABC']).errors)
            self.assertIn(('pty_link', 't2e_note_pty_nolink', ()), add(store, 0, 'pty', '', ['MD2ABC'], dry_run=True).notes)
        self.assertEqual(add(store, 0, 'udp', '1', ['MD2ABC']).errors[0][:2], ('transport', 't2e_err_transport'))

    def test_serial_format_and_rtscts(self):
        # R43 G3: format and RTS/CTS reach the port config; a bad format is an error, nothing stored
        store = Store({0: RADIO}, NODE)
        res = add(store, 0, 'serial', '/dev/ttyUSB0:9600', ['MD2ABC'], ser_format='7e2', ser_rtscts=True)
        emu = store.ports[res.port_id]['parm_tnc2emu']
        self.assertEqual((res.errors, emu['ser_format'], emu['ser_rtscts']), ([], '7E2', True))
        res = add(store, 0, 'serial', '/dev/ttyUSB1', ['MD2ABC'])
        emu = store.ports[res.port_id]['parm_tnc2emu']
        self.assertEqual((emu['ser_format'], emu['ser_rtscts']), ('8N1', False))
        before = sorted(store.ports)
        res = add(store, 0, 'serial', '/dev/ttyUSB2', ['MD2ABC'], ser_format='9X3')
        self.assertIn(('ser_format', 't2e_err_ser_format', ()), res.errors)
        self.assertEqual((res.port_id, sorted(store.ports)), (None, before))

    def test_texts_and_helpers(self):
        texts = error_texts([('tcp_port', 't2e_err_clash', ('2: Tn',)), ('tcp_port', 't2e_note_tcp_port', (10094,))])
        self.assertEqual(texts, ['tcp_port: already used by port 2: Tn', 'tcp_port: no TCP port given: PoPT takes 10094 (free)'])
        self.assertTrue(error_texts([('x', 't2e_note_intern', ())], lang=0)[0].startswith('x: intern: ohne Funk'))
        store = Store({0: RADIO, 1: TELNET, 2: {'parm_PortTyp': 'MESHCORE'}})
        self.assertEqual(radio_ports(store), [(0, '0: Radio')])

    def test_gui_model_uses_the_core(self):
        for name in ('apply_mycalls', 'create_intern_pair', 'clash_errors', 'pty_link_problem', 'plan_mycalls'):
            self.assertIs(getattr(m, name), getattr(setup, name), name)
        self.assertEqual((m.INTERN_RADIO, m.INTERN_BAUD), (setup.INTERN_RADIO, setup.INTERN_BAUD))


if __name__ == '__main__':
    unittest.main()
