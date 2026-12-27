"""
PRIO 76 U3b: one PRP datagram hub per PoPT core, created on first use (no change to the core start).

Settings (prp_cfg, local only - SET_CONFIG of the remote admin refuses every 'ui_*' key, like admin_run_cmd*):
    ui_enabled  False from the factory; off: nothing is taken, nothing is sent
    ui_mode     passive / normal / aggressive (burst planner defaults)
    ui_quiet_s, ui_burst, ui_per_min   optional, within the hard limits of prp/prp_ui/burst.py
Pair keys: data/prp_ui_keys.json (prp/prp_ui/ui_sig.py), entered locally only.

Port side: AX25Port._rx_UI_handler hands every UI frame to ui_rx(); it returns at once unless the frame is
a PRP datagram and the hub is on.

Objects (spec appendix C): 'ui_obj_enabled' (off from the factory) and the other ui_obj_* keys (obj_cfg.py);
piece store data/prp_ui_obj/; complete files go to the hand-over function of DEV-FileTransfer when it is there
(ax25/ax25_ft/ft_handover.py handover()), else they stay in the piece store.
"""
import logging
import os
import threading
import weakref

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui.answer_keep import AnswerKeep, FILE_NAME as ANSWERS_FILE
from prp.prp_ui.hub import PRPDatagramHub, BAUD_DEFAULT, DUP_TTL_S
from prp.prp_ui.obj_cfg import obj_cfg
from prp.prp_ui.obj_store import ObjStore, DIR_NAME
from prp.prp_ui.ui_sig import UISigStore, FILE_NAME
# R43 switches (gap audit A8-A11) in ui_const: the settings page reads them there (R61)
from prp.prp_ui.ui_const import UI_AVAILABLE, UI_OBJ_AVAILABLE

_HUBS = weakref.WeakKeyDictionary()     # core -> hub
_LOCK = threading.RLock()                # get_hub -> _make_hub -> get_store take it again
_STORE = None                           # the one key store: hub and settings share it (counters in memory!)


def _prp_cfg() -> dict:
    from cfg.popt_config import POPT_CFG
    cfg = POPT_CFG.prp_cfg
    return cfg if isinstance(cfg, dict) else {}


def ui_enabled() -> bool:
    return UI_AVAILABLE and _prp_cfg().get('ui_enabled', False) is True


def ui_obj_enabled() -> bool:
    return UI_OBJ_AVAILABLE is True and _prp_cfg().get('ui_obj_enabled', False) is True


def _obj_prp_cfg() -> dict:
    """ the settings as the hub's object side sees them: objects off while UI_OBJ_AVAILABLE is False (A8-A10),
    also with an old 'ui_obj_enabled' = True in the file (send_object, receiving and broadcasts check it) """
    cfg = dict(_prp_cfg())
    if UI_OBJ_AVAILABLE is not True:
        cfg['ui_obj_enabled'] = False
        cfg['ui_obj_bc_auto'] = False
    return cfg


def _file_handover():
    """ DEV-FileTransfer's hand-over (C.10), or None while it is not built """
    try:
        from ax25.ax25_ft.ft_handover import handover
    except ImportError:
        return None
    return handover


def burst_cfg() -> dict:
    cfg = _prp_cfg()
    out = {}
    for key in ('mode', 'quiet_s', 'burst', 'per_min'):
        if 'ui_' + key in cfg:
            out[key] = cfg['ui_' + key]
    return out


def get_store() -> UISigStore:
    """ the key store of data/prp_ui_keys.json. One object only: two objects on the same file would write
    each other's stale counters back (a counter going back allows a replay). """
    global _STORE
    with _LOCK:
        if _STORE is None:
            _STORE = UISigStore(os.path.join(CFG_data_path, FILE_NAME))
        return _STORE


def _port(core, port_id):
    return core.port_manager.ax25_ports.get(port_id)


def _make_hub(core) -> PRPDatagramHub:
    def send_ui(port_id, own, peer, vias, info):
        port = _port(core, port_id)
        if port is None:
            raise LookupError(f'port {port_id}')
        if not port.send_UI_frame(own_call=own, add_str=' '.join((peer,) + tuple(vias)), text=info, pid=0xF0):
            raise OSError('UI frame refused by the port')

    def can_answer(port_id):
        """ L2 (R72 load bug hunt): a port that never sees its channel (TNC2-EMU, mesh) can never send a UI
        answer (B.6): a request heard there is not run """
        port = _port(core, port_id)
        if port is None:
            return False
        from ax25.ax25_ports.ax25Port import NEVER_QUIET_PORT_TYPES
        return getattr(port, 'port_typ', None) not in NEVER_QUIET_PORT_TYPES

    def quiet_for(port_id):
        port = _port(core, port_id)
        return 0.0 if port is None else port.quiet_for()

    def baud(port_id):
        port = _port(core, port_id)
        try:
            return int(port._port_cfg.get('parm_baud', BAUD_DEFAULT)) if port is not None else BAUD_DEFAULT
        except (TypeError, ValueError, AttributeError):
            return BAUD_DEFAULT

    def port_call(port_id):
        from cfg.popt_config import POPT_CFG
        calls = POPT_CFG.get_stationCalls_fm_port(port_id)
        return calls[0] if calls else ''

    def own_calls():
        from ax25.ax25_ports.telnet.own_calls import own_station_calls
        return own_station_calls()

    budget = lambda: obj_cfg(_prp_cfg())['ui_obj_store_max']     # noqa: E731
    hub = PRPDatagramHub(get_store(), send_ui, quiet_for, enabled=ui_enabled, cfg=burst_cfg, baud=baud,
                         own_calls=own_calls, obj_cfg=_obj_prp_cfg,
                         obj_store=ObjStore(os.path.join(CFG_data_path, DIR_NAME), budget=budget),
                         handover=_file_handover(), port_call=port_call, can_answer=can_answer,
                         answer_keep=AnswerKeep(os.path.join(CFG_data_path, ANSWERS_FILE), DUP_TTL_S))
    _register_services(hub, core)
    return hub


def _register_services(hub, core):
    """ the services of this station (PRIO 106: remote GPIO, service 1, switch prp_cfg 'ui_gpio_enabled') """
    try:
        from prp.prp_gpio.wiring import register
    except ImportError as ex:
        logger.warning(f"PRP-UI: GPIO service not available ({ex})")
        return
    register(hub, core)


def get_hub(core, create=True):
    """ the hub of this core (started), or None (no core / create=False and none yet / not weak-referenceable) """
    if core is None:
        return None
    with _LOCK:
        try:
            hub = _HUBS.get(core)
        except TypeError:
            return None
        if hub is None and create:
            hub = _make_hub(core)
            try:
                _HUBS[core] = hub
            except TypeError:
                return None
            hub.start()
            _notice_keys_unreadable(core)
        return hub


def _notice_keys_unreadable(core):
    """ gap audit L7: an unreadable key file switches signed UI datagrams off (ui_sig). Tell the sysop on the
    monitor once per hub (the log line alone reached nobody); the PRP-UI settings show it too. Never raises. """
    try:
        if get_store().usable:
            return
        api = getattr(core, 'api', None)
        if api is None or not hasattr(api, 'sysmsg_to_gui'):
            return
        from cfg.popt_config import POPT_CFG
        from fnc.str_fnc import get_strTab
        api.sysmsg_to_gui(get_strTab('prp_ui_keys_unreadable', POPT_CFG.get_guiCFG_language()).format(FILE_NAME))
    except Exception as ex:     # a notice must never stop the hub; logged throttled
        log_throttled(logger, logging.WARNING, ('prp_ui_keys_notice', type(ex).__name__),
                      f"PRP-UI: notice of the unreadable key file failed ({type(ex).__name__})")


def stop_hub(core):
    with _LOCK:
        try:
            hub = _HUBS.pop(core, None)
        except TypeError:
            hub = None
    if hub is not None:
        hub.stop()


def ui_rx(core, port_id, conf: dict) -> bool:
    """ port thread, every UI frame: True when the hub took it. Off: no hub is even created. """
    try:
        if not ui_enabled() and not ui_obj_enabled():
            return False
        hub = get_hub(core)
        return bool(hub is not None and hub.rx(port_id, conf))
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_ui_port_rx', type(ex).__name__),
                      f"PRP-UI: port {port_id}: receive error ({type(ex).__name__}), frame not taken")
        return False
