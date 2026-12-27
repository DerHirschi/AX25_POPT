"""
PRIO 106 step 4: the client object of the operator (prp/prp_gpio/client.py, PRP_GPIO.md sections 7/11):
order of requests, collected SET, results per pin, no answer, path limit, polling limits, layout cache, names
cleaned (T4), unknown types and LAYOUT_CHANGED - against the real service on a fake GPIO side; once over two
real PRP-UI hubs.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from prp.prp_gpio import client as C
from prp.prp_gpio import proto as P
from prp.prp_gpio.server import GpioService
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore
from prp_gpio_fake import FakeAudit, FakeGpio, FakeRights

OP, PI = 'MD1OPR', 'MD2PI'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class LoopHub:
    """ request() hands the data to the service at once; deliver() answers like the hub thread later """

    def __init__(self, service):
        self.service = service
        self.sent = []
        self.open = None
        self.drop = False
        self.refuse = False

    def request(self, own, peer, port_id, service_id, data, on_done, vias=()):
        if self.refuse or self.open is not None:
            return False
        self.sent.append(P.decode_request(data)[0])
        self.open = (data, on_done)
        return True

    def busy(self, peer):
        return self.open is not None

    def deliver(self, answer=None):
        data, on_done = self.open
        self.open = None
        if self.drop:
            on_done(False, None)
        else:
            on_done(True, answer if answer is not None else self.service.handle(OP, data, {'digis': 0}))

    def run(self, cli, rounds=10):
        for _ in range(rounds):
            if self.open is None:
                cli.tick()
                if self.open is None:
                    break
            self.deliver()
        cli.tick()


class ClientTest(unittest.TestCase):
    def setUp(self):
        self.gpio = FakeGpio()
        self.clock = Clock()
        self.svc = GpioService(lambda: self.gpio, FakeRights({OP: {'gpio_read', 'gpio_set'}}), FakeAudit(),
                               clock=self.clock)
        self.hub = LoopHub(self.svc)
        self.cache = {}
        self.cli = C.GpioClient(self.hub, OP, PI, 0, clock=self.clock, layouts=self.cache)

    def pin(self, bcm):
        return next(r for r in self.cli.rows()['pins'] if r['bcm'] == bcm)

    def test_refresh_list_read_sens(self):
        self.assertTrue(self.cli.refresh())
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [P.T_LIST, P.T_READ, P.T_SENS])
        rows = self.cli.rows()
        self.assertEqual((rows['svc_ver'], rows['layout'], rows['error'], len(rows['pins'])), (1, True, '', 40))
        p17, p22, p4 = self.pin(17), self.pin(22), self.pin(4)
        self.assertEqual((p17['phys'], p17['name'], p17['settable'], p17['max_on_s'], p17['level']),
                         (11, 'Relais', True, 3600, False))
        self.assertEqual((p22['name'], p22['level'], p22['max_pulse_ms']), ('Lüfter', True, 0))
        self.assertEqual((p4['readable'], p4['out'], p4['settable'], p4['bus']), (True, False, False, '1-Wire'))
        self.assertEqual(p4['sensors'], [{'kind': 1, 'name': '1-Wire', 'what': 'temp', 'stale': False,
                                          'value': 21.5}])
        self.assertEqual(rows['head_sensors'][0]['value'], 48.0)
        self.assertTrue(rows['head_sensors'][0]['stale'])
        self.assertIsNone(self.pin(5)['level'])                     # not readable: unknown
        self.assertEqual([r['kind'] for r in rows['pins'][:2]], ['3V3', '5V'])

    def test_layout_cached_and_unchanged(self):
        self.cli.refresh()
        self.hub.run(self.cli)
        again = C.GpioClient(self.hub, OP, PI, 0, clock=self.clock, layouts=self.cache)
        self.hub.sent.clear()
        again.refresh()
        self.hub.run(again)
        self.assertEqual(self.hub.sent, [P.T_READ, P.T_SENS])       # layout known: no LIST

    def test_layout_changed_asks_list(self):
        self.cli.refresh()
        self.hub.run(self.cli)
        self.gpio.lay = self.gpio.lay._replace(names=((17, 'Pumpe'),))
        self.hub.sent.clear()
        self.clock.now += 20
        self.cli.refresh()
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent[:2], [P.T_READ, P.T_LIST])
        self.assertEqual(self.pin(17)['name'], 'Pumpe')

    def test_set_collected_and_confirmed(self):
        self.cli.refresh()
        self.hub.deliver()                                          # LIST answered, READ about to go
        self.cli.tick()
        self.cli.set_pin(17, 1, 600)
        self.cli.set_pin(22, 1, 0)
        self.cli.set_pin(17, 1, 300)                                # replaces the first value for 17
        self.assertEqual(self.pin(17)['pending'], 'sent')
        self.hub.run(self.cli)
        sets = [t for t in self.hub.sent if t == P.T_SET]
        self.assertEqual(len(sets), 1)
        self.assertEqual(self.gpio.writes[0][:3], (17, 1, 300))
        self.assertEqual((self.pin(17)['pending'], self.pin(22)['pending']), ('confirmed', 'confirmed'))

    def test_refused_and_too_many(self):
        self.cli.set_pin(17, 1, 0)                                  # no time: TOO_LONG at the Pi
        self.hub.run(self.cli)
        self.assertEqual(self.pin(17)['pending'], 'refused:TOO_LONG')
        self.assertEqual(self.gpio.writes, [])
        self.clock.now += 20
        self.cli.refresh()                                          # a request is open: SETs are collected
        for pin in range(8):
            self.assertTrue(self.cli.set_pin(pin, 1, 1))
        self.assertFalse(self.cli.set_pin(20, 1, 1))                # at most 8 entries in one SET

    def test_discard_drops_unsent_sends_nothing(self):
        """ KOORDINATION R72: the window's "Pending (n) / Discard" - collected SET entries and queued PULSEs go,
        nothing leaves; the request already out is not touched """
        self.cli.refresh()                                          # LIST is out: clicks are collected
        self.cli.set_pin(17, 1, 600)
        self.cli.set_pin(22, 1, 60)
        self.cli.pulse(27, 200)
        self.assertEqual(self.cli.rows()['wanted'], 3)
        self.assertEqual(self.pin(17)['pending'], 'sent')
        self.assertEqual(self.cli.discard(), 3)
        rows = self.cli.rows()
        self.assertEqual((rows['wanted'], self.pin(17)['pending'], self.pin(27)['pending']), (0, '', ''))
        self.hub.run(self.cli)
        self.assertNotIn(P.T_SET, self.hub.sent)
        self.assertNotIn(P.T_PULSE, self.hub.sent)
        self.assertEqual(self.hub.sent, [P.T_LIST, P.T_READ, P.T_SENS])   # the refresh still runs
        self.assertEqual(self.gpio.writes, [])
        self.assertEqual(self.gpio.pulses, [])
        self.assertEqual(self.cli.discard(), 0)                     # nothing left: nothing to drop

    def test_discard_keeps_the_open_request(self):
        self.cli.set_pin(17, 1, 600)                                # goes out at once
        self.assertEqual(self.hub.sent, [P.T_SET])
        self.cli.set_pin(17, 0, 0)                                  # collected behind the open SET
        self.assertEqual(self.cli.discard(), 1)
        self.assertEqual(self.pin(17)['pending'], 'sent')           # the open SET still carries pin 17
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [P.T_SET])
        self.assertEqual([w[:3] for w in self.gpio.writes], [(17, 1, 600)])
        self.assertEqual(self.pin(17)['pending'], 'confirmed')

    def test_no_answer_unconfirmed(self):
        self.hub.drop = True
        self.cli.pulse(17, 100)
        self.hub.run(self.cli)
        self.assertEqual((self.pin(17)['pending'], self.cli.rows()['error']), ('unconfirmed', C.E_NO_ANSWER))

    def test_status_refusal_per_pin(self):
        self.svc._has_right = FakeRights({OP: {'gpio_read'}})
        self.cli.set_pin(17, 1, 60)
        self.hub.run(self.cli)
        self.assertEqual(self.pin(17)['pending'], 'refused:NO_SET_RIGHT')
        self.assertEqual(self.cli.rows()['error'], 'NO_SET_RIGHT')

    def test_path_too_long_sends_nothing(self):
        cli = C.GpioClient(self.hub, OP, PI, 0, vias=('MD7A', 'MD7B', 'MD7C'), clock=self.clock)
        cli.set_pin(17, 1, 60)
        self.assertEqual(self.hub.sent, [])
        self.assertEqual((cli.rows()['error'], next(r for r in cli.rows()['pins'] if r['bcm'] == 17)['pending']),
                         (C.E_PATH, 'refused:path_too_long'))
        ok = C.GpioClient(self.hub, OP, PI, 0, vias=('MD7A', 'MD7B'), clock=self.clock)
        ok.refresh()
        self.assertEqual(self.hub.sent, [P.T_LIST])                 # counter-check: 2 digis go

    def test_no_key(self):
        self.hub.refuse = True
        self.cli.refresh()
        self.assertEqual(self.cli.rows()['error'], C.E_NO_KEY)

    def test_manual_refresh_at_most_every_10_s(self):
        self.assertTrue(self.cli.refresh())
        self.assertFalse(self.cli.refresh())
        self.clock.now += 10
        self.assertTrue(self.cli.refresh())

    def test_interval(self):
        self.assertFalse(self.cli.set_interval(1))                  # 5 min is the minimum
        self.cli.refresh()
        self.hub.run(self.cli)
        self.hub.sent.clear()
        self.clock.now += 3600
        self.cli.tick()
        self.assertEqual(self.hub.sent, [])                         # off from the factory
        self.assertTrue(self.cli.set_interval(5))
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [P.T_READ, P.T_SENS])
        self.hub.sent.clear()
        self.clock.now += 299
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [])
        self.clock.now += 1
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [P.T_READ, P.T_SENS])

    def test_names_cleaned_and_cut(self):
        """ T4 (SECURITY>PRP-74 SOLL 4): foreign names reach the GUI visible and short; counter-check """
        body = bytearray(P.layout_body(self.gpio.lay._replace(names=())))
        for pin, raw in ((17, 'a\x1b[2Jb'.encode()), (22, 'x‮y'.encode()), (4, 'Tür'.encode()),
                         (27, b'ABCDEFGHIJKLMNOP')):
            body += bytes((pin, len(raw))) + raw
        self.cli.refresh()
        self.hub.deliver(P.ans_list(P.ST_OK, 5, bytes(body)))
        rows = self.cli.rows()
        names = {r['bcm']: r['name'] for r in rows['pins'] if r['bcm'] in (17, 22, 4, 27)}
        self.assertNotIn('\x1b', names[17])
        self.assertTrue(names[17].startswith('a␛'))
        self.assertIn('\\u202e', names[22])
        self.assertEqual(names[4], 'Tür')
        self.assertEqual(names[27], 'ABCDEFGHIJKL')

    def test_names_one_line(self):
        """ TESTWACHE T4 find: CR, LF and TAB in a name never break or move the label """
        for raw, shown in (('Licht\rAUS', 'Licht\\x0dAUS'), ('Licht\nAUS', 'Licht\\x0aAUS'),
                           ('a\r\nb', 'a\\x0d\\x0ab'), ('a\tb', 'a\\x09b'), ('Tür 1', 'Tür 1')):
            with self.subTest(raw=raw):
                name = C.show_name(raw)
                self.assertEqual(name, shown[:C.NAME_SHOW])
                self.assertFalse(set(name) & {'\r', '\n', '\t'})
        from prp.prp_shell.client import clean_output
        self.assertEqual(clean_output('a\rb'), 'a\nb')                   # the shell output keeps its lines

    def test_unknown_type_not_used_again(self):
        self.cli.refresh()
        self.hub.deliver()                                          # LIST
        self.cli.tick()
        self.hub.deliver(bytes((P.T_READ | P.ANSWER, P.ST_UNKNOWN_TYPE)))
        self.cli.tick()
        self.hub.deliver()                                          # SENS
        self.hub.sent.clear()
        self.clock.now += 20
        self.cli.refresh()
        self.hub.run(self.cli)
        self.assertEqual(self.hub.sent, [P.T_SENS])

    def test_unknown_type_set_not_left_sent(self):
        """ R72 bug hunt C4: SET to a peer that answered UNKNOWN_TYPE for SET: the next SET is not sent, and its
        pin shows the refusal instead of 'sent' for ever """
        self.cli.set_pin(17, 1, 60)
        self.hub.deliver(bytes((P.T_SET | P.ANSWER, P.ST_UNKNOWN_TYPE)))
        self.cli.tick()
        self.hub.sent.clear()
        self.cli.set_pin(17, 0, 60)
        self.hub.run(self.cli)
        self.assertNotIn(P.T_SET, self.hub.sent)
        self.assertEqual(self.pin(17)['pending'], 'refused:UNKNOWN_TYPE')

    def test_newer_value_keeps_sent(self):
        """ C5: SET 17=1 is open, 17=0 is clicked: the answer to 17=1 does not show 17 'confirmed' while 17=0 is
        not sent yet; after its own answer it is """
        self.cli.set_pin(17, 1, 600)
        self.cli.set_pin(17, 0, 0)                                  # collected behind the open SET
        self.hub.deliver()
        self.cli.rows()                                             # the answer is taken here
        self.assertEqual(self.pin(17)['pending'], 'sent')
        self.cli.tick()                                             # 17=0 goes out
        self.hub.deliver()
        self.cli.tick()
        self.assertEqual(self.pin(17)['pending'], 'confirmed')
        self.assertEqual([w[:2] for w in self.gpio.writes], [(17, 1), (17, 0)])

    def test_set_after_pulse_keeps_the_click_order(self):
        """ C6: while a READ is open, pulse(17) and then set(17, 1): the Pi gets PULSE first, then SET """
        self.cli.refresh()                                          # LIST open
        self.cli.pulse(17, 200)
        self.cli.set_pin(17, 1, 60)
        self.hub.run(self.cli)
        writes = [t for t in self.hub.sent if t in (P.T_SET, P.T_PULSE)]
        self.assertEqual(writes, [P.T_PULSE, P.T_SET])
        # SETs clicked before a pulse still go before it
        self.hub.sent.clear()
        self.clock.now += 20
        self.cli.refresh()
        self.cli.set_pin(22, 1, 60)
        self.cli.pulse(27, 200)
        self.hub.run(self.cli)
        self.assertEqual([t for t in self.hub.sent if t in (P.T_SET, P.T_PULSE)], [P.T_SET, P.T_PULSE])

    def test_peer_busy_waits_instead_of_dropping(self):
        """ C7: another request to the peer is open (a closed window's): the new client's ops wait, none is
        dropped as busy; they go out once the peer is free """
        self.hub.open = (b'', lambda ok, ans: None)                 # the old client's request
        self.cli.refresh()
        self.cli.set_pin(17, 1, 60)
        self.cli.tick()
        self.assertEqual(self.hub.sent, [])
        self.assertEqual(self.pin(17)['pending'], 'sent')
        self.assertEqual(self.cli.rows()['error'], C.E_BUSY_PEER)
        self.hub.open = None
        self.hub.run(self.cli)
        self.assertEqual(sorted(self.hub.sent), sorted([P.T_LIST, P.T_SET, P.T_READ, P.T_SENS]))
        self.assertEqual(self.pin(17)['pending'], 'confirmed')

    def test_bad_answer(self):
        self.cli.refresh()
        self.hub.deliver(b'\x99')
        self.assertEqual(self.cli.rows()['error'], C.E_BAD_ANSWER)

    def test_answer_only_taken_in_tick_or_rows(self):
        """ on_done comes with the hub lock held: it must not take the client lock or call the hub """
        self.cli.refresh()
        data, on_done = self.hub.open
        self.hub.open = None
        with mock.patch.object(self.cli, '_lock') as lock:
            on_done(True, self.svc.handle(OP, data, {}))
            lock.__enter__.assert_not_called()
        self.assertEqual(self.hub.sent, [P.T_LIST])
        self.cli.tick()
        self.assertEqual(self.hub.sent, [P.T_LIST, P.T_READ])


class OverHubTest(unittest.TestCase):
    """ the client against the service over two real PRP-UI hubs on a simulated channel """

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.clock = Clock()
        self.air = []
        key = bytes(range(16))
        self.op_hub = self._hub('op', OP, PI, key)
        self.pi_hub = self._hub('pi', PI, OP, key)
        self.gpio = FakeGpio()
        svc = GpioService(lambda: self.gpio, FakeRights({OP: {'gpio_read', 'gpio_set'}}), FakeAudit(),
                          clock=self.clock)
        self.pi_hub.register_service(P.SERVICE_ID, P.SERVICE_NAME, svc.handle, max_digis=P.MAX_DIGIS)
        self.cli = C.GpioClient(self.op_hub, OP, PI, 0, clock=self.clock)

    def _hub(self, name, own, peer, key):
        store = UISigStore(os.path.join(self.dir, name + '.json'), clock=self.clock, security=lambda: mock.Mock())
        store.set_key(own, peer, key)
        return PRPDatagramHub(store, lambda *f, _n=name: self.air.append((_n,) + f), lambda port: 100.0,
                              enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'}, clock=self.clock,
                              rng=lambda: 0.0)

    def _run(self, rounds=12):
        for _ in range(rounds):
            self.cli.tick()
            for hub in (self.op_hub, self.pi_hub):
                hub.process()
            while self.air:
                src, _port, own, peer, vias, info = self.air.pop(0)
                dst = self.pi_hub if src == 'op' else self.op_hub
                dst.rx(0, {'pid_hex': '0xf0', 'payload': info, 'from_call_str': own, 'to_call_str': peer,
                           'via_calls_str_c_bit': [(c, True) for c in vias], 'axip_add': ('', 0)})
            self.clock.now += 5

    def test_refresh_and_switch(self):
        self.cli.refresh()
        self._run()
        rows = self.cli.rows()
        self.assertEqual(rows['error'], '')
        self.assertTrue(next(r for r in rows['pins'] if r['bcm'] == 22)['level'])
        self.cli.set_pin(17, 1, 120)
        self._run()
        self.assertEqual(next(r for r in self.cli.rows()['pins'] if r['bcm'] == 17)['pending'], 'confirmed')
        self.assertEqual(self.gpio.writes, [(17, 1, 120, OP, 'ui')])


if __name__ == '__main__':
    unittest.main()
