import logging
import threading
import time

from ax25.ax25Error import AX25DeviceFAIL
from ax25.ax25_ports import AX25DeviceTAB
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from cfg.rx_echo_cfg import apply_links
from fnc.str_fnc import get_strTab

# Upper limit for one port to end its thread/device (close_port)
PORT_CLOSE_TIMEOUT = 10.0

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


class RxEchoVars(object):
    def __init__(self, port_id: int):
        self.port_id = port_id
        self.rx_ports: {int: [str]} = {}
        self.tx_ports: {int: [str]} = {}
        self.tx_buff = []

class PortManager:
    def __init__(self, popt_handler):
        logger.info("PortManager: Init")
        self._popt_handler  = popt_handler
        """ PoPT Ports """
        self.ax25_ports         = {}
        self.rx_echo            = {}
        # saved switch (GUI: guiMain sets it again fm its var); needed without GUI too
        self.rx_echo_on         = bool(POPT_CFG.load_guiPARM_main().get('gui_cfg_rx_echo', False))
        self._glb_port_blocking = 1
        """ Thread Garbage Collector """
        self._thread_manager    = popt_handler.thread_manager
        # one port reinit at a time: a Multi-CH master takes its slaves along (R17 C4)
        self._reinit_lock       = threading.RLock()

    #@property
    #def _is_running(self):
    #    return self._popt_handler.is_running
    # =================================
    # Init
    def init_port(self, port_id: int):
        logger.info("PortManager: Initialisiere Port: {}".format(port_id))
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
                temp.close()
                return False
        ###########################################
        # Check
        if not temp.device_is_running:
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
        self._popt_handler.pipe_manager.pipeTool_init_by_port(port_id)
        if hasattr(self._popt_handler, 'api'):
            self._popt_handler.api.sysmsg_to_gui(get_strTab('port_init', POPT_CFG.get_guiCFG_language()).format(port_id))
        logger.info(f"PortManager: Port {port_id} Typ: {new_cfg.get('parm_PortTyp', '')} erfolgreich initialisiert.")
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
            return PORT_CFG_REINIT
        changed = changed_port_keys(getattr(port, '_port_cfg', None), new_cfg)
        if not changed:
            return PORT_CFG_NONE
        if changed.issubset(PORT_DISPLAY_KEYS):
            self._apply_display_keys(port, new_cfg)
            logger.info(f"PortManager: port {port_id} display settings taken over live ({sorted(changed)})")
            return PORT_CFG_LIVE
        reconfigure = getattr(port, 'reconfigure', None)
        if callable(reconfigure):
            try:
                res = reconfigure(dict(new_cfg))
            except Exception as ex:
                logger.error(f"PortManager: port {port_id} reconfigure failed: {ex!r}", exc_info=True)
                res = None
            if res == PORT_CFG_LIVE:
                self._apply_display_keys(port, new_cfg)
                logger.info(f"PortManager: port {port_id} settings taken over live ({sorted(changed)})")
                return PORT_CFG_LIVE
            logger.info(f"PortManager: port {port_id} needs a restart ({res}, {sorted(changed)})")
            return PORT_CFG_REINIT
        logger.info(f"PortManager: port {port_id} needs a restart ({sorted(changed)})")
        return PORT_CFG_REINIT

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
        thread_name = f"reinit_port-{port_id}"
        reinit_th = threading.Thread(target=self._reinit_port_th,
                                     args=(port_id, ),
                                     name=thread_name)
        if not self._thread_manager.add_thread(reinit_th):
            logger.error(
                f"PortManager: Reinit Port {port_id}. Can't start Reinit Thread")
            return
        self._popt_handler.api.set_diesel()

    def _reinit_port_th(self, port_id: int):
        with self._reinit_lock:
            self._reinit_port(port_id)

    def _reinit_port(self, port_id: int):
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
        self.close_port(port_id)
        time.sleep(1)  # Cooldown for Device
        if not self.init_port(port_id=port_id):
            return
        self._start_reinit_port(port_id)
        for slave_id in slaves:
            if slave_id not in self.ax25_ports:
                logger.info(f"PortManager: Reinit Port {port_id}: starting Multi-CH slave port {slave_id}")
                self._start_reinit_port(slave_id)

    def _start_reinit_port(self, port_id: int):
        """ After init_port() of a reinit: incoming connections on, pipes (also for Multi-CH slaves) """
        if port_id not in self.ax25_ports and not self.init_port(port_id=port_id):
            return
        try:
            port = self.ax25_ports[port_id]
            port.set_block_incoming_conn(0)
        except Exception as ex:
            logger.error(f'PortManager: port reinit failed: {ex!r}', exc_info=True)
        if hasattr(self._popt_handler, 'pipe_manager'):
            self._popt_handler.pipe_manager.pipeTool_init_by_port(port_id)
        ##########################
        # Pipe-Tool Init

    def _run_shutdown_steps(self, port_id: int):
        """
        Services end their work on this port first (e.g. BBS forward), fixed 5 s.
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
    # Close
    def close_port(self, port_id: int, timeout=PORT_CLOSE_TIMEOUT):
        # self.sysmsg_to_gui(get_strTab('close_port', POPT_CFG.get_guiCFG_language()).format(port_id))
        # self.sysmsg_to_gui('Info: Versuche Port {} zu schließen.'.format(port_id))
        logger.debug(f'PortManager: closing port {port_id}')
        t_start = time.monotonic()
        if port_id in list(self.rx_echo.keys()):
            del self.rx_echo[port_id]
        if port_id in list(self.ax25_ports.keys()):
            self._popt_handler.pipe_manager.close_pipes_by_port(port_id)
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

            if port_id in list(self.ax25_ports.keys()):
                del self.ax25_ports[port_id]
            # del port
        # self.sysmsg_to_gui(get_strTab('port_closed', POPT_CFG.get_guiCFG_language()).format(port_id))
        #self.sysmsg_to_gui('Info: Port {} erfolgreich geschlossen.'.format(port_id))
        logger.info(f'PortManager: port {port_id} closed ({round(time.monotonic() - t_start, 1)} s)')

    def close_all_ports(self):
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
        for port_id, port in self.ax25_ports.items():
            if hasattr(port, 'set_block_incoming_conn'):
                port.set_block_incoming_conn(0)
        self._glb_port_blocking = 0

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
        dualPort_cfg = POPT_CFG.get_dualPort_CFG()
        # print(f"dualPort CFG: {dualPort_cfg}")
        for port_id in self.ax25_ports.keys():
            self.ax25_ports[port_id].reset_dualPort()
        for k in dualPort_cfg.keys():
            cfg = dualPort_cfg.get(k, {})
            if cfg:
                prim_port_id = cfg.get('primary_port_id', -1)
                sec_port_id = cfg.get('secondary_port_id', -1)
                if not any((
                    bool(prim_port_id == -1),
                    bool(sec_port_id == -1),
                    bool(sec_port_id == prim_port_id),
                    bool(prim_port_id not in self.ax25_ports.keys()),
                    bool(sec_port_id not in self.ax25_ports.keys()),
                )):
                    self._set_dualPort_PH(cfg)

    def _set_dualPort_PH(self, conf: dict):
        if not conf:
            return False
        primary_port = self.ax25_ports.get(conf.get('primary_port_id', -1), None)
        secondary_port = self.ax25_ports.get(conf.get('secondary_port_id', -1), None)
        if not hasattr(secondary_port, 'set_dualPort'):
            return False
        if hasattr(primary_port, 'set_dualPort'):
            return primary_port.set_dualPort(conf, secondary_port)
        return False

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
        for target_port_id in self.rx_echo.keys():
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
