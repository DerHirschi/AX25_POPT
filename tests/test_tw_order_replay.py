"""
TESTWACHE-206 R (KOORDINATION>CORE-279, user question 31.12.): the order of the texts, checked on replays.

The versioned fixtures (tests/data/axip_replay, replay_axip_anon_excerpt) and the corpus keep no text: payloads are
scrubbed or only their form (replay_anon: len, lines, character classes). So the peer's own lines (a node's
'*** connected to', its C text) cannot be read from them. What is checked is what PoPT itself makes of the
recorded flows (SABM/UA, I frames, retransmissions, REJ, DISC, silence) - its real layer 2, connection manager,
node CLI and QSO stream (tests/replay/l2_node.ReplayNode, the window model of test_qso_disc_order_r82), with
AXIP timing (TXD 0, T2 0.2 s) and two windows: the local one reads READ_LAG_S after the core's pump, the remote one
REMOTE_LAG_S.

The yardstick is the handbook (doc/AX25_PoPT.pdf), not the code:
  * "Systemnachrichten": what belongs to a connection ('*** Connected fm ...', '*** Disconnected') stands as a
    system line in the QSO window of the channel. Read here as: the connect line before the first received text
    of the connection, the end line after its last received text, once, and nothing received after it.
  * "Stationskennung {PoPT-...}": after the connection is up PoPT sends its ident line {PoPTNode-...} (node CLI).
    "Stationstexte und ihre Dateien" / "Prompt": the C text right after the ident (a station without .ctx sends
    none - so here), the prompt of the node CLI after that. Read on the QSO window's TX lines (the text as PoPT
    writes it): the first text of a connection begins with the ident, the ident once, nothing sent before the
    connect line or after the end line. The frames on the air are not the yardstick here: after a reset PoPT
    sends again what the recorded peer never acknowledged (AX.25).
  * Nothing doubled, nothing lost (TESTWACHE-206): every I frame of the peer gets a marked payload with its
    logical number in the link (a retransmission of the same N(S) the same number, AX.25 2.2 sequencing). In the
    QSO window a number stands at most once, rising, and without a gap - within one epoch: a reset of the link
    (the peer's SABM, FRMR or UA, PoPT's own SABM/FRMR/DM/DISC) begins a new one, AX.25 lets data in flight be
    lost or come again there. The recorded peer never hears PoPT's acknowledgements: after a reset it sends again
    what PoPT had taken already (b3, b6) - no finding.
Counter-check on PoPT: the end line as the bus event again (before the R82 fix, CORE-250) must be seen.
Hard case (KOORDINATION zu CORE-503): every source once more without the recorded waits (no_wait), the lines in
their order: 'nowait' one port round apart (REJ, retransmissions, the last text and its DISC within T2 - every
check), 'burst' all at one instant (the peer breaks AX.25 then: a lost number is excused, see BURST_EXCUSED).

Sources: a made-up excerpt (always); the AXIP fixtures with I frames (always); the corpus on ws
(POPT_FUNK_REPLAY_CI=1, one run at a time - RAM rule), its first POPT_FUNK_REPLAY_LINES lines (default 20000;
one folder with 50000 lines and both lags takes about 3 min on ws, 100000 lines about 6 min - over a block).
Calls MD<n>xxx or the corpus pseudonyms. Findings go to DEV-Testwache and the coordination, not fixed here.
"""
import collections
import os
import re
import unittest
from unittest import mock

from replay import ax25 as rax
from replay import corpus
from replay.corpus import call_str
from replay.l2_node import ReplayNode, own_calls_of, GUI_DRAIN_S
from ax25.ax25_l3.ax25Connection import AXIP_T2_AUTO_MAX
from core.ui_port.streams import Streams

LINES = int(os.environ.get('POPT_FUNK_REPLAY_LINES', '20000') or 0) or None
FOLDERS = ('cb_net_72h', 'cb_net_tcp24h')
DRAIN_S = 2 * 3600.0
SHOWN = 8                       # findings shown per kind
READ_LAG_S = 0.4                # the window reads the QSO ring this long after the core's pump (local)
REMOTE_LAG_S = 2.0              # the remote window: one network round more (P176 GC, 1-2 s seen)
LAGS = (READ_LAG_S, REMOTE_LAG_S)
NOWAIT_GAP_S = 0.05             # 'nowait': one round of the port between the lines (ReplayNode step_s)
MODES = {'timed': None, 'nowait': NOWAIT_GAP_S, 'burst': 0.0}
# 'burst' (every line at the same instant): the peer then sends I frames before PoPT's UA and DISCs before PoPT
# could acknowledge - AX.25 lets the receiver drop those, so a lost or skipped number is no finding there (b4: PoPT
# takes a later frame with the same N(S) modulo 8); and a peer's SABMs of a whole day reach one link before PoPT's
# first UA - PoPT writes 'Connected fm' for each (cb_net_tcp24h: 36 on one link; timed and nowait: one each).
# Order, doubling, nothing after the end line, the end line and the ident still count
BURST_EXCUSED = ('gap', 'connect_twice')
CONNECT = ('*** Connected fm ', '*** Connected to ')
END = '*** Disconnected fm '
IDENT = re.compile(r'\{PoPTNode-[^}\r]*\}')
MARK = re.compile(r'Q(\d+)\.(\d+)\.(\d+)\.(\d+)~')
BREAKS = ('SABM', 'SABME', 'FRMR', 'DM', 'DISC')     # PoPT's own frames that reset or end the link
OWN, PEER, PEER2, PEER3, PEER4 = 'MD1NOD', 'MD2PEE', 'MD3PEE', 'MD4PEE', 'MD5PEE'


class _Window:
    """ what the QSO window shows, in order (test_qso_disc_order_r82): a 'sysmsg' event at once, the stream when
    the window reads the ring """

    def __init__(self, streams):
        self.streams = streams
        self.lines = []             # (dir, text, uid)
        self.seq = {}

    def publish(self, kind, **f):
        if kind == 'sysmsg' and f.get('target') == 'qso':
            self.lines.append(('SYS', f.get('text', ''), f.get('uid', '')))

    def read(self):
        for ch_id, ring in self.streams.qso_channels().items():
            got = ring.read(self.seq.get(ch_id, 0))
            self.seq[ch_id] = got['seq']
            for e in got['entries']:
                text = bytes.fromhex(e['raw']).decode('latin-1') if 'raw' in e else e.get('text', '')
                self.lines.append((e['dir'], text, e.get('uid', '')))


class _Oracle:
    """ the logical number of each received I frame per link (AX.25 2.2): N(S) = V(R) is the next one, an N(S)
    seen before in this epoch (since the peer's last SABM) a retransmission of that one """

    def __init__(self):
        self.links = {}             # (peer, own) -> {'no', 'epoch', 'vr', 'n', 'hist', 'mod'}
        self.count = 0

    def frame(self, ax25, breaks) -> str:
        src, dst, typ = call_str(ax25.get('src')), call_str(ax25.get('dst')), ax25.get('type')
        key = (src, dst)
        old = self.links.get(key)
        if typ in ('SABM', 'SABME') or (typ in ('UA', 'FRMR') and old is not None):
            # a reset of the link (the peer's SABM, its FRMR, its UA to PoPT's SABM): AX.25 lets the data in
            # flight be lost or come again after it - a new epoch, the checks start anew there
            if old is None:
                self.count += 1
            mod = (128 if typ == 'SABME' else 8) if typ in ('SABM', 'SABME') else old['mod']
            self.links[key] = {'no': old['no'] if old else self.count, 'epoch': old['epoch'] + 1 if old else 1,
                               'vr': 0, 'n': 0, 'hist': {}, 'mod': mod}
            return ''
        link = old
        if typ != 'I' or link is None:
            return ''
        ns = ax25.get('ns')
        if not isinstance(ns, int):
            return ''
        if ns == link['vr']:
            link['n'] += 1
            link['hist'][ns] = link['n']
            link['vr'] = (link['vr'] + 1) % link['mod']
            n = link['n']
        elif ns in link['hist']:
            n = link['hist'][ns]
        else:
            return ''
        return f"Q{link['no']}.{link['epoch']}.{n}.{breaks.get(src, 0)}~"


class OrderReplay(ReplayNode):
    """ ReplayNode with the QSO stream and the window model instead of the bare drain, marked payloads and
    PoPT's own I frames per peer """

    def __init__(self, own_calls, read_lag_s=READ_LAG_S, **kw):
        super().__init__(own_calls, **kw)
        self.read_lag_s = float(read_lag_s)
        # AXIP (the fixtures and the corpus are AXUDP): no TX delay, T2 at most AXIP_T2_AUTO_MAX - the end of a
        # link then comes one T2 after the last text (test_qso_disc_order_r82); the connection reads its own copy
        # of the port config (POPT_CFG), the port its _port_cfg
        axip = dict(parm_TXD=0, parm_T2_auto=False, parm_T2=int(AXIP_T2_AUTO_MAX * 1000))
        self.cfg['port_cfgs'][0].update(axip)
        self.port._port_cfg.update(axip)
        self.streams = Streams()
        self.streams.qso_on = True
        self.window = _Window(self.streams)
        self._wire()
        self.oracle = _Oracle()
        self.breaks = collections.Counter()     # peer -> PoPT's own SABM/FRMR/DM/DISC to it so far
        self._mark = ''
        self._read_at = None
        self.marked = 0
        self._fill = mock.patch.object(rax, 'filler', self._filler)
        self._fill.start()

    def _wire(self):
        self.handler.ui_streams = self.streams
        self.handler.ui_events = self.window

    def close(self):
        if getattr(self, '_fill', None) is not None:
            self._fill.stop()
            self._fill = None
        super().close()

    def _filler(self, info):
        base = _FILLER(info)
        mark = self._mark.encode('ascii')
        if not mark or len(base) < len(mark) + 1:
            return base
        self.marked += 1
        return mark + base[len(mark):]

    def _tx(self, frame, ch=0):
        super()._tx(frame, ch)
        if str(getattr(frame.ctl_byte, 'flag', '?')) in BREAKS:
            self.breaks[frame.to_call.call_str] += 1

    def feed(self, line):
        ax25 = (line.get('frame') or {}).get('ax25') or {}
        self._mark = ''
        if line.get('dir') == 'in' and call_str(ax25.get('dst')) in self.own:
            self._mark = self.oracle.frame(ax25, self.breaks)
        super().feed(line)
        self._mark = ''

    def _step(self):
        drain = self.clock.now - self._last_drain >= GUI_DRAIN_S
        if drain:
            # ReplayNode drains (throws away) the QSO buffers here: the core's pump instead, the window reads the
            # ring READ_LAG_S later (test_qso_disc_order_r82: ui_streams_tk reads 0.25 s, the answer a round later)
            self.streams.pump_qso(self.handler)
            self.streams.announce(self.window)
            if self._read_at is None:
                self._read_at = self.clock.now + self.read_lag_s
            self._last_drain = self.clock.now
            self.handler.reset_mock()
            self._wire()
        if self._read_at is not None and self.clock.now >= self._read_at:
            self.window.read()
            self._read_at = None
        return self._step_port()

    def _step_port(self):
        port = self.port
        try:
            port._task_Port()
            if self.clock.now > port._TXD:
                port._tx_handler()
        except Exception as ex:     # noqa: BLE001  collected: a finding of the replay
            self.exceptions.append(('task', round(self.clock.now - (self.t0 or self.clock.now), 3), repr(ex)[:200]))
        self.conns_max = max(self.conns_max, len(port.connections))

    def finish(self, seconds=DRAIN_S):
        self.drain(seconds)
        for _ in range(3):
            self.streams.pump_qso(self.handler)
            self.window.read()


_FILLER = rax.filler


# ----------------------------------------------------------------------------------------------- the checks
def qso_findings(lines) -> dict:
    """ per connection (uid), on the QSO window's lines in their order:
        connect line first; the end line once, after everything else of the connection;
        received (RX): every number once, rising, no gap within one epoch, nothing before the connect line or
        after the end line;
        sent (TX, the text as PoPT writes it - not the frames, which a reset may send again): the first text of a
        connection begins with the ident {PoPTNode-...}, the ident once, nothing before the connect line or after
        the end line """
    out = collections.defaultdict(list)
    state = {}
    for direction, text, uid in lines:
        st = state.setdefault(uid, {'up': False, 'ended': False, 'last': None, 'seen': set(), 'tx': 0,
                                    'idents': 0})
        if direction == 'SYS':
            if text.startswith(CONNECT):
                if st['up'] and not st['ended']:
                    out['connect_twice'].append(uid)
                st.update(up=True, ended=False, last=None, seen=set(), tx=0, idents=0)
            elif text.startswith(END):
                if st['ended']:
                    out['end_twice'].append(uid)
                elif not st['up']:
                    out['end_without_connect'].append(uid)
                st['ended'] = True
            continue
        if direction == 'TX':
            if not st['up']:
                out['tx_before_connect'].append((uid, text[:40]))
            elif st['ended']:
                out['tx_after_end'].append((uid, text[:40]))
            m = IDENT.search(text)
            if st['tx'] == 0 and st['up'] and not st['ended']:
                if m is None:
                    out['no_ident'].append((uid, text[:60]))
                elif text[:m.start()].strip('\r\n '):
                    out['text_before_ident'].append((uid, text[:m.start()][:60]))
            st['tx'] += 1
            st['idents'] += len(IDENT.findall(text))
            if st['idents'] > 1:
                out['ident_twice'].append((uid, text[:60]))
                st['idents'] = -10 ** 6         # once per connection
            continue
        if direction != 'RX':
            continue
        for m in MARK.finditer(text):
            link, epoch, n, seg = (int(x) for x in m.groups())
            if not st['up']:
                out['rx_before_connect'].append((uid, m.group(0)))
            elif st['ended']:
                out['rx_after_end'].append((uid, m.group(0)))
            key = (link, epoch, n)
            if key in st['seen']:
                out['doubled'].append((uid, m.group(0)))
                continue
            st['seen'].add(key)
            last = st['last']
            if last is not None and last[:2] == (link, epoch):
                if n <= last[2]:
                    out['order'].append((uid, last, m.group(0)))
                elif n > last[2] + 1 and seg == last[3]:
                    out['gap'].append((uid, last, m.group(0)))
            st['last'] = (link, epoch, n, seg)
    for uid, st in state.items():
        if st['up'] and not st['ended']:
            out['no_end'].append(uid)
    return dict(out)


def _short(found: dict) -> dict:
    return {k: v[:SHOWN] for k, v in found.items()}


# ---------------------------------------------------------------------------------------------- the sources
def line(t, typ, src, dst, direction='in', **kw):
    ax25 = dict(src=[src, 0], dst=[dst, 0], type=typ, cr=kw.pop('cr', 'cmd'), pf=kw.pop('pf', 0))
    ax25.update(kw)
    return {'t': t, 'dir': direction, 'svc': 'axudp', 'peer': 'peer0', 'frame': {'ax25': ax25, 'crc': 1}}


def synthetic():
    """ made up: a link with text, a retransmission and a DISC; a second one ended by the peer's silence (T3/N2);
    a third one with a new SABM in the middle (L2 reset by the peer); a fourth one whose last text and DISC come in
    one receive pass """
    text = {'pid': 240, 'info': {'len': 24, 'lines': [24]}}
    out = [
        line(0.0, 'SABM', PEER, OWN, pf=1),
        line(0.5, 'I', PEER, OWN, nr=0, ns=0, **text),
        line(0.6, 'I', PEER, OWN, nr=0, ns=1, **text),
        line(2.0, 'I', PEER, OWN, nr=0, ns=1, pf=1, **text),      # retransmission: the same number
        line(2.5, 'I', PEER, OWN, nr=1, ns=2, **text),
        line(4.0, 'DISC', PEER, OWN, pf=1),
        line(5.0, 'SABM', PEER2, OWN, pf=1),
        line(5.5, 'I', PEER2, OWN, nr=0, ns=0, **text),
        line(5.6, 'I', PEER2, OWN, nr=0, ns=1, **text),                # then silent: PoPT ends the link
        line(6.0, 'SABM', PEER3, OWN, pf=1),
        line(6.5, 'I', PEER3, OWN, nr=0, ns=0, **text),
        line(7.0, 'SABM', PEER3, OWN, pf=1),                            # reset by the peer
        line(7.5, 'I', PEER3, OWN, nr=0, ns=0, **text),
        line(8.0, 'I', PEER3, OWN, nr=0, ns=1, **text),
        line(9.0, 'DISC', PEER3, OWN, pf=1),
        line(10.0, 'SABM', PEER4, OWN, pf=1),
        line(10.5, 'I', PEER4, OWN, nr=0, ns=0, **text),
        line(12.0, 'I', PEER4, OWN, nr=1, ns=1, **text),               # the last text and the DISC in one pass
        line(12.0, 'DISC', PEER4, OWN, pf=1),                           # (AXIP, test_qso_disc_order_r82)
    ]
    return out


def no_wait(lines, gap_s):
    """ KOORDINATION zu CORE-503 (hard case of the user's rule): the same lines in their order without the recorded
    waits - gap_s apart (NOWAIT_GAP_S: one round of the port, PoPT can answer; 0: a burst) """
    t0, i = None, 0
    for item in lines:
        t = item.get('t')
        if isinstance(t, (int, float)):
            t0 = t if t0 is None else t0
            item = dict(item, t=t0 + i * gap_s)
            i += 1
        yield item


def run(lines, own, finish_s=DRAIN_S, lag=READ_LAG_S, mode='timed'):
    with OrderReplay(own, read_lag_s=lag) as node:
        for item in (no_wait(lines, MODES[mode]) if mode != 'timed' else lines):
            node.feed(item)
        node.finish(finish_s)
        found = qso_findings(node.window.lines)
        if mode == 'burst':
            found = {k: v for k, v in found.items() if k not in BURST_EXCUSED}
        return node, found


class Synthetic(unittest.TestCase):
    def test_excerpt(self):
        for lag, mode in ((g, m) for m in MODES for g in LAGS):
            with self.subTest(read_lag_s=lag, mode=mode):
                node, qso = run(synthetic(), [OWN], lag=lag, mode=mode)
                self.assertEqual(node.errors.lines, [])
                self.assertEqual(node.exceptions, [])
                self.assertGreaterEqual(node.marked, 9)
                rx = [m.group(0) for d, t, _u in node.window.lines if d == 'RX' for m in MARK.finditer(t)]
                if mode != 'burst':     # every text of the excerpt is in sequence: all 10 reach the window
                    self.assertEqual(len(set(rx)), 10, node.window.lines[:40])
                self.assertEqual(_short(qso), {}, node.window.lines[:40])
                idents = {u for d, t, u in node.window.lines if d == 'TX' and IDENT.search(t)}
                self.assertEqual(len(idents), 4, node.window.lines[:40])

    def test_counter_r82_end_line_as_event(self):
        """ counter-check on PoPT itself: the end line as the bus event again (before the R82 fix, CORE-250) - it
        overtakes the received text, the check must see it """
        with mock.patch.object(Streams, 'end_line', return_value=False):
            node, qso = run(synthetic(), [OWN], lag=REMOTE_LAG_S)
        self.assertIn('rx_after_end', qso, [x for x in node.window.lines if PEER4 in x[2]])

    def test_checks_see_a_wrong_order(self):
        """ the checks themselves (made-up window lines): each kind of finding is seen """
        u = 'MD2PEE:MD1NOD'
        lines = [('RX', 'Q1.1.1.0~', u), ('TX', 'hello', u), ('SYS', CONNECT[0] + 'MD2PEE', u),
                 ('TX', 'hi\r{PoPTNode-x}\r', u), ('RX', 'Q1.1.2.0~Q1.1.2.0~', u), ('TX', '{PoPTNode-x}', u),
                 ('RX', 'Q1.1.4.0~', u), ('RX', 'Q1.1.3.0~', u), ('SYS', END + 'MD2PEE', u),
                 ('RX', 'Q1.1.5.0~', u), ('TX', 'late', u), ('SYS', END + 'MD2PEE', u),
                 ('SYS', CONNECT[0] + 'MD2PEE', u), ('TX', 'prompt>', u)]
        found = qso_findings(lines)
        self.assertEqual(sorted(found), ['doubled', 'end_twice', 'gap', 'ident_twice', 'no_end', 'no_ident', 'order',
                                         'rx_after_end', 'rx_before_connect', 'text_before_ident', 'tx_after_end',
                                         'tx_before_connect'])


def _axip_lines(name):
    """ an AXIP fixture (tests/data/axip_replay/<name>.txt, hex frames with '# t+<s> ...') as replay lines of
    the frames to the recorded node: the decoded frame, its info only as form """
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'axip_replay', name + '.txt')
    out = []
    with open(path) as fh:
        for raw in fh:
            if raw.startswith('#') or not raw.strip():
                continue
            hexpart, _, comment = raw.partition('#')
            m = re.search(r't\+([\d.]+)', comment)
            try:
                data = bytes.fromhex(hexpart.split()[0])
            except (ValueError, IndexError):
                continue
            frame = AX25Frame()
            try:
                frame.decode_ax25frame(data[:-2])
            except Exception:       # noqa: BLE001  a frame the decoder refuses stays out (counted by the caller)
                continue
            out.append(_as_line(frame, float(m.group(1)) if m else 0.0))
    return out


def _as_line(frame, t):
    c = frame.ctl_byte
    ax25 = {'src': [frame.from_call.call, frame.from_call.ssid], 'dst': [frame.to_call.call, frame.to_call.ssid],
            'type': str(c.flag), 'cr': 'cmd' if getattr(c, 'cmd', False) else 'resp', 'pf': int(bool(c.pf))}
    if c.flag == 'I':
        ax25.update(ns=c.ns, nr=c.nr, pid=240, info={'len': len(frame.payload),
                                                     'lines': [len(x) + 1 for x in bytes(frame.payload).split(b'\r')
                                                               if x]})
    elif c.flag in ('RR', 'RNR', 'REJ', 'SREJ'):
        ax25['nr'] = c.nr
    return {'t': t, 'dir': 'in', 'svc': 'axudp', 'peer': 'peer0', 'frame': {'ax25': ax25, 'crc': 1}}


AXIP_CASES = ('b3_frmr_link', 'b4_rej_repeat', 'b6_frmr_rej', 'b6_frmr_rej2')


class AxipFixtures(unittest.TestCase):
    """ the AXIP fixtures with I frames: both sides as peers of one PoPT node each (the recorded TNN node and its
    partner), the frames to that side in their order """

    def test_cases(self):
        for name in AXIP_CASES:
            lines = _axip_lines(name)
            self.assertTrue(lines, name)
            calls = sorted({call_str(x['frame']['ax25']['dst']) for x in lines})
            for own, lag, mode in ((c, g, m) for c in calls for g in LAGS for m in MODES):
                with self.subTest(case=name, own=own, read_lag_s=lag, mode=mode):
                    mine = [x for x in lines if call_str(x['frame']['ax25']['dst']) == own]
                    node, qso = run(mine, [own], lag=lag, mode=mode)
                    self.assertEqual(node.exceptions, [], name)
                    self.assertEqual(_short(qso), {}, f'{name} {own}: {node.window.lines[:30]}')


@unittest.skipUnless(any(corpus.corpus_dir(n) for n in FOLDERS),
                     f'no replay corpus (${corpus.ENV_CI}=1 or ${corpus.ENV})')
class Corpus(unittest.TestCase):
    """ ws only, one run at a time (RAM rule): the first LINES lines of each folder """

    def run_folder(self, name, mode='timed'):
        if not corpus.corpus_dir(name):
            self.skipTest(f'{name}: not here')
        path = os.path.join(corpus.corpus_dir(name), 'axudp.jsonl')
        own = own_calls_of(corpus.iter_lines(path, limit=20000))
        self.assertTrue(own, name)
        for lag in LAGS:
            with self.subTest(read_lag_s=lag):
                node, qso = run(corpus.iter_lines(path, svc='axudp', limit=LINES), own, lag=lag, mode=mode)
                rx = sum(1 for d, t, _u in node.window.lines if d == 'RX' for _m in MARK.finditer(t))
                ups = sum(1 for d, t, _u in node.window.lines if d == 'SYS' and t.startswith(CONNECT))
                idents = sum(1 for d, t, _u in node.window.lines if d == 'TX' and IDENT.search(t))
                print(f'\norder replay {name} lag {lag} {mode}: lines<= {LINES} marked={node.marked} rx_marks={rx} '
                      f'connects={ups} idents={idents} qso={ {k: len(v) for k, v in qso.items()} } '
                      f'exceptions={len(node.exceptions)}')
                self.assertGreater(rx, 0, name)
                self.assertEqual(_short(qso), {}, name)

    def test_cb_net_72h(self):
        self.run_folder('cb_net_72h')

    def test_cb_net_tcp24h(self):
        self.run_folder('cb_net_tcp24h')

    def test_cb_net_72h_no_wait(self):
        self.run_folder('cb_net_72h', mode='nowait')

    def test_cb_net_tcp24h_no_wait(self):
        self.run_folder('cb_net_tcp24h', mode='nowait')

    def test_cb_net_72h_burst(self):
        self.run_folder('cb_net_72h', mode='burst')

    def test_cb_net_tcp24h_burst(self):
        self.run_folder('cb_net_tcp24h', mode='burst')


if __name__ == '__main__':
    unittest.main()
