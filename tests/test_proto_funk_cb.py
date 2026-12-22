"""Protocol tests on air: channel model "funk_cb_2212" (tests/funk_sim.py), order of DEV-Koordination 22.12.

User order: simulate the conditions on air from the capture of 22.12. (CB, 1200 Bd), half duplex with collisions,
with the layer 4 protocols on top (file transfer, BBS forward, CLI ...). Here: two real AX25Conn link ends directly
over layer 2 on the shared medium. NET/ROM L4, PRP, Converse and COMP follow in a group of their own.

Checked in every run:
- the data arrives complete and unchanged (files byte for byte, mails stored, CLI output as given);
- no session hangs (both link ends closed within a time limit after the end of the work);
- disconnecting right after the work loses nothing (conn_disco with a full buffer);
- key figures as a regression limit: throughput (payload byte per second) and air time per payload byte.
The AX.25 rules (no repetition before the T1 lower bound, a T1 repetition polls) are checked over all runs of
this module in TestRepeatRules (known findings AX-D2 and AX-D1, fix on feature/ax25-r41-l2).

Seeded and reproducible (seed per run). POPT_FUNK_LANG=1: long mode (more seeds, all hearing variants, Poisson
foreign traffic, larger data), for suite.sh on ws/ws2. POPT_FUNK_ZAHLEN=<file>: writes the key figures as JSON.
Calls MD<n>xxx, invented.
"""
import json
import os
import random
import shutil
import sys
import tempfile
import unittest

from tests.funk_sim import FunkSim, AppConn, profile, Radio, Medium, Clock, ForeignTraffic, CALL_A, CALL_B

LANG = os.environ.get('POPT_FUNK_LANG', '') not in ('', '0')
SEEDS = list(range(1, 13)) if LANG else [1, 2]
VARIANTS = [('alle', 'zeitplan'), ('versteckt', 'zeitplan'), ('digi', 'zeitplan'), ('alle', 'poisson'),
            ('versteckt', 'poisson')] if LANG else [('alle', 'zeitplan'), ('versteckt', 'zeitplan')]
FILE_MTIME = 1797900000      # fixed mtime of the test file (invented, 2026-12)
WORK_MAX_S = 4 * 3600.0         # virtual seconds for the work itself
END_MAX_S = 900.0               # virtual seconds from conn_disco to both ends closed

# regression limits of the key figures (measured 22.12. on R40, limit with margin; see the report)
MIN_THROUGHPUT_BPS = 2.0
# long run only: through the digi every frame is on air twice, Poisson foreign traffic loads the channel more
# (measured 22.12. on R40 and R41b: 1.1 to 1.8 B/s in the worst runs, both trees)
MIN_THROUGHPUT_BPS_HARD = 1.0
MAX_AIR_MS_PER_BYTE = 150.0

_RUNS = {}          # key -> result of one run (cached: several tests read the same run)
FIGURES = {}


def _desc(key):
    return ' '.join(str(k) for k in key)


def _rand(n, seed):
    r = random.Random(seed)
    return bytes(r.randrange(256) for _ in range(n))


def _text(n, seed):
    r = random.Random(seed)
    words = [b'CQ', b'Packet', b'Radio', b'Mailbox', b'Hallo', b'73', b'de', b'MD3ABC', b'Wetter', b'Digi', b'Node']
    out = bytearray()
    i = 0
    while len(out) < n:
        out += r.choice(words) + (b'\r' if i % 9 == 8 else b' ')
        i += 1
    return bytes(out[:n])


class _Result:
    def __init__(self, key):
        self.key = key
        self.ok = {}            # check name -> (bool, detail)
        self.figures = {}
        self.early = []

    def check(self, name, cond, detail=''):
        self.ok[name] = (bool(cond), detail)


def _finish(s, res, t0, payload):
    """ disconnect A right after the work, wait for both ends, take the figures """
    a = s.a.conn
    a.conn_disco()
    ended = s.run_until(lambda: a.closed and (s.b.conn is None or s.b.conn.closed), END_MAX_S)
    res.check('ende', ended, f'A state {a.l3_state_id}, B state {s.b.conn.l3_state_id if s.b.conn else None}')
    res.figures = s.figures(payload, t0)
    res.early = s.early_repeats()
    FIGURES[_desc(res.key)] = res.figures


def run_text(hoeren, fremd, seed, n=3000):
    """ text both ways at the same time (a QSO with long answers), then A disconnects """
    key = ('text', hoeren, fremd, seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    da, db = _text(n, seed), _text(n // 2, seed + 100)
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd) as s:
        res.check('verbunden', s.connect())
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        a.send_data(da)
        b.send_data(db)
        done = s.run_until(lambda: bytes(b.rx_data) == da and bytes(a.rx_data) == db, WORK_MAX_S)
        res.check('daten', done, f'A->B {len(b.rx_data)}/{len(da)}, B->A {len(a.rx_data)}/{len(db)}')
        res.check('unverfaelscht', da.startswith(bytes(b.rx_data)) and db.startswith(bytes(a.rx_data)))
        _finish(s, res, t0, len(da) + len(db))
    _RUNS[key] = res
    return res


def run_disc_full_buffer(hoeren, fremd, seed, n=2000):
    """ A gives the data and disconnects at once (buffer full): B must get everything before the link ends """
    key = ('disc_voll', hoeren, fremd, seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    da = _text(n, seed + 7)
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd) as s:
        res.check('verbunden', s.connect())
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        a.send_data(da)
        a.conn_disco()
        ended = s.run_until(lambda: a.closed and b.closed, WORK_MAX_S)
        res.check('ende', ended, f'A state {a.l3_state_id}, B state {b.l3_state_id}')
        res.check('daten', bytes(b.rx_data) == da, f'{len(b.rx_data)}/{len(da)}')
        res.figures = s.figures(len(da), t0)
        res.early = s.early_repeats()
        FIGURES[_desc(key)] = res.figures
    _RUNS[key] = res
    return res


# ---------------------------------------------------------------- file transfer

def _ft():
    from tests.ft_loopback import ft_env
    from ax25.ax25_ft.ax25FileTransfer import FileTransport
    return ft_env, FileTransport


def run_ft(proto, hoeren, fremd, seed, n=2500, **sim_kw):
    key = ('ft', proto, hoeren, fremd, seed, n) + tuple(sorted(sim_kw.items()))
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    ft_env, FileTransport = _ft()
    tmp = tempfile.mkdtemp(prefix='funk_ft_')
    try:
        src_dir, dl = os.path.join(tmp, 'src'), os.path.join(tmp, 'dl')
        os.makedirs(src_dir)
        os.makedirs(dl)
        data = _rand(n, seed + 31)
        path = os.path.join(src_dir, 'funk.bin')
        with open(path, 'wb') as f:
            f.write(data)
        os.utime(path, (FILE_MTIME, FILE_MTIME))     # DIDADIT/YAPP send the file time: same bytes every run
        def files():
            out = []
            for base, _d, names in os.walk(dl):
                out += [os.path.join(base, n) for n in names]
            return out

        def arrived():
            # one file, any name (AutoBin / DIDADIT send the name in capitals)
            got = files()
            if len(got) != 1:
                return False
            with open(got[0], 'rb') as f:
                return f.read() == data

        with ft_env(dl), FunkSim(seed=seed, hoeren=hoeren, fremd=fremd, **sim_kw) as s:
            res.check('verbunden', s.connect())
            a, b = s.a.conn, s.b.conn
            t0 = s.clock.now
            ft = FileTransport(filename=path, protocol=proto, connection=a, tx_wait=0, direction='TX')
            ft.ft_init()
            a.ft_queue.append(ft)
            # until the file is there, or both transfer ends are gone (finished or given up)
            done = s.run_until(lambda: arrived() or (s.clock.now > t0 + 30 and a.ft_obj is None and not a.ft_queue
                                                     and b.ft_obj is None), WORK_MAX_S)
            res.check('daten', done and arrived(), f'tx {a.ft_obj}, rx {b.ft_obj}, '
                                                   f'files {[(os.path.basename(f), os.path.getsize(f)) for f in files()]}')
            eng = getattr(ft.class_protocol, 'engine', None)
            res.check('kein_fehler', not getattr(eng, 'error', ''), f'engine error {getattr(eng, "error", "")!r}')
            _finish(s, res, t0, n)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    _RUNS[key] = res
    return res


def run_7plus(hoeren, fremd, seed, n=3000):
    """ 7PLUS has no transfer engine: the parts go as text (as in a mail or a QSO), B decodes them """
    key = ('7plus', hoeren, fremd, seed, n)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from fnc import sevenplus as sp
    data = _rand(n, seed + 77)
    parts = sp.encode(data, 'funk.bin', part_lines=20)
    text = b''.join(parts)
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd) as s:
        res.check('verbunden', s.connect())
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        a.send_data(text)
        done = s.run_until(lambda: len(b.rx_data) >= len(text), WORK_MAX_S)
        found = sp.decode_mails([bytes(b.rx_data)])
        res.check('daten', done and len(found) == 1 and found[0].complete and found[0].data == data,
                  f'{len(b.rx_data)}/{len(text)}, {[(r.complete, r.missing) for r in found]}')
        _finish(s, res, t0, len(text))
    _RUNS[key] = res
    return res


# ---------------------------------------------------------------- BBS forward (FBB)

def run_fwd(hoeren, fremd, seed, mails_a=3, mails_b=2):
    """ A (MD1AAA) forwards to B (MD2BBB) and back with the real BBSConnection on both ends (FBB, AUTO mode).
        The FBB end: the side without mails sends FF, the other one FQ and disconnects; the FQ must arrive. """
    key = ('fwd', hoeren, fremd, seed, mails_a, mails_b)
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from unittest import mock
    from bbs.bbs_fwd_connection import BBSConnection
    from tests.test_bbs_fwd_w0rli_flow import Box
    ma = [('P' if i % 2 == 0 else 'B', 'MD3USR' if i % 2 == 0 else 'ALL',
           'MD2BBB.#TEST.DEU.EU' if i % 2 == 0 else 'WW', 'MD4ABC', f'{i + 1}{seed:02d}_MD1AAA')
          for i in range(mails_a)]
    mb = [('P', 'MD4ABC', 'MD1AAA.#TEST.DEU.EU', 'MD3USR', f'{i + 51}{seed:02d}_MD2BBB') for i in range(mails_b)]
    box_a, box_b = Box('MD2BBB', mails=ma), Box('MD1AAA', mails=mb)
    with mock.patch('bbs.bbs_fwd_connection.POPT_CFG.get_BBS_cfg', return_value={'enable_fwd': True}), \
            FunkSim(seed=seed, hoeren=hoeren, fremd=fremd) as s:
        fwd = {}

        def b_made(conn):
            conn.to_call_str = CALL_A
            # B's BOX CLI greets with SID and prompt; the forward end takes over the link
            conn.send_data(f'{box_b.sid()}\rWelcome\rMD2BBB>\r'.encode())
            fwd['b'] = BBSConnection(box_b.bbs, conn, tx=False)
            conn.bbs_connection = fwd['b']

        # A's forward end is there before the link is up, as in PoPT: B's SID can come right with the UA
        # (before: attached after connect(), green on R40 only because B sent its greeting twice, AX-D3)
        s.a.conn.to_call_str = CALL_B
        fwd['a'] = BBSConnection(box_a.bbs, s.a.conn, tx=True)
        s.a.conn.bbs_connection = fwd['a']
        s.b.on_conn = b_made
        t0 = s.clock.now
        res.check('verbunden', s.connect())
        a, b = s.a.conn, s.b.conn
        ended = s.run_until(lambda: a.closed and b.closed, WORK_MAX_S)
        res.check('ende', ended, f'A state {a.l3_state_id} fwd {fwd["a"]._state}, '
                                 f'B state {b.l3_state_id} fwd {fwd["b"]._state}')
        stored_b = sorted(m['bid'] for m in box_b.stored)
        stored_a = sorted(m['bid'] for m in box_a.stored)
        res.check('daten', stored_b == sorted(m[4] for m in ma) and stored_a == sorted(m[4] for m in mb),
                  f'B stored {stored_b}, A stored {stored_a}')
        res.check('acks', set(box_a.acks.values()) <= {'S+'} and len(box_a.acks) == mails_a
                  and set(box_b.acks.values()) <= {'S+'} and len(box_b.acks) == mails_b,
                  f'A acks {box_a.acks}, B acks {box_b.acks}')
        fq_from = [st.name for st in (s.a, s.b) if b'FQ' in bytes(st.conn.app_tx)]
        fq_rx = [st.name for st in (s.a, s.b) if b'FQ' in bytes(st.conn.app_rx_all)]
        res.check('fq', fq_from and fq_rx and fq_rx != fq_from, f'FQ sent by {fq_from}, received by {fq_rx}')
        res.check('fehler', box_a.errors() == 0 and box_b.errors() == 0, f'{box_a.errors()} / {box_b.errors()}')
        payload = len(a.app_tx) + len(b.app_tx)
        res.figures = s.figures(payload, t0)
        res.early = s.early_repeats()
        FIGURES[_desc(key)] = res.figures
    _RUNS[key] = res
    return res


# ---------------------------------------------------------------- CLI with long output

def run_cli(hoeren, fremd, seed, cmds=(b'H\r', b'MH\r', b'P\r', b'V\r')):
    """ A types commands, B answers with its real NODE CLI (tests/cli_fake.make_cli, output to B's link) """
    key = ('cli', hoeren, fremd, seed, tuple(cmds))
    if key in _RUNS:
        return _RUNS[key]
    res = _Result(key)
    from tests.cli_fake import make_cli
    with FunkSim(seed=seed, hoeren=hoeren, fremd=fremd) as s:
        cl = {}

        def b_made(conn):
            c, _sent = make_cli('NODE', call=CALL_A)
            c._connection.send_data.side_effect = lambda d, use_prp=False, **kw: conn.send_data(d)
            cl['b'] = c
            conn.app_rx = c.cli_exec

        s.b.on_conn = b_made
        res.check('verbunden', s.connect())
        a, b = s.a.conn, s.b.conn
        t0 = s.clock.now
        for cmd in cmds:
            mark = len(b.app_tx)
            a.send_data(cmd)
            s.run_until(lambda: len(b.app_tx) > mark and bytes(a.rx_data) == bytes(b.app_tx), WORK_MAX_S)
        res.check('daten', len(b.app_tx) > 500 and bytes(a.rx_data) == bytes(b.app_tx),
                  f'A got {len(a.rx_data)}/{len(b.app_tx)} byte of CLI output')
        _finish(s, res, t0, len(b.app_tx) + sum(len(c) for c in cmds))
    _RUNS[key] = res
    return res


# ---------------------------------------------------------------- tests

class TestChannelModel(unittest.TestCase):
    """ the model itself against the profile and the rules of the order """

    def _medium(self):
        c = Clock()
        return c, Medium(c, seed=3)

    def _run(self, c, m, seconds):
        for _ in range(int(seconds / 0.01)):
            m.step()
            c.now += 0.01

    def test_airtime_matches_the_capture(self):
        c, m = self._medium()
        got = []
        m.add(Radio('X', kiss_pers=255))
        m.add(Radio('Y'), lambda raw: got.append(c.now))
        m.hear('X', 'Y')
        m.radios['X'].send(bytes(15))
        self._run(c, m, 2)
        self.assertAlmostEqual(got[0] - 1000.0, 0.48, delta=0.03)       # TXD 0.38 s + 15 byte at 1200 Bd
        m.radios['X'].send(bytes(215))
        m.radios['X'].send(bytes(215))
        self._run(c, m, 6)
        self.assertAlmostEqual(got[2] - got[1], 1.43, delta=0.05)       # inside a burst: 215 byte ~ 1.5 s

    def test_half_duplex_sender_hears_nothing(self):
        c, m = self._medium()
        got = []
        m.add(Radio('X', kiss_pers=255, dcd_s=5.0), lambda raw: got.append('X'))
        m.add(Radio('Y', kiss_pers=255, dcd_s=5.0), lambda raw: got.append('Y'))
        m.hear('X', 'Y')
        m.radios['X'].send(bytes(100))
        m.step()
        c.now += 0.2
        m.radios['Y'].send(bytes(20))       # Y keys while X sends (DCD too slow): both lost, Y heard nothing
        self._run(c, m, 3)
        self.assertEqual(got, [])
        self.assertEqual(m.stats['halbduplex'], 2)

    def test_collision_despite_csma(self):
        c, m = self._medium()
        got = []
        m.add(Radio('X', kiss_pers=255))
        m.add(Radio('Y', kiss_pers=255))
        m.add(Radio('Z'), lambda raw: got.append(raw))
        for s in ('X', 'Y'):
            m.hear(s, 'Z')
        m.hear('X', 'Y')
        m.radios['X'].send(bytes(50))
        m.radios['Y'].send(bytes(50))       # same slot: both key at once
        self._run(c, m, 3)
        self.assertEqual(got, [])
        self.assertEqual(m.stats['kollision'], 2)

    def test_hidden_station_collides_at_the_receiver_only(self):
        c, m = self._medium()
        got = {'B': [], 'A': []}
        m.add(Radio('A', kiss_pers=255), lambda raw: got['A'].append(raw))
        m.add(Radio('H', kiss_pers=255))
        m.add(Radio('B'), lambda raw: got['B'].append(raw))
        m.hear('A', 'B')
        m.hear('H', 'B')                    # A and H do not hear each other
        m.radios['H'].send(bytes(200))
        self._run(c, m, 0.5)
        self.assertFalse(m.carrier('A', c.now), 'A must not see the hidden station')
        m.radios['A'].send(bytes(40))
        self._run(c, m, 4)
        self.assertEqual(got['B'], [])
        self.assertEqual(m.stats['kollision'], 2)

    def test_dcd_waits_for_a_heard_carrier(self):
        c, m = self._medium()
        got = []
        m.add(Radio('X', kiss_pers=255))
        m.add(Radio('Y', kiss_pers=255))
        m.add(Radio('Z'), lambda raw: got.append(raw))
        for a, b in (('X', 'Y'), ('X', 'Z'), ('Y', 'Z')):
            m.hear(a, b)
        m.radios['X'].send(bytes(100))
        self._run(c, m, 0.5)
        m.radios['Y'].send(bytes(30))
        self._run(c, m, 5)
        self.assertEqual(len(got), 2)
        self.assertEqual(m.stats['kollision'], 0)

    def test_foreign_traffic_has_the_rate_of_the_profile(self):
        prof = profile()
        per_min = len(prof['rahmen']) / prof['dauer_s'] * 60
        for mode in ('zeitplan', 'poisson'):
            with self.subTest(mode):
                c, m = self._medium()
                f = ForeignTraffic(m, mode, seed=5)
                for _ in range(int(1800 / 0.05)):
                    f.step()
                    c.now += 0.05
                self.assertAlmostEqual(f.sent / 30, per_min, delta=per_min * 0.25)

    def test_profile_is_anonymous(self):
        raw = open(os.path.join(os.path.dirname(__file__), 'data', 'funk_cb_2212.json'), encoding='utf-8').read()
        self.assertNotRegex(raw, r'[A-Z]{1,2}\d[A-Z]{1,3}')    # no call signs in the test data


class _Base(unittest.TestCase):
    def assertRun(self, res):
        bad = {k: d for k, (ok, d) in res.ok.items() if not ok}
        self.assertFalse(bad, _desc(res.key))
        hard = 'digi' in res.key or 'poisson' in res.key
        self.assertGreaterEqual(res.figures['durchsatz_Bps'], MIN_THROUGHPUT_BPS_HARD if hard else MIN_THROUGHPUT_BPS,
                                res.figures)
        self.assertLessEqual(res.figures['sendezeit_je_nutzbyte_ms'], MAX_AIR_MS_PER_BYTE, res.figures)

    def each(self, known=()):
        """ every variant and seed of the mode; 'known' (hoeren, fremd, seed) are left out here because a pinned
            test of their own holds them (expectedFailure with the finding id) """
        for hoeren, fremd in VARIANTS:
            for seed in SEEDS:
                if (hoeren, fremd, seed) not in known:
                    yield hoeren, fremd, seed


# long run seeds of a fixed finding, kept as a guard that runs in the short mode too
DIDADIT_GIVES_UP = (('digi', 'zeitplan', 9),)    # long set: wanted abort on a bad channel (own test below)


def _didadit_qso_after_abort(seed, n=6000):
    """ what B's QSO window shows from the start of a DIDADIT transfer until both ends are gone """
    ft_env, FileTransport = _ft()
    tmp = tempfile.mkdtemp(prefix='funk_ft_')
    try:
        src, dl = os.path.join(tmp, 'src'), os.path.join(tmp, 'dl')
        os.makedirs(src)
        os.makedirs(dl)
        path = os.path.join(src, 'funk.bin')
        with open(path, 'wb') as f:
            f.write(_rand(n, seed + 31))
        os.utime(path, (FILE_MTIME, FILE_MTIME))
        with ft_env(dl), FunkSim(seed=seed, hoeren='digi', fremd='zeitplan') as s:
            s.connect()
            a, b = s.a.conn, s.b.conn
            t0, n0 = s.clock.now, len(b.rx_data)
            ft = FileTransport(filename=path, protocol='DIDADIT', connection=a, tx_wait=0, direction='TX')
            ft.ft_init()
            a.ft_queue.append(ft)
            s.run_until(lambda: s.clock.now > t0 + 30 and a.ft_obj is None and not a.ft_queue and b.ft_obj is None,
                        WORK_MAX_S)
            return bytes(b.rx_data[n0:])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


BBS_F1_SEEDS = (4, 5, 11)       # FBB forward through the digi, 5 + 3 mails (BBS-F1, fixed 1a8a8498)


class TestTextQso(_Base):
    def test_text_both_ways_then_disconnect(self):
        for v in self.each():
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_text(*v, n=8000 if LANG else 3000))

    def test_disconnect_with_full_buffer_loses_nothing(self):
        for v in self.each():
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_disc_full_buffer(*v))


class TestFileTransfer(_Base):
    PROTOS = ('AutoBin', 'Yapp')

    def test_file_arrives_unchanged(self):
        for proto in self.PROTOS:
            for v in self.each():
                with self.subTest(' '.join(map(str, (proto,) + v))):
                    self.assertRun(run_ft(proto, *v, n=6000 if LANG else 2500))

    def test_yapp_over_the_digi_arrives(self):
        """ YAPP through the digi (every frame twice on air), seeds of the long run. Green on R40; on R41b (poll
            first after T1) the receiver sees no data for over 120 s in these runs and aborts on its Tc, a partial
            file stays (seed 2: 625 of 6000 byte) - see the report FUNK_CB_2212_GRUPPE2. Fixed in R41 (FT-F2,
            feature/ft-radio-r41 d64994e3). """
        for seed in (2, 9):
            with self.subTest(seed=seed):
                self.assertRun(run_ft('Yapp', 'digi', 'zeitplan', seed, n=6000))

    def test_didadit_file_arrives_unchanged(self):
        for v in self.each(known=DIDADIT_GIVES_UP):
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_ft('DIDADIT', *v, n=6000 if LANG else 2500))

    @unittest.skipUnless(LANG, 'seed 9 is in the long set only')
    def test_didadit_bad_channel_receiver_gives_up(self):
        """ known, wanted (DEV-FileTransfer 22.12., FILETRANSFER>TESTWACHE-25): digi zeitplan seed 9, 6000 octets -
            the answers of B to A's polls are lost for 180 s over the digi; B's DIDADIT gives up in RECV after
            HEARD_MAX timeouts without a DIDADIT byte (security review FT-F2 S1), the link lives on. The part
            stays in the resume store for a new sending. """
        res = run_ft('DIDADIT', 'digi', 'zeitplan', 9, n=6000)
        ok, detail = res.ok['daten']
        self.assertFalse(ok, 'seed 9 now arrives: take it out of DIDADIT_GIVES_UP')
        self.assertIn(".popt-part', 4096)", detail)
        self.assertTrue(res.ok['verbunden'][0] and res.ok['ende'][0], res.ok)

    @unittest.skipUnless(LANG, 'seed 9 is in the long set only')
    def test_didadit_after_giving_up_no_blocks_in_the_qso(self):
        """ after B's timeout abort A's blocks still coming show up as binary in B's QSO window (1152 octets).
            8c369a61 (drain after a timeout abort) takes the first block only: the rest of A's L2 buffer comes
            every 20-55 s until 1828 s, the drain ends after 15 s quiet - 1024 octets still in the QSO """
        qso = _didadit_qso_after_abort(9)
        binary = sum(not (32 <= c < 127 or c in (9, 10, 13)) for c in qso)
        self.assertLess(binary, 16, f'{len(qso)} octets in the QSO of B, {binary} not text: {qso[:60]!r}')

    def test_didadit_block_longer_than_the_timeout(self):
        """ FT-F1 as small as it gets: no loss, no foreign traffic, only the answer delay of the profile. A block
            of 2048 byte then takes longer than didadit_timeout_s (120 s), although I frames arrive all the time.
            Today: the receiver counts only complete blocks as an answer, repeats its START inside the block, the
            sender (state SEND) aborts with '100 Unexpected block type'; a partial file stays. """
        res = run_ft('DIDADIT', 'alle', None, 1, n=2500, peer='winbox', rauschen=0.0)
        self.assertEqual({k: d for k, (ok, d) in res.ok.items() if not ok}, {})

    def test_7plus_as_text(self):
        try:
            from fnc import sevenplus  # noqa: F401
        except ImportError:
            self.skipTest('fnc.sevenplus not in this tree')
        for v in self.each():
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_7plus(*v))


class TestBbsForward(_Base):
    def test_fbb_several_mails_both_ways_fq_arrives(self):
        for v in self.each():
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_fwd(*v, mails_a=5 if LANG else 3, mails_b=3 if LANG else 2))

    # BBS-F1 (TESTWACHE 22.12., fixed by DEV-BBS 1a8a8498, R42): A's dead connection timeout (t_o_dead_conn, 5 min)
    # ran from handing its mails to L2; on the digi they were still on the way after 5 min, A ended the forward
    # while B's proposals were in flight (no FQ, B's mails lost). Now the timer restarts while A's L2 backlog shrinks.
    def test_fbb_over_the_digi_ends_by_protocol(self):
        for seed in BBS_F1_SEEDS:
            with self.subTest(seed=seed):
                self.assertRun(run_fwd('digi', 'zeitplan', seed, mails_a=5, mails_b=3))


class TestCliSession(_Base):
    def test_long_cli_output_arrives(self):
        for v in self.each():
            with self.subTest(' '.join(map(str, v))):
                self.assertRun(run_cli(*v))


class TestLinkResetSlowPeer(unittest.TestCase):
    """ The slow peer (answer delay of the WinBox in the recording, up to 32 s) gets A's SABM twice (A's T1 runs
        out first) and answers both with UA. The second UA meets A connected: A resets the running link with a new
        SABM, and the reset loses or doubles I frames (seed 6: 128 byte of the help text missing; seed 9: one frame
        twice; FBB: the forward breaks off, nothing stored). Fixed seeds of the long run that show it. """

    CASES = (('cli', 'alle', 'zeitplan', 6), ('cli', 'versteckt', 'zeitplan', 9), ('fwd', 'alle', 'zeitplan', 6))

    def test_double_sabm_to_a_slow_peer_loses_nothing(self):
        for kind, hoeren, fremd, seed in self.CASES:
            with self.subTest(f'{kind} {hoeren} {fremd} {seed}'):
                res = run_cli(hoeren, fremd, seed) if kind == 'cli' else run_fwd(hoeren, fremd, seed)
                bad = {k: v[1] for k, v in res.ok.items() if not v[0]}
                self.assertEqual(bad, {}, res.figures)
                self.assertEqual(res.figures.get('link_reset_l2'), 0, 'the running link was reset (SABM)')


class TestRepeatRules(unittest.TestCase):
    """ over every run of this module (the runs are cached; alone this runs the text QSO) """

    @classmethod
    def _runs(cls):
        if not _RUNS:
            for hoeren, fremd in VARIANTS:
                for seed in SEEDS:
                    run_text(hoeren, fremd, seed, n=8000 if LANG else 3000)
        return list(_RUNS.values())

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D2, rest on r41 -> R42): a frame repeated again 1.3 s after its
    # first repetition, no REJ, no F (likely the peer's RR P command in timer recovery); main part fixed in R41b
    def test_no_repetition_before_t1_lower_bound(self):
        bad = [(_desc(r.key), e) for r in self._runs() for e in r.early if 'T1 lower bound' in e]
        self.assertEqual(bad[:10], [], f'{len(bad)} early repetitions')

    @unittest.expectedFailure   # TESTWACHE 22.12. (AX-D1, rest on r41 -> R42): same repeat as AX-D2 above, without poll
    def test_t1_repetition_polls_first(self):
        bad = [(_desc(r.key), e) for r in self._runs() for e in r.early if 'without poll' in e]
        self.assertEqual(bad[:10], [], f'{len(bad)} repetitions without poll or REJ')


def tearDownModule():
    path = os.environ.get('POPT_FUNK_ZAHLEN')
    if path and FIGURES:
        with open(path, 'w', encoding='utf-8') as f:
            json.dump(FIGURES, f, indent=1, sort_keys=True)
    elif FIGURES and os.environ.get('POPT_FUNK_ZEIGEN'):
        for k, v in sorted(FIGURES.items()):
            print(k, v, file=sys.stderr)


if __name__ == '__main__':
    unittest.main()
