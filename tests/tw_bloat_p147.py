"""
Testwache PRIO 147: pseudo data in live form, blown up by a factor (x1 live form, x10, x20, x50), for the load tests
of the big tables (test_tw_load_*_p147.py). Only made-up calls MD<n>xxx and addresses 10.0.x.x / 172.16.x.x.
The x1 sizes are the coordination's start values (P147 order); SHAPE holds the per-entry form and can be calibrated
from the anonymised live forms without touching the tests.
"""
import time
from datetime import datetime, timedelta

FACTORS = (1, 10, 20, 50)

BASE = {'mh': 2000, 'userdb': 1500, 'fwd_queue': 7000, 'fwd_paths': 150, 'fwd_nodes': 100}

SHAPE = {
    'mh_digis': 4,              # digis on the last route: 0 .. mh_digis - 1 (cycled)
    'mh_dests': 5,              # to_calls destinations per station
    'qth': 'Musterstadt an der Musterau',
}

T0 = datetime(2026, 12, 1, 8, 0, 0)


def call(i: int, ssid: bool = True) -> str:
    """ a unique made-up call MD<d><A-Z><A-Z><A-Z>[-ssid] for i < 175760 """
    base = f'MD{i % 10}{chr(65 + i // 10 % 26)}{chr(65 + i // 260 % 26)}{chr(65 + i // 6760 % 26)}'
    return f'{base}-{i % 16}' if ssid and i % 16 else base


def addr(i: int):
    return (f'10.0.{i // 250 % 250}.{i % 250 + 1}', 10093 + i % 5)


def mh_list(n: int, ports: int = 8):
    """ a real MHList (ax25MHList) holding n MyHeard entries in live form over ports ports """
    from ax25.ax25_util.ax25MHList import MHList, MyHeard
    mh = MHList.__new__(MHList)
    mh._MH_db, mh._dx_alarm_hist = {}, []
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
