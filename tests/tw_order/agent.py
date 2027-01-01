"""
TESTWACHE-206 (order matrix): one headless PoPT instance of the order tests, driven over stdin/stdout (JSON lines).
Model: tests/tools/two_instance_agent.py. The code comes from the source tree given as first argument; all data lives
in the cwd (a temporary folder of the test). AXIP on 127.0.0.1 only, invented MD calls, test accounts only.

    python3 agent.py SRC setup SPEC.json     fresh data/ from the spec (see harness.Inst)
    python3 agent.py SRC run                 the core; commands (one JSON line each, one answer line each):
        {"op": "connect", "dest", "own", "axip": [ip, udp], "ch", "then"}  -> {"uid", "ch"} | {"err"}
                                                                    then: text sent at once (link still set up)
        {"op": "send", "uid" | "peer", "text"}                      text (str, latin-1) as I frames on that link
        {"op": "disc", "uid" | "peer", "times"}                     conn_disco once (or twice: hard end)
        {"op": "conns"}                                             -> {"conns": [{uid, own, dest, state, ch}]}
        {"op": "rx", "since"}                                       -> {"rx": [[n, t, uid, own, dest, hex]], "n"}
        {"op": "rx_n"}                                              -> {"n"} items recorded so far
        {"op": "qso", "ch", "since"}                                -> the ui_port query 'qso' of the LocalClient
        {"op": "routing"}                                           -> {"nodes": [...], "links_up": [...]}
        {"op": "gui_port"}                                          -> {"port"} of the GUI listener (spec gui)
        {"op": "autosend", "own", "text", "n"}                      the next n new connections of the own call get
                                                                    text at once when they are up (state 5, or an L4
                                                                    session): a sysop typing at once (test side)
        {"op": "quit"}
'rx' is the stream at the edge: a wrapper around AX25Conn._process_recv_data copies every in-order I-frame payload
the connection hands on and then calls the original with the same arguments (nothing is redirected or dropped).
Replies go to the original stdout; everything PoPT prints goes to stderr.

Importable without starting anything (helpers, e.g. a Tk variant): bootstrap(src), setup(spec), then
    agent = Agent(spec); agent.start(core)      # a core made by the caller (PoPTCore(gui_app=...)), after Rx().install()
    agent.handle(cmd) -> answer dict            # one command; agent.extra[op] = fn(agent, cmd) adds own ops
    agent.serve(lines, reply)                   # the loop over JSON lines (stdin), reply(obj) per answer
run(spec) is all of it for the subprocess (core without GUI, stdin/stdout).
"""
import json
import os
import sys
import threading
import time



def bootstrap(src):
    """ the source tree (and its tests/) first on sys.path: the agent runs in the test's work folder """
    src = os.path.abspath(src)
    for path in (os.path.join(src, 'tests'), src):
        if path not in sys.path:
            sys.path.insert(0, path)
    return src


try:
    from tests.tw_order.accounts import ADMIN, PW       # remote GUI test login (test values)
except ImportError:                                     # run as a script: tests/ of this tree on sys.path
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from tw_order.accounts import ADMIN, PW


def _guard_loopback():
    from cfg.popt_config import POPT_CFG
    ports = POPT_CFG.get_port_CFGs().values()
    assert {p['parm_PortTyp'] for p in ports} <= {'AXIP'}, 'only AXIP ports'
    assert all(p['parm_PortParm'][0] == '127.0.0.1' for p in ports), 'only loopback'


def setup(spec):
    import cli  # noqa: F401  (import order)
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg
    from cfg.constant import CFG_data_path, CFG_usertxt_path
    from UserDB.UserDBmain import USER_DB
    POPT_CFG.set_first_setup(True)
    calls = []
    for st_spec in spec['stations']:
        call = st_spec['call']
        st = getNew_station_cfg()
        st.update(stat_parm_Call=call, stat_parm_cli=st_spec.get('cli', 'NO-CLI') or 'NO-CLI',
                  stat_parm_Name=f'TW order {call}')
        assert POPT_CFG.set_stat_CFG_fm_conf(st), call
        calls.append(call)
        folder = os.path.join(CFG_data_path + CFG_usertxt_path, call)
        os.makedirs(folder, exist_ok=True)
        for kind, text in (st_spec.get('texts') or {}).items():
            with open(os.path.join(folder, f'{call}.{kind}'), 'w', encoding='utf-8') as fh:
                fh.write(text)
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='TWORDER', parm_PortTyp='AXIP', parm_PortParm=('127.0.0.1', spec['udp']),
              parm_StationCalls=calls, parm_TXD=50, parm_N2=int(spec.get('n2', 20)))
    pc.update(spec.get('port') or {})
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    for call, udp in (spec.get('peers') or {}).items():
        assert USER_DB.set_AXIP(call, ('127.0.0.1', int(udp)), new_user=True), call
    for call in spec.get('known') or ():        # users the box knows already (no first-contact questions)
        ent = USER_DB.get_entry(call, add_new=True)
        ent.bbs_newUser = False
        ent.Name = 'Test'
    if spec.get('routing'):
        from core.routing.config import normalize_routing_cfg
        r = dict(spec['routing'])
        cfg = POPT_CFG.get_routing_cfg()
        cfg.update(enabled=True, node_call=r['node_call'], alias=r.get('alias', ''),
                   links=[dict(call=ln['call'], alias=ln.get('alias', ''), typ=ln.get('typ', 'N+'), port_id=0,
                               digis=[], hidden=False, enabled=True, axip_ip='127.0.0.1',
                               axip_port=int(ln['udp']), info='TW order', constatus=False)
                          for ln in r.get('links', [])],
                   local=[dict(call=c, alias=a, typ='L', hidden=False, enabled=True)
                          for c, a in r.get('local', [])])
        params = dict(cfg.get('params') or {})
        params.update(broadcast=1, infocast=6)       # N+ broadcasts every 10 s (the minimum)
        cfg['params'] = params
        if r.get('auto'):
            cfg['auto'] = r['auto']
        POPT_CFG.set_routing_cfg(normalize_routing_cfg(cfg))
    if spec.get('bbs'):
        b = POPT_CFG.get_BBS_cfg()
        b.update(spec['bbs'])
        POPT_CFG.set_BBS_cfg(b)
    _guard_loopback()
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()


class Rx:
    """ the stream at the edge of every connection of this instance (copy, then the original) """

    def __init__(self):
        self.lock = threading.Lock()
        self.items = []

    def install(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        orig = AX25Conn._process_recv_data
        rec = self

        def _process_recv_data(conn, data, *a, **kw):
            try:
                with rec.lock:
                    rec.items.append((len(rec.items), time.time(), str(getattr(conn, 'uid', '')),
                                      str(getattr(conn, 'my_call_str', '')), str(getattr(conn, 'to_call_str', '')),
                                      bytes(data).hex()))
            except Exception:       # noqa: BLE001 - the copy never disturbs the link
                pass
            return orig(conn, data, *a, **kw)
        AX25Conn._process_recv_data = _process_recv_data

    def since(self, n):
        with self.lock:
            return self.items[int(n):]


def _gui_listener(core):
    """ the GUI listener for the remote reader (test accounts and the fake security of the r66 tests) """
    from core.ui_port.net.api import GuiApi
    from web.gui_listener import GuiListener
    from test_gui_listener_loopback_r66 import Sec
    from test_gui_net_api_r66 import Accounts, Lock
    from test_web_server import make_hook
    from gui_compare.line import SlowLine
    sec, acc = Sec(), Accounts()
    acc.users[ADMIN] = ['admin', PW, 'h9a', False]
    api = GuiApi(core, get_security=lambda: sec, login_fn=acc.login, account_fn=acc.state, lock=Lock())
    line = SlowLine(None, delay=float(os.environ.get('TW_GUI_LINE_S', '0') or 0))
    listener = GuiListener(dict(enabled=True, host='127.0.0.1', port=0, head_timeout=5.0, body_timeout=5.0,
                                login_deadline_s=5.0, max_unauth=8, allowed_hosts=[f'127.0.0.1:{line.port}']),
                           core=core, api=api, security=make_hook('gui', sec))
    listener.cfg['port'] = 0
    problem = listener.start()
    assert problem == '', problem
    line.target = ('127.0.0.1', listener.address[1])
    return line.port, (listener, line)


class Agent:
    """ the commands of the module doc on a running core """

    def __init__(self, spec, rx=None):
        self.spec = spec
        self.rx = rx
        self.core = self.cm = self.local = None
        self.gui_port = 0
        self.keep = []
        self.extra = {}
        self.auto = {'rules': [], 'seen': set(), 'sent': []}
        self.auto_lock = threading.Lock()

    def start(self, core):
        """ the core runs: ports open, QSO stream on, GUI listener (spec gui), the autosend thread """
        self.core = core
        end = time.time() + 30
        while not core.port_manager.get_all_ports() and time.time() < end:
            time.sleep(0.1)
        core.port_manager.unblock_all_ports()
        from core.ui_port.client import LocalClient
        self.local = LocalClient(core)
        if self.spec.get('gui'):
            self.gui_port, held = _gui_listener(core)
            self.keep.append(held)
        self.local.query('qso', ch_id=1, since=0)       # the QSO stream on from the start (as a window would)
        self.cm = core.connection_manager
        threading.Thread(target=self._auto_loop, daemon=True).start()

    def all_conns(self):
        out = list(self.core.get_all_connections().values())
        out += [c for c in list(getattr(self.cm, 'l4_sessions', {}).values()) if c is not None and c not in out]
        return out

    def _auto_loop(self):
        auto = self.auto
        while True:
            time.sleep(0.002)
            with self.auto_lock:
                if not auto['rules']:
                    continue
                try:
                    now = self.all_conns()
                except Exception:       # noqa: BLE001 - the table changed under us, next round
                    continue
                for c in now:
                    key = (str(getattr(c, 'uid', '')), id(c))
                    if key in auto['seen']:
                        continue
                    try:
                        up = getattr(c, 'l3_state_id', None) == 5
                    except Exception:   # noqa: BLE001
                        up = False
                    if not up:
                        continue
                    auto['seen'].add(key)
                    for rule in auto['rules']:
                        if rule['n'] > 0 and str(c.my_call_str).upper() == rule['own'].upper():
                            rule['n'] -= 1
                            c.send_data(rule['text'].encode('latin-1'))
                            auto['sent'].append((time.time(), key[0]))
                    auto['rules'] = [r for r in auto['rules'] if r['n'] > 0]

    def find(self, cmd):
        if cmd.get('uid'):
            for c in self.all_conns():
                if str(getattr(c, 'uid', '')) == cmd['uid']:
                    return c
            raise KeyError('no connection %s' % cmd['uid'])
        peer = cmd['peer'].upper()
        hits = [c for c in self.all_conns()
                if str(c.to_call_str).upper() == peer and (not cmd.get('own') or str(c.my_call_str) == cmd['own'])]
        up = [c for c in hits if getattr(c, 'l3_state_id', None) == 5]
        if up or hits:
            return (up or hits)[-1]             # the connection that is up, else the newest
        raise KeyError('no connection to %s' % peer)

    def handle(self, cmd) -> dict:
        """ one command -> its answer; {'quit': True} ends serve() """
        op = cmd.get('op')
        core, cm = self.core, self.cm
        if op in self.extra:
            return self.extra[op](self, cmd)
        if op == 'connect':
            res = cm.new_outgoing_connection(dest_call=cmd['dest'], own_call=cmd['own'],
                                             via_calls=cmd.get('via') or [], port_id=0,
                                             axip_add=tuple(cmd.get('axip') or ('', 0)), exclusive=True,
                                             channel=int(cmd.get('ch', 1)))
            conn, msg = res if isinstance(res, tuple) else (res, '')
            if not conn:
                return {'err': str(msg)}
            ans = {'uid': str(conn.uid), 'ch': int(conn.ch_index)}
            if cmd.get('then'):         # the user types into the channel at once, while the link is set up
                ans['then_state'] = getattr(conn, 'l3_state_id', None)
                conn.send_data(cmd['then'].encode('latin-1'))
            return ans
        if op == 'send':
            c = self.find(cmd)
            state = getattr(c, 'l3_state_id', None)
            c.send_data(cmd['text'].encode('latin-1'))
            return {'ok': True, 't': time.time(), 'state': state}
        if op == 'disc':
            c = self.find(cmd)
            for _ in range(int(cmd.get('times', 1))):
                c.conn_disco()
            return {'ok': True, 't': time.time()}
        if op == 'conns':
            return {'conns': [dict(uid=str(c.uid), own=str(c.my_call_str), dest=str(c.to_call_str),
                                   state=getattr(c, 'l3_state_id', None), ch=int(getattr(c, 'ch_index', 0)))
                              for c in self.all_conns()]}
        if op == 'rx_n':
            return {'n': len(self.rx.items) if self.rx is not None else 0}
        if op == 'rx':
            items = self.rx.since(cmd.get('since', 0)) if self.rx is not None else []
            return {'rx': items, 'n': int(cmd.get('since', 0)) + len(items)}
        if op == 'qso':
            return {'qso': self.local.query('qso', ch_id=int(cmd['ch']), since=int(cmd.get('since', 0)))}
        if op == 'routing':
            eng = core.get_routing_engine()
            return {'nodes': sorted(str(getattr(n, 'call', n)) for n in (getattr(eng.db, 'nodes', {}) or {})),
                    'links_up': sorted(str(p.call) for p in eng.db.peers if getattr(p, 'conn', None) is not None)}
        if op == 'autosend':
            with self.auto_lock:
                self.auto['seen'].update((str(getattr(c, 'uid', '')), id(c)) for c in self.all_conns())
                self.auto['rules'].append({'own': cmd['own'], 'text': cmd['text'], 'n': int(cmd.get('n', 1))})
            return {'ok': True}
        if op == 'autosent':
            with self.auto_lock:
                return {'sent': list(self.auto['sent']), 'open': len(self.auto['rules'])}
        if op == 'axip':                # diagnosis: where this instance sends a call's frames
            from UserDB.UserDBmain import USER_DB
            call = cmd['call']
            return {'userdb': USER_DB.get_AXIP(call),
                    'conns': [[str(c.uid), list(getattr(c, 'axip_add', ()) or ())] for c in self.all_conns()
                              if str(getattr(c, 'to_call_str', '')) == call]}
        if op == 'gui_port':
            return {'port': self.gui_port}
        if op == 'quit':
            return {'quit': True}
        return {'err': 'unknown op %s' % op}

    def serve(self, lines, reply):
        """ the command loop: JSON lines in, one answer each; ends with 'quit' or the end of the lines """
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                ans = self.handle(json.loads(line))
            except Exception as ex:     # noqa: BLE001 - into the answer
                ans = {'err': '%s: %s' % (type(ex).__name__, ex)}
            if ans.get('quit'):
                return
            reply(ans)


def run(spec):
    reply_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def reply(obj):
        os.write(reply_fd, (json.dumps(obj, default=str) + '\n').encode())

    import cli  # noqa: F401
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    _guard_loopback()
    rx = Rx()
    rx.install()
    from core.popt_core import PoPTCore
    core = PoPTCore(gui_app=False)
    agent = Agent(spec, rx)
    try:
        agent.start(core)
        reply({'ready': True})
        agent.serve(sys.stdin, reply)
    finally:
        try:
            core.close_popt()
        except Exception:               # noqa: BLE001
            pass
        reply({'quit': True})
        os._exit(0)


if __name__ == '__main__':
    bootstrap(sys.argv[1])
    with open(sys.argv[3] if len(sys.argv) > 3 else 'tw_spec.json') as _fh:
        _spec = json.load(_fh)
    if sys.argv[2] == 'setup':
        setup(_spec)
    else:
        run(_spec)
