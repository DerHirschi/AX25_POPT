"""
TESTWACHE-205 (PRIO 176 live, real triggers): the peer station P of the live comparison - one headless PoPT
instance next to the test station A (station.py), in its own work folder of the pair (run._work_dir, data/ new),
AXIP on 127.0.0.1 only, invented calls MD6xxx. P is the other side of the radio: it calls A as a NET/ROM neighbour
(N+ link), forwards mail to A's box and answers A's connect (PRP). A is never changed by P except over its AXIP port.

    python3 peer.py ROOT          (cwd = P's work folder; env GC_PEER_UDP, GC_AXIP_UDP (A), GC_PEER (kinds, comma),
                                   GC_PEER_NODES (local stations announced at the start), GC_PEER_MAX (stations made))
        stdin JSON lines, one answer line each on the original stdout:
        {"op": "state"}                     -> routing / BBS / connections of P (a report)
        {"op": "nodes", "n": N}             -> the first N local stations of P announced as nodes (routing reload)
        {"op": "mail", "pn": n, "bl": m}    -> n PN to A's station call at A's box, m bulletins; forward to A started
        {"op": "fwd"}                       -> forward to A's box started
        {"op": "quit"}                      -> core closed (its links end with DISC)
The test side: PeerProc (start / cmd / stop, stop also kills - no core stays behind).
"""
import json
import os
import subprocess
import sys
import time

A_NODE, A_ALIAS, A_BOX = 'MD5ABC', 'ABC5', 'MD5BOX'      # = seed.STATION and the box seed.seed_peer makes
P_NODE, P_ALIAS, P_BOX = 'MD6PNO', 'PNO6', 'MD6PBX'
REGIO = '#TST.DEU.EU'
LOCAL_FMT = 'MD6L{:02d}'                                # P's local stations, announced as nodes ('L' links)
PEER_TEXT = 'gc live peer mail'


def local_calls(n: int) -> list:
    return [LOCAL_FMT.format(i) for i in range(int(n))]


def _kinds() -> set:
    return {k for k in os.environ.get('GC_PEER', '').split(',') if k}


def _routing_cfg(n_local: int) -> dict:
    from core.routing.config import normalize_routing_cfg
    from cfg.popt_config import POPT_CFG
    cfg = POPT_CFG.get_routing_cfg()
    cfg.update(enabled=True, node_call=P_NODE, alias=P_ALIAS,
               links=[dict(call=A_NODE, alias=A_ALIAS, typ='N+', port_id=0, digis=[], hidden=False, enabled=True,
                           axip_ip='127.0.0.1', axip_port=int(os.environ['GC_AXIP_UDP']), info='GC live',
                           constatus=False)],
               local=[dict(call=c, alias=f'L{c[-2:]}P6', typ='L', hidden=False, enabled=True)
                      for c in local_calls(n_local)])
    params = dict(cfg.get('params') or {})
    params.update(broadcast=1, infocast=6)          # N+ broadcasts every 10 s (minimum): a test of minutes
    cfg['params'] = params
    return normalize_routing_cfg(cfg)


def setup():
    import cli  # noqa: F401  (import order)
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg, getNew_BBS_FWD_cfg
    from cfg.constant import CLI_TYP_NODE
    from UserDB.UserDBmain import USER_DB
    POPT_CFG.set_first_setup(True)
    udp, a_udp = int(os.environ['GC_PEER_UDP']), int(os.environ['GC_AXIP_UDP'])
    kinds = _kinds()
    calls = [P_NODE, P_BOX] + local_calls(int(os.environ.get('GC_PEER_MAX', '0') or 0))
    for call in calls:
        st = getNew_station_cfg()
        st.update(stat_parm_Call=call, stat_parm_cli='BOX' if call == P_BOX else CLI_TYP_NODE,
                  stat_parm_Name=f'GC peer {call}')
        assert POPT_CFG.set_stat_CFG_fm_conf(st), call
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='GCPEER', parm_PortTyp='AXIP', parm_PortParm=('127.0.0.1', udp),
              parm_StationCalls=calls, parm_TXD=50)
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    for call in (A_NODE, A_BOX):
        assert USER_DB.set_AXIP(call, ('127.0.0.1', a_udp), new_user=True)
    if 'routing' in kinds:
        POPT_CFG.set_routing_cfg(_routing_cfg(int(os.environ.get('GC_PEER_NODES', '0') or 0)))
    if 'bbs' in kinds:
        from schedule.popt_sched import getNew_schedule_config
        b = POPT_CFG.get_BBS_cfg()
        f = getNew_BBS_FWD_cfg()
        f.update(port_id=0, regio=REGIO, dest_call=A_BOX, reverseFWD=True, bin_mode=True, fwd_mode='AUTO',
                 axip_add=('127.0.0.1', a_udp), noConnect=False, scheduler_cfg=getNew_schedule_config(intervall=60))
        b.update(user=P_BOX, regio=REGIO, sysop=P_NODE, enable_fwd=True, bin_mode=True, auto_conn=True,
                 passive_fwd=False, fwd_bbs_cfg={A_BOX: f})
        POPT_CFG.set_BBS_cfg(b)
    ports = POPT_CFG.get_port_CFGs().values()
    assert {p['parm_PortTyp'] for p in ports} <= {'AXIP'}, 'only AXIP ports'
    assert all(p['parm_PortParm'][0] == '127.0.0.1' for p in ports), 'only loopback'
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()


def _state(core) -> dict:
    out = {'at': time.time()}
    eng = core.get_routing_engine()
    try:
        out['routing'] = {'enabled': bool(getattr(eng, 'enabled', False)),
                          'links_up': sorted(str(p.call) for p in eng.db.peers if getattr(p, 'conn', None) is not None),
                          'nodes': len(getattr(eng.db, 'nodes', {}) or {})}
    except Exception as ex:          # noqa: BLE001 - a report
        out['routing'] = repr(ex)[:200]
    try:
        out['conns'] = [f'{c.my_call_str}>{c.to_call_str}' for c in core.get_all_connections().values()]
    except Exception as ex:          # noqa: BLE001
        out['conns'] = repr(ex)[:200]
    try:
        bbs = core.get_bbs()
        out['bbs_to_a'] = _partner(bbs) if bbs is not None else None
    except Exception as ex:          # noqa: BLE001
        out['bbs_to_a'] = repr(ex)[:200]
    return out


def _mail(core, pn: int, bl: int) -> dict:
    from bbs.bbs_constant import GET_MSG_STRUC
    bbs = core.get_bbs()
    if bbs is None:
        return {'error': 'no BBS in the peer'}
    mids, routed = [], []
    for typ, n, receiver, at in (('P', pn, A_NODE, f'{A_BOX}.{REGIO}'), ('B', bl, 'TEST', 'TST')):
        for i in range(int(n)):
            msg = GET_MSG_STRUC()
            msg.update(message_type=typ, sender=P_NODE, sender_bbs=f'{P_BOX}.{REGIO}', receiver=receiver,
                       recipient_bbs=at, subject=f'{PEER_TEXT} {typ} {i} {time.strftime("%H%M%S")}',
                       msg=f'{PEER_TEXT} {typ} {i}\r'.encode(), flag='S+')
            mid = bbs.new_own_msg(msg, 'user', 'UTF-8')
            mids.append(mid)
            routed.append(bool(bbs.add_local_msg_to_fwd_by_id(mid=mid)))
    fwd = list(bbs.fwd_start(A_BOX))
    # the forward runs: the answer (its 'at') once P's queue to A is empty again (the mails are at A), at most 90 s
    end, part = time.time() + 90, {}
    while time.time() < end:
        time.sleep(0.5)
        part = _partner(bbs)
        if part.get('state') == 'idle' and not part.get('q_pn') and not part.get('q_bl') and part.get('last_ok'):
            break
    return {'mids': mids, 'routed': routed, 'fwd': fwd, 'partner': part, 'at': time.time()}


def _partner(bbs) -> dict:
    snap = dict(bbs.get_status_snapshot() or {})
    for p in snap.get('partners') or []:
        if p.get('call') == A_BOX:
            return {k: p.get(k) for k in ('state', 'q_pn', 'q_bl', 'last_ok')}
    return {}


def run():
    reply_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def reply(obj):
        os.write(reply_fd, (json.dumps(obj, default=str) + '\n').encode())

    import cli  # noqa: F401
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from core.popt_core import PoPTCore
    core = PoPTCore(gui_app=False)
    end = time.time() + 30
    while not core.port_manager.get_all_ports() and time.time() < end:
        time.sleep(0.1)
    core.port_manager.unblock_all_ports()
    reply({'ready': True, 'at': time.time()})
    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
                op = cmd.get('op')
                at = time.time()
                if op == 'state':
                    reply(_state(core))
                elif op == 'nodes':
                    from cfg.popt_config import POPT_CFG
                    POPT_CFG.set_routing_cfg(_routing_cfg(int(cmd.get('n', 0))))
                    core.get_routing_engine().reload_config()
                    reply({'at': at, 'local': local_calls(int(cmd.get('n', 0)))})
                elif op == 'mail':
                    reply(dict({'asked': at}, **_mail(core, cmd.get('pn', 1), cmd.get('bl', 0))))
                elif op == 'fwd':
                    reply({'at': at, 'fwd': list(core.get_bbs().fwd_start(A_BOX))})
                elif op == 'quit':
                    break
                else:
                    reply({'error': f'unknown op {op}'})
            except Exception as ex:      # noqa: BLE001 - into the answer
                reply({'error': f'{type(ex).__name__}: {ex}'[:300]})
    finally:
        try:
            core.close_popt()
        except Exception:               # noqa: BLE001
            pass
        reply({'quit': True, 'at': time.time()})
        os._exit(0)


class PeerProc:
    """ test side: P as a subprocess of the test (its work folder inside the pair's base, removed with it) """

    def __init__(self, base: str, out: str, env: dict):
        from gui_compare.run import _work_dir
        self.work = _work_dir(base, f'p{int(time.time() * 1000) % 100000}')
        self.log_path = os.path.join(out, 'peer.log')
        self.env = dict(os.environ, PYTHONDONTWRITEBYTECODE='1', **env)
        self.proc = None
        self.ready = {}

    def start(self, budget: float = 90.0) -> dict:
        here = os.path.dirname(os.path.abspath(__file__))
        root = os.path.dirname(os.path.dirname(here))
        log = open(self.log_path, 'a')
        r = subprocess.run([sys.executable, os.path.abspath(__file__), root, 'setup'], cwd=self.work, env=self.env,
                           stdout=log, stderr=subprocess.STDOUT, timeout=120)
        if r.returncode:
            return {'error': f'peer setup rc {r.returncode}'}
        self.proc = subprocess.Popen([sys.executable, os.path.abspath(__file__), root, 'run'], cwd=self.work,
                                     env=self.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log,
                                     text=True, bufsize=1)
        self.ready = self._read(budget)
        return self.ready

    def _read(self, budget: float) -> dict:
        import select
        end = time.monotonic() + budget
        while time.monotonic() < end:
            if self.proc.poll() is not None:
                return {'error': f'peer ended rc {self.proc.returncode}'}
            ready, _w, _x = select.select([self.proc.stdout], [], [], 0.5)
            if ready:
                line = self.proc.stdout.readline()
                if line.strip():
                    try:
                        return json.loads(line)
                    except ValueError:
                        return {'error': f'peer said {line[:200]!r}'}
        return {'error': 'no answer of the peer'}

    def cmd(self, op: str, budget: float = 60.0, **args) -> dict:
        if self.proc is None or self.proc.poll() is not None:
            return {'error': 'peer not running'}
        try:
            self.proc.stdin.write(json.dumps(dict(args, op=op)) + '\n')
            self.proc.stdin.flush()
        except OSError as ex:
            return {'error': repr(ex)}
        return self._read(budget)

    def stop(self, budget: float = 30.0) -> dict:
        """ quit (the core closes, its links end); killed when it does not end - never left running """
        if self.proc is None:
            return {'error': 'not started'}
        got = {}
        if self.proc.poll() is None:
            at = time.time()
            got = self.cmd('quit', budget=budget) or {}
            got.setdefault('at', at)
            try:
                self.proc.wait(budget)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(10)
                got['killed'] = True
        got['rc'] = self.proc.returncode
        return got

    def log(self) -> str:
        try:
            with open(self.log_path, errors='replace') as fh:
                return fh.read()
        except OSError:
            return ''


if __name__ == '__main__':
    sys.path[:0] = [os.path.abspath(sys.argv[1]), os.path.join(os.path.abspath(sys.argv[1]), 'tests')]
    {'setup': setup, 'run': run}[sys.argv[2]]()
