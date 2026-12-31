"""
209 A2-M (KOORDINATION>CORE-297): the whole expectation table tests/fixtures/fwd_connect_expect.json as a matrix
against the onward connect detection (ax25/ax25_l3/fwd_connect.py, ax25Connection.onward_rx), in three forms:

  mock   in the test process: onward_rx on a stand-in connection (tests/fwd_connect_matrix.Link)
  real   a real PoPT instance U (tests/tools/cli_states_agent.py, station MD1ABC without CLI) builds an AX.25
         link over AXIP to the node MD2NOA, played by the AX.25 mock-up (tests/tools/ax25_mock_peer.py), through a
         UDP relay without delay; U with TXD 0 and T2 0
  delay  as real, the relay holds every datagram 0.2 s, TXD 50

Every entry becomes a Case: steps (what our side types, which frames the node sends, a script's expectation ...)
and a check on snapshots of the link state. Both drivers run the same steps. Entries with 'vorschlag' are skipped
('pending A2-I'); entries of a still open deviation A2E-n are skipped in the matrix and run in an expectedFailure
test of their own (KNOWN). The node keeps its link: between the cases U resets only the detection state of the
link (hook_reset), the AX.25 link itself stays up.
Calls are inventions (MD<n>xxx), no fixed sleeps: every wait has a limit.
"""
import binascii
import os
import re
import time

HERE = os.path.dirname(os.path.abspath(__file__))
START, TARGET, HOP2, HOP2_ALIAS, OWN, IN_PEER = 'MD2NOA', 'MD4USR', 'MD2NOB', 'XRA', 'MD1ABC', 'MD2NOC'
PENDING = 'pending A2-I'
# deviations A2E-n that the matrix shows red after FWDCONN (KOORDINATION>CORE-297: red test, fix only on Go):
# case id -> A2E id. Filled from the run of 31.12. (see KNOWN_WHY)
KNOWN = {f'A2E-2/{cid}': 'A2E-2' for cid in ('TNN-01', 'TNN-03', 'BPQ-01', 'XR-01', 'PK-02', 'TNN-20', 'TNN-21')}
KNOWN_WHY = {'A2E-2': "progress forms the detection does not know ('Interlink setup', 'Downlink setup', 'WARNING: Loop "
                      "detected', '*** LOOP DETECTED'): in the short command's window (fwd_connect 6.) such a line "
                      "uses the window up, the node's answer after it is not taken (fwd_connect._PROGRESS)"}


def table() -> dict:
    import json
    with open(os.path.join(HERE, 'fixtures', 'fwd_connect_expect.json'), encoding='utf-8') as f:
        return json.load(f)


def unescape(text: str) -> bytes:
    return text.replace('\\r', '\r').replace('\\n', '\n').encode('latin-1', 'replace')


def norm(call: str) -> str:
    call = str(call or '').upper()
    return call[:-2] if call.endswith('-0') else call


# ---- cases ------------------------------------------------------------------------------------------------------
class Case:
    def __init__(self, cid: str, section: str, steps: list, check, skip: str = '', text: str = ''):
        self.id, self.section, self.steps, self.check, self.skip, self.text = cid, section, steps, check, skip, text

    def __repr__(self):
        return f'Case({self.id})'


def tx(line: str):
    return ('tx', line)


def rx(data):
    return ('rx', data if isinstance(data, bytes) else data.encode('latin-1'))


def hop(call: str, alias: str = '') -> list:
    """ an onward connect our side made and the node answered """
    return [tx(f'C {call}'), rx(f'*** connected to {alias + ":" if alias else ""}{call}\r')]


def mark(name: str = 'before'):
    return ('snap', name)


def _command_target(line: str):
    from ax25.ax25_l3.fwd_connect import command_target
    return command_target(line.encode('latin-1'))


def _setup(kontext: str, e: dict) -> list:
    """ the link state of the table's context (kontexte, kontexte_zusatz) as steps """
    typed = e.get('getippt')
    m = re.search(r'getippt ([^;)]+)', kontext or '')
    if typed is None and m:
        typed = m.group(1).strip()
    k = (kontext or '').split(' ')[0]
    special = {'BL-03': [tx(f'C {TARGET}'), ('age', 181.0)], 'BL-06': hop(TARGET),
               'SK-06': [('expect', 'MD3NOB'), tx('C MD3NOB'), rx('*** connected to MD3NOB\r'),
                         ('expect', TARGET), tx(f'C {TARGET}')]}
    if e.get('id') in special:
        return special[e['id']]
    if k == 'nach_C':
        return [tx(typed or f'C {e.get("ziel") or TARGET}')]
    if k in ('nach_hop', 'lesefenster', 'bestaetigung'):
        if k == 'bestaetigung' and e.get('erwartet') == 'answer':
            return [tx(typed or f'C {e.get("ziel") or TARGET}')]
        if k == 'bestaetigung' and e.get('ziel') == HOP2:
            return hop(HOP2, HOP2_ALIAS) + hop(TARGET)
        return hop(TARGET) + ([tx(typed)] if typed else [])
    if k == 'nach_hop2':
        return hop(HOP2, HOP2_ALIAS) + hop(TARGET)
    if k == 'kurzbefehl':
        return [('node', True), tx(typed or 'm')]
    if k == 'skript_schritt':
        steps = e.get('schritt') or {}
        step = (steps if isinstance(steps, list) else [steps])[0]     # the first step waits for its answer
        exp = step.get('expect') or (step.get('dest_call') if not _command_target(step['cmd']) else '')
        return ([('expect', exp)] if exp else []) + [tx(step['cmd'])]
    if k == 'eingehend':
        return [('incoming', True)]
    if k == 'Daten':
        return [('app', True)]
    return []           # laufend: nothing before


def _probe(e: dict) -> list:
    if e.get('frames'):
        return [rx(unescape(f)) for f in e['frames']]
    text = e['text']
    m = re.match(r"^[^']*: '(.*)'$", text)          # 'Mail-Text: ...', 'Spiel/Chat: ...': the line is the quote
    if m:
        text = m.group(1)
    return [rx(unescape(text) + b'\r')]


def _follow(e: dict) -> list:
    follow = e.get('folgezeile')
    if not follow or follow.startswith('('):
        return []
    return [rx(unescape(follow) + (b'' if follow.endswith(' ') else b'\r'))]     # a prompt has no CR


def _check_entry(e: dict):
    want, ziel = e.get('erwartet', ''), norm(e.get('ziel') or '')
    typed = e.get('getippt') or f'C {TARGET}'

    def check(s: dict):
        b, a = s['before'], s['after']
        changes = a['changes'] - b['changes']
        if want == 'answer':
            goal = ziel or norm(_command_target(typed) or TARGET)
            ok = changes == 1 and a['call'] == goal and a['stack'] == b['stack'] + [b['call']]
        elif want == 'back':
            ok = changes == 1 and a['call'] == (ziel or (b['stack'][-1] if b['stack'] else b['call']))
        elif want == 'end':
            ok = changes == 1 and bool(b['stack']) and a['call'] == b['stack'][-1] and a['stack'] == b['stack'][:-1]
        elif want == 'progress':
            ok = changes == 0 and a['call'] == b['call'] and a['expect'] == b['expect'] and a['typed'] == b['typed']
        elif want == 'fail':
            ok = changes == 0 and a['call'] == b['call'] and not a['expect'] and s['late']['call'] == b['call']
        else:
            ok = changes == 0 and a['call'] == b['call'] and a['stack'] == b['stack']
        route = e.get('route')
        if ok and route:
            ok = (a['route'] == 'confirmed') == route.startswith('bestaetigt')
        return ok
    return check


def _entry_case(e: dict, section: str, kontext: str = None) -> Case:
    kontext = e.get('kontext', '') if kontext is None else kontext
    steps = _setup(kontext, e) + [mark('before')] + _probe(e) + _follow(e) + [mark('after')]
    if e.get('erwartet') == 'fail':
        steps += [rx(f'*** connected to {norm(e.get("ziel") or TARGET)}\r'), mark('late')]
    skip = PENDING if e.get('vorschlag') else ''
    return Case(e['id'], section, steps, _check_entry(e), skip, e.get('text', ''))


def _stack_case(e: dict) -> Case:
    calls = list(e.get('stapel_vorher') or [])
    steps = [s for call in calls[1:] + [e['aktuell'].split(' ')[0]] for s in hop(call)]
    if 'Lesefenster' in e.get('beschreibung', ''):
        steps.append(tx('R 1'))
    steps.append(mark('before'))
    steps += [rx(unescape(line) + b'\r') for line in e['zeile'].split(', dann ')]
    steps += _follow(e) + [mark('after')]
    after = e['danach_aktuell'].split(' ')[0].strip(',')
    stack = list(e.get('stapel_danach') or [])
    route = 'confirmed' if 'Route bestaetigt' in e['danach_aktuell'] else \
        'uncertain' if 'nicht eindeutig' in e['danach_aktuell'] else None

    def check(s):
        a = s['after']
        return a['call'] == after and a['stack'] == stack and (route is None or (a['route'] == 'confirmed') ==
                                                               (route == 'confirmed'))
    return Case(e['id'], 'mehrstufig', steps, check, PENDING if e.get('vorschlag') else '', e['zeile'])


def _by_hand() -> list:
    """ the 'mehrstufig' cases in words (a command between the lines) """
    def m10(s):
        return (s['after']['call'], s['after']['stack']) == ('MD5USR', [START, TARGET])

    def m11(s):
        return (s['after']['call'], s['after']['stack']) == ('MD6BBS', [START])

    def m12(s):
        return s['back']['call'] == START and (s['after']['call'], s['after']['stack']) == (START, []) \
            and not s['back']['expect']
    return [Case('M-10', 'mehrstufig', hop(TARGET) + hop('MD5USR') + [mark('after')], m10),
            Case('M-11', 'mehrstufig', [('node', True), tx('m'), rx('*** Connected to BOX:MD6BBS\r'),
                                        rx('*** reconnected to MD2NOA\r'), tx('m'),
                                        rx('*** Connected to BOX:MD6BBS\r'), mark('after')], m11),
            Case('M-12', 'mehrstufig', hop(TARGET) + [tx('C MD5USR'), rx('*** reconnected to MD2NOA\r'), mark('back'),
                                                      rx('*** connected to MD5USR\r'), mark('after')], m12)]


def _cls(want: str, ziel: str = TARGET):
    """ a check of one class on the snapshots before / after (and late for fail) """
    return _check_entry({'erwartet': want, 'ziel': ziel, 'getippt': f'C {ziel}'})


def _variants() -> list:
    """ 'varianten': the examples of each form as steps (the table gives them in words) """
    c = f'C {TARGET}'
    v = []

    def add(cid, steps, check, skip=''):
        v.append(Case(cid, 'varianten', steps, check, skip))

    def once(name, setup, frames, want, ziel=TARGET):
        add(name, setup + [mark('before')] + [rx(f) for f in frames] + [mark('after')] +
            ([rx(f'*** connected to {ziel}\r'), mark('late')] if want == 'fail' else []), _cls(want, ziel))
    once('V-01/1', [tx(c)], [b'Connected to MD4USR\r'], 'answer')
    once('V-01/2', hop(TARGET), [b'Reconnected to NOA:MD2NOA\r'], 'back', START)
    once('V-01/3', [tx(c)], [b'Failure with MD4USR\r'], 'fail')
    once('V-01/4', [], [b'Connected to MD4USR\r'], 'none')          # without our C: none
    once('V-02/1', [tx(c)], [b'*** connected to md4usr\r'], 'answer')
    once('V-02/2', hop(TARGET), [b'noa:md2noa} reconnected to noa:md2noa\r'], 'back', START)
    once('V-02/3', [tx(c)], [b'busy from md4usr\r'], 'fail')
    once('V-03/1', [tx(c)], [b'12:00:01 *** connected to MD4USR\r'], 'none')
    once('V-03/2', hop(TARGET), [b'12:00 *** reconnected to MD2NOA\r'], 'none')
    for i, end in enumerate((b'\r', b'\n', b'\r\n'), 1):
        once(f'V-04/{i}', [tx(c)], [b'*** connected to MD4USR' + end, b'more\r'], 'answer')
    once('V-04b', [tx(c)], [b'*** connected to MD4USR\n\r'], 'answer')
    v[-1].skip = PENDING
    add('V-05', [tx(c), mark('before'), rx(b'Hello\r*** connec'), mark('f1'), rx(b'ted to MD4USR\rmore'),
                 mark('after')],
        lambda s: s['f1']['changes'] == s['before']['changes'] and _cls('answer')(s))
    once('V-05b', [tx(c)], [b'fm MD5AAA to MD5BBB ctl I00 pid F0\r', b'*** connected to MD4USR\r'], 'none')
    once('V-06', [tx(c)], [b'Welcome\r*** Connected to MD4USR\rRaspBerry PILIN-BPQ\r>\r'], 'answer')
    once('V-06b', [tx(c)], [b'*** connected to MD9BAD\r*** connected to MD4USR\r'], 'answer')
    once('V-07', [tx(c)], [b'Hallo, hier ist die Station von MD4USR.\r'], 'none')
    v[-1].skip = PENDING
    for i, data in enumerate((b'>\r', b'Login: '), 1):
        once(f'V-08/{i}', [tx(c)], [data], 'progress')        # none, the expectation stays
    add('V-09', [tx(c), mark('before'), rx(b'*** connected to MD4USR'), mark('f1'), rx(b'\r'), mark('after')],
        lambda s: s['f1']['changes'] == s['before']['changes'] and _cls('answer')(s))
    once('V-10', [tx(c)], [b'\r*** Connected to MD4USR\r'], 'answer')
    once('V-11/1', [tx(c)], [b'NOA:MD2NOA>Connected to MD4USR\r'], 'none')
    once('V-11/2', [tx(c)], [b'MD2NOA> Connected to MD4USR\r'], 'none')
    once('V-12', [tx(c), ('age', 181.0)], [b'*** connected to MD4USR\r'], 'none')
    once('V-13', hop('MD5XXX', 'MD5OTH'), [b'*** Connected to MD5OTH:MD5XXX\r'], 'none')
    once('V-14', [tx(c)], [b'*** connected to MD4USR \xe4\r'], 'answer')
    v[-1].skip = PENDING
    once('V-15', hop(TARGET, 'USR'), [b'MD2NOA BBS-Knoten, Port 2 axip, Ziel wird gesucht ...\rNOA:MD',
                                      b'2NOA} Reconnected to NOA:MD2NOA\r'], 'back', START)
    add('V-16', [tx(c), mark('before'), rx(b'NOA:MD2NOA} Link setup to MD4USR (axip) ...\r*** con'),
                 rx(b'nected to '), mark('f2'), rx(b'MD4USR\rRaspBerry PILIN-BPQ\r'), mark('after')],
        lambda s: s['f2']['changes'] == s['before']['changes'] and _cls('answer')(s))
    once('V-17', [tx(c)], [b'NOA:MD2NOA} Link setup to MD4USR (axip) ...\r*** connected to MD4USR\rWillkommen\r'],
         'answer')
    once('V-18', [tx(c)], [b'Link setup to MD4USR ...*** connected to MD4USR\r'], 'answer')
    once('V-19', hop(HOP2, HOP2_ALIAS) + hop(TARGET),
         [b'MD2NOB:XRA} Trying MD4USR...\rMD2NOB:XRA} Reconnected to MD2NOB\r'], 'back', HOP2)
    return v


def _end_rule() -> list:
    """ 'end_regel' (user decision 31.12.), its five points """
    def st(call, stack, route=None, expect=None):
        def check(s):
            a = s['after']
            return a['call'] == call and a['stack'] == stack and (route is None or a['route'] == route) and \
                (expect is None or a['expect'] == expect)
        return check
    lost = 'NOA:MD2NOA} Link to MD4USR lost\r'
    return [Case('end-1', 'end_regel', hop(TARGET) + [rx(lost), mark('after')],
                 lambda s: st(START, [])(s) and s['after']['reconnect']),
            Case('end-2a', 'end_regel', hop(TARGET) + [rx(lost), rx('NOA:MD2NOA} '), mark('after')],
                 st(START, [], 'confirmed')),
            Case('end-2b', 'end_regel', hop(TARGET) + [rx(lost), rx('XRA:MD2NOB} '), mark('after')],
                 st(START, [], 'uncertain')),
            Case('end-3a', 'end_regel', hop(HOP2, HOP2_ALIAS) + hop(TARGET) +
                 [rx('Link to MD2NOB lost\r'), mark('after')], st(TARGET, [START, HOP2])),
            Case('end-3b', 'end_regel', hop(TARGET) + [rx('Link to MD9BAD lost\r'), mark('after')],
                 st(TARGET, [START])),
            Case('end-3c', 'end_regel', hop(TARGET) + [rx('*** DISCONNECTED\r'), mark('after')],
                 st(TARGET, [START])),
            Case('end-4', 'end_regel', hop(TARGET) + [tx('C MD5USR'), rx('Link to MD5USR lost\r'), mark('after')],
                 st(TARGET, [START], expect=False)),
            Case('end-5', 'end_regel', hop(TARGET) + [rx(lost), rx('NOA:MD2NOA} Reconnected to NOA:MD2NOA\r'),
                                                      mark('after')], st(START, []))]


def _a2e2() -> list:
    """ A2E-2: the progress forms of the table (TNN-01 ...) must not use up the short command's window either """
    t = {e['id']: e for es in table()['typen'].values() for e in es}
    out = []
    for cid in ('TNN-01', 'TNN-03', 'BPQ-01', 'XR-01', 'PK-02', 'TNN-20', 'TNN-21'):
        if cid not in t or t[cid].get('erwartet') != 'progress':
            continue
        steps = [('node', True), tx('m'), rx(unescape(t[cid]['text']) + b'\r'), mark('before'),
                 rx('*** Connected to BOX:MD6BBS\r'), mark('after')]
        out.append(Case(f'A2E-2/{cid}', 'a2e', steps,
                        lambda s: s['after']['call'] == 'MD6BBS' and s['after']['changes'] ==
                        s['before']['changes'] + 1, '', t[cid]['text']))
    return out


def all_cases() -> list:
    d = table()
    cases = [_entry_case(e, typ) for typ, es in d['typen'].items() for e in es]
    cases += [_entry_case(e, 'fehltreffer') for e in d['fehltreffer']]
    hand = {c.id for c in _by_hand()}
    cases += [_stack_case(e) for e in d['mehrstufig'] if e['id'] not in hand]
    cases += _by_hand() + _variants() + _end_rule() + _a2e2()
    for c in cases:
        if c.id in KNOWN and not c.skip:
            c.skip = f'{KNOWN[c.id]} known: red in test_known'
    return cases


# ---- drivers ----------------------------------------------------------------------------------------------------
class InProcDriver:
    """ form mock: onward_rx on the stand-in connection of fwd_connect_matrix """

    def __init__(self):
        from unittest import mock
        from ax25.ax25_l3 import ax25Connection
        self._mock, self._ac = mock, ax25Connection

    def run(self, case: Case) -> dict:
        import fwd_connect_matrix as fm
        from ax25.ax25_l3.fwd_connect import fwd_state
        mock, ac = self._mock, self._ac
        link = fm.Link()
        snaps = {}
        with mock.patch.object(ac, 'LOG_BOOK'), fm.own_calls():
            node = mock.patch.object(ac, 'hop_is_node', lambda conn: True)
            started = False
            try:
                for step in case.steps:
                    op, arg = step
                    if op == 'tx':
                        link.send(arg)
                    elif op == 'rx':
                        link.rx(arg)
                    elif op == 'expect':
                        fwd_state(link.conn).expect_target(arg, time.time(), explicit=True)
                    elif op == 'age':
                        _age(fwd_state(link.conn), arg)
                    elif op == 'node':
                        node.start()
                        started = True
                    elif op == 'incoming':
                        link.conn.is_incoming_conn = True
                    elif op == 'app':
                        link.conn.__dict__['app_bind'] = object()
                    elif op == 'snap':
                        snaps[arg] = _snap(link.conn, link.taken)
            finally:
                if started:
                    node.stop()
        return snaps


def _age(fwd, s: float):
    if fwd.expect is not None:
        fwd.expect['until'] -= s
    if fwd.typed_until:
        fwd.typed_until -= s
    if getattr(fwd, 'read_until', 0):          # (the code before R83 has no read window: counter checks)
        fwd.read_until -= s


def _snap(conn, changes: int) -> dict:
    from ax25.ax25_l3.fwd_connect import fwd_state
    fwd = fwd_state(conn)
    now = time.time()
    return dict(call=norm(conn.to_call_str), alias=str(getattr(conn, '_to_call_alias', '') or ''),
                stack=[norm(h[0]) for h in fwd.hops], expect=fwd.expecting(now) is not None, typed=fwd.typed(now),
                route=getattr(fwd, 'route_result', None), changes=int(changes),
                reconnect=bool(getattr(conn, 'call_by_reconnect', 0)))


class AgentDriver:
    """ forms real / delay: U is a real PoPT instance, the node MD2NOA the AX.25 mock-up behind a UDP relay """

    def __init__(self, form: str):
        import cli_states_harness as h
        from ax25_mock_peer import MockStack
        self.h, self.form = h, form
        self.base = __import__('tempfile').mkdtemp(prefix='a2m_')
        u_udp, self.relay_port = h.free_udp_ports(2)
        self.mock = MockStack()
        self.relay = h.Relay(self.relay_port, u_udp, self.mock.port, h.DELAY_S if form == 'delay' else 0.0)
        self.relay.start()
        tim = h.TIMINGS[form]
        self.u = None
        try:
            self.u = h.Agent('u', self.base, dict(role='user', udp=u_udp, peer_udp=self.relay_port, calls=[OWN],
                                                  peers=[START, IN_PEER], udb={}, **tim))
            self.u.cmd('hook', fn='fwd_matrix_a2m:hook_install')
            self.node = None
            self.inc = None
            self._up()
        except Exception:
            self.close()
            raise

    def _hook(self, fn: str, **args):
        got = self.u.cmd('hook', fn='fwd_matrix_a2m:' + fn, args=args)
        if 'result' not in got:
            raise AssertionError('hook %s: %s' % (fn, got))
        return got['result']

    def _up(self):
        """ the outgoing link MD1ABC -> MD2NOA (again, if it went down) """
        h = self.h
        self.node = self.mock.link(START, OWN, ('127.0.0.1', self.relay_port))
        got = self.u.cmd('connect', own=OWN, dest=START, axip_udp=self.relay_port)
        if 'uid' not in got:
            raise AssertionError('connect: %s' % got)
        self.uid = got['uid']
        end = time.monotonic() + h.T
        while self.u.cmd('state', uid=self.uid).get('l3') != 5 or self.node.state != 'up':
            if time.monotonic() > end:
                raise AssertionError('link MD1ABC>MD2NOA not up (%s)' % self.node.state)
            time.sleep(0.02)
        assert self._hook('hook_bind', peer=START, incoming=False)

    def _incoming(self):
        """ the incoming link MD2NOC -> MD1ABC, once (F-17, BL-07) """
        if self.inc is None:
            self.inc = self.mock.link(IN_PEER, OWN, ('127.0.0.1', self.relay_port))
            assert self.inc.connect(t=self.h.T), self.inc.events
            end = time.monotonic() + self.h.T
            while not self._hook('hook_bind', peer=IN_PEER, incoming=True):
                if time.monotonic() > end:
                    raise AssertionError('incoming link MD2NOC not found in U')
                time.sleep(0.05)
        return self.inc

    def run(self, case: Case) -> dict:
        if not self._hook('hook_reset', peer=START):
            self._up()
            self._hook('hook_reset', peer=START)
        peer, lk = START, self.node
        snaps = {}
        try:
            for op, arg in case.steps:
                if op == 'incoming':
                    lk, peer = self._incoming(), IN_PEER
                    self._hook('hook_reset', peer=peer)
                elif op == 'tx':
                    self._hook('hook_tx', peer=peer, hex=binascii.hexlify(arg.encode('latin-1') + b'\r').decode())
                elif op == 'rx':
                    want = self._hook('hook_bytes', peer=peer) + len(arg)
                    lk.send(arg)
                    if not self._hook('hook_wait', peer=peer, n=want, t=self.h.T):
                        raise AssertionError('%s: %d bytes not seen by U' % (case.id, want))
                elif op == 'snap':
                    snaps[arg] = self._hook('hook_snap', peer=peer)
                else:           # expect, age, node, app
                    self._hook('hook_' + op, peer=peer, arg=arg)
        finally:
            self._hook('hook_clean', peer=peer)
        return snaps

    def log(self) -> str:
        return self.u.log() if self.u else ''

    def close(self):  # noqa: C901
        for x in (self.u,):
            try:
                if x is not None:
                    x.stop()
            except Exception:       # noqa: BLE001 - teardown
                pass
        for x in (self.relay, self.mock):
            try:
                x.close()
            except Exception:       # noqa: BLE001 - teardown
                pass
        __import__('shutil').rmtree(self.base, ignore_errors=True)


# ---- hooks in U (tests/tools/cli_states_agent.py 'hook': fn(core, **args)) -----------------------------------------
_U = {'conns': {}, 'count': {}, 'orig': {}}


class _App:
    """ F-18: an app binding that takes the data (TNC emulator, pipe) """

    def __init__(self, cnt: dict):
        self.cnt = cnt

    def on_rx(self, conn, data):
        self.cnt['bytes'] += len(data)

    def on_event(self, conn, kind, info):
        pass


def hook_install(core):
    """ once: count onward_rx per connection (bytes seen, call changes); MD2ABC is one of our own calls (UNK-21) """
    from ax25.ax25_l3 import ax25Connection as ac
    import core.routing.config as rc
    if 'onward_rx' in _U['orig']:
        return True
    orig, own = ac.onward_rx, rc.get_own_calls
    _U['orig'].update(onward_rx=orig, get_own_calls=own, hop_is_node=ac.hop_is_node)

    def counted(conn, raw):
        ret = orig(conn, raw)
        cnt = _U['count'].setdefault(id(conn), {'bytes': 0, 'changes': 0})
        cnt['bytes'] += len(raw)
        cnt['changes'] += bool(ret)
        return ret
    ac.onward_rx = counted
    rc.get_own_calls = lambda cfg: list(own(cfg) or []) + ['MD2ABC']
    return True


def hook_bind(core, peer: str, incoming: bool):
    for c in core.connection_manager.get_all_connections().values():
        if norm(c.my_call_str) == OWN and norm(c.to_call_str) == peer and bool(c.is_incoming_conn) == incoming:
            _U['conns'][peer] = c
            return True
    return False


def _conn(core, peer):
    c = _U['conns'].get(peer)
    if c is None or c not in core.connection_manager.get_all_connections().values() or c.l3_state_id != 5:
        return None
    return c


def hook_reset(core, peer: str):
    """ a fresh detection state on the link that stays up """
    c = _conn(core, peer)
    if c is None:
        return False
    c._fwd_connect = None
    c.to_call_str, c._to_call_alias = peer, ''
    c.call_by_alias = c.call_by_reconnect = c.call_by_line = False
    _U['count'][id(c)] = {'bytes': 0, 'changes': 0}
    return True


def hook_clean(core, peer: str):
    from ax25.ax25_l3 import ax25Connection as ac
    ac.hop_is_node = _U['orig']['hop_is_node']
    c = _U['conns'].get(peer)
    if c is not None and c.__dict__.get('app_bind') is not None:
        c.set_app_bind(None)
    return True


def hook_tx(core, peer: str, hex: str):
    _U['conns'][peer].send_data(binascii.unhexlify(hex))
    return True


def _cnt(peer):
    c = _U['conns'][peer]
    app = c.__dict__.get('app_bind')
    return app.cnt if isinstance(app, _App) else _U['count'].setdefault(id(c), {'bytes': 0, 'changes': 0})


def hook_bytes(core, peer: str):
    return _cnt(peer)['bytes']


def hook_wait(core, peer: str, n: int, t: float):
    end = time.monotonic() + float(t)
    while _cnt(peer)['bytes'] < int(n):
        if time.monotonic() > end:
            return False
        time.sleep(0.01)
    return True


def hook_snap(core, peer: str):
    c = _U['conns'][peer]
    return _snap(c, _U['count'].get(id(c), {}).get('changes', 0))


def hook_expect(core, peer: str, arg):
    _U['conns'][peer].expect_onward_connect(arg)
    return True


def hook_age(core, peer: str, arg):
    from ax25.ax25_l3.fwd_connect import fwd_state
    _age(fwd_state(_U['conns'][peer]), float(arg))
    return True


def hook_node(core, peer: str, arg):
    from ax25.ax25_l3 import ax25Connection as ac
    ac.hop_is_node = lambda conn: True
    return True


def hook_app(core, peer: str, arg):
    c = _U['conns'][peer]
    _U['count'][id(c)]['bytes'] += 0
    app = _App({'bytes': _U['count'][id(c)]['bytes'], 'changes': 0})
    assert c.set_app_bind(app)
    return True


def hook_incoming(core, peer: str, arg):
    return True
