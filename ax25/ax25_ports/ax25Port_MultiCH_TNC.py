import logging

from ax25.ax25_ports.ax25Port_Classes import RxBuf
from cfg.constant import MULTI_CH_TNC_DEV
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from classes.CLbuffers import LockedDict
from .port_notice import port_sysmsg


def used_channels(port_cfgs: dict, master_id, exclude_port=None) -> dict:
    """ L10: TNC channels taken at multi channel master master_id -> port id (the master's own channel and
        those of its slaves; exclude_port is left out, e.g. the port being edited). Tk-free, from configs """
    used = {}
    for pid, cfg in (port_cfgs or {}).items():
        if pid == exclude_port or not isinstance(cfg, dict):
            continue
        is_master = pid == master_id
        is_slave = (cfg.get('parm_kiss_multi_ch', False) and pid != master_id
                    and cfg.get('parm_kiss_multi_master', -1) == master_id)
        if is_master or is_slave:
            try:
                used.setdefault(int(cfg.get('parm_kiss_channel', 0) or 0), pid)
            except (TypeError, ValueError):
                continue
    return used


class MultiChannelTNC:
    def __init__(self, ax25port, popt_handler):
        self._my_port       = ax25port
        self._popt_handler  = popt_handler
        self._port_cfg      = self._my_port.port_get_port_cfg()
        # =============================
        port_id              = self._my_port.port_id
        self.tnc_channel     = self._my_port.tnc_channel
        self.is_multi_ch_tnc = self._port_cfg.get('parm_kiss_multi_ch', False)
        self._logTag         = f"Port {port_id}-MultiCH({self.tnc_channel}): "

        # =============================
        self._multi_ch_slave_ports = LockedDict()
        self.multi_ch_master_port  = None
        self.is_multi_ch_tnc       = (self.is_multi_ch_tnc and
                                self._my_port.port_typ in MULTI_CH_TNC_DEV)
        self.is_multi_ch_slave     = (self.is_multi_ch_tnc and
                                  self._port_cfg.get('parm_kiss_multi_master', -1) != -1)


    # =========================================
    # Init
    def init_multi_channel_tnc(self):
        multi_ch_master_id = self._port_cfg.get('parm_kiss_multi_master', -1)
        if multi_ch_master_id != self._my_port.port_id and multi_ch_master_id != -1:
            """ Init Slave Port """
            master_port = self._popt_handler.get_port_by_index(multi_ch_master_id)
            if not hasattr(master_port, 'device_is_running'):
                return False
            if not master_port.device_is_running or master_port.ende:
                return False
            self.multi_ch_master_port       = master_port
            self._my_port.device_is_running = master_port.device_is_running
            self._my_port.device            = master_port.device
            if not self.multi_ch_master_port.multi_ch_tnc.init_multi_channel_slave(self.tnc_channel, self._my_port):
                # L10: refused by the master (channel taken, the master's own channel): before, the slave counted
                # as started and never got a frame. Now it is not started (port_not_init by the PortManager)
                self.multi_ch_master_port       = None
                self._my_port.device_is_running = False
                self._my_port.device            = None
                return False
            if self._port_cfg.get('parm_set_kiss_param', True):
                self._my_port.set_kiss_parm()
            return True
        return False

    def init_multi_channel_slave(self, tnc_channel: int, slave_port):
        old = self._multi_ch_slave_ports.get(tnc_channel, None)
        if old is not None and old is not slave_port and (getattr(old, 'ende', False)
                                                          or not getattr(old, 'device_is_running', True)):
            # a slave that restarted alone: its old, closed object still held the channel
            logger.info(self._logTag + f"Slave Channel ({tnc_channel}): closed slave object replaced")
            del self._multi_ch_slave_ports[tnc_channel]
        """ Master: takes slave_port on tnc_channel. False = refused (L10: the sysop gets a monitor line) """
        master_id = self._my_port.port_id
        if self._multi_ch_slave_ports.get(tnc_channel, None) is slave_port:
            return True                     # the same slave again: nothing to do
        if tnc_channel in self._multi_ch_slave_ports:
            other = getattr(self._multi_ch_slave_ports.get(tnc_channel), 'port_id', '?')
            logger.error(self._logTag + f"init_multi_channel_slave Channel ({tnc_channel}) already in multi_ch_slave_ports")
            port_sysmsg(slave_port, 't2e_sysmsg_multich_busy', slave_port.port_id, tnc_channel, master_id, other)
            return False
        if tnc_channel == self.tnc_channel:
            logger.error(self._logTag + f"init_multi_channel_slave Slave Channel ({tnc_channel}) is same as Master Channel!")
            port_sysmsg(slave_port, 't2e_sysmsg_multich_same', slave_port.port_id, tnc_channel, master_id)
            return False
        if not slave_port.device_is_running or slave_port.ende:
            logger.error(self._logTag + f"init_multi_channel_slave Slave Channel ({tnc_channel}) is not running")
            return False
        self._multi_ch_slave_ports[tnc_channel] = slave_port
        return True



    # =========================================
    # Tasker
    def multi_ch_slave_tasks(self):
        """ Master Port calls all M-Ch Tasks """
        if not self.is_multi_ch_tnc or self.is_multi_ch_slave:
            return
        for port_id, slave_port in self._multi_ch_slave_ports.items():
            if hasattr(slave_port, 'task_multi_ch_slave'):
                slave_port.task_multi_ch_slave()
                continue
            logger.warning(self._logTag + f"Tasker: AttributeError for Slave Port {port_id} !")
            logger.warning(self._logTag + f"Tasker: Slave Port {port_id} will be disabled...")
            self.remove_slave_port(port_id)
    # =========================================
    # X3b: device restart of the master
    def slave_ports(self) -> list:
        """ Master: its slave ports (none for a slave or a single channel port) """
        if not self.is_multi_ch_tnc or self.is_multi_ch_slave:
            return []
        return list(dict(self._multi_ch_slave_ports).values())

    def master_reopened(self):
        """ Master after a device restart: the slaves use the new handle, their channel parameters go out
            again. The slaves are not closed, they mirror the master's device state """
        for slave_port in self.slave_ports():
            slave_port.device = self._my_port.device
            slave_port.device_is_running = self._my_port.device_is_running
            if slave_port.port_get_port_cfg().get('parm_set_kiss_param', True):
                try:
                    slave_port.set_kiss_parm()
                except Exception as ex:
                    logger.warning(self._logTag + f"slave port {slave_port.port_id}: KISS parameters after "
                                                  f"restart failed: {ex}")
        self._start_missing_slaves()

    def _start_missing_slaves(self):
        """ U2c (review DEV-Core CORE>TNC-5 S1): configured slaves that could not start while the master had no
            device (start, reinit) start now. Only triggered here: the PortManager starts them in its own thread
            (the port thread of the master never blocks) """
        manager = getattr(self._popt_handler, 'port_manager', None)
        start = getattr(manager, 'start_missing_slaves', None)
        if not callable(start):
            return
        try:
            start(self._my_port.port_id)
        except Exception as ex:
            logger.warning(self._logTag + f"starting the missing slave ports failed: {ex!r}")

    # =========================================
    # TX
    def multi_ch_tx(self, ax25frame):
        if not self.is_multi_ch_slave:
            return False
        if not hasattr(self.multi_ch_master_port, 'tx_out'):
            logger.error(self._logTag + f"Master Port (TNC-Ch: {self.tnc_channel})not available")
            return True
        self.multi_ch_master_port.tx_out(ax25frame, self.tnc_channel)
        return True
    
    # =========================================
    # RX
    def multi_ch_rx(self, rx_buffer: RxBuf):
        """ Master Port: hands a frame received on another TNC channel to the slave port of that channel.
            PRIO 39 M1: the guard was inverted (returned for the master, the only port that reads the device),
            every frame on a slave channel was dropped since the multiport support came in. """
        if not self.is_multi_ch_tnc or self.is_multi_ch_slave:
            return False
        tnc_ch     = rx_buffer.tnc_channel
        slave_port = self._multi_ch_slave_ports.get(tnc_ch, None)
        if hasattr(slave_port, 'multi_ch_process_rx_buf'):
            slave_port.multi_ch_process_rx_buf(rx_buffer)
            return True
        log_throttled(logger, logging.WARNING, ('multi_ch_rx', self._my_port.port_id, tnc_ch),
                      self._logTag + f"frame on TNC channel {tnc_ch} dropped: no slave port on that channel")
        return False
    
    # =========================================
    # Slave Port Management
    def remove_slave_port(self, tnc_channel: int):
        """ Key of _multi_ch_slave_ports is the TNC channel of the slave """
        if tnc_channel not in self._multi_ch_slave_ports:
            logger.warning(self._logTag + f"Can't remove Slave Channel ({tnc_channel}). Not in _multi_ch_slave_ports.")
            return
        del self._multi_ch_slave_ports[tnc_channel]

    def remove_slave(self, slave_port):
        """ Called fm the slave's close(): only its own entry (a newer slave object on that channel stays) """
        for tnc_channel, port in list(self._multi_ch_slave_ports.items()):
            if port is slave_port:
                del self._multi_ch_slave_ports[tnc_channel]
                return True
        return False

    # =========================================
    # Close
    def multi_ch_close_master(self):
        """ Called fm Slave Port.close() """
        if not self.is_multi_ch_slave or self.multi_ch_master_port is None:
            return                          # L10: never taken by a master (refused, master not running)
        # before: master_port.remove_slave_port(port_id) - the port has no such method and the table is
        # keyed by TNC channel: the entry stayed, a slave restarted alone was refused (DEV-Core CORE>AX25-8)
        master_tnc = getattr(self.multi_ch_master_port, 'multi_ch_tnc', None)
        if hasattr(master_tnc, 'remove_slave'):
            master_tnc.remove_slave(self._my_port)
            return
        logger.error(self._logTag + f"Close Master Port AttributeError")

    def multi_ch_close_slaves(self):
        """ Called fm Master Port.close() """
        if self.is_multi_ch_slave:
            return False

        for port_id, slave_port in dict(self._multi_ch_slave_ports).items():
            if hasattr(slave_port, 'close'):
                slave_port.close()
                logger.info(self._logTag + f"Close Slave Port ({port_id}), done.")
                if port_id in self._multi_ch_slave_ports:
                    logger.warning(self._logTag + f"Slave Port ({port_id}) still in Slave Tab.")
                continue
            logger.warning(self._logTag + f"Close Slave Port ({port_id}) AttributeError")
        return True
