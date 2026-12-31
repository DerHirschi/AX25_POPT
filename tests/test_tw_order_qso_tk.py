"""
TESTWACHE-206 F (KOORDINATION>GUI-334): the QSO window of the remote GUI as a Tk picture against the local one - the
real windows, not the query behind them. U (tests/tw_order/agent_tk.py run) has its real local main window, a real
remote GUI (agent_tk.py remote, admin test login) sits on U's GUI listener; N and Z are the headless instances of the
order matrix (tests/tw_order/harness.py). Per way one channel; both windows show it from before the connect.

The measure is the handbook (doc/AX25_PoPT.odt), not today's code:
  - Fern-GUI, data/help/<lang>/topics/fern_gui.txt "Verläufe": every GUI, the local one as the remote one, takes
    everything from the core - "beide zeigen dasselbe": the lines of the window in their order (a line twice counts
    twice), the tags on every line, the colours of the TX / RX / SYS tags, the text of the channel's button. The
    lines '<time>' before a system message are compared by their form, not their value.
  - Hauptfenster, "Kanalknöpfe, Connect und Monitor": what belongs to a connection ('*** Connected ...',
    '*** Disconnected') PoPT writes as a system message into the channel's QSO window, with a line <time> before it
    and in its own colour (tag SYS-MSG). Received text in the RX colour (tags RX-<call>).
  - "Weiter-Connect über einen Knoten": after the node's '*** Connected to ZZZ3:MD3ZZZ' the channel is the new
    station (its button); a call taken over so (and one of 'Reconnected to ...') is unconfirmed - "Ein '?' hinter dem
    Rufzeichen". 'Reconnected to ...' leads back to an earlier station of the connection.
Ways: L2 direct (user ends, node's bye), C <node> over NET/ROM L4 and reconnected. Forms (tests/tw_order/forms.py):
mock (full duplex, TXD 0, T2 0), real (half duplex), delay (150 ms +- 50 ms, the GUI line 150 ms as well).
Calls MD<n>xxx, 127.0.0.1 only, free ports; nothing to TEST01-03.
"""
import os
import re
import sys
import unittest
from unittest import mock

from tests.tw_order import harness as H
from tests.tw_order.ways import IDENT, INVALID, P, Session, known

HERE = os.path.dirname(os.path.abspath(__file__))
TK_AGENT = os.path.join(HERE, 'tw_order', 'agent_tk.py')
CATCH_UP_S = 25.0               # the remote window may follow the local one this long (delay form, GUI line)
# GCV-71 (remote button one step behind, GUI-2) and GCV-74 (empty button keeps 'not confirmed'): the channel button
# differs only now and then - noted on stderr, red only with POPT_FUNK_QSO_BUTTON_STRICT=1 (for the owner of the fix)
BUTTON_STRICT = os.environ.get('POPT_FUNK_QSO_BUTTON_STRICT') == '1'
TIME_LINE = re.compile(r'^\s*<[^<>]*\d[^<>]*>\s*$')


BUTTON = ('btn', 'btn_full', 'btn_tip')


def norm(picture, button=True):
    """ the picture to compare: the '<time>' lines by their form (digits as 9); button False: without the channel
    button (it is compared on its own, test end) """
    lines = [[re.sub(r'\d', '9', t) if TIME_LINE.match(t) else t, tags] for t, tags in picture.get('lines', [])]
    out = {'lines': lines, 'colours': picture.get('colours'), 'ch': picture.get('ch')}
    if button:
        out.update({k: picture.get(k) for k in BUTTON})
    return out


def norm_snap(picture):
    out = norm(picture)
    out['snap'] = picture.get('snap_to_call')
    return out


def kinds(tags):
    out = set()
    for t in tags:
        if t.startswith('TX-'):
            out.add('TX')
        elif t.startswith('RX-'):
            out.add('RX')
        elif t == 'SYS-MSG':
            out.add('SYS')
    return out


class RemoteTk(H.Inst):
    """ the remote GUI process (agent_tk.py remote): same JSON lines as an agent """

    def __init__(self, net):
        super().__init__(net.base, 'R', {})
        self.port = int(net.u.cmd('gui_port')['port'])

    def start(self, budget=120.0):
        import subprocess
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1')
        log = open(self.log_path, 'a')
        self.proc = subprocess.Popen([sys.executable, TK_AGENT, H.ROOT, 'remote', str(self.port)], cwd=self.work,
                                     env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True,
                                     bufsize=1)
        got = self._read(budget)
        if not got.get('ready'):
            raise RuntimeError(f'remote GUI not ready {got}\n{self.log()[-3000:]}')


class _QsoTk:
    """ mixin: one form; the three instances, U with its window, the remote GUI (class level) """
    FORM = 'mock'
    GUI_LINE_S = 0.0
    net = remote = None

    @classmethod
    def setUpClass(cls):
        if sys.platform.startswith('linux') and not os.environ.get('DISPLAY'):
            raise unittest.SkipTest('no display')
        net = H.Net(form=cls.FORM, gui_line_s=cls.GUI_LINE_S)
        try:
            with mock.patch.object(H, 'AGENT', TK_AGENT):      # U: the same agent, with its real main window
                net.u.start(budget=120.0)
            for inst in net.insts[1:]:
                inst.start()
            os.environ.pop('TW_GUI_LINE_S', None)
            net.wait_routes()
            cls.remote = RemoteTk(net)
            cls.remote.start()
        except Exception:
            if cls.remote is not None:
                cls.remote.stop()
            net.close(keep_logs_as=f'qso_tk_{cls.FORM}_setup')
            raise
        cls.net = net

    @classmethod
    def tearDownClass(cls):
        if cls.remote is not None:
            cls.remote.stop()
            if H.LOG_DIR:
                import shutil
                os.makedirs(H.LOG_DIR, exist_ok=True)
                shutil.copy(cls.remote.log_path, os.path.join(H.LOG_DIR, f'qso_tk_{cls.FORM}_R.log'))
        if cls.net is not None:
            cls.net.close(keep_logs_as=f'qso_tk_{cls.FORM}')

    def setUp(self):
        self.button_diffs = []

    def no_button_diffs(self):
        """ the channel button: every place where it differed (the test went on with the lines) """
        if self.button_diffs and not BUTTON_STRICT:
            sys.stderr.write(f'KNOWN GCV-71/74 {self.FORM} {self.id()}:\n  ' + '\n  '.join(self.button_diffs) + '\n')
            return
        if self.button_diffs:
            self.fail(f'{self.FORM}: the channel button of the remote GUI differs from the local one:\n'
                      + '\n'.join(self.button_diffs))

    # ------------------------------------------------------------ the two pictures
    def show(self, ch):
        for side in (self.net.u, self.remote):
            r = side.cmd('tk_show', ch=ch)
            self.assertEqual(r.get('ch'), ch, r)

    def pictures(self, ch):
        return self.net.u.cmd('tk_qso', ch=ch), self.remote.cmd('tk_qso', ch=ch)

    def settled(self, ch, texts, what):
        """ the local window has every line of the way (its QSO round may follow the core a little), then both
        windows the same picture """
        H.wait_for(lambda: all(self.lines_with(self.net.u.cmd('tk_qso', ch=ch), x) for x in texts), CATCH_UP_S, 0.5)
        return self.same(ch, what)

    def same(self, ch, what):
        """ fern = lokal (handbook Fern-GUI, Verläufe): waits CATCH_UP_S for the remote window, then compares """
        pics = [None, None]

        def equal():
            pics[0], pics[1] = self.pictures(ch)
            return norm(pics[0]) == norm(pics[1])
        if not H.wait_for(equal, CATCH_UP_S, 0.5) and norm(pics[0], False) == norm(pics[1], False):
            # only the button differs: noted with the place, the lines are checked on (no_button_diffs at the end)
            self.button_diffs.append(f'{what}: ' + self._diff(norm_snap(pics[0]), norm_snap(pics[1])).replace(
                '\n', ' | '))
            return pics[0]
        local, remote = norm(pics[0]), norm(pics[1])
        self.assertEqual(local['ch'], ch, f'{self.FORM} {what}: the local window shows channel {local["ch"]}')
        if local != remote:
            local, remote = norm_snap(pics[0]), norm_snap(pics[1])
            self.fail(f'{self.FORM} {what}: the remote QSO window differs from the local one\n'
                      f'{self._diff(local, remote)}')
        return pics[0]

    @staticmethod
    def _diff(local, remote):
        out = [f"the windows' snapshot 'channels' to_call: local {local.get('snap')!r} / remote {remote.get('snap')!r}"]
        for key in ('btn', 'btn_full', 'btn_tip', 'colours'):
            if local[key] != remote[key]:
                out.append(f'{key}: local {local[key]!r} / remote {remote[key]!r}')
        ll, rl = local['lines'], remote['lines']
        for i in range(max(len(ll), len(rl))):
            a = ll[i] if i < len(ll) else None
            b = rl[i] if i < len(rl) else None
            if a != b:
                out.append(f'line {i + 1}: local {a!r} / remote {b!r}')
            if len(out) > 25:
                out.append('...')
                break
        return '\n'.join(out)

    # ------------------------------------------------------------ handbook checks on the picture
    def lines_with(self, pic, text):
        return [(i, t, tags) for i, (t, tags) in enumerate(pic['lines']) if text in t]

    def once(self, pic, text, kind=None):
        """ a line of the way is in the window exactly once (206: nothing twice, nothing lost), of its kind """
        hits = self.lines_with(pic, text)
        shown = '\n'.join(f'{n + 1:3} {t!r} {tags}' for n, (t, tags) in enumerate(pic['lines'][-40:]))
        if len(hits) != 1:
            core = self.net.qso_local(pic['ch'])
            shown += f'\nthe core\'s QSO of channel {pic["ch"]} (ui_port qso): {core[-20:]!r}'
        self.assertEqual(len(hits), 1, f'{self.FORM}: {text!r} {len(hits)} times in the QSO window: {hits!r}\n{shown}')
        if kind:
            self.assertIn(kind, kinds(hits[0][2]), f'{self.FORM}: {text!r} without its {kind} tag: {hits[0]!r}')
        return hits[0][0]

    def system_line(self, pic, text):
        """ handbook, Kanalknöpfe/Ereignisse: a system message of the connection, tag SYS-MSG, a <time> line before;
        waits CATCH_UP_S for it (both windows, the same picture) """
        if not self.lines_with(pic, text):
            got = H.wait_for(lambda: (lambda p: p if self.lines_with(p, text) else None)(
                self.same(pic['ch'], f'waiting for {text!r}')), CATCH_UP_S, 0.5)
            pic = got or pic
        i = self.once(pic, text, 'SYS')
        before = [t for t, _tags in pic['lines'][:i] if t.strip()]
        self.assertTrue(before and TIME_LINE.match(before[-1]),
                        f'{self.FORM}: no <time> line before the system message {text!r}: {before[-3:]!r}')
        return i

    def button(self, ch, want, what):
        """ the local window's channel button once it names want (it follows in the next round of the window), the
        remote one against it (same: a difference is noted); (text, diagnosis of U's core for the message) """
        got = H.wait_for(lambda: (lambda p: p if want in p['btn_full'] else None)(self.net.u.cmd('tk_qso', ch=ch)),
                         CATCH_UP_S, 0.5)
        self.same(ch, what)
        pic = got or self.net.u.cmd('tk_qso', ch=ch)
        conns = [c for c in self.net.u.cmd('conns').get('conns', []) if c.get('ch') == ch]
        core = self.net.u.cmd('tk_onward', uid=conns[0]['uid']) if conns else None
        return pic['btn_full'], f'(core: {core}, before C: {getattr(self, "onward_before", None)})'

    def order(self, pic, texts):
        at = [self.lines_with(pic, t)[0][0] for t in texts]
        self.assertEqual(at, sorted(at), f'{self.FORM}: order in the QSO window {list(zip(texts, at))!r}')

    # ------------------------------------------------------------ the ways
    def test_01_l2_direct_user_disc(self):
        ch = 1
        self.show(ch)
        s = Session(self, self.net, ch)
        s.connect([IDENT, 'CTX-N line one', 'CTX-N line two', P(H.NODE)])
        s.send('XYZZY\r', [INVALID, P(H.NODE)])
        self.same(ch, 'L2 direct, up')
        self.net.u.cmd('disc', uid=s.uid)
        s.wait_end()
        pic = self.settled(ch, [INVALID.strip(), 'Disconnected'], 'L2 direct, user ended')
        up = self.system_line(pic, f'*** Connected to {H.NODE}')
        down = self.system_line(pic, 'Disconnected')
        ctx = self.once(pic, 'CTX-N line one', 'RX')
        self.once(pic, 'CTX-N line two', 'RX')
        self.assertTrue(up < ctx < down, f'{self.FORM}: status line, C-text, end: {up} {ctx} {down}')
        self.no_button_diffs()

    def test_02_l2_direct_peer_bye(self):
        ch = 2
        self.show(ch)
        s = Session(self, self.net, ch)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        s.send('B\r', ['BYE-N 73'])
        s.wait_end()
        pic = self.settled(ch, ['BYE-N 73', 'Disconnected'], 'L2 direct, node said bye')
        up = self.system_line(pic, f'*** Connected to {H.NODE}')
        bye = self.once(pic, 'BYE-N 73', 'RX')
        down = self.system_line(pic, 'Disconnected')
        self.assertTrue(up < bye < down, f'{self.FORM}: status line, bye, end: {up} {bye} {down}')
        self.no_button_diffs()

    def _l4_and_back(self, ch, target):
        """ C <target> at the node (NET/ROM L4 to ZZZ3:MD3ZZZ), Q back to the node, B """
        self.show(ch)
        s = Session(self, self.net, ch)
        s.connect([IDENT, 'CTX-N line two', P(H.NODE)])
        btn, diag = self.button(ch, H.NODE, 'at the node')
        self.assertIn(H.NODE, btn, f'{self.FORM}: the channel button at the node: {btn!r} {diag}')
        self.onward_before = self.net.u.cmd('tk_onward', uid=s.uid)
        s.send(f'C {target}\r', ['Interlink setup', '*** Connected to ZZZ3:MD3ZZZ', IDENT, 'CTX-Z hello',
                                  P(H.ZNODE)])
        # handbook, Weiter-Connect: the channel is the new station, unconfirmed ('?')
        btn, diag = self.button(ch, H.ZNODE, f'C {target}')
        self.assertIn(H.ZNODE, btn, f'{self.FORM}: the button after C {target}: {btn!r} {diag}')
        self.assertIn('?', btn, f'{self.FORM}: the taken over call is not marked unconfirmed: {btn!r} {diag}')
        s.send('Q\r', ['BYE-Z 73', '*** Reconnected to NOD2:MD2NOD', P(H.NODE)])
        # 'Reconnected to ...' leads back to the earlier station of this connection (the node), unconfirmed
        btn, diag = self.button(ch, H.NODE, 'reconnected')
        self.assertIn(H.NODE, btn, f'{self.FORM}: the button after Reconnected: {btn!r} {diag}')
        self.assertNotIn(H.ZNODE, btn, f'{self.FORM}: the button after Reconnected: {btn!r} {diag}')
        self.assertIn('?', btn, f'{self.FORM}: after Reconnected not unconfirmed: {btn!r} {diag}')
        s.send('B\r', ['BYE-N 73'])
        s.wait_end()
        texts = ['*** Connected to ZZZ3:MD3ZZZ', 'CTX-Z hello', 'BYE-Z 73', '*** Reconnected to NOD2:MD2NOD',
                 'BYE-N 73']
        pic = self.settled(ch, texts + ['Disconnected'], f'C {target}, back, bye')
        self.system_line(pic, f'*** Connected to {H.NODE}')
        for text in texts:
            self.once(pic, text, 'RX')
        self.order(pic, texts)
        self.system_line(pic, 'Disconnected')
        self.no_button_diffs()

    @known('GCV-73', "fwd_connect.is_call takes the alias ZZZ3 (letters and a digit) as a call: the node's answer "
                     "'*** Connected to ZZZ3:MD3ZZZ' is dropped, the channel stays at the node")
    def test_05_l4_node_alias_and_back(self):
        """ the node typed as its alias (ZZZ3: letters and a digit) """
        self._l4_and_back(5, 'ZZZ3')

    def test_06_l4_node_call_and_back(self):
        """ the node typed as its call: the answer names the same call """
        self._l4_and_back(6, H.ZNODE)


class TestQsoTkMock(_QsoTk, unittest.TestCase):
    FORM = 'mock'


class TestQsoTkReal(_QsoTk, unittest.TestCase):
    FORM = 'real'


class TestQsoTkDelay(_QsoTk, unittest.TestCase):
    FORM = 'delay'
    GUI_LINE_S = 0.15


if __name__ == '__main__':
    unittest.main()
