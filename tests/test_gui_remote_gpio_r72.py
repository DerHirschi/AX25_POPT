"""
R72 PRIO 106: the window "Fern-GPIO" (gui/automation/guiRemoteGpio.py) and its Tk-free rules
(gui/automation/remote_gpio_view.py), sketch SKIZZE_FERN_GPIO.md (N194), spec doc/protokolle/PRP_GPIO.md 7/8/11.

The window runs against the REAL way: the facade functions of prp/prp_gpio/ui_port.py with the real GpioClient,
a loop hub that hands the requests to the real GpioService (fake GPIO side of tests/prp_gpio_fake.py), every answer
frozen like the UI port hands it over (core.ui_port.plain.freeze: MappingProxyType and tuples).
"""
import gc
import shutil
import tempfile
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

import gui.automation.remote_gpio_view as view
from cfg.string_tab_automation import STR_TABLE_AUTOMATION
from core.ui_port.plain import freeze, plain
from gui import gui_modules
from gui.gui_classes import row_menu_model
from gui.guiMain import menubar_model
from prp.prp_gpio import proto as P
from prp.prp_gpio import ui_port as up
from prp.prp_gpio.server import GpioService
from prp_gpio_fake import FakeAudit, FakeGpio, FakeRights
from test_prp_gpio_client import LoopHub, OP, PI

DE, EN = 0, 1


def tr(key, lang=DE):
    return STR_TABLE_AUTOMATION[key][lang]


def pin(**kw):
    row = {'phys': 11, 'kind': 'GPIO', 'bcm': 17, 'bus': '', 'name': 'Relais', 'readable': True, 'out': True,
           'settable': True, 'max_on_s': 3600, 'max_pulse_ms': 5000, 'rest': 0, 'level': 0, 'left_s': None,
           'pending': '', 'sensors': []}
    row.update(kw)
    return freeze(plain(row))


# ======================================================================================================== model
class TestBoard(unittest.TestCase):
    def test_header_as_on_the_board(self):
        self.assertEqual(view.board_pos(1), (1, 0))        # pin 1 bottom left
        self.assertEqual(view.board_pos(2), (0, 0))
        self.assertEqual(view.board_pos(39), (1, 19))
        self.assertEqual(view.board_pos(40), (0, 19))
        for bad in (0, 41):
            with self.assertRaises(ValueError):
                view.board_pos(bad)

    def test_copies_equal_the_prp_side(self):
        # the GUI imports nothing of prp at run time (S2 guard): its copies must stay equal
        from prp.prp_gpio import header
        from prp.prp_ui import hub
        self.assertEqual(view.PINS, header.PINS)
        self.assertEqual(view.BUS, header.BUS)
        self.assertEqual(view.AX25_UI_HEAD, hub.AX25_UI_HEAD)
        for args in ((45,), (45, 2), (74, 1, 9600)):
            self.assertEqual(view.airtime_s(*args), hub.airtime_s(*args))
        self.assertEqual(view.SVC_VER_KNOWN, P.SVC_VER)

    def test_signs_never_only_colour_and_plain_letters(self):
        looks = {(view.pin_look(pin(level=1)).sym), view.pin_look(pin(level=0)).sym,
                 view.pin_look(pin(out=False, level=1)).sym, view.pin_look(pin(out=False, level=0)).sym}
        self.assertEqual(looks, {'▲', '△', '▼', '▽'})
        for sym in ('▲', '△', '▼', '▽', '◆', '═', '◷', '✗', '⏚', view.SYM_LOCK):
            letter = view.symbol(sym, plain=True)
            self.assertTrue(letter.isascii() and len(letter) == 1, sym)
        self.assertEqual(view.symbol('▲', plain=False), '▲')

    def test_kinds(self):
        self.assertEqual(view.pin_look({'kind': '5V'}).reason, 'rg_k_5v')
        self.assertEqual(view.pin_look({'kind': 'GND'}).sym, '⏚')
        self.assertEqual(view.pin_look({'kind': 'ID'}).style, 'id')
        bus = view.pin_look(pin(readable=False, out=False, settable=False, bus='I2C1 SDA', bcm=2))
        self.assertEqual((bus.sym, bus.style), ('═', 'bus'))
        self.assertEqual(view.pin_look(pin(readable=False, out=False, settable=False)).style, 'none')
        self.assertEqual(view.pin_look(pin(level=None)).sym, '?')
        sensor = pin(bcm=4, bus='1-Wire', out=False, sensors=[{'name': '1-Wire', 'value': 21.4}])
        self.assertEqual(view.pin_look(sensor).sym, '◆')

    def test_pending_states(self):
        self.assertEqual(view.pin_look(pin(pending='sent')).style, 'wait')
        self.assertEqual(view.pin_look(pin(pending='unconfirmed')).style, 'unconfirmed')
        refused = view.pin_look(pin(pending='refused:CONFLICT'))
        self.assertEqual((refused.sym, refused.reason), ('✗', 'rg_r_conflict'))
        self.assertEqual(view.pin_look(pin(pending='refused:code 99')).reason, 'rg_h_code')
        # confirmed, but the pin reads otherwise than sent (relay stuck): red with "set, but reads OFF"
        self.assertEqual(view.pin_look(pin(pending='confirmed', level=0), target=1).reason, 'rg_p_mismatch')
        self.assertEqual(view.pin_look(pin(pending='confirmed', level=1), target=1).style, 'out_on')

    def test_locked_output(self):
        locked = view.pin_look(pin(settable=False, level=1))
        self.assertTrue(locked.locked)
        self.assertEqual(locked.reason, 'rg_k_locked')
        self.assertTrue(view.label(pin(settable=False)).startswith(view.SYM_LOCK))
        self.assertTrue(view.label(pin(settable=False), plain=True).startswith('L'))
        self.assertEqual(view.switch_menu(pin(settable=False)), [])

    def test_label_cut_and_timer(self):
        self.assertEqual(view.label(pin(name='BCM 17')), 'GPIO17')
        long = view.label(pin(name='Ventilator Nord'), width=10)
        self.assertEqual(len(long), 10)
        self.assertTrue(long.endswith('…'))
        self.assertTrue(view.label(pin(left_s=432)).endswith('⏱07:12'))
        self.assertEqual(view.timer_text(0), '')
        self.assertEqual(view.timer_text(True), '')

    def test_decimal_sign_by_language(self):
        self.assertEqual(view.number(21.44, EN), '21.4')
        self.assertEqual(view.number(21.44, DE), '21,4')
        self.assertEqual(view.sensor_text({'name': 'BME280', 'what': 'hum', 'value': 48.0}, DE), 'BME280 48,0 %')
        self.assertEqual(view.sensor_text({'name': '1-Wire', 'value': None}, DE), '1-Wire –')
        self.assertTrue(view.sensor_text({'name': '1-Wire', 'what': 'temp', 'value': 4.1, 'stale': True}, EN)
                        .endswith('⚠'))


class TestSwitchMenu(unittest.TestCase):
    def test_durations_inside_the_limits(self):
        items = {i.op: i for i in view.switch_menu(pin(max_on_s=600, max_pulse_ms=2000))}
        self.assertEqual(set(items), {'on', 'off', 'on_for', 'pulse'})
        self.assertEqual((items['on'].key, items['on'].dur), ('rg_m_on_max', 600))   # "on (at most 10 min)"
        self.assertEqual(items['on_for'].max_value, 10)
        self.assertEqual(items['pulse'].max_value, 2000)
        self.assertEqual(items['off'].value, 0)

    def test_on_without_time_only_with_no_limit(self):
        items = {i.op: i for i in view.switch_menu(pin(max_on_s=0))}
        self.assertEqual((items['on'].key, items['on'].dur), ('rg_m_on', 0))
        self.assertEqual(items['on_for'].max_value, view.ON_FOR_MAX_MIN)

    def test_no_pulse_and_short_limits(self):
        items = {i.op for i in view.switch_menu(pin(max_pulse_ms=0, max_on_s=30))}
        self.assertEqual(items, {'on', 'off'})                  # pulse 0 = none, < 1 min: no "on for"
        self.assertEqual(view.pulse_max_ms(pin(max_pulse_ms=60000)), view.PULSE_MAX_MS)

    def test_not_for_inputs_buses_and_supply(self):
        for row in (pin(out=False), pin(readable=False), {'kind': '5V', 'bcm': None}, pin(kind='ID')):
            self.assertEqual(view.switch_menu(row), [], row)

    def test_air_time_section_8(self):
        frames, seconds = view.switch_cost('set')
        self.assertEqual(frames, 1)
        self.assertAlmostEqual(seconds, 1.26, places=2)          # "switching one pin ... takes ≈ 1.3 s"
        self.assertAlmostEqual(view.refresh_cost(6), 2.68, places=2)    # "a full refresh ≈ 2.7 s"
        self.assertAlmostEqual(view.refresh_cost(6, 2), 9.16, places=2)  # "over 2 digis ≈ 9 s"
        self.assertEqual(view.set_req_data(8), 34)
        self.assertEqual(view.set_ans_data(8), 30)

    def test_durations(self):
        self.assertEqual(view.duration_text(45, DE), '45 s')
        self.assertEqual(view.duration_text(600, DE), '10 min')
        self.assertEqual(view.duration_text(90, DE), '1,5 min')
        self.assertEqual(view.duration_text(5400, EN), '1 h 30 min')
        self.assertEqual(view.duration_text(7200, EN), '2 h')


class TestHint(unittest.TestCase):
    def rows(self, **kw):
        row = {'state': 'open', 'error': '', 'svc_ver': 1, 'layout': True, 'pins': [pin()]}
        row.update(kw)
        return freeze(plain(row))

    def test_order_and_codes(self):
        self.assertIsNone(view.hint(self.rows()))
        for error, code in (('no_key', 'H1'), ('no_answer', 'H2'), ('NO_READ_RIGHT', 'H3'), ('NO_SET_RIGHT', 'H4'),
                            ('NO_DEVICE', 'H6'), ('BUSY', 'H6'), ('busy', 'H7'), ('path_too_long', 'H7'),
                            ('bad_answer', 'H9'), ('code 23', 'H9'), ('FORMAT', 'H9')):
            self.assertEqual(view.hint(self.rows(error=error)).code, code, error)
        self.assertEqual(view.error_code(self.rows(error='code 23')), '23')
        self.assertEqual(view.hint(self.rows(error='no_answer')).buttons, ('refresh', 'new_peer'))

    def test_read_only_before_the_first_switch(self):
        h = view.hint(self.rows(pins=[pin(settable=False), pin(phys=13, bcm=27, settable=False)]))
        self.assertEqual((h.code, h.key), ('H4', 'rg_h_read_only'))
        self.assertIsNone(view.hint(self.rows(layout=False, pins=[pin(settable=False)])))

    def test_newer_version(self):
        self.assertEqual(view.hint(self.rows(svc_ver=2)).key, 'rg_h_newer')

    def test_age(self):
        self.assertEqual(view.age_text(None, 0), ('rg_age_none', None))
        self.assertEqual(view.age_text(120, 0)[0], 'rg_age')
        self.assertEqual(view.age_text(31 * 60, 0)[0], 'rg_age_old')       # interval off: older than 30 min
        self.assertEqual(view.age_text(11 * 60, 5)[0], 'rg_age_old')       # older than twice the interval
        self.assertEqual(view.age_text(9 * 60, 5)[0], 'rg_age')
        self.assertEqual(view.ago(130), ('rg_ago_min', 2))


class TestKeyedPeer(unittest.TestCase):
    PAIRS = (('MD1OPR', 'MD3PI-7'), ('MD1OPR', 'MD4PI'), ('MD1OPR', 'MD5PI-1'), ('MD1OPR', 'MD5PI-2'))

    def test_exact_call_first(self):
        self.assertEqual(view.keyed_peer(self.PAIRS, 'MD3PI-7'), 'MD3PI-7')
        self.assertEqual(view.keyed_peer(self.PAIRS, 'md3pi-7*'), 'MD3PI-7')         # digipeated star, case
        self.assertEqual(view.keyed_peer(self.PAIRS, 'PI7:MD3PI-7'), 'MD3PI-7')      # ALIAS:CALL

    def test_base_call_only_when_unique(self):
        self.assertEqual(view.keyed_peer(self.PAIRS, 'MD3PI'), 'MD3PI-7')          # UserDB: call without SSID
        self.assertEqual(view.keyed_peer(self.PAIRS, 'MD5PI'), '')                  # two SSIDs: not guessed
        self.assertEqual(view.keyed_peer(self.PAIRS, 'MD3PI-8'), '')                # another SSID: no key
        self.assertEqual(view.keyed_peer(self.PAIRS, ''), '')
        self.assertEqual(view.keyed_peer(None, 'MD4PI'), '')

    def test_pairs_of_frozen_answer(self):
        answer = freeze(plain({'usable': True, 'pairs': [['md1opr', 'md3pi-7'], 'junk', ['x']], 'more': False}))
        self.assertEqual(view.pairs_of(answer), [('MD1OPR', 'MD3PI-7')])
        self.assertEqual(view.pairs_of(None), [])

    def test_ports_of_own_call(self):
        cfgs = freeze(plain({1: {'parm_StationCalls': ['MD1OPR']}, 2: {'parm_StationCalls': ['MD1XYZ']}}))
        self.assertEqual(view.ports_of(cfgs, 'md1opr'), [1])
        self.assertEqual(view.vias_of(' md2dig, MD3DIG '), ('MD2DIG', 'MD3DIG'))


class TestRowMenuVisible(unittest.TestCase):
    def test_visible_leaves_the_line_out(self):
        entries = (('action', 'rm_open_userdb', lambda v: None, 'call'),
                   ('action', 'rg_menu', lambda v: None, 'call', None, lambda values: values['call'] == 'MD3PI-7'))
        shown = [label for _k, label, _e, _p in row_menu_model.resolve(entries, {'call': 'MD3PI-7'}, str)]
        hidden = [label for _k, label, _e, _p in row_menu_model.resolve(entries, {'call': 'MD9XYZ'}, str)]
        self.assertEqual(shown, ['rm_open_userdb', 'rg_menu'])
        self.assertEqual(hidden, ['rm_open_userdb'])

    def test_remote_gpio_entry_only_with_key(self):
        from gui.gui_classes import guiCL_row_menu as rm
        opened = []
        root = SimpleNamespace(toplevel_manager=SimpleNamespace(open_remote_gpio=opened.append))
        keys = freeze(plain({'usable': True, 'pairs': [['MD1OPR', 'MD3PI-7']], 'more': False}))
        with mock.patch('gui.settings.core_link.query', lambda win, name, **a: keys if name == 'prp.ui_keys' else None), \
                mock.patch('gui.settings.core_link.remote', lambda win: False), \
                mock.patch('gui.guiMain.module_hint.modules_cfg', lambda: 'all'):
            entry = rm.remote_gpio_entry(root, 'mh_call')
            self.assertTrue(entry[5]({'mh_call': 'MD3PI-7'}))
            self.assertFalse(entry[5]({'mh_call': 'MD9XYZ'}))
            entry[2]('MD3PI-7')
            self.assertEqual(opened, ['MD3PI-7'])
            with mock.patch('gui.settings.core_link.remote', lambda win: True):          # remote GUI: no line
                self.assertFalse(entry[5]({'mh_call': 'MD3PI-7'}))
        with mock.patch('gui.settings.core_link.query', lambda win, name, **a: keys), \
                mock.patch('gui.settings.core_link.remote', lambda win: False), \
                mock.patch('gui.guiMain.module_hint.modules_cfg',
                           lambda: {'profile': gui_modules.CUSTOM, 'on': ['term']}):      # module Automation off
            self.assertFalse(rm.remote_gpio_entry(root, 'mh_call')[5]({'mh_call': 'MD3PI-7'}))


class TestRegistration(unittest.TestCase):
    def test_module_menu_and_texts(self):
        self.assertEqual(gui_modules.module_of('window', 'remote_gpio'), 'auto')
        self.assertEqual(gui_modules.module_of('menu', 'remote_gpio'), 'auto')
        network = dict(menubar_model.MENUBAR)['mb_network']
        ids = [item[1] for item in network if isinstance(item, tuple) and len(item) > 1]
        self.assertIn('remote_gpio', menubar_model.actions())
        self.assertEqual(ids[ids.index('dx_mode') + 1], 'remote_gpio')        # directly under "DX mode"
        self.assertIn('rg_menu', STR_TABLE_AUTOMATION)

    def test_every_text_has_11_languages_and_its_placeholders(self):
        import string
        for key, texts in STR_TABLE_AUTOMATION.items():
            if not key.startswith('rg_') or key.startswith('rg_s_'):
                continue
            self.assertEqual(len(texts), 11, key)
            want = {f for _l, f, _s, _c in string.Formatter().parse(texts[DE]) if f}
            for lang, text in enumerate(texts):
                self.assertTrue(text.strip(), (key, lang))
                got = {f for _l, f, _s, _c in string.Formatter().parse(text) if f}
                self.assertEqual(got, want, (key, lang))


# ======================================================================================================== window
class Core:
    """ weak-referenceable stand-in for the core """


class Facade:
    """ core_link of the window on the real facade of prp/prp_gpio/ui_port.py, answers frozen """

    def __init__(self, rights=frozenset({'gpio_read', 'gpio_set'})):
        self.core = Core()
        self.gpio = FakeGpio()
        self.hub = LoopHub(GpioService(lambda: self.gpio, FakeRights({OP: set(rights)}), FakeAudit()))
        self.pairs = [[OP, PI]]
        self.calls = []
        self.keys_set = []

    def query(self, win, name, **args):
        if name == 'prp.ui_keys':
            return freeze(plain({'usable': True, 'pairs': self.pairs, 'more': False}))
        if name == 'prp.gpio_client':       # R72 review: only over query_async (no wait in the Tk thread)
            raise AssertionError('prp.gpio_client asked synchronously')
        return None

    def query_async(self, win, name, done, **args):
        """ answered at once here (the deferred way: test_gui_remote_gpio_async_r72) """
        if name != 'prp.gpio_client':
            return 0
        done(True, '', freeze(plain(up.gpio_client(self.core, args['peer']))))
        return 1

    def _send(self, args):
        full = dict(own='', port_id=-1, vias='', pin=-1, value=0, dur=0, ms=0, minutes=0)
        full.update(args)
        self.calls.append(dict(args))
        return up.gpio_client_send(self.core, **full)

    def call_result(self, win, name, done, **args):
        if name == 'prp.ui_key_set':
            self.keys_set.append(dict(args))
            self.pairs.append([args['own'], args['peer']])
            done(True, '', freeze(plain({'own': args['own'], 'peer': args['peer']})))
            return 1, ''
        try:
            result = self._send(args)
        except (ValueError, up.JobFailed) as ex:
            done(False, str(ex), None)
            return 1, ''
        done(True, '', freeze(plain(result)))
        return 1, ''

    def call(self, win, name, **args):
        try:
            self._send(args)
        except (ValueError, up.JobFailed):
            pass
        return 1

    def ops(self):
        return [c['op'] for c in self.calls if c['op'] != 'tick']


class WindowTest(unittest.TestCase):
    remote = False
    lang = DE

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.f = self.facade()
        cfgs = freeze(plain({1: {'parm_PortName': 'VHF', 'parm_StationCalls': [OP]},
                             2: {'parm_PortName': 'AXIP', 'parm_StationCalls': ['MD1XYZ']}}))
        mirror = self.make_mirror(cfgs)
        patches = [mock.patch('prp.prp_ui.service.get_hub', lambda core: self.f.hub),
                   mock.patch('prp.prp_gpio.ui_port._LAYOUTS', {}),
                   mock.patch.object(up, 'CFG_data_path', self.dir),
                   mock.patch('gui.settings.core_link.query', self.f.query),
                   mock.patch('gui.settings.core_link.query_async', self.f.query_async),
                   mock.patch('gui.settings.core_link.call_result', self.f.call_result),
                   mock.patch('gui.settings.core_link.call', self.f.call),
                   mock.patch('gui.settings.core_link.remote', lambda win: self.remote),
                   mock.patch('gui.automation.guiRemoteGpio.mirror_of', lambda owner: mirror),
                   mock.patch('gui.guiMain.ui_access.mirror_of', lambda owner: mirror),
                   mock.patch('gui.guiToplevelBase.POPT_CFG.get_guiCFG_language', lambda: self.lang),
                   mock.patch('gui.automation.guiRemoteGpio.TICK_MS', 600000)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.manager = SimpleNamespace(remote_gpio_win=None)
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager)
        from gui.automation.guiRemoteGpio import RemoteGpioWin
        self.win = RemoteGpioWin(self.root_win)
        self.root.update_idletasks()

    def facade(self):
        return Facade()

    def make_mirror(self, cfgs):
        return SimpleNamespace(get_port_CFGs=lambda: cfgs)

    def tearDown(self):
        if hasattr(self, 'win'):
            try:
                self.win.destroy_win()
            except tk.TclError:
                pass
            self.root.destroy()
            del self.win
            gc.collect()

    def pump(self):
        """ the window's timer with the hub answering in between, until nothing is open """
        for _ in range(12):
            if self.f.hub.open is None:
                self.win._tick()
                if self.f.hub.open is None:
                    break
            self.f.hub.deliver()
        self.win._tick()

    def canvas_texts(self):
        cv = self.win._canvas
        return [cv.itemcget(i, 'text') for i in cv.find_all() if cv.type(i) == 'text']

    def look_of(self, phys):
        rows = self.win._rows
        p = {r['phys']: r for r in rows['pins']}[phys]
        return view.pin_look(p, self.win._targets.get(p['bcm']))


class TestWindowRealWay(WindowTest):
    def test_opens_without_asking_on_the_air(self):
        self.assertIs(self.manager.remote_gpio_win, self.win)
        self.assertEqual(self.f.ops(), ['open'])
        self.assertEqual(self.f.calls[0]['own'], OP)
        self.assertEqual(self.f.calls[0]['port_id'], 1)                 # the port with the own call
        for _ in range(3):
            self.win._tick()
        self.assertEqual(self.f.hub.sent, [])                           # sketch section 4: no request on opening
        rows = self.win._rows
        self.assertIsInstance(rows, type(freeze({})))                   # the frozen answer, read as a Mapping
        self.assertEqual(rows['state'], 'open')
        self.assertEqual(self.win._age_var.get(), tr('rg_age_none'))
        self.assertEqual(self.look_of(11).style, 'none')                # no layout yet: nothing released

    def test_refresh_shows_layout_levels_sensors(self):
        self.win._refresh()
        self.pump()
        self.assertEqual(self.f.hub.sent[:3], [P.T_LIST, P.T_READ, P.T_SENS])
        self.assertEqual(self.look_of(11).sym, '△')                     # BCM 17 output OFF
        self.assertEqual(self.look_of(15).sym, '▲')                     # BCM 22 output ON
        self.assertEqual(self.look_of(7).sym, '◆')                      # BCM 4 1-Wire sensor
        texts = self.canvas_texts()
        self.assertTrue(any(t.startswith('Relais') for t in texts), texts)
        self.assertTrue(any(t.startswith('1-Wire 21,5') for t in texts), texts)
        self.assertIn(view.number(48.0, DE), self.win._head_var.get())          # PIN 255 in the head line
        self.assertTrue(self.win._age_var.get().startswith('Stand '))
        self.assertIn('disabled', self.win._refresh_btn.state())                # by hand at most every 10 s
        sent = len(self.f.hub.sent)
        self.win._refresh()
        self.assertEqual(len(self.f.hub.sent), sent)

    def test_switch_on_for_with_confirmation(self):
        self.win._refresh()
        self.pump()
        asked = []

        def confirm(p, item, spec):
            asked.append((p['bcm'], item.op, spec, self.win.confirm_text(p, item, 10)))
            return 10
        self.win.confirm = confirm
        self.win._click(11)                                             # select BCM 17, the detail field
        self.assertIn('GPIO17', self.win._d_vars['title'].get())
        self.assertNotIn('disabled', self.win._d_btns['on_for'].state())
        self.win._detail_op('on_for')
        self.assertEqual(asked[0][:2], (17, 'on_for'))
        self.assertEqual(asked[0][2][:3], ('min', 1, 60))                # inside max_on_s 3600 and 60 min
        text = asked[0][3]
        self.assertIn(f'{PI}, GPIO 17 „Relais“: EIN für 10 min, danach AUS.', text)
        self.assertIn('Port 1', text)
        self.assertIn(tr('rg_c_readable'), text)
        self.assertEqual(self.look_of(11).style, 'wait')               # ◷ until the answer
        self.pump()
        self.assertEqual(self.f.gpio.writes[0][:4], (17, 1, 600, OP))
        self.assertEqual(self.look_of(11).sym, '▲')
        self.assertEqual(self.win._rows['pins'][10]['pending'], 'confirmed')

    def test_pending_and_discard(self):
        # sketch section 5: while a request is open the next change waits as "Ausstehend (n)", "Verwerfen" drops it
        self.win._refresh()
        self.pump()
        self.win.confirm = lambda p, item, spec: True
        self.assertFalse(self.win._wanted_box.winfo_manager())          # nothing collected: no button
        self.win._click(11)
        self.win._detail_op('on')                                       # BCM 17 on: goes out, the request is open
        self.assertIsNotNone(self.f.hub.open)
        self.win._click(15)
        self.win._detail_op('off')                                      # BCM 22 off: collected, not sent
        self.win._tick()
        self.assertEqual(self.win._rows['wanted'], 1)
        self.assertEqual(self.win._wanted_var.get(), tr('rg_st_wanted').format(n=1))
        self.assertTrue(self.win._wanted_box.winfo_manager())
        self.assertEqual(self.look_of(15).style, 'wait')
        sent = len(self.f.hub.sent)
        self.win._discard_btn.invoke()
        self.assertEqual(self.f.ops()[-1], 'discard')
        self.assertEqual(len(self.f.hub.sent), sent)                    # discarding sends nothing
        self.assertEqual(self.win._status_var.get(), tr('rg_st_dropped').format(n=1))
        self.assertEqual(self.win._rows['wanted'], 0)
        self.assertFalse(self.win._wanted_box.winfo_manager())
        self.assertNotIn(22, self.win._targets)
        self.assertNotEqual(self.look_of(15).style, 'wait')
        self.assertEqual(self.look_of(11).style, 'wait')                # the request already out stays
        self.pump()
        self.assertEqual([w[:2] for w in self.f.gpio.writes], [(17, 1)])  # only BCM 17 reached the Pi
        self.assertEqual(self.look_of(11).sym, '▲')

    def test_discard_without_client_says_why(self):
        self.win._send('close')
        self.win._discard()
        self.assertTrue(self.win._status_var.get())                     # JobFailed of the facade, shown
        self.assertFalse(self.win._wanted_box.winfo_manager())

    def test_cancelled_question_sends_nothing(self):
        self.win._refresh()
        self.pump()
        self.win.confirm = lambda p, item, spec: None
        self.win._click(11)
        for op in ('on', 'off', 'pulse', 'on_for'):
            self.win._detail_op(op)
        self.pump()
        self.assertEqual(self.f.gpio.writes, [])
        self.assertEqual(self.f.gpio.pulses, [])
        self.assertNotIn('set', self.f.ops())

    def test_pulse_inside_the_limit(self):
        self.win._refresh()
        self.pump()
        self.win.confirm = lambda p, item, spec: 0.5
        self.win._click(11)
        self.win._detail_op('pulse')
        self.pump()
        self.assertEqual(self.f.gpio.pulses[0][:2], (17, 500))
        self.win.confirm = lambda p, item, spec: 9.0                    # above max_pulse_ms: not sent
        self.win._detail_op('pulse')
        self.assertEqual(len(self.f.gpio.pulses), 1)

    def test_input_and_supply_click_only_details(self):
        self.win._refresh()
        self.pump()
        self.win.confirm = lambda *a: self.fail('no question for an input')
        self.win._click(7)                                              # the sensor pin
        self.win._click(2)                                              # 5 V
        self.assertIn(tr('rg_k_5v'), self.win._d_vars['reason'].get())
        self.assertTrue(all('disabled' in b.state() for b in self.win._d_btns.values()))

    def test_no_answer_hint_and_unconfirmed(self):
        self.win._refresh()
        self.pump()
        self.f.hub.drop = True
        self.win.confirm = lambda p, item, spec: True
        self.win._click(11)
        self.win._detail_op('off')
        self.pump()
        self.assertEqual(self.win._hint_var.get(), tr('rg_h_no_answer').format(peer=PI))
        self.assertEqual(self.look_of(11).style, 'unconfirmed')
        self.assertEqual([b.cget('text') for b in self.win._hint_btns if b.winfo_manager()],
                         [tr('rg_b_refresh'), tr('rg_b_new_peer')])

    def test_names_of_the_peer_shown_visibly(self):
        self.win._refresh()
        self.pump()
        cli = up._client(self.f.core, PI)          # the Pi drops such a name already (layout_body): set it here
        cli._layout = cli._layout._replace(names=((17, 'A\x1b[2J\u202eB'),))
        self.win._tick()
        names = [t for t in self.canvas_texts() if t.startswith('A')]
        self.assertTrue(names and '\x1b' not in names[0] and '\u202e' not in names[0], names)

    def test_close_forgets_the_client(self):
        self.win.destroy_win()
        self.assertEqual(self.f.ops()[-1], 'close')
        self.assertEqual(up.gpio_client(self.f.core, PI)['state'], 'none')
        del self.win
        self.root.destroy()
        gc.collect()

    def test_new_peer_dialog_sets_the_pair_key(self):
        from gui.automation.guiRemoteGpio import NewPeerDialog
        dlg = NewPeerDialog(self.win)
        dlg._call.set('md3pi-7')
        dlg._key.set('xyz')
        dlg.save()
        self.assertEqual(dlg._msg.get(), tr('rg_n_bad_key'))
        self.assertEqual(self.f.keys_set, [])
        dlg._key.set('00112233 44556677-8899aabb:ccddeeff')
        with mock.patch('tkinter.messagebox.askyesno', return_value=False) as ask:
            dlg.save()
        self.assertEqual(self.f.keys_set, [{'own': OP, 'peer': 'MD3PI-7',
                                            'secret': '0011-2233-4455-6677-8899-aabb-ccdd-eeff'}])
        ask.assert_called_once()
        self.assertEqual(self.win._peer, 'MD3PI-7')                     # chosen and opened, nothing asked
        self.assertEqual(self.f.hub.sent, [])

    def test_select_peer_of_the_right_click(self):
        self.assertFalse(self.win.select_peer('MD9XYZ'))                # no key: not chosen
        self.f.pairs.append([OP, 'MD3PI-7'])
        self.assertTrue(self.win.select_peer('md3pi-7'))
        self.assertEqual(self.win._peer, 'MD3PI-7')
        self.assertEqual([c['peer'] for c in self.f.calls if c['op'] == 'close'], [PI])


class TestWindowReadOnly(WindowTest):
    def facade(self):
        return Facade(rights={'gpio_read'})

    def test_no_set_right_all_outputs_locked(self):
        self.win._refresh()
        self.pump()
        self.assertEqual(self.win._hint_var.get(), tr('rg_h_read_only').format(peer=PI, own=OP))
        self.assertTrue(self.look_of(11).locked)
        self.win._click(11)
        self.assertTrue(all('disabled' in b.state() for b in self.win._d_btns.values()))
        self.assertIn(PI, self.win._d_vars['reason'].get())


class TestWindowRemoteGui(WindowTest):
    remote = True

    def test_remote_gui_sends_nothing(self):
        self.assertEqual(self.f.calls, [])
        self.assertEqual(self.win._hint_var.get(), tr('rg_h_remote'))
        self.assertIn('disabled', self.win._refresh_btn.state())
        self.win._refresh()
        self.win._tick()
        self.assertEqual(self.f.calls, [])
        self.win._show_wanted({'wanted': 2})
        self.assertFalse(self.win._wanted_box.winfo_manager())          # nothing to discard from a remote GUI


class TestWindowNoPeer(WindowTest):
    def facade(self):
        f = Facade()
        f.pairs = []
        return f

    def test_empty_page_with_three_steps(self):
        self.assertEqual(self.f.calls, [])
        self.assertTrue(self.win._intro.winfo_manager())
        self.assertFalse(self.win._canvas.winfo_manager())


class TestWindowFit(WindowTest):
    """ fixed 1200 x 640, no scrolling at 1280 x 720 (and 1536 x 810): the content fits in every language """

    def test_fits_every_language(self):
        from gui.automation.guiRemoteGpio import WIN_SIZE, RemoteGpioWin
        self.win._refresh()
        self.pump()
        for lang in range(11):
            with self.subTest(lang=lang), \
                    mock.patch('gui.guiToplevelBase.POPT_CFG.get_guiCFG_language', lambda lang=lang: lang):
                win = RemoteGpioWin(self.root_win)
                try:
                    win._refresh()
                    self.pump()
                    win._click(11)
                    win._show_wanted({'wanted': 8})                     # the widest status line
                    win._set_status(win._getTabStr('rg_st_dropped').format(n=8))
                    win.update_idletasks()
                    frm = win._frm
                    rows = {str(c): c.winfo_reqwidth() for c in frm.winfo_children() if c.winfo_manager()}
                    self.assertLessEqual(frm.winfo_reqwidth(), WIN_SIZE[0], rows)
                    self.assertLessEqual(frm.winfo_reqheight(), WIN_SIZE[1])
                    self.assertLessEqual(WIN_SIZE[1] + 40, 720)
                finally:
                    win.destroy_win()


if __name__ == '__main__':
    unittest.main()
