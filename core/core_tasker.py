import logging
import threading
import time

from cfg.constant import GUI_TASKER_TIME_D_UNTIL_BURN
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer
from fnc.one_wire_fnc import oneWire_task, is_1wire_device


class PoPTCoreTasker:
    def __init__(self, popt_handler, gui_app=True):
        logger.info("Core-Tasker: Init")
        self._popt_handler     = popt_handler
        self._gpio             = lambda : popt_handler.get_GPIO()
        self._mh               = lambda : popt_handler.get_MH
        self._bbs              = lambda : popt_handler.get_bbs()
        self._aprs_ais         = lambda : popt_handler.get_aprs_ais()
        self._sound            = lambda : popt_handler.get_sound_modul()
        self._scheduled_tasker = lambda : popt_handler.get_scheduled_tasker()
        self._thread_manager   = lambda : popt_handler.thread_manager
        self._cliMon_manager   = lambda : popt_handler.CliMonManager
        """"""
        self._is_running       = lambda : popt_handler.is_running
        """"""
        self._tasker_th: threading.Thread or None = None  # Non GUI Main Thread
        """"""
        self._1wire_timer       = time.time() + 10  # + 10 Sec, give some time to Init the rest
        self._task_timer_05sec  = time.time() + 0.5
        self._task_timer_1sec   = time.time() + 1
        self._task_timer_2sec   = time.time() + 2
        self._task_timer_30sec  = time.time() + 30
        """Autosave"""
        guiCfg = POPT_CFG.load_guiPARM_main()
        self._parm_save_data_task_timer = guiCfg.get('param_autosave', 60)  # min
        self._get_save_data_task_timer  = lambda: time.time() + self._parm_save_data_task_timer * 60
        self._save_data_task_timer      = self._get_save_data_task_timer()

        self._tasker_q = ListBuffer()     # must exist before the non-GUI tasker thread starts
        """"""
        if not gui_app:
            self._init_PH_tasker()

    # ===================================
    # No GUI Loop/Thread
    def _init_PH_tasker(self):
        self._tasker_th    = threading.Thread(target=self._tasker, name='core_tasker')
        self._tasker_th.start()

    def _tasker(self):
        while self._is_running():
            try:
                self.popt_core_task()
            except Exception as ex:
                # without GUI this thread is the core's main loop: never let it die on one task
                log_throttled(logger, logging.ERROR, 'core_tasker_exc',
                              f"Core-Tasker: task failed: {ex!r}", exc_info=True)
            if not self._is_running():
                return
            time.sleep(0.25)

    def stop(self, timeout=5.0):
        """ Joins the own tasker thread (no GUI). is_running must be False already """
        th = self._tasker_th
        if th is None or th is threading.current_thread():
            return True
        th.join(timeout=timeout)
        if th.is_alive():
            logger.error(f"Core-Tasker: thread did not end within {timeout} s")
            return False
        logger.info("Core-Tasker: thread ended")
        return True

    # ===================================
    # Main Tasker
    def popt_core_task(self):
        if not self._is_running():
            self._tasker_q = ListBuffer()
            return
        if self._tasker_q.length > 15:
            log_throttled(logger, logging.WARNING, 'core_tasker_q',
                          f"Core-Tasker: task queue backlog, {self._tasker_q.length} tasks waiting")
        start_timer = time.time()
        self._prio_task()
        self._05sec_task()
        self._1sec_task()
        self._2sec_task()
        self._30sec_task()
        t_delta = time.time() - start_timer
        n   = 0
        fnc = None
        while not self._tasker_q.is_empty and t_delta < GUI_TASKER_TIME_D_UNTIL_BURN:
            fnc = self._tasker_q.buffer_read
            if callable(fnc):
                fnc()
            n += 1
            t_delta = time.time() - start_timer

        if t_delta >= GUI_TASKER_TIME_D_UNTIL_BURN:
            log_throttled(logger, logging.WARNING, 'core_tasker_overload',
                          f"Core-Tasker: overload, loop took {round(t_delta, 2)} s, "
                          f"last task={getattr(fnc, '__name__', fnc)}, done={n}, still queued={self._tasker_q.length}")

    # ===================================
    def _prio_task(self):
        """ 0.1 Sec (Mainloop Speed) """
        self._add_task_to_q(self._bbs().tasker)           # bbs.tasker-q
        self._add_task_to_q(self._gpio_tasker_q)          # tasker-q
        self._add_task_to_q(self._sound().sound_tasker)   # tasker-q (Threads)

    def _05sec_task(self):
        """ 0.5 Sec """
        if time.time() > self._task_timer_05sec:
            """"""
            self._add_task_to_q(self._Sched_task)
            self._add_task_to_q(self._aprs_task)
            self._add_task_to_q(self._popt_handler.pipe_manager.pipeTool_task)
            self._add_task_to_q(self._gpio_task)
            self._add_task_to_q(self._routing_task)
            self._add_task_to_q(self._popt_handler.qso_drain_task)
            """"""
            self._task_timer_05sec = time.time() + 0.5
            return True
        return False

    def _1sec_task(self):
        """ 1 Sec """
        if time.time() > self._task_timer_1sec:
            """"""
            self._add_task_to_q(self._port_watchdog_task)
            self._add_task_to_q(self._mh_task)
            self._add_task_to_q(self._tasker_1wire)
            self._add_task_to_q(self._popt_handler.update_remote_monitor_task)
            self._add_task_to_q(self._CliMon_manager_task)
            self._add_task_to_q(self._converse_task)
            """"""
            self._task_timer_1sec = time.time() + 1
            return True
        return False

    def _2sec_task(self):
        """ 2 Sec """
        if time.time() > self._task_timer_2sec:
            """BBS"""
            self._add_task_to_q(self._bbs().main_cron)
            """AutoSave"""
            self._add_task_to_q(self._save_all_data_task)
            """"""
            self._task_timer_2sec = time.time() + 2
            return True
        return False

    def _30sec_task(self):
        """ 30 Sec """
        if time.time() > self._task_timer_30sec:
            # self._update_remote_monitor_batch_task()
            """"""
            self._add_task_to_q(self._thread_manager().thread_GC_cleanup_task)
            self._add_task_to_q(self._popt_handler.mon_drop_report_task)
            self._add_task_to_q(self._popt_handler.db_nightjob_task)
            """"""
            self._task_timer_30sec = time.time() + 30
            return True
        return False
    # ===================================
    # Tasker Q
    def _add_task_to_q(self, fnc):
        if fnc in self._tasker_q.buffer_get:
            name = getattr(fnc, '__name__', str(fnc))
            log_throttled(logger, logging.WARNING, ('core_tasker_dup', name),
                          f"Core-Tasker: task '{name}' still queued, not added again")
            return
        self._tasker_q.buffer_write(fnc)
    # ===================================
    def _save_all_data_task(self):
        if not self._save_data_task_timer:
            return
        if time.time() < self._save_data_task_timer:
            return
        logger.info("Core-Tasker: Autosave all Data")
        self._popt_handler.save_popt_data()
        self.set_parm_autosave()

    def set_parm_autosave(self):
        guiCfg = POPT_CFG.load_guiPARM_main()
        self._parm_save_data_task_timer = guiCfg.get('param_autosave', 60)
        self._save_data_task_timer = self._get_save_data_task_timer()

    #######################################################################
    # Port Watchdog
    def _port_watchdog_task(self):
        for port_id, port in dict(self._popt_handler.get_all_ports()).items():
            if hasattr(port, 'get_watchdog_timer'):
                wd_timer = time.time() - port.get_watchdog_timer()
                if wd_timer > 10:
                    if hasattr(port, 'reset_watchdog_timer'):
                        port.reset_watchdog_timer()
                    log_throttled(logger, logging.WARNING, ('port_watchdog', port_id),
                                  f"Port {port_id} ({getattr(port, 'portname', '')}): watchdog, "
                                  f"port loop silent for {round(wd_timer)} s")
                    #logger.info(f"Try to reinit Port {port_id}")
                    #threading.Thread(target=self.reinit_port, args=(port_id, )).start()
    #######################################################################
    # Scheduled Tasks
    def _routing_task(self):
        """ Routing: L2 interlink (dis)connects and NET/ROM L4 session CLI cron (core thread) """
        engine = self._popt_handler.get_routing_engine()
        if engine is not None:
            engine.core_task()

    def _Sched_task(self):
        scheduled_tasker = self._scheduled_tasker()
        if hasattr(scheduled_tasker, 'tasker'):
            # Scheduler & AutoConn Tasker
            scheduled_tasker.tasker()
    #######################################################################
    # APRS
    def _aprs_task(self):
        aprs_ais = self._aprs_ais()
        if hasattr(aprs_ais, 'task'):
            return aprs_ais.task()
        return False
    #######################################################################
    # MH
    def _mh_task(self):
        return self._mh().mh_task()
    #######################################################################
    # GPIO
    def _gpio_task(self):
        gpio = self._gpio()
        if hasattr(gpio, 'gpio_tasker'):
            gpio.gpio_tasker()
            return
        return

    def _gpio_tasker_q(self):
        gpio = self._gpio()
        if hasattr(gpio, 'gpio_tasker_q'):
            return gpio.gpio_tasker_q()
        return False
    ##############################################################
    def _converse_task(self):
        """ Converse: PING/timeouts and dialing of host links (DEV-Converse) """
        converse = self._popt_handler.get_loConverse()
        if hasattr(converse, 'tick'):
            converse.tick()

    def _CliMon_manager_task(self):
        cliMon_manager = self._cliMon_manager()
        if hasattr(cliMon_manager, 'tasker'):
            cliMon_manager.tasker()

    ##############################################################
    # 1Wire TextVars
    def _tasker_1wire(self):
        if time.time() < self._1wire_timer:
            return
        if not is_1wire_device():
            self._1wire_timer = time.time() + 600
            return
        sensor_cfg = POPT_CFG.get_1wire_sensor_cfg()
        if not sensor_cfg:
            self._1wire_timer = time.time() + 30
            return
        th_name = "oneWire_task"
        if not self._thread_manager().is_alive_thread(th_name):
            update_1wire_th = threading.Thread(target=oneWire_task, name=th_name)
            self._thread_manager().add_thread(update_1wire_th)
            self._1wire_timer = time.time() + POPT_CFG.get_1wire_loop_timer()

