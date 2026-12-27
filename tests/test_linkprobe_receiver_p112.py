"""
PRIO 112 (doc/protokolle/linkprobe_lmin.md 3.1, 3.3, 3.4, 5): the receiving side.

Unit cases on core.link_probe.LinkProbe with stand-in connections, and black-box cases on layer 2 with the real
AX25Conn receive path in the two-station simulation (as tests/test_node_conn_matrix_ctext_hold.py): observed is
when exec_cli (C-text/prompt, then the input) is called and what the receiver sends. Calls are free inventions.
"""
import json
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401 - import order (circular imports in PoPT)
from core import link_probe as lpm
from core import link_probe_proto as lp
from core.link_probe import LinkProbe
from tests import test_ax25_l2_two_station_sim as simmod
from tests import test_node_conn_matrix_ctext_hold as matrix

HOLD = 6.0


class Clock:
    def __init__(self):
        self.now = 10000.0

    def __call__(self):
        return self.now


def fake_conn(call='MD1ABC-15', port_id=1, uid='MD2XYZ:MD1ABC-15', incoming=True, via=(), port_typ='KISSSER'):
    conn = SimpleNamespace(to_call_str=call, port_id=port_id, uid=uid, is_incoming_conn=incoming, l3_link=None,
                           via_calls=list(via), sent=[], _popt_handler=None, pipe=None, app_bind=None,
                           _port_cfg={'parm_PortTyp': port_typ})
    conn.send_data = lambda data, gui_echo=True: conn.sent.append(bytes(data))
    return conn


class _Base(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, lpm.FILE_NAME)
        self.audit = []
        p = mock.patch.object(lpm, '_audit', lambda action, call='', **d: self.audit.append((action, call, d)))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(LinkProbe, 'port_hold_s', staticmethod(lambda port_id: HOLD))
        p.start()
        self.addCleanup(p.stop)
        self.blocked = set()
        p = mock.patch.object(LinkProbe, '_call_blocked',
                              staticmethod(lambda conn: LinkProbe._source(conn).split('-')[0] in self.blocked))
        p.start()
        self.addCleanup(p.stop)
        self.lp = LinkProbe(self.path, clock=self.clock)

    def reload(self):
        return LinkProbe(self.path, clock=self.clock)

    def actions(self):
        return [a for a, _c, _d in self.audit]


class TestKnownMeasurer(_Base):
    def test_hold_only_for_exact_address_and_port(self):
        self.lp.known_add('MD1ABC-15', 1, by='sysop')
        self.assertEqual(self.lp.hold(fake_conn()), HOLD)
        for conn in (fake_conn(call='MD1ABC'), fake_conn(call='MD1ABC-14'), fake_conn(port_id=2),
                     fake_conn(incoming=False), fake_conn(uid='NR-12'), fake_conn(uid='LL3'),
                     fake_conn(port_typ='TELNET'), fake_conn(port_typ='INTERN'), fake_conn(port_typ='TNC-EMU-TCP-SRV'),
                     fake_conn(port_typ='')):
            with self.subTest(conn=(conn.to_call_str, conn.port_id, conn.uid, conn.is_incoming_conn)):
                self.assertEqual(self.lp.hold(conn), 0.0)

    def test_only_l2_on_an_own_port(self):
        """ SECURITY>CORE-118 SOLL 1: the same lines over Telnet, a NET/ROM L4 circuit, a pipe go to the CLI """
        self.lp.known_add('MD1ABC-15', 1)
        for conn in (fake_conn(port_typ='TELNET'), fake_conn(uid='NR-12'), fake_conn(uid='LL3')):
            for line in (lp.probe_line('3fa9c1d2'), lp.req_line('MD1ABC', 'MD1ABC-15', 180)):
                with self.subTest(uid=conn.uid, typ=conn._port_cfg, line=line):
                    self.assertEqual(self.lp.first_line(conn, line), '')
        conn = fake_conn()
        conn.pipe = object()
        self.assertEqual(self.lp.first_line(conn, lp.probe_line('3fa9c1d2')), '')
        self.assertEqual(self.lp.requests(), [])
        self.assertTrue(self.lp.first_line(fake_conn(port_typ='AXIP'), lp.probe_line('3fa9c1d2')))

    def test_routing_link_never_held(self):
        self.lp.known_add('MD1ABC-15', 1)
        conn = fake_conn()
        conn.l3_link = object()
        self.assertEqual(self.lp.hold(conn), 0.0)

    def test_block_list_comes_first(self):
        self.lp.known_add('MD1ABC-15', 1)
        self.blocked.add('MD1ABC')
        self.assertEqual(self.lp.hold(fake_conn()), 0.0)
        self.assertEqual(self.lp.first_line(fake_conn(), lp.probe_line('3fa9c1d2')), '')

    def test_own_block_list_before_the_known_list(self):
        """ TW-P112-3: a known measurer blocked for link requests gets no hold, no ACK, no status """
        self.lp.known_add('MD1ABC-15', 1)
        self.assertGreater(self.lp.hold(fake_conn()), 0)              # counter-check
        self.lp._blocked['MD1ABC'] = self.clock.now + lpm.BLOCK_S
        conn = fake_conn()
        self.assertEqual(self.lp.hold(conn), 0.0)
        self.assertEqual(self.lp.first_line(conn, lp.probe_line('3fa9c1d2')), '')
        self.assertEqual(conn.sent, [])
        self.clock.now += lpm.BLOCK_S + 1                              # the block runs out
        self.assertGreater(self.lp.hold(fake_conn()), 0)

    def test_ssid_zero_is_the_plain_call(self):
        self.lp.known_add('MD1ABC-0', 1)
        self.assertEqual(self.lp.known()[0]['call'], 'MD1ABC')
        self.assertEqual(self.lp.hold(fake_conn(call='MD1ABC')), HOLD)

    def test_add_checks(self):
        for call, port in (('M', 1), ('MD1ABC-16', 1), ('md1 abc', 1), ('MD1ABC', -1), ('MD1ABC', True),
                           ('MD1ABC', '1')):
            with self.subTest(call=call, port=port):
                with self.assertRaises(ValueError):
                    self.lp.known_add(call, port)
        self.assertTrue(self.lp.known_add('md1abc-15', 1))
        self.assertFalse(self.lp.known_add('MD1ABC-15', 1))
        self.assertEqual(self.lp.known()[0]['call'], 'MD1ABC-15')

    def test_known_limit(self):
        for i in range(lpm.KNOWN_MAX):
            self.lp.known_add(f'MD1A{i // 10}{i % 10}', 1)
        with self.assertRaises(ValueError):
            self.lp.known_add('MD9ZZZ', 1)

    def test_del_and_audit(self):
        self.lp.known_add('MD1ABC-15', 1, by='MD2XYZ')
        self.assertTrue(self.lp.known_del('MD1ABC-15', 1, by='MD2XYZ'))
        self.assertFalse(self.lp.known_del('MD1ABC-15', 1))
        self.assertEqual(self.actions(), ['linkprobe_known_add', 'linkprobe_known_del'])
        self.assertEqual(self.reload().known(), [])


class TestProbeAnswer(_Base):
    def setUp(self):
        super().setUp()
        self.lp.known_add('MD1ABC-15', 1)

    def _probe(self, conn=None, nonce='3fa9c1d2'):
        conn = conn or fake_conn()
        result = self.lp.first_line(conn, lp.probe_line(nonce))
        return result, conn.sent

    def test_ack_with_status_once_a_minute(self):
        result, sent = self._probe()
        self.assertEqual(result, 'probe')
        fields = lp.parse_ack(sent[0], '3fa9c1d2')
        self.assertTrue(fields['sw'].startswith('PoPT/'))
        result, sent = self._probe(nonce='00000001')
        self.assertEqual(lp.parse_ack(sent[0], '00000001'), {})
        self.clock.now += lpm.STATUS_EVERY_S
        result, sent = self._probe(nonce='00000002')
        self.assertIn('sw', lp.parse_ack(sent[0], '00000002'))

    def test_status_off(self):
        self.lp.status_set(False, by='sysop')
        self.assertEqual(lp.parse_ack(self._probe()[1][0], '3fa9c1d2'), {})
        self.assertFalse(self.reload().status_on())
        self.assertEqual(self.actions()[-1], 'linkprobe_status_set')

    def test_unknown_source_gets_nothing(self):
        for conn in (fake_conn(call='MD1ABC-14'), fake_conn(port_id=2), fake_conn(call='MD3QQQ')):
            with self.subTest(call=conn.to_call_str, port=conn.port_id):
                result, sent = self._probe(conn)
                self.assertEqual((result, sent), ('', []))

    def test_probes_per_minute_per_source(self):
        for i in range(lpm.PROBES_PER_MIN):
            self.assertEqual(self._probe(nonce=f'{i:08x}')[0], 'probe')
        self.assertEqual(self._probe(nonce='0000ffff'), ('', []))
        self.clock.now += 60
        self.assertEqual(self._probe(nonce='0000fffe')[0], 'probe')

    def test_acks_per_minute_per_port(self):
        for i in range(lpm.ACKS_PER_MIN_PORT):
            call = f'MD1A{i // 10}{i % 10}'
            self.lp.known_add(call, 1)
            self.assertEqual(self._probe(fake_conn(call=call), nonce=f'{i:08x}')[0], 'probe')
        self.lp.known_add('MD1ZZZ', 1)
        self.assertEqual(self._probe(fake_conn(call='MD1ZZZ')), ('', []))
        self.lp.known_add('MD1ZZZ', 2)
        self.assertEqual(self._probe(fake_conn(call='MD1ZZZ', port_id=2))[0], 'probe')     # another port

    def test_limits_never_block(self):
        for i in range(lpm.PROBES_PER_MIN * 3):
            self._probe(nonce=f'{i:08x}')
        self.assertEqual(self.lp.blocked(), {})
        self.assertNotIn('linkprobe_request_block', self.actions())

    def test_status_holds_nothing_about_others(self):
        handler = mock.Mock()
        from datetime import datetime, timedelta
        handler.get_stat_timer.return_value = datetime.now() - timedelta(hours=5, minutes=3)
        handler.get_all_ports.return_value = {0: SimpleNamespace(device_is_running=True),
                                              1: SimpleNamespace(device_is_running=False)}
        handler.get_routing_engine.return_value = None
        handler.get_mh.return_value.mh_get_data_fm_call.return_value = SimpleNamespace(pac_n=412, rej_n=3)
        conn = fake_conn()
        conn._popt_handler = handler
        fields = LinkProbe.status_fields(conn)
        self.assertEqual(set(fields), {'sw', 'up', 'ports', 'rx', 'rej'})
        self.assertEqual((fields['up'], fields['ports'], fields['rx'], fields['rej']), (5, '1/2', 412, 3))
        handler.get_mh.return_value.mh_get_data_fm_call.assert_called_with('MD1ABC-15', 1)
        line = lp.ack_line('3fa9c1d2', fields)
        self.assertLessEqual(len(line), lp.LINE_MAX)
        self.assertEqual(lp.parse_ack(line, '3fa9c1d2')['ports'], (1, 2))

    def test_status_with_routing_quality(self):
        handler = mock.Mock()
        handler.get_stat_timer.return_value = None
        handler.get_all_ports.return_value = {}
        handler.get_mh.return_value = None
        engine = handler.get_routing_engine.return_value
        engine.enabled = True
        engine.db.find_best.return_value = (40, object())
        conn = fake_conn()
        conn._popt_handler = handler
        self.assertEqual(LinkProbe.status_fields(conn)['lq'], 40)
        self.assertEqual(engine.db.find_best.call_args[0][0], 'MD1ABC')


class TestRequests(_Base):
    REQ = lp.req_line('MD1ABC', 'MD1ABC-15', 180)

    def _req(self, conn=None, line=None):
        return self.lp.first_line(conn or fake_conn(via=('MD5DIG', 'MD6DIG-2')), line or self.REQ)

    def test_stored_never_accepted(self):
        self.assertEqual(self._req(), 'req')
        reqs = self.lp.requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual((reqs[0]['call'], reqs[0]['port_id'], reqs[0]['digis'], reqs[0]['mess']),
                         ('MD1ABC-15', 1, ['MD6DIG-2', 'MD5DIG'], 180))
        self.assertEqual(self.lp.known(), [])
        self.assertEqual(self.lp.hold(fake_conn()), 0.0)
        self.assertEqual(self.actions(), ['linkprobe_request_in'])
        self.assertEqual(len(self.reload().requests()), 1)

    def test_call_and_test_must_be_the_source(self):
        for line in (lp.req_line('MD1ABD', 'MD1ABC-15', 180), lp.req_line('MD1ABC', 'MD1ABC-14', 180),
                     lp.req_line('MD1ABC', 'MD1ABC', 180)):
            with self.subTest(line=line):
                self.assertEqual(self._req(line=line), 'req')       # a request line, dropped: not to the CLI
        self.assertEqual(self.lp.requests(), [])

    def test_no_request_line_goes_on(self):
        for line in (self.REQ + b'more\r', b'//POPT-LP-REQ 1 call=MD1ABC\r', b'hello\r'):
            with self.subTest(line=line):
                self.assertEqual(self._req(line=line), '')
        self.assertEqual(self.lp.requests(), [])

    def test_repeat_renews(self):
        self._req()
        self.clock.now += 100
        self._req()
        reqs = self.lp.requests()
        self.assertEqual(len(reqs), 1)
        self.assertEqual(reqs[0]['t'], self.clock.now)

    def test_full_list_drops_new(self):
        for i in range(lpm.REQ_MAX):
            call = f'MD1A{i // 10}{i % 10}'
            self.clock.now += 3600 / lpm.REQ_PER_HOUR + 1
            self._req(fake_conn(call=call + '-15'), lp.req_line(call, call + '-15', 180))
        self.assertEqual(len(self.lp.requests()), lpm.REQ_MAX)
        oldest = self.lp.requests()[0]['call']
        self.clock.now += 3600
        self._req()
        calls = [r['call'] for r in self.lp.requests()]
        self.assertNotIn('MD1ABC-15', calls)
        self.assertIn(oldest, calls)

    def test_hourly_limit(self):
        for i in range(lpm.REQ_PER_HOUR):
            call = f'MD1A{i:02d}'
            self._req(fake_conn(call=call + '-15'), lp.req_line(call, call + '-15', 180))
        self._req()
        self.assertEqual(len(self.lp.requests()), lpm.REQ_PER_HOUR)
        self.clock.now += 3600
        self._req()
        self.assertEqual(len(self.lp.requests()), lpm.REQ_PER_HOUR + 1)

    def test_expire_after_seven_days(self):
        self._req()
        self.clock.now += lpm.REQ_TTL_S
        self.assertEqual(self.lp.requests(), [])
        self.assertEqual(self.reload().requests(), [])

    def test_accept(self):
        self._req()
        self.assertIsNone(self.lp.request_accept('MD1ABC-15', 2))        # another port: not this request
        req = self.lp.request_accept('MD1ABC-15', 1, by='MD2XYZ')
        self.assertEqual(req['digis'], ['MD6DIG-2', 'MD5DIG'])
        self.assertEqual([(k['call'], k['port_id']) for k in self.lp.known()], [('MD1ABC-15', 1)])
        self.assertEqual(self.lp.requests(), [])
        self.assertEqual(self.lp.hold(fake_conn()), HOLD)
        self.assertIsNone(self.lp.request_accept('MD1ABC-15'))
        self.assertEqual(self.actions(), ['linkprobe_request_in', 'linkprobe_request_accept'])
        self.assertEqual(self._req(), 'req')        # already known: dropped
        self.assertEqual(self.lp.requests(), [])

    def test_reject_waits_a_day(self):
        self._req()
        self.assertTrue(self.lp.request_reject('MD1ABC-15'))
        self._req()
        self.assertEqual(self.lp.requests(), [])
        self.clock.now += lpm.REJECT_WAIT_S
        self._req()
        self.assertEqual(len(self.lp.requests()), 1)

    def test_block_ninety_days(self):
        self._req()
        self.assertTrue(self.lp.request_block('MD1ABC-15', by='MD2XYZ'))
        self.assertEqual(self.lp.requests(), [])
        self.assertIn('MD1ABC', self.lp.blocked())
        self._req()
        self.assertEqual(self.lp.requests(), [])
        self.assertIn('MD1ABC', self.reload().blocked())
        self.clock.now += lpm.BLOCK_S
        self._req()
        self.assertEqual(len(self.lp.requests()), 1)
        self.assertIn('linkprobe_request_block', self.actions())

    def test_full_block_list_keeps_the_request(self):
        """ SECURITY>CORE-119 KANN: the limit is checked before the request is taken out; expired blocks free room """
        self._req()
        self.lp._blocked.update({f'MD9A{i:02d}': self.clock.now + 10 for i in range(lpm.BLOCKED_MAX)})
        with self.assertRaises(ValueError):
            self.lp.request_block('MD1ABC-15', 1, need_request=True)
        self.assertEqual([r['call'] for r in self.lp.requests()], ['MD1ABC-15'])
        self.clock.now += 11
        self.assertTrue(self.lp.request_block('MD1ABC-15', 1, need_request=True))
        self.assertEqual(self.lp.requests(), [])
        self.assertEqual(list(self.lp.blocked()), ['MD1ABC'])

    def test_unblock(self):
        self.lp.request_block('MD1ABC')
        self.assertTrue(self.lp.unblock('MD1ABC-3'))
        self.assertEqual(self.lp.blocked(), {})
        self._req()
        self.assertEqual(len(self.lp.requests()), 1)


class TestFile(_Base):
    def test_broken_file_kept(self):
        with open(self.path, 'w') as file:
            file.write('{broken')
        with self.assertLogs('PoPT', 'ERROR'):
            store = self.reload()
        self.assertEqual(store.known(), [])
        self.assertTrue(os.path.exists(self.path + '.bad'))

    def test_too_large(self):
        with open(self.path, 'w') as file:
            file.write(' ' * (lpm.FILE_MAX + 1))
        with self.assertLogs('PoPT', 'ERROR'):
            self.reload()

    def test_bad_entries_dropped(self):
        data = dict(v=1, known=[dict(call='MD1ABC-15', port_id=1), dict(call='x y', port_id=1),
                                dict(call='MD1ABD', port_id='1'), 'junk'],
                    requests=[dict(call='MD1ABE-15', port_id=1, digis=['MD5DIG', 'bad digi'], t=self.clock.now,
                                   mess=99999)],
                    blocked={'MD1ABF': self.clock.now + 10, 'MD1ABG-2': self.clock.now + 10, 'MD1ABH': 1},
                    status_on='no')
        with open(self.path, 'w') as file:
            json.dump(data, file)
        store = self.reload()
        self.assertEqual([k['call'] for k in store.known()], ['MD1ABC-15'])
        self.assertEqual(store.requests()[0]['digis'], ['MD5DIG'])
        self.assertEqual(store.requests()[0]['mess'], 0)
        self.assertEqual(list(store.blocked()), ['MD1ABF'])
        self.assertTrue(store.status_on())


# ---- layer 2: the real receive path -----------------------------------------------------------------------
class ProbeSideConn(matrix.NodeSideConn):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.sent = []
        self.discos = 0

    def send_data(self, data, gui_echo=True, **kw):
        self.sent.append(bytes(data))
        return True

    def conn_disco(self):
        self.discos += 1
        return super().conn_disco()


class TestOnLayer2(unittest.TestCase):
    """ B (MD2BBB) receives; A (MD1AAA) calls. The store is the process' one (set_link_probe) """

    def setUp(self):
        self.sim_clock = None
        p = mock.patch.object(LinkProbe, 'port_hold_s', staticmethod(lambda port_id: HOLD))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(LinkProbe, '_call_blocked', staticmethod(lambda conn: False))
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(lpm, '_audit', lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)
        self.store = LinkProbe('', clock=lambda: self.sim.clock.now if getattr(self, 'sim', None) else 1000.0)
        lpm.set_link_probe(self.store)
        self.addCleanup(lpm.set_link_probe, None)

    def _sim(self, known=True):
        if known:
            self.store.known_add('MD1AAA', 0)
        matrix.NodeSideConn.engine = None
        p = mock.patch.object(simmod, 'SimConn', ProbeSideConn)
        p.start()
        self.addCleanup(p.stop)
        self.sim = sim = simmod.Sim(baud=matrix.BAUD)
        sim.__enter__()
        self.addCleanup(sim.__exit__, None, None, None)
        matrix._CLOCK[0] = sim.clock
        self.assertTrue(sim.run_until(lambda: sim.b is not None and sim.b.l3_state_id == 5
                                      and sim.a.l3_state_id == 5))
        self.t_up = sim.clock.now
        return sim

    def _run_for(self, seconds):
        end = self.sim.clock.now + seconds
        self.sim.run_until(lambda: self.sim.clock.now >= end)

    def _send(self, data):
        self.sim.a._tx_buf_l3.append((0xF0, data))

    def test_known_measurer_disc_no_text(self):
        sim = self._sim()
        self._run_for(0.5)
        sim.a.send_DISC_ctlBuf()
        self._run_for(HOLD + 2)
        self.assertEqual((sim.b.cli_calls, sim.b.sent), ([], []))

    def test_probe_gets_ack_and_stays_quiet(self):
        sim = self._sim()
        self._send(lp.probe_line('3fa9c1d2'))
        self.assertTrue(sim.run_until(lambda: sim.b.sent, max_ticks=2000))
        self.assertIsNotNone(lp.parse_ack(sim.b.sent[0], '3fa9c1d2'))
        self._send(b'more\r')
        self._run_for(HOLD + 5)
        self.assertEqual(sim.b.cli_calls, [])                   # no C-text, no input to the CLI
        self.assertEqual(len(sim.b.sent), 1)
        self.assertEqual(sim.b.discos, 0)
        self._run_for(lpm.QUIET_MAX_S)
        self.assertEqual(sim.b.discos, 1)                       # the receiver ends a link left open

    def test_person_with_that_ssid_gets_text_then_input(self):
        sim = self._sim()
        self._send(b'N\r')
        sim.run_until(lambda: len(sim.b.cli_calls) >= 2 or sim.clock.now > self.t_up + HOLD + 2)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', b'N\r'])

    def test_known_no_frame_text_after_hold(self):
        sim = self._sim()
        self._run_for(HOLD + 1)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])

    def test_unknown_gets_text_at_once(self):
        sim = self._sim(known=False)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])

    def test_unknown_probe_goes_to_the_cli(self):
        sim = self._sim(known=False)
        self._send(lp.probe_line('3fa9c1d2'))
        sim.run_until(lambda: len(sim.b.cli_calls) >= 2, max_ticks=3000)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', lp.probe_line('3fa9c1d2')])
        self.assertEqual(sim.b.sent, [])

    def test_request_as_first_line_is_taken(self):
        sim = self._sim(known=False)
        req = lp.req_line('MD1AAA', 'MD1AAA', 180)
        self._send(req)
        self._run_for(HOLD)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b''])     # the C-text only, not the line
        self.assertEqual([r['call'] for r in self.store.requests()], ['MD1AAA'])

    def test_request_as_second_line_goes_to_the_cli(self):
        sim = self._sim(known=False)
        req = lp.req_line('MD1AAA', 'MD1AAA', 180)
        self._send(b'hello\r')
        sim.run_until(lambda: len(sim.b.cli_calls) >= 2, max_ticks=3000)
        self._send(req)
        sim.run_until(lambda: len(sim.b.cli_calls) >= 3, max_ticks=3000)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', b'hello\r', req])
        self.assertEqual(self.store.requests(), [])

    def test_request_after_the_window_goes_to_the_cli(self):
        sim = self._sim(known=False)
        self._run_for(HOLD + 1)
        req = lp.req_line('MD1AAA', 'MD1AAA', 180)
        self._send(req)
        sim.run_until(lambda: len(sim.b.cli_calls) >= 2, max_ticks=3000)
        self.assertEqual([inp for _t, inp in sim.b.cli_calls], [b'', req])
        self.assertEqual(self.store.requests(), [])


if __name__ == '__main__':
    unittest.main()
