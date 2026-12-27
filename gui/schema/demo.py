"""Simulated inputs for the system schema (DEV-GUI SY1/SY2): demo mode of the window and tests.
Test calls and made-up values only; no addresses."""
import math


def demo_inputs(ts: float, step: int = 0) -> dict:
    """One collection as the real sources would give it; counters grow with step (2 s per step)."""
    wave = 1.0 + 0.5 * math.sin(step / 3.0)
    return {
        'ts': ts,
        'host': {'call': 'MD1TES', 'running': True, 'uptime': 3 * 86400 + 4 * 3600},
        'ports': [
            {'id': 0, 'typ': 'KISSSER', 'name': 'VHF 1k2', 'running': True, 'digi': True,
             'rx_bytes': int(40 * 2 * step * wave), 'tx_bytes': int(120 * 2 * step * wave)},
            {'id': 1, 'typ': 'AGWPE-TCP', 'name': 'UHF 9k6', 'running': True, 'digi': False,
             'rx_bytes': 15 * 2 * step, 'tx_bytes': 0},
            {'id': 2, 'typ': 'AX25KERNEL', 'name': 'ax0', 'running': False, 'digi': False,
             'rx_bytes': 0, 'tx_bytes': 0},
            {'id': 3, 'typ': 'AXIP', 'name': 'AXUDP', 'running': True, 'digi': False,
             'rx_bytes': 600 * 2 * step, 'tx_bytes': 900 * 2 * step},
            {'id': 4, 'typ': 'TELNET', 'name': 'Telnet', 'running': True, 'digi': False,
             'rx_bytes': 12 * 2 * step, 'tx_bytes': 80 * 2 * step},
            {'id': 5, 'typ': 'TNC-EMU-TCP-SRV', 'name': 'TNC-Emu', 'running': True, 'digi': False,
             'rx_bytes': 5 * 2 * step, 'tx_bytes': 5 * 2 * step},
        ],
        'conns': [
            {'kind': 'l2', 'uid': 'C1', 'dst': 'MD2XYZ-3', 'port': 0, 'time': 862, 'rx_bytes': 18400,
             'tx_bytes': 3100, 'rtt': 2.4, 'state': 'link', 'link': True},
            {'kind': 'l2', 'uid': 'C2', 'dst': 'TEST01', 'port': 1, 'time': 120, 'rx_bytes': 500,
             'tx_bytes': 2300, 'rtt': 1.1, 'state': 'con'},
            {'kind': 'l2', 'uid': 'C3', 'dst': 'MD3ABC', 'port': 3, 'time': 45, 'rx_bytes': 9000,
             'tx_bytes': 12000, 'rtt': 0.3, 'state': 'con', 'bbs': True},
            {'kind': 'host', 'uid': 'T1', 'dst': 'MD4DEF', 'port': 4, 'time': 300, 'rx_bytes': 800,
             'tx_bytes': 4000, 'rtt': None, 'state': 'con'},
            {'kind': 'l2', 'uid': 'D1', 'dst': 'TEST02', 'port': 0, 'time': 30, 'rx_bytes': 200,
             'tx_bytes': 200, 'rtt': None, 'state': 'con', 'digi': True},
            {'kind': 'l4', 'uid': 'NR-1', 'dst': 'MD5GHI', 'port': None, 'time': 600, 'rx_bytes': 1500,
             'tx_bytes': 700, 'rtt': None, 'state': 'con'},
            {'kind': 'l2', 'uid': 'LL1', 'dst': 'MD1TES-5', 'port': None, 'time': 1000, 'rx_bytes': 50,
             'tx_bytes': 50, 'rtt': None, 'state': 'con'},
        ],
        'router': {'enabled': True, 'links_up': 3, 'links': 4, 'nodes': 57, 'circuits': 2},
        'security': [
            {'service': 'ax25', 'port_id': None, 'level': 'half', 'alarm': 'calm',
             'sentence': 'AX.25: meldet nur'},
            {'service': 'tnc_emu', 'port_id': 5, 'proto': 'tcp', 'level': 'full', 'alarm': 'calm',
             'sentence': 'TNC_EMU Port 5: schützt'},
            {'service': 'axip', 'port_id': 3, 'proto': 'udp', 'level': 'full', 'alarm': 'busy',
             'sentence': 'AXIP Port 3: schützt, 41 Ereignisse in 1 h'},
            {'service': 'telnet', 'port_id': 4, 'level': 'full', 'alarm': 'alert',
             'sentence': 'Telnet Port 4: schützt, 1 Sperre'},
            {'service': 'mcast', 'port_id': 3, 'level': 'half', 'alarm': 'calm',
             'sentence': 'MCast: meldet nur'},
            {'service': 'web_bbs', 'port_id': None, 'proto': 'tcp', 'level': 'full', 'alarm': 'calm',
             'sentence': 'Web BBS: schützt'},
        ],
        'local': {'stations': 3, 'open': 1},
        'digi': {'active': 1, 'routes': [(0, 0, 'TEST02', 'MD2XYZ')], 'cfg_mode': 'L3'},
        'rx_echo': {'on': True, 'rules': [(0, 1, ()), (1, 0, ('MD2XYZ',))]},
        'telnet': [{'call': 'MD4DEF', 'since': 300, 'rx': 800, 'tx': 4000}],
        'mcast': {'active': True, 'members': 11, 'members_active': 7, 'channels': {0: 6, 1: 3, 2: 2},
                  'rx_pkts': 10 * step, 'tx_pkts': 30 * step},
        'aprs': {'igate': 'up', 'rf_to_is': True, 'is_to_rf': False, 'beacon': 'ok', 'digi': False,
                 'rx_per_min': 3, 'tx_per_min': 1},
        'bbs': {'active': 1, 'queued': 4, 'held': 0, 'last_error': None,
                'rx_bytes': int(900 * step * wave), 'tx_bytes': 2400 * step},     # SY6: forward throughput
        # documentation address only (RFC 5737); the schema shows it in the detail panel, never in the box
        'web': {'areas': {'bbs': {'running': True, 'address': ['192.0.2.10', 8080], 'sessions': 2,
                                  'problem': '', 'tls': True, 'loopback': False, 'proxy': False},
                          'sys': {'running': False, 'address': None, 'sessions': 0, 'problem': 'off',
                                  'tls': False, 'loopback': False, 'proxy': False}},
                'sys_available': False},
        'converse': {'state': 'up', 'up': 2, 'active': 2, 'links': 3, 'locked': 0, 'reason': '', 'since': None,
                     'enabled': True, 'hostname': 'TEST01', 'ssid': 0, 'trace': False, 'participants': 5,
                     'users': 3, 'remote': 4, 'channels': 2, 'web': 1,                          # PRIO 47/48
                     'partners': [{'name': 'md2xyz', 'call': 'MD2XYZ-3', 'state': 'up', 'locked': False,
                                   'reason': '', 'remote': 3},
                                  {'name': 'test02', 'call': 'TEST02-1', 'state': 'up', 'locked': False,
                                   'reason': '', 'remote': 1},
                                  {'name': 'test03', 'call': 'TEST03-1', 'state': 'off', 'locked': False,
                                   'reason': '', 'remote': 0}]},
    }
