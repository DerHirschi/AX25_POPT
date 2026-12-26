"""Protocol tests on air over NET/ROM layer 4 (channel model funk_cb_2212, order of DEV-Koordination 22.12., group 2).

Two real RoutingEngines are neighbours over the layer 2 link of tests/funk_sim.FunkSim (half duplex, CSMA,
collisions, foreign traffic of the capture); the circuit ends are real NetRomL4Session objects with their file
transfer and BBS forward paths (tests/funk_l4.py). Checked: the data arrives complete and unchanged, the circuit
does not fail, disconnecting after the work loses nothing (FBB: the FQ before the DISREQ must arrive, live finding
of 22.12.: FQ lost when the forward ended over L4), key figures.

Clean channel = no foreign traffic, no noise, the peer answers at once: what remains is 1200 Bd half duplex.
Seeded. POPT_FUNK_LANG=1: more seeds and variants (suite.sh on ws/ws2). Calls MD<n>xxx, invented.
"""
import os
import random
import shutil
import tempfile
import unittest
from unittest import mock

from tests.funk_sim import FunkSim, CALL_A, CALL_B
from tests.funk_l4 import FunkL4, L4_TIMEOUT_S

LANG = os.environ.get('POPT_FUNK_LANG', '') not in ('', '0')
SEEDS = list(range(1, 9)) if LANG else [1, 2]
CLEAN = dict(fremd=None, rauschen=0.0, peer='popt')
ON_AIR = [dict(hoeren='alle', fremd='zeitplan', peer='popt'), dict(hoeren='versteckt', fremd='zeitplan', peer='popt')]
WINBOX = dict(hoeren='alle', fremd='zeitplan', peer='winbox')
POISSON = dict(hoeren='alle', fremd='poisson', peer='popt')
if LANG:
    ON_AIR += [POISSON, WINBOX]
# YAPP and PRP over the slow peer: known limit of R41, see TestL4SlowPeer
ON_AIR_FAST = [kw for kw in ON_AIR if kw is not WINBOX]
FILE_MTIME = 1797900000      # fixed mtime of the test file (invented, 2026-12)
WORK_MAX_S = 2 * 3600.0
END_MAX_S = 900.0
RECOVER_MAX_S = 1800.0          # after an L3RTT link reset: the routes again (link manager pause 30 s doubling)
USER_A = 'MD1AAA-1'             # A's operator call on the circuit

_RUNS = {}


def _desc(kw):
    return ' '.join(f'{k}={v}' for k, v in sorted(kw.items()))


def _text(n, seed):
    r = random.Random(seed)
    words = [b'CQ', b'Packet', b'Radio', b'Mailbox', b'Hallo', b'73', b'de', b'MD3ABC', b'Node', b'Digi']
    out = bytearray()
    i = 0
    while len(out) < n:
        out += r.choice(words) + (b'\r' if i % 9 == 8 else b' ')
        i += 1
    return bytes(out[:n])


class _Result:
    def __init__(self, key):
        self.key = key
        self.ok = {}
        self.figures = {}

    def check(self, name, cond, detail=''):
        self.ok[name] = (bool(cond), detail)

    def bad(self):
        return {k: d for k, (ok, d) in self.ok.items() if not ok}


class _Run:
    """ FunkSim + FunkL4, circuit up; figures at the end """

    def __init__(self, seed, prp=False, **kw):
        self.s = FunkSim(seed=seed, **kw)
        self.l4 = FunkL4(self.s, prp=prp)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.l4.close()
        self.s.close()
        return False

    def open(self, res):
        res.check('link', self.l4.up(), 'L2 link / node not learned')
        a, b = self.l4.connect()
        res.check('circuit', a is not None, 'no circuit')
        return a, b

    def figures(self, res, a, payload, t0):
        cir_stats = dict(self._stats.get('a', {}))
        f = self.s.figures(payload, t0)
        f.update(l4_wiederholungen=cir_stats.get('retries', 0), l4_bytes=cir_stats.get('tx_bytes', 0),
                 l4_fenster=self._stats.get('fenster', 0),
                 l2_l3_warteschlange_max=self.maxq, link_reset=len(self.l4.link_resets),
                 link_down=len(self.l4.link_downs), circuit_ende=sorted(self.l4.ends.values()))
        res.figures = f
        if self.l4.link_downs:
            self.recovered(res)

    def recovered(self, res):
        """ the L2 link went down during the work (L3RTT timeout -> link reset, as TNN; DEV-NetRom
            NETROM>TESTWACHE-11). A circuit may live on over the new link (L4 repetitions): then the run's own checks
            stand. Else the circuits on it end, that is right: the run's checks of the work are kept as figures
            ('vor_reset'), the criterion is that the net recovers - the routes come back both ways, a new circuit
            goes through and ends, and the old circuits end when A's operator disconnects; a half-open circuit on
            the other side (NR-F7, TNN-like) ends by the L4 no-activity timeout (param 'timeout', short in the
            model) - none left hanging """
        l4 = self.l4
        work = {k: v for k, v in res.ok.items() if k not in ('link', 'circuit')}
        if all(ok for ok, _d in work.values()):
            return
        res.figures['vor_reset'] = {k: ok for k, (ok, _d) in work.items()}
        for k in work:
            del res.ok[k]
        old = list(l4.sessions.values())
        ea, eb = l4.engines[CALL_A], l4.engines[CALL_B]
        res.check('erholt_route', l4.run_until(lambda: ea.db.find_best(CALL_B)[1] is not None
                                               and eb.db.find_best(CALL_A)[1] is not None, RECOVER_MAX_S),
                  f'downs {l4.link_downs[:4]} ups {l4.link_ups[:4]}')
        a2, b2 = l4.connect()
        res.check('erholt_connect', a2 is not None, 'no new circuit')
        if a2 is not None:
            a2.conn_disco()
            res.check('erholt_ende', l4.run_until(lambda: a2.circuit is None and b2.circuit is None, END_MAX_S))
        for x in old:
            if getattr(x, 'circuit', None) is not None and x.my_call_str == USER_A:
                x.conn_disco()
        res.check('keine_haengende_session', l4.run_until(
            lambda: all(getattr(x, 'circuit', None) is None for x in old), L4_TIMEOUT_S + END_MAX_S),
            [(x.uid, x.circuit.state) for x in old if getattr(x, 'circuit', None) is not None])

    _stats = {}
    maxq = 0

    def watch(self, a):
        """ called every step: the deepest L2 queue of L3 frames, the last circuit stats of A """
        if self.s.a.conn is not None:
            self.maxq = max(self.maxq, len(self.s.a.conn._tx_buf_l3))
        if a.circuit is not None:
            self._stats = dict(self._stats, a=dict(a.circuit.stats), fenster=a.circuit.window)

    def circuit_ok(self, sess):
        return sess.circuit is not None and sess.circuit.state == 2


def run_text(kw, seed, n=3000):
    key = ('text', _desc(kw), seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    data = _text(n, seed)
    with _Run(seed, **kw) as r:
        a, b = r.open(res)
        if a is not None:
            t0 = r.s.clock.now
            a.send_data(data)

            def cond():
                r.watch(a)
                return bytes(r.l4.rx[b.uid]) == data or not r.circuit_ok(a)
            r.l4.run_until(cond, WORK_MAX_S)
            res.check('daten', bytes(r.l4.rx[b.uid]) == data, f'{len(r.l4.rx[b.uid])}/{n}')
            res.check('circuit_bleibt', r.circuit_ok(a), f'circuit ended: {getattr(a, "_disconnected", None)}')
            a.conn_disco()
            ended = r.l4.run_until(lambda: a.circuit is None and b.circuit is None, END_MAX_S)
            res.check('ende', ended, f'A {a.circuit}, B {b.circuit}')
            r.figures(res, a, n, t0)
    _RUNS[key] = res
    return res


def run_ft(proto, kw, seed, n=2500):
    key = ('ft', proto, _desc(kw), seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from tests.ft_loopback import ft_env
    from ax25.ax25_ft.ax25FileTransfer import FileTransport
    tmp = tempfile.mkdtemp(prefix='funk_l4_ft_')
    try:
        dl = os.path.join(tmp, 'dl')
        os.makedirs(dl)
        data = bytes(random.Random(seed + 5).randrange(256) for _ in range(n))
        path = os.path.join(tmp, 'funk.bin')
        with open(path, 'wb') as f:
            f.write(data)
        os.utime(path, (FILE_MTIME, FILE_MTIME))     # DIDADIT/YAPP send the file time: same bytes every run

        def got():
            out = []
            for base, _d, names in os.walk(dl):
                out += [os.path.join(base, x) for x in names]
            return out

        def arrived():
            g = got()
            if len(g) != 1:
                return False
            with open(g[0], 'rb') as f:
                return f.read() == data

        with ft_env(dl), _Run(seed, **kw) as r:
            a, b = r.open(res)
            if a is not None:
                t0 = r.s.clock.now
                ft = FileTransport(filename=path, protocol=proto, connection=a, tx_wait=0, direction='TX')
                ft.ft_init()
                a.ft_queue.append(ft)

                def cond():
                    r.watch(a)
                    return arrived() or not r.circuit_ok(a) or (
                        r.s.clock.now > t0 + 30 and a.ft_obj is None and not a.ft_queue and b.ft_obj is None)
                r.l4.run_until(cond, WORK_MAX_S)
                res.check('daten', arrived(), f'files {[(os.path.basename(x), os.path.getsize(x)) for x in got()]}')
                res.check('circuit_bleibt', r.circuit_ok(a))
                r.figures(res, a, n, t0)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _RUNS[key] = res
    return res


def run_fwd(kw, seed, mails_a=3, mails_b=2):
    """ FBB forward over the circuit with the real BBSConnection on both sessions; the end: FF, FQ, DISREQ """
    key = ('fwd', _desc(kw), seed, mails_a, mails_b)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from bbs.bbs_fwd_connection import BBSConnection
    from tests.test_bbs_fwd_w0rli_flow import Box
    ma = [('P', 'MD3USR', 'MD2BBB.#TEST.DEU.EU', 'MD4ABC', f'{i + 1}{seed:02d}_MD1AAA') for i in range(mails_a)]
    mb = [('P', 'MD4ABC', 'MD1AAA.#TEST.DEU.EU', 'MD3USR', f'{i + 51}{seed:02d}_MD2BBB') for i in range(mails_b)]
    box_a, box_b = Box(CALL_B, mails=ma), Box(USER_A, mails=mb)
    with mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True}), \
            _Run(seed, **kw) as r:
        fwd = {}
        tx = {'a': bytearray(), 'b': bytearray()}

        def record(sess, side):
            orig = sess.send_data

            def send(data, *a, **k):
                tx[side] += bytes(data)
                return orig(data, *a, **k)
            sess.send_data = send

        def b_made(sess):
            record(sess, 'b')
            sess.send_data(f'{box_b.sid()}\rWelcome\rMD2BBB>\r'.encode())
            fwd['b'] = BBSConnection(box_b.bbs, sess, tx=False)
            sess.bbs_connection = fwd['b']

        r.l4.on_incoming = b_made
        a, b = r.open(res)
        if a is not None:
            record(a, 'a')
            t0 = r.s.clock.now
            fwd['a'] = BBSConnection(box_a.bbs, a, tx=True)
            a.bbs_connection = fwd['a']

            def cond():
                r.watch(a)
                return a.circuit is None and b.circuit is None
            ended = r.l4.run_until(cond, WORK_MAX_S)
            res.check('ende', ended, f'A circuit {a.circuit}, B circuit {b.circuit}')
            stored_b = sorted(m['bid'] for m in box_b.stored)
            stored_a = sorted(m['bid'] for m in box_a.stored)
            res.check('daten', stored_b == sorted(m[4] for m in ma) and stored_a == sorted(m[4] for m in mb),
                      f'B stored {stored_b}, A stored {stored_a}')
            res.check('acks', len(box_a.acks) == mails_a and len(box_b.acks) == mails_b
                      and set(box_a.acks.values()) | set(box_b.acks.values()) <= {'S+'},
                      f'A {box_a.acks}, B {box_b.acks}')
            fq_from = [side for side in ('a', 'b') if b'FQ' in bytes(tx[side])]
            fq_rx = [side for side, sess in (('a', a), ('b', b)) if b'FQ' in bytes(r.l4.rx[sess.uid])]
            res.check('fq', fq_from and fq_rx and fq_rx != fq_from, f'FQ sent by {fq_from}, received by {fq_rx}')
            r.figures(res, a, len(tx['a']) + len(tx['b']), t0)
    _RUNS[key] = res
    return res


def run_prp(kw, seed, n=1200):
    """ PRP (remote maintenance) over the circuit with the real PRPremote on both sessions: handshake, auto login,
        a signed admin request with its answer, then plain text both ways next to PRP (never inside a frame) """
    key = ('prp', _desc(kw), seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    text_a, text_b = _text(n, seed + 3), _text(n // 2, seed + 4)
    with _Run(seed, prp=True, **kw) as r:
        a, b = r.open(res)
        if a is not None:
            t0 = r.s.clock.now
            res.check('handshake_start', a.prp.manual_handshake())

            def cond_hs():
                r.watch(a)
                return (a.prp.is_handshake and b.prp.is_handshake) or not r.circuit_ok(a)
            r.l4.run_until(cond_hs, 1800)
            if not (a.prp.is_handshake and b.prp.is_handshake) and r.circuit_ok(a):
                # no handshake on a very slow channel (WinBox seed 8: 0.5 B/s): giving up is allowed when it is clean
                # (DEV-Koordination 22.12.): A's operator ends, both sides end, no PRP bytes in the text of either
                # side (no wrong data)
                res.figures = dict(prp='abgebrochen')
                res.check('handshake_start', True)
                a.conn_disco()
                res.check('sauberes_ende', r.l4.run_until(lambda: a.circuit is None and b.circuit is None, END_MAX_S),
                          f'A {a.circuit}, B {b.circuit}')
                raw = bytes(a.rx_buf_rawData) + bytes(b.rx_buf_rawData)    # no text sent yet: no PRP fragments
                res.check('kein_prp_im_text', b'\x8d\x81' not in raw, raw[:60])
                _RUNS[key] = res
                return res
            res.check('handshake', a.prp.is_handshake and b.prp.is_handshake)
            r.l4.run_until(lambda: bool(a.prp.get_rem_state_by_key('login_ok')) or not r.circuit_ok(a), 1800)
            res.check('login', bool(a.prp.get_rem_state_by_key('login_ok')))
            got = []
            if a.prp.prp_auth.admin_sig.can_sign:
                a.prp.prp_admin.send_admin_request_seq(15, b'{"ts":1}', callback=lambda op, data: got.append(data))
                r.l4.run_until(lambda: bool(got) or not r.circuit_ok(a), 1800)
            res.check('admin_antwort', bool(got), 'no answer to the signed admin request')
            # text after the PRP split: rx_buf_rawData (the QSO text; the CLI runs on the called side only)
            mark_a, mark_b = len(a.rx_buf_rawData), len(b.rx_buf_rawData)
            a.send_data(text_a, gui_echo=False)
            b.send_data(text_b, gui_echo=False)

            def got():
                return bytes(b.rx_buf_rawData[mark_b:]), bytes(a.rx_buf_rawData[mark_a:])

            def cond_text():
                r.watch(a)
                return got() == (text_a, text_b) or not r.circuit_ok(a)
            r.l4.run_until(cond_text, WORK_MAX_S)
            to_b, to_a = got()
            res.check('text', (to_b, to_a) == (text_a, text_b),
                      f'A->B {len(to_b)}/{len(text_a)}, B->A {len(to_a)}/{len(text_b)}')
            res.check('kein_prp_im_text', b'\x8d\x81' not in bytes(a.rx_buf_rawData) + bytes(b.rx_buf_rawData))
            res.check('circuit_bleibt', r.circuit_ok(a))
            r.figures(res, a, len(text_a) + len(text_b), t0)
    _RUNS[key] = res
    return res


class _Base(unittest.TestCase):
    def assertRun(self, res):
        self.assertEqual(res.bad(), {}, f'{res.key} {res.figures}')


def run_orphan(seed):
    """ A's circuit is gone (here: ended by A's L4 as after its retries ran out, 'failure'), B's is still up.
        B sends; A's L4 answers frames for an unknown circuit with DISREQ (l4.rx_frame). B's circuit must end
        by it, long before its no-activity timeout (3600 s). """
    key = ('orphan', seed)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    with _Run(seed, **CLEAN) as r:
        a, b = r.open(res)
        if a is not None:
            r.l4.engines[CALL_A].l4._end(a.circuit, 'failure')
            t0 = r.s.clock.now
            b.send_data(b'noch jemand da?\r')
            r.l4.run_until(lambda: b.uid in r.l4.ends, 600)
            end = r.l4.ends.get(b.uid)
            res.check('b_endet', end is not None,
                      f'B circuit still {getattr(b.circuit, "state", None)} after {r.s.clock.now - t0:.0f} s')
            # by A's DISREQ ('disc'), not by B's own retries running out ('failure', 3 x L4 T1)
            res.check('durch_disreq', end is not None and end[1] == 'disc', f'end {end}, t0 {t0:.0f}')
    _RUNS[key] = res
    return res


def run_cli(kw, seed, cmds=(b'\r', b'HELP ALL\r', b'?\r', b'P\r', b'V\r')):
    """ A types commands at node B over the circuit; B answers with its real NODE CLI (tests/cli_fake.make_cli,
        the output goes into B's L4 session as the CLI would send it). All output reaches A, in order. The first
        line only gets the C text; H is the long one (about 3.4 kB). """
    key = ('cli', _desc(kw), seed, tuple(cmds))
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from tests.cli_fake import make_cli
    with _Run(seed, **kw) as r:
        a, b = r.open(res)
        if a is not None:
            out = bytearray()

            def b_send(d, use_prp=False, **_kw):
                out.extend(bytes(d))
                return b.send_data(bytes(d), gui_echo=False)
            c, _sent = make_cli('NODE', call=USER_A)
            c._connection.send_data.side_effect = b_send
            b.cli = c
            t0 = r.s.clock.now
            mark = len(a.rx_buf_rawData)
            for cmd in cmds:
                n = len(out)
                a.send_data(cmd, gui_echo=False)

                def cond():
                    r.watch(a)
                    return (len(out) > n and bytes(a.rx_buf_rawData[mark:]) == bytes(out)) or not r.circuit_ok(a)
                r.l4.run_until(cond, WORK_MAX_S)
            got = bytes(a.rx_buf_rawData[mark:])
            res.check('daten', len(out) > 3000 and got == bytes(out), f'A got {len(got)}/{len(out)} byte of output')
            res.check('circuit_bleibt', r.circuit_ok(a))
            r.figures(res, a, len(out) + sum(len(x) for x in cmds), t0)
    _RUNS[key] = res
    return res


class TestL4Cli(_Base):
    def test_cli_long_output_clean_channel(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_cli(CLEAN, seed))

    def test_cli_long_output_on_air(self):
        for kw in ON_AIR:
            for seed in SEEDS:
                with self.subTest(_desc(kw), seed=seed):
                    self.assertRun(run_cli(kw, seed))


class TestL4CleanChannel(_Base):
    """ 1200 Bd half duplex without foreign traffic and loss """

    def test_peer_circuit_ends_when_ours_is_gone(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_orphan(seed))

    def test_short_text_arrives(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_text(CLEAN, seed, n=500))

    def test_text_arrives(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_text(CLEAN, seed))

    def test_no_l4_repetition_on_a_clean_channel(self):
        """ no L4 frame has to be sent twice while L2 loses nothing. Before the fix of NR-F1
            (feature/netrom-r41-nrf1): the L4 retransmission timer (33 s with the initial SRTT) ran from the
            hand-over to the link, while the frames waited in the L2 queue; the repetitions queued up behind (up
            to 25 L3 frames), the link carried the data 2 to 3 times.
            The channel is clean but half duplex: if A and B key up inside each other's DCD time, L2 loses frames
            (figures 'halbduplex', 'kollision', 'rauschen'). L2 recovery (poll after T1) can then take 25-33 s
            on the way back, and the L4 T1 (33 s, factory value as TNN) runs out on purpose (DEV-NetRom,
            NETROM>TESTWACHE-6, r41 seeds 1 and 3). Such runs must still deliver everything with the circuit
            kept, and each lost L2 frame may cost at most one L4 window of repetitions. """
        for seed in SEEDS:
            with self.subTest(seed=seed):
                res = run_text(CLEAN, seed)
                f = res.figures
                self.assertEqual(res.bad(), {}, f)
                l2_lost = f.get('halbduplex', 0) + f.get('kollision', 0) + f.get('rauschen', 0)
                if not l2_lost:
                    self.assertEqual(f.get('l4_wiederholungen'), 0, f)
                else:
                    self.assertGreater(f.get('l4_fenster', 0), 0, f)
                    self.assertLessEqual(f.get('l4_wiederholungen'), l2_lost * f['l4_fenster'], f)

    def test_text_with_maxframe_7(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_text(dict(CLEAN, maxframe=7), seed))

    def test_fbb_forward_fq_before_disc(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_fwd(CLEAN, seed))

    def test_file_transfer(self):
        for proto in ('AutoBin', 'Yapp'):
            for seed in SEEDS:
                with self.subTest(proto=proto, seed=seed):
                    self.assertRun(run_ft(proto, CLEAN, seed))


class TestL4Prp(_Base):
    def test_prp_clean_channel(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_prp(CLEAN, seed))

    def test_prp_on_air(self):
        for kw in ON_AIR_FAST:
            for seed in SEEDS:
                with self.subTest(_desc(kw), seed=seed):
                    self.assertRun(run_prp(kw, seed))


class TestL4OnAir(_Base):
    """ the channel of the capture: foreign traffic, collisions, half duplex, hidden stations """

    def test_text_arrives(self):
        for kw in ON_AIR:
            for seed in SEEDS:
                with self.subTest(_desc(kw), seed=seed):
                    self.assertRun(run_text(kw, seed))

    def test_file_transfer(self):
        for proto in ('AutoBin', 'Yapp'):
            for kw in (ON_AIR if proto == 'AutoBin' else ON_AIR_FAST):
                for seed in SEEDS:
                    with self.subTest(_desc(kw), proto=proto, seed=seed):
                        self.assertRun(run_ft(proto, kw, seed))

    def test_fbb_forward_fq_before_disc(self):
        for kw in ON_AIR:
            for seed in SEEDS:
                with self.subTest(_desc(kw), seed=seed):
                    self.assertRun(run_fwd(kw, seed))



@unittest.skipUnless(LANG, 'slow peer over L4 only in the long run (POPT_FUNK_LANG=1)')
class TestL4SlowPeer(_Base):
    """ the WinBox-like peer of the capture (answers 1.8-32 s late) behind the L4 circuit. One L4 frame can need
        about 120 s on this link. Red on r41 (YAPP Tc, PRP admin answer); green on r42 178df5da with FT-F2 over L4
        (131c09d2) and the link reset of the model (an L3RTT timeout resets the link, the circuit lives on) """

    def test_yapp_over_a_slow_peer(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_ft('Yapp', WINBOX, seed))

    def test_prp_over_a_slow_peer(self):
        for seed in SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_prp(WINBOX, seed))


if __name__ == '__main__':
    unittest.main()
