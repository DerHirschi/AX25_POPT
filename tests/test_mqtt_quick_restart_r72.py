"""
SECURITY>KOORDINATION-540 K6 (R72 PRIO 107): a quick off / on. stop() waits for the link thread only JOIN_S; when the
thread hangs longer (a slow broker in a loop call) and start() comes at once, the thread ending later must not close
the link the new start built, and the old link must still be closed. No paho, no socket (FakeMqtt, a loop that waits).
"""
import threading
import time
import unittest

from mqtt_client import service as S
from mqtt_client.paho_check import PAHO_OK
from tests.test_mqtt_service_r72 import FakeAdapter, FakeMqtt, FakeSecurity, Fresh, cfg


class SlowAdapter(FakeAdapter):
    """ loop() waits while the gate is closed (the first adapter only) """
    gate = None

    def loop(self, timeout):
        if self.gate is not None:
            self.inside.set()
            self.gate.wait(5)
        return super().loop(timeout)


class SlowMqtt(FakeMqtt):
    def __init__(self):
        super().__init__()
        self.gate = threading.Event()
        self.inside = threading.Event()

    def __call__(self, client_id):
        self.log.append(('new', client_id))
        adapter = SlowAdapter(self.plan, self.log)
        if not self.adapters:
            adapter.gate, adapter.inside = self.gate, self.inside
        self.adapters.append(adapter)
        return adapter


class QuickRestartTest(Fresh):
    def wait_for(self, cond, what):
        until = time.monotonic() + 5
        while not cond():
            if time.monotonic() > until:
                self.fail(what)
            time.sleep(0.01)

    def test_old_thread_does_not_close_the_new_link(self):
        fake = SlowMqtt()
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), call_getter=lambda: 'MD1ABC', adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, threaded=True)
        self.addCleanup(svc.stop, 1)
        self.addCleanup(fake.gate.set)
        svc.start()
        self.wait_for(lambda: fake.calls('connect'), 'no connect')
        svc._wake.set()                         # the next turn goes into loop() at once
        self.assertTrue(fake.inside.wait(5), 'the thread never reached loop()')
        old_link = svc._link
        svc.stop(timeout=0.05)                  # the thread hangs in loop(): the join budget runs out
        svc.start()                             # at once on again
        new_link = svc._link
        self.assertIsNotNone(new_link)
        self.assertIsNot(new_link, old_link)
        self.assertEqual(len(fake.calls('disconnect')), 1, 'start closes the link the old thread left')
        fake.gate.set()                         # the old thread ends now
        self.wait_for(lambda: len(fake.adapters) >= 2 and fake.adapters[1].up, 'new link not up')
        time.sleep(0.1)
        self.assertIs(svc._link, new_link, 'the ending old thread closed the new link')
        self.assertEqual(len(fake.calls('disconnect')), 1)
        self.assertNotEqual(svc.status()['state'], S.STATE_OFF)

    def test_stop_with_a_hanging_thread_still_closes(self):
        fake = SlowMqtt()
        svc = S.MqttService(lambda: cfg(), FakeSecurity(), call_getter=lambda: 'MD1ABC', adapter_factory=fake,
                            paho_state_fn=lambda: PAHO_OK, threaded=True)
        self.addCleanup(fake.gate.set)
        svc.start()
        self.wait_for(lambda: fake.calls('connect'), 'no connect')
        svc._wake.set()                         # the next turn goes into loop() at once
        self.assertTrue(fake.inside.wait(5), 'the thread never reached loop()')
        thread = svc._thread
        svc.stop(timeout=0.05)
        fake.gate.set()
        thread.join(5)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(svc._link)
        self.assertEqual(len(fake.calls('disconnect')), 1)


if __name__ == '__main__':
    unittest.main()
