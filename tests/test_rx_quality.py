""" Receive quality from Dire Wolf's level lines (doc/protokolle/DW_EMPFANGSGUETE.md sections 3-5, 8).
    Lines are synthetic, built after the shapes of the spec; calls MD<n>xxx. """
import unittest

from core.ext_process import rx_quality as rq

HIGH = rq.LEVEL_HIGH_LINES
L_FX = 'MD1ABC audio level = 52(25/26)   FX.25   20000+___'
L_PLAIN = 'MD1ABC audio level = 48(23/24)    _|||||___'
R_DIRECT = '[0.2] MD1ABC>MD1DEF:(I cmd, n(s)=1, n(r)=0, p=0, pid=0xf0)<payload 36>'


def run(lines, **kw):
    got = []
    m = rq.RxMatcher(got.append, **kw)
    for i, line in enumerate(lines):
        m.feed(line, float(i))
    return got, m


class ParseLevel(unittest.TestCase):
    def test_fx25_and_plain(self):
        self.assertEqual(rq.parse_level(L_FX), ('MD1ABC', 52, 25, 26, rq.FEC_FX25, '20000+___'))
        self.assertEqual(rq.parse_level(L_PLAIN), ('MD1ABC', 48, 23, 24, rq.FEC_PLAIN, '_|||||___'))
        self.assertEqual(rq.parse_level('MD1ABC-12 audio level = 7(3/4)   FX.25   |0000____')[0], 'MD1ABC-12')

    def test_field_shapes_of_the_spec(self):
        fx, plain = '   FX.25   ', '    '
        for sep, field in ((fx, '00000____'), (fx, '20000+___'), (fx, '|0000____'), (fx, '000007___'),
                           (fx, '+1____'), (fx, '1|2+___'), (plain, '_|||||___'), (plain, '||||||___'),
                           (plain, ':||.||___'), (plain, '|'), (fx, '0' * 16), ('   IL2P   ', '3_')):
            self.assertIsNotNone(rq.parse_level(f'MD1ABC audio level = 50(20/21){sep}{field}'), field)

    def test_no_match(self):
        bad = [
            'MD1ABC audio level = 50(20/21)  FX.25   00000____',         # 2 spaces before FX.25
            'MD1ABC audio level = 50(20/21)   _|||||___',               # 3 spaces without FX.25
            'MD1ABC audio level = 1000(20/21)    _|||||___',            # level > 999
            'MD1ABC audio level = ５0(20/21)    _|||||___',              # non-ASCII digit
            'MD1ABC audio level = 50(20/21)    _||||||||||||||||',      # 17 characters
            'MD1ABC audio level = 50(20/21)   IL2P  0____',              # 2 spaces after IL2P
            'Digipeater audio level = 50(20/21)    _|||||___',           # no name
            'Digipeater WIDE2 (probably) audio level = 50(20/21)    _|||___',
            'md1abc audio level = 50(20/21)    _|||||___',              # lower case call
            'MD1ABC audio level = 50(20/21)    ',                        # empty field
        ]
        for line in bad:
            self.assertIsNone(rq.parse_level(line), line)

    def test_field_not_understood_keeps_the_level(self):
        """ spec 3.1: a character outside '|:._0-9+' gives the level without a FEC sample """
        for field in ('_||x||___', '00000d___', '0-0'):
            self.assertEqual(rq.parse_level(f'MD1ABC audio level = 50(20/21)   FX.25   {field}'),
                             ('MD1ABC', 50, 20, 21, None, ''), field)
        got, m = run(['MD1ABC audio level = 50(20/21)    _||x||___', R_DIRECT])
        self.assertEqual((got[0].level, got[0].fec), (50, None))
        self.assertEqual(m.stats['bad_field'], 1)

    def test_il2p(self):
        self.assertEqual(rq.parse_level('MD1ABC audio level = 61(30/31)   IL2P   2_')[4], rq.FEC_IL2P)

    def test_digipeater_forms(self):
        self.assertEqual(rq.parse_level_ex('Digipeater MD1GHI audio level = 50(20/21)   FX.25   00000____'),
                         ('MD1GHI', 50, 20, 21, rq.FEC_FX25, '00000____', 'MD1GHI', False))
        self.assertEqual(rq.parse_level_ex('Digipeater WIDE2 (probably MD1GHI-3) audio level = 44(20/21)    |___'),
                         ('MD1GHI-3', 44, 20, 21, rq.FEC_PLAIN, '|___', 'WIDE2', False))

    def test_conf_fec_transmit(self):
        from core.ext_process.direwolf_gen import parse_conf
        info = parse_conf('FX25TX 16\nCHANNEL 1\nIL2PTX 0\nCHANNEL 2\nFX25TX\nIL2PTX x\n')
        self.assertEqual((info.fx25tx, info.il2ptx), ({0: 16}, {1: 0}))     # no number: not known

    def test_field_counts(self):
        self.assertEqual(rq.field_counts('20:0.+|_'), {'len': 8, 'none': 1, 'bar': 1, 'colon': 1, 'dot': 1,
                                                       'plus': 1, 'digit': 3, 'fixed': 12})

    def test_rx_line(self):
        self.assertEqual(rq.parse_rx(R_DIRECT)[:4], (0, 2, 'MD1ABC', 'MD1DEF'))
        rx = rq.parse_rx('[0.3] MD1ABC>MD1DEF,MD1GHI*,MD1JKL-6:<payload 91>')
        self.assertEqual(rx[4], ('MD1GHI*', 'MD1JKL-6'))
        self.assertTrue(rx[5])
        for line in ('[0L] MD1ABC>MD1DEF:(UI cmd, p=1)<payload 95>', '[ig] MD1ABC>MD1DEF:<payload 85>',
                     '[0H] MD1ABC>MD1DEF,MD1GHI*:(RR res, n(r)=2, f=0)<payload 0>'):
            self.assertIsNone(rq.parse_rx(line), line)


class Matching(unittest.TestCase):
    def test_level_then_rx(self):
        got, m = run([L_FX, R_DIRECT])
        self.assertEqual(len(got), 1)
        s = got[0]
        self.assertEqual((s.call, s.channel, s.level, s.fec, s.field, s.t), ('MD1ABC', 0, 52, rq.FEC_FX25,
                                                                              '20000+___', 0.0))

    def test_filler_up_to_three(self):
        got, _m = run([L_PLAIN, *HIGH, R_DIRECT])
        self.assertEqual(len(got), 1)
        got, m = run([L_PLAIN, *HIGH, HIGH[1], R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_other_line_between(self):
        got, m = run([L_FX, '[0L] MD1DEF>MD1ABC:(RR res, n(r)=2, f=0)<payload 0>', R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_two_level_lines(self):
        got, m = run([L_FX, L_PLAIN, R_DIRECT])
        self.assertEqual([s.level for s in got], [48])
        self.assertEqual(m.stats['unmatched'], 1)

    def test_via_digipeater_direct_level_line_gives_no_level(self):
        got, m = run([L_FX, '[0.2] MD1ABC>MD1DEF,MD1GHI*:<payload 91>'])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['via_digi'], 1)

    def test_digipeater_level_goes_to_the_digipeater(self):
        """ spec 4: the 'Digipeater' line belongs to the last repeated name, the sample to the station heard """
        got, m = run(['Digipeater MD1GHI audio level = 50(20/21)   FX.25   00000____',
                      '[0.2] MD1ABC>MD1DEF,MD1JKL*,MD1GHI*,WIDE2-1:<payload 91>'])
        self.assertEqual([(s.call, s.level, s.fec) for s in got], [('MD1GHI', 50, rq.FEC_FX25)])
        self.assertEqual(m.stats['digi'], 1)
        got, _m = run(['Digipeater WIDE2 (probably MD1GHI) audio level = 41(20/21)    |___',
                       '[0.2] MD1ABC>MD1DEF,WIDE1*,WIDE2*:<payload 91>'])
        self.assertEqual([(s.call, s.level) for s in got], [('MD1GHI', 41)])
        for rx in ('[0.2] MD1ABC>MD1DEF,MD1GHI*,MD1JKL*:<payload 91>',     # another one repeated last
                   '[0.2] MD1ABC>MD1DEF,MD1GHI:<payload 91>',              # not repeated
                   '[0.2] MD1GHI>MD1DEF:<payload 91>'):                   # direct
            got, m = run(['Digipeater MD1GHI audio level = 50(20/21)    |___', rx])
            self.assertEqual(got, [], rx)
            self.assertEqual(m.stats['other_src'], 1, rx)

    def test_other_source(self):
        got, m = run([L_FX, '[0.2] MD1XYZ>MD1DEF:(UA res, f=1)<payload 0>'])
        self.assertEqual(got, [])
        self.assertEqual(m.stats['other_src'], 1)

    def test_rx_without_level(self):
        got, m = run([R_DIRECT, R_DIRECT])
        self.assertEqual(got, [])
        self.assertEqual(sum(m.stats.values()), 0)

    def test_fec_unknown_with_q_x(self):
        got, _m = run([L_FX, R_DIRECT], fec_known=False)
        self.assertIsNone(got[0].fec)

    def test_hints(self):
        hints = []
        m = rq.RxMatcher(lambda s: None, on_hint=lambda kind, ch: hints.append((kind, ch)))
        for line in (L_PLAIN, *HIGH, R_DIRECT, '[0L] MD1DEF>MD1XYZ:(UI cmd, p=1)<payload 244>',
                     'FX.25[0]: Frame length of 247 + overhead is too large to encode.',
                     'Unable to send FX.25.  Falling back to regular AX.25.'):
            m.feed(line)
        self.assertEqual(hints, [('level_high', -1), ('fx25_too_long', 0)])

    def test_fake_level_text_needs_its_own_line(self):
        """ spec 6: a level text inside the rest of a receive line is no level line """
        got, _m = run(['[0.2] MD1XYZ>MD1DEF:MD1ABC audio level = 1(1/1)    _|||||___', R_DIRECT])
        self.assertEqual(got, [])


class Args(unittest.TestCase):
    def test_quiet_args(self):
        self.assertEqual(rq.quiet_args(['direwolf', '-t', '0', '-q', 'd']),
                         {'level': False, 'fx25': False, 'decode': True})
        self.assertEqual(rq.quiet_args(['-q', 'hd']), {'level': True, 'fx25': False, 'decode': True})
        self.assertEqual(rq.quiet_args(['-qx', '-q', 'd']), {'level': False, 'fx25': True, 'decode': True})
        self.assertEqual(rq.quiet_args(None), {'level': False, 'fx25': False, 'decode': False})


class Aggregate(unittest.TestCase):
    def setUp(self):
        self.now = 1_000_000.0
        self.agg = rq.RxAggregate(max_calls=3, clock=lambda: self.now)

    def sample(self, level, fec=rq.FEC_PLAIN, call='MD1ABC'):
        return rq.Sample(call, 0, level, fec, '_|||||___', 0.0)

    def test_one_entry_per_minute(self):
        for i in range(100):
            self.agg.add(1, self.sample(40 + i % 3))
            self.now += 0.5                          # 50 s in all: at most two minutes touched
        s = self.agg.summary('MD1ABC', 1)
        self.assertLessEqual(s['rx_level']['n'], 2)
        self.assertEqual(s['field']['frames'], 100)

    def test_ring_and_median(self):
        for i in range(40):
            self.agg.add(1, self.sample(i, fec=rq.FEC_FX25 if i % 4 == 0 else rq.FEC_PLAIN))
            self.now += rq.MINUTE_S
        s = self.agg.summary('MD1ABC', 1)
        self.assertEqual(s['rx_level']['n'], rq.RING_LEN)
        self.assertEqual(s['rx_level']['med'], 23.5)            # values 8..39
        self.assertAlmostEqual(s['rx_fec']['fx25_share'], 8 / 32)
        self.assertEqual((s['last_level'], s['last_fec']), (39, rq.FEC_PLAIN))

    def test_level_bounded_and_fec_unknown(self):
        self.agg.add(1, self.sample(5000, fec=None))
        s = self.agg.summary('MD1ABC', 1)
        self.assertEqual(s['rx_level']['med'], 999)
        self.assertEqual(s['rx_fec']['n'], 0)

    def test_eviction_and_ports(self):
        for call in ('MD1AAA', 'MD1BBB', 'MD1CCC', 'MD1DDD'):
            self.agg.add(1, self.sample(50, call=call))
            self.now += 1
        self.assertEqual(len(self.agg), 3)
        self.assertIsNone(self.agg.summary('MD1AAA', 1))
        self.agg.add(2, self.sample(60, call='MD1BBB'))
        self.assertEqual(self.agg.summary('MD1BBB', 2)['last_level'], 60)
        self.assertIsNone(self.agg.summary('MD1CCC', 2))

    def test_take_new_finished_minutes_once(self):
        self.now = 600.0 * 1000                        # start of a minute
        self.agg.add(1, self.sample(50, fec=rq.FEC_FX25))
        self.assertEqual(self.agg.take_new(), [])      # running minute: not yet
        self.now += 61
        self.agg.add(1, self.sample(70))
        got = self.agg.take_new()
        self.assertEqual(got, [('MD1ABC', 1, {'rx_level': [(600000.0, 50)], 'rx_fec': [(600000.0, rq.FEC_FX25)]})])
        self.assertEqual(self.agg.take_new(), [])      # handed out once
        last = self.agg.take_new(final=True)           # PoPT ends: the running minute too
        self.assertEqual(last[0][2]['rx_level'], [(600061.0, 70)])
        self.assertEqual(self.agg.take_new(final=True), [])


class _Inst:
    def __init__(self, argv):
        self.spec = type('S', (), {'argv': argv})()


class _Manager:
    def __init__(self, argv):
        self.listeners = []
        self.inst = {'dw1': _Inst(argv)}

    def add_log_listener(self, cb):
        self.listeners.append(cb)

    def remove_log_listener(self, cb):
        self.listeners.remove(cb)

    def get_instance(self, name):
        return self.inst.get(name)

    def emit(self, name, *lines):
        for line in lines:
            for cb in list(self.listeners):
                cb(name, line)


CFGS = {1: {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 0},
        2: {'parm_ext_instance': 'dw1', 'parm_kiss_channel': 1},
        3: {'parm_ext_instance': 'dw2', 'parm_kiss_channel': 0}}


class Service(unittest.TestCase):
    def make(self, argv=('direwolf', '-t', '0', '-d', 'o', '-q', 'd'), cfgs=CFGS):
        self.mgr = _Manager(list(argv))
        svc = rq.RxQualityService(self.mgr, lambda: cfgs, clock=lambda: 5.0, flush_s=0)
        self.assertTrue(svc.start())
        return svc

    def test_port_for(self):
        self.assertEqual(rq.port_for(CFGS, 'dw1', 0), 1)
        self.assertEqual(rq.port_for(CFGS, 'dw1', 1), 2)
        self.assertIsNone(rq.port_for(CFGS, 'dw1', 2))
        self.assertIsNone(rq.port_for(CFGS, '', 0))

    def test_samples_go_to_the_bound_port(self):
        svc = self.make()
        self.mgr.emit('dw1', L_FX, *HIGH, R_DIRECT)
        self.mgr.emit('dw1', L_PLAIN, '[1.2] MD1ABC>MD1DEF:(UI cmd, p=1)<payload 10>')
        self.assertEqual(svc.aggregate.summary('MD1ABC', 1)['last_fec'], rq.FEC_FX25)
        self.assertEqual(svc.aggregate.summary('MD1ABC', 2)['last_level'], 48)
        self.assertEqual(svc.hints('dw1')['level_high'][0], 1)

    def test_channel_without_port_gives_nothing(self):
        svc = self.make()
        self.mgr.emit('dw1', L_FX, '[5.2] MD1ABC>MD1DEF:(UI cmd, p=1)<payload 10>')
        self.assertEqual(len(svc.aggregate), 0)

    def test_instances_do_not_mix(self):
        svc = self.make()
        self.mgr.emit('dw1', L_FX)
        self.mgr.emit('dw2', R_DIRECT)              # another instance: its own matcher, no level line there
        self.mgr.emit('dw1', R_DIRECT)
        self.assertEqual(svc.aggregate.summary('MD1ABC', 1)['rx_level']['n'], 1)
        self.assertIsNone(svc.aggregate.summary('MD1ABC', 3))

    def test_quiet_options_as_hints(self):
        svc = self.make(argv=('direwolf', '-q', 'hxd'))
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        hints = svc.hints('dw1')
        self.assertIn('no_level', hints)
        self.assertIn('no_fx25', hints)
        self.assertIsNone(svc.aggregate.summary('MD1ABC', 1)['last_fec'])

    def test_without_quiet_decode_not_read(self):
        svc = self.make(argv=('direwolf', '-t', '0'))
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        self.assertEqual(len(svc.aggregate), 0)
        self.assertIn('no_quiet_decode', svc.hints('dw1'))

    def test_new_start_takes_the_new_command_line(self):
        """ R72 hunt: '-q d' removed and the instance restarted - its lines are not read any more (and the other
            way round), without a PoPT restart """
        self.mgr = _Manager(['direwolf', '-q', 'd'])
        self.mgr.state = []
        self.mgr.add_state_listener = self.mgr.state.append
        self.mgr.remove_state_listener = self.mgr.state.remove
        svc = rq.RxQualityService(self.mgr, lambda: CFGS, clock=lambda: 5.0, flush_s=0)
        svc.start()
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        self.assertEqual(len(svc.aggregate), 1)
        self.mgr.inst['dw1'] = _Inst(['direwolf', '-t', '0'])               # new command line, no '-q d'
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        for cb in self.mgr.state:
            cb('dw1', 'running')                                            # not a new process: nothing
            cb('dw1', 'starting')
        before = len(svc.aggregate)
        self.mgr.emit('dw1', L_FX.replace('MD1ABC', 'MD1NEW'), R_DIRECT.replace('MD1ABC', 'MD1NEW'))
        self.assertEqual(len(svc.aggregate), before)                       # not read any more
        self.assertIn('no_quiet_decode', svc.hints('dw1'))
        svc.stop()
        self.assertEqual(self.mgr.state, [])

    def test_broken_config_reader(self):
        def broken():
            raise KeyError('x')
        self.mgr = _Manager(['direwolf', '-q', 'd'])
        svc = rq.RxQualityService(self.mgr, broken, flush_s=0)
        svc.start()
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        self.assertEqual(len(svc.aggregate), 0)

    def test_stop_detaches(self):
        svc = self.make()
        svc.stop()
        self.assertEqual(self.mgr.listeners, [])
        self.assertFalse(rq.RxQualityService(None, dict).start())

    def test_flush_to_peer_params(self):
        parts, sent = [], []

        def make_part(call, port, rx_level=(), rx_fec=()):
            parts.append((call, port, list(rx_level), list(rx_fec)))
            return {'call': call} if call != 'MD1BAD' else None

        self.mgr = _Manager(['direwolf', '-q', 'd'])
        wall = [600000.0]
        agg = rq.RxAggregate(clock=lambda: wall[0])
        svc = rq.RxQualityService(self.mgr, lambda: CFGS, aggregate=agg, make_part=make_part, submit=sent.append,
                                  flush_s=0)
        svc.start()
        self.mgr.emit('dw1', L_FX, R_DIRECT, L_PLAIN.replace('MD1ABC', 'MD1BAD'),
                      R_DIRECT.replace('MD1ABC', 'MD1BAD'))
        self.assertEqual(svc.flush(), 0)                # running minute
        wall[0] += 60
        self.assertEqual(svc.flush(), 1)                # MD1BAD gave no record
        self.assertEqual(sent, [{'call': 'MD1ABC'}])
        self.assertEqual(parts[0], ('MD1ABC', 1, [(600000.0, 52)], [(600000.0, rq.FEC_FX25)]))
        svc.stop()                                      # final flush: nothing new
        self.assertEqual(len(sent), 1)

    def test_flush_thread_and_api_missing(self):
        sent = []
        self.mgr = _Manager(['direwolf', '-q', 'd'])
        svc = rq.RxQualityService(self.mgr, lambda: CFGS, make_part=lambda *a, **k: {'x': 1}, submit=sent.append,
                                  flush_s=0.01)
        svc.start()
        self.mgr.emit('dw1', L_FX, R_DIRECT)
        svc.stop()
        self.assertEqual(len(sent), 1)                  # handed on by the thread or the final flush
        import threading
        self.assertNotIn('rx_quality_flush', [t.name for t in threading.enumerate()])


class CoreSetup(unittest.TestCase):
    def test_start_get_stop(self):
        from core.ext_process import core_setup
        mgr = _Manager(['direwolf'])
        mgr.get_names = lambda: ['dw1']
        svc = core_setup.start_rx_quality(mgr, lambda: CFGS)
        self.assertIs(core_setup.get_rx_quality(), svc)
        self.assertEqual(len(mgr.listeners), 1)
        core_setup.stop_rx_quality()
        self.assertIsNone(core_setup.get_rx_quality())
        self.assertEqual(mgr.listeners, [])

    def test_no_instances(self):
        from core.ext_process import core_setup
        mgr = _Manager(['direwolf'])
        mgr.get_names = lambda: []
        self.assertIsNone(core_setup.start_rx_quality(mgr, lambda: CFGS))
        self.assertIsNone(core_setup.start_rx_quality(None))


if __name__ == '__main__':
    unittest.main()
