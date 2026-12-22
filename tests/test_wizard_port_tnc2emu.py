"""
Port wizard, kind TNC2 emulator (R43 E6): steps, the checks of the core of DEV-TNC (dry run), preview, radio
rule and apply with a store like POPT_CFG. Example values: RFC 5737, ports from 10093, calls MD<n>xxx.
"""
import unittest

from core.wizard import port_wizard as pw
from core.wizard.model import WizardRun

RADIO = {'parm_PortNr': 0, 'parm_PortName': 'Funk', 'parm_PortTyp': 'KISSTCP',
         'parm_PortParm': ('127.0.0.1', 10096), 'parm_StationCalls': ['MD1ABC']}
TELNET = {'parm_PortNr': 1, 'parm_PortName': 'Tel', 'parm_PortTyp': 'TELNET', 'parm_PortParm': ('127.0.0.1', 10094)}
STATIONS = {'MD1ABC': 'NODE'}


class _Store:
    """ the methods of POPT_CFG the wizard and the core use """

    def __init__(self, ports=None, stations=None):
        self.ports = {k: dict(v) for k, v in (ports or {}).items()}
        self.stats = {c: {'stat_parm_Call': c, 'stat_parm_cli': t} for c, t in (stations or {}).items()}
        self.saves = 0

    def get_port_CFGs(self):
        return dict(self.ports)

    def get_port_CFG_fm_id(self, port_id):
        return dict(self.ports.get(port_id) or {})

    def set_port_CFG_fm_id(self, port_id, cfg):
        self.ports[port_id] = dict(cfg)
        return True

    def get_stat_CFGs(self):
        return dict(self.stats)

    def set_stat_CFG_fm_conf(self, cfg):
        self.stats[cfg['stat_parm_Call']] = dict(cfg)

    def save_PORT_CFG_to_file(self):
        self.saves += 1


class _Port:
    device_is_running = True


class _PM:
    def __init__(self):
        self.started = []

    def reinit_port(self, port_id):
        self.started.append(port_id)

    def get_port_by_id(self, port_id):
        return _Port() if port_id in self.started else None


def _run(state, ports=None, stations=None):
    ports = {0: RADIO, 1: TELNET} if ports is None else ports
    return WizardRun(pw.build(ports, STATIONS if stations is None else stations, lambda: ['/dev/ttyUSB0']),
                     state=dict(state, kind='tnc2emu'))


def _walk(state, **kw):
    run = _run(state, **kw)
    for _ in range(10):
        if run.is_preview():
            return run
        if not run.next():
            return run
    raise AssertionError('no preview')


def _ctx(store, pm=None):
    return dict(cfg=store, port_manager=pm, backup=None, new_port_cfg=lambda: {'parm_TXD': 400},
                poll_timeout=0.1)


class TestSteps(unittest.TestCase):

    def test_steps(self):
        run = _run({})
        ids = [s.id for s in run.visible_steps()]
        self.assertEqual(ids[:3], ['kind', 'emu_side', 'emu_link'])
        self.assertNotIn('stations', ids)
        self.assertNotIn('link', ids)
        self.assertEqual(ids[-3:], ['name', '_preview', '_done'])

    def test_kind_tile_and_icon(self):
        from gui.wizard.icons import NAMES
        kind = pw.build({}, {}).steps[0].fields[0]
        emu = [c for c in kind.choices if c.value == 'tnc2emu']
        self.assertEqual(len(emu), 1)
        self.assertIn(emu[0].icon, NAMES)

    def test_radio_choices_leave_out_telnet(self):
        self.assertEqual([c.value for c in pw.emu_radio_choices({0: RADIO, 1: TELNET})], ['0'])

    def test_intern_default_fits_without_input(self):
        run = _walk({})
        self.assertTrue(run.is_preview(), run.errors)
        changes = {c.text_key: c.new for c in run.plan()}
        self.assertEqual(changes['wz_ch_emu_calls'], 'TNC2')
        self.assertIn('wz_ch_emu_intern', changes)
        self.assertEqual(run.sends_fields(), [])          # internal: nothing on air, no tick
        self.assertIn('wz_note_emu_intern', [n.text_key for n in run.notes()])

    def test_tcp_port_default_is_free(self):
        run = _run({})
        while run.current_step().id != 'emu_link':
            self.assertTrue(run.next(), run.errors)
        self.assertNotEqual(run.get('emu_tcp_port'), '10094')      # the Telnet port has it
        self.assertGreaterEqual(int(run.get('emu_tcp_port')), 10093)


class TestChecks(unittest.TestCase):
    """ the core's own rules reach the fields of the wizard """

    def _errors(self, state, **kw):
        run = _walk(state, **kw)
        self.assertFalse(run.is_preview())
        return run.current_step().id, run.errors

    def test_tcp_clash_with_telnet(self):
        step, errors = self._errors({'emu_tcp_port': '10094'})
        self.assertEqual(step, 'emu_link')
        self.assertIn('emu_tcp_port', errors)

    def test_radio_needs_a_call(self):
        step, errors = self._errors({'emu_side': 'radio'})
        self.assertEqual(step, 'emu_link')
        self.assertIn('emu_calls', errors)

    def test_call_of_a_node_station_refused(self):
        step, errors = self._errors({'emu_side': 'radio', 'emu_calls': 'MD1ABC'})
        self.assertIn('emu_calls', errors)

    def test_bad_call(self):
        step, errors = self._errors({'emu_calls': 'MD2ABC, X!'})
        self.assertIn('emu_calls', errors)

    def test_no_radio_port(self):
        step, errors = self._errors({'emu_side': 'radio', 'emu_calls': 'MD2ABC'}, ports={1: TELNET})
        self.assertEqual(step, 'emu_link')
        self.assertIn('emu_side', errors)

    def test_serial_needs_device(self):
        step, errors = self._errors({'emu_transport': 'serial', 'emu_ser_dev': ''})
        self.assertIn('emu_ser_dev', errors)


class TestRadioRule(unittest.TestCase):

    def test_radio_side_has_the_tick_off(self):
        run = _walk({'emu_side': 'radio', 'emu_calls': 'MD2ABC'})
        self.assertTrue(run.is_preview(), run.errors)
        self.assertEqual([f.key for f in run.sends_fields()], ['emu_start'])
        self.assertFalse(run.get('emu_start'))
        self.assertIn('wz_note_emu_radio', [n.text_key for n in run.notes()])

    def test_apply_radio_without_tick_does_not_start(self):
        store, pm = _Store({0: RADIO, 1: TELNET}, STATIONS), _PM()
        run = _walk({'emu_side': 'radio', 'emu_calls': 'MD2ABC', 'emu_tcp_port': '10095'})
        res = pw.apply(run.state, _ctx(store, pm))
        self.assertTrue(all(r.ok for r in res), [(r.text_key, r.args) for r in res])
        self.assertEqual(pm.started, [])
        self.assertIn('wz_res_port_next_start', [r.text_key for r in res])
        emu = store.ports[2]
        self.assertEqual(emu['parm_PortTyp'], 'TNC2-EMU')
        self.assertEqual(emu['parm_tnc2emu']['tcp_port'], 10095)
        self.assertEqual(emu['parm_tnc2emu']['radio_port'], 0)
        self.assertIn('MD2ABC', store.ports[0]['parm_StationCalls'])     # the call is on the radio port
        self.assertEqual(store.stats['MD2ABC']['stat_parm_cli'], 'TNC')
        self.assertEqual(store.saves, 1)

    def test_apply_radio_with_tick_starts_only_the_emulator(self):
        store, pm = _Store({0: RADIO}, STATIONS), _PM()
        run = _walk({'emu_side': 'radio', 'emu_calls': 'MD2ABC'})
        run.set_sends('emu_start', True)
        res = pw.apply(run.state, _ctx(store, pm))
        self.assertEqual(pm.started, [1])
        self.assertEqual(res[-1].text_key, 'wz_res_port_starting')


class TestApplyIntern(unittest.TestCase):

    def test_intern_pair_and_start_at_once(self):
        store, pm = _Store({0: RADIO}, STATIONS), _PM()
        run = _walk({'port_name': 'Altes Terminal'})
        res = pw.apply(run.state, _ctx(store, pm))
        keys = [r.text_key for r in res]
        self.assertIn('wz_res_emu_intern', keys)
        self.assertIn('wz_res_emu_stations', keys)
        self.assertEqual(store.ports[1]['parm_PortName'], 'Altes Terminal')
        a, b = [r for r in res if r.text_key == 'wz_res_emu_intern'][0].args
        self.assertEqual(store.ports[a]['parm_PortTyp'], 'INTERN')
        self.assertEqual(store.ports[1]['parm_tnc2emu']['radio_port'], b)
        self.assertEqual(pm.started, [a, b, 1])          # the pair first
        self.assertEqual(store.stats['TNC2']['stat_parm_cli'], 'TNC')

    def test_clash_found_at_apply_saves_nothing(self):
        """ a port added while the wizard was open: the core checks again at apply """
        run = _walk({'emu_tcp_port': '10097'})
        late = dict(TELNET, parm_PortParm=('127.0.0.1', 10097))
        store = _Store({0: RADIO, 1: late}, STATIONS)
        res = pw.apply(run.state, _ctx(store, _PM()))
        self.assertEqual([r.ok for r in res], [False])
        self.assertEqual(res[0].text_key, 'wz_res_emu_fail')
        self.assertEqual(sorted(store.ports), [0, 1])
        self.assertEqual(store.saves, 0)

    def test_other_kinds_unchanged(self):
        """ counter check: the stations step still belongs to the other kinds """
        run = WizardRun(pw.build({}, STATIONS), state={'kind': 'axip'})
        self.assertIn('stations', [s.id for s in run.visible_steps()])


if __name__ == '__main__':
    unittest.main()
