"""
One headless PoPT instance for tests/test_ax25_disc_two_instances_tw.py (DEV-Testwache), driven over stdin/stdout
(JSON lines). The code comes from the source tree given as first argument; all data lives in the cwd (a temporary
folder of the test). AXIP on 127.0.0.1 only, invented MD calls.

  python3 tests/tools/two_instance_agent.py SRC setup CALL UDP PEER=UDP [...] [--lplus=JSON]
      fresh data/: station CALL (NODE CLI), one AXIP port 127.0.0.1:UDP, the peers' AXIP addresses in the user DB;
      --lplus={"peer": CALL, "ip": "127.0.0.1", "port": UDP}: routing on, node call = CALL, one link of type L+ to
      the peer (the L+ test connect, core/routing/local_measure.py)
  python3 tests/tools/two_instance_agent.py SRC run
      {"op": "connect", "dest": C, "own": C, "axip": [ip, udp]} -> {"uid"} | {"err"}
      {"op": "conns"}                    -> {"conns": [{uid, own, dest, state}]}
      {"op": "disc", "uid": u, "times": 1|2, "data": n, "wait4": bool} -> {"states": [...]}
          conn_disco once or twice at once (the second one is the hard end); data: n bytes queued first;
          wait4: the second one only once the link is in state 4 (the first DISC went)
      {"op": "flood", "uid": u, "n": bytes}  -> {"ok"}   send n bytes (I frames) on that link
      {"op": "quit"}
Replies go to the original stdout; everything PoPT prints goes to stderr.
"""
import json
import os
import sys
import time

SRC = os.path.abspath(sys.argv[1])
sys.path.insert(0, SRC)


def _guard_loopback():
    from cfg.popt_config import POPT_CFG
    ports = POPT_CFG.get_port_CFGs().values()
    assert {p['parm_PortTyp'] for p in ports} <= {'AXIP'}, 'only AXIP ports'
    assert all(p['parm_PortParm'][0] == '127.0.0.1' for p in ports), 'only loopback'


def setup(call, udp, peers, lplus=None):
    import cli  # noqa: F401  (import order)
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg
    from cfg.constant import CLI_TYP_NODE
    from UserDB.UserDBmain import USER_DB
    st = getNew_station_cfg()
    st.update(stat_parm_Call=call, stat_parm_cli=CLI_TYP_NODE)
    assert POPT_CFG.set_stat_CFG_fm_conf(st)
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='TWLOOP', parm_PortTyp='AXIP', parm_PortParm=('127.0.0.1', udp),
              parm_StationCalls=[call], parm_TXD=50)
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    for p in peers:
        pc_, pu = p.split('=')
        assert USER_DB.set_AXIP(pc_, ('127.0.0.1', int(pu)), new_user=True)
    if lplus:
        from core.routing.config import normalize_routing_cfg
        POPT_CFG.set_routing_cfg(normalize_routing_cfg({
            'enabled': True, 'node_call': call,
            'links': [{'call': lplus['peer'], 'typ': 'L+', 'port_id': 0, 'axip_ip': lplus['ip'],
                       'axip_port': int(lplus['port'])}]}))
    _guard_loopback()
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()


def run():
    reply_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def reply(obj):
        os.write(reply_fd, (json.dumps(obj, default=str) + '\n').encode())

    import cli  # noqa: F401
    from cfg.cfg_fnc import init_dir_struct
    init_dir_struct()
    _guard_loopback()
    from core.popt_core import PoPTCore
    core = PoPTCore(gui_app=False)
    end = time.time() + 20
    while not core.port_manager.get_all_ports() and time.time() < end:
        time.sleep(0.1)
    core.port_manager.unblock_all_ports()
    cm = core.connection_manager
    reply({'ready': True})

    def find(uid):
        for c in cm.get_all_connections().values():
            if str(getattr(c, 'uid', '')) == uid:
                return c
        raise KeyError('no connection %s' % uid)

    try:
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            try:
                cmd = json.loads(line)
                op = cmd.get('op')
                if op == 'connect':
                    res = cm.new_outgoing_connection(dest_call=cmd['dest'], own_call=cmd['own'], via_calls=[],
                                                     port_id=0, axip_add=tuple(cmd.get('axip') or ('', 0)),
                                                     exclusive=True)
                    conn, msg = res if isinstance(res, tuple) else (res, '')
                    reply({'uid': str(conn.uid)} if conn else {'err': str(msg)})
                elif op == 'conns':
                    reply({'conns': [dict(uid=str(c.uid), own=str(c.my_call_str), dest=str(c.to_call_str),
                                          state=getattr(c, 'l3_state_id', None))
                                     for c in cm.get_all_connections().values()]})
                elif op == 'disc':
                    c = find(cmd['uid'])
                    if cmd.get('data'):
                        c.send_data(b'x' * int(cmd['data']) + b'\r')
                    states = [c.l3_state_id]
                    c.conn_disco()
                    states.append(c.l3_state_id)
                    if int(cmd.get('times', 1)) > 1:
                        if cmd.get('wait4'):
                            end = time.time() + 5
                            while c.l3_state_id != 4 and time.time() < end:
                                time.sleep(0.005)
                            states.append(c.l3_state_id)
                        c.conn_disco()
                        states.append(c.l3_state_id)
                    reply({'states': states})
                elif op == 'flood':
                    find(cmd['uid']).send_data(b'y' * int(cmd.get('n', 20000)))
                    reply({'ok': True})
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
        args = sys.argv[3:]
        lp = [a for a in args if a.startswith('--lplus=')]
        rest = [a for a in args if not a.startswith('--')]
        setup(rest[0], int(rest[1]), rest[2:], json.loads(lp[0].split('=', 1)[1]) if lp else None)
    else:
        run()
