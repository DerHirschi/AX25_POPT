"""
Helper of test_aprs_r69_port0.TestEndToEnd (not a test itself): a fresh installation like a new user (R69 live
report 'the beacon never goes out'). Phase A: first start wizard (AXIP port 0 on 127.0.0.1). Phase B: core without
GUI, the APRS wizard through its menu function (beacon on port 0, 'send' ticked in the preview), then the
scheduler's beacon run - received as a UDP datagram by a socket of this helper on 127.0.0.1. An AXIP port sends a
UI frame without an address only to its routing links (AX25Port._ui_routing_targets); a new installation has none,
so that lookup gives the helper's socket - the only stand-in. Nothing leaves the host. Prints 'RESULT <json>'.
Calls MD..., ports from the test (from 10093 up).
"""
import json
import os
import socket
import sys
import time

sys.path.insert(0, os.getcwd())
PHASE, AXIP, LISTEN = sys.argv[1], sys.argv[2], int(sys.argv[3])
sys.argv = [sys.argv[0], PHASE, AXIP, str(LISTEN)]
import wizard_e2e_run as e2e               # noqa: E402  (tests/tools, next to this file; after sys.argv: it reads its ports from there)

OUT = {}


def phase_b():
    e2e._patch_window()
    core = e2e._start_core()
    try:
        from cfg.popt_config import POPT_CFG
        OUT['ports_up'] = e2e._ports_up(core, 1)
        OUT['port_ids'] = core.get_all_port_ids()
        from gui.wizard.aprs_app import open_aprs_wizard
        win = open_aprs_wizard(e2e._MainGui(core))
        if e2e.walk(win.run, {'aprs_call': 'MD1ABC', 'locator': 'JO31NF', 'be_interval': '10'}, 'aprs'):
            win.run.set_sends('enable_beacon', True)
            win.run.finish()
            e2e.settle(win.run)
        OUT['wizard'] = e2e.results(win.run)
        win.close()
        beacons = POPT_CFG.get_APRS_beacon_cfg()
        OUT['beacon'] = {k: beacons['MD1ABC'].get(k) for k in ('be_enabled', 'be_ports', 'be_symbol')}
        from ax25.ax25_ports.ax25Port import AX25Port
        AX25Port._ui_routing_targets = staticmethod(lambda _port, _call: [('127.0.0.1', LISTEN)])
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.bind(('127.0.0.1', LISTEN))
        sock.settimeout(0.2)
        sent = []
        tasker = next(o for o in (getattr(core, n, None) for n in dir(core))
                      if hasattr(o, '_start_aprs_BeaconTask'))

        def run(conf):
            del sent[:]
            reason = tasker._start_aprs_BeaconTask(dict(conf))
            end = time.monotonic() + 5
            while time.monotonic() < end and not sent:
                try:
                    sent.append(sock.recv(2048).decode('latin1', 'replace'))
                except socket.timeout:
                    continue
            return [repr(reason), list(sent)]
        conf = dict(beacons['MD1ABC'])
        OUT['wizard_beacon'] = run(conf)
        OUT['settings_beacon'] = run(dict(conf, be_ports=['0']))     # as the old settings window saved it
        OUT['beacon_off'] = run(dict(conf, be_enabled=False))      # counter check: off sends nothing
    finally:
        OUT['fail'] = e2e.OUT['fail']
        print('RESULT ' + json.dumps(OUT, default=str))
        core.close_popt()


if __name__ == '__main__':
    if PHASE == 'A':
        e2e.phase_a()
        print('RESULT ' + json.dumps(e2e.OUT))
    else:
        phase_b()
