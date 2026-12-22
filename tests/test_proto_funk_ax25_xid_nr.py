"""
AX25-50 (665e5dfe, KOORDINATION>TESTWACHE-13) in the radio model (tests/funk_sim.py): two real PoPT links (AppConn)
on one channel with noise and third stations, the peer B played TNN-like where the case needs it.

1. Own XID only in the disconnected state before the SABME(E): never after the UA, never on a link reset. A PoPT
   peer answers it (modulo 128 link); a link reset after FRMR goes without XID and without a new session.
2. A peer without XID - silent (TNN 1.79mh05 before the link), DM, or FRMR with its frame reject state (a 2.0
   station): A connects without XID (DM/FRMR at once, silence after at most min(3, N2) tries), no FRMR loop, and
   remembers it: the next connect to the same station has no XID.
3. N(R) at TX: both ends send at the same time (k 7), each end checks the other's N(R) like TNN 1.79 (outside
   V(A)..V(S) = FRMR Z). The N(R) a station sends never steps back between two link resets; no FRMR, no reset.
4. FRMR loop guard: a peer that rejects every I frame - at most 3 link resets in 60 s, then DISC and quiet; one
   FRMR burst (the frame reject state answers each frame of a k 7 window) is one reset; FRMR now and then over a
   long transfer (every 70 s) never ends the link.
Seeds: 3 by default, POPT_FUNK_LANG=1: 12. Calls MD<n>xxx, invented.
"""
import os
import unittest

from ax25.ax25_l3.eax_config import eax_peers_clear, xid_refused
from tests.funk_sim import CALL_B, FunkSim

try:
    from ax25.ax25_l3.eax_config import xid_answers_clear
except ImportError:     # pragma: no cover
    xid_answers_clear = None

SEEDS = tuple(range(1, 13)) if os.environ.get('POPT_FUNK_LANG') else (1, 2, 3)
HOEREN = ('alle', 'versteckt')
LIMIT_S = 900.0
WIN128 = 63 * 128           # repeated after a link reset at most: a modulo-128 window (k up to 63)


def _text(n, seed, tag=b'A'):
    """ numbered lines: a repeated or lost piece shows where it is """
    out, i = bytearray(), 0
    while len(out) < n:
        out += tag + b'%02d %05d the quick brown fox jumps over the lazy dog\r' % (seed, i)
        i += 1
    return bytes(out[:n])


def _stream_fault(rx, data, maxdup):
    """ None if rx is data in order, where a link reset may repeat at most maxdup octets (frames the receiver took
        but had not acknowledged yet go out again after the UA: AX.25 link reset, no loss); else what is wrong """
    rx, i, k = bytes(rx), 0, 0
    while k < len(rx):
        n = len(os.path.commonprefix([rx[k:k + 4096], data[i:i + 4096]]))
        if n:
            i, k = i + n, k + n
            continue
        probe = rx[k:k + 120]               # more than two lines: holds a line number, one place in data
        j = data.find(probe, max(0, i - maxdup), i + len(probe) - 1)
        if j >= i:
            j = -1
        if j < 0:
            return f'loss or garbage at octet {k} of rx (data {i}): {rx[k:k + 40]!r} expected {data[i:i + 40]!r}'
        i = j
    if i != len(data):
        return f'incomplete: {i} of {len(data)} octets'
    return None


def _ends(conn, data):
    return bytes(conn.rx_data[-80:]) == data[-80:]           # longer than a line: holds its number


def _cfg_a(conn, mode='try', xid=True):
    conn._port_cfg['parm_eax_mode'] = mode
    conn._port_cfg['parm_eax_xid'] = xid


def _sim(seed, hoeren='alle', mode='try', xid=True, maxframe=3, fremd='zeitplan', **kw):
    eax_peers_clear()                   # per run: what a station refused is kept module-wide
    if xid_answers_clear is not None:
        xid_answers_clear()
    s = FunkSim(seed=seed, hoeren=hoeren, fremd=fremd, peer='popt', maxframe=maxframe, **kw)
    s.b.renew = True
    _cfg_a(s.a.conn, mode, xid)
    return s


def _sent(st, flags, t0=-1.0, cmd=None):
    return [(t, c) for t, c in st.slog if t >= t0 and c['ctl_flag'] in flags
            and (cmd is None or bool(c['ctl_cmd']) == cmd)]


def _got(st, flags, t0=-1.0):
    return [(t, c) for t, c in st.dlog if t >= t0 and c['ctl_flag'] in flags]


def _resets(st):
    """ link resets: SABM(E) sent after the link was up once (UA received), its T1 repeats not counted again """
    up, n, last = False, 0, None
    ev = sorted([(t, 0, c) for t, c in st.dlog] + [(t, 1, c) for t, c in st.slog], key=lambda e: (e[0], e[1]))
    for _t, sent, c in ev:
        if not sent and c['ctl_flag'] == 'UA':
            up = True
        elif sent:
            if up and c['ctl_flag'] in ('SABM', 'SABME') and last not in ('SABM', 'SABME'):
                n += 1
            last = c['ctl_flag']
    return n


def _nr_backsteps(st):
    """ sent I/RR/RNR/REJ whose N(R) lies behind the one sent before, between link (re)starts """
    last, res = None, []
    ev = sorted([(t, 0, c) for t, c in st.dlog] + [(t, 1, c) for t, c in st.slog], key=lambda e: (e[0], e[1]))
    for t, sent, c in ev:
        flag = c['ctl_flag']
        if flag in ('SABM', 'SABME', 'UA', 'DISC', 'DM', 'FRMR'):
            last = None
            continue
        if not sent or flag not in ('I', 'RR', 'RNR', 'REJ'):
            continue
        mod = c.get('modulo', 8)
        if mod != 128:
            continue                # modulo 8: a step of 7 is a full window, not a step back (nr_stale counts)
        nr = int(c['ctl_nr']) % mod
        if last is not None:
            back = (last - nr) % mod
            if 0 < back <= mod // 2:
                res.append(f'{t:.2f} {flag} N(R) {nr} after {last}')
        last = nr
    return res


class _Base(unittest.TestCase):
    def setUp(self):
        eax_peers_clear()
        self.addCleanup(eax_peers_clear)
        if xid_answers_clear is not None:
            xid_answers_clear()
            self.addCleanup(xid_answers_clear)


class TestXidOnlyBeforeSabme(_Base):
    """ 1. PoPT peer: XID before the first SABME only, modulo 128 link; link reset after FRMR without XID """

    def _case(self, seed, hoeren):
        data = _text(3000, seed)
        with _sim(seed, hoeren) as s:
            self.assertTrue(s.connect(LIMIT_S), 'no link')
            a, b = s.a.conn, s.b.conn
            first_sabm = _sent(s.a, ('SABM', 'SABME'))[0][0]
            first_ua = _got(s.a, ('UA',))[0][0]
            xids = _sent(s.a, ('XID',), cmd=True)
            self.assertTrue(xids, 'no XID before the link')
            self.assertLessEqual(len(xids), 3)
            self.assertTrue(all(t < first_sabm for t, _c in xids), 'XID after the SABME')
            self.assertEqual((a.modulo, b.modulo), (128, 128))
            s.b.frmr_on_i = 3                   # one FRMR on the link: link reset
            a.send_data(data)
            ok = s.run_until(lambda: _ends(b, data), LIMIT_S)
            self.assertTrue(ok, 'transfer did not finish')
            self.assertIsNone(_stream_fault(b.rx_data, data, WIN128), 'data lost (a new session?)')
            self.assertEqual(s.a.nr_stale + s.b.nr_stale, [])
            self.assertIs(s.b.conn, b, 'the link reset made a new link object at B')
            self.assertEqual(_sent(s.a, ('XID',), t0=first_ua), [], 'XID on the link or on the link reset')
            self.assertEqual(_resets(s.a), 1)
            self.assertEqual(_sent(s.a, ('DISC',)), [])

    def test_popt_peer(self):
        for hoeren in HOEREN:
            for seed in SEEDS:
                with self.subTest(hoeren=hoeren, seed=seed):
                    self._case(seed, hoeren)


class TestPeerWithoutXid(_Base):
    """ 2. silent / DM / FRMR peer: connect without XID, no loop, remembered for the next connect """

    def _case(self, seed, hoeren, mode):
        data = _text(1500, seed)
        with _sim(seed, hoeren) as s:
            s.b.xid_mode = mode
            self.assertTrue(s.connect(LIMIT_S), 'no link')
            a = s.a.conn
            first_sabm = _sent(s.a, ('SABM', 'SABME'))[0][0]
            xids = _sent(s.a, ('XID',), cmd=True)
            self.assertTrue(xids)
            self.assertLessEqual(len(xids), min(3, int(a.parm_N2)))
            self.assertTrue(all(t < first_sabm for t, _c in xids))
            refusals = _got(s.a, ('DM', 'FRMR'), t0=0.0)
            refusals = [r for r in refusals if r[0] < first_sabm]
            if mode != 'still' and refusals:
                wait = first_sabm - refusals[0][0]
                self.assertLess(wait, 1.5, f'{mode}: SABME {wait:.1f} s after the refusal (not at once)')
            if mode == 'still':
                self.assertEqual(len(xids), min(3, int(a.parm_N2)), 'silent peer: all tries before the SABME')
            self.assertTrue(xid_refused(CALL_B, s.clock.now), f'{mode}: not remembered')
            a.send_data(data)
            self.assertTrue(s.run_until(lambda: _ends(s.b.conn, data), LIMIT_S))
            self.assertEqual(bytes(s.b.conn.rx_data), data)
            self.assertEqual(_resets(s.a), 0, f'{mode}: link reset after the connect')
            # disconnect and call again: no XID to this station
            a.conn_disco()
            self.assertTrue(s.run_until(lambda: a.closed, LIMIT_S), 'no disconnect')
            t1 = s.clock.now
            a2 = s.a.make_conn(incoming=False)
            _cfg_a(a2)
            self.assertTrue(s.connect(LIMIT_S), 'no second link')
            self.assertEqual(_sent(s.a, ('XID',), t0=t1), [], f'{mode}: XID again to a station that refused it')

    def _all(self, mode):
        for hoeren in HOEREN:
            for seed in SEEDS:
                with self.subTest(hoeren=hoeren, seed=seed):
                    self._case(seed, hoeren, mode)

    def test_silent_peer(self):
        self._all('still')

    def test_dm_peer(self):
        self._all('dm')

    def test_frmr_peer(self):
        self._all('frmr')


class TestNrAtTx(_Base):
    """ 3. both ends send at once, both check N(R) like TNN 1.79: no step back, no FRMR, no reset """

    def _case(self, seed, hoeren, mode):
        da, db = _text(4000, seed, b'A'), _text(4000, seed, b'B')
        with _sim(seed, hoeren, mode=mode, xid=False, maxframe=7) as s:
            self.assertTrue(s.connect(LIMIT_S), 'no link')
            s.a.nr_strict = s.b.nr_strict = True
            a, b = s.a.conn, s.b.conn
            a.send_data(da)
            b.send_data(db)
            ok = s.run_until(lambda: _ends(b, da) and _ends(a, db), LIMIT_S)
            self.assertEqual(s.a.nr_stale + s.b.nr_stale, [], 'N(R) != V(R) when handed to the TNC')
            back = _nr_backsteps(s.a) + _nr_backsteps(s.b)
            self.assertEqual(back, [], 'N(R) stepped back')
            self.assertEqual(s.a.nr_invalid + s.b.nr_invalid, [], 'N(R) outside V(A)..V(S)')
            self.assertTrue(ok, 'transfer did not finish')
            self.assertEqual((bytes(b.rx_data), bytes(a.rx_data)), (da, db))
            self.assertEqual(_resets(s.a) + _resets(s.b), 0)

    def test_modulo_128(self):
        for hoeren in HOEREN:
            for seed in SEEDS:
                with self.subTest(hoeren=hoeren, seed=seed):
                    self._case(seed, hoeren, 'try')

    def test_modulo_8(self):
        for hoeren in HOEREN:
            for seed in SEEDS:
                with self.subTest(hoeren=hoeren, seed=seed):
                    self._case(seed, hoeren, 'off')


class TestFrmrLoopGuard(_Base):
    """ 4. FRMR on the link: a peer that rejects every I frame is given up; single or rare FRMR are not """

    def _every_i(self, seed, fremd='zeitplan', fremd_faktor=1.0, limit=3600.0):
        """ B rejects every I frame; A: link resets (episodes), FRMR received, time to the DISC """
        with _sim(seed, xid=False, fremd=fremd, fremd_faktor=fremd_faktor) as s:
            self.assertTrue(s.connect(LIMIT_S))
            a = s.a.conn
            s.b.frmr_every_i = True
            t0 = s.clock.now
            a.send_data(_text(2000, seed))
            closed = s.run_until(lambda: a.closed, limit)
            resets, last = [], None
            for t, c in s.a.slog:               # episode starts: the first SABM(E) of a reset, not its T1 repeats
                if t >= t0 and c['ctl_flag'] in ('SABM', 'SABME') and last not in ('SABM', 'SABME'):
                    resets.append(t)
                last = c['ctl_flag']
            discs = _sent(s.a, ('DISC',), t0=t0)
            quiet = None
            if closed:
                t_end = s.clock.now
                s.run_for(120.0)
                quiet = _sent(s.a, ('SABM', 'SABME', 'I'), t0=t_end)
            return dict(closed=closed, resets=_resets(s.a), sabm_t=resets, disc=bool(discs), quiet=quiet,
                        frmr=len(_got(s.a, ('FRMR',), t0=t0)), dauer=s.clock.now - t0)

    def test_every_i_rejected_link_ends(self):
        """ 665e5dfe as written: the link is given up with DISC, then quiet; no 4 resets in any 60 s """
        for seed in SEEDS:
            with self.subTest(seed=seed):
                r = self._every_i(seed)
                self.assertTrue(r['closed'], f'still resetting after 1 h: {r}')
                self.assertTrue(r['disc'], 'given up without DISC')
                self.assertEqual(r['quiet'], [], 'not quiet after the DISC')
                t = r['sabm_t']
                self.assertFalse(any(t[k + 3] - t[k] < 60.0 for k in range(len(t) - 3)), '4 resets in 60 s')

    @unittest.expectedFailure       # AX-FRMR1 (Testwache 22.12.): the guard counts FRMR in 60 s, not progress
    def test_every_i_rejected_three_resets_on_a_busy_channel(self):
        """ KOORDINATION>TESTWACHE-13 'keine FRMR-Schleife': a peer that rejects every I frame - at most 3 link
            resets without an acknowledged frame in between, also when the channel is busy and a reset cycle takes
            longer than 20 s (then 4 FRMR never fall into 60 s). Measured on 665e5dfe: belegt seed 1 47 resets
            and 426 FRMR in 21 min before the DISC; default channel seed 1 6 resets. As _nr_error
            (NR_ERROR_RESETS_MAX: resets with no frame acknowledged in between) it would end after 3. """
        for fremd in ('zeitplan', 'belegt'):
            for seed in SEEDS:
                with self.subTest(fremd=fremd, seed=seed):
                    r = self._every_i(seed, fremd=fremd)
                    self.assertTrue(r['closed'])
                    self.assertLessEqual(r['resets'], 3, f'{fremd} seed {seed}: {r["resets"]} link resets, '
                                                          f'{r["frmr"]} FRMR, {r["dauer"]:.0f} s')

    def test_one_frmr_burst_is_one_reset(self):
        for seed in SEEDS:
            with self.subTest(seed=seed), _sim(seed, xid=False, maxframe=7) as s:
                self.assertTrue(s.connect(LIMIT_S))
                a, b = s.a.conn, s.b.conn
                s.b.frmr_on_i = 2               # in the middle of a k 7 window: FRMR to the rest of it too
                data = _text(4000, seed)
                a.send_data(data)
                self.assertTrue(s.run_until(lambda: _ends(b, data), LIMIT_S))
                self.assertIsNone(_stream_fault(b.rx_data, data, WIN128))
                self.assertGreater(len(s.b.frmr_sent), 1, 'model: the frame reject state sent one FRMR only')
                self.assertEqual(_resets(s.a), 1)
                self.assertEqual(_sent(s.a, ('DISC',)), [])

    def test_rare_frmr_never_ends_the_link(self):
        for seed in SEEDS:
            with self.subTest(seed=seed), _sim(seed, xid=False) as s:
                self.assertTrue(s.connect(LIMIT_S))
                a, b = s.a.conn, s.b.conn
                s.b.frmr_every_s = 70.0
                data = _text(30000, seed)       # ~5 min and more at 1200 Bd
                a.send_data(data)
                self.assertTrue(s.run_until(lambda: _ends(b, data) or a.closed, 3 * LIMIT_S))
                self.assertFalse(a.closed, 'link given up for FRMR 70 s apart')
                self.assertIsNone(_stream_fault(b.rx_data, data, WIN128))
                self.assertGreaterEqual(_resets(s.a), 3, 'model: too few FRMR to test the time window')
                self.assertEqual(_sent(s.a, ('DISC',)), [])


if __name__ == '__main__':
    unittest.main()
