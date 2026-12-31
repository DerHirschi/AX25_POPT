"""
TESTWACHE-207: one headless PoPT instance for the CLI state tests (tests/test_cli_states_*_tw.py, harness
tests/cli_states_harness.py), driven over stdin/stdout (JSON lines). Code from the source tree given as first
argument; all data in the cwd (a temporary folder of the test). AXIP on 127.0.0.1 only, invented MD calls.

  python3 cli_states_agent.py SRC setup JSON
      JSON: {"role": "user"|"srv", "udp": n, "peer_udp": n, "calls": [...], "peers": [...],
             "node": C, "box": C, "users": {CALL: {"op": n, "new": bool, "attrs": {...}}},
             "txd": ms, "t2": ms|null, "axip": {CALL: udp},
             "bbs": {...}, "ft": {...}, "files": {rel: text}, "hook": "module:function"}
      axip: more stations at S (e.g. one that never answers); users[CALL]["attrs"]: any user DB attributes
      (Name, QTH, LOC, Encoding, rights, auth_password, bbs_pw, bbs_pw_type ...). The SYS password with which the
      station CALL logs in HERE is auth_password; sys_pw (also the old key users[CALL]["sys_pw"]) is the password
      with which this PoPT logs in AT the station CALL (Baycom 3/6 of the remote station);
      udb: {CALL: {attrs}} user DB entries made in either role (U: the entries of NODE/BOX with sys_pw ... for the
      login of U at S); bbs: into the BBS cfg; ft: into
      the ft cfg (share_enabled, share_upload_enabled ...); files: into data/ft_share/ of the instance; hook:
      fn(cfg) at the end of the setup (POPT_CFG / USER_DB of the instance; saved afterwards)  (port timings; t2 given = T2 fixed, auto off)
      user: station calls without a CLI (NO-CLI: a terminal, it answers nothing), the peers' AXIP = peer_udp
      srv:  NODE station "node" + BOX station "box" (BBS on, no forward, no automatic call), the users' AXIP
            = peer_udp, their user DB entries (OP lines, registered or new, an own SYS password of the test)
  python3 cli_states_agent.py SRC run [JSON patches]
      patches: {"module.attr": value} set before the core starts (time limits of the test only)
      {"op": "connect", "own": C, "dest": C}            -> {"uid"}       (records all RX text of the link)
      {"op": "send", "uid": u, "hex": h}                -> {"ok"}        raw bytes as the user types them
      {"op": "wait", "uid": u, "re": r, "since": n, "t": s} -> {"ok", "pos", "end", "text"} text = latin-1
      {"op": "rx", "uid": u, "since": n}                -> {"text", "end", "state"}
      {"op": "state", "uid": u}                         -> {"l3": n|None}
      {"op": "disc", "uid": u}                          -> {"ok"}
      {"op": "clis"}                                    -> {"clis": [{own, dest, l3, cli, st, sub}]}
      {"op": "sql", "q": "SELECT ..."}                  -> {"rows"}      (srv: the BBS DB, SELECT only)
      {"op": "mails", "to": C, "n": n, "lines": n, "typ": "P"|"B", "dist": D} -> {"bids"}  (srv: mails at the box)
      {"op": "hook", "fn": "module:function", "args": {}} -> {"result"}  fn(core, **args) in the running instance
      {"op": "attr", "path": "module.attr"}             -> {"value"}
      {"op": "quit"}
Replies go to the original stdout; everything PoPT prints goes to stderr.
"""
import binascii
import importlib
import json
import os
import re
import sys
import threading
import time

SRC = os.path.abspath(sys.argv[1])
sys.path.insert(0, SRC)
sys.path.insert(1, os.path.join(SRC, 'tests'))      # hooks of the test modules (module:function)
REGIO = '#TST.DEU.EU'


def _guard_loopback():
    from cfg.popt_config import POPT_CFG
    ports = POPT_CFG.get_port_CFGs().values()
    assert {p['parm_PortTyp'] for p in ports} <= {'AXIP'}, 'only AXIP ports'
    assert all(p['parm_PortParm'][0] == '127.0.0.1' for p in ports), 'only loopback'


def setup(cfg: dict):
    import cli  # noqa: F401  (import order)
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg
    from cfg.constant import CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_NO_CLI
    from UserDB.UserDBmain import USER_DB
    POPT_CFG.set_first_setup(True)
    if cfg['role'] == 'user':
        calls = list(cfg['calls'])
        typ = {c: CLI_TYP_NO_CLI for c in calls}
    else:
        calls = [cfg['node'], cfg['box']]
        typ = {cfg['node']: CLI_TYP_NODE, cfg['box']: CLI_TYP_BOX}
    for call in calls:
        st = getNew_station_cfg()
        st.update(stat_parm_Call=call, stat_parm_cli=typ[call], stat_parm_Name='TW207 ' + call)
        assert POPT_CFG.set_stat_CFG_fm_conf(st), call
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='TW207', parm_PortTyp='AXIP',
              parm_PortParm=('127.0.0.1', int(cfg['udp'])), parm_StationCalls=calls, parm_TXD=int(cfg.get('txd', 50)))
    if cfg.get('t2') is not None:
        pc.update(parm_T2=int(cfg['t2']), parm_T2_auto=False)
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    for p in cfg.get('peers', []):
        assert USER_DB.set_AXIP(p, ('127.0.0.1', int(cfg['peer_udp'])), new_user=True)
    for c_, attrs in (cfg.get('udb') or {}).items():
        ent = USER_DB.get_entry(c_, add_new=True)
        for k, v in (attrs or {}).items():
            assert hasattr(ent, k), 'user DB entry has no %s' % k
            setattr(ent, k, v)
    for c_, u_ in (cfg.get('axip') or {}).items():
        assert USER_DB.set_AXIP(c_, ('127.0.0.1', int(u_)), new_user=True)
    if cfg['role'] == 'srv':
        b = POPT_CFG.get_BBS_cfg()
        b.update(user=cfg['box'], regio=REGIO, sysop=cfg['node'], enable_fwd=False, auto_conn=False,
                 passive_fwd=False, fwd_bbs_cfg={})
        POPT_CFG.set_BBS_cfg(b)
        for call, u in (cfg.get('users') or {}).items():
            assert USER_DB.set_AXIP(call, ('127.0.0.1', int(cfg['peer_udp'])), new_user=True)
            ent = USER_DB.get_entry(call, add_new=True)
            ent.cli_sidestop = int(u.get('op', 0))
            ent.bbs_newUser = bool(u.get('new', False))
            if not u.get('new', False):
                ent.Name = 'Tester'
                ent.PRmail = call + '@' + cfg['box'] + '.' + REGIO
            if u.get('sys_pw'):
                ent.sys_pw = u['sys_pw']
            for k, v in (u.get('attrs') or {}).items():
                assert hasattr(ent, k), 'user DB entry has no %s' % k
                setattr(ent, k, v)
        if cfg.get('bbs'):
            b = POPT_CFG.get_BBS_cfg()
            b.update(cfg['bbs'])
            POPT_CFG.set_BBS_cfg(b)
    if cfg.get('ft'):
        ft = dict(POPT_CFG.get_ft_cfg())
        for k, v in cfg['ft'].items():
            assert k in ft, 'ft cfg has no %s' % k
            ft[k] = v
        POPT_CFG.set_ft_cfg(ft)
    if cfg.get('files'):
        from cfg.constant import CFG_data_path
        root = os.path.realpath(os.path.join(CFG_data_path, 'ft_share'))
        for rel, text in cfg['files'].items():
            path = os.path.realpath(os.path.join(root, rel))
            assert path.startswith(root + os.sep), rel
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, 'wb') as fh:
                fh.write(text.encode('utf-8') if isinstance(text, str) else bytes(text))
    if cfg.get('hook'):
        _hook(cfg['hook'])(cfg)
    _guard_loopback()
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()


def _hook(spec: str):
    """ 'module:function' of tests/ (or the source tree) """
    mod, fn = spec.split(':', 1)
    return getattr(importlib.import_module(mod), fn)


def _resolve(path: str):
    mod, attr = path.rsplit('.', 1)
    obj = None
    parts = mod.split('.')
    for i in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module('.'.join(parts[:i]))
        except ImportError:
            continue
        for p in parts[i:]:
            obj = getattr(obj, p)
        break
    if obj is None:
        raise ImportError(mod)
    return obj, attr


def run(patches: dict):
    reply_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    lock = threading.Lock()

    def reply(obj):
        os.write(reply_fd, (json.dumps(obj, default=str) + '\n').encode())

    import cli  # noqa: F401
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    _guard_loopback()
    for path, value in (patches or {}).items():
        obj, attr = _resolve(path)
        assert hasattr(obj, attr), path
        setattr(obj, attr, value)
    from core.popt_core import PoPTCore
    from cfg.popt_config import POPT_CFG as POPT_CFG_
    core = PoPTCore(gui_app=False)
    end = time.time() + 30
    while not core.port_manager.get_all_ports() and time.time() < end:
        time.sleep(0.1)
    core.port_manager.unblock_all_ports()
    cm = core.connection_manager
    links = {}          # uid -> [conn, bytearray]
    reply({'ready': True})

    def capture(conn):
        buf = bytearray()
        orig = conn._send_gui_QSO_rx

        def rx(data, *a, **kw):
            with lock:
                buf.extend(bytes(data))
            return orig(data, *a, **kw)
        conn._send_gui_QSO_rx = rx
        return buf

    def l3(conn):
        if conn not in cm.get_all_connections().values():
            return None
        return getattr(conn, 'l3_state_id', None)

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
                op = cmd.get('op')
                if op == 'connect':
                    # a link of the same pair that is still ending (or a late frame of the old one) would give the
                    # new link another SSID: wait until the pair is free, retry once it got a wrong own call
                    own_, dest_ = cmd['own'].upper(), cmd['dest'].upper()

                    def pair_busy():
                        for c in cm.get_all_connections().values():
                            calls = {str(c.my_call_str).upper().split('-')[0], str(c.to_call_str).upper().split('-')[0]}
                            if calls == {own_, dest_}:
                                return True
                        return False
                    conn, msg = None, 'pair busy'
                    stop = time.time() + 20
                    free_since = None
                    while time.time() < stop:
                        if pair_busy():
                            free_since = None
                            time.sleep(0.05)
                            continue
                        if free_since is None:
                            free_since = time.time()
                        if links and time.time() - free_since < 0.5:      # free for 0.5 s (late frames)
                            time.sleep(0.05)
                            continue
                        res = cm.new_outgoing_connection(dest_call=cmd['dest'], own_call=cmd['own'], via_calls=[],
                                                         port_id=0, axip_add=('127.0.0.1', int(cmd['axip_udp'])),
                                                         exclusive=True)
                        conn, msg = res if isinstance(res, tuple) else (res, '')
                        if conn and str(conn.my_call_str).upper() != own_:
                            conn.conn_disco()
                            conn, msg = None, 'own call %s' % conn
                            time.sleep(0.3)
                            continue
                        break
                    if not conn:
                        reply({'err': str(msg)})
                        continue
                    uid = '%s>%s#%d' % (cmd['own'], cmd['dest'], len(links))
                    links[uid] = [conn, capture(conn)]
                    reply({'uid': uid})
                elif op == 'send':
                    conn = links[cmd['uid']][0]
                    conn.send_data(binascii.unhexlify(cmd['hex']))
                    reply({'ok': True})
                elif op in ('wait', 'rx'):
                    conn, buf = links[cmd['uid']]
                    since = int(cmd.get('since', 0))
                    if op == 'rx':
                        with lock:
                            data = bytes(buf[since:])
                        reply({'text': data.decode('latin-1'), 'end': since + len(data), 'l3': l3(conn)})
                        continue
                    rx_ = re.compile(cmd['re'].encode('latin-1'), re.S)
                    stop = time.monotonic() + float(cmd.get('t', 20))
                    got = None
                    while True:
                        with lock:
                            data = bytes(buf[since:])
                        m = rx_.search(data)
                        if m:
                            got = m
                            break
                        if time.monotonic() > stop:
                            break
                        time.sleep(0.02)
                    reply({'ok': got is not None, 'pos': since + (got.end() if got else 0),
                           'end': since + len(data), 'text': data.decode('latin-1'), 'l3': l3(conn)})
                elif op == 'state':
                    reply({'l3': l3(links[cmd['uid']][0])})
                elif op == 'disc':
                    links[cmd['uid']][0].conn_disco()
                    reply({'ok': True})
                elif op == 'clis':
                    out = []
                    for c in cm.get_all_connections().values():
                        cl = getattr(c, 'cli', None)
                        out.append(dict(own=str(c.my_call_str), dest=str(c.to_call_str),
                                        l3=getattr(c, 'l3_state_id', None),
                                        cli=getattr(cl, 'cli_name', None), st=getattr(cl, 'state_index', None),
                                        sub=getattr(cl, '_send_msg_state', None)))
                    reply({'clis': out})
                elif op == 'sql':
                    q = cmd['q']
                    assert q.lstrip().upper().startswith('SELECT'), 'SELECT only'
                    rows = core.get_bbs().get_db()._send_query(q)
                    reply({'rows': [[(binascii.hexlify(v).decode() if isinstance(v, (bytes, bytearray)) else v)
                                     for v in r] for r in (rows or [])]})
                elif op == 'mails':
                    # n mails at the box (the box CLI's own way, submit_prepared): typ P to call / B to a board
                    from bbs.bbs_constant import GET_MSG_STRUC
                    bbs = core.get_bbs()
                    box = POPT_CFG_.get_BBS_cfg().get('user', '')
                    addr = box + '.' + REGIO
                    bids = []
                    for i in range(int(cmd.get('n', 1))):
                        m = GET_MSG_STRUC()
                        body = ''.join('%s %d line %d\r' % (cmd.get('text', 'mail'), i, k)
                                       for k in range(int(cmd.get('lines', 3))))
                        m.update(message_type=cmd.get('typ', 'P'), sender=cmd.get('sender', 'MD3TSE'),
                                 sender_bbs=addr, receiver=cmd['to'],
                                 recipient_bbs=addr if cmd.get('typ', 'P') == 'P' else cmd.get('dist', ''),
                                 subject='%s %d' % (cmd.get('subject', 'T207 mail'), i), msg=body.encode())
                        res = bbs.submit_prepared(m, sync=True, enc='UTF-8')
                        bids.append(res.get('bid') if res.get('ok') else 'ERR %s' % res.get('text_key'))
                    reply({'bids': bids})
                elif op == 'hook':
                    reply({'result': _hook(cmd['fn'])(core, **(cmd.get('args') or {}))})
                elif op == 'attr':
                    obj, attr = _resolve(cmd['path'])
                    reply({'value': getattr(obj, attr)})
                elif op == 'quit':
                    break
                else:
                    reply({'err': 'unknown op %s' % op})
            except Exception as ex:
                reply({'err': '%s: %s' % (type(ex).__name__, ex)})
    finally:
        try:
            core.close_popt()
        except Exception:
            pass
        os._exit(0)


if __name__ == '__main__':
    if sys.argv[2] == 'setup':
        setup(json.loads(sys.argv[3]))
    else:
        run(json.loads(sys.argv[3]) if len(sys.argv) > 3 else {})
