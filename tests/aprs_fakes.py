"""Test doubles for the APRS core (ax25aprs/): ports, port handler, APRS-IS client, frames.

No network, no radio, no PoPT start. POPT_CFG is only patched in memory (``aprs_cfg_patch``).
Callsigns are invented (MD<n>xxx), see ANWEISUNG_GLOBAL 2.9.
"""
import contextlib
from unittest import mock

import core.popt_core  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from cfg.popt_config import POPT_CFG

MYCALL = 'MD9DIG'
OWN_STATIONS = ['MD9DIG', 'MD9OWN']


def ax25_conf(from_call, to_call, path, info, ctl_flag='UI'):
    """Frame config as Port._rx_UI_handler passes it (``AX25Frame.get_frame_conf()``).
    ``path`` uses TNC2 notation: a trailing ``*`` means the H-bit (has-been-repeated) is set."""
    return dict(
        from_call_str=from_call,
        to_call_str=to_call,
        via_calls_str_c_bit=[(p.rstrip('*'), p.endswith('*')) for p in path],
        payload=info.encode() if isinstance(info, str) else info,
        ctl_flag=ctl_flag,
    )


class FakePort:
    """Records every UI frame the APRS core hands to a port (same checks as ax25Port.send_UI_frame)."""

    def __init__(self, port_id=0):
        self.port_id = port_id
        self.sent = []
        self.refused = []

    def send_UI_frame(self, own_call, add_str, text, cmd_poll=(False, False), pid=0xF0, axip_add=None,
                      digi=False):
        entry = dict(own_call=own_call, add_str=add_str, text=text, cmd_poll=cmd_poll, pid=pid, digi=digi)
        if not own_call or not add_str or not text:
            self.refused.append(entry)
            return False
        self.sent.append(entry)
        return True


class FakeUserDB:
    def __init__(self):
        self.typ = {}

    def get_entry(self, call_str='', add_new=True):
        return None

    def set_typ(self, call, typ):
        self.typ[call] = typ

    def get_distance(self, call):
        return 0


class FakeDB:
    def __init__(self):
        self.wx = []

    def aprsWX_insert_data(self, pack):
        self.wx.append(pack)


class FakeAPI:
    def __init__(self, stat_calls=None):
        self.alarms = []
        self._stat_calls = stat_calls or {}

    def set_tracerAlarm(self, state):
        self.alarms.append(('tracer', state))

    def set_aprsMailAlarm_PH(self, state):
        self.alarms.append(('mail', state))

    def get_stat_calls_fm_port(self, port_id=0):
        return list(self._stat_calls.get(port_id, []))


class FakeHandler:
    """Minimal port handler (PoPTCore) for APRSmain."""

    def __init__(self, ports=(0,), gui=None, stat_calls=None):
        self.ports = {p: FakePort(p) for p in ports}
        self.gui = gui
        self.user_db = FakeUserDB()
        self.db = FakeDB()
        self.api = FakeAPI(stat_calls)
        self.init_aprs_calls = 0
        self.beacon_reinit = 0
        # S1: the APRS core publishes UI events; a fake window gets them through the real Tk adapter
        self.ui_events = None
        if gui is not None:
            from core.ui_port.events import UiEvents
            from core.ui_port.tk_adapter import TkAdapter
            self.ui_events = UiEvents()
            self.ui_events.subscribe(TkAdapter(gui), name='test')

    def get_all_ports(self):
        return self.ports

    def get_gui(self):
        return self.gui

    def get_userDB(self):
        return self.user_db

    def get_database(self):
        return self.db

    def init_aprs_ais(self, aprs_obj=None):
        self.init_aprs_calls += 1
        return True

    def reinit_aprs_beacon_task(self):
        self.beacon_reinit += 1


class FakeIS:
    """Stands in for aprslib.IS: collects lines sent to APRS-IS."""

    def __init__(self):
        self.lines = []
        self.closed = 0

    def sendall(self, line):
        self.lines.append(line)

    def close(self):
        self.closed += 1


def ais_cfg(**kw):
    cfg = dict(ais_call=MYCALL, ais_pass='', ais_filter='', ais_loc='', ais_lat=0.0, ais_lon=0.0,
               ais_host=('', 0), ais_active=False,
               be_tracer_interval=5, be_tracer_port=0, be_tracer_station='NOCALL', be_tracer_via=[],
               be_tracer_wide=1, be_tracer_alarm_active=False, be_tracer_alarm_range=50,
               be_auto_tracer_duration=60, be_tracer_traced_packets={}, be_tracer_alarm_hist={},
               be_tracer_active=False, be_auto_tracer_active=False, aprs_node_keep_days=30,
               aprs_msg_pool={'message': [], 'bulletin': []}, aprs_msg_ack_c=0, aprs_beacons={})
    cfg.update(kw)
    return cfg


def igate_cfg(**kw):
    cfg = dict(igate_active=True, igate_rf_to_is=True, igate_is_to_rf=True, igate_max_distance=80,
               igate_local_time=60, igate_ports=[0], igate_dup_time=30)
    cfg.update(kw)
    return cfg


def digi_cfg(**kw):
    cfg = dict(digi_active=True, digi_fillin=True, digi_trace_active=True, digi_trace_all=True,
               digi_dup_time=30, digi_ports=[0])
    cfg.update(kw)
    return cfg


class CfgStore:
    """Mutable in-memory APRS config behind the patched POPT_CFG getters/setters."""

    def __init__(self, ais=None, igate=None, digi=None, node_tab=None, igate_tab=None, stations=None,
                 beacons=None):
        self.ais = ais if ais is not None else ais_cfg()
        self.igate = igate if igate is not None else igate_cfg()
        self.digi = digi if digi is not None else digi_cfg()
        self.node_tab = node_tab if node_tab is not None else {}
        self.igate_tab = igate_tab if igate_tab is not None else {}
        self.stations = list(stations if stations is not None else OWN_STATIONS)
        self.beacons = beacons if beacons is not None else {}
        self._runtime = None

    RUNTIME_SUBKEYS = ('be_tracer_traced_packets', 'be_tracer_alarm_hist', 'aprs_msg_pool', 'aprs_msg_ack_c')

    @property
    def runtime(self):
        """ In-memory APRS runtime store (never written), built on first use from node_tab,
        igate_tab and the runtime sub keys a test put into ais (old layout). """
        if self._runtime is None:
            from cfg.default_config import getNew_aprs_runtime
            from cfg.runtime_store import RuntimeFile
            self._runtime = RuntimeFile('aprs', 'aprs_runtime_test_never_saved.popt', getNew_aprs_runtime)
            # never written: a synchronous save (e.g. the message counter) only takes a snapshot here
            self.runtime_saves = []
            self._runtime.save_now = lambda: self.runtime_saves.append(self._runtime._produce()) or True
            with self._runtime.locked() as data:
                data['aprs_node_tab'] = self.node_tab
                data['aprs_IGate_tab'] = self.igate_tab
                for key in self.RUNTIME_SUBKEYS:
                    if key in self.ais:
                        data[key] = self.ais[key]
        return self._runtime

    def set_ais(self, data):
        self.ais = dict(data)


@contextlib.contextmanager
def aprs_cfg_patch(store=None):
    """Patch the APRS getters/setters of POPT_CFG (in memory only, never saved)."""
    store = store or CfgStore()
    with mock.patch.multiple(
            POPT_CFG,
            get_CFG_aprs_ais=lambda: dict(store.ais),
            set_CFG_aprs_ais=store.set_ais,
            get_CFG_aprs_igate=lambda: dict(store.igate),
            get_CFG_aprs_digi=lambda: dict(store.digi),
            runtime_file=lambda name: store.runtime,
            get_stat_CFG_keys=lambda: list(store.stations),
            get_guiCFG_locator=lambda: '',
            get_APRS_beacon_cfg=lambda: {k: dict(v) for k, v in store.beacons.items()},
    ):
        yield store


def make_aprs_main(handler=None, store=None):
    """APRSmain with fakes; must be called inside ``aprs_cfg_patch``. APRS-IS stays off."""
    from ax25aprs.aprs_station import APRSmain
    handler = handler or FakeHandler()
    return APRSmain(handler), handler
