"""
P182 (KOORDINATION>DIREWOLF-60): the GPIO status of a Dire Wolf port (core/ext_process/gpio_status, query
ext.gpio_status). Fakes only: a TxConfirm fed with Dire Wolf lines, an edge service stand-in, a pin reader; no GPIO
is requested and nothing is driven. MD<n>xxx.

  * parse_conf: TXINH GPIO / GPIOD and '-' (inverted) of PTT / DCD / TXINH; TXINH counts as a pin Dire Wolf holds
  * TxConfirm.signals(): PTT / DCD as Dire Wolf reports them, since, changes; unknown before the first line,
    after instance_gone and reset
  * rows: a PTT on a GPIO with the line and the level, mismatch (wrong pin or polarity) only after SETTLE_S, an
    inverted pin, PTT without GPIO (serial), TXINH from the level, the inputs of PoPT (edges), fallback, a stopped
    instance, levels cached and read once for all pins, a failing reader gives unknown (never 'off')
  * the query: admin, local only, one port or all ports with Dire Wolf or an input
"""
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from core.ext_process import direwolf_gen as dwg
from core.ext_process import gpio_status as gs
from core.ext_process.tx_confirm import TxConfirm

CONF = """CHANNEL 0
PTT GPIO 17
DCD GPIO -27
TXINH GPIO -22
CHANNEL 1
PTT GPIOD gpiochip0 -23
"""


def _inst(conf_path, name='dw1'):
    return dict(name=name, profile='direwolf', conf_mode='own', conf=conf_path)


class _Clock:
    def __init__(self, t=1000.0):
        self.t = t

    def __call__(self):
        return self.t


class _Inputs:
    def __init__(self):
        self.st = {}

    def state(self, pin, now=None):
        return self.st.get(pin)

    def changes(self, pin, since=0, now=None):
        return ([], 7, False, 'ioctl') if pin in self.st else None


class _Edges:
    def __init__(self, dcd=None, ptt=None):
        self.inputs = _Inputs()
        self._dcd, self._ptt = dcd or {}, ptt or {}

    def ports(self):
        return dict(self._dcd)

    def ptt_ports(self):
        return dict(self._ptt)


class TestConfParse(unittest.TestCase):
    def test_txinh_and_inverted(self):
        info = dwg.parse_conf(CONF)
        self.assertEqual([(c, p) for c, p, _l in info.txinh_pins], [(0, 22)])
        self.assertEqual([(c, p) for c, p, _l in info.gpio_pins], [(0, 17), (1, 23)])
        self.assertEqual([(c, p) for c, p, _l in info.dcd_gpio_pins], [(0, 27)])
        self.assertEqual(sorted(info.inverted), [3, 4, 6])
        self.assertEqual(set(info.gpiod_chips.values()), {'gpiochip0'})

    def test_txinh_is_a_dw_pin(self):
        from core.ext_process import core_setup
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, 'dw.conf')
            with open(path, 'w') as f:
                f.write(CONF)
            rep = core_setup.dw_gpio_report([_inst(path)])
        self.assertIn(22, rep['pins'])


class TestSignals(unittest.TestCase):
    def test_lines(self):
        clock = _Clock()
        txc = TxConfirm(0, 'dw1', clock=clock)
        self.assertEqual(txc.signals(), {'ptt': None, 'dcd': None})
        txc.feed('PTT 0 = 1', clock.t)
        clock.t += 2
        self.assertEqual(txc.signals()['ptt'], (True, 2.0, 0))
        txc.feed('PTT 0 = 0', clock.t)
        txc.feed('DCD 0 = 1', clock.t)
        txc.feed('DCD 1 = 0', clock.t)              # another channel: not this port
        clock.t += 1
        self.assertEqual(txc.signals(), {'ptt': (False, 1.0, 1), 'dcd': (True, 1.0, 0)})
        txc.instance_gone()
        self.assertEqual(txc.signals(), {'ptt': None, 'dcd': None})
        txc.feed('PTT 0 = 1', clock.t)
        txc.reset()
        self.assertEqual(txc.signals(), {'ptt': None, 'dcd': None})
        txc.feed('PTT 0 = 1', clock.t)
        txc.enabled = False
        self.assertEqual(txc.signals(), {'ptt': None, 'dcd': None}, 'tracker off: not known')


class TestRows(unittest.TestCase):
    def setUp(self):
        gs.forget()
        self.addCleanup(gs.forget)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, 'dw.conf')
        with open(self.path, 'w') as f:
            f.write(CONF)
        self.clock = _Clock()
        self.txc = TxConfirm(0, 'dw1', clock=self.clock)
        self.levels = {17: True, 27: True, 22: True}
        self.reads = []

    def reader(self, pins):
        self.reads.append(list(pins))
        return {p: self.levels.get(p) for p in pins}

    def status(self, pcfg=None, edges=None, running=True, ext=None):
        pcfg = dict(dict(parm_ext_instance='dw1', parm_kiss_channel=0), **(pcfg or {}))
        return gs.port_status(3, pcfg, ext if ext is not None else [_inst(self.path)], self.txc, edges, running,
                              self.clock.t, self.reader)

    def row(self, res, sig):
        return next(r for r in res['rows'] if r['sig'] == sig)

    def test_ptt_line_and_pin(self):
        self.txc.feed('PTT 0 = 1', self.clock.t)
        self.clock.t += 1
        res = self.status()
        self.assertEqual((res['instance'], res['channel'], res['gpio']), ('dw1', 0, True))
        ptt = self.row(res, 'ptt')
        self.assertEqual({k: ptt[k] for k in ('pin', 'dir', 'state', 'source', 'level', 'hint')},
                         dict(pin=17, dir='dw_out', state='on', source='dw', level=True, hint=''))
        self.assertEqual(set(ptt), set(gs.ROW_KEYS))

    def test_mismatch_only_after_settle(self):
        self.levels[17] = False
        self.txc.feed('PTT 0 = 1', self.clock.t)
        self.clock.t += gs.SETTLE_S / 2
        self.assertEqual(self.row(self.status(), 'ptt')['hint'], '')
        gs.forget()
        self.clock.t += gs.SETTLE_S
        self.assertEqual(self.row(self.status(), 'ptt')['hint'], 'mismatch')

    def test_inverted_dcd_and_txinh(self):
        self.txc.feed('DCD 0 = 1', self.clock.t)
        self.clock.t += 1
        self.levels.update({27: False, 22: False})          # '-27', '-22': active low
        res = self.status()
        self.assertEqual((self.row(res, 'dcd_led')['state'], self.row(res, 'dcd_led')['hint']), ('on', ''))
        self.assertEqual((self.row(res, 'txinh')['state'], self.row(res, 'txinh')['dir']), ('on', 'dw_in'))
        self.levels.update({27: True, 22: True})
        gs.forget()
        res = self.status()
        self.assertEqual(self.row(res, 'dcd_led')['hint'], 'mismatch')
        self.assertEqual(self.row(res, 'txinh')['state'], 'off')

    def test_no_lines_and_stopped(self):
        res = self.status()
        self.assertEqual((self.row(res, 'ptt')['state'], self.row(res, 'ptt')['hint']), ('?', 'no_lines'))
        self.txc.feed('PTT 0 = 0', self.clock.t)
        res = self.status(running=False)
        self.assertEqual({(r['sig'], r['state'], r['hint']) for r in res['rows'] if r['source'] == 'dw'},
                         {('ptt', '?', 'not_running'), ('dcd_led', '?', 'not_running')})
        self.assertEqual(self.row(res, 'txinh')['hint'], '', 'a level is read, not a line')

    def test_gpiod_and_serial(self):
        res = self.status({'parm_kiss_channel': 1})
        ptt = self.row(res, 'ptt')
        self.assertEqual((ptt['pin'], ptt['level']), ('gpiochip0/23', None))
        self.assertEqual([r['sig'] for r in res['rows']], ['ptt'])
        gen = dict(dwg.new_gen(mycall='MD1DW'), ptt_type='serial', ptt_device='/dev/ttyMD0', ptt_line='RTS')
        ext = [dict(name='dw1', profile='direwolf', conf_mode='popt', gen=gen, kiss_port=10093)]
        self.txc.feed('PTT 0 = 1', self.clock.t)
        res = self.status(ext=ext)
        self.assertEqual([(r['sig'], r['pin'], r['state']) for r in res['rows']], [('ptt', None, 'on')])

    def test_popt_inputs(self):
        pcfg = dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=5, parm_tx_confirm='gpio', parm_ptt_gpio_pin=6)
        edges = _Edges(dcd={3: 5})
        edges.inputs.st[5] = (True, 4.0, 'ioctl')
        res = self.status(pcfg, edges)
        dcd, ptt = self.row(res, 'popt_dcd'), self.row(res, 'popt_ptt')
        self.assertEqual((dcd['pin'], dcd['state'], dcd['since_s'], dcd['changes'], dcd['source']),
                         (5, 'on', 4.0, 7, 'edge'))
        self.assertEqual((ptt['pin'], ptt['state'], ptt['hint']), (6, '?', 'fallback'), 'given up: not held')
        self.assertNotIn(5, [p for r in self.reads for p in r], 'inputs of PoPT: never read by pinctrl')

    def test_port_without_anything(self):
        res = gs.port_status(1, {}, [], None, None, None, self.clock.t, self.reader)
        self.assertEqual((res['rows'], self.reads), ([], []))

    def test_levels_cached_and_failure_unknown(self):
        self.status()
        self.status()
        self.assertEqual(self.reads, [[17, 22, 27]])
        self.clock.t += gs.LEVELS_TTL_S
        self.status()
        self.assertEqual(len(self.reads), 2)
        gs.forget()

        def boom(_pins):
            raise OSError('pinctrl')
        self.txc.feed('PTT 0 = 1', self.clock.t)
        res = gs.port_status(3, dict(parm_ext_instance='dw1'), [_inst(self.path)], self.txc, None, True,
                             self.clock.t + 5, boom)
        self.assertEqual((self.row(res, 'ptt')['level'], self.row(res, 'ptt')['hint'], res['gpio']), (None, '', False))
        self.assertEqual(self.row(res, 'txinh')['state'], '?')

    def test_unreadable_conf(self):
        res = self.status(ext=[_inst(os.path.join(self.dir.name, 'missing.conf'))])
        self.assertEqual([r['sig'] for r in res['rows']], ['ptt'])
        self.assertIsNone(res['rows'][0]['pin'])

    def test_no_reader_without_pinctrl(self):
        gs.forget()
        with mock.patch('poptGPIO.gpio_backend.PinctrlBackend.available', return_value=False):
            self.assertIsNone(gs._pinctrl_reader())
            self.assertEqual(gs.read_levels([17], 0.0), {17: None})


class TestQuery(unittest.TestCase):
    def test_registered_admin_local_only(self):
        from core.ui_port.queries import QUERIES
        import core.ext_process.ext_ui_port  # noqa: F401  (registers)
        q = QUERIES['ext.gpio_status']
        self.assertEqual((q.role, bool(q.local_only), q.slow), ('admin', True, True))

    def test_ports(self):
        from core.ext_process import ext_ui_port as eup
        pcfgs = {0: dict(parm_ext_instance='dw1'), 1: dict(parm_PortTyp='AXIP'),
                 2: dict(parm_dcd_source='gpio', parm_dcd_gpio_pin=5)}
        cfg = SimpleNamespace(get_port_CFGs=lambda: pcfgs, get_ext_process_cfg=lambda: [])
        port0 = SimpleNamespace(_txc=None)
        core = SimpleNamespace(get_all_ports=lambda: {0: port0}, get_ext_process=lambda: None)
        with mock.patch.object(eup, '_cfg', lambda: cfg), \
                mock.patch('poptGPIO.edge_service.get_edge_inputs', return_value=None):
            got = eup._gpio_status(core, -1)
            self.assertEqual([p['port'] for p in got['ports']], [0, 2])
            self.assertEqual([p['port'] for p in eup._gpio_status(core, 2)['ports']], [2])
            self.assertEqual(eup._gpio_status(core, 9), {'ports': []})


if __name__ == '__main__':
    unittest.main()


class TestViewerState(unittest.TestCase):
    """ P182 F6, SECURITY>DIREWOLF-39: ext.gpio_state for viewer and operator, also over the net """
    PCFGS = {3: dict(parm_ext_instance='dw1', parm_kiss_channel=0, parm_dcd_source='gpio', parm_dcd_gpio_pin=5)}

    def setUp(self):
        gs.forget()
        self.addCleanup(gs.forget)
        from core.ext_process import ext_ui_port as eup
        eup._gpio_state_cache.clear()
        self.addCleanup(eup._gpio_state_cache.clear)
        self.eup = eup
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        path = os.path.join(self.dir.name, 'dw.conf')
        with open(path, 'w') as f:
            f.write(CONF)
        self.txc = TxConfirm(0, 'dw1')
        self.txc.feed('PTT 0 = 1')
        cfg = SimpleNamespace(get_port_CFGs=lambda: self.PCFGS, get_ext_process_cfg=lambda: [_inst(path)])
        edges = _Edges(dcd={3: 5})
        edges.inputs.st[5] = (True, 4.0, 'ioctl')
        for p in (mock.patch.object(eup, '_cfg', lambda: cfg),
                  mock.patch('poptGPIO.edge_service.get_edge_inputs', return_value=edges),
                  mock.patch('poptGPIO.gpio_backend.PinctrlBackend.available', side_effect=AssertionError('program')),
                  mock.patch('poptGPIO.gpio_backend.PinctrlBackend.read_many', side_effect=AssertionError('program'))):
            p.start()
            self.addCleanup(p.stop)
        from core.ui_port import queries
        from test_ui_port_s2_facade import fake_core
        import threading
        self.core = fake_core()
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.get_all_ports = lambda: {3: SimpleNamespace(_txc=self.txc)}
        self.core.get_ext_process = lambda: None
        self.queries = queries

    def ask(self, origin, role, name='ext.gpio_state', **args):
        from core.ui_port.clients import registry
        rec = registry(self.core).register(origin, role)
        return self.queries.run_query(self.core, origin, role, name, args, client=rec.id)

    def test_remote_viewer_no_pin(self):
        got = self.ask('net', 'viewer')
        self.assertEqual(len(got['ports']), 1)
        port = got['ports'][0]
        self.assertEqual(set(port), {'port', 'rows'})
        for row in port['rows']:
            self.assertEqual(set(row), set(gs.VIEWER_ROW_KEYS))
            self.assertTrue(row['since_s'] is None or isinstance(row['since_s'], int))
        self.assertEqual({(r['sig'], r['state']) for r in port['rows']},
                         {('ptt', 'on'), ('dcd_led', '?'), ('txinh', '?'), ('popt_dcd', 'on')})
        text = repr(got)
        for pin in ('17', '27', '22', "'5'", ' 5,', ' 5}', 'gpiochip', 'dw1', 'dw.conf', self.dir.name):
            self.assertNotIn(pin, text)

    def test_counter_check_a_pin_field_is_seen(self):
        """ the check above finds a pin: the full status of the admin query has them """
        full = self.eup._gpio_status(self.core, 3)
        self.assertIn('17', repr(full))
        leaked = dict(gs.viewer_view(full['ports'][0]))
        leaked['rows'] = [dict(r, pin=17) for r in leaked['rows']]
        self.assertIn('17', repr(leaked))

    def test_operator_too_and_admin_query_unchanged(self):
        self.assertTrue(self.ask('net', 'operator')['ports'])
        from core.ui_port.queries import QUERIES, QueryRefused
        q, adm = QUERIES['ext.gpio_state'], QUERIES['ext.gpio_status']
        self.assertEqual((q.role, bool(q.local_only), q.slow), ('viewer', False, False))
        self.assertEqual((adm.role, bool(adm.local_only), adm.slow), ('admin', True, True))
        with self.assertRaises(QueryRefused):
            self.ask('net', 'viewer', 'ext.gpio_status')

    def test_never_a_program_and_cached(self):
        a = self.ask('net', 'viewer')                    # PinctrlBackend raises if touched: it is not
        self.txc.feed('PTT 0 = 0')
        self.assertEqual(self.ask('net', 'viewer'), a, 'one answer for every client for a second')
        self.eup._gpio_state_cache.clear()
        b = self.ask('net', 'viewer')
        self.assertEqual(next(r['state'] for r in b['ports'][0]['rows'] if r['sig'] == 'ptt'), 'off')

    def test_levels_from_the_admin_cache_only(self):
        gs.read_levels([22], 50.0, reader=lambda pins: {22: False})          # the admin query read it
        st = gs.port_status(3, self.PCFGS[3], [_inst(os.path.join(self.dir.name, 'dw.conf'))], self.txc, None,
                            True, 50.1, cached_only=True)
        self.assertEqual(next(r['state'] for r in st['rows'] if r['sig'] == 'txinh'), 'on')     # '-22': low = on
        st = gs.port_status(3, self.PCFGS[3], [_inst(os.path.join(self.dir.name, 'dw.conf'))], self.txc, None,
                            True, 60.0, cached_only=True)
        self.assertEqual(next(r['state'] for r in st['rows'] if r['sig'] == 'txinh'), '?', 'old cache: unknown')

    def test_viewer_view_allow_list(self):
        status = {'port': 3, 'instance': 'dw1', 'rows': [
            dict(sig='ptt', pin=17, state='on', since_s=2.7, changes=3, level=True, source='dw', dir='dw_out',
                 hint='mismatch', extra='x'),
            dict(sig='nope', state='on'), 'x',
            dict(sig='txinh', state='weird', since_s=True, hint='free text 17'),
            dict(sig='dcd_led', state='off', since_s=float('nan'), hint=''),
            dict(sig='popt_dcd', state='off', since_s=float('inf'), hint='')]}
        self.assertEqual(gs.viewer_view(status), {'port': 3, 'rows': [
            dict(sig='ptt', state='on', since_s=2, hint='mismatch'),
            dict(sig='txinh', state='?', since_s=None, hint=''),
            dict(sig='dcd_led', state='off', since_s=None, hint=''),
            dict(sig='popt_dcd', state='off', since_s=None, hint='')]})
