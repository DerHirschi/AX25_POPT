"""
TESTWACHE-206: the ways of the order matrix as a mixin; each form (test_tw_order_<form>.py) runs them on its own
three instances (harness.Net). Per way one connection of the user U on its own channel; checked at the end of each
way, at every place:

    stream      the elements in order (status line, C-text, prompt, '# ...' system line, the peer's first bytes,
                the rest before the DISC) - nothing of the target before its '*** connected to', nothing twice
    line        the stream equals the raw I-frame payloads on the relay (control of the stream reader)
    QSO local   its RX entries are the stream (nothing lost, nothing twice); U's own '*** Connected to' is the
                first entry of the connection before any RX, '*** Disconnected fm' the last one with nothing after
    QSO remote  the same entries as the local QSO (over the GUI listener, admin test login)
"""
import re
import time
import unittest

from tests.tw_order import harness as H


def known(number, why):
    """ a confirmed finding of the matrix (KOORDINATION numbers it): the way stays red until its owner's fix,
    then 'unexpected success' says the marker can go """
    def deco(fn):
        fn.__doc__ = f'{fn.__doc__ or ""} KNOWN {number}: {why}'
        return unittest.expectedFailure(fn)
    return deco


def P(call):
    """ the prompt of a node CLI station """
    return re.compile(re.escape(call) + r' \(\d\d:\d\d:\d\d\)>')


INVALID = ' # Invalid command'
IDENT = '{PoPTNode-'


class Session:
    def __init__(self, case, net, ch, dest=H.NODE, own=H.USER, axip_port=None):
        self.case, self.net, self.ch, self.dest, self.own = case, net, ch, dest, own
        self.marks = []
        self.seq0 = int(net.u.cmd('qso', ch=ch, since=0)['qso'].get('seq', 0))
        self.axip = ['127.0.0.1', axip_port or net.u_n]
        self.rx0 = int(net.u.cmd('rx_n')['n'])        # the stream of this connection only (same uid as before)
        self.uid = None
        self.note = ''
        self.ended = False
        self.t_connect = None

    def connect(self, marks=(), budget=40.0, then=''):
        self.t_connect = time.time()
        r = self.net.u.cmd('connect', dest=self.dest, own=self.own, axip=self.axip, ch=self.ch, then=then)
        self.case.assertIn('uid', r, r)
        self.uid = r['uid']
        self.case.addCleanup(self._cleanup)
        for c in self.net.u.cmd('conns').get('conns', []):
            if c['uid'] == self.uid:
                self.own = c['own']             # the call PoPT took (a call already in use gets an SSID)
        if then:
            self.note += f'(typed in state {r.get("then_state")})'
        return self.expect(marks, budget)

    def _cleanup(self):
        """ a way that failed leaves no connection behind (the next one would get another SSID) """
        def gone():
            return not any(c['uid'] == self.uid for c in self.net.u.cmd('conns').get('conns', []))
        if gone():
            return
        self.net.u.cmd('disc', uid=self.uid)
        if not H.wait_for(gone, 15.0, 0.3):
            self.net.u.cmd('disc', uid=self.uid, times=2)
            H.wait_for(gone, 10.0, 0.3)

    def send(self, text, marks=(), budget=40.0):
        r = self.net.u.cmd('send', uid=self.uid, text=text)
        self.case.assertTrue(r.get('ok'), r)
        return self.expect(marks, budget)

    def text(self) -> str:
        return self.net.stream(self.uid, self.rx0).decode('latin-1')

    def expect(self, marks, budget=40.0):
        self.marks += list(marks)
        if not marks:
            return self.text()
        got = H.wait_for(lambda: H.order_check(self.text(), self.marks)[0], budget)
        if not got:
            ok, _pos, why = H.order_check(self.text(), self.marks)
            self.fail_dump(f'stream order: {why}')
        return self.text()

    def wait_end(self, budget=60.0):
        """ U's connection is gone and the QSO has its end line """
        end_line = f'*** Disconnected fm {self.dest}'

        def done():
            q = self.qso_local()
            return q and q[-1] == ('SYS', end_line) or any(t == end_line for _d, t in q)
        if not H.wait_for(done, budget, 0.3):
            self.fail_dump('no end line in the local QSO')
        self.ended = True

    def qso_local(self):
        res = self.net.u.cmd('qso', ch=self.ch, since=self.seq0)['qso']
        return [e for e in H.qso_text(res)]

    def qso_entries_local(self):
        return self.net.u.cmd('qso', ch=self.ch, since=self.seq0)['qso'].get('entries', [])

    def qso_remote(self):
        res = self.net.remote_client().query('qso', ch_id=int(self.ch), since=self.seq0)
        return H.qso_text(res)

    def fail_dump(self, why):
        try:
            q = self.qso_local()
        except Exception as ex:     # noqa: BLE001
            q = repr(ex)
        try:
            rl = self.net.relay
            from axip_replay import decode_and_classify as _dc

            def _d(r):
                v = _dc(r['data'])
                f = v.frame
                return (r['label'], round(r['t_in'] - self.t_connect, 2), v.reason,
                        f and (f.from_call.call_str, f.to_call.call_str, [x.call_str for x in f.via_calls],
                               f.ctl_byte.flag))
            why += (f'\nrelay log {len(rl.log)}, last {[_d(r) for r in rl.log[-6:]]}'
                    f', U axip of {self.dest} {self.net.u.cmd("axip", call=self.dest)}'
                    f', N axip of {self.own} {self.net.n.cmd("axip", call=self.own)}')
        except Exception as ex:     # noqa: BLE001 - diagnosis only
            why += f'\nrelay diag {ex!r}'
        if 'frames [' not in why and self.t_connect:
            label = {self.net.u_n: 'N>U'}.get(self.axip[1]) or 'Z>U'
            why += '\nframes ' + repr(self.net.relay.describe(label, src=self.dest, dst=self.own,
                                                                 since=self.t_connect - 0.5, max_n=40))
        self.case.fail(f'{self.net.form} {why} {self.note}\nmarks {self.marks!r}\nstream {self.text()!r}\nqso {q!r}')

    def check(self, once=(), not_before=()):
        """ the checks of the three places; once: texts that must be in the stream exactly once (status lines);
        not_before: (text, line) - no text of the target before its status line """
        text = self.text()
        ok, _pos, why = H.order_check(text, self.marks)
        if not ok:
            self.fail_dump(f'stream order: {why}')
        for m in once:
            if text.count(m) != 1:
                self.fail_dump(f'{m!r} {text.count(m)}x in the stream')
        for early, line in not_before:
            i, j = text.find(early), text.find(line)
            if i >= 0 and (j < 0 or i < j):
                self.fail_dump(f'{early!r} before {line!r}')
        # control: the raw line (I frames N(S) in order, repeats once) - from the station U talks to. After U's own
        # DISC the peer's late I frames are not taken (AX.25: state 4); a frame that left the relay just before it
        # may be taken or not (the race of the two ways) - the stream is the line up to such a frame
        label = {self.net.u_n: 'N>U'}.get(self.axip[1]) or 'Z>U'
        back = label[2] + '>' + label[0]
        since = self.t_connect - 0.5
        frames = self.net.relay.i_frames(label, src=self.dest, dst=self.own, since=since)
        t_disc = self.net.relay.first(back, ('DISC',), src=self.own, dst=self.dest, since=since)
        line_text = b''.join(p for _t, p in frames).decode('latin-1')
        ok = line_text == text
        if not ok and t_disc is not None:
            acc = b''
            for k, (t_out, p) in enumerate(frames + [(None, b'')]):
                rest = frames[k:]
                if acc.decode('latin-1') == text and all(t >= t_disc - 0.5 for t, _p in rest):
                    ok = True
                    break
                acc += p
        if not ok:
            diag = self.net.relay.describe(label, src=self.dest, dst=self.own, since=since)
            self.fail_dump(f'stream != line (DISC of U at {t_disc})\nline {line_text!r}\nframes {diag!r}')
        # QSO local: one connection; its RX is the stream; the status line first, the end line last
        q = self.qso_local()
        rx = ''.join(t for d, t in q if d == 'RX')
        if rx != text:
            self.fail_dump(f'QSO RX != stream\nqso rx {rx!r}')
        con = f'*** Connected to {self.dest}'
        sys_i = [i for i, (d, t) in enumerate(q) if d == 'SYS' and t.strip('\r') == con]
        first_rx = next((i for i, (d, _t) in enumerate(q) if d == 'RX'), None)
        if len(sys_i) != 1:
            self.fail_dump(f'QSO: {con!r} {len(sys_i)}x')
        if first_rx is not None and first_rx < sys_i[0]:
            self.fail_dump(f'QSO: RX before {con!r}')
        if self.ended:
            end_line = f'*** Disconnected fm {self.dest}'
            ends = [i for i, (d, t) in enumerate(q) if d == 'SYS' and t == end_line]
            if len(ends) != 1 or ends[0] != len(q) - 1:
                self.fail_dump(f'QSO: end line {len(ends)}x / not last')
        # QSO remote: the same entries
        rq = H.wait_for(lambda: (lambda r: r if r == q else None)(self.qso_remote()), 10.0, 0.3)
        if rq != q:
            self.fail_dump(f'QSO remote != local\nremote {self.qso_remote()!r}')
        return text, q


class WaysCore:
    """ mixin, the core of the matrix (PreRelease): L2 direct, C <node> over NET/ROM L4, reconnected, ends by the
    peer and by the user; self.net (harness.Net, class level, routes up) """
    net = None

    # ------------------------------------------------------------ direct L2 (U -> N)
    def test_01_l2_direct_user_disc(self):
        s = Session(self, self.net, 1)
        s.connect([IDENT, 'CTX-N line one', 'CTX-N line two', P(H.NODE)])
        s.send('XYZZY\r', [INVALID, P(H.NODE)])
        self.net.u.cmd('send', uid=s.uid, text='XYZZY\r')       # the rest is still on its way: the user goes
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=(IDENT,))

    def test_02_l2_direct_peer_bye(self):
        s = Session(self, self.net, 2)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('B\r', ['BYE-N 73'])
        s.wait_end()
        s.check(once=(IDENT, 'BYE-N 73'))

    def test_03_l2_direct_peer_sysop_disc(self):
        s = Session(self, self.net, 3)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        self.net.n.cmd('send', peer=H.USER, own=H.NODE, text='SYSOP-N rest one\rSYSOP-N rest two\r')
        self.net.n.cmd('disc', peer=H.USER, own=H.NODE)
        s.expect(['SYSOP-N rest one', 'SYSOP-N rest two'])
        s.wait_end()
        s.check(once=('SYSOP-N rest two',))

    def test_04_l2_direct_both_send_at_once(self):
        """ the node's sysop types at the connect, the user types the moment the link is up while the C-text is
        on its way: full duplex """
        self.assertTrue(self.net.n.cmd('autosend', own=H.NODE, text='SYSOP-N early\r').get('ok'))
        s = Session(self, self.net, 4)
        s.connect()
        # as soon as the link is up (state 5, the UA came; before it: GCV-53, test_04b) - the C-text is under way
        H.wait_for(lambda: any(c['uid'] == s.uid and c['state'] == 5
                               for c in self.net.u.cmd('conns').get('conns', [])), 10.0, 0.002)
        r = self.net.u.cmd('send', uid=s.uid, text='XYZZY\r')
        s.note += f'(typed in state {r.get("state")})'
        s.expect([IDENT, 'CTX-N line two', P(H.NODE), INVALID, P(H.NODE)])
        s.expect([])
        H.wait_for(lambda: 'SYSOP-N early' in s.text(), 20)
        self.assertIn('SYSOP-N early', s.text())
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=(IDENT, 'SYSOP-N early', INVALID))

    @known('GCV-53', 'S2 _accept clears the send buffer: the line typed before the UA never goes out (TX echo shown)')
    def test_04b_l2_user_types_while_link_set_up(self):
        """ the user types into the channel right after the connect request (before the UA): the line goes out
        once the link is up and gets its answer - nothing lost """
        s = Session(self, self.net, 8)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE), INVALID, P(H.NODE)], then='XYZZY\r')
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=(IDENT, INVALID))

    # ------------------------------------------------------------ C <node> over NET/ROM L4, reconnected
    def test_05_l4_node_and_back(self):
        s = Session(self, self.net, 5)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('C ZZZ3\r', ['Interlink setup', '*** Connected to ZZZ3:MD3ZZZ', IDENT, 'CTX-Z hello', P(H.ZNODE)])
        s.send('XYZZY\r', [INVALID, P(H.ZNODE)])
        s.send('Q\r', ['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        s.send('B\r', ['BYE-N 73'])
        s.wait_end()
        s.check(once=('*** Connected to ZZZ3:MD3ZZZ', '*** Reconnected to NOD2:MD2NOD', 'CTX-Z hello', 'BYE-Z 73',
                      'BYE-N 73'),
                not_before=(('CTX-Z', '*** Connected to ZZZ3'),))

    def test_06_l4_node_target_sysop_at_once(self):
        """ the target's sysop types the moment the circuit is up: behind the status line """
        self.assertTrue(self.net.z.cmd('autosend', own=H.ZNODE, text='SYSOP-Z early\r').get('ok'))
        s = Session(self, self.net, 6)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('C ZZZ3\r', ['Interlink setup', '*** Connected to ZZZ3:MD3ZZZ', 'CTX-Z hello', P(H.ZNODE)])
        H.wait_for(lambda: 'SYSOP-Z early' in s.text(), 20)
        s.send('Q\r', ['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=('*** Connected to ZZZ3:MD3ZZZ', 'SYSOP-Z early', 'CTX-Z hello', '*** Reconnected to NOD2:MD2NOD'),
                not_before=(('CTX-Z', '*** Connected to ZZZ3'), ('SYSOP-Z', '*** Connected to ZZZ3')))

    @known('GCV-50', 'after the abort the circuit still says connected / C-text / reconnected')
    def test_06b_l4_user_types_ahead(self):
        """ the user types behind 'C ZZZ3' before the circuit is up: TNN aborts the setup (any input), the user is
        back at the node prompt - then nothing of the aborted circuit may come any more (no '*** Connected to', no
        C-text of the target, no '*** Reconnected to') """
        s = Session(self, self.net, 7)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('C ZZZ3\rXYZZY\r', ['Interlink setup', P(H.NODE)])
        time.sleep(4.0)                     # what the aborted circuit still brings
        text = s.text()
        tail = text[text.find('Interlink setup'):]
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=('Interlink setup',))
        for late in ('*** Connected to ZZZ3', 'CTX-Z', '*** Reconnected to'):
            self.assertNotIn(late, tail, f'{self.net.form}: after the abort {late!r}: {tail!r}')



class WaysMore:
    """ mixin, the additions: onward connects L2 -> L2 and L4 -> L2, downlink, box, timeout """
    net = None

    # ------------------------------------------------------------ onward connects
    def test_07_l2_to_l2(self):
        s = Session(self, self.net, 7)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send(f'C {H.ZPLAIN} 0\r', [f'*** Connected to {H.ZPLAIN}', IDENT, 'CTX-X plain', P(H.ZPLAIN)])
        s.send('Q\r', ['BYE-X 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        s.send('B\r', ['BYE-N 73'])
        s.wait_end()
        s.check(once=(f'*** Connected to {H.ZPLAIN}', '*** Reconnected to NOD2:MD2NOD', 'CTX-X plain'),
                not_before=(('CTX-X', f'*** Connected to {H.ZPLAIN}'),))

    def test_08_l4_to_l2(self):
        s = Session(self, self.net, 8)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('C ZZZ3\r', ['*** Connected to ZZZ3:MD3ZZZ', 'CTX-Z hello', P(H.ZNODE)])
        s.send(f'C {H.TGT}\r', [f'*** Connected to ', 'CTX-T target', P(H.TGT)])
        s.send('Q\r', ['BYE-T 73', '*** Reconnected to ZZZ3:MD3ZZZ', P(H.ZNODE)])
        s.send('Q\r', ['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=('*** Reconnected to ZZZ3:MD3ZZZ', '*** Reconnected to NOD2:MD2NOD', 'CTX-T target'),
                not_before=(('CTX-T', f'{H.TGT}\r'),))

    @known('GCV-51', "the downlink node says its own '*** Connected to' and '*** Reconnected to ZZZ3'")
    def test_09_downlink(self):
        """ 'C TGT1' at N: NET/ROM L4 to Z, Z makes the AX.25 downlink to MD1TGT (an L link of Z) """
        s = Session(self, self.net, 9)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send(f'C {H.TGT_ALIAS}\r', ['*** Connected to ', 'CTX-T target', P(H.TGT)])
        s.send('Q\r', ['BYE-T 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        text, _q = s.check(once=('CTX-T target', '*** Reconnected to NOD2:MD2NOD'),
                           not_before=(('CTX-T', '*** Connected to '),))
        tail = text[text.find('Interlink setup'):]
        # one status line each way, as for any 'C <node>' (the downlink of Z says no line of its own)
        self.assertEqual(tail.count('*** Connected to '), 1, f'{self.net.form}: {tail!r}')
        self.assertEqual(tail.count('*** Reconnected to '), 1, f'{self.net.form}: {tail!r}')

    # ------------------------------------------------------------ box as target
    @staticmethod
    def _box_language(s):
        """ a new user of the box chooses the language first (once per user) """
        if H.wait_for(lambda: 'choose a language' in s.text(), 3.0):
            s.send('1\r')
            time.sleep(2.0)

    def test_10_box_over_node(self):
        s = Session(self, self.net, 10)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send(f'C {H.ZBOX}\r', [f'*** Connected to {H.ZBOX_ALIAS}:{H.ZBOX}', 'CTX-B box'])
        self._box_language(s)
        s.send('B\r', ['*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        s.check(once=(f'*** Connected to {H.ZBOX_ALIAS}:{H.ZBOX}', 'CTX-B box', '*** Reconnected to NOD2:MD2NOD'),
                not_before=(('CTX-B', '*** Connected to '),))

    def test_11_box_direct(self):
        s = Session(self, self.net, 1, dest=H.ZBOX, axip_port=self.net.u_z)
        s.connect(['CTX-B box'])
        self._box_language(s)
        s.send('B\r')
        s.wait_end()
        s.check(once=('CTX-B box',))

    # ------------------------------------------------------------ timeout (last: the dead line)
    def test_99_timeout(self):
        s = Session(self, self.net, 2)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        self.net.relay.drop = True
        try:
            self.net.u.cmd('send', uid=s.uid, text='XYZZY\r')
            s.wait_end(budget=120.0)
        finally:
            self.net.relay.drop = False
        s.check(once=(IDENT,))


class Ways(WaysCore, WaysMore):
    """ all ways """
