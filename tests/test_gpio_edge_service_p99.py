"""
P99 B step 2 (DEV-Direwolf): channel busy from a GPIO input per port, poptGPIO/edge_service.py, and the pins
Dire Wolf drives (core_setup.dw_gpio_pins, direwolf_gen.parse_conf 'DCD GPIO'). Fake inputs, no hardware.
"""
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from core.ext_process import core_setup
from core.ext_process.direwolf_gen import parse_conf
from poptGPIO import edge_service as es

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class FakeInputs:
    def __init__(self, refuse=()):
        self.added, self.started, self.stopped = [], False, False
        self.refuse = set(refuse)
        self.busy = {}
        self.removed = []
        self.last_error = None

    def add(self, pin, active_low, debounce_ms, hold_ms):
        self.added.append((pin, active_low, debounce_ms, hold_ms))
        if pin in self.refuse:
            self.last_error = 'EBUSY'
            return None
        return 'gpio'

    def remove(self, pin, timeout=1.0):
        self.removed.append(pin)
        return True

    def start(self):
        self.started = True

    def stop(self, timeout=2.0):
        self.stopped = True
        return True

    def busy_s(self, pin):
        return self.busy.get(pin)


def gpio_port(pin, **kw):
    cfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=pin)
    cfg.update(kw)
    return cfg


class Cfg(unittest.TestCase):
    def test_source_and_defaults(self):
        self.assertEqual(es.dcd_source({}), 'dw_lines')                 # old configs: as today
        self.assertEqual(es.dcd_source({'parm_dcd_source': 'x'}), 'dw_lines')
        self.assertEqual(es.dcd_gpio_cfg(gpio_port(26)), dict(pin=26, active_low=True, debounce_ms=20, hold_ms=100))
        for cfg in ({}, {'parm_dcd_source': 'dw_lines', 'parm_dcd_gpio_pin': 26}, gpio_port(-1), gpio_port(True),
                    gpio_port('x26'), gpio_port(512)):
            self.assertIsNone(es.dcd_gpio_cfg(cfg), cfg)

    def test_conflicts(self):
        wanted = {1: 26, 2: 26, 3: 21}
        self.assertEqual(es.pin_conflicts(2, 1, wanted), ['bus'])
        self.assertEqual(es.pin_conflicts(26, 1, wanted, dw_pins={26}, popt_pins=[26]),
                         ['dire_wolf', 'popt_gpio', 'port 2'])
        self.assertEqual(es.pin_conflicts(21, 3, wanted), [])

    def test_popt_gpio_pins(self):
        self.assertEqual(es.popt_gpio_pins({'pin_1': {'pin': 20}, 'pin_2': {'pin': None}, 'other': {'pin': 5},
                                            'pin_3': 'x'}), [20])


class Service(unittest.TestCase):
    def tearDown(self):
        es.stop_edge_inputs()

    def test_no_gpio_port_opens_nothing(self):
        made = []
        self.assertIsNone(es.start_edge_inputs({1: {}, 2: {'parm_dcd_source': 'dw_lines'}},
                                               make_inputs=lambda: made.append(1)))
        self.assertEqual(made, [])
        self.assertIsNone(es.edge_busy_s(1))

    def test_start_refuse_and_answer(self):
        fake = FakeInputs(refuse={20})
        cfgs = {1: gpio_port(26, parm_dcd_gpio_active_low=False, parm_dcd_gpio_hold_ms=0), 2: gpio_port(17),
                3: gpio_port(2), 4: gpio_port(20), 5: {}}
        with self.assertLogs('PoPT', 'WARNING') as cm:
            svc = es.start_edge_inputs(cfgs, dw_pins={17}, make_inputs=lambda: fake)
        text = '\n'.join(cm.output)
        self.assertIn('port 2: GPIO 17 not used (dire_wolf)', text)
        self.assertIn('port 3: GPIO 2 not used (bus)', text)
        self.assertEqual([a[0] for a in fake.added], [26, 20])           # never asked for 17 or 2
        self.assertEqual(fake.added[0], (26, False, 20, 0))
        self.assertEqual(svc.ports(), {1: 26})
        self.assertTrue(fake.started)
        fake.busy[26] = 3.5
        self.assertEqual(es.edge_busy_s(1), 3.5)
        self.assertIsNone(es.edge_busy_s(4))
        fake.busy[26] = es.BUSY_MAX_S + 1                                  # stuck line: not trusted
        self.assertIsNone(es.edge_busy_s(1))
        es.stop_edge_inputs()
        self.assertTrue(fake.stopped)
        self.assertIsNone(es.get_edge_inputs())

    def test_two_ports_one_pin_both_refused(self):
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertIsNone(es.start_edge_inputs({1: gpio_port(26), 2: gpio_port(26)},
                                                   make_inputs=FakeInputs))

    def test_never_raises(self):
        def boom():
            raise OSError(19, 'no device')
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs({1: gpio_port(26)}, make_inputs=boom))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs(object()))


class AutomationGpio(unittest.TestCase):
    """ KOORDINATION>DIREWOLF-21 MUSS: the DCD input never fights the automation GPIO (poptGPIO, rules) """
    def setUp(self):
        self.sec = SecFake()
        p = mock.patch('core.security.get_security', lambda: self.sec)
        p.start()
        self.addCleanup(p.stop)

    def tearDown(self):
        es.stop_edge_inputs()

    def test_one_way_to_write_a_pin(self):
        for value in (26, '26', ' 26 ', 'GPIO26', 'gpio 26', 'BCM26', 'bcm_26', 'pin_26', 26.0):
            self.assertEqual(es.norm_pin(value), 26, repr(value))
        for value in (-1, '', None, True, 512, '512', 'GPIO-26', '26a', 26.5, [26], 'gpiochip0'):
            self.assertIsNone(es.norm_pin(value), repr(value))
        self.assertEqual(es.dcd_gpio_cfg(gpio_port('GPIO26'))['pin'], 26)

    def test_automation_pins_from_gpio_cfg_and_rules(self):
        gpio_cfg = {'pin_20': {'pin': '20'}, 'pin_21': {'pin': 21}, 'pin_x': {'pin': None}}
        rules = {'rules': [
            {'trigger': {'type': 'gpio_edge', 'pin': 23}, 'condition': {'type': 'gpio_level', 'pin': 'GPIO24'},
             'actions': [{'type': 'gpio_set', 'pin': 25}, {'type': 'beacon', 'pin': 5}]},
            {'trigger': {'type': 'time'}}, 'junk']}
        self.assertEqual(es.popt_gpio_pins(gpio_cfg, rules), [20, 21, 23, 24, 25])
        self.assertEqual(es.popt_gpio_pins(None, {'rules': 'x'}), [])

    def test_setup_both_ways(self):
        """ the same rule for the port settings (GUI / remote) and the automation pin setup """
        ports = {1: gpio_port(26), 2: gpio_port('GPIO21'), 3: {'parm_dcd_source': 'off', 'parm_dcd_gpio_pin': 20}}
        gpio_cfg = {'pin_20': {'pin': 20}}
        self.assertEqual(es.dcd_pin_problems(4, 'BCM20', ports, gpio_cfg), ['popt_gpio: GPIO tool pin 20 out'])
        self.assertEqual(es.dcd_pin_problems(4, '26', ports, gpio_cfg), ['port 1'])
        self.assertEqual(es.dcd_pin_problems(1, 26, ports, gpio_cfg), [])                  # its own pin
        self.assertEqual(es.dcd_pin_problems(4, 17, ports, gpio_cfg, dw_pins=['17']), ['dire_wolf'])
        self.assertEqual(es.dcd_pin_problems(4, -1, ports), ['pin'])
        self.assertEqual(es.dcd_users('gpio21', ports), ['port 2'])
        self.assertEqual(es.dcd_users(20, ports), [])                                       # port 3 is off

    def test_same_line_other_spelling_with_chips(self):
        """ chip + offset: name, device path and label of the same chip are one line (Pi 4: gpiochip4 -> 0) """
        chips = [dict(path='/dev/gpiochip0', real='/dev/gpiochip0', name='gpiochip0', label='pinctrl-bcm2711',
                      soc=True),
                 dict(path='/dev/gpiochip1', real='/dev/gpiochip1', name='gpiochip1', label='raspberrypi-exp-gpio',
                      soc=False)]
        same = (26, 'GPIO26', 'gpiochip0/26', 'gpiochip0 26', '/dev/gpiochip0:26', 'pinctrl-bcm2711/26',
                ('gpiochip0', 26), ('/dev/gpiochip0', '26'))
        for value in same:
            self.assertEqual(es.line_key(value, chips), (es.SOC, 26), repr(value))
        other = ('gpiochip1/26', 'raspberrypi-exp-gpio:26', '/dev/gpiochip1 26')
        for value in other:
            self.assertEqual(es.line_key(value, chips), ('/dev/gpiochip1', 26), repr(value))
        for value in ('gpiochip0/', '/26', 'gpiochip0/600', 'gpio 2 6'):
            self.assertIsNone(es.line_key(value, chips), repr(value))
        self.assertEqual(es.line_key('gpiochip7/3', chips), ('gpiochip7', 3))          # unknown chip: its name
        wanted = {1: 26}
        self.assertEqual(es.pin_conflicts(26, 2, wanted, dw_pins=['/dev/gpiochip0:26'], chips=chips),
                         ['dire_wolf', 'port 1'])
        self.assertEqual(es.pin_conflicts(26, 2, {}, dw_pins=['gpiochip1/26'], chips=chips), [])   # other chip
        with mock.patch.object(es, 'list_chips', lambda: chips):
            self.assertEqual(es.dcd_pin_problems(4, 'pinctrl-bcm2711/20', {}, {'pin_20': {'pin': 20}}),
                             ['popt_gpio: GPIO tool pin 20 out'])
            self.assertEqual(es.dcd_pin_problems(4, 'gpiochip1/20', {}), ['chip'])     # the inputs: SoC only
            self.assertEqual(es.dcd_users('gpiochip0/21', {2: gpio_port('pinctrl-bcm2711:21')}), ['port 2'])
            self.assertIsNone(es.dcd_gpio_cfg(gpio_port('gpiochip1/21')))

    def test_functions_named(self):
        gpio_cfg = {'pin_20': {'pin': 20, 'pin_dir_in': True, 'task_name': 'dx_alarm'}}
        rules = {'rules': [{'id': 'r1', 'name': 'Door', 'trigger': {'type': 'gpio_edge', 'pin': 20}},
                           {'id': 'r2', 'actions': [{'type': 'gpio_set', 'pin': 'GPIO20'},
                                                    {'type': 'gpio_pulse', 'pin': 20}]}]}
        self.assertEqual(es.automation_owners(gpio_cfg, rules),
                         {(es.SOC, 20): ['GPIO tool pin 20 in (dx_alarm)', "rule 'Door'", "rule 'r2'"]})
        self.assertEqual(es.dcd_pin_problems(4, 20, {}, gpio_cfg, rules),
                         ["popt_gpio: GPIO tool pin 20 in (dx_alarm), rule 'Door', rule 'r2'"])

    def test_dire_wolf_ptt_gpiod_chip(self):
        """ point 4: PTT/DCD of Dire Wolf stay checked, GPIOD with its chip """
        info = parse_conf('PTT GPIOD gpiochip0 -12\nCHANNEL 1\nDCD GPIOD gpiochip1 13\n')
        self.assertEqual(info.gpiod_chips, {1: 'gpiochip0', 3: 'gpiochip1'})
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, 'direwolf.conf')
            with open(conf, 'w', encoding='utf-8') as f:
                f.write('PTT GPIOD gpiochip0 -12\nPTT GPIO 16\n')
            pins = core_setup.dw_gpio_pins([dict(name='dw1', conf=conf)])
        self.assertEqual(pins, {'gpiochip0/12', 16})
        with mock.patch.object(es, 'list_chips', lambda: [dict(path='/dev/gpiochip0', real='/dev/gpiochip0',
                                                               name='gpiochip0', label='pinctrl-x', soc=True)]):
            self.assertEqual(es.dcd_pin_problems(1, 12, {}, dw_pins=pins), ['dire_wolf'])
            self.assertEqual(es.dcd_pin_problems(1, 'GPIO16', {}, dw_pins=pins), ['dire_wolf'])

    def test_list_chips_fake_kernel(self):
        """ read only: chip info of every device, aliases once (Pi 4: gpiochip4 -> gpiochip0) """
        from poptGPIO import gpio_ioctl as gi
        import struct
        with tempfile.TemporaryDirectory() as tmp:
            for name in ('gpiochip0', 'gpiochip1'):
                open(os.path.join(tmp, name), 'w').close()
            os.symlink(os.path.join(tmp, 'gpiochip0'), os.path.join(tmp, 'gpiochip4'))
            labels = {os.path.join(tmp, 'gpiochip0'): 'pinctrl-bcm2711', os.path.join(tmp, 'gpiochip1'): 'exp'}
            fds, reqs = {}, []

            def opener(path):
                fds[len(fds) + 10] = os.path.realpath(path)
                return len(fds) + 9

            def ioctl(fd, req, buf, mutate):
                reqs.append(req)
                if req == gi.GPIO_GET_CHIPINFO_IOCTL:
                    real = fds[fd]
                    struct.pack_into('32s32sI', buf, 0, os.path.basename(real).encode(), labels[real].encode(), 54)
            chips = es.list_chips(os.path.join(tmp, 'gpiochip*'), opener, ioctl, lambda fd: None)
            self.assertEqual([(os.path.basename(c['real']), c['label'], c['soc']) for c in chips],
                             [('gpiochip0', 'pinctrl-bcm2711', True), ('gpiochip1', 'exp', False)])
            self.assertEqual(set(reqs), {gi.GPIO_GET_CHIPINFO_IOCTL, gi.GPIO_V2_GET_LINEINFO_IOCTL})  # no request
            self.assertEqual(es.line_key(os.path.join(tmp, 'gpiochip4') + ':7', chips), (es.SOC, 7))

    def test_conflict_falls_back_to_dw_lines(self):
        ports = {1: gpio_port(26, parm_PortNr=1), 2: gpio_port('GPIO20', parm_PortNr=2),
                 3: gpio_port(21, parm_PortNr=3)}
        fake = FakeInputs(refuse={21})
        with self.assertLogs('PoPT', 'WARNING') as cm:
            svc = es.start_edge_inputs(ports, popt_pins=es.automation_owners({'pin_20': {'pin': 20}}),
                                       make_inputs=lambda: fake)
        self.assertIn('port 2: GPIO 20 not used (popt_gpio: GPIO tool pin 20 out), DCD from the Dire Wolf lines',
                      '\n'.join(cm.output))
        self.assertEqual([a[0] for a in fake.added], [26, 21])          # 20 never asked for: the automation's
        self.assertEqual(svc.ports(), {1: 26})
        self.assertEqual(es.dcd_fallbacks(), {2: {'pin': 20, 'why': ['popt_gpio: GPIO tool pin 20 out']},
                                              3: {'pin': 21, 'why': ['busy']}})          # EBUSY at the kernel
        self.assertEqual([es.dcd_source(ports[p]) for p in (1, 2, 3)], ['gpio', 'dw_lines', 'dw_lines'])
        self.assertEqual(es.configured_dcd_source(ports[2]), 'gpio')                     # the setting stays
        hints = self.sec.checks[es.CHECK_NAME]()
        self.assertEqual([(h['obj'], h['severity'], h['args']['why']) for h in hints],
                         [('port 2', 'warn', 'popt_gpio: GPIO tool pin 20 out'), ('port 3', 'warn', 'busy')])
        es.stop_edge_inputs()
        self.assertEqual(es.dcd_fallbacks(), {})
        self.assertEqual(es.dcd_source(ports[2]), 'gpio')

    def test_automation_takes_a_pin_at_run_time(self):
        ports = {1: gpio_port(26, parm_PortNr=1), 2: gpio_port(21, parm_PortNr=2)}
        fake = FakeInputs()
        es.start_edge_inputs(ports, make_inputs=lambda: fake)
        self.assertEqual(es.yield_pins([20]), [])
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(es.yield_pins(['GPIO26']), [1])
        self.assertEqual(fake.removed, [26])
        self.assertEqual(es.dcd_source(ports[1]), 'dw_lines')
        self.assertIsNone(es.edge_busy_s(1))
        self.assertEqual(es.get_edge_inputs().ports(), {2: 21})
        es.stop_edge_inputs()
        self.assertEqual(es.yield_pins([21]), [])                        # no service: nothing, no error

    def test_yield_never_raises(self):
        class Broken(FakeInputs):
            def remove(self, pin, timeout=1.0):
                raise OSError(9, 'bad fd')
        es.start_edge_inputs({1: gpio_port(26, parm_PortNr=1)}, make_inputs=Broken)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(es.yield_pins([26]), [1])
        self.assertEqual(es.dcd_source(gpio_port(26, parm_PortNr=1)), 'dw_lines')

    def test_texts(self):
        from cfg.string_tab import STR_TABLE
        from poptGPIO.pin_check import warning_text
        from poptGPIO.pin_check import refused
        for key in ('sec_hint_gpio_dcd', 'gpio_pinwarn_dcd', 'gpio_pinwarn_dcd_refused'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        self.assertIn('{port}', STR_TABLE['gpio_pinwarn_dcd'][1])
        get = lambda key: STR_TABLE[key][1]                 # noqa: E731
        text = warning_text(21, [('dcd', 'port 2')], get)
        self.assertIn('DCD input of port 2', text)
        self.assertIn(get('gpio_pinwarn_dcd_refused'), text)
        self.assertNotIn(get('gpio_pinwarn_ask'), text)                  # no 'take it anyway?'
        self.assertTrue(refused([('bus', 'x'), ('dcd', 'port 2')]))
        self.assertFalse(refused([('bus', 'x')]))


class FrozenAnswers(unittest.TestCase):
    """ KOORDINATION (DCD field of GUI-2): answers of the real client come frozen (core/ui_port/plain.freeze:
        MappingProxyType, tuple). Taken as they are, the same result as plain dicts; a wrong type is refused """
    PORTS = {1: {'parm_PortNr': 1, 'parm_dcd_source': 'gpio', 'parm_dcd_gpio_pin': 26},
             2: {'parm_PortNr': 2, 'parm_dcd_source': 'off', 'parm_dcd_gpio_pin': 21}}
    GPIO = {'pin_20': {'pin': 20, 'pin_dir_in': False, 'task_name': 'conn_alarm'}}
    RULES = {'rules': [{'id': 'r1', 'name': 'Door', 'trigger': {'type': 'gpio_edge', 'pin': 23},
                        'actions': [{'type': 'gpio_set', 'pin': 24}]}]}

    def frozen(self):
        from core.ui_port.plain import freeze, plain
        return tuple(freeze(plain(x)) for x in ({str(k): v for k, v in self.PORTS.items()}, self.GPIO, self.RULES))

    def test_same_answers_frozen_and_plain(self):
        from types import MappingProxyType
        ports, gpio, rules = self.frozen()
        self.assertIsInstance(rules['rules'], tuple)
        self.assertIsInstance(ports['1'], MappingProxyType)
        plain_ports = {str(k): v for k, v in self.PORTS.items()}
        self.assertEqual(es.automation_owners(gpio, rules), es.automation_owners(self.GPIO, self.RULES))
        self.assertEqual(sorted(es.automation_owners(gpio, rules)), [(es.SOC, 20), (es.SOC, 23), (es.SOC, 24)])
        self.assertEqual(es.dcd_pins(ports), {'1': 26})
        self.assertEqual(es.dcd_users(26, ports), ['port 1'])
        for pin, want in ((20, ['popt_gpio: GPIO tool pin 20 out (conn_alarm)']), (23, ["popt_gpio: rule 'Door'"]),
                          (24, ["popt_gpio: rule 'Door'"]), (26, ['port 1']), (21, [])):
            self.assertEqual(es.dcd_pin_problems('3', pin, ports, gpio, rules), want, pin)
            self.assertEqual(es.dcd_pin_problems('3', pin, plain_ports, self.GPIO, self.RULES), want, pin)
        self.assertEqual(es.dcd_gpio_cfg(ports['1'])['pin'], 26)
        self.assertEqual(es.line_key(('gpiochip0', 26), []), es.line_key(['gpiochip0', 26], []))

    def test_start_takes_frozen_port_cfgs(self):
        ports, gpio, rules = self.frozen()
        fake = FakeInputs()
        svc = es.start_edge_inputs(ports, popt_pins=es.automation_owners(gpio, rules), make_inputs=lambda: fake)
        self.addCleanup(es.stop_edge_inputs)
        self.assertEqual(svc.ports(), {'1': 26})

    def test_wrong_types_refused_not_read_as_empty(self):
        for args in (('x', None, None), (None, ['pin_20'], None), (None, None, 'rules')):
            with self.subTest(args=args):
                with self.assertRaises(TypeError):
                    es.dcd_pin_problems(1, 26, *args)
        with self.assertRaises(TypeError):
            es.dcd_gpio_cfg('gpio')
        with self.assertRaises(TypeError):
            es.dcd_users(26, [1, 2])
        self.assertEqual(es.dcd_pin_problems(1, 26, None, None, None), [])          # None: nothing set up
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertIsNone(es.start_edge_inputs(['x']))                           # the start never raises


class ConfPinsQuery(unittest.TestCase):
    """ KOORDINATION (DCD field of GUI-2): an own direwolf.conf is read for the port settings too (ext.dw_gpio_pins),
        read only, cached by mtime and size """
    def test_report_and_cache(self):
        from unittest import mock as m
        from core.ext_process import direwolf as dw
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, 'direwolf.conf')
            with open(conf, 'w', encoding='utf-8') as f:
                f.write('PTT GPIO 12\nCHANNEL 1\nDCD GPIOD gpiochip0 13\n')
            cfgs = [dict(name='dw1', conf=conf), dict(name='dw2', conf='', gen=dict(ptt_type='gpio', ptt_gpio=12)),
                    dict(name='dw3', conf=os.path.join(tmp, 'gone.conf'))]
            real = dw.read_conf
            with m.patch.object(dw, 'read_conf', side_effect=real) as rd:
                rep = core_setup.dw_gpio_report(cfgs)
                core_setup.dw_gpio_report(cfgs)
                self.assertEqual(rd.call_count, 1)                                   # second time from the cache
                with open(conf, 'a', encoding='utf-8') as f:
                    f.write('PTT GPIO 16\n')
                rep2 = core_setup.dw_gpio_report(cfgs)
                self.assertEqual(rd.call_count, 2)                                   # changed: read again
            self.assertEqual(core_setup.dw_gpio_pins(cfgs), set(rep2['pins']))
        self.assertEqual(rep, {'pins': [12, 'gpiochip0/13'], 'by': {'12': ['dw1', 'dw2'], 'gpiochip0/13': ['dw1']},
                               'unread': ['dw3']})
        self.assertIn(16, rep2['pins'])

    @unittest.skipUnless(hasattr(os, 'mkfifo'), 'FIFO: POSIX only')
    def test_no_regular_file_is_unread(self):
        """ SECURITY>DIREWOLF-7 KANN 1: a FIFO as conf would block the reading thread; not read, 'unread' """
        from unittest import mock as m
        from core.ext_process import direwolf as dw
        with tempfile.TemporaryDirectory() as tmp:
            fifo = os.path.join(tmp, 'direwolf.conf')
            os.mkfifo(fifo)
            with m.patch.object(dw, 'read_conf') as rd:
                rep = core_setup.dw_gpio_report([dict(name='dw1', conf=fifo), dict(name='dw2', conf=tmp)])
            rd.assert_not_called()
        self.assertEqual(rep, {'pins': [], 'by': {}, 'unread': ['dw1', 'dw2']})

    def test_changed_link_read_again(self):
        """ KANN 2: the cache keys on the target, a link to another file of the same size and time is new """
        with tempfile.TemporaryDirectory() as tmp:
            a, b, link = (os.path.join(tmp, n) for n in ('a.conf', 'b.conf', 'direwolf.conf'))
            for path, text in ((a, 'PTT GPIO 12\n'), (b, 'PTT GPIO 16\n')):
                with open(path, 'w', encoding='utf-8') as f:
                    f.write(text)
                os.utime(path, ns=(10 ** 18, 10 ** 18))
            os.symlink(a, link)
            self.assertEqual(core_setup.dw_gpio_report([dict(name='dw', conf=link)])['pins'], [12])
            os.remove(link)
            os.symlink(b, link)
            self.assertEqual(core_setup.dw_gpio_report([dict(name='dw', conf=link)])['pins'], [16])

    def test_query_registered_admin_local_only(self):
        from core.ui_port.queries import QUERIES
        from core.ext_process import ext_ui_port as eup
        q = QUERIES['ext.dw_gpio_pins']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, True))
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, 'direwolf.conf')
            with open(conf, 'w', encoding='utf-8') as f:
                f.write('PTT GPIO 5\n')
            cfg = mock.Mock(get_ext_process_cfg=lambda: [dict(name='dw1', conf=conf)])
            with mock.patch.object(eup, '_cfg', lambda: cfg):
                ans = eup._dw_gpio_pins(None)
        self.assertEqual(ans, {'pins': [5], 'by': {'5': ['dw1']}, 'unread': []})
        self.assertEqual(es.dcd_pin_problems(1, 5, {}, dw_pins=ans['pins']), ['dire_wolf'])


class PoptGpioMain(unittest.TestCase):
    """ the automation side: the pin setup warns of a DCD input, and takes the pin first (yield) """
    def test_check_pin_names_the_dcd_port(self):
        from poptGPIO import poptGPIO_main as pm
        obj = pm.poptGPIO_main.__new__(pm.poptGPIO_main)
        obj._worker = mock.Mock(call=lambda fnc, pin: {})
        obj._backend = mock.Mock()
        obj._logTag = 'GPIO: '
        with mock.patch.object(pm.POPT_CFG, 'get_port_CFGs', lambda: {2: gpio_port('GPIO21')}):
            self.assertEqual(obj.check_pin(21), [('dcd', 'port 2')])
            self.assertEqual(obj.check_pin(20), [])
        with mock.patch.object(pm.POPT_CFG, 'get_port_CFGs', side_effect=RuntimeError('x')):
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertEqual(obj.check_pin(21), [])

    def test_init_pin_refuses_a_dcd_pin(self):
        """ the automation does not take the DCD pin of a port (and does not touch it) """
        from poptGPIO import poptGPIO_main as pm
        obj = pm.poptGPIO_main.__new__(pm.poptGPIO_main)
        obj._pin_cfg, obj._logTag = {}, 'GPIO: '
        obj._setup_pin = mock.Mock(return_value=True)
        with mock.patch.object(pm.POPT_CFG, 'get_port_CFGs', lambda: {2: gpio_port('GPIO21')}):
            with self.assertLogs('PoPT', 'WARNING') as cm:
                self.assertFalse(obj.init_pin({'pin': 21}))
            self.assertIn('DCD input of port 2', '\n'.join(cm.output))
            obj._setup_pin.assert_not_called()
            self.assertTrue(obj.init_pin({'pin': 20}))
        self.assertEqual(list(obj._pin_cfg), ['pin_20'])
        with mock.patch.object(pm.POPT_CFG, 'get_port_CFGs', lambda: mock.Mock()):      # not a mapping
            with self.assertLogs('PoPT', 'WARNING'):
                self.assertTrue(obj.init_pin({'pin': 22}))                    # the automation is not blocked

    def test_core_command_refuses_with_the_reason(self):
        from cfg.default_config import getNew_gpio_pin_cfg
        from core.ui_port.jobs import JobFailed
        from poptGPIO import gpio_ui_port as gu
        running = mock.Mock()
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', lambda: {2: gpio_port(21)}), \
                mock.patch.object(gu, '_running', running):
            with self.assertRaisesRegex(JobFailed, 'DCD input of port 2'):
                gu._init_pin(object(), dict(getNew_gpio_pin_cfg(21)[1]))
            running.assert_not_called()
            gu._init_pin(object(), dict(getNew_gpio_pin_cfg(20)[1]))
            running.assert_called_once()

    def test_gui_pin_setup_refuses_without_asking(self):
        with open(os.path.join(ROOT, 'gui', 'settings', 'guiGPIO_PinSetup.py'), encoding='utf-8') as f:
            src = f.read()
        body = src[src.index('def _confirm_pin'):src.index('def _setup_pin')]
        self.assertLess(body.index('if refused(warnings)'), body.index('askyesno'))
        self.assertIn('showerror', body[body.index('if refused(warnings)'):body.index('askyesno')])

    def test_reinit_gives_the_automation_its_pins(self):
        with open(os.path.join(ROOT, 'poptGPIO', 'poptGPIO_main.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertNotEqual(src.find('yield_pins(pins)'), -1)
        self.assertLess(src.find('yield_pins(pins)'), src.find('self._worker.apply(rest, pins)'))


class SecFake:
    def __init__(self):
        self.checks = {}

    def register_check(self, name, fnc):
        self.checks[name] = fnc


class DireWolfPins(unittest.TestCase):
    def test_parse_dcd_gpio(self):
        info = parse_conf('PTT GPIO 17\nDCD GPIO -27\nCHANNEL 1\nDCD GPIOD gpiochip0 22\n')
        self.assertEqual(info.gpio_pins, [(0, 17, 1)])
        self.assertEqual(info.dcd_gpio_pins, [(0, 27, 2), (1, 22, 4)])

    def test_pins_of_the_instances(self):
        with tempfile.TemporaryDirectory() as tmp:
            conf = os.path.join(tmp, 'direwolf.conf')
            with open(conf, 'w', encoding='utf-8') as f:
                f.write('PTT GPIO 12\nDCD GPIO 13\n')
            cfgs = [dict(name='dw1', profile='direwolf', conf=conf),
                    dict(name='dw2', conf='', gen=dict(ptt_type='gpio', ptt_gpio=16, dcd_gpio=19)),
                    dict(name='dw3', conf=os.path.join(tmp, 'missing.conf'), gen=dict(ptt_type='none', ptt_gpio=5,
                                                                                    dcd_gpio=-1)),
                    dict(name='x', profile='other', conf=conf), 'junk']
            self.assertEqual(core_setup.dw_gpio_pins(cfgs), {12, 13, 16, 19})


class CoreHook(unittest.TestCase):
    def test_start_after_gpio_and_stop_before_it(self):
        with open(os.path.join(ROOT, 'core', 'popt_core.py'), encoding='utf-8') as f:
            src = f.read()
        start = ['self._gpio = poptGPIO_main(self)', 'start_edge_inputs(POPT_CFG.get_port_CFGs()']
        stop = ["step('GPIO edge inputs', stop_edge_inputs)", "step('GPIO', self._gpio.close_gpio_pins)",
                "step('ports', self.port_manager.close_all_ports)"]
        for marks in (start, stop):
            pos = [src.find(m) for m in marks]
            self.assertNotIn(-1, pos, dict(zip(marks, pos)))
            self.assertEqual(pos, sorted(pos))


if __name__ == '__main__':
    unittest.main()
