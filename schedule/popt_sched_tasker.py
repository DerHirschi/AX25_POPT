import logging
import threading
import time
from time import monotonic as _monotonic          # the real one also when tests fake "time"

from ax25aprs.aprs_constant import APRS_INET_PORT_ID
from ax25aprs.aprs_port_id import beacon_ports
from cfg.constant import TASK_TYP_FWD, TASK_TYP_BEACON, TASK_TYP_MAIL, TASK_TYP_APRS_BEACON, TASK_TYP_PLOT
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from schedule.tasks.APRSbeaconTask import APRSbeaconTask
from schedule.tasks.AutoConnTask import AutoConnTask
from schedule import plan_ids
from schedule.plan_history_file import HistoryFile
from schedule.plan_observe import ObserveProvider, nightjob_status, source_status
from schedule.plan_rules import CalendarRule
from schedule.planner import (TRIGGER_CATCHUP, Planner, KIND_APRS, KIND_BEACON, KIND_FWD, KIND_MAIL, KIND_PLOT, OK,
                              SKIPPED,
                              ERROR, REASON_WINDOW)
from schedule.popt_sched import PoPTSchedule
from schedule.tasks.BeaconTask import BeaconTask, resolve_beacon_file

# PRIO 69 S2: the tasker is a facade over the planner (schedule/planner.py). Its queue, its public methods and
# its start functions stay; the planner runs every task of the queue in the scheduler round (1.5 s, as before),
# each one alone, and keeps the history, the reasons of skipped runs (S-08) and the next dates for GUI/CLI.
PLANNER_SOURCE = 'scheduler'
REASON_DX_MODE = 'dx_mode'
REASON_BAD_FILE = 'bad_file'      # L6: a File beacon whose file can never be sent (outside data/beacon)
REASON_NO_PORTS = 'no_ports'      # hunt R42: the beacon's port is gone (deleted, not started)
REASON_PORT_DOWN = 'port_down'    # E13.19: the port is there, its device is not (KISS TCP gone): nothing sent
REASON_QUEUE_EMPTY = 'queue_empty'    # B38 (DEV-BBS, D5): a partner with fwd_only_queue and nothing for it
BEACON_SKIPS = (REASON_DX_MODE, REASON_NO_PORTS, REASON_BAD_FILE, REASON_PORT_DOWN, REASON_QUEUE_EMPTY)
def _automail_text(value) -> str:
    if isinstance(value, (bytes, bytearray)):       # older configs held bytes
        value = bytes(value).decode('UTF-8', 'replace')
    return ' '.join(str(value or '').split())


def _automail_fields(conf: dict) -> dict:
    """ PRIO 123: sender, receiver (with @BBS), type and subject of an AutoMail task, also an old or broken one """
    mc = conf.get('msg_conf') if isinstance(conf, dict) else None
    mc = mc if isinstance(mc, dict) else {}
    out = {k: _automail_text(mc.get(k, '')) for k in ('sender', 'receiver', 'recipient_bbs', 'message_type', 'subject')}
    if out['recipient_bbs'] and out['receiver']:
        out['receiver'] = f"{out['receiver']}@{out['recipient_bbs']}"
    out['sender'] = out['sender'] or '-'
    out['receiver'] = out['receiver'] or '-'
    out['message_type'] = out['message_type'] or 'P'
    return out


_KINDS = {TASK_TYP_BEACON: KIND_BEACON, TASK_TYP_APRS_BEACON: KIND_APRS, TASK_TYP_FWD: KIND_FWD,
          TASK_TYP_MAIL: KIND_MAIL, TASK_TYP_PLOT: KIND_PLOT}
PLOT_SKIPS = ('plot_busy', 'no_data')       # PRIO 184 rest e: a plot run that drew nothing, not an error


APRS_FIRST_BEACON_S = 60        # N178/1: the first APRS beacon about a minute after the program start
APRS_BEACON_STAGGER_S = 15      # N178/1: several APRS beacons go this far apart, not in the same second

class _QueueRule(CalendarRule):
    """ the PoPTSchedule of a queue task as it is (same object, same times); the start function polls it """
    self_polled = True

    def __init__(self, sched):          # noqa: no super().__init__: the task's own PoPTSchedule is used
        self._sched = sched
        self.conf = getattr(sched, 'conf', None) or {}
        self._clock = getattr(sched, '_now', time.time)

    def next_due(self):
        t = getattr(self._sched, '_next_run', None)
        if not isinstance(t, (int, float)) or t <= 0 or t == float('inf'):
            return None
        return t

    def next_kind(self) -> str:
        if self.next_due() is not None:
            return 'due'
        return 'impossible' if getattr(self._sched, '_next_run', None) == float('inf') else 'none'


class _QueueProvider:
    """ the tasks of the queue as planner entries (source 'scheduler') """
    source = PLANNER_SOURCE

    def __init__(self, tasker):
        self._tasker = tasker

    def entries(self) -> list:
        return self._tasker._planner_entries()


class PoPTSchedule_Tasker:
    def __init__(self, port_handler):
        logger.info("Sched-Tasker: Init")
        self._port_handler = port_handler
        self._scheduled_tasks = {
            TASK_TYP_FWD:           self._start_AutoConnTask,
            TASK_TYP_BEACON:        self._start_BeaconTask,
            TASK_TYP_MAIL:          self._start_SchedMail_Task,
            TASK_TYP_APRS_BEACON:   self._start_aprs_BeaconTask,
            TASK_TYP_PLOT:          self._start_plot_task,
        }
        self._plot_worker       = None    # PRIO 184 rest e: core/plot_export.PlotWorker, made on the first run
        self._plot_detach       = None
        # S-01: the queue is changed from other threads (settings in the GUI, PRP admin, wizard,
        # APRS reinit) while the core tasker runs it. Every change and every read goes through
        # this lock; the tasks themselves run on a copy, outside the lock.
        self._q_lock            = threading.RLock()
        self._scheduled_tasks_q = []
        self.auto_connections   = {}      # [AutoConnTask()]
        self._task_timer_1sec   = time.time() + 1
        self._eids              = {}      # id(queue task) -> eid, from the last sync
        self._synced            = None
        self.planner            = Planner(clock=lambda: time.time(), mono=_monotonic)   # R43: sees clock jumps
        self._history_file      = HistoryFile()                 # S1b, off by default
        self._history_loaded    = False
        self.planner.add_listener(self._history_record)
        self.planner.on_catchup = self._catchup_note                # L5: monitor line 'caught up: ...'
        self.apply_planner_cfg()
        self.planner.register(_QueueProvider(self))
        self._observe = [ObserveProvider(src, fnc) for src, fnc in self._observe_sources()]   # S3
        for prov in self._observe:
            self.planner.register(prov)
        self._init_beacon_tasks()
        self._init_aprs_beacon_tasks(at_start=True)
        self.init_plot_tasks()
        self._plot_detach = self._listen_plot_cfg()

    def _observe_sources(self):
        """ S3: jobs with their own time logic, shown in the planner (schedule/plan_observe.py) """
        ph = self._port_handler

        def obj(name):
            fnc = getattr(ph, name, None)
            return fnc() if callable(fnc) else None

        def maint_cfg():
            getter = getattr(POPT_CFG, 'get_db_maint_cfg', None)
            return getter() if callable(getter) else POPT_CFG.get_CFG_by_key('db_maint_cfg')

        return (('job_db_nightjob', lambda: nightjob_status(obj('get_db_nightjob'), maint_cfg, time.time)),
                ('job_core', lambda: source_status(obj('get_core_tasker'))),
                ('job_aprs', lambda: source_status(obj('get_aprs_ais'))),
                ('bbs_mail_beacon', lambda: source_status(obj('get_bbs'))))

    def get_planner(self):
        return self.planner

    # S1b: history over a restart (planner_cfg history_file, local only)
    def _apply_history_file(self):
        cfg = self.planner.cfg()
        self._history_file.configure(cfg['history_file'], cfg['history_file_max_kb'])
        if cfg['history_file'] and not self._history_loaded:
            self._history_loaded = True             # once per start, the file is older than this run
            self.planner.load_history(self._history_file.load(cfg['history_max']))

    def _history_record(self, rec):
        if rec.get('result') == SKIPPED and not self.planner.cfg()['log_skips']:
            return                                  # the file holds what the history holds
        self._history_file.add(rec)

    def save_history(self) -> int:
        """ with the autosave and at exit (popt_core.save_popt_data): writes the buffered records; never in
        the scheduler round """
        try:
            return self._history_file.flush()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'sched_history_save', f"Sched-Tasker: history file: {ex!r}")
            return 0

    def apply_planner_cfg(self):
        """ planner_cfg from POPT_CFG (DEV-Config fa31658e: get_planner_cfg); a config without it: the
        planner's own defaults. Called at start and with the beacon reinit (settings saved). """
        try:
            getter = getattr(POPT_CFG, 'get_planner_cfg', None)
            cfg = getter() if callable(getter) else None
            if isinstance(cfg, dict):
                self.planner.set_cfg(cfg)
            self._apply_history_file()
        except Exception as ex:             # the scheduler must run with defaults
            log_throttled(logger, logging.ERROR, 'sched_planner_cfg', f"Sched-Tasker: planner_cfg: {ex!r}")

    def tasker(self):
        """ 0.5 Sek called fm Porthandler Loop """
        self._05_sec_tasker()
        self._1_sec_tasker()

    def _05_sec_tasker(self):
        self._AutoConn_tasker()     # TODO ? Maybe move to Porthandler Loop

    def _1_sec_tasker(self):
        now = time.time()
        # hunt R43: 'now < timer - 2' = the clock went back; before, no planned task ran for as long as the jump
        if now > self._task_timer_1sec or now < self._task_timer_1sec - 2:
            self._task_timer_1sec = now + 1                 # H3: set before the run, an error does not repeat every tick
            try:
                self._scheduler_task()
            except Exception as ex:
                log_throttled(logger, logging.ERROR, 'sched_tasker_run', f"Sched-Tasker: {ex!r}", exc_info=True)

    @staticmethod
    def _task_name(conf: dict) -> str:
        conf = conf if isinstance(conf, dict) else {}
        if conf.get('task_typ') == TASK_TYP_APRS_BEACON:
            # R69 (live report): an APRS beacon has be_from / be_ports, not own_call / port_id - was 'port ?'
            ports = beacon_ports(conf.get('be_ports')) or ['-']
            return f"{TASK_TYP_APRS_BEACON} {conf.get('be_from', '')} port {','.join(str(p) for p in ports)}"
        if conf.get('task_typ') == TASK_TYP_PLOT:
            return f"{TASK_TYP_PLOT} {conf.get('name', '')} ({conf.get('kind', '')}, {conf.get('period', '')})"
        if conf.get('task_typ') == TASK_TYP_MAIL:
            # PRIO 123: an AutoMail has no port - sender > receiver (type) and the subject, was 'port ?'
            mc = _automail_fields(conf)
            return f"{TASK_TYP_MAIL} {mc['sender']}>{mc['receiver']} ({mc['message_type']}) {mc['subject']}".rstrip()
        return (f"{conf.get('task_typ', '?')} {conf.get('own_call', '')}>{conf.get('dest_call', '')} "
                f"port {conf.get('port_id', '?')}")

    @staticmethod
    def _task_target(typ, conf: dict) -> str:
        if typ == TASK_TYP_MAIL:
            return _automail_fields(conf)['receiver']
        if typ == TASK_TYP_PLOT:
            return str(conf.get('fmt', ''))
        return str(conf.get('dest_call', '') or conf.get('be_from', '') or '')

    #################################
    # scheduled Tasks
    #
    def _tasks_snapshot(self):
        with self._q_lock:
            return list(self._scheduled_tasks_q)

    def _scheduler_task(self):
        """ one scheduler round: the planner runs every task alone (H3: one that raises is logged,
        throttled per task, and the others run), in queue order """
        self._sync_planner()
        now = time.time()
        self.planner.tick(now)
        self._plot_results()
        for prov in self._observe:          # S3: after the tick (owner thread bound), each on its own
            try:
                prov.poll(self.planner, now)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('sched_observe', prov.source),
                              f"Sched-Tasker: observe {prov.source}: {ex!r}", exc_info=True)

    def _sync_planner(self):
        """ the queue changed (insert, delete, reinit, also from other threads under the lock): the planner
        takes the entries again. Compared by the identity of the queue tasks, so every change is seen. """
        # R83-1 C18: with the on/off of each task - a beacon switched off in its own settings is an entry 'off'
        key = tuple((id(t), self._task_on(t[1])) for t in self._tasks_snapshot())
        if key != self._synced:
            self._synced = key
            self.planner.refresh(PLANNER_SOURCE)

    def _planner_entries(self) -> list:
        eids, seen, specs = {}, {}, []
        for task in self._tasks_snapshot():
            sched, conf = task[0], task[1]
            typ = conf.get('task_typ', '')
            eid = self._eid_of(typ, conf)
            seen[eid] = seen.get(eid, 0) + 1
            if seen[eid] > 1:
                eid = f'{eid}#{seen[eid]}'
            eids[id(task)] = eid
            ports = beacon_ports(conf.get('be_ports')) if typ == TASK_TYP_APRS_BEACON else [conf.get('port_id')]
            specs.append(dict(
                eid=eid, kind=_KINDS.get(typ, KIND_BEACON), title=self._task_name(conf),
                target=self._task_target(typ, conf),
                port_ids=tuple(p for p in (ports or []) if p is not None),
                rule=_QueueRule(sched), action=self._make_action(task), conf=[id(sched), id(conf)],
                enabled=self._task_on(conf)))
        self._eids = eids
        return specs

    @staticmethod
    def _task_on(conf) -> bool:
        """ R83-1 C18 (user 02.01.): a beacon switched off in its own settings (is_enabled / be_enabled, the same
            keys its start function asks) is an entry 'off' of the planner: no run, no date, state 'off'. Before it
            stayed 'active' with the date it had when it was switched off ('since 11 h'), its history said
            'skipped / disabled' once. The global beacon switch stays a gate (its own reason). Other tasks: on """
        typ = conf.get('task_typ', '')
        if typ == TASK_TYP_BEACON:
            return bool(conf.get('is_enabled', False))
        if typ == TASK_TYP_APRS_BEACON:
            return bool(conf.get('be_enabled', False))
        return True

    @staticmethod
    def _eid_of(typ, conf) -> str:
        if typ == TASK_TYP_BEACON:
            return plan_ids.beacon_eid(conf)
        if typ == TASK_TYP_APRS_BEACON:
            return plan_ids.aprs_eid(conf.get('be_from', ''))
        if typ == TASK_TYP_FWD:
            return plan_ids.fwd_eid(conf.get('dest_call', ''))
        if typ == TASK_TYP_MAIL:
            return plan_ids.automail_eids([conf])[0]
        if typ == TASK_TYP_PLOT:
            return plan_ids.plot_eid(conf.get('name', ''))
        return f'task:{typ}'

    def _make_action(self, task):
        def action(spec, trigger):
            if trigger == 'schedule':
                return self._run_task(task)
            return self._manual_task(task, restart=trigger != TRIGGER_CATCHUP)
        return action

    def _catchup_note(self, title, missed_ts):
        """ L5: one monitor line per caught-up run (sysmsg_to_gui goes through the GUI queue) """
        api = getattr(self._port_handler, 'api', None)
        if api is None or not hasattr(api, 'sysmsg_to_gui'):
            return
        when = time.strftime('%H:%M', time.localtime(missed_ts))
        api.sysmsg_to_gui(get_strTab('pl_catchup_mon', POPT_CFG.get_guiCFG_language()).format(title=title, when=when))

    def _manual_task(self, task, restart: bool = True):
        """ planner.trigger_now: the manual start of the facade (restart the plan, gates, no is_schedule()).
        restart=False (L5 catchup): the plan keeps its dates, the caught-up run does not move the next one. """
        sched, conf = task[0], task[1]
        typ = conf.get('task_typ', '')
        task_fnc = self._scheduled_tasks.get(typ, None)
        if not callable(task_fnc):
            return ERROR, 'unknown_type'
        if not restart and typ == TASK_TYP_FWD:
            # KOORDINATION>BBS-204: a catch-up is automatic - the backoff holds it like the plan's own start
            from bbs.bbs_fwd_backoff import BACKOFF
            if BACKOFF.held(conf.get('dest_call', '')):
                return SKIPPED, 'backoff'
            if not self._fwd_wanted(conf.get('dest_call', '')):
                return SKIPPED, REASON_QUEUE_EMPTY      # B38: a catch-up is automatic too
        if restart and hasattr(sched, 'manual_trigger'):
            sched.manual_trigger()
        reason = self._gate_reason(typ, conf)
        res = task_fnc(conf)
        return self._manual_result(typ, res, reason)

    def _mail_result(self, res):
        if not hasattr(self._port_handler.get_bbs(), 'send_scheduled_mail'):
            return SKIPPED, 'no_bbs'
        if res == '':
            return SKIPPED, 'empty_mail'
        if res is False:
            return ERROR, 'store'
        return OK, ''

    def _manual_result(self, typ, res, gate_reason):
        if typ == TASK_TYP_PLOT:
            return (SKIPPED, res) if res else (OK, '')
        if res in BEACON_SKIPS:
            return SKIPPED, res
        if gate_reason != 'gate':
            return SKIPPED, gate_reason
        if typ == TASK_TYP_FWD and res is None:
            return ERROR, 'conn_not_started'
        if typ == TASK_TYP_MAIL:
            return self._mail_result(res)
        return OK, ''

    def _run_task(self, task):
        """ the old start function, unchanged (gates, then is_schedule()); -> None if nothing was due,
        else (result, reason) for the history """
        sched, conf = task[0], task[1]
        typ = conf.get('task_typ', '')
        task_fnc = self._scheduled_tasks.get(typ, None)
        if not callable(task_fnc):
            return None
        check = getattr(sched, 'check_clock_back', None)
        if callable(check):
            check()             # live probe R43: a jump back moved _next_run inside is_schedule(): a false 'ok'
        before = getattr(sched, '_next_run', None)
        res = task_fnc(conf, sched)
        if res in BEACON_SKIPS or (typ == TASK_TYP_PLOT and res in PLOT_SKIPS):
            return SKIPPED, res
        after = getattr(sched, '_next_run', None)
        if not isinstance(before, (int, float)):
            return None                                     # a plan without dates (tests): nothing to tell
        if after != before:                                  # is_schedule() took the run
            if hasattr(sched, 'is_active') and not sched.is_active():
                return SKIPPED, REASON_WINDOW
            if typ == TASK_TYP_FWD and res is None:          # AutoConnTask could not even start (no port,
                return ERROR, 'conn_not_started'               # station, link); a later failure is in crone()
            if typ == TASK_TYP_MAIL:
                return self._mail_result(res)
            return OK, ''
        if before != float('inf') and before > 0 and time.time() >= before:
            return SKIPPED, self._gate_reason(typ, conf)     # due, a gate held it back (S-08)
        return None

    def _gate_reason(self, typ, conf) -> str:
        if typ == TASK_TYP_BEACON:
            if not POPT_CFG.get_guiPARM_main_param_by_key('gui_cfg_beacon'):
                return 'beacon_switch_off'
            if not conf.get('is_enabled', False):
                return 'disabled'
            if conf.get('own_call', 'NOCALL') == 'NOCALL':
                return 'nocall'
            if not conf.get('dest_call', ''):
                return 'no_dest'
        elif typ == TASK_TYP_APRS_BEACON:
            if not POPT_CFG.get_guiPARM_main_param_by_key('gui_cfg_beacon'):
                return 'beacon_switch_off'          # GUI-103 (2): one switch for all own beacons, APRS included
            if not conf.get('be_enabled', False):
                return 'disabled'
            if conf.get('be_from', 'NOCALL') == 'NOCALL':
                return 'nocall'
            if not beacon_ports(conf.get('be_ports', [])):
                return 'no_ports'
        elif typ == TASK_TYP_FWD:
            if self._is_AutoConn_maxConn(conf):
                return 'max_conn'
            if not conf.get('dest_call', ''):
                return 'no_dest'
            if conf.get('dest_call', '') in self.auto_connections:
                return 'fwd_running'
        return 'gate'

    ####################################
    # DX mode (PRIO 53, E2, planung/AUTOMATION/SKIZZE_DXMODUS.md version 2)
    def _known_port_ids(self):
        """ ids of the ports that run now (core.get_all_port_ids), None if this core cannot tell (tests) """
        try:
            ids = getattr(self._port_handler, 'get_all_port_ids', None)
            ids = ids() if callable(ids) else None
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'sched_port_ids', f"Sched-Tasker: port ids: {ex!r}")
            return None
        return set(ids) if isinstance(ids, (list, tuple, set, dict)) else None

    def _port_down(self, port_id) -> bool:
        """ E13.19: the port runs but its device does not (device_is_running False); unknown: not down """
        try:
            port = self._port_handler.port_manager.get_port_by_id(port_id)
        except Exception as ex:     # noqa: BLE001 - a core without it (tests): as before
            log_throttled(logger, logging.DEBUG, 'sched_port_down', f"Sched-Tasker: port state: {ex!r}")
            return False
        return port is not None and getattr(port, 'device_is_running', True) is False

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
    def _fwd_wanted(self, dest_call) -> bool:
        """ B38: the BBS's fwd_slot_wanted (no BBS or an older one: True); a failing answer never stops the plan """
        try:
            bbs = self._port_handler.get_bbs()
            wanted = getattr(bbs, 'fwd_slot_wanted', None)
            return True if not callable(wanted) else bool(wanted(dest_call))
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'sched_fwd_wanted', f"Sched-Tasker: fwd_slot_wanted: {ex!r}")
            return True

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
            # R63 b: a partner whose connect script kept failing is tried further apart (bbs/bbs_fwd_backoff.py);
            # a start by hand (no sched_conf) always goes
            from bbs.bbs_fwd_backoff import BACKOFF
            if BACKOFF.held(k):
                logger.debug(f"Sched-Tasker: {k}: connect script failed {BACKOFF.fails(str(k).split('-')[0])} "
                             f"times in a row, this slot skipped")
                return None
            if not self._fwd_wanted(k):
                logger.debug(f"Sched-Tasker: {k}: only with mail in its queue (fwd_only_queue), none, slot skipped")
                return REASON_QUEUE_EMPTY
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
        self.apply_planner_cfg()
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
            return REASON_DX_MODE
        known = self._known_port_ids()
        if known is not None and conf.get('port_id') not in known:
            return REASON_NO_PORTS      # before: send_UI dropped it without a word and the history said OK
        if conf.get('typ') == 'File' and resolve_beacon_file(conf.get('text_filename', ''))[0] is None:
            return REASON_BAD_FILE      # L6: before, an empty send and OK in the history; the log said it once
        if self._port_down(conf.get('port_id')):
            return REASON_PORT_DOWN     # E13.19: the frame was dropped, the history said 'ok'
        beacon = BeaconTask(self._port_handler, conf)
        beacon.send_it()

    ####################################
    # APRS Beacon Tasker
    def reinit_aprs_beacon_tasks(self):
        self._replace_tasks_by_typ(TASK_TYP_APRS_BEACON, self._init_aprs_beacon_tasks)

    def _init_aprs_beacon_tasks(self, at_start=False):
        """ N178/1 (user decision 26.12.): at program start the first APRS beacon goes APRS_FIRST_BEACON_S after
        the start, then on its interval; after saving (reinit) the plan keeps its interval (the settings window says
        'first beacon in N min'). Beacons with a plain interval go APRS_BEACON_STAGGER_S apart, never all in the same
        second (also after a reinit). A date plan keeps its own times. """
        beacons_cfgs: dict = POPT_CFG.get_APRS_beacon_cfg()
        n = 0
        for from_call, beacon_cfg in sorted(beacons_cfgs.items()):
            sched_cfg = beacon_cfg.get('be_scheduler_cfg', None)
            beacon_cfg['task_typ'] = TASK_TYP_APRS_BEACON
            if not sched_cfg:
                continue
            self.insert_scheduler_Task(sched_cfg, beacon_cfg)
            with self._q_lock:
                sched = self._scheduled_tasks_q[-1][0]
            first = getattr(sched, '_next_run', 0.0)
            if at_start:
                first = time.time() + APRS_FIRST_BEACON_S
            if sched.first_run_at(first + n * APRS_BEACON_STAGGER_S):
                n += 1

    def _start_aprs_BeaconTask(self, conf, sched_conf=None):
        if not POPT_CFG.get_guiPARM_main_param_by_key('gui_cfg_beacon'):
            return                                  # GUI-103 (2): the global beacon switch holds APRS beacons too
        if not conf.get('be_enabled', False):
            return
        if conf.get('be_from', 'NOCALL') == 'NOCALL':
            return
        # R69 F2: be_ports in one form (int, I-NET): the text ports of the old settings window were 'no_ports'
        conf = dict(conf, be_ports=beacon_ports(conf.get('be_ports')))
        if not conf['be_ports']:
            return
        if sched_conf:
            if not sched_conf.is_schedule():

                return
        dx_ports = self._dx_blocked(conf.get('be_ports', []))
        if dx_ports:                        # X4: only on the ports without DX
            ports = [p for p in conf.get('be_ports', []) if p not in dx_ports]
            if not ports:
                logger.debug(f"Sched-Tasker: APRS beacon {conf.get('be_from')} skipped (DX mode)")
                return REASON_DX_MODE
            conf = dict(conf, be_ports=ports)
        known = self._known_port_ids()
        if known is not None:
            ports = [p for p in conf.get('be_ports', []) if p == APRS_INET_PORT_ID or p in known]   # I-NET: no port
            gone = [p for p in conf.get('be_ports', []) if p not in ports]
            if gone:        # N178/3: a stored port that is gone is said, not left out without a word
                log_throttled(logger, logging.WARNING, ('aprs_beacon_port_gone', str(conf.get('be_from', ''))[:12]),
                              f"Sched-Tasker: APRS beacon {conf.get('be_from', '')}: port(s) "
                              f"{','.join(str(p) for p in gone)} not there (settings), "
                              + ('sent on ' + ','.join(str(p) for p in ports) if ports else 'not sent'))
            if not ports:
                return REASON_NO_PORTS
            conf = dict(conf, be_ports=ports)
        beacon = APRSbeaconTask(self._port_handler, conf)
        beacon.send_it()

    ####################################
    # PRIO 184 rest e: timed plot export (cfg/plot_export_cfg.py, core/plot_export.py, DEV-Core CORE>GUI-62)
    def init_plot_tasks(self):
        getter = getattr(POPT_CFG, 'get_plot_export_cfg', None)
        for task in (getter() if callable(getter) else {}).get('tasks', []):
            if task.get('on'):
                self.insert_scheduler_Task(task['scheduler_cfg'], dict(task))

    def reinit_plot_tasks(self):
        self._replace_tasks_by_typ(TASK_TYP_PLOT, self.init_plot_tasks)

    def _listen_plot_cfg(self):
        add = getattr(POPT_CFG, 'add_change_listener', None)
        if not callable(add):
            return None

        def listener(area, _version):
            if area == 'plot_export_cfg':
                self.reinit_plot_tasks()
        add(listener)
        return lambda: POPT_CFG.remove_change_listener(listener)

    def _start_plot_task(self, conf, sched_conf=None):
        """ collects the data here (the scheduler round, core thread) and hands the drawing to the worker;
        -> '' started, 'plot_busy' / 'no_data' skipped, None nothing due """
        if sched_conf is not None and not sched_conf.is_schedule():
            return None
        from core import plot_export
        if self._plot_worker is None:
            self._plot_worker = plot_export.PlotWorker()
        if self._plot_worker.busy():
            return plot_export.REASON_BUSY
        data = plot_export.collect(self._port_handler, conf)
        if data.get('empty'):
            return plot_export.REASON_NO_DATA
        job = {'task': dict(conf), 'data': data, 'eid': plan_ids.plot_eid(conf.get('name', ''))}
        return '' if self._plot_worker.submit(job) else plot_export.REASON_BUSY

    def _plot_results(self):
        """ a failed draw of the worker into the planner's history (the run itself was recorded at its start) """
        if self._plot_worker is None:
            return
        for eid, ok, reason, _path in self._plot_worker.take_results():
            if not ok:
                self.planner.report(eid, ERROR, reason)

    def stop_plot_export(self, timeout: float = 10.0) -> bool:
        """ the core's stop: the listener off, a running draw may end (CORE>GUI-62: joined, not only daemon) """
        detach, self._plot_detach = self._plot_detach, None
        if callable(detach):
            detach()
        worker = self._plot_worker
        return worker.stop(timeout) if worker is not None else True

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
            # DEV-BBS a7f6366c: mid = stored, '' = subject/text empty, False = not stored (None: older BBS)
            return bbs.send_scheduled_mail(conf=conf)
        return None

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

    def _note_manual(self, task, typ, res, gate_reason):
        """ a manual start goes into the planner history (S2; the start itself is as before) """
        try:
            self._sync_planner()
            eid = self._eids.get(id(task))
            if eid is None:
                return
            result, reason = self._manual_result(typ, res, gate_reason)
            self.planner.report(eid, result, reason, trigger='manual')
        except Exception as ex:             # the history must never stop a manual start
            log_throttled(logger, logging.ERROR, 'sched_manual_note', f"Sched-Tasker: history: {ex!r}")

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
                gate_reason = self._gate_reason(typ, task[1])
                res = task_fnc(task[1])
                self._note_manual(task, typ, res, gate_reason)
                return res
        return None
