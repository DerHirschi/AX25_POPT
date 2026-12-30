import logging
import threading
import time

from cfg.constant import GUI_TASKER_TIME_D_UNTIL_BURN
from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
from cfg.popt_config import POPT_CFG
from classes.CLbuffers import ListBuffer

DUP_NAMES_SHOWN = 8     # task names in the 'still queued' summary line


def task_name(fnc) -> str:
    """ 'BBS.tasker', '_routing_task', ... for log lines """
    return str(getattr(fnc, '__qualname__', None) or getattr(fnc, '__name__', None) or repr(fnc))


ROUND_PAUSE_S = 0.25    # s between two rounds of the own tasker thread (no GUI)
UI_WAKES_PER_PAUSE = 20 # TB-FG-3: at most this many UI-only rounds in one pause (a flood of jobs: then the next round)
TICK_MAX_AGE = 2.0      # s: is_ticking() - GUI loop 0.1 s, own thread 0.25 s, plus slow rounds
AUTOSAVE_RETRY_S = 300  # s: a failed autosave is tried again after at most this time (full disk: not every 2 s)


def autosave_minutes(param) -> float:
    """ minutes between two autosaves: the GUI's param_autosave (0 or no number: off); while the SD mode is active
        at least its autosave_min (PRIO 164 S4, 240 min from the factory; a larger param_autosave stays) """
    try:
        minutes = float(param or 0)
    except (TypeError, ValueError):
        minutes = 0.0
    if minutes <= 0:
        return 0.0
    try:
        from cfg import sd_mode
        sd = sd_mode.effective('autosave_min')
    except Exception:       # noqa: BLE001 - the GUI's value as before
        sd = None
    return max(minutes, float(sd)) if sd else minutes


class PoPTCoreTasker:
    _dup_round = None       # see __init__ (class defaults: tests build the tasker with __new__)
    _overloaded = False
    _rounds = 0             # rounds run since the start (the first one does the first-time init of its tasks)
    _slowest = (0.0, '')    # (seconds, name) of the slowest task of the current round
    _own_halt = None        # R81 (start_own / stop_own), made in __init__
    _own_gone = False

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
        # R81 'close the GUI only' (PLAN-HEADLESS>CORE-42): the beat goes to an own thread and back (start_own,
        # stop_own). The halt ends only that thread; is_running stays. _own_lock decides it against the thread's
        # own end: a stop_own that times out never leaves the core without a beat
        self._own_halt = threading.Event()
        self._own_lock = threading.Lock()
        self._own_fast = None             # ui_jobs.on_fast before start_own (restored by stop_own)
        """"""
        self._task_timer_05sec  = time.monotonic() + 0.5
        self._task_timer_1sec   = time.monotonic() + 1
        self._task_timer_2sec   = time.monotonic() + 2
        self._task_timer_10sec  = time.monotonic() + 10
        self._task_timer_30sec  = time.monotonic() + 30
        """Autosave"""
        guiCfg = POPT_CFG.load_guiPARM_main()
        self._parm_save_data_task_timer = guiCfg.get('param_autosave', 60)  # min
        # monotonic deadline (an NTP step back held the autosave for as long, B-hunt 22.12.); 0 = off
        self._get_save_data_task_timer  = self._next_autosave
        self._save_data_task_timer      = self._get_save_data_task_timer()
        self._autosave_last             = None      # (ts, 'ok'|'error', reason) for plan_status()

        self._tasker_q = ListBuffer()     # must exist before the non-GUI tasker thread starts
        self._last_tick     = None        # monotonic time of the last popt_core_task() run (is_ticking)
        self._routing_wake  = False       # wake_routing(): run the routing task in the next round
        self._ui_wake       = threading.Event()     # wake_ui(): a UI job waits (TB-FG-3, own thread only)
        self.ui_wake_rounds = 0           # UI-only rounds run on a wake-up (tests, diagnosis)
        self._station_dump  = None        # PRIO 65 D2c: core/diag/station_dump.PeriodicDump, made on first use
        self._dup_round     = None        # names of tasks found still queued while a round adds its tasks (L2)
        self._overloaded    = False       # the last round hit GUI_TASKER_TIME_D_UNTIL_BURN
        self._rounds        = 0
        self._slowest       = (0.0, '')
        """"""
        if gui_app:
            # the GUI loop runs the rounds in this thread (Tk main thread, the core is built there). Known before
            # the first round: a GUI query in the start phase ran into its own 0.5 s timeout (GUI-204, N174 R4),
            # since ui_task() sets it only from the first round on
            popt_handler.ui_tasker_thread = threading.current_thread()
        else:
            # TB-FG-3 (WEB>CORE-22): a fast UI job (query, command) wakes the tasker; before, it waited for the
            # rest of the 0.25 s pause - about 250 ms on every job, also on loopback. With GUI the Tk loop drives
            # the rounds (every GUI_TASKER_NOT_BURN_DELAY ms) and nothing is woken from other threads
            jobs = getattr(popt_handler, 'ui_jobs', None)
            if jobs is not None and hasattr(jobs, 'on_fast'):
                jobs.on_fast = self.wake_ui
            self._init_PH_tasker()

    # ===================================
    # No GUI Loop/Thread
    def _init_PH_tasker(self):
        self._tasker_th    = threading.Thread(target=self._tasker, name='core_tasker')
        self._tasker_th.start()

    def _tasker(self):
        while self._is_running():
            if self._own_halted():
                return
            try:
                self.popt_core_task()
            except Exception as ex:
                # without GUI this thread is the core's main loop: never let it die on one task
                log_throttled(logger, logging.ERROR, 'core_tasker_round_exc',
                              f"Core-Tasker: round failed: {ex!r}", exc_info=True)
            if not self._is_running() or self._own_halted():
                return
            self._pause(ROUND_PAUSE_S)

    def _own_halted_soon(self) -> bool:
        halt = self._own_halt
        return halt is not None and halt.is_set()

    def _own_halted(self) -> bool:
        """ the own thread asks whether it ends now (stop_own); decided under _own_lock - once it said True, it
        ends and stop_own knows it """
        halt = self._own_halt
        if halt is None or not halt.is_set():
            return False
        with self._own_lock:
            if not halt.is_set():
                return False
            self._own_gone = True
            return True

    # ===================================
    # R81: the beat without the GUI and back (PLAN-HEADLESS>CORE-42, 'close the GUI only')
    def own_running(self) -> bool:
        th = self._tasker_th
        return th is not None and th.is_alive()

    def start_own(self) -> bool:
        """ the GUI loop ended (the window is gone, the core runs on): the rounds go on in an own thread, as
        without GUI (fast UI jobs wake it). Idempotent: a running own thread stays. True: it runs """
        if not self._is_running():
            return False
        with self._own_lock:
            if self.own_running():
                return True
            self._own_halt.clear()
            self._own_gone = False
            jobs = getattr(self._popt_handler, 'ui_jobs', None)
            if jobs is not None and hasattr(jobs, 'on_fast'):
                self._own_fast = jobs.on_fast
                jobs.on_fast = self.wake_ui
            th = threading.Thread(target=self._tasker, name='core_tasker')
            self._tasker_th = th
            self._popt_handler.ui_tasker_thread = th     # job queries know their thread before the first round
            th.start()
        logger.info('Core-Tasker: the core beats in its own thread (GUI closed)')
        return True

    def stop_own(self, timeout=5.0) -> bool:
        """ the GUI comes back: the own thread ends after its round, the rounds are the calling (Tk) thread's
        again. True: no own thread runs (also when none ran). False: its round did not end within timeout - it
        goes on beating, the caller does not build the GUI (never two beats at once) """
        th = self._tasker_th
        if th is None or not th.is_alive():
            self._took_back(None)
            return True
        if th is threading.current_thread():
            return False
        self._own_halt.set()
        self._ui_wake.set()                 # out of its pause now
        th.join(timeout=timeout)
        if th.is_alive():
            with self._own_lock:
                if not getattr(self, '_own_gone', False):
                    self._own_halt.clear()  # not decided yet: it beats on
                    logger.warning(f'Core-Tasker: own thread still in its round after {timeout} s - '
                                   f'the GUI is not started now')
                    return False
            th.join(timeout=timeout)        # it decided to end: only the last lines are left
            if th.is_alive():
                return False
        self._took_back(th)
        return True

    def _took_back(self, th):
        with self._own_lock:
            if th is not None and self._tasker_th is th:
                self._tasker_th = None
            self._own_halt.clear()
            jobs = getattr(self._popt_handler, 'ui_jobs', None)
            if th is not None and jobs is not None and hasattr(jobs, 'on_fast'):
                jobs.on_fast = self._own_fast
            self._own_fast = None
        if th is not None:
            self._popt_handler.ui_tasker_thread = threading.current_thread()
            logger.info('Core-Tasker: the GUI beats the core again')

    def _pause(self, pause_s):
        """ TB-FG-3: the pause between two rounds. A wake-up (wake_ui) runs only ui_task at once (events,
        snapshots, fast UI jobs), then the rest of the pause is waited: the next full round comes at the same time as
        without wake-ups, the other tasks keep their beat and never run twice. At most UI_WAKES_PER_PAUSE UI rounds
        per pause; after them the pause ends without more of them (the jobs run in the next round). """
        end = time.monotonic() + pause_s
        wakes = 0
        while True:
            left = end - time.monotonic()
            if left <= 0:
                return
            if not self._ui_wake.wait(left):
                return
            self._ui_wake.clear()       # before the run: a job queued while it runs wakes it again
            if not self._is_running() or self._own_halted_soon():
                return
            if wakes >= UI_WAKES_PER_PAUSE:
                time.sleep(max(0.0, end - time.monotonic()))
                return
            wakes += 1
            self.ui_wake_rounds += 1
            ui_task = getattr(self._popt_handler, 'ui_task', None)
            if ui_task is not None:
                self._run_task(ui_task)

    def wake_ui(self):
        """ any thread: a fast UI job waits - the own tasker thread runs ui_task now instead of after its pause.
        Only an Event; never blocks """
        self._ui_wake.set()

    def stop(self, timeout=5.0):
        """ Joins the own tasker thread (no GUI). is_running must be False already """
        watch = getattr(self, '_stall', None)
        self._stall_off = True
        if watch is not None:
            watch.stop()
        wake = getattr(self, '_ui_wake', None)
        if wake is not None:
            wake.set()                  # out of the pause now (is_running is False: no UI round runs)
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
    # State / wake-up for other threads (DEV-NetRom D6/S1)
    def is_ticking(self, max_age=TICK_MAX_AGE) -> bool:
        """ True while popt_core_task() still runs: PoPT runs and the last round is at most max_age s ago.
        False at GUI exit (the GUI loop no longer drives the core), after stop() and before the first round:
        work queued for the tasker would not be done, the caller does it itself. Any thread. """
        last = self._last_tick
        return bool(self._is_running()) and last is not None and time.monotonic() - last <= max_age

    def wake_routing(self):
        """ Any thread: the routing task (engine.core_task) runs in the next round instead of
        within 0.5 s. Only a flag; never blocks. """
        self._routing_wake = True

    # ===================================
    # Main Tasker
    def popt_core_task(self):
        if not self._is_running():
            self._tasker_q = ListBuffer()
            return
        self._last_tick = time.monotonic()
        if self._tasker_q.length > 15:
            log_throttled(logger, logging.WARNING, 'core_tasker_q',
                          f"Core-Tasker: task queue backlog, {self._tasker_q.length} tasks waiting")
        start_timer = time.monotonic()
        # every step on its own: one failing step must not cost the others their round (CLEANUP>CORE-7 M1)
        self._dup_round = []
        self._rounds += 1
        self._slowest = (0.0, '')
        try:
            self._run_timed(self._prio_task)
            self._run_timed(self._05sec_task)
            self._run_timed(self._1sec_task)
            self._run_timed(self._2sec_task)
            self._run_timed(self._10sec_task)
            self._run_timed(self._30sec_task)
            if self._routing_wake:
                # after the timed tasks: the 0.5 s tick may have queued the routing task in this round
                # already - then nothing to add and no "still queued" warning (R32, DEV-NetRom). A task
                # left over from an overloaded round is still reported by the tick.
                self._routing_wake = False
                if self._routing_task not in self._tasker_q.buffer_get:
                    self._tasker_q.buffer_write(self._routing_task)
        finally:
            dups, self._dup_round = self._dup_round, None
        if dups:
            self._report_dups(dups)
        t_delta = time.monotonic() - start_timer
        n   = 0
        fnc = None
        while not self._tasker_q.is_empty and t_delta < GUI_TASKER_TIME_D_UNTIL_BURN:
            fnc = self._tasker_q.buffer_read
            if callable(fnc):
                self._run_timed(fnc)
            n += 1
            t_delta = time.monotonic() - start_timer

        self._overloaded = t_delta >= GUI_TASKER_TIME_D_UNTIL_BURN
        if self._overloaded:
            # LOGS>CORE-9: name the slowest task of the round, not the one that happened to run last. The first
            # round after the start does the first-time init of many tasks: INFO there (own throttle key, so it
            # does not hide a real overload right after it)
            first = self._rounds == 1
            slow_s, slow_name = self._slowest
            log_throttled(logger, logging.INFO if first else logging.WARNING,
                          'core_tasker_overload_first' if first else 'core_tasker_overload',
                          f"Core-Tasker: overload, loop took {round(t_delta, 2)} s, "
                          f"slowest={slow_name or '-'} {round(slow_s, 2)} s, done={n}, "
                          f"still queued={self._tasker_q.length}" + (" (first round after start)" if first else ''))

    def _run_timed(self, fnc):
        """ _run_task, and the slowest task of the round is kept for the overload line; the stall watch names
        the line a task hangs in while it still runs (live log 2.127.88) """
        t0 = time.monotonic()
        watch = self._stall_watch()
        if watch is not None:
            watch.begin(task_name(fnc))
        try:
            self._run_task(fnc)
        finally:
            if watch is not None:
                watch.end()
        dt = time.monotonic() - t0
        if dt > self._slowest[0]:
            self._slowest = (dt, task_name(fnc))

    def _stall_watch(self):
        """ the StallWatch of this tasker, made at the first task; None after stop() or if it cannot be made """
        watch = getattr(self, '_stall', None)
        if watch is None and not getattr(self, '_stall_off', False):
            try:
                from core.diag.stall_watch import StallWatch
                watch = self._stall = StallWatch()
            except Exception as ex:     # noqa: BLE001  a diagnosis must never stop the tasker
                self._stall_off = True
                logger.warning(f'Core-Tasker: stall watch not started: {ex!r}')
        return watch

    @staticmethod
    def _run_task(fnc):
        """ Runs one task; an exception is logged with the task's name (throttled per task) and the
        round goes on with the next task """
        try:
            fnc()
        except Exception as ex:
            name = task_name(fnc)
            log_throttled(logger, logging.ERROR, ('core_tasker_exc', name),
                          f"Core-Tasker: task '{name}' failed: {ex!r}", exc_info=True)

    def _peer_params_task(self):
        """ peer parameters (AX25_GEGENSTATION_PARAMETER.md 5): write the records the links handed over
            (ax25_l3/peer_params outbox) with the store of DEV-UserDB; without a store they are dropped.
            R48: normally the writer thread does it (a put_link waiting for the DB lock held this task up to
            2.26 s); here only while the writer does not run """
        from ax25.ax25_l3.peer_params import drain, pending, writer_running
        from core.stat_batch import holding
        if writer_running() or holding() or not pending():     # PRIO 164 S3: the StatBatch writes them
            return
        get_store = getattr(self._popt_handler, 'get_peer_params', None)
        drain(get_store() if callable(get_store) else None)

    # ===================================
    def _prio_task(self):
        """ 0.1 Sec (Mainloop Speed) """
        ui_task = getattr(self._popt_handler, 'ui_task', None)
        if ui_task is not None:
            self._run_task(ui_task)                       # S1: UI events and short UI jobs, every round
        self._add_task_to_q(self._bbs().tasker)           # bbs.tasker-q
        self._add_task_to_q(self._sound().sound_tasker)   # tasker-q (Threads)

    def _05sec_task(self):
        """ 0.5 Sec """
        if time.monotonic() > self._task_timer_05sec:
            """"""
            self._add_task_to_q(self._Sched_task)
            self._add_task_to_q(self._aprs_task)
            self._add_task_to_q(self._popt_handler.pipe_manager.task)
            self._add_task_to_q(self._gpio_task)
            self._add_task_to_q(self._routing_task)
            self._add_task_to_q(self._popt_handler.qso_drain_task)
            """"""
            self._task_timer_05sec = time.monotonic() + 0.5
            return True
        return False

    def _1sec_task(self):
        """ 1 Sec """
        if time.monotonic() > self._task_timer_1sec:
            """"""
            self._add_task_to_q(self._port_watchdog_task)
            self._add_task_to_q(self._channel_twins_task)
            self._add_task_to_q(self._peer_params_task)
            self._add_task_to_q(self._mh_task)
            self._add_task_to_q(self._popt_handler.update_remote_monitor_task)
            self._add_task_to_q(self._CliMon_manager_task)
            self._add_task_to_q(self._converse_task)
            self._add_task_to_q(self._prp_guard_task)
            self._add_task_to_q(self._dx_mode_task)
            self._add_task_to_q(self._station_debug_task)
            self._add_task_to_q(self._db_state_task)
            self._add_task_to_q(self._boxmail_task)
            """"""
            self._task_timer_1sec = time.monotonic() + 1
            return True
        return False

    def _2sec_task(self):
        """ 2 Sec """
        if time.monotonic() > self._task_timer_2sec:
            """BBS"""
            self._add_task_to_q(self._bbs().main_cron)
            """AutoSave"""
            self._add_task_to_q(self._save_all_data_task)
            """R44 --release-ports (only while the start block holds)"""
            self._add_task_to_q(self._release_request_task)
            """"""
            self._task_timer_2sec = time.monotonic() + 2
            return True
        return False

    def _10sec_task(self):
        """ 10 Sec """
        if time.monotonic() > self._task_timer_10sec:
            self._add_task_to_q(self._pacsat_task)
            self._add_task_to_q(self._ftp_task)
            self._add_task_to_q(self._netrom_ip_servers_task)
            self._task_timer_10sec = time.monotonic() + 10
            return True
        return False

    @staticmethod
    def _netrom_ip_servers_task():
        """ PRIO 105: the second listeners of the servers on the NET/ROM IP - switch, changed target, retry while
        popt0 is not there (core/routing/ip/ip_servers.py; never raises, nothing to do without a listener) """
        from core.routing.ip import ip_servers
        ip_servers.tick_all()

    def _pacsat_task(self):
        """ N181 (DEV-FileTransfer, B-0567): starts the PACSAT worker when a PACSAT switch is on, also on a channel
        where no PACSAT frame was heard yet (an own server). Cheap and idempotent (a config read), never raises. """
        try:
            from ax25.ax25_ft.pacsat.pb_rx import start_service
        except ImportError:
            return
        start_service(self._popt_handler)

    def _ftp_task(self):
        """ PRIO 145 (DEV-FileTransfer, ftp_ipoax25.md §2): makes the FTP servers once (the radio way's
        SecondListener('ftp') and the LAN way); switching on and off is then ip_servers.tick_all (the next task) and
        the server's own tick. Cheap and idempotent, never raises (start_service catches its own errors). """
        try:
            from ax25.ax25_ft.ftp.ftp_server import start_service
        except ImportError:
            return
        start_service(self._popt_handler)

    def _30sec_task(self):
        """ 30 Sec """
        if time.monotonic() > self._task_timer_30sec:
            # self._update_remote_monitor_batch_task()
            """"""
            self._add_task_to_q(self._thread_manager().thread_GC_cleanup_task)
            self._add_task_to_q(self._popt_handler.mon_drop_report_task)
            self._add_task_to_q(self._popt_handler.db_nightjob_task)
            self._add_task_to_q(self._station_dump_task)
            self._add_task_to_q(self._afk_task)
            """"""
            self._task_timer_30sec = time.monotonic() + 30
            return True
        return False

    @staticmethod
    def _afk_task():
        """ PRIO 184 (rest b2): the AFK text variant (core/ui_port/text_variant_port.afk_tick, never raises) """
        from core.ui_port.text_variant_port import afk_tick
        afk_tick()

    def _release_request_task(self):
        """ R44 --release-ports: popt_core.release_request_task (returns at once without the start block) """
        fnc = getattr(self._popt_handler, 'release_request_task', None)
        if callable(fnc):
            fnc()

    def _db_state_task(self):
        """ L2: a database lost in operation -> monitor line and notification (popt_core.db_state_task) """
        fnc = getattr(self._popt_handler, 'db_state_task', None)
        if callable(fnc):
            fnc()

    def _station_dump_task(self):
        """ PRIO 65 D2c (DEV-Logs): periodic station dump popt_dump.jsonl, off by default. Only checks the time
        here; the snapshot and the file run in the helper thread 'PoPT-Dump' (never in the Tk thread). """
        try:
            if self._station_dump is None:
                from core.diag.station_dump import PeriodicDump
                self._station_dump = PeriodicDump(self._popt_handler)
            self._station_dump.tick()
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'core_station_dump',
                          f"Core-Tasker: station dump failed ({type(ex).__name__})")

    @staticmethod
    def _boxmail_task():
        """ R62b (DEV-BBS): the box mail hub's round - switch, settled reads, boxmail_changed (never raises) """
        from core.boxmail import hub
        hub.tick()

    def _station_debug_task(self):
        """ PRIO 65 D3 (DEV-Logs): station debug, off unless a sysop switched a call on. Returns at once when
        nothing is on; else starts the helper thread 'PoPT-StationDebug' (never works in the Tk thread). """
        try:
            from core.diag.station_debug import STATION_DEBUG
            STATION_DEBUG.tick(self._popt_handler)
        except Exception as ex:
            log_throttled(logger, logging.WARNING, 'core_station_debug',
                          f"Core-Tasker: station debug failed ({type(ex).__name__})")

    def _dx_mode_task(self):
        """ DX mode (PRIO 53): tail after the DX alarm, maximum time """
        dx = getattr(self._popt_handler, 'get_dx_mode', lambda: None)()
        if dx is not None:
            dx.tick()

    def _prp_guard_task(self):
        """ PRP remote admin (PRIO 17 P3): roll back an access port change not confirmed in time, also one
        from before a restart (data/prp_rollback.json) """
        try:
            from prp.prp_admin.port_guard import guard_task
            guard_task(self._popt_handler)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'core_prp_guard',
                          f"Core-Tasker: PRP port guard failed ({type(ex).__name__})")

    # ===================================
    # Tasker Q
    def _add_task_to_q(self, fnc):
        if fnc in self._tasker_q.buffer_get:
            name = getattr(fnc, '__name__', str(fnc))
            if self._dup_round is not None:
                self._dup_round.append(name)        # one summary line for the round (_report_dups)
                return
            log_throttled(logger, logging.WARNING, ('core_tasker_dup', name),
                          f"Core-Tasker: task '{name}' still queued, not added again")
            return
        self._tasker_q.buffer_write(fnc)

    def _report_dups(self, names: list):
        """ L2 (LOGS>CORE-6): after an overloaded round the next round finds many of its tasks still
        queued - one line for all of them instead of one per task """
        shown = ', '.join(names[:DUP_NAMES_SHOWN]) + (f' (+{len(names) - DUP_NAMES_SHOWN})'
                                                      if len(names) > DUP_NAMES_SHOWN else '')
        why = ' after an overloaded round' if self._overloaded else ''
        log_throttled(logger, logging.WARNING, 'core_tasker_dup',
                      f"Core-Tasker: {len(names)} task(s) still queued{why}, not added again: {shown}")

    # ===================================
    def _next_autosave(self) -> float:
        """ time.monotonic() deadline of the next autosave; 0 when param_autosave is 0 ('0 = off' in the
            settings) or no number - before, 0 gave a deadline of 'now' and a full save every 2 s """
        minutes = autosave_minutes(self._parm_save_data_task_timer)
        if minutes <= 0:
            return 0
        return time.monotonic() + minutes * 60

    def _save_all_data_task(self):
        if not self._save_data_task_timer:
            return
        if time.monotonic() < self._save_data_task_timer:
            return
        logger.info("Core-Tasker: Autosave all Data")
        try:
            # MH and User-DB in the thread 'Autosave': they held this loop 0.3-4 s (KOORDINATION>CORE-25)
            self._popt_handler.save_popt_data(background=True)
        except Exception as ex:
            self._autosave_last = (time.time(), 'error', repr(ex)[:120])
            # next try after the interval, at most AUTOSAVE_RETRY_S: before, a failing save (full disk) ran
            # again every 2 s
            nxt = self._get_save_data_task_timer()
            self._save_data_task_timer = min(nxt, time.monotonic() + AUTOSAVE_RETRY_S) if nxt else 0
            raise                   # the tasker logs it as before
        self._autosave_last = (time.time(), 'ok', '')
        self.set_parm_autosave()

    def plan_status(self) -> list:
        """ PRIO 69 S3 (schedule/plan_observe.py): the autosave for the planner view; cheap, never blocks """
        minutes = self._parm_save_data_task_timer
        on = bool(self._save_data_task_timer) and bool(minutes)
        last = self._autosave_last
        # the deadline is monotonic, the planner shows wall clock time
        next_due = time.time() + max(0.0, self._save_data_task_timer - time.monotonic()) if on else None
        return [dict(eid='job:autosave', title='Autosave',
                     next_due=next_due,
                     rule_text=f'alle {autosave_minutes(minutes):g} min', note='' if on else 'aus', enabled=on,
                     port_ids=(),
                     last=[dict(ts=last[0], result=last[1], reason=last[2])] if last else [])]

    def set_parm_autosave(self):
        guiCfg = POPT_CFG.load_guiPARM_main()
        self._parm_save_data_task_timer = guiCfg.get('param_autosave', 60)
        self._save_data_task_timer = self._get_save_data_task_timer()

    #######################################################################
    # Port Watchdog
    def _channel_twins_task(self):
        """ S2 order 1d (AP-4): two connections on one channel are repaired here, not in get_all_connections() """
        cm = getattr(self._popt_handler, 'connection_manager', None)
        if cm is not None:
            cm.repair_channel_twins()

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
        # rule core (DEV-Automation S4c): after a GPIO reinit, so it sees the new configuration
        automation = getattr(self._popt_handler, 'get_automation', lambda: None)()
        if hasattr(automation, 'tick'):
            automation.tick()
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

    # 1-Wire: read in the sensor thread 'popt_sensors' (automation/sensors.py, DEV-Automation S3)

