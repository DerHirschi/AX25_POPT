import logging
import threading
import time

from cfg.constant import TASK_TYP_FWD, TASK_TYP_BEACON, TASK_TYP_MAIL, TASK_TYP_APRS_BEACON
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from schedule.tasks.APRSbeaconTask import APRSbeaconTask
from schedule.tasks.AutoConnTask import AutoConnTask
from schedule.popt_sched import PoPTSchedule
from schedule.tasks.BeaconTask import BeaconTask


class PoPTSchedule_Tasker:
    def __init__(self, port_handler):
        logger.info("Sched-Tasker: Init")
        self._port_handler = port_handler
        self._scheduled_tasks = {
            TASK_TYP_FWD:           self._start_AutoConnTask,
            TASK_TYP_BEACON:        self._start_BeaconTask,
            TASK_TYP_MAIL:          self._start_SchedMail_Task,
            TASK_TYP_APRS_BEACON:   self._start_aprs_BeaconTask,
        }
        # S-01: the queue is changed from other threads (settings in the GUI, PRP admin, wizard,
        # APRS reinit) while the core tasker runs it. Every change and every read goes through
        # this lock; the tasks themselves run on a copy, outside the lock.
        self._q_lock            = threading.RLock()
        self._scheduled_tasks_q = []
        self.auto_connections   = {}      # [AutoConnTask()]
        self._task_timer_1sec   = time.time() + 1
        self._init_beacon_tasks()
        self._init_aprs_beacon_tasks()

    def tasker(self):
        """ 0.5 Sek called fm Porthandler Loop """
        self._05_sec_tasker()
        self._1_sec_tasker()

    def _05_sec_tasker(self):
        self._AutoConn_tasker()     # TODO ? Maybe move to Porthandler Loop

    def _1_sec_tasker(self):
        if time.time() > self._task_timer_1sec:
            self._task_timer_1sec = time.time() + 1         # H3: set before the run, an error does not repeat every tick
            try:
                self._scheduler_task()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, 'sched_tasker_run', f"Sched-Tasker: {ex!r}", exc_info=True)

    @staticmethod
    def _task_name(conf: dict) -> str:
        conf = conf if isinstance(conf, dict) else {}
        return (f"{conf.get('task_typ', '?')} {conf.get('own_call', '')}>{conf.get('dest_call', '')} "
                f"port {conf.get('port_id', '?')}")

    #################################
    # scheduled Tasks
    #
    def _tasks_snapshot(self):
        with self._q_lock:
            return list(self._scheduled_tasks_q)

    def _scheduler_task(self):
        """ H3: every task alone; one that raises is logged (throttled per task) and the others run """
        for task in self._tasks_snapshot():
            try:
                task_fnc = self._scheduled_tasks.get(task[1].get('task_typ', ''), None)
                if callable(task_fnc):
                    task_fnc(task[1], task[0])
            except Exception as ex:
                name = self._task_name(task[1] if len(task) > 1 else None)
                log_throttled(logger, logging.ERROR, ('sched_task', name),
                              f"Sched-Tasker: task {name} failed: {ex!r}", exc_info=True)

    ####################################
    # DX mode (PRIO 53, E2, planung/AUTOMATION/SKIZZE_DXMODUS.md version 2)
    def _dx_blocked(self, port_ids) -> set:
        """ the ports of port_ids on which the DX mode holds beacons back: dx.beacons_quiet(port) (DEV-Core
        b761daf2: set only with dx_mode_cfg beacons_off); an older core without it: is_active(port) and
        cfg() beacons_off. Empty without a DX mode in this core. Asked only AFTER is_schedule(): the run is
        used up, so a beacon is skipped and not sent again when DX ends (no burst). """
        try:
            dx = getattr(getattr(self._port_handler, 'api', None), 'get_dx_mode', lambda: None)()
            if dx is None:
                return set()
            quiet = getattr(dx, 'beacons_quiet', None)
            if callable(quiet):
                return {p for p in port_ids if quiet(p) is True}            # bool by contract
            blocked = {p for p in port_ids if dx.is_active(p) is True}
            if blocked and dx.cfg().get('beacons_off', True) is False:
                return set()
            return blocked
        except Exception as ex:             # a broken DX mode must not stop the beacons
            log_throttled(logger, logging.ERROR, 'sched_dx_mode', f"Sched-Tasker: DX mode query: {ex!r}")
            return set()

    ####################################
    # Auto Connection Tasker
    def _start_AutoConnTask(self, conf, sched_conf=None):
        if self._is_AutoConn_maxConn(conf):
            return None
        k = conf.get('dest_call', '')
        if not k:
            return None
        if k in self.auto_connections.keys():
            return None
        if sched_conf:
            if not sched_conf.is_schedule():
                return None
        autoConn = AutoConnTask(self._port_handler, conf)
        if autoConn.state_id and not autoConn.e:
            self.auto_connections[k] = autoConn
            return autoConn
        del autoConn
        return None

    def _AutoConn_tasker(self):
        """ H3: every auto connection alone; one whose crone() raises is logged and dropped """
        for k in list(self.auto_connections.keys()):
            conn = self.auto_connections.get(k)
            if conn is None:
                continue
            try:
                alive = conn.crone()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sched_autoconn', k),
                              f"Sched-Tasker: auto connection to {k} failed, dropped: {ex!r}", exc_info=True)
                alive = False
            if not alive:
                logger.debug(f"_AutoConn_tasker del: {k}")
                self.auto_connections.pop(k, None)

    def _is_AutoConn_maxConn(self, autoconn_cfg):
        max_conn = autoconn_cfg.get('max_conn', 0)
        if not max_conn:
            return False
        conn_k = autoconn_cfg.get('dest_call', '')
        n_conn = list(self.auto_connections.keys()).count(conn_k)
        if n_conn >= max_conn:
            return True
        return False

    ####################################
    # Beacon Tasker
    def reinit_beacon_tasks(self):
        self._replace_tasks_by_typ(TASK_TYP_BEACON, self._init_beacon_tasks)

    def _init_beacon_tasks(self):
        beacons_cfg = POPT_CFG.get_Beacon_tasks()
        for beacon in beacons_cfg:
            sched_cfg = beacon.get('scheduler_cfg', None)
            if sched_cfg:
                self.insert_scheduler_Task(sched_cfg, beacon)

    def _start_BeaconTask(self, conf, sched_conf=None):
        is_glb_beacon = POPT_CFG.get_guiPARM_main_param_by_key('gui_cfg_beacon')
        if not is_glb_beacon:
            return
        if not conf.get('is_enabled', False):
            return
        if conf.get('own_call', 'NOCALL') == 'NOCALL':
            return
        if not conf.get('dest_call', ''):
            return
        if sched_conf:
            if not sched_conf.is_schedule():
                return
        if self._dx_blocked([conf.get('port_id')]):
            logger.debug(f"Sched-Tasker: beacon {conf.get('own_call')}>{conf.get('dest_call')} "
                         f"port {conf.get('port_id')} skipped (DX mode)")
            return
        beacon = BeaconTask(self._port_handler, conf)
        beacon.send_it()

    ####################################
    # APRS Beacon Tasker
    def reinit_aprs_beacon_tasks(self):
        self._replace_tasks_by_typ(TASK_TYP_APRS_BEACON, self._init_aprs_beacon_tasks)

    def _init_aprs_beacon_tasks(self):
        beacons_cfgs: dict = POPT_CFG.get_APRS_beacon_cfg()
        for from_call, beacon_cfg in beacons_cfgs.items():
            sched_cfg = beacon_cfg.get('be_scheduler_cfg', None)
            beacon_cfg['task_typ'] = TASK_TYP_APRS_BEACON
            if sched_cfg:
                self.insert_scheduler_Task(sched_cfg, beacon_cfg)

    def _start_aprs_BeaconTask(self, conf, sched_conf=None):
        if not conf.get('be_enabled', False):
            return
        if conf.get('be_from', 'NOCALL') == 'NOCALL':
            return
        if not conf.get('be_ports', []):
            return
        if sched_conf:
            if not sched_conf.is_schedule():

                return
        dx_ports = self._dx_blocked(conf.get('be_ports', []))
        if dx_ports:                        # X4: only on the ports without DX
            ports = [p for p in conf.get('be_ports', []) if p not in dx_ports]
            if not ports:
                logger.debug(f"Sched-Tasker: APRS beacon {conf.get('be_from')} skipped (DX mode)")
                return
            conf = dict(conf, be_ports=ports)
        beacon = APRSbeaconTask(self._port_handler, conf)
        beacon.send_it()

    ####################################
    # BBS/PMS Scheduled-Mail Tasker
    def reinit_SchedMail_tasks(self):
        self._replace_tasks_by_typ(TASK_TYP_MAIL, self.init_SchedMail_tasks)

    def init_SchedMail_tasks(self):
        autoMail_tasks: list = POPT_CFG.get_BBS_AutoMail_cfg()
        for task in autoMail_tasks:
            sched_cfg = task.get('scheduler_cfg', None)
            if sched_cfg:
                self.insert_scheduler_Task(sched_cfg, task)

    def _start_SchedMail_Task(self, conf, sched_conf=None):
        #if not conf.get('is_enabled', False):
        #    return None
        if sched_conf:
            if not sched_conf.is_schedule():
                return
        bbs = self._port_handler.get_bbs()
        if hasattr(bbs, 'send_scheduled_mail'):
            bbs.send_scheduled_mail(conf=conf)

    ####################################
    # Scheduler Q
    def insert_scheduler_Task(self, sched_cfg, conf: dict):
        """
        :param sched_cfg:
        :param conf: {}  # PMS
            'task_typ': 'PMS',
            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'axip_add': ('', 0),

            conf = {}   # BEACON
            'task_typ': 'BEACON',
            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'text': b'TEST',
            'cmd_poll': (False, False),
            'pid': 0xF0


        """
        poptSched = PoPTSchedule(sched_cfg)
        with self._q_lock:
            self._scheduled_tasks_q.append(
                (poptSched, conf)
            )

    def _replace_tasks_by_typ(self, typ: str, init_fnc):
        """ reinit of one type as one step under the lock: the core tasker never sees the type
        half deleted or half built (S-01) """
        with self._q_lock:
            self.del_scheduler_Task_by_Typ(typ)
            init_fnc()

    def del_scheduler_Task(self, conf):
        """
        :param conf: {}
            'task_typ': 'PMS',
            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'axip_add': ('', 0),

        """

        with self._q_lock:
            for task in list(self._scheduled_tasks_q):
                if task[1] == conf:
                    self._scheduled_tasks_q.remove(task)
                    return
    
    def del_scheduler_Task_by_Typ(self, typ: str):
        if not typ:
            return
        with self._q_lock:
            self._scheduled_tasks_q = [task for task in self._scheduled_tasks_q
                                       if task[1].get('task_typ', '') != typ]

    def start_scheduler_Task_manual(self, conf):
        """
        :param conf: {}
            'task_typ': 'PMS',
            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'axip_add': ('', 0),

        """

        for task in self._tasks_snapshot():
            if task[1] == conf:
                if hasattr(task[0], 'manual_trigger'):
                    task[0].manual_trigger()
                # S-04: start the task of its own type (before: always AutoConnect)
                typ = task[1].get('task_typ', '')
                task_fnc = self._scheduled_tasks.get(typ, None)
                if not callable(task_fnc):
                    logger.error(f"Sched-Tasker: manual start, unknown task type {typ!r}")
                    return None
                return task_fnc(task[1])
        return None
