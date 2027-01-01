import copy
import logging
import threading
import time

from ax25.ax25Error import AX25DeviceFAIL
from ax25.ax25_ports import AX25DeviceTAB
from ax25.ax25_ports.ax25Port import RECONNECT_BACKOFF_S
from ax25.ax25_ports import port_reconfig
from ax25.ax25_ports.port_limits import PORT_LIMITS
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RECONNECTING
# port groups are set from the GUI thread, the reinit threads, closing ports and the start: one at a time
from ax25.ax25_ports.port_group import GROUP_CHANGE_LOCK as _PORT_GROUP_LOCK
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from cfg.rx_echo_cfg import apply_links
from core.ext_process.port_link import ensure_ready_safe
from core.security import get_security
from core.security.incoming import port_state as incoming_port_state
from fnc.str_fnc import get_strTab

# Upper limit for one port to end its thread/device (close_port)
PORT_CLOSE_TIMEOUT = 10.0
# PRIO 157 (constants, no config keys - KOORDINATION>CORE-175 (3)):
PORT_JOIN_TIMEOUT = 5.0         # after 'ende': the port thread itself ends (join), s
DEVICE_FREE_TIMEOUT = 2.0       # reinit: the old device/socket is closed before the new one opens, s
REINIT_MIN_PAUSE = 0.3          # reinit: shortest pause between close and open (TCP peers see the close first), s

# Port settings only the GUI/CLI read (name, monitor colours): never a port restart
PORT_DISPLAY_KEYS = ('parm_PortName', 'parm_mon_clr_tx', 'parm_mon_clr_rx', 'parm_mon_clr_bg')
# Results of PortManager.apply_port_cfg()
PORT_CFG_NONE   = 'none'      # nothing changed
PORT_CFG_LIVE   = 'live'      # taken over by the running port
PORT_CFG_REINIT = 'reinit'    # the port must be restarted


def multi_ch_slave_ids(port_cfgs: dict, master_id: int) -> list:
    """ Ids of the Multi-CH TNC slave ports of master_id from the port configs, sorted """
    out = []
    for port_id, cfg in (port_cfgs or {}).items():
        if not isinstance(cfg, dict) or port_id == master_id:
            continue
        if cfg.get('parm_kiss_multi_ch', False) and cfg.get('parm_kiss_multi_master', -1) == master_id:
            out.append(port_id)
    return sorted(out)


def changed_port_keys(old_cfg: dict, new_cfg: dict) -> set:
    """ Keys whose value differs (missing on one side counts as changed) """
    old_cfg = old_cfg or {}
    new_cfg = new_cfg or {}
    return {key for key in set(old_cfg) | set(new_cfg) if old_cfg.get(key, None) != new_cfg.get(key, None)}


RETURN_TICK_S = 0.5     # PRIO 45d: the return backoff looks for the PoPT end at least this often



def _handle_closed(device) -> bool:
    """ a socket (fileno -1 when closed) or a serial port (is_open False) was closed; unknown handles count as
        closed (nothing to wait for) """
    try:
        if hasattr(device, 'is_open'):
            return not device.is_open
        fileno = getattr(device, 'fileno', None)
        if callable(fileno):
            return fileno() < 0
    except (OSError, ValueError, AttributeError):
        return True
    return True


def _note_apply(pm, port_id: int, effect: str, classes: dict, why: str = ''):
    """ PRIO 157 (coordination (2)): the sysop note per port after saving - log line, and apply_report() for
        the event port_cfg_applied: 'none' | 'live' | 'new_conn' (only new connections) | 'restart' """
    by_class = port_reconfig.keys_by_class(classes)
    store = getattr(pm, '_last_apply', None)
    if not isinstance(store, dict):
        store = {}
        try:
            pm._last_apply = store
        except AttributeError:      # a stand-in without attributes: the log line only
            pass
    store[int(port_id)] = {'effect': effect, 'keys': by_class}
    if effect == port_reconfig.NONE:
        return
    text = {port_reconfig.LIVE: 'settings taken over live',
            port_reconfig.NEW_CONN: 'settings taken over, some only for new connections',
            port_reconfig.RESTART: 'needs a restart'}.get(effect, effect)
    logger.info(f"PortManager: port {port_id} {text}{f' ({why})' if why else ''}: {by_class}")


RX_ECHO_SNAP_TRIES = 3        # A14: PortManager.rx_echo_snapshot copies again when a port start changed rx_echo


class RxEchoVars(object):
    def __init__(self, port_id: int):
        self.port_id = port_id
        self.rx_ports: {int: [str]} = {}
        self.tx_ports: {int: [str]} = {}
        self.tx_buff = []

_REINIT_STATE_LOCK = threading.Lock()
REINIT_JOIN_S = 2.0         # an ending reinit thread (its last lines after the port ran) is waited for this long


def _reinit_state(pm):
    """ CORE-274: (lock, ports with a running reinit, ports with a noted request) of a PortManager (made on first
    use, also for test doubles without __init__) """
    state = pm.__dict__.get('_reinit_state')
    if state is None:
        with _REINIT_STATE_LOCK:
            state = pm.__dict__.setdefault('_reinit_state', (threading.Lock(), set(), set()))
    return state


def _port_cfg_now(port_id: int):
    """ the port's config as the reinit reads it (a copy), None if unreadable: compared after a run """
    try:
        return copy.deepcopy(POPT_CFG.get_port_CFG_fm_id(port_id=port_id))
    except Exception as ex:     # noqa: BLE001  unreadable: no repeat for it (None == None)
        logger.debug(f'PortManager: Port {port_id}: config not read: {ex!r}')
        return None


def _join_ending(pm, thread_name: str):
    """ the previous reinit thread of the port has left the running set but may still be in its last lines
    (set_diesel): wait a moment for it, so the thread manager does not refuse the new one as still alive """
    get = getattr(getattr(getattr(pm, '_thread_manager', None), '_thread_gc', None), 'get', None)
    old = get(thread_name, None) if callable(get) else None
    if isinstance(old, threading.Thread) and old.is_alive() and old is not threading.current_thread():
        old.join(REINIT_JOIN_S)


class PortManager:
    def __init__(self, popt_handler):
        logger.info("PortManager: Init")
        self._popt_handler  = popt_handler
        """ PoPT Ports """
        self.ax25_ports         = {}
        self.rx_echo            = {}
        # saved switch (GUI: guiMain sets it again fm its var); needed without GUI too
        self.rx_echo_on         = bool(POPT_CFG.load_guiPARM_main().get('gui_cfg_rx_echo', False))
        self._glb_port_blocking = 1     # until the release (unblock_all_ports): every port ignores new connects
        self._ports_released    = False
        self._incoming_warned   = False
        """ Thread Garbage Collector """
        self._thread_manager    = popt_handler.thread_manager
        # one port reinit at a time: a Multi-CH master takes its slaves along (R17 C4)
        self._reinit_lock       = threading.RLock()
        # PRIO 45c: ports lent to the TNC terminal window (real TNC, exclusive): {port_id: (slave ids, on_shutdown)}
        self._lent              = {}
        self._last_apply        = {}        # PRIO 157: port id -> apply_report()
        self._closing           = False     # PoPT ends: no lend/return/reinit any more (review DEV-Core 45c, A)

    #@property
    #def _is_running(self):
    #    return self._popt_handler.is_running
    # =================================
    # Init
    def rx_echo_snapshot(self) -> dict:
        """ A14 (read only, like the ports' digi_snapshot): the RX-Echo rules as they run, a frozen copy -
            {'on': bool, 'rules': ((src, dst, (calls, ...)), ...)} sorted by (src, dst). Any thread, Tk-free, never
            raises: rx_ports is rebound, never changed in place (cfg/rx_echo_cfg.apply_links), and a port start or
            stop that changes rx_echo during the copy makes it copy again (RX_ECHO_SNAP_TRIES); in the end
            {'on': ..., 'rules': (), 'error': True} """
        on = bool(getattr(self, 'rx_echo_on', False))
        for _ in range(RX_ECHO_SNAP_TRIES):
            try:
                rules = []
                for dst, echo_vars in tuple(self.rx_echo.items()):
                    for src, calls in tuple((getattr(echo_vars, 'rx_ports', None) or {}).items()):
                        rules.append((src, dst, tuple(str(c) for c in calls or ())))
                return {'on': on, 'rules': tuple(sorted(rules, key=lambda r: r[:2]))}
            except RuntimeError:        # changed size during the copy: once more
                continue
            except Exception as ex:     # noqa: BLE001  read only: never stops the caller
                logger.debug(f'PortManager: rx_echo_snapshot: {ex!r}')
                break
        return {'on': on, 'rules': (), 'error': True}

    def init_port(self, port_id: int):
        logger.info("PortManager: Initialisiere Port: {}".format(port_id))
        if self.is_lent(port_id):
            logger.warning(f'PortManager: port {port_id} is lent to the TNC terminal: not opened')
            return False
        if port_id in self.ax25_ports.keys():
            port = self.ax25_ports[port_id]
            if hasattr(port, 'ende'):
                if not port.ende:
                    logger.error('PortManager: Could not initialise Port {}. Port already in use'.format(port_id))
                    if hasattr(self._popt_handler, 'api'):
                        self._popt_handler.api.sysmsg_to_gui(get_strTab('port_in_use', POPT_CFG.get_guiCFG_language()).format(port_id))
                    return False
                del self.ax25_ports[port_id]
        ##########
        # Init CFG
        new_cfg = POPT_CFG.get_port_CFG_fm_id(port_id=port_id)
        if not new_cfg:
            logger.info(f'PortManager: Port {port_id} disabled.')
            return False
        if new_cfg.get('parm_PortTyp', '') not in AX25DeviceTAB.keys():
            logger.info(f'PortManager: Port {port_id} disabled.')
            return False
        # Managed program behind the port (Direwolf-Port): start it and wait for its KISS port
        if new_cfg.get('parm_ext_instance', ''):
            ensure_ready_safe(self._popt_handler, port_id, new_cfg)
        #########################
        # Init Port/Device
        try:
            temp = AX25DeviceTAB[new_cfg.get('parm_PortTyp', '')](int(port_id), self._popt_handler)
        except AX25DeviceFAIL as e:
            if hasattr(self._popt_handler, 'api'):
                self._popt_handler.api.sysmsg_to_gui(get_strTab('port_not_init', POPT_CFG.get_guiCFG_language()).format(port_id))
            logger.error(f'PortManager: Could not initialise Port {port_id}. {e}')
            return False
        #####################################################
        # Start Port/Device Thread if TNC Multiport Master
        if temp.is_multi_ch_slave():
            """ TNC Multiport Slave """
            logger.info(f'PortManager: Port {port_id} is TNC Multiport Slave.')
        else:
            th_name = f"tasker_port-{port_id}"
            th = threading.Thread(target=temp.port_tasker, name=th_name)
            if not self._thread_manager.add_thread(th):
                logger.error(f'PortManager: Could not start Port-Tasker Thread {port_id} !')
                if getattr(temp, 'device_state', '') == DEVICE_RECONNECTING:
                    temp._device_state = ''         # review CORE>TNC-5 K1: no thread, close() closes for good
                temp.close()
                return False
        ###########################################
        # Check
        if not temp.device_is_running and getattr(temp, 'device_state', '') == DEVICE_RECONNECTING:
            # U2c B1: the device is not there yet (e.g. Direwolf starts after PoPT); the port thread opens it
            # with backoff (parm_dev_reconnect). The port is kept, nothing is sent until the device runs.
            logger.warning(f'PortManager: Port {port_id}: device not reachable at start, '
                           f'the port keeps trying ({getattr(temp, "device_error", "")})')
            if hasattr(self._popt_handler, 'api'):
                self._popt_handler.api.sysmsg_to_gui(get_strTab('t2e_dev_start_wait',
                                                                POPT_CFG.get_guiCFG_language()).format(port_id))
        elif not temp.device_is_running:
            logger.error(f'PortManager: Could not initialise Port {port_id}. Device not running.')
            if hasattr(self._popt_handler, 'api'):
                self._popt_handler.api.sysmsg_to_gui(get_strTab('port_not_init', POPT_CFG.get_guiCFG_language()).format(port_id))
            temp.close()
            del temp
            return False
        ######################################
        # Gather all Ports in dict: ax25_ports
        self.ax25_ports[port_id]    = temp
        self.rx_echo[port_id]       = RxEchoVars(port_id) # TODO Cleanup / OPT
        # saved RX-Echo rules between the running ports (rebinds the dicts, see cfg/rx_echo_cfg.py)
        apply_links(self.rx_echo, POPT_CFG.get_rx_echo_links())
        """ Pipe Tool """
        self._popt_handler.pipe_manager.init_port(port_id)
        if hasattr(self._popt_handler, 'api'):
            self._popt_handler.api.sysmsg_to_gui(get_strTab('port_init', POPT_CFG.get_guiCFG_language()).format(port_id))
        logger.info(f"PortManager: Port {port_id} Typ: {new_cfg.get('parm_PortTyp', '')} erfolgreich initialisiert.")
        # port group: the new port object joins its group again (review R16 M1)
        self._regroup()
        return True

    def apply_port_cfg(self, port_id: int) -> str:
        """
        Saved settings of one port -> running port, restart only if really needed (T2, KOORDINATION>CORE-1).
        Compares POPT_CFG with the config the port runs with (port._port_cfg):
        - nothing changed -> 'none'
        - only name/monitor colours -> 'live' (port name set here)
        - port.reconfigure(new_cfg) answers 'live' -> 'live' (the port takes over the values and
          stores new_cfg itself; same content again changes nothing)
        - else -> 'reinit' (the caller starts reinit_port(); not started here, the GUI asks first)
        No port running (new or failed port) or port disabled -> 'reinit'.
        A 'live' answer makes the settings window redraw text tags, port names and its tabs
        (guiPortSettings.save_config -> guiSettingsMain._save_cfg), without a port restart.

        Driver contract for port.reconfigure(new_cfg) -> 'live' | 'reopen' | 'new_object':
        - it is called in the Tk main thread (settings window), so it must not block
          (no socket/serial open, no waiting on the port loop, no sleep);
        - the port loop runs in its own thread at the same time, so taking over the values
          must be thread-safe (assign whole values / swap the cfg dict, or use the port's lock);
        - if the change needs blocking work (rebind, reopen device) answer 'reopen' or
          'new_object' and change nothing: the caller then restarts the port via reinit_port().
        """
        port = self.ax25_ports.get(port_id, None)
        new_cfg = POPT_CFG.get_port_CFG_fm_id(port_id=port_id)
        if port is None or not new_cfg:
            _note_apply(self, port_id, port_reconfig.RESTART, {}, 'port not running')
            return PORT_CFG_REINIT
        changed = changed_port_keys(getattr(port, '_port_cfg', None), new_cfg)
        if not changed:
            _note_apply(self, port_id, port_reconfig.NONE, {})
            return PORT_CFG_NONE
        if changed.issubset(PORT_DISPLAY_KEYS):
            self._apply_display_keys(port, new_cfg)
            _note_apply(self, port_id, port_reconfig.LIVE, {key: port_reconfig.LIVE for key in changed})
            return PORT_CFG_LIVE
        reconfigure = getattr(port, 'reconfigure', None)
        res = None
        if callable(reconfigure):
            try:
                port.last_reconfig = None
            except AttributeError:      # a stand-in without attributes: its answer alone decides below
                pass
            try:
                res = reconfigure(dict(new_cfg))
            except Exception as ex:
                logger.error(f"PortManager: port {port_id} reconfigure failed: {ex!r}", exc_info=True)
                res = None
        classes = getattr(port, 'last_reconfig', None) if res is not None else None
        if not isinstance(classes, dict) or not classes:
            # a driver with its own reconfigure (Telnet) or none: the answer decides
            classes = {key: (port_reconfig.LIVE if res == PORT_CFG_LIVE else port_reconfig.key_class(key))
                       for key in changed}
        if res == PORT_CFG_LIVE:
            self._apply_display_keys(port, new_cfg)
            _note_apply(self, port_id, port_reconfig.effect_of(classes), classes)
            return PORT_CFG_LIVE
        _note_apply(self, port_id, port_reconfig.RESTART, classes, str(res))
        return PORT_CFG_REINIT

    def apply_report(self, port_id: int) -> dict:
        """ {'effect': ..., 'keys': {class: [keys]}} of the last apply_port_cfg() of the port, {} before """
        return dict(getattr(self, '_last_apply', {}).get(int(port_id), {}))

    @staticmethod
    def _apply_display_keys(port, new_cfg: dict):
        port_cfg = getattr(port, '_port_cfg', None)
        if isinstance(port_cfg, dict):
            for key in PORT_DISPLAY_KEYS:
                if key in new_cfg:
                    port_cfg[key] = new_cfg[key]
        if hasattr(port, 'portname'):
            port.portname = new_cfg.get('parm_PortName', port.portname)

    def reinit_port(self, port_id: int):
        """ a reinit of the port in its own thread. KOORDINATION>CORE-274 (live 31.12.: saving a new TNC2-EMU port
        asked twice, the second one gave two ERRORs): while a reinit of the port runs, another request is noted
        (one INFO line) - the running one repeats once at its end if the port's config changed since it started
        (the new config is never lost), else the request is done by it """
        lock, running, again = _reinit_state(self)
        with lock:
            if port_id in running:
                again.add(port_id)
                logger.info(f"PortManager: Reinit Port {port_id} already running: the new request is noted")
                return
            running.add(port_id)
        thread_name = f"reinit_port-{port_id}"
        reinit_th = threading.Thread(target=self._reinit_port_th,
                                     args=(port_id, ),
                                     name=thread_name)
        # init symbol (GUI-117): on before the thread runs (its end can not come first), off when it is done
        self._popt_handler.api.set_diesel()
        _join_ending(self, thread_name)
        if not self._thread_manager.add_thread(reinit_th):
            with lock:
                running.discard(port_id)
                again.discard(port_id)
            logger.error(
                f"PortManager: Reinit Port {port_id}. Can't start Reinit Thread")
            self._popt_handler.api.set_diesel(False)
            return

    def _reinit_port_th(self, port_id: int):
        lock, running, again = _reinit_state(self)
        try:
            while True:
                used = _port_cfg_now(port_id)
                with self._reinit_lock:
                    self._reinit_port(port_id)
                with lock:
                    if port_id not in again:
                        running.discard(port_id)
                        return
                    again.discard(port_id)
                    if _port_cfg_now(port_id) == used:
                        running.discard(port_id)
                        logger.info(f"PortManager: Reinit Port {port_id}: the noted request had no new config")
                        return
                logger.info(f"PortManager: Reinit Port {port_id} again: the config changed meanwhile")
        except BaseException:
            with lock:
                running.discard(port_id)
                again.discard(port_id)
            raise
        finally:
            self._popt_handler.api.set_diesel(False)

    def _reinit_port(self, port_id: int):
        if getattr(self, '_closing', False):
            logger.info(f"PortManager: Reinit Port {port_id} skipped: PoPT is closing")
            return
        if self.is_lent(port_id):
            logger.warning(f"PortManager: Reinit Port {port_id} skipped: lent to the TNC terminal")
            return
        if hasattr(self._popt_handler, 'api'):
            self._popt_handler.api.sysmsg_to_gui(get_strTab('port_reinit', POPT_CFG.get_guiCFG_language()).format(port_id))
        logger.info(f"PortManager: Reinit Port {port_id}")
        #self.disco_conn_fm_port(port_id)
        # Multi-CH TNC: the slaves use the device of the master -> close them first (their DISC still
        # goes out over the old device), start them again after the new master (R17 C4)
        slaves = multi_ch_slave_ids(POPT_CFG.get_port_CFGs(), port_id)
        for slave_id in slaves:
            if slave_id in self.ax25_ports:
                logger.info(f"PortManager: Reinit Port {port_id}: closing Multi-CH slave port {slave_id}")
                self._run_shutdown_steps(slave_id)
                self.close_port(slave_id)
        self._run_shutdown_steps(port_id)
        old = self.ax25_ports.get(port_id)
        self.close_port(port_id)
        # PRIO 157: wait for the old device (limit), not a fixed second
        if old is not None:
            PortManager._wait_device_free(port_id, old)
        else:
            time.sleep(REINIT_MIN_PAUSE)
        # CORE-366 (KOORDINATION>DIREWOLF-36): the port's GPIO DCD / PTT inputs as set now, before the port opens
        try:
            from poptGPIO.edge_service import reload_port_inputs
            reload_port_inputs(port_id)
        except Exception as ex:
            logger.error(f"PortManager: Reinit Port {port_id}: GPIO inputs not reloaded: {ex!r}")
        if not self.init_port(port_id=port_id):
            return
        self._start_reinit_port(port_id)
        for slave_id in slaves:
            if slave_id not in self.ax25_ports:
                logger.info(f"PortManager: Reinit Port {port_id}: starting Multi-CH slave port {slave_id}")
                self._start_reinit_port(slave_id)

    def start_missing_slaves(self, master_id: int):
        """ U2c (review DEV-Core CORE>TNC-5 S1): the Multi-CH master has its device again (start in the backoff,
            device restart): configured slaves that do not run start now. Does not block (own thread) """
        if self._closing:
            return
        try:
            if not multi_ch_slave_ids(POPT_CFG.get_port_CFGs(), master_id):
                return                          # no channel ports configured: no thread (review CORE>TNC-6)
        except Exception as ex:
            logger.debug(f'PortManager: Port {master_id}: channel ports not readable: {ex!r}')
        threading.Thread(target=self._start_missing_slaves_now, args=(master_id,), daemon=True,
                         name=f'start_slaves-{master_id}').start()

    def _start_missing_slaves_now(self, master_id: int):
        with self._reinit_lock:
            if self._closing or self.is_lent(master_id):
                return
            master = self.ax25_ports.get(master_id)
            if master is None or not getattr(master, 'device_is_running', False):
                return
            missing = [sid for sid in multi_ch_slave_ids(POPT_CFG.get_port_CFGs(), master_id)
                       if sid not in self.ax25_ports and not self.is_lent(sid)]
            for slave_id in missing:
                logger.info(f'PortManager: Port {slave_id}: master port {master_id} has its device, '
                            f'starting the channel port')
                try:
                    self._start_reinit_port(slave_id)
                except Exception as ex:
                    logger.error(f'PortManager: Port {slave_id}: start failed: {ex!r}', exc_info=True)

    def _start_reinit_port(self, port_id: int):
        """ After init_port() of a reinit: incoming connections as the global mode says (R43), pipes (also for
            Multi-CH slaves) """
        if port_id not in self.ax25_ports and not self.init_port(port_id=port_id):
            return
        try:
            port = self.ax25_ports[port_id]
            # R43 (SKIZZE_R43_EINGANGSMODUS): the global incoming mode, not 0 - a reinit opened a station whose
            # sysop had set 'ignore'. Before the release this is the start block (1).
            port.set_block_incoming_conn(getattr(self, '_glb_port_blocking', 1))
        except Exception as ex:
            logger.error(f'PortManager: port reinit failed: {ex!r}', exc_info=True)
        # pipes: init_port() has started them already (a second init made every pipe twice, pipe P1 M13)

    def _run_shutdown_steps(self, port_id: int):
        """
        Services end their work on this port first (BBS forward, connections PRIO 34), 5 s or own limit.
        Runs in the reinit thread, not in the port loop (the port must still send).
        """
        if port_id not in self.ax25_ports:
            return
        get_coord = getattr(self._popt_handler, 'get_shutdown_coordinator', None)
        if not callable(get_coord):
            return
        try:
            res = get_coord().run(port_id=port_id)
            if res.get('done') or res.get('forced'):
                logger.info(f"PortManager: port {port_id} teardown steps: {res}")
        except Exception as ex:
            logger.error(f"PortManager: teardown steps port {port_id} failed: {ex!r}", exc_info=True)

    # =================================
    # Lend a port to the TNC terminal window (PRIO 45c, real TNC on a serial KISS port, exclusive)
    def is_lent(self, port_id: int) -> bool:
        """ the port (or the Multi-CH master it belongs to) is lent: no open, reinit or autostart """
        lent = dict(self._lent)
        return port_id in lent or any(port_id in slaves for slaves, _cb in lent.values())

    def lend_port(self, port_id: int, on_shutdown=None) -> bool:
        """
        Blocking (call it in a worker thread, never in the Tk thread): the services end their work on the port,
        Multi-CH slaves first, then the links are ended and the device is closed like a reinit (close_port:
        KISS end commands to the TNC). Afterwards the port stays closed until return_port(); on_shutdown() is
        called when PoPT ends meanwhile (the borrower closes the device, nothing is reopened).
        """
        with self._reinit_lock:
            if self._closing or self.is_lent(port_id):
                return False
            if port_id not in self.ax25_ports:
                return self._lend_stopped(port_id, on_shutdown)
            # every configured slave is lent, also one not running now (no reinit_port(slave) opens it meanwhile)
            slaves = list(multi_ch_slave_ids(POPT_CFG.get_port_CFGs(), port_id))
            self._lent[port_id] = (slaves, on_shutdown)   # first: no reinit/open slips in while closing
            logger.info(f"PortManager: lending port {port_id} to the TNC terminal (slaves {slaves})")
            try:
                for slave_id in slaves:
                    if slave_id not in self.ax25_ports:
                        continue
                    self._run_shutdown_steps(slave_id)
                    self.close_port(slave_id)
                self._run_shutdown_steps(port_id)
                self.close_port(port_id)
            except Exception as ex:
                # review DEV-Core M1: never leave the port lent and closed; what is closed starts again (reinit)
                logger.error(f"PortManager: lending port {port_id} failed: {ex!r}", exc_info=True)
                self._lent.pop(port_id, None)
                self._restart_ports([port_id] + slaves)
                return False
            return True

    def _lend_stopped(self, port_id: int, on_shutdown) -> bool:
        """ PRIO 45d: a configured port that does not run (e.g. its TNC hangs, init failed): only marked, nothing
            to close; return_port tries to open it. Not configured: False """
        if not POPT_CFG.get_port_CFG_fm_id(port_id=port_id):
            return False
        slaves = list(multi_ch_slave_ids(POPT_CFG.get_port_CFGs(), port_id))
        self._lent[port_id] = (slaves, on_shutdown)
        logger.info(f"PortManager: lending stopped port {port_id} to the TNC terminal (slaves {slaves})")
        return True

    def _restart_ports(self, port_ids: list):
        """ start the ports of the list that do not run (master first), as after a reinit; never raises """
        for port_id in port_ids:
            if port_id in self.ax25_ports:
                continue
            try:
                self._start_reinit_port(port_id)
            except Exception as ex:
                logger.error(f"PortManager: port {port_id} restart failed: {ex!r}", exc_info=True)

    def return_port(self, port_id: int) -> bool:
        """ Blocking (worker thread): the borrower closed the device; the port and its slaves start again
            (init: KISS start commands, so the TNC is back in KISS). False: not lent or the open failed """
        with self._reinit_lock:
            lent = self._lent.pop(port_id, None)
            if lent is None or self._closing:
                return False                            # not lent, or PoPT ends: nothing is reopened
            slaves, _cb = lent
            logger.info(f"PortManager: port {port_id} returned by the TNC terminal")
            time.sleep(1)  # Cooldown for Device
            if self._open_returned(port_id, slaves):
                return True
        # PRIO 45d: the open failed (TNC still hangs): further attempts with the usual device backoff
        self._start_return_retry(port_id, slaves)
        return False

    def _open_returned(self, port_id: int, slaves: list) -> bool:
        """ one attempt to open a returned port and its slaves (caller holds _reinit_lock) """
        try:
            if not self.init_port(port_id=port_id):
                return False                            # init_port told the GUI (port_not_init)
        except Exception as ex:
            # review DEV-Core S3: the return thread must not end unseen
            logger.error(f"PortManager: port {port_id} could not be opened again: {ex!r}", exc_info=True)
            return False
        self._start_reinit_port(port_id)
        self._restart_ports(slaves)
        return True

    @staticmethod
    def _return_backoff(port_id: int):
        """ (waits, on): the device backoff of the port (X3b: 1-2-5-10-30 s, cap parm_dev_backoff_max,
            parm_dev_reconnect off: no further attempts) """
        cfg = POPT_CFG.get_port_CFG_fm_id(port_id=port_id) or {}
        low, high = PORT_LIMITS['parm_dev_backoff_max']
        try:
            cap = min(float(high), max(float(low), float(cfg.get('parm_dev_backoff_max', RECONNECT_BACKOFF_S[-1]))))
        except (TypeError, ValueError):
            cap = float(RECONNECT_BACKOFF_S[-1])
        return [min(cap, wait) for wait in RECONNECT_BACKOFF_S], bool(cfg.get('parm_dev_reconnect', True))

    def _start_return_retry(self, port_id: int, slaves: list):
        waits, on = self._return_backoff(port_id)
        if not on or self._closing:
            logger.warning(f"PortManager: port {port_id} could not be opened again after the TNC terminal "
                           f"(device restart off): it stays closed")
            return
        logger.warning(f"PortManager: port {port_id} could not be opened again after the TNC terminal, "
                       f"next attempts with backoff up to {waits[-1]:g} s")
        threading.Thread(target=self._return_retry, args=(port_id, slaves, waits), daemon=True,
                         name=f'return_retry-{port_id}').start()

    def _return_retry(self, port_id: int, slaves: list, waits: list, sleep=time.sleep):
        """ thread: attempts until the port runs; ends when PoPT closes, the port runs or is lent again """
        attempt = 0
        while True:
            left = waits[min(attempt, len(waits) - 1)]
            while left > 0:
                if self._closing:
                    return
                sleep(min(RETURN_TICK_S, left))
                left -= RETURN_TICK_S
            with self._reinit_lock:
                if self._closing or self.is_lent(port_id) or port_id in self.ax25_ports:
                    return
                if self._open_returned(port_id, slaves):
                    logger.info(f"PortManager: port {port_id} open again after the TNC terminal")
                    return
            attempt += 1

    def _end_all_lending(self):
        """ PoPT ends: the borrowers close their devices; the ports stay closed (nothing to reopen) """
        lent, self._lent = dict(self._lent), {}
        for port_id, (_slaves, on_shutdown) in lent.items():
            logger.info(f"PortManager: shutdown, port {port_id} taken back from the TNC terminal")
            if on_shutdown is None:
                continue
            try:
                on_shutdown()
            except Exception as ex:
                logger.error(f"PortManager: port {port_id} borrower shutdown failed: {ex!r}")

    # =================================
    # Close
    def close_port(self, port_id: int, timeout=PORT_CLOSE_TIMEOUT):
        # self.sysmsg_to_gui(get_strTab('close_port', POPT_CFG.get_guiCFG_language()).format(port_id))
        # self.sysmsg_to_gui('Info: Versuche Port {} zu schließen.'.format(port_id))
        logger.debug(f'PortManager: closing port {port_id}')
        t_start = time.monotonic()
        if port_id in list(self.rx_echo.keys()):
            del self.rx_echo[port_id]
        if port_id in list(self.ax25_ports.keys()):
            self._popt_handler.pipe_manager.close_port(port_id)
            port = self.ax25_ports[port_id]
            if port.connections:
                port.disco_all_conns()
                time.sleep(1)
            port.close()

            deadline = time.monotonic() + timeout
            while not port.ende:
                if time.monotonic() > deadline:
                    logger.error(f"PortManager: port {port_id} did not close within {timeout} s, giving up")
                    break
                log_throttled(logger, logging.DEBUG, ('port_close_wait', port_id),
                              f"PortManager: waiting for port {port_id} to close")
                time.sleep(0.5)
                port.close()
            PortManager._join_port_thread(port_id, port)

            if port_id in list(self.ax25_ports.keys()):
                del self.ax25_ports[port_id]
            # del port
            # port group: the others go on as a group without this port (review R16 M1)
            self._regroup()
        # self.sysmsg_to_gui(get_strTab('port_closed', POPT_CFG.get_guiCFG_language()).format(port_id))
        #self.sysmsg_to_gui('Info: Port {} erfolgreich geschlossen.'.format(port_id))
        logger.info(f'PortManager: port {port_id} closed ({round(time.monotonic() - t_start, 1)} s)')

    @staticmethod
    def _join_port_thread(port_id: int, port, timeout=PORT_JOIN_TIMEOUT) -> bool:
        """ PRIO 157: after 'ende' the loop thread of the port ends itself (join with a limit, never from that
            thread). True: no thread or it ended. A thread that hangs is reported, not waited on forever. """
        thread = getattr(port, '_loop_thread', None)
        if thread is None or thread is threading.current_thread() or not hasattr(thread, 'join'):
            return True
        try:
            thread.join(timeout)
        except RuntimeError:            # not started
            return True
        if thread.is_alive():
            logger.error(f"PortManager: port {port_id}: port thread still running after {timeout} s")
            return False
        return True

    @staticmethod
    def _wait_device_free(port_id: int, port, timeout=DEVICE_FREE_TIMEOUT) -> bool:
        """ PRIO 157: instead of a fixed 1 s: the old port has let go of its device (port_tasker sets device None
            at its end, a socket/serial handle is closed). Then at least REINIT_MIN_PAUSE. True: free in time. """
        start = time.monotonic()
        deadline = start + timeout
        free = False
        while True:
            device = getattr(port, 'device', None)
            free = device is None or _handle_closed(device)
            if free or time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        rest = REINIT_MIN_PAUSE - (time.monotonic() - start)
        if rest > 0:
            time.sleep(rest)
        if not free:
            logger.warning(f"PortManager: port {port_id}: old device not released after {timeout} s, opening anyway")
        return free

    def close_all_ports(self):
        self._port_groups_ready = False     # shutdown: no regrouping while the ports close
        with self._reinit_lock:             # a running lend/return/reinit ends first, none starts after this
            self._closing = True
            self._end_all_lending()
        for k in list(self.ax25_ports.keys()):
            self._popt_handler.api.sysmsg_to_gui(f"Closing Port {k}")
            self.close_port(k)

    """
    def reinit_all_ports(self):
        self.sysmsg_to_gui(get_strTab('all_port_reinit', POPT_CFG.get_guiCFG_language()))
        logger.info("PortManager: Reinit all Ports")
        for port_id in list(self.ax25_ports.keys()):
            self.close_port(port_id=port_id)
        time.sleep(1)  # Cooldown for Device
        for port_id in range(MAX_PORTS):  # Max Ports
            self._init_port(port_id=port_id)
        ##########################
        # Pipe-Tool Init
        self.set_diesel()
    """
    """
    def set_kiss_param_all_ports(self):
        for port_id, port in self.ax25_ports.items():
            port_cfg = POPT_CFG.get_port_CFG_fm_id(port_id)
            if port_cfg.get('parm_kiss_is_on', True):
                # time.sleep(1)
                self._popt_handler.api.sysmsg_to_gui(get_strTab('send_kiss_parm', POPT_CFG.get_guiCFG_language()).format(port_id))
                try:
                    port.set_kiss_parm()
                except AX25DeviceFAIL as e:
                    logger.error(f"PortManager: set_kiss_parm() Port: {port_id} - {e}")
                    pass
    """

    # =================================
    # Connection Block
    def unblock_all_ports(self):
        """ Release the ports (start, after saving the port settings): every port takes the global incoming mode of
            the security center (R43, core/security/incoming.py) - 'allow' opens them as before, 'ignore'/'reject'
            keep them closed. Before R43 this always opened them. """
        sec = get_security()
        try:
            sec.register_incoming_applier(self.apply_incoming_state)
        except Exception as ex:
            logger.error(f'PortManager: incoming mode applier not registered: {ex!r}')
        self._ports_released = True
        self.apply_incoming_state(self._incoming_state(sec))

    @staticmethod
    def _incoming_state(sec) -> int:
        """ Port value of the stored global mode; unreadable -> 1 ignore (B-0318: an error never opens). """
        try:
            return incoming_port_state(sec.incoming_mode())
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('pm_incoming_mode', type(ex).__name__),
                          f'PortManager: incoming mode unreadable, ports ignore new connects: {ex!r}')
            return 1

    def apply_incoming_state(self, state: int):
        """ Applier of the security API (set_incoming_mode): 0 allow, 1 ignore, 2 reject on every port. Before the
            release of the ports only remembered - the start block stays until then. """
        state = state if state in (0, 1, 2) else 1
        if not self._ports_released:
            return
        for port_id, port in self.ax25_ports.items():
            if hasattr(port, 'set_block_incoming_conn'):
                port.set_block_incoming_conn(state)
        self._glb_port_blocking = state
        if state and not self._incoming_warned:
            self._incoming_warned = True
            logger.warning('PortManager: incoming connections on all ports are {} (security center, global mode) '
                           '- the station takes no new connects'.format('ignored' if state == 1 else 'rejected'))
        elif not state:
            self._incoming_warned = False

    def block_all_ports(self, state=0):
        # 0 = unblock incoming
        # 1 = ignore incoming
        # 2 = reject incoming
        # 3 = reject incoming with msg
        for port_id, port in self.ax25_ports.items():
            if hasattr(port, 'set_block_incoming_conn'):
                port.set_block_incoming_conn(state)
        self._glb_port_blocking = state

    def get_glb_port_blocking(self):
        return self._glb_port_blocking
    # =================================
    # Getta
    def get_all_ports(self):
        ret = {}
        for port_id, port in self.ax25_ports.items():
            if not port:
                continue
            prim_port = port.get_dualPort_primary()
            if prim_port:
                port = prim_port
                port_id = port.port_id
            if port_id not in ret.keys():
                ret[port_id] = port
        return ret

    def get_all_ports_f_cfg(self):
        return dict(self.ax25_ports)

    def get_port_by_id(self, port_id: int):
        return self.ax25_ports.get(port_id, None)

    def get_port_by_index(self, index: int):
        if index in self.ax25_ports.keys():
            port = self.ax25_ports[index]
            if not port.is_dualPort():
                return port
            else:
                return port.get_dualPort_primary()
        return None

    # == Multiport TNC
    def get_multi_ch_master_ports(self):
        ret = {}
        for port_id, port in self.ax25_ports.items():
            if hasattr(port, 'is_multi_ch_tnc') and hasattr(port, 'is_multi_ch_master'):
                if port.is_multi_ch_tnc() and port.is_multi_ch_master():
                    ret[port_id] = port
        return ret

    def is_multiport_slave(self, port_id: int):
        port = self.ax25_ports.get(port_id, None)
        if hasattr(port, 'is_multi_ch_slave'):
            return port.is_multi_ch_slave()
        return False

    # =================================
    # Dual Port
    def set_dualPort_fm_cfg(self):
        """ Old name (settings window): port groups from the config """
        return self.set_portGroup_fm_cfg()

    def set_portGroup_fm_cfg(self):
        """
        Port groups (before: Dual-Port, DEV-AX25 D1, N35) from POPT_CFG 'portGroup_cfg'. Checked here in
        the core: only running radio ports, each port in one group only, >= 2 members. An invalid group
        is logged and its ports work alone; a member that does not run is left out, the others stay a
        group with the TX lock (review R16 M2). Called again after a port init/close (M1). A group that
        is already active keeps its PortGroup: TX lock state and statistics stay (S1).
        Never raises: the start must not stop here (S7).
        """
        try:
            with _PORT_GROUP_LOCK:
                groups = self._set_port_groups()
        except Exception as ex:
            logger.error(f"PortManager: port groups not set: {ex!r}", exc_info=True)
            return {}
        self._port_groups_ready = True
        return groups

    def _set_port_groups(self) -> dict:
        from ax25.ax25_ports.port_group import PortGroup, validate_groups
        all_ports = dict(self.ax25_ports)
        running = {port_id: port for port_id, port in all_ports.items()
                   if port and (not hasattr(port, '_group_port_running') or port._group_port_running())}
        port_types = {port_id: getattr(port, 'port_typ', '') for port_id, port in running.items()}
        warnings = []
        groups, errors = validate_groups(POPT_CFG.get_portGroup_CFG(), port_types, warnings)
        for warning in warnings:
            logger.warning(f"PortManager: {warning}")
        for error in errors:
            logger.warning(f"PortManager: {error} - group not active, its ports work alone")
        in_use = {}
        for port in all_ports.values():
            group = getattr(port, 'port_group', None)
            if group is not None:
                in_use.setdefault(getattr(group, 'cfg_primary', group.primary), group)
        active, grouped = {}, set()
        for key, cfg in groups.items():
            ports = {port_id: running[port_id] for port_id in cfg['members']}
            group = in_use.get(key)
            if group is not None and group.primary != cfg['primary'] and group.primary in ports:
                stand_in = ports[group.primary]
                links = len(getattr(stand_in, 'connections', {}) or {}) + \
                    len(getattr(stand_in, '_digi_connections', {}) or {})
                if links:
                    # the configured primary is back, but links run on the stand-in: they would get a
                    # DM from the new primary. The stand-in stays primary and hands back when it has
                    # no links any more (AX25Port._group_hand_back, review R17 S-B)
                    cfg = dict(cfg, primary=group.primary,
                               members=[group.primary] + [p for p in cfg['members'] if p != group.primary])
                    logger.info(f"PortManager: port group {key}: port {cfg['cfg_primary']} is back, port "
                                f"{group.primary} stays primary while it has {links} link(s)")
            primary = ports[cfg['primary']]
            if group is None:
                group = PortGroup(cfg)
            else:
                group.update_cfg(cfg)
            if not hasattr(primary, 'set_portGroup') or not primary.set_portGroup(group, ports):
                logger.warning(f"PortManager: port group {key} could not be set")
                continue
            grouped.update(ports)
            active[key] = cfg
            logger.info(f"PortManager: port group {key} active, ports {cfg['members']}, "
                        f"primary {cfg['primary']}, TX {cfg['tx_mode']}")
        for port_id, port in all_ports.items():
            if port_id not in grouped and getattr(port, 'port_group', None) is not None:
                port._leave_group()
        return active

    def _regroup(self):
        """ After a port init/close at runtime: groups again from the running ports (review R16 M1) """
        if getattr(self, '_port_groups_ready', False):
            self.set_portGroup_fm_cfg()

    def get_port_groups(self) -> dict:
        """ {primary port id: PortGroup} of the active port groups (read: snapshot(), station_rows()) """
        ret = {}
        for port_id, port in dict(self.ax25_ports).items():
            group = getattr(port, 'port_group', None)
            if group is not None and group.primary == port_id:
                ret[port_id] = group
        return ret

    def get_all_dualPorts_primary(self):
        # Get all Primary Dual Ports
        ret = {}
        all_ports = self.get_all_ports()
        for port_id in list(all_ports.keys()):
            port = all_ports[port_id]
            if port:
                if port.is_dualPort_primary():
                    ret[port_id] = port
        return ret

    def get_dualPort_primary_PH(self, port_id):
        port = self.ax25_ports.get(port_id, None)
        if port:
            return port.get_dualPort_primary()
        return None

    # =================================
    # RX-ECHO Handling
    def rx_echo_input(self, ax_frame, receiving_port_id):
        """Opt by Grok3-AI"""
        from_call = ax_frame.from_call.call_str
        group = getattr(getattr(self, 'ax25_ports', {}).get(receiving_port_id), 'port_group', None)
        same_group = set(group.members) if group is not None else set()
        for target_port_id in self.rx_echo.keys():
            if target_port_id in same_group:
                # one channel: the group would send its own frames again (§2.7, review R16 S8)
                if receiving_port_id in self.rx_echo[target_port_id].rx_ports:
                    log_throttled(logger, logging.WARNING, ('rx_echo_group', receiving_port_id, target_port_id),
                                  f"PortManager: RX-Echo {receiving_port_id} -> {target_port_id} is off: "
                                  f"both ports are in one port group")
                continue
            if target_port_id != receiving_port_id:
                rx_echo_var = self.rx_echo[target_port_id]
                if receiving_port_id in rx_echo_var.rx_ports:
                    callsign_list = rx_echo_var.rx_ports[receiving_port_id]
                    # print(callsign_list)
                    if not callsign_list or from_call in callsign_list:
                        logger.debug("PortManager: " +
                            f"RX-Echo: Forwarding frame from {from_call} on port {receiving_port_id} to port {target_port_id}")
                        rx_echo_var.tx_buff.append(ax_frame)

    ##################################
    # DIGI
    """
    def get_all_digiConn(self):
        ret = {}
        for port_id, port in self.ax25_ports.items():
            if port:
                all_digi_conn = port.get_digi_conn()
                for conn_key, conn in all_digi_conn.items():
                    if conn_key not in ret:
                        ret[conn_key] = conn
                    else:
                        # print(f"!! Digi-Connection {conn_key} on Port {port_id} has same UID: {conn.uid}")
                        logger.warning(f"!! Digi-Connection {conn_key} on Port {port_id} has same UID: {conn.uid}")
                        # conn.ch_index += 1
        return ret
    """
