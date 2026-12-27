"""
SECURITY>KOORDINATION-540 SOLL 4 (R72 PRIO 107): "switching off always works" - when a switching GPIO bridge stops
(MQTT off, commands off, gpio_out off, any rebuild, the service's stop) it calls poptGPIO.mqtt_gate.release_all
after its worker is joined, so every running MQTT time ends at once with REST; one audit line per pin with the
fields of DEV-PRP ('mqtt', 'gpio_release', way, pin, why, outcome). SECURITY>WEB-65: no window after the join budget -
stop() closes the bridge first, the worker drops every ON after it (OFF goes through), and an ON that was in set()
when the bridge closed is followed by release_all from the worker ('late'). A read-only bridge releases nothing; a
broken release never stops the end. No paho, no socket, no hardware (a stand-in gate).
"""
import threading
import time
import unittest

from mqtt_client import gpio_bridge as G
from mqtt_client import service as S
from mqtt_client.paho_check import PAHO_OK
from tests.test_mqtt_commands_r72 import CmdAdapter, CmdMqtt
from tests.test_mqtt_gpio_r72 import GPIO_ON, StandInGate, cfg
from tests.test_mqtt_service_r72 import Clock, FakeSecurity, Fresh


class ReleasingGate(StandInGate):
    """ release_all ends what runs: 17 'ok', 23 'busy' while something runs (a set ON starts a time) """
    def __init__(self, outcome=((17, 'ok'), (23, 'busy'))):
        super().__init__()
        self.released = 0
        self.outcome = list(outcome)
        self.running = set()
        self.answers[23] = (True, 'ok')

    def set(self, pin, on):
        result = super().set(pin, on)
        if result[0]:
            (self.running.add if on else self.running.discard)(pin)
        return result

    def release_all(self):
        self.released += 1
        if self.outcome is not None:
            out, self.outcome = self.outcome, None      # the first release ends the times given
            self.running.clear()
            return list(out)
        out = [(pin, 'ok') for pin in sorted(self.running)]
        self.running.clear()
        return out


class BridgeStop(Fresh):
    def test_switching_bridge_releases_after_the_worker_and_logs(self):
        gate = ReleasingGate()
        seen = []
        bridge = G.GpioBridge(gate.pins, gate.set, threaded=True, release_fn=gate.release_all,
                              on_release=lambda out, why: seen.append((out, why)))
        bridge.start()
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING') as logs:
            self.assertEqual(bridge.stop(why='mqtt off'), [(17, 'ok'), (23, 'busy')])
        self.assertIsNone(bridge._thread)
        self.assertEqual(seen, [([(17, 'ok'), (23, 'busy')], 'mqtt off')])
        self.assertIn('pin 23 back to rest (mqtt off: busy)', '\n'.join(logs.output))

    def test_after_stop_on_is_dropped_off_goes_through(self):
        gate = ReleasingGate(outcome=())
        audits = []
        bridge = G.GpioBridge(gate.pins, gate.set, threaded=False, release_fn=gate.release_all,
                              audit=lambda **d: audits.append(d))
        bridge.stop()
        bridge._do(17, True)
        bridge._do(17, False)
        self.assertEqual(gate.calls, [(17, False)], 'no ON reaches the gate after stop')
        self.assertEqual([d['result'] for d in audits], ['not_allowed', 'ok'])

    def test_on_in_set_while_closing_is_ended_by_the_worker(self):
        """ the worker hangs in set(ON) past the join budget; when set returns the pin goes back to REST """
        gate = ReleasingGate(outcome=())
        gate.hold = threading.Event()
        seen = []
        bridge = G.GpioBridge(gate.pins, gate.set, threaded=True, release_fn=gate.release_all,
                              on_release=lambda out, why: seen.append((out, why)))
        bridge.start()
        self.addCleanup(gate.hold.set)
        self.assertTrue(bridge.submit(17, True))
        until = time.monotonic() + 5
        while not gate.calls and time.monotonic() < until:
            time.sleep(0.01)
        self.assertEqual(gate.calls, [(17, True)])
        thread = bridge._thread
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING'):
            self.assertEqual(bridge.stop(timeout=0.05), [], 'nothing runs yet: set has not returned')
            gate.hold.set()                         # the ON arrives now - after the release of stop()
            thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertEqual(gate.running, set(), 'the pin is back at REST')
        self.assertEqual(seen, [([(17, 'ok')], 'late')])
        self.assertEqual(gate.released, 2)

    def test_read_bridge_releases_nothing(self):
        bridge = G.GpioBridge(StandInGate().pins, StandInGate().set, threaded=False)
        self.assertEqual(bridge.stop(), [])

    def test_broken_release_never_stops_the_end(self):
        def boom():
            raise RuntimeError('x')
        bridge = G.GpioBridge(StandInGate().pins, StandInGate().set, threaded=False, release_fn=boom)
        with self.assertLogs('mqtt_client.gpio_bridge', 'ERROR'):
            self.assertEqual(bridge.stop(), [])

    def test_strange_answer_cut(self):
        gate = ReleasingGate(outcome=[(n, 'ok') for n in range(40)])
        bridge = G.GpioBridge(gate.pins, gate.set, threaded=False, release_fn=gate.release_all)
        self.assertEqual(len(bridge.stop()), G.PIN_MAX + 1)


class ServiceReleases(Fresh):
    def make(self, **over):
        CmdAdapter.inbox[:] = []
        self.store = {'c': cfg(**over)}
        self.sec, self.audits = FakeSecurity(), []
        self.sec.audit = lambda service, action, **d: self.audits.append((service, action, d))
        self.gate = ReleasingGate()
        svc = S.MqttService(lambda: self.store['c'], self.sec, call_getter=lambda: 'MD1ABC', adapter_factory=CmdMqtt(),
                            paho_state_fn=lambda: PAHO_OK, clock=Clock(), rand=lambda: 0.5, threaded=False,
                            gpio_fns=(self.gate.pins, self.gate.set, self.gate.release_all))
        svc.start()
        self.addCleanup(svc.stop)
        svc.run_once()
        return svc

    def releases(self):
        return [d for _s, action, d in self.audits if action == 'gpio_release']

    def test_mqtt_off_ends_the_times_with_an_audit_per_pin(self):
        svc = self.make()
        self.store['c'] = cfg(enabled=False)
        svc.reload()
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING'):
            svc.run_once()
        self.assertEqual(self.gate.released, 1)
        self.assertEqual(self.releases(), [{'way': 'mqtt', 'pin': 17, 'why': 'mqtt off', 'outcome': 'ok'},
                                           {'way': 'mqtt', 'pin': 23, 'why': 'mqtt off', 'outcome': 'busy'}])

    def test_why_of_each_way_off(self):
        self.assertEqual(S._rebuild_why(cfg(), cfg(enabled=False)), 'mqtt off')
        self.assertEqual(S._rebuild_why(cfg(), cfg(commands=False)), 'commands off')
        self.assertEqual(S._rebuild_why(cfg(), cfg(entities=dict(GPIO_ON, gpio_out=False))), 'gpio_out off')
        self.assertEqual(S._rebuild_why(cfg(), cfg(host='192.0.2.20')), 'rebuild')

    def test_commands_off_ends_the_times(self):
        svc = self.make()
        self.store['c'] = cfg(commands=False)        # gpio_need 'switch' -> 'read': rebuild
        svc.reload()
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING'):
            svc.run_once()
        self.assertEqual(self.gate.released, 1)
        self.assertEqual({d['why'] for d in self.releases()}, {'commands off'})
        self.assertIsNotNone(svc._gpio, 'gpio_in still read')
        self.store['c'] = cfg(enabled=False)
        svc.reload()
        svc.run_once()
        self.assertEqual(self.gate.released, 1, 'the read bridge releases nothing')

    def test_stop_of_the_service_ends_the_times(self):
        svc = self.make()
        with self.assertLogs('mqtt_client.gpio_bridge', 'WARNING'):
            svc.stop()
        self.assertEqual(self.gate.released, 1)
        self.assertEqual({d['why'] for d in self.releases()}, {'stop'})

    def test_read_only_never_releases(self):
        svc = self.make(commands=False)
        svc.stop()
        self.assertEqual((self.gate.released, self.releases()), (0, []))

    def test_old_two_functions_still_work(self):
        gate = StandInGate()
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), call_getter=lambda: 'MD1ABC', adapter_factory=CmdMqtt(),
                            paho_state_fn=lambda: PAHO_OK, clock=Clock(), threaded=False,
                            gpio_fns=(gate.pins, gate.set))
        svc.start()
        svc.run_once()
        self.assertIsNotNone(svc._gpio)
        svc.stop()

    def test_entities_without_gpio_out(self):
        svc = self.make(entities=dict(GPIO_ON, gpio_out=False))
        svc.stop()
        self.assertEqual(self.gate.released, 0)


if __name__ == '__main__':
    unittest.main()
