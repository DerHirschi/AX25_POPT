"""
Testwache PRIO 147: pseudo data in live form, blown up by a factor (x1 live form, x10, x20, x50), for the load tests
of the big tables (test_tw_load_*_p147.py). Only made-up calls MD<n>xxx and documentation addresses (RFC 5737).
x1 = the counts of the anonymised live form (coordination, 28.12., counts only, no contents); SHAPE holds the
per-entry form. NET_FACTOR: the inflation the over-the-line tests use (user: 10-20 fold).
"""
import os
import time
from datetime import datetime, timedelta

FACTORS = (1, 10, 20, 50)

BASE = {'mh': 112, 'userdb': 207, 'fwd_queue': 7070, 'fwd_paths': 147, 'fwd_nodes': 96}
NET_FACTOR = 20
# R76 (KOORDINATION>TESTWACHE-98): tests of a finding whose fix is not in yet run only with this set
OPEN = bool(os.environ.get('POPT_TW_P147_OPEN'))
OPEN_WHY = 'fix not in yet - set POPT_TW_P147_OPEN=1 to run it'

SHAPE = {
    'mh_digis': 4,              # digis on the last route: 0 .. mh_digis - 1 (cycled)
    'mh_dests': 5,              # to_calls destinations per station
    'mh_ports': 3,              # live: 3 ports (15 / 75 / 22 entries)
    'qth': 'Musterstadt an der Musterau',
}

T0 = datetime(2026, 12, 1, 8, 0, 0)


def call(i: int, ssid: bool = True) -> str:
    """ a unique made-up call MD<d><A-Z><A-Z><A-Z>[-ssid] for i < 175760 """
    base = f'MD{i % 10}{chr(65 + i // 10 % 26)}{chr(65 + i // 260 % 26)}{chr(65 + i // 6760 % 26)}'
    return f'{base}-{i % 16}' if ssid and i % 16 else base


def addr(i: int):
    """ a documentation address (RFC 5737), port 10093 + n """
    net = ('192.0.2', '198.51.100', '203.0.113')[i % 3]
    return (f'{net}.{i // 3 % 254 + 1}', 10093 + i % 5)


def mh_list(n: int, ports: int = None):
    """ a real MHList (ax25MHList) holding n MyHeard entries in live form over ports ports """
    from ax25.ax25_util.ax25MHList import MHList, MyHeard
    ports = ports or SHAPE['mh_ports']
    mh = MHList.__new__(MHList)
    mh._MH_db, mh._dx_alarm_hist = {}, []
    from collections import deque
    mh._short_MH = deque()
    mh.parm_new_call_alarm, mh.parm_distance_alarm, mh.parm_lastseen_alarm = False, 50, 1
    mh.parm_alarm_ports, mh.parm_alarm_auto_reset_min, mh.parm_distance_direct_only = [], 0, False
    for i in range(n):
        e = MyHeard()
        e.own_call = call(i)
        e.port_id = i % ports
        e.port = f'PORT{e.port_id}-AXIP'
        e.route = [f'MD{j}DIG-{j + 1}' for j in range(i % SHAPE['mh_digis'])]
        e.pac_n, e.rej_n, e.byte_n = i * 13, i % 7, i * 1700
        e.first_seen = T0 - timedelta(days=i % 300)
        e.last_seen = T0 + timedelta(seconds=i)
        e.axip_add, e.axip_fail = addr(i), i % 3
        e.to_calls = {f'MD{k}DST': {','.join(e.route[:k % (len(e.route) + 1)]): T0 + timedelta(seconds=i + k)}
                      for k in range(SHAPE['mh_dests'])}
        e.last_dest = 'MD0DST'
        mh._MH_db.setdefault(e.port_id, {})[e.own_call] = e
    return mh


class UserDBStub:
    """ what mh_ui_port.row reads from the UserDB, filled for every call (the heaviest row) """
    def get_locator(self, c):
        return 'JO40AB'

    def get_distance(self, c):
        return 123.4

    def get_qth(self, c):
        return SHAPE['qth']

    def get_typ(self, c):
        return 'NODE'

    def get_location(self, c):
        return (50.123456, 8.654321)


class AisStub:
    def get_symbol_fm_node_tab(self, c):
        return ('/', 'r')


def attach_mh(core, n: int):
    mh = mh_list(n)
    core.get_mh = lambda: mh
    core.get_userDB = lambda: UserDBStub()
    core.get_aprs_ais = lambda: AisStub()
    return mh


def wire_size(value) -> int:
    """ bytes of the answer as the GUI listener sends it ({'ok': True, 'value': ...}) """
    from core.ui_port import wire
    return len(wire.dumps({'ok': True, 'value': value}).encode('utf-8'))


def timed(fnc):
    t = time.perf_counter()
    value = fnc()
    return value, time.perf_counter() - t


def userdb(n: int):
    """ a real UserDB (UserDBmain) with n entries in live form (call a temp data dir first: TmpDataDirMixin) """
    from UserDB.UserDBmain import UserDB
    db = UserDB()
    typs = ('SYSOP', 'NODE', 'BBS', 'USER', 'DIGI')
    for i in range(n):
        ent = db.get_entry(call(i, ssid=False), add_new=True)
        ent.Name, ent.TYP = f'Name{i % 97}', typs[i % len(typs)]
        ent.LOC, ent.QTH, ent.Land = 'JO40AB', SHAPE['qth'], 'Deutschland'
        ent.Lat, ent.Lon, ent.Distance = 50.0 + (i % 1000) / 1000.0, 8.0 + (i % 777) / 1000.0, 10.0 + i % 900
        ent.Sysop_Call = call(i + 1, ssid=False) if i % 3 else ''
        ent.PRmail = f'{ent.call_str}@MD{i % 10}BBS' if ent.TYP == 'SYSOP' else ''
        ent.last_conn = T0 - timedelta(minutes=i)
    return db


def fwd_queue_rows(n: int) -> list:
    """ rows of BBS.get_active_fwd_q_tab as bbs.fwd_queue_load stores them (text): FWDID, BID, from_call, from_bbs,
        to_call, to_bbs, fwd_bbs, typ, subject, size, flag, tx_time """
    rows = []
    for i in range(n):
        rows.append([str(100000 + i), f'{i:06d}MD{i % 10}BBS'[:12], call(i, ssid=False),
                     f'MD{i % 10}BBS.#XX.DEU.EU', 'ALL' if i % 3 else call(i + 7, ssid=False),
                     f'MD{(i + 3) % 10}BBS.#YY.DEU.EU' if i % 3 == 0 else 'WW', f'MD{(i + 5) % 10}BBS',
                     'B' if i % 3 else 'P', f'Rundspruch Nummer {i} zum Thema Packet-Radio und mehr', str(1500 + i % 9000),
                     'F' if i % 4 else 'S=', (T0 + timedelta(seconds=i)).strftime('%Y-%m-%d %H:%M:%S')])
    return rows


class BbsStub:
    """ the getters the bbs.* facade reads (bbs_ui_port, bbs_ui_port_paths), filled in live form """
    def __init__(self, queue_n: int, nodes: int, paths: int, path_len: int = 100):
        self.nodes = [f'MD{i % 10}B{chr(65 + i // 10 % 26)}{chr(65 + i // 260 % 26)}' for i in range(nodes)]
        self.q = {c: {'bbs_fwd_q': {}, 'bbs_fwd_next_q': [], 'bbs_fwd_statistic': {'pn_out': 3, 'bl_out': 99}}
                  for c in self.nodes}
        for i in range(queue_n):
            c = self.nodes[i % nodes]
            self.q[c]['bbs_fwd_q'][i] = {'bid': f'{i:06d}MD{i % 10}BBS'[:12], 'typ': 'B' if i % 3 else 'P',
                                         'msg_size': 1500 + i % 9000, 'bytes_to_send': 1500 + i % 9000,
                                         'flag': 'F' if i % 4 else 'S='}
            if len(self.q[c]['bbs_fwd_next_q']) < 5:
                self.q[c]['bbs_fwd_next_q'].append(self.q[c]['bbs_fwd_q'][i]['bid'])
        self.paths_n, self.path_len = paths, path_len

    def get_active_fwd_q_tab(self, active_only=None):
        """ the forward queue table (bbs.fwd_queue_load reads it in the worker) """
        rows = getattr(self, 'queue_rows', None)
        if rows is None:
            rows = self.queue_rows = fwd_queue_rows(sum(len(v['bbs_fwd_q']) for v in self.q.values()))
        return rows if not active_only else [r for r in rows if r[10] in ('F', 'S=')]

    def sevenplus_inbox(self):
        return None

    def get_status_snapshot(self):
        return {'bbs_call': 'MD1OWN', 'fwd_on': True, 'partners': [], 'events': []}

    def get_fwdPort_vars(self):
        return {p: {'block_timer': 0, 'block_byte_c': 0, 'block_fwd_tasks': []} for p in range(8)}

    def get_bbsQ_vars(self):
        return self.q

    def get_fwdCfg(self, c):
        return {'port_id': 1, 'noConnect': False}

    def get_fwd_partner_calls(self):
        return list(self.nodes)

    def fwd_partner_info(self):
        return {c: {'bps': 120.5, 'measured': 3, 'runs': 10, 'aborts': 1, 'fail_since': None, 'last_good': 1.7e9,
                    'balance_pn': False, 'bl_group': 'GRP'} for c in self.nodes}

    def get_pms_cfg(self):
        return {'user': 'MD1OWN'}

    def get_db(self):
        return self

    def bbs_get_fwdPaths(self):
        out = []
        for i in range(self.paths_n):
            path = ' '.join(self.nodes[(i + k) % len(self.nodes)] for k in range(20))[:self.path_len]
            out.append((self.nodes[i % len(self.nodes)], f'MD{i % 10}BBS.#XX.DEU.EU', path, i % 12 + 1, 'MD1OWN',
                        self.nodes[(i + 1) % len(self.nodes)], 'PN', '5', 'x', 'y', T0 + timedelta(minutes=i)))
        return out

    def fwd_node_get(self):
        return [(c, f'{c}.#XX.DEU.EU', 'EU', 'DEU', '#XX', '3', '1', 'z', 'w', T0) for c in self.nodes]


BASE.update({'aprs_nodes': 360, 'aprs_igates': 26, 'aprs_objects': 100, 'aprs_msgs': 2, 'aprs_wx': 3486,
             'mon_frames': 2000})   # objects, monitor: no live count yet


def aprs_packet(i: int) -> dict:
    """ a parsed APRS position report as the station keeps it (aprslib form + port, time, locator, distance) """
    src = call(i)
    path = ['WIDE1-1', 'WIDE2-1', 'qAR', f'MD{i % 10}IGT']
    comment = f'PoPT-Teststation {i} 145.525 MHz, Rufbereitschaft QRV via Digi MD{i % 10}DIG'
    return {'raw': f'{src}>APRS,{",".join(path)}:!5007.{i % 100:02d}N/00838.{i % 60:02d}E>{comment}',
            'from': src, 'to': 'APRS', 'path': path, 'via': path[-1], 'messagecapable': bool(i % 2),
            'format': 'uncompressed', 'posambiguity': 0, 'symbol': '>', 'symbol_table': '/',
            'latitude': 50.1 + (i % 100) / 1000.0, 'longitude': 8.6 + (i % 60) / 1000.0, 'course': i % 360,
            'speed': 30.0, 'altitude': 120.0, 'comment': comment, 'port_id': i % 4,
            'rx_time': T0 + timedelta(seconds=i), 'locator': 'JO40AB', 'distance': 12.3 + i % 300}


class AisStub:
    """ the APRS station (aprs_station.APRS_ais) as aprs.* reads it """
    def __init__(self, nodes=0, objects=0, msgs=0, buffer=0):
        from collections import deque
        from cfg.constant import APRS_MAX_BUFFER
        self.ais_rx_buff = deque((aprs_packet(i) for i in range(buffer)), maxlen=APRS_MAX_BUFFER)
        self._nodes = {call(i): aprs_packet(i) for i in range(nodes)}
        self._objs = {f'OBJ{i:05d}': dict(aprs_packet(i), object_name=f'OBJ{i:05d}') for i in range(objects)}
        self._msgs = {'message': [dict(aprs_packet(i), message_text=f'Nachricht {i} ' + 'x' * 40, msgNo=str(i))
                                  for i in range(msgs)],
                      'bulletin': [dict(aprs_packet(i), message_text=f'Bulletin {i} ' + 'y' * 50)
                                   for i in range(msgs // 3)]}
        self._traces = {call(i): [dict(aprs_packet(i), call=call(i))] for i in range(nodes)}

    def get_symbol_fm_node_tab(self, c):
        return ('/', 'r')

    # aprs.state (snapshot of the main window): tracer off
    def tracer_tracer_get_active(self):
        return False

    def tracer_auto_tracer_get_active(self):
        return False

    def tracer_auto_tracer_get_active_timer(self):
        return 0

    def tracer_auto_tracer_get_duration(self):
        return 0

    def get_be_tracer_alarm_hist(self):
        return []

    def get_node_tab(self):
        return self._nodes

    def get_obj_tab(self):
        return self._objs

    def get_aprs_msg_pool(self):
        return self._msgs

    def tracer_traces_get(self):
        return self._traces


def mon_conf(i: int) -> dict:
    """ one monitored frame as the port gives it to core.update_monitor: half full I frames (paclen 256), half
        short UI/RR frames, some over AXIP """
    size = 256 if i % 2 else 20 + i % 60
    raw = bytes((i + k) % 256 for k in range(16 + size))
    return {'port': i % 4, 'tx': bool(i % 5 == 0), 'ax25_raw': raw, 'rx_time': T0 + timedelta(seconds=i),
            'modulo': 8, 'axip_add': addr(i) if i % 3 == 0 else ('', 0), 'prp_mon': None}


BASE.update({'conv_local': 25, 'conv_remote': 25, 'conv_channels': 20, 'conv_links': 5})


class ConvStub:
    """ a running converse as converse.win_state reads it: engine.snapshot in the form of converse/engine.py """
    def __init__(self, local, remote, channels, links):
        users = [{'name': call(i, ssid=False).lower(), 'call': call(i), 'nick': f'Nick{i}', 'host': 'md1own',
                  'channel': i % channels, 'channels': sorted({i % channels, 0}), 'ops': [], 'since': 1.7e9,
                  'idle': 12.0, 'away': False, 'encoding': 'CP437', 'sysop': i == 0, 'rx': i, 'tx': i,
                  'dropped': 0} for i in range(local)]
        remote_users = [{'name': call(10000 + i, ssid=False).lower(), 'host': f'md{i % 10}cnv', 'nick': f'R{i}',
                         'channels': [i % channels], 'ops': [], 'away': False, 'operator': False,
                         'via': f'link{i % links}'} for i in range(remote)]
        chans = [{'number': c, 'flags': '', 'topic': f'Thema des Kanals {c}: Packet-Radio Runde', 'topic_set': True,
                  'topic_by': 'md1own', 'topic_time': 1.7e9, 'members': local // channels} for c in range(channels)]
        snap = {'hostname': 'md1own', 'uptime': 3600.0, 'closed': False, 'stats': {'lines': 1000},
                'users': users, 'channels': chans, 'remote_users': remote_users,
                'links': [{'id': f'link{k}', 'peer': f'link{k}', 'host': f'md{k % 10}cnv', 'state': 'up', 'rev': 'pp',
                           'features': '', 'outgoing': bool(k % 2), 'since': 1.7e9, 'age': 60.0, 'rxtime': 1.7e9,
                           'txtime': 1.7e9, 'lines_rx': k, 'lines_tx': k, 'bytes_rx': 100 * k, 'bytes_tx': 100 * k,
                           'dropped': 0, 'net': '', 'on_air': True, 'users': remote // max(links, 1),
                           'pong_time': 0.1} for k in range(links)],  # converse/hostcmds.link_items
                'dests': [{'name': f'md{d % 10}cnv{d}', 'rtt': d % 30, 'rev': 'pp', 'via': f'link{d % links}'}
                          for d in range(remote // 2 + 1)]}
        self.engine = type('E', (), {'snapshot': lambda _s: snap, '_clock': lambda _s: 1.7e9})()
        self._rows = [{'name': f'link{k}', 'call': f'MD{k % 10}CNV', 'mode': 'tcp', 'port_id': 0, 'via': [],
                       'enabled': True, 'state': 'up', 'locked': False, 'tries': 0, 'next_try': None, 'loops': 0,
                       'reason': '', 'since': 1.7e9, 'no_l4': False, 'host': f'cnv{k}.example', 'addr': '',
                       'tcp_port': 3600, 'fallback': '', 'to_radio': False, 'way': 'tcp', 'ups_24h': 1,
                       'pong_time': 0.1} for k in range(links)]     # cli/LocalConverse.link_rows

    def link_rows(self):
        return self._rows

    def host_status(self):
        return {}

    def conditions(self):
        return []

    def link_history(self, name):
        return [{'time': 1.7e9 + n, 'event': 'up', 'reason': ''} for n in range(50)]   # LocalConverse.link_history

    def guard_state(self):
        return {}

    def roles(self):
        return {'admins': [], 'chanops': []}



# statistics (coordination 28.12., live counts): PortStatistic 51283 minute rows (3 ports), ConnHistory 120609
BASE.update({'stat_ports': 3, 'portstat_rows': 51283, 'conn_hist': 120609, 'conn_targets': 99})


def portstat_rows(port_id: int, start: datetime, minutes: int) -> list:
    """ PortStatistic rows (SELECT * layout of core/statistics/port_provider.COL), one a minute, live-like values """
    from core.statistics import port_provider as pp
    ncol = max(pp.COL.values()) + 1
    out = []
    for m in range(minutes):
        row = [0] * ncol
        row[0] = m
        row[pp.COL['time']] = (start + timedelta(minutes=m)).strftime('%Y-%m-%d %H:%M:%S')
        row[pp.COL['port_id']] = port_id
        busy = (m + port_id) % 7 == 0
        row[pp.COL['N_pack']] = 12 if busy else 0
        row[pp.COL['DATA_W_HEADER']] = 1900 if busy else 0
        row[pp.COL['DATA']] = 1500 if busy else 0
        row[pp.COL['n_I']] = row[pp.COL['I']] = 6 if busy else 0
        row[pp.COL['n_RR']] = 4 if busy else 0
        row[pp.COL['n_UI']] = 2 if busy else 0
        out.append(row)
    return out


class PortStatMH:
    """ what PortStatProvider reads of the MH: rows by port and range (the DB read), a statistic with a DB """
    def __init__(self, ports: int, minutes: int, end: datetime):
        start = end - timedelta(minutes=minutes)
        self.rows = {p: portstat_rows(p, start, minutes) for p in range(ports)}
        self.port_statistic = type('PS', (), {'_db': object()})()

    def PortStat_get_data_by_port_range(self, port_id, start, end):
        lo, hi = start.strftime('%Y-%m-%d %H:%M:%S'), end.strftime('%Y-%m-%d %H:%M:%S')
        return [r for r in self.rows.get(port_id, ()) if lo <= r[1] < hi]


def conn_hist_entries(n: int, targets: int, t0=None) -> list:
    """ ConnHistory entries in live form: connect + disconnect pairs, 0-2 digis, over targets stations; from t0
        (default T0) on, two minutes apart """
    t0 = T0 if t0 is None else t0
    from cfg.default_config import getNew_ConnHistory_struc
    out = []
    for i in range(n):
        k = i // 2
        tgt = call(k % targets)
        via = [f'MD{j}DIG' for j in range(k % 3)]
        disco = bool(i % 2)
        out.append(getNew_ConnHistory_struc(
            ch_id=k % 10 + 1, port_id=k % 3, from_call=tgt, own_call='MD1OWN', via=via, locator='JO40AB',
            distance=12, typ='USER', conn_incoming=bool(k % 2), time=t0 + timedelta(minutes=k * 2 + disco),
            disco=disco, inter_connect=False, duration=timedelta(seconds=75) if disco else 0,
            tx_bytes_n=1000, rx_bytes_n=2000, tx_pack_n=10, rx_pack_n=20, image_typ='USER'))
    return out


class HubDirect:
    """ a StatisticsHub with the given providers whose lookup answers at once (run_job): stats.cached gets the
        providers' real result built from the tables, without the hub thread """
    def __init__(self, *providers):
        from core.statistics.hub import StatisticsHub
        self.hub = StatisticsHub(popt_core=None, factories=())
        for prov in providers:
            self.hub.register(prov)
        self._cache_key = self.hub._cache_key
        self._kept = {}

    def lookup(self, kind, provider_id, callback=None, max_age=None, **args):
        """ the result built now - or the one kept by an earlier lookup (as the real hub's cache: the hub thread
            built it, stats.cached only reads it) """
        key = repr(self._cache_key(kind, provider_id, args))
        if key not in self._kept:
            self._kept[key] = self.hub.run_job(kind, provider_id, args)
        return self._kept[key], False
