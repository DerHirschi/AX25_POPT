"""
    PoPT - MH / statistics facade

    ``MH`` is the object PoPTCore creates and hands out via ``get_MH()``. It keeps
    the historic interface but the responsibilities are split:

      ax25MHList.MHList              heard stations, DX alarm, AXIP lookup  (MH inherits)
      ax25PortStatistic.PortStatistic  per minute port statistics, bandwidth, byte counters
      this module                    frame input queue + tasker, connection history,
                                     Pacman/Netplan path data

    MyHeard and get_dx_tx_alarm_his_pack are re-exported: older pickled MH files
    reference ``ax25.ax25_util.ax25Statistics.MyHeard``.
"""
import copy
import random
from datetime import datetime

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer, LockedDict
from ax25.ax25_util.ax25MHList import MHList, MyHeard, get_dx_tx_alarm_his_pack  # noqa: F401 (re-export)
from ax25.ax25_util.ax25PortStatistic import PortStatistic, get_port_stat_struct  # noqa: F401 (re-export)


class MH(MHList):
    def __init__(self, popt_handler):
        logger.info("MH: Init")
        self._mh_inp_buffer = ListBuffer()
        self.port_statistic = PortStatistic()
        super().__init__(popt_handler)
        ##################
        # Connection History / Logbook
        logger.info("MH: loading Conn-History Data")
        self._conn_hist = POPT_CFG.get_conn_hist()
        ##################
        # Pacman/Netplan Data
        self._path_ch_data = LockedDict()
        self._path_data    = LockedDict()
        self._load_path_data()
        logger.info("MH: Init Complete")

    def set_DB(self, sql_db):
        """ called fm PoPTCore """
        self.port_statistic.set_DB(sql_db)
        logger.info("MH: SQL-DB set")

    #########################
    # Frame input
    def mh_input(self, ax25frame_conf, port_id: int, tx: bool, primary_port_id=-1, copy: bool = False):
        """ Main Input from ax25Port.gui_monitor() (port threads).
        copy: second copy of a frame a port group already received on another port (DEV-AX25 D0/B5):
        counted in the port statistic (it was on this channel), not in the MH """
        if tx:
            return
        try:
            self.count_port_bytes(port_id, len(ax25frame_conf.get('ax25_raw', b'') or b''), tx=False)
        except AttributeError:
            pass
        self._mh_inp_buffer.buffer_write({
            'ax_frame': ax25frame_conf,
            'port_id': int(port_id),
            'primary_port_id': int(primary_port_id),
            'tx': bool(tx),
            'copy': bool(copy),
        })

    def mh_task(self):  # TASKER
        """ Called fm core tasker. Skips the round if save_mh_data() holds the lock. """
        self.dx_alarm_timeout_task()
        if self._mh_inp_buffer.is_empty:
            return False
        if not self._lock.acquire(blocking=False):
            logger.debug('MH: Task, waiting for Lock')
            return False
        try:
            while not self._mh_inp_buffer.is_empty:
                el = self._mh_inp_buffer.buffer_read
                if el.get('tx', False):
                    continue
                self.port_statistic.add_frame(el.get('port_id', 0), el['ax_frame'])
                if el.get('copy'):
                    continue                # port group copy: channel load only, no MH counts / last port
                try:
                    self.process_frame(el)
                except Exception:
                    logger.exception(f"MH: frame processing failed: "
                                     f"{el['ax_frame'].get('uid', '')} port {el.get('port_id')}")
        finally:
            self._lock.release()
        return True

    #########################
    # Port statistic (delegation, historic method names)
    def save_PortStat(self):
        self.port_statistic.save()

    def PortStat_get_data_by_port(self, port_id: int):
        return self.port_statistic.get_data_by_port(port_id)

    def PortStat_get_data_by_port_range(self, port_id: int, since_dt: datetime, to_dt: datetime = None):
        return self.port_statistic.get_data_by_port_range(port_id, since_dt, to_dt)

    def PortStat_reset(self):
        self.port_statistic.reset()

    def count_port_bytes(self, port_id: int, size: int, tx: bool):
        self.port_statistic.count_port_bytes(port_id, size, tx)

    def get_port_byte_counters(self) -> dict:
        return self.port_statistic.get_port_byte_counters()

    def get_bandwidth(self, port_id, baud=1200):
        return self.port_statistic.get_bandwidth(port_id, baud)

    #########################
    # Connection History
    def add_conn_hist(self, his_ent: dict):
        self._conn_hist.append(his_ent)

    def get_conn_hist(self):
        return list(self._conn_hist)

    def reset_conn_hist(self):
        self._conn_hist = []

    def save_conn_hist(self):
        POPT_CFG.set_conn_hist(self._conn_hist)

    #########################
    # Pacman/Netplan
    def _load_path_data(self):
        logger.info("MH: loading Pacman Data")
        for ch_id, ch_data in POPT_CFG.get_pacman_data().items():
            try:
                path_data, last_hop, seed = ch_data
                self._path_ch_data[ch_id] = path_data, 'HOME', seed
            except ValueError:
                pass
        logger.info("MH: loading Netplan Data")
        for node, path_data in POPT_CFG.get_netplan_data().items():
            self._path_data[node] = path_data

    def save_pacman_data(self):
        logger.info('MH: Save Pacman Data')
        POPT_CFG.set_pacman_data(dict(self._path_ch_data))

    def save_netplan_data(self):
        logger.info('MH: Save Netplan Data')
        POPT_CFG.set_netplan_data(dict(self._path_data))

    def reset_pacman_data(self):
        self._path_data = LockedDict()

    def reset_pacman_ch_data(self, ch_id: int):
        self._path_ch_data[ch_id] = ({}, 'HOME', int(random.randint(1, 10000)))

    def pacman_new_ch_seed_(self, ch_id: int):
        path_data, last_hop, seed = self.get_pacman_ch_data(ch_id)
        seed = random.randint(1, 10000)
        self._path_ch_data[ch_id] = dict(path_data), str(last_hop), int(seed)

    def get_pacman_ch_data(self, ch_id: int):
        return tuple(self._path_ch_data.get(ch_id, ({}, 'HOME', int(random.randint(1, 10000)))))

    def get_netplan_data(self):
        return copy.deepcopy(dict(self._path_data))

    def set_pacman_ch_data(self, ch_id: int, data: tuple, port_id: int or None = None):
        self._path_ch_data[ch_id] = data
        # NetPlan Data
        if port_id is None:
            return
        node_tab: dict = data[0]
        for node, path in node_tab.items():
            old_data: list = self._path_data.get(port_id, {}).get(node, [])
            if path not in old_data:
                old_data.append(path)
                if port_id not in self._path_data:
                    self._path_data[port_id] = {}
                self._path_data[port_id][node] = old_data
