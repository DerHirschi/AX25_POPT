"""
Fixed test data of the test core (PRIO 176), before PoPTCore starts: one node station, an AXIP port on loopback,
two converse partners; after the start some MH entries. Calls MD<n>xxx, addresses loopback / RFC 5737.
"""
import os
import socket
from datetime import datetime

STATION = 'MD5ABC'
MH_CALLS = ('MD2AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD')
CONVERSE_LINKS = [
    {'name': 'md2nod', 'call': 'MD2NOD-3', 'mode': 'l2', 'port_id': 0, 'via': [], 'enabled': True},
    {'name': 'md3tcp', 'call': '', 'mode': 'tcp', 'addr': '192.0.2.7', 'tcp_port': 10095, 'fallback': '',
     'to_radio': False, 'enabled': False},
]


def free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


GPIO_PIN = 17      # KOORDINATION>CORE-257 / SECURITY>CORE-187: one pin of this computer, remote switching allowed


def seed_gpio():
    """ GC_SEED_GPIO (tests/test_gui_compare_gpio_save_core257_p176.py only): gpio_cfg with pin_17 """
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_gpio_pin_cfg
    pin = int(os.environ.get('GC_GPIO_PIN') or GPIO_PIN)    # TESTWACHE-204: the live GPIO case's pin
    name, conf = getNew_gpio_pin_cfg(pin)
    if os.environ.get('GC_GPIO_IN') == '1':         # TESTWACHE-204 without release: the pin as an input, nothing driven
        conf.update(pin_dir_in=True, value=None)
    if os.environ.get('GC_SEED_GPIO') == 'setup':     # CORE-258 B: as the pin setup makes it (no release fields)
        POPT_CFG.set_gpio_cfg({name: conf})
        return
    # as the local GPIO page stores an entry (every release field; an entry without them: see CORE-257 note)
    conf.update(remote_read=True, remote_set=True, mqtt_read=False, mqtt_switch=False, remote_max_s=60,
                remote_pulse_ms=5000, mqtt_max_s=0, remote_name='', mqtt_name='')
    POPT_CFG.set_gpio_cfg({name: conf})


# R83 (user bug): the connect dialog's lists - the station's (process A) and other ones in the config of the remote
# GUI's own computer (process B, remote.py): "New connection" in the remote GUI must show the station's
STATION_FAVS = ('MD2FAV', 'MD3FAV')
REMOTE_OWN_FAVS = ('MD7OWN', 'MD8OWN', 'MD9OWN')


def seed_conn_lists(cfg, calls):
    """ favourites and the same targets as history (port 0, the station call) """
    ents = [{'own_call': STATION, 'ssid': 0, 'dest_call': c, 'address_str': c, 'port_id': 0} for c in calls]
    hist = {e['address_str']: dict(e, last=1767000000.0 + n) for n, e in enumerate(ents)}
    cfg.set_guiPARM_main({'gui_parm_connect_favs': ents, 'gui_parm_connect_history': hist})


def seed_cfg():
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_port_cfg, getNew_station_cfg
    from cfg.constant import CLI_TYP_NODE
    from cfg.converse_cfg import getNew_converse_cfg
    st = getNew_station_cfg()
    st.update(stat_parm_Call=STATION, stat_parm_cli=CLI_TYP_NODE)
    assert POPT_CFG.set_stat_CFG_fm_conf(st)
    pc = getNew_port_cfg()
    pc.update(parm_PortNr=0, parm_PortName='GCLOOP', parm_PortTyp='AXIP',
              parm_PortParm=('127.0.0.1', int(os.environ.get('GC_AXIP_UDP') or 0) or free_udp_port()),
              parm_StationCalls=[STATION], parm_TXD=50)
    assert POPT_CFG.set_port_CFG_fm_id(0, pc)
    if os.environ.get('POPT_FUNK_GC_PORT') == 'kisstcp':
        # KOORDINATION 31.12. (GCV-13): a KISSTCP port 1 at 127.0.0.1:10097 (no peer needed), baud 9600 and KISS
        # timing off the type defaults - does an unchanged OK change fields that matter on a radio port
        from cfg.default_config import port_type_defaults
        kp = getNew_port_cfg()
        kp.update(port_type_defaults('KISSTCP'))
        kp.update(parm_PortNr=1, parm_PortName='GCKT', parm_PortTyp='KISSTCP', parm_PortParm=('127.0.0.1', 10097),
                  parm_StationCalls=[STATION], parm_baud=9600, parm_TXD=250, parm_kiss_TXD=35, parm_kiss_Pers=127,
                  parm_kiss_Slot=20, parm_kiss_Tail=12)
        assert POPT_CFG.set_port_CFG_fm_id(1, kp)
    conv = getNew_converse_cfg()
    conv.update(hostname='gctest', host_links=CONVERSE_LINKS, admins=['MD2AAA'])
    POPT_CFG.set_converse_cfg(conv)
    seed_conn_lists(POPT_CFG, STATION_FAVS)
    from UserDB.UserDBmain import USER_DB
    for i, call in enumerate(MH_CALLS[:3]):           # a few user DB entries (not a whole list)
        assert USER_DB.set_AXIP(call, ('127.0.0.1', 10093 + i), new_user=True)
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()


def _ui(dest: str, src: str, text: str) -> bytes:
    from test_ax25_eax_passive import addr
    return addr(dest, c=True) + addr(src, last=True) + b'\x03\xf0' + text.encode()


def seed_mh(core):
    from test_ax25_eax_passive import decode
    mh = core.get_mh()
    for i, call in enumerate(MH_CALLS):
        conf = decode(_ui('CQ', call, f'test {i}'))
        conf['rx_time'] = datetime.now()
        mh.mh_input(conf, 0, tx=False)


def seed_netrep():
    """ BBS>TESTWACHE-28: one POPT-STATUS report (monthly + weekly) with an address and a host name, so netrep.get
    shows a real answer: over the network via / bbs come as '***' (SECURITY>BBS-105), call and ports stay. Fixed
    clock 2027-01-01 (a gen more than 2 days ahead is refused). The patch stays for the whole run. """
    from unittest import mock
    from core.netrep.store import NetRepStore
    folder = os.path.abspath(os.path.join('data', 'gc_netrep'))
    os.makedirs(folder, exist_ok=True)
    store = NetRepStore(folder, clock=lambda: 1798761600.0)
    store.put('MD2RPT', 'status_m', '2026-12', '2027-01-01T03:00Z',
              {'call': 'MD2RPT', 'ports': '2', 'via': '203.0.113.7', 'bbs': 'box.example.net'}, via='MD3VIA')
    store.put('MD2RPT', 'status_w', '2026-W52', '2027-01-01T03:00Z', {'call': 'MD2RPT'}, via='MD3VIA')
    mock.patch('core.netrep.store.get_store', return_value=store).start()
    return store


def seed_security(core, after) -> None:
    """ SECURITY>TESTWACHE-1 point 2 / KOORDINATION>TESTWACHE-140: one IP ban and one telnet whitelist entry
    (RFC 5737) in the station's security, as soon as it runs (after: the Tk after of the main window) """
    def go(n=0):
        sec = core.get_security()
        if sec is None or getattr(sec, 'admin', None) is None:
            if n < 50:
                after(200, lambda: go(n + 1))
            return
        sec.ban('203.0.113.7', 3600, reason='gc flood from 203.0.113.7', who='GUI')
        sec.admin.set_whitelist('telnet', True, ['192.0.2.44'], save=False, who='gc-seed')
    go()


def seed_ports_off(cfg):
    """ TESTWACHE-202 / GCV-22 probe (env GC_PORTS_OFF='0' or '0,1'): this computer's GUI config stores 'monitor
        off' for these ports (gui_main_parm gui_cfg_mon_ports_off) - the remote GUI keeps it in its own config """
    raw = os.environ.get('GC_PORTS_OFF', '')
    ports = [int(p) for p in raw.split(',') if p.strip().isdigit()]
    if not ports:
        return
    parm = dict(cfg.load_guiPARM_main())
    parm['gui_cfg_mon_ports_off'] = ports
    cfg.save_guiPARM_main(parm)


# TESTWACHE-204 (1-Wire, GCV-24/25 check): a fake w1 bus of the station (env GC_ONEWIRE_FAKE=1) - one good sensor,
# the 85 degC power-on value, one listed but gone, one whose read fails with EIO as a CRC fault of a DS18B20 makes
# it; the patches stay for the whole run (test station only)
W1_GOOD, W1_HOT, W1_GONE, W1_CRC = '28-0000000000a1', '28-0000000000b2', '28-0000000000c3', '28-0000000000d4'


def seed_onewire_fake():
    from unittest import mock
    from fnc import one_wire_fnc as ow
    base = os.path.abspath(os.path.join('gc_w1', 'w1_bus_master1'))
    os.makedirs(base, exist_ok=True)
    devices = {W1_GOOD: '21500\n', W1_HOT: '85000\n', W1_GONE: None, W1_CRC: '0\n'}
    with open(os.path.join(base, 'w1_master_slaves'), 'w') as fh:
        fh.write(''.join(f'{d}\n' for d in devices))
    with open(os.path.join(base, 'w1_master_max_slave_count'), 'w') as fh:
        fh.write('10\n')
    for dev, text in devices.items():
        if text is not None:
            os.makedirs(os.path.join(base, dev), exist_ok=True)
            with open(os.path.join(base, dev, 'temperature'), 'w') as fh:
                fh.write(text)
    real_get = ow.get_str_fm_file

    def get(name):
        if W1_CRC in str(name) and str(name).endswith('temperature'):
            raise OSError(5, 'Input/output error')
        return real_get(name)
    for p in (mock.patch.object(ow, 'ONE_WIRE_PATH', base), mock.patch.object(ow, 'get_str_fm_file', get),
              mock.patch.object(ow, 'is_linux', return_value=True)):
        p.start()
    return base


W1_LOOP_S = 5            # TESTWACHE R83 (onewire_view): the sensor manager's floor (automation.sensors.OneWireSource)
W1_BUS = '/sys/bus/w1/devices'


def w1_real_devices() -> list:
    """ the sensors of this computer's real 1-Wire bus, read only from /sys/bus/w1 (KOORDINATION 31.12.) """
    import re
    try:      # the id form of fnc.one_wire_fnc._DEVICE_ID (no product import: the test module asks at import)
        return sorted(d for d in os.listdir(W1_BUS) if re.match(r'^[0-9a-fA-F]{2}-[0-9a-fA-F]{1,16}\Z', d))
    except OSError:
        return []


def seed_onewire_cfg(devices) -> dict:
    """ TESTWACHE R83 (GCV-29, onewire_view): the test station's 1wire_cfg with these sensors ($1wire-1 ..) and the
        read interval at the sensor manager's floor - set_1wire_loop_timer keeps 30 s at least, the page's own
        choices too; the test config only (its own work folder) """
    from cfg.default_config import getNew_1wire_device_cfg
    from cfg.popt_config import POPT_CFG
    sensors = {}
    for n, dev in enumerate(devices, 1):
        conf = getNew_1wire_device_cfg(dev)
        conf['StringVar'] = f'$1wire-{n}'
        sensors[f'$1wire-{n}'] = conf
    POPT_CFG.set_1wire_sensor_cfg(sensors)
    POPT_CFG.set_1wire_loop_timer(30)
    POPT_CFG._config['1wire_cfg']['loop_timer'] = W1_LOOP_S
    return sensors


def w1_fake_write(dev: str, milli) -> str:
    """ the fake bus (seed_onewire_fake, station's work folder): dev's temperature file with milli, None = the
        sensor gone (its folder removed, still listed) """
    import shutil
    base = os.path.abspath(os.path.join('gc_w1', 'w1_bus_master1', dev))
    if milli is None:
        shutil.rmtree(base, ignore_errors=True)
        return 'gone'
    os.makedirs(base, exist_ok=True)
    tmp = os.path.join(base, 'temperature.new')
    with open(tmp, 'w') as fh:
        fh.write(f'{int(milli)}\n')
    os.replace(tmp, os.path.join(base, 'temperature'))
    return str(milli)


# TESTWACHE-205 (live with real triggers): the test station's side of the peer station P (gui_compare/peer.py), env
# GC_PEER (kinds, comma: routing, bbs, tracer, prp) with GC_PEER_UDP (P's AXIP port) - A's port 0 then has the fixed
# GC_AXIP_UDP. Loopback only, calls MD5xxx / MD6xxx (test station only).
TRACER_DIGI = 'MD6DIG'
TRACER_HOME = (52.0, 10.0)          # the station's own position
TRACER_DIGI_POS = (48.0, 10.0)      # the digi's (its position beacon): ~445 km, over the alarm range


def seed_peer():
    kinds = {k for k in os.environ.get('GC_PEER', '').split(',') if k}
    if not kinds:
        return
    from cfg.popt_config import POPT_CFG
    from cfg.default_config import getNew_station_cfg, getNew_BBS_FWD_cfg
    from UserDB.UserDBmain import USER_DB
    from gui_compare import peer
    p_udp = int(os.environ['GC_PEER_UDP'])
    for call in (peer.P_NODE, peer.P_BOX):
        assert USER_DB.set_AXIP(call, ('127.0.0.1', p_udp), new_user=True)
    if 'bbs' in kinds:
        st = getNew_station_cfg()
        st.update(stat_parm_Call=peer.A_BOX, stat_parm_cli='BOX', stat_parm_Name='GC box')
        assert POPT_CFG.set_stat_CFG_fm_conf(st)
        pc = dict(POPT_CFG.get_port_CFG_fm_id(0))
        pc['parm_StationCalls'] = [STATION, peer.A_BOX]
        assert POPT_CFG.set_port_CFG_fm_id(0, pc)
        from schedule.popt_sched import getNew_schedule_config
        b = POPT_CFG.get_BBS_cfg()
        f = getNew_BBS_FWD_cfg()
        f.update(port_id=0, regio=peer.REGIO, dest_call=peer.P_BOX, reverseFWD=True, bin_mode=True,
                 fwd_mode='AUTO', axip_add=('127.0.0.1', p_udp), noConnect=False,
                 scheduler_cfg=getNew_schedule_config(intervall=60))
        b.update(user=peer.A_BOX, regio=peer.REGIO, sysop=STATION, enable_fwd=True, bin_mode=True,
                 auto_conn=True, passive_fwd=False, fwd_bbs_cfg={peer.P_BOX: f})
        POPT_CFG.set_BBS_cfg(b)
    if 'routing' in kinds:
        from core.routing.config import normalize_routing_cfg
        r = POPT_CFG.get_routing_cfg()
        r.update(enabled=True, node_call=STATION, alias=peer.A_ALIAS,
                 links=[dict(call=peer.P_NODE, alias=peer.P_ALIAS, typ='N+', port_id=0, digis=[], hidden=False,
                             enabled=True, axip_ip='127.0.0.1', axip_port=p_udp, info='GC live', constatus=False)],
                 local=[])
        params = dict(r.get('params') or {})
        params.update(broadcast=1, infocast=6)
        r['params'] = params
        POPT_CFG.set_routing_cfg(normalize_routing_cfg(r))
    if 'tracer' in kinds:
        from fnc.loc_fnc import coordinates_to_locator
        ais = dict(POPT_CFG.get_CFG_aprs_ais())
        ais.update(ais_lat=TRACER_HOME[0], ais_lon=TRACER_HOME[1], be_tracer_station=STATION, be_tracer_port=0,
                   be_tracer_via=[TRACER_DIGI], be_tracer_wide=1, be_tracer_alarm_active=True,
                   be_tracer_alarm_range=50, be_tracer_active=False)
        try:
            ais['ais_loc'] = coordinates_to_locator(*TRACER_HOME)
        except Exception:           # noqa: BLE001 - the locator is only shown
            pass
        POPT_CFG.set_CFG_aprs_ais(ais)
    USER_DB.save_data()
    POPT_CFG.save_PORT_CFG_to_file()
    POPT_CFG.save_MAIN_CFG_to_file()
