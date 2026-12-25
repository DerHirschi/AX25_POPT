"""
O1 own calls used by foreign stations (measuring only, user N71): core/security/own_calls.py and the two hooks in
ax25Port. Test matrix: DEV-Security/berichte/VORBEREITUNG_O1_CALL_MISSBRAUCH.md (T1-T24). Calls MD<n>xxx,
IPs from RFC 5737, ports 10093+.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import shutil
import tempfile
import time
import unittest
from unittest import mock

from ax25.ax25_l2.ax25dec_enc import AX25Frame
from core.security.api import NullSecurity
from core.security.own_calls import OwnCallGuard, fingerprint, normalize_guard_cfg, popt_providers
from tests.test_security_core import Clock

T0 = 1_800_000_000.0
OWN = ['MD2SAW', 'MD2SAW-7', 'MD4NOD', 'MD2SAW-1']


def frame(fr, to='CQ', via=(), hbits=0, info=b'x', ui=True, rx=True, axip=None):
    """ Real AX.25 frame; hbits: number of via calls already repeated. rx: decoded again like a received one. """
    f = AX25Frame(dict(from_call_str=fr, to_call_str=to, via_calls=list(via)))
    if ui:
        f.ctl_byte.UIcByte()
        f.pid_byte.text()
        f.payload = bytearray(info)
    else:
        f.ctl_byte.SABMcByte()
    for i in range(hbits):
        f.via_calls[i].c_bit = True
    f.encode_ax25frame(digi=bool(hbits))
    if not rx:
        return f
    g = AX25Frame()
    g.decode_ax25frame(bytes(f.data_bytes))
    g.axip_add = axip or ('', 0)
    return g


class GuardCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock(T0)
        self.g = OwnCallGuard(self.clock)
        self.g.register('test', lambda: list(OWN))
        self.measure()
        self.clock.add(121)                      # after the startup grace (A2)

    def measure(self, **cfg):
        base = {'measure': True}
        base.update(cfg)
        self.g.apply_cfg(base)

    def seen(self):
        return {e['call'] + '|' + e['path']: e for e in self.g.snapshot()['seen']}


class TestRx(GuardCase):
    def test_t1_q1_direct(self):
        self.g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        ent = self.seen()['MD2SAW-7|p3|direct']
        self.assertEqual((ent['kind'], ent['level'], ent['n']), ('direct', 'strong', 1))

    def test_t2_t4_echo_over_digi_and_wide(self):
        self.g.tx(frame('MD2SAW-7', rx=False), 3)
        self.clock.add(5)
        self.g.rx(frame('MD2SAW-7', via=['MD1DIG'], hbits=1), 3, 'KISSTCP')
        self.g.tx(frame('MD2SAW-7', 'APRS', via=['WIDE1-1', 'WIDE2-2'], info=b'bake', rx=False), 3)
        self.g.rx(frame('MD2SAW-7', 'APRS', via=['MD1DIG', 'WIDE2-1'], hbits=1, info=b'bake'), 3, 'KISSTCP')
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.g.snapshot()['counts']['echo'], 2)

    def test_t3_echo_window_over(self):
        self.g.tx(frame('MD2SAW-7', rx=False), 3)
        self.clock.add(61)
        self.g.rx(frame('MD2SAW-7', via=['MD1DIG'], hbits=1), 3, 'KISSTCP')
        self.assertEqual(self.seen()['MD2SAW-7|p3|MD1DIG']['kind'], 'digi')

    def test_t5_q2_and_t6_q4(self):
        self.g.rx(frame('MD2SAW-7', 'MD5XYZ', via=['MD1DIG'], hbits=1, info=b'hello'), 3, 'KISSTCP')
        self.assertEqual(self.seen()['MD2SAW-7|p3|MD1DIG']['level'], 'strong')
        self.g.rx(frame('MD2SAW', 'MD2SAW-7', ui=False), 3, 'KISSTCP')
        self.assertEqual(self.seen()['MD2SAW|p3|direct']['kind'], 'connect')

    def test_t7_t8_foreign_ssid(self):
        self.measure(warn=False)            # O1 alone (O2 shows the SSID cases as 'check')
        self.g.rx(frame('MD2SAW-9', 'APRS'), 3, 'KISSTCP')
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.g.snapshot()['counts']['skipped_ssid'], 1)
        self.measure(foreign_ssid=True, warn=False)
        self.g.rx(frame('MD2SAW-9', 'APRS'), 3, 'KISSTCP')
        self.assertEqual(self.seen()['MD2SAW-9|p3|direct']['level'], 'weak')

    def test_t9_startup_grace(self):
        g = OwnCallGuard(self.clock, {'measure': True})
        g.register('test', lambda: list(OWN))
        g.refresh()
        self.clock.add(30)
        g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.assertEqual((g.snapshot()['seen'], g.snapshot()['counts']['grace']), ([], 1))

    def test_t10_local_port_types(self):
        for typ in ('INTERN', 'TELNET', 'TNC2-EMU', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL'):
            self.g.rx(frame('MD2SAW-7'), 3, typ)
        self.assertEqual(self.seen(), {})
        self.assertEqual(self.g.snapshot()['counts']['local'], 5)

    def test_t11_shared_port_and_t17_mesh(self):
        self.measure(shared_ports=[3])
        self.g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.g.rx(frame('MD2SAW-7'), 4, 'MESHTASTIC')
        self.assertEqual(self.seen()['MD2SAW-7|p3|direct']['level'], 'weak')
        self.assertEqual(self.seen()['MD2SAW-7|p4|direct']['level'], 'medium')

    def test_t12_t13_t14_known(self):
        self.measure(known=[{'call': 'md2saw-7', 'path': 'p3|MD1DIG'}, {'call': 'MD2SAW', 'until': T0}])
        self.g.rx(frame('MD2SAW-7', 'MD5XYZ', via=['MD1DIG'], hbits=1), 3, 'KISSTCP')
        self.assertEqual(self.g.snapshot()['counts']['known'], 1)
        self.g.rx(frame('MD2SAW-7', 'MD5XYZ', via=['MD3OTH'], hbits=1), 3, 'KISSTCP')
        self.assertIn('MD2SAW-7|p3|MD3OTH', self.seen())
        self.g.rx(frame('MD2SAW'), 3, 'KISSTCP')                         # entry expired
        self.assertIn('MD2SAW|p3|direct', self.seen())

    def test_t15_foreign_call_and_t19_off(self):
        with mock.patch('core.security.own_calls.fingerprint') as fp:
            self.g.rx(frame('MD5XYZ'), 3, 'KISSTCP')
            fp.assert_not_called()
        self.assertNotIn('own_rx', self.g.snapshot()['counts'])
        self.g.apply_cfg({'measure': False})
        self.assertFalse(self.g.on)

    def test_t16_axip_masked_in_log(self):
        with self.assertLogs('PoPT', level='INFO') as logs:
            self.g.rx(frame('MD2SAW-7', axip=('203.0.113.5', 10093)), 5, 'AXIP')
        from cfg.log_helpers import mask_host
        self.assertIn(f"MD2SAW-7|p5|direct|{mask_host('203.0.113.5')}", self.seen())
        self.assertNotIn('203.0.113.5', '\n'.join(logs.output))
        self.assertNotIn('203.0.113.5', repr(self.g.snapshot()))

    def test_t20_log_throttle(self):
        with self.assertLogs('PoPT', level='DEBUG') as logs:
            for _ in range(3):
                self.g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
                self.clock.add(200)
        infos = [r for r in logs.records if r.levelno == logging.INFO]
        self.assertEqual(len(infos), 1)
        self.assertEqual(self.seen()['MD2SAW-7|p3|direct']['n'], 3)

    def test_logs3_throttled_errors_and_no_debug_per_frame(self):
        from core.security import own_calls as oc
        from cfg.log_helpers import Throttle
        with mock.patch.dict(oc._ERR_THROTTLE, {'t': Throttle(3600)}):
            self.g.register('broken2', lambda: (_ for _ in ()).throw(RuntimeError('boom')))
            with self.assertLogs('PoPT', level='DEBUG') as logs:
                for _ in range(5):
                    self.g.refresh()
                    self.g.rx(object(), 3, 'KISSTCP')                    # broken frame: AttributeError
                    self.g.tx(object(), 3)
                    self.g.rx(frame('MD2SAW-7'), 3, 'KISSTCP')          # heard again within the hour
            text = [r.getMessage() for r in logs.records]
        self.assertEqual(sum("'broken2' failed" in t for t in text), 1)
        self.assertEqual(sum('own call RX' in t for t in text), 1)
        self.assertEqual(sum('own call TX' in t for t in text), 1)
        self.assertEqual(sum('heard from a foreign path' in t for t in text), 1)    # F6: no DEBUG in between
        self.assertGreaterEqual(self.g.errors, 15)                                # counting goes on

    def test_t21_providers_and_errors(self):
        def broken():
            raise RuntimeError('boom')
        self.g.register('broken', broken)
        self.assertEqual(self.g.refresh(), 4)
        self.assertEqual(self.g.errors, 1)

        class Cfg:
            def get_stat_CFG_keys(self):
                return ['MD2SAW', 'MD2SAW-7']

            def get_BBS_cfg(self):
                return {'user': 'NOCALL'}

            def get_routing_cfg(self):
                return {'node_call': 'MD4NOD'}

            def get_pipe_CFG(self):
                return {'x': {'pipe_parm_own_call': 'MD2SAW-3'}}
        calls = sorted(c for fnc in popt_providers(Cfg()).values() for c in fnc())
        self.assertEqual(calls, ['MD2SAW', 'MD2SAW-3', 'MD2SAW-7', 'MD4NOD'])

    def test_t22_snapshot_cap(self):
        self.measure(foreign_ssid=True)
        for port in range(250):
            self.g.rx(frame('MD2SAW-7'), port, 'KISSTCP')
        snap = self.g.snapshot()
        self.assertEqual(len(snap['seen']), 200)
        self.assertEqual(snap['seen'][0]['port_id'], 249)               # newest first

    def test_t23_null_and_bad_input(self):
        null = NullSecurity().own_calls
        self.assertFalse(null.on)
        self.assertIsNone(null.rx(None, 1, 'KISSTCP'))
        self.g.rx(object(), 3, 'KISSTCP')
        self.g.tx(object(), 3)
        self.assertEqual(self.g.errors, 2)

    def test_fingerprint_ignores_via(self):
        a = frame('MD2SAW-7', 'APRS', via=['WIDE1-1'], info=b'b', rx=False)
        b = frame('MD2SAW-7', 'APRS', via=['MD1DIG', 'WIDE1-1'], hbits=1, info=b'b')
        c = frame('MD2SAW-7', 'APRS', info=b'other')
        self.assertEqual(fingerprint(a), fingerprint(b))
        self.assertNotEqual(fingerprint(a), fingerprint(c))

    def test_cfg_normalize(self):
        cfg = normalize_guard_cfg({'measure': 1, 'echo_window_s': 5, 'startup_grace_s': 'x',
                                   'shared_ports': [3, '3', 'a'], 'known': [{'call': 'bad-99'}, 'x']})
        self.assertEqual((cfg['measure'], cfg['echo_window_s'], cfg['startup_grace_s'], cfg['shared_ports'],
                          cfg['known']), (True, 10, 120, [3], []))


class TestEngineAndHooks(unittest.TestCase):
    def setUp(self):
        from tests.test_security_core import make_engine
        from core.security.admin import SecurityAdmin
        from core.security.api import SecurityAPI
        self.dir = tempfile.mkdtemp(prefix='popt_sec_')
        self.clock = Clock(T0)
        self.eng = make_engine(self.clock, self.dir)
        self.admin = SecurityAdmin(self.eng)
        self.api = SecurityAPI(self.eng, self.admin)

    def tearDown(self):
        self.eng.store.stop()
        self.eng.f2b.set_enabled(False)
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_default_off_and_switch_on(self):
        self.assertFalse(self.api.own_calls.on)
        self.assertEqual(self.eng.cfg['own_call_guard']['measure'], False)
        self.assertEqual(self.admin.update(save=False, own_call_guard={'measure': True}), [])
        self.assertTrue(self.api.own_calls.on)
        self.assertIn('own_call', self.eng.publish_snapshot())
        self.admin.update(save=False, enabled=False)
        self.assertFalse(self.api.own_calls.on)                          # system off: no measuring

    def test_t24_hooks_in_ax25port(self):
        from ax25.ax25_ports import ax25Port as mod
        oc = mock.Mock(on=False)
        port = mod.AX25Port.__new__(mod.AX25Port)
        port.port_id, port.port_typ = 3, 'KISSTCP'
        fake = mock.Mock(own_calls=oc)
        tx_frame = frame('MD2SAW-7', rx=False)
        with mock.patch.object(mod, 'get_security', return_value=fake), \
                mock.patch.object(mod.AX25Port, '_update_monitor'), \
                mock.patch.object(mod.AX25Port, '_dualPort_monitor_input'), \
                mock.patch.object(mod.AX25Port, '_tx_device'):
            port._mh = mock.Mock()
            port.tx_out(tx_frame)
            oc.tx.assert_not_called()                                     # off: nothing
            oc.on = True
            port.tx_out(tx_frame)
            oc.tx.assert_called_once_with(tx_frame, 3)
        with mock.patch.object(mod, 'get_security', return_value=fake), \
                mock.patch.object(mod.AX25Port, '_set_rx_TXD'), \
                mock.patch.object(mod.AX25Port, '_rx_dualPort_handler', return_value=False), \
                mock.patch.object(mod.AX25Port, '_update_monitor'), \
                mock.patch.object(mod.AX25Port, '_mh_input'), \
                mock.patch.object(mod.AX25Port, 'rx_handler'), \
                mock.patch.object(mod.AX25Port, '_rx_echo'):
            port.tnc_channel = 0
            port._mcast_server = None
            buf = mock.Mock(tnc_channel=0, raw_data=bytes(tx_frame.data_bytes), axip_add=('', 0))
            port._process_rx_buf(buf)
            self.assertEqual(oc.rx.call_count, 1)
            self.assertEqual(oc.rx.call_args[0][1:], (3, 'KISSTCP'))

    def _measure_some(self):
        self.admin.update(save=False, own_call_guard={'measure': True, 'startup_grace_s': 0})
        self.eng.own_calls.register('t', lambda: ['MD2SAW-7'])
        self.eng.own_calls.refresh()
        self.eng.own_calls.rx(frame('MD2SAW-7', axip=('203.0.113.7', 10094)), 5, 'AXIP')
        self.eng.own_calls.rx(frame('MD2SAW-7', 'MD5XYZ', via=['MD1DIG'], hbits=1), 3, 'KISSTCP')

    def _restart(self):
        from tests.test_security_core import make_engine
        self.eng._save(force=True)
        self.eng.store.stop()
        cfg = self.eng.cfg
        self.eng = make_engine(self.clock, self.dir)
        self.eng.apply_cfg(cfg)
        self.eng._load()
        return self.eng.own_calls.snapshot()

    def test_o1b_saved_and_loaded_without_ip(self):
        import os
        self._measure_some()
        self.eng._save(force=True)
        path = os.path.join(self.dir, 'own_call.json')
        with open(path, encoding='utf-8') as f:
            text = f.read()
        self.assertNotIn('203.0.113.7', text)
        snap = self._restart()
        self.assertEqual(snap['counts']['q_digi'], 1)
        self.assertEqual(len(snap['seen']), 2)
        self.eng.own_calls.register('t', lambda: ['MD2SAW-7'])
        self.eng.own_calls.refresh()
        self.eng.own_calls.apply_cfg({'measure': True, 'startup_grace_s': 0}, True)
        self.eng.own_calls.rx(frame('MD2SAW-7', 'MD5XYZ', via=['MD1DIG'], hbits=1), 3, 'KISSTCP')
        ent = [e for e in self.eng.own_calls.snapshot()['seen'] if e['path'] == 'p3|MD1DIG'][0]
        self.assertEqual(ent['n'], 2)                                    # counting goes on after the restart

    def test_o1b_not_saved_when_off(self):
        import os
        self.eng.own_calls.rx(frame('MD2SAW-7'), 3, 'KISSTCP')
        self.eng._save(force=True)
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'own_call.json')))

    def test_o1b_switched_on_later_keeps_old_counts(self):
        import json
        import os
        with open(os.path.join(self.dir, 'own_call.json'), 'w', encoding='utf-8') as f:
            json.dump({'version': 1, 'counts': {'own_rx': 7}, 'seen': []}, f)
        self._measure_some()
        self.eng._save(force=True)                                        # loads first, then writes
        self.assertEqual(self.eng.own_calls.snapshot()['counts']['own_rx'], 9)

    def test_o1b_bad_files(self):
        import os
        path = os.path.join(self.dir, 'own_call.json')
        with open(path, 'w', encoding='utf-8') as f:
            f.write('{not json')
        self._measure_some()
        self.eng._save(force=True)
        self.assertTrue(os.path.exists(path + '.bad'))
        self.assertEqual(self.eng.own_calls.snapshot()['counts']['own_rx'], 2)
        guard = self.eng.own_calls
        with self.assertLogs('PoPT', level='WARNING') as logs:
            guard.load_dict({'counts': 'x'})
            guard.load_dict({'counts': {'a': 'b'}})
        self.assertEqual(len(logs.output), 1)                             # warned once
        self.assertEqual(guard.snapshot()['counts']['own_rx'], 2)

    def test_hook_cost_when_off(self):
        null = NullSecurity().own_calls
        f = frame('MD2SAW-7', rx=False)
        start = time.perf_counter()
        for _ in range(10000):
            if null.on:
                null.tx(f, 3)
        self.assertLess(time.perf_counter() - start, 0.02)


if __name__ == '__main__':
    unittest.main()
