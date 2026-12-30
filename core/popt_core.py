from datetime import datetime
import logging
import os
import queue
import threading
import time

from cli.LocalConverse import LocalConverse
from cli.cliMonitorManager import CliMonitorManager
from ax25.ax25_ports.ax25Multicast import ax25Multicast
from core.routing.engine import RoutingEngine
from cfg import cfg_notices
from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger, prune_logs_at_start, setup_logging
from cfg.log_helpers import log_throttled
from core.connection_manager import ConnectionManager
from core.ext_process.core_setup import (create_ext_process, dw_gpio_pins, shutdown_ext_process,
                                         start_port_relink, start_rx_quality, stop_rx_quality, push_rx_days,
                                         start_timing_auto, stop_timing_auto)
from core.core_api import CoreAPI
from core.core_buffers import BoundedBuffer
from core.core_tasker import PoPTCoreTasker
from core.pipe_manager import PipeManager
from core.port_manager import PortManager
from core.qso_store import QsoStore
from core import release_request
from core.shutdown_steps import ShutdownCoordinator
from core.conn_hist_worker import start_conn_hist_worker
from core.stat_batch import stop as stop_stat_batch
from ax25.ax25_l3.peer_params import (EXIT_FLUSH_S, start_writer as start_peer_params_writer,
                                     stop_writer as stop_peer_params_writer)
from UserDB.peer_params import close_peer_params
from core.ui_port import JobRunner, UiEvents
from core.ui_port import areas as ui_areas
from core.ui_port import cfg_port
from core.ui_port.clients import ClientRegistry
from core.ui_port.queries import Snapshots
from core.ui_port.streams import ui_round as ui_streams_round
from core.ui_port import history as ui_history
from core.thread_manager import ThreadManager
from poptGPIO import poptGPIO_main as _gpio_module
from poptGPIO.poptGPIO_main import poptGPIO_main
from poptGPIO.edge_service import automation_owners, start_edge_inputs, stop_edge_inputs
# no GPIO pins configured (DEV-Plan-Automation, subclass of IOError); () while that module has none
GpioNotConfigured = getattr(_gpio_module, 'GpioNotConfigured', ())
from schedule.popt_sched_tasker import PoPTSchedule_Tasker
from sound.null_sound import NullSound
from sql_db.db_main import SQL_Database
from core.db_nightjob import DbNightJob
from core.shutdown_disconnect import DisconnectAllStep
from UserDB.UserDBmain import USER_DB
from ax25.ax25_util.ax25Statistics import MH
from ax25aprs.aprs_station import APRSmain
from bbs.bbs_Error import bbsInitError
from bbs.bbs_main import BBS
from cfg.constant import MAX_PORTS, MON_BATCH_TO_PROCESS
from sql_db.sql_Error import SQLConnectionError
from prp.prp_mon_decoder import MON_DECODER
from core.security import create_security, install as install_security, uninstall as uninstall_security
from core.security.remote_lock import load as load_remote_lock
from core.security.own_calls import popt_sessions as own_call_sessions
from core.notify import create_notify, install as install_notify, uninstall as uninstall_notify
from core.statistics.hub import StatisticsHub
from automation.manager import AutomationManager
from automation.sensors import SensorManager, default_sources
from cfg.constant import CFG_data_path, VER


def _sd_mode_start():
    """ PRIO 164 S2: the SD protection mode of this start (cfg/sd_mode.py), once, before the parts that write;
    never stops the start (any error: off) """
    try:
        from cfg import sd_mode
        st = sd_mode.init(POPT_CFG.get_CFG_by_key(sd_mode.CFG_KEY), CFG_data_path)
        logger.info(f"PH: SD protection mode {'on' if st['active'] else 'off'} ({st['reason']})")
    except Exception as ex:     # noqa: BLE001 - the mode stays off (sd_mode's state before init)
        logger.warning(f'PH: SD protection mode not set, off ({type(ex).__name__})')


def _load_sound(gui_app: bool):
    """
    Sound module for the core (PRIO 26, S3): the real one only with GUI, loaded late.
    Without GUI, or when loading fails, a silent NullSound - the core never depends on it.
    """
    if not gui_app:
        logger.info("PH: Sound off (no GUI)")
        return NullSound()
    try:
        from sound.popt_sound import SOUND
    except Exception:
        logger.warning("PH: Sound module not loaded, sound off", exc_info=True)
        return NullSound()
    return SOUND

# Monitor buffers are only drained by a consumer (GUI, remote monitor):
# limit them, so the core runs without GUI for a long time (newest frames are kept)
MON_BUFFER_MAX        = 2000
REMOTE_MON_BUFFER_MAX = 1000
MON_DROP_REPORT_S     = 60      # at most one warning per minute about dropped monitor frames

# Parts of the core that are built during __init__ and read through get_*(). They exist as None from the
# first line on, so a part that asks too early gets None ("not ready yet") instead of an AttributeError
# (start order P0, DEV-Core/berichte/STARTREIHENFOLGE_CORE.md). Public attributes (api, port_manager, ...)
# are not listed: callers test them with hasattr().
CORE_PART_SLOTS = (
    '_db', '_statistics', '_gui', '_bbs', '_aprs_ais', '_gpio', '_shutdown', '_db_nightjob', '_userDB', '_mh',
    '_sound', '_thread_manager', '_scheduled_tasker', '_mcast_server', '_local_conv_obj', '_cliMon_manager',
    '_routing_engine', '_security', '_notify', '_ext_process', '_ext_relink', '_sensors', '_automation',
    '_core_tasker', '_qso_store', '_net_inventory', '_peer_params', '_dx_mode', '_conn_hist_worker', '_stat_batch',
    '_peer_params_writer', '_mqtt',
)


def data_dir_id():
    """ (device, inode) of the data folder, None when it is missing: tells a renamed or replaced folder """
    try:
        st = os.stat(CFG_data_path)
    except OSError:
        return None
    return st.st_dev, st.st_ino


def db_lost_text(state, lang_index=1) -> str:
    """ L2: text for a database lost in operation (DEV-DB string key db_lost_msg, 11 languages); English
        fallback with a DB layer/string table without it """
    reason = str((state or {}).get('reason', '') or '?')
    from fnc.str_fnc import get_strTab
    text = get_strTab('db_lost_msg', lang_index, warning=False)
    if not text or text == 'db_lost_msg' or '{}' not in text:
        text = 'Database lost ({}): BBS mails, APRS data and statistics are no longer stored. ' \
               'Please check the database and restart PoPT.'
    return text.format(reason)


def db_fallback_text(lang_index=1) -> str:
    """ L13: MySQL is set, its driver is missing, SQLite runs (DEV-DB string key db_fallback_msg) """
    from fnc.str_fnc import get_strTab
    text = get_strTab('db_fallback_msg', lang_index, warning=False)
    if not text or text == 'db_fallback_msg':
        text = 'MySQL is set but its driver is missing: PoPT uses the local SQLite database.'
    return text


UI_TASK_SLOW_S = 0.3     # F6: a ui_task round over this logs its parts


def _seal_gui_runtime():
    """ GUI-247 (CORE-180 MUSS 3): the remote GUI 'for this start' can only be chosen before the core starts """
    try:
        from web import gui_runtime
        gui_runtime.seal()
    except ImportError:     # noqa: a build without the web package has no override to seal
        pass


class PoPTCore(object):
    _mon_listeners = ()     # fnc(ax25frame_conf): app monitors (TNC2-EMU, DEV-TNC); replaced, never changed in place
    _mon_listeners_lock = threading.Lock()      # add/remove only; update_monitor reads the tuple without lock
    _remote_mon_wanted = False   # N174 R2: a connection reads the remote monitor (update_remote_monitor_task)
    _autosave_thread = None     # thread 'Autosave' of the last background autosave (KOORDINATION>CORE-25)
    _start_block = False        # R44: started with --start-blocked without GUI and not released yet
    _start_wall = float('inf')  # time.time() of this start (release requests written before it are refused)
    ui_events = None        # S1: core -> user interface events (core/ui_port); class default for tests (__new__)
    net_live = None         # PRIO 101 D4: core/netgraph/live.LiveEdges (class default for tests)
    ui_jobs = None          # S1: commands that run off the user interface's thread
    ui_snapshots = None     # S2: snapshot queries, built in the core tasker round (core/ui_port/queries)
    ui_tasker_thread = None  # S2: the thread of the core tasker (job queries run there at once)
    _ui_cfg_detach = None   # S2: removes the cfg_changed listener from POPT_CFG
    _cmdlog_detach = None   # PRIO 184 (rest c): removes the command log listener (core/cmdlog_ui_port)
    _variant_detach = None  # PRIO 184 (rest b1): removes the text variant listener (core/text_variant_ui_port)
    _block_notify_detach = None     # CORE-105: removes the block list listener from POPT_CFG
    _mqtt = None            # PRIO 107: MQTT client (mqtt_client/service.py); class default for tests (__new__)
    _mqtt_detach = None     # PRIO 107: removes its mqtt_cfg listener from POPT_CFG
    ui_clients = None       # S2: client ids issued by the core, limits per client (core/ui_port/clients)
    ui_dualport = None      # S2: port group monitor rings, made at the first read (core/ui_port/dualport)
    ui_streams = None       # S2: QSO and monitor streams, switched on by their first read (core/ui_port/streams)
    _ui_tk_sub = None

    def __init__(self, gui_app=True, start_blocked=False):
        """
        gui_app: True = the GUI drives the core tasker and unblocks the ports.
                 False = own core tasker thread, ports are unblocked after the init
                 (unless start_blocked), QSO data is kept in the QSO store.
        An exception in the init ends the parts started so far (threads, ports, ...) without saving and is
        raised again: before, their threads kept the process alive after PoPT.py had given up (diag E2).
        """
        setup_logging('core')      # CONFIG-86 safety net: nothing when the start path did it (it should)
        logger.info("PH: Init")
        _seal_gui_runtime()
        for name in CORE_PART_SLOTS:        # P0: every late part reads as None until it is built
            setattr(self, name, None)
        self._closing       = False
        self._data_dir_id   = data_dir_id()
        _sd_mode_start()
        self._stop_request  = None          # PoPT.py: core.headless.ShutdownRequest (signals, GUI, restart)
        self.restart_by     = ''            # request_restart(): who asked; PoPT.py starts PoPT again after the end
        try:
            self._init_parts(gui_app, start_blocked)
        except Exception:
            self._abort_init()
            raise

    def _abort_init(self):
        """ the init failed: end what runs, save nothing (half loaded MH/User-DB/config would replace the files) """
        logger.critical("PH: Init failed, stopping the parts started so far (nothing is saved)", exc_info=True)
        try:
            self.close_popt(save=False)
        except Exception:       # noqa: close_popt guards every step; this only keeps the first error raised
            logger.error("PH: cleanup after the failed init failed", exc_info=True)

    def _attach_boxmail(self):
        """ R62b (BBS-146): core.boxmail.hub; a failing hub leaves the tap off, never stops the start """
        try:
            from core.boxmail import hub
            hub.attach(self)
        except Exception as ex:
            logger.error(f"PH: Box mail hub not started: {ex!r}")

    @staticmethod
    def _detach_boxmail():
        from core.boxmail import hub
        hub.detach()

    def _init_parts(self, gui_app, start_blocked):
        self._gui_app       = bool(gui_app)
        # S1: the core never calls a user interface, it publishes (first: every part may publish from its init on)
        self.ui_events      = UiEvents()
        from core.ui_port.net_chan import readable as _chan_readable
        self.ui_events.channel_gate = lambda client, ch_id: _chan_readable(self, client, ch_id)     # PRIO 108
        self.ui_jobs        = JobRunner(self.ui_events)
        self.ui_snapshots   = Snapshots(self, self.ui_events)
        self.ui_clients     = ClientRegistry()
        self._ui_cfg_detach = cfg_port.attach(self.ui_events, POPT_CFG)
        from core import block_notify
        self._block_notify_detach = block_notify.attach(POPT_CFG)     # CORE-105: blocked -> mail sessions end
        ui_areas.load()                 # S2: query/command modules of other areas (core/ui_port/areas.py)
        # A12 / PRIO 169: QSO and monitor streams on from the start, the last run's history back (data/history)
        ui_history.start(self)
        from core import cmdlog_ui_port
        self._cmdlog_detach = cmdlog_ui_port.attach(self.ui_events)    # PRIO 184 (rest c): the command log window
        from core import text_variant_ui_port
        self._variant_detach = text_variant_ui_port.attach(self.ui_events)     # PRIO 184 (rest b1): event text_variant
        from core.netgraph import live as net_live
        self.net_live = net_live.start_store(self)     # PRIO 101 D4: live edges (NETZ_LAGEBILD 4.3-4.5)
        self._attach_boxmail()          # R62b (DEV-BBS): the box mail hub, before the ports carry QSO data
        # log files older than the retention time (config key log_cfg) – once per start; after a version change
        # they are packed into data/logs/archiv_<ver>.tar.gz first (audit R42 U-4)
        prune_logs_at_start(POPT_CFG.get_logging_cfg().get('retention_days'))
        ###########################
        # Init SQL-DB
        logger.info("PH: Database Init")
        self._db = SQL_Database(self)
        try:
            self._init_DB()
        except SQLConnectionError:
            logger.error("PH: Database Init Error !! Can't start PoPT !")
            raise                       # PoPT.py shows it (L1)
        # L2 (DB>CORE-17): DEV-DB tells once when the database is lost in operation; the listener runs under the
        # DB lock in the thread that met the loss -> only queue it, the core tasker shows it (db_state_task)
        self._db_lost_q = queue.SimpleQueue()
        add_listener = getattr(self._db, 'add_state_listener', None)
        if callable(add_listener):
            add_listener(self._db_lost_q.put)
        # L13 (DB>CORE-18, R43): MySQL set but its driver missing -> SQLite runs; say so once after the start
        self._db_fallback_shown = False
        # Statistics hub (core/statistics): providers load lazily, thread starts on first use
        self._statistics = StatisticsHub(self)
        ###########################
        self._start_time    = datetime.now()
        self.is_running     = True
        self._ph_end        = False
        self._closing       = False
        ###########################
        #######################################################
        self._monitor_buffer            = BoundedBuffer(MON_BUFFER_MAX)
        self._remote_monitor_buffer_tx  = BoundedBuffer(REMOTE_MON_BUFFER_MAX)
        self._qso_store                 = QsoStore()
        self._mon_drop_report_t         = time.monotonic() + MON_DROP_REPORT_S
        # Teardown steps of services (BBS forward, ...) at reinit/exit, 5 s or the step's own limit
        self._shutdown                  = ShutdownCoordinator()
        # PRIO 34: end all connections cleanly (L4 DISREQ first, then L2 DISC/UA), own limit (10 s)
        self._shutdown.register(DisconnectAllStep(
            get_ports=lambda: getattr(getattr(self, 'port_manager', None), 'ax25_ports', {}),
            get_engine=lambda: getattr(self, '_routing_engine', None)))
        # Nightly APRS-WX retention, DB backup/quick_check (data plan S4, PRIO 23 F2), worker thread
        self._db_nightjob               = DbNightJob(is_mysql=getattr(self._db, 'MYSQL', False),
                                                     get_db=self.get_database, get_bbs=self.get_bbs)
        self._shutdown.register(self._db_nightjob.shutdown_step)
        #######################################################
        # Init UserDB
        self._userDB        = USER_DB
        ########################################################
        # Init MH
        self._mh            = MH(self)
        self._mh.set_DB(self._db)
        # connection history to the database in its own thread, not in the core tasker (LOGS>CORE-6 L1)
        self._conn_hist_worker = start_conn_hist_worker(self._mh)
        #######################################################
        self._sound             = _load_sound(self._gui_app)
        self._thread_manager    = ThreadManager(self)   # Thread GC
        self.port_manager       = PortManager(self)
        # Central API: before the ports, they report through it (sysmsg_to_gui)
        self.api                = CoreAPI(self)
        self.connection_manager = ConnectionManager(self)
        self.pipe_manager       = PipeManager(self)
        #######################################################
        # Routing engine: built before its users (LocalConverse, ports), started after the ports (P1).
        # The constructor is passive (no thread, no port access).
        logger.info("PH: Routing Engine Init")
        self._routing_engine    = RoutingEngine(self)
        self._scheduled_tasker  = PoPTSchedule_Tasker(self)
        self._mcast_server      = ax25Multicast(self)
        self._local_conv_obj    = LocalConverse(self)
        self._cliMon_manager    = CliMonitorManager()
        #######################################################
        # Security (IP bans, call block list) - before the ports: they ask it for every packet
        logger.info("PH: Security Init")
        self._security = create_security(POPT_CFG, CFG_data_path + 'security', user_db=USER_DB)
        install_security(self._security)
        self._security.own_calls.register_sessions(own_call_sessions(self))     # PRIO 61 A4 (DEV-Security)
        try:            # PRIO 104 K7 (DEV-PRP): RUN_COMMAND WARN in the setup check; never stops the start
            from prp.prp_admin.run_cmd_check import register as register_run_cmd_check
            register_run_cmd_check(self._security)
        except Exception as ex:
            logger.warning(f"PRP: RUN_COMMAND setup check not registered ({type(ex).__name__})")
        self._security.start()
        load_remote_lock()      # global switch 'lock remote control' (KOORDINATION>SECURITY-43 5): before the ports
        #######################################################
        # Notifications (core/notify, Headless S2): after security (alert callback), before the ports
        # (port watch). Off by default; an error here must not stop the core start.
        self._notify = None
        try:
            self._notify = create_notify(POPT_CFG, popt_core=self, security=self._security)
            install_notify(self._notify)
            self._notify.start()
        except Exception as ex:
            logger.error(f"PH: Notify Init: {ex}")
        #######################################################
        # Managed programs (Direwolf ...) - before the ports: a KISSTCP port waits for its instance
        logger.info("PH: External programs Init")
        self._ext_process = create_ext_process(POPT_CFG.get_ext_process_cfg())
        # Receive quality per station from their level lines (DW_EMPFANGSGUETE, P99): None without instances;
        # part records go to the peer_params writer at most every 10 min, so it may start later
        start_rx_quality(self._ext_process, mh=self._mh)    # PRIO 162: day values into the MH entries
        #######################################################
        # APRS AIS Thread - before the ports (start order P2): the receiver exists before the first
        # frame comes in. Building it needs no port; the APRS-IS login runs in the thread (DEV-APRS).
        logger.info("PH: APRS-Client Init")
        self.init_aprs_ais()
        #######################################################
        # Init Ports/Devices with Config and running as Thread
        logger.info(f"PH: Port Init Max-Ports {MAX_PORTS}")
        for port_id in range(MAX_PORTS):  # Max Ports
            self.port_manager.init_port(port_id=port_id)
        logger.info(f"PH: Port Init complete...")
        # Direwolf-Ports: reinit a port when its instance comes back (after the port init)
        self._ext_relink = start_port_relink(self._ext_process, self)
        # P99 (2) step 2 (DEV-Direwolf): timing proposals applied automatically, only ports with it on (factory off)
        start_timing_auto(self)

        #######################################################
        # Dual Port Init
        logger.info("PH: Dual-Port Init")
        self.port_manager.set_dualPort_fm_cfg()
        # Routing (NET/ROM, INP) worker thread
        self._routing_engine.start()
        # Net inventory (PRIO 63 B2, DEV-UserDB): needs the running engine; off by default (None)
        self._net_inventory = self._start_net_inventory()
        # Peer station parameters (AX25_GEGENSTATION_PARAMETER.md, DEV-UserDB, R43): store over the DB, limit
        # db_maint_cfg.peer_params_max, closed by the step 'peer_params store' after the ports (R49)
        self._peer_params = self._start_peer_params()
        self._peer_params_writer = self._start_peer_params_writer()
        # PRIO 164 S3: port statistics, run time, connection history and peer_params as one block (core/stat_batch)
        self._stat_batch = self._start_stat_batch()
        try:                                        # PRIO 122 S3a (DEV-UserDB): field G needs MH / NET/ROM / history
            from UserDB.sync.hub import wire_g
            wire_g(self)
        except Exception as ex:     # noqa: BLE001 - no G, the start goes on (SECURITY>USERDB-58 KANN)
            logger.error(f"PH: user DB sync G not wired: {ex!r}")

        #######################################################
        # BBS
        logger.info("PH: BBS Init")
        self._init_bbs()
        # DX mode (PRIO 53): after BBS and routing, it sets their queries; off at every start
        self._dx_mode = self._start_dx_mode()

        #######################################################
        # GPIO
        logger.info("PH: PoPT-GPIO Init")
        try:
            self._gpio = poptGPIO_main(self)
        except GpioNotConfigured as e:     # no pins set up: normal, the GPIO module logs it itself
            logger.debug(f"PH: PoPT-GPIO Init: {e}")
        except IOError as e:                # pins set up, device missing/failing
            logger.warning(f"PH: PoPT-GPIO Init: {e}")
        # P99 B: GPIO DCD inputs of the ports with parm_dcd_source 'gpio' (read only; None: no port wants one)
        # the automation keeps its pins: gpio_cfg and the pins its rules name (a DCD port on one falls back)
        start_edge_inputs(POPT_CFG.get_port_CFGs(), dw_gpio_pins(POPT_CFG.get_ext_process_cfg()),
                          automation_owners(POPT_CFG.get_gpio_cfg(), POPT_CFG.get_automation_rules_cfg()))

        #######################################################
        # Sensors (DEV-Automation S3): own thread 'popt_sensors', incl. 1-Wire
        # (review DEV-Core: an error here must not stop the core start; then no sensors)
        try:
            self._sensors = SensorManager(default_sources(get_gpio=self.get_GPIO, disk_path=CFG_data_path),
                                          history_path=os.path.join(CFG_data_path, 'automation',
                                                                    'sensor_history.json'),
                                          data_ok=self.data_dir_ok)     # CORE>PLAN-AUTOMATION-17
            self._sensors.start()
        except Exception as ex:
            logger.error(f"PH: Sensors Init: {ex}")
            self._sensors = None
        # Rule core (DEV-Automation S4c), ticked by the core tasker; same error rule as above
        try:
            self._automation = AutomationManager(get_gpio=self.get_GPIO, get_port_handler=lambda: self,
                                                 get_mqtt=lambda: getattr(self, '_mqtt', None))
        except Exception as ex:
            logger.error(f"PH: Automation Init: {ex}")
            self._automation = None
        # MQTT / Home Assistant (PRIO 107): after the automation; off by default, paho optional (only the service
        # imports it). An error here must not stop the core start.
        self._mqtt = None
        try:
            from mqtt_client.collect import collect as mqtt_collect
            from mqtt_client.gpio_bridge import core_gate as mqtt_core_gate
            from mqtt_client.service import MqttService
            self._mqtt = MqttService(POPT_CFG.get_mqtt_cfg, self._security,
                                     call_getter=lambda: (POPT_CFG.get_stat_CFG_keys() or [''])[0],
                                     collect_fn=lambda: mqtt_collect(self, self._security, version=VER),
                                     version=VER, data_dir=os.path.join(CFG_data_path, 'mqtt'),
                                     fire_fn=lambda kind, key: self._automation.engine.fire(kind, key),
                                     notify_fn=lambda text: self.api.sysmsg_to_gui(text),
                                     gpio_fns=mqtt_core_gate(self))
        except Exception as ex:
            logger.error(f"PH: MQTT Init: {ex}", exc_info=True)
        if self._mqtt is not None:
            try:
                self._mqtt_detach = self._mqtt.attach(POPT_CFG)
            except Exception as ex:
                logger.error(f"PH: MQTT listener: {ex}", exc_info=True)
            try:
                self._mqtt.start()
            except Exception as ex:
                logger.error(f"PH: MQTT start: {ex}", exc_info=True)

        #######################################################
        # Core Tasker
        self._core_tasker = PoPTCoreTasker(self, gui_app)

        #######################################################
        # Without GUI nobody unblocks the ports (GUI: guiMain after set_gui)
        # R44 --release-ports: a request from before this start is never taken
        release_request.discard_at_start()
        self._start_block = bool(start_blocked and not gui_app)
        self._start_wall = time.time()
        if not gui_app:
            if start_blocked:
                logger.info("PH: no GUI, ports blocked for this run (--start-blocked, not saved): "
                            "start without it to release (the saved incoming mode applies then); a restart of "
                            "PoPT (menu, PRP, service) keeps --start-blocked")
            else:
                logger.info("PH: no GUI, unblocking ports")
                self.port_manager.unblock_all_ports()

        #######################################################
        # Web interface (DEV-Web, KOORDINATION>CORE-16): last, security and BBS already run.
        # Every area off (default) -> nothing listens. Never stops the core start.
        self._start_web()

        #######################################################
        logger.info("PH: Init Complete")

    #######################################################################
    # Tasker Call fm GUI
    def popt_core_task(self):
        """ Called fm GUI Loop """
        self._core_tasker.popt_core_task()

    #######################################################################
    # Thread GC
    def add_thread(self, thread):
        self._thread_manager.add_thread(thread)

    #######################################################################
    # Web interface (web/service.py, DEV-Web)
    def _start_web(self):
        """ start_web(self); an error (also a missing web package) is logged, never raised """
        try:
            from web.service import start_web
            start_web(self)
        except Exception as ex:
            logger.error(f"PH: Web Init: {ex!r}", exc_info=True)

    @staticmethod
    def _stop_web():
        """ stop_web(); never raises """
        try:
            from web.service import stop_web
            stop_web()
        except Exception as ex:
            logger.error(f"PH: Web stop: {ex!r}", exc_info=True)

    #######################################################################
    # Closing
    def _close_step(self, name: str, fnc, *args, **kwargs):
        """ one step of close_popt: an error is logged and the next step runs. Before, one failing step (a log
            file that cannot be flushed on a full disk, diag D) skipped the rest and the threads kept PoPT alive. """
        try:
            return fnc(*args, **kwargs)
        except Exception as ex:
            logger.error(f"PH: closing: step '{name}' failed: {ex!r}", exc_info=True)
            return None

    def _close_msg(self, text: str):
        api = getattr(self, 'api', None)
        if api is not None:
            self._close_step('monitor message', api.sysmsg_to_gui, text)

    def attach_stop_request(self, stop_request):
        """ PoPT.py: the ShutdownRequest the GUI or the headless loop waits on """
        self._stop_request = stop_request

    @property
    def can_restart(self) -> bool:
        """ request_restart() can work now: a stop request is attached (PoPT.py) and PoPT is not ending yet.
            For callers that answer before they ask (PRP admin: error answer instead of 'ok'). """
        stop = getattr(self, '_stop_request', None)
        return (stop is not None and not self.restart_by and not getattr(self, '_closing', False)
                and not stop.is_set())

    def release_request_task(self) -> bool:
        """ Core tasker, every 2 s (R44 --release-ports, KOORDINATION>CORE-50): while the start block of
            --start-blocked holds, a valid request of the console tool releases the ports; then the saved incoming
            mode of the security center applies (nothing saved). Returns at once without the start block, no
            file access. True if the ports were released. A later restart keeps --start-blocked (decision R44). """
        if not self._start_block:
            return False
        info = release_request.take_request(self._start_wall)
        if info is None:
            return False
        self._start_block = False
        self.port_manager.unblock_all_ports()
        mode = '?'
        try:
            mode = str(self.get_security().incoming_mode())
        except Exception as ex:     # noqa: the mode is only named
            logger.error(f"PH: saved incoming mode unknown: {ex!r}")
        logger.warning(f"PH: ports released by --release-ports ({info.get('by', '')}, PID {info.get('pid')}); "
                       f"saved incoming mode applies: {mode}")
        try:
            # SECURITY>CORE-27 MUSS 3: service 'port' like port_add; opened = the saved mode lets new links in
            self.get_security().audit('port', 'ports_release', by=info.get('by', ''), mode=mode,
                                      opened=(mode == 'allow'), pid=info.get('pid'))
        except Exception as ex:     # noqa: the audit never undoes the release
            logger.error(f"PH: release audit not written: {ex!r}")
        return True

    def release_start_block_remote(self, rec) -> bool:
        """ GCV-4 (KOORDINATION>CORE-270): the ports of --start-blocked released by a remote admin (ui_port
            port.unblock_all with confirm, only with gui.remote_system) - as release_request_task, but its own audit
            line 'ports_release_remote' and a notice (warn) at the core. True if the ports were released. """
        if not self._start_block:
            return False
        from cfg.log_helpers import safe_text
        account = safe_text(str(getattr(rec, 'account', '') or '?'), 12)
        login = str(getattr(rec, 'id', '') or '')
        self._start_block = False
        self.port_manager.unblock_all_ports()
        mode = '?'
        try:
            mode = str(self.get_security().incoming_mode())
        except Exception as ex:     # noqa: the mode is only named
            logger.error(f"PH: saved incoming mode unknown: {ex!r}")
        logger.warning(f"PH: ports released remotely by {account} ({login}, remote GUI, --start-blocked); "
                       f"saved incoming mode applies: {mode}")
        try:
            sec = self.get_security()
            sec.audit('port', 'ports_release_remote', by=account, login=login, mode=mode, opened=(mode == 'allow'))
            sec.notice('gui', 'ports_release_remote', severity='warn',
                       text=f'Remote GUI: {account} released the ports held closed by --start-blocked '
                            f'(incoming mode {mode})')
        except Exception as ex:     # noqa: the audit never undoes the release
            logger.error(f"PH: remote release audit not written: {ex!r}")
        return True

    def request_restart(self, by: str = '', call: str = '') -> bool:
        """ Normal end (data saved) and a new start of PoPT afterwards (core/restart.py; as a systemd service the
            service manager starts it again). by: who asks ('prp', 'gui', ...), call: the station, for the audit.
            False when PoPT cannot stop on its own (no stop request attached) or a restart is already asked for.
            Never raises. """
        stop = getattr(self, '_stop_request', None)
        if stop is None:
            logger.error(f"PH: restart by {by or '?'} refused: no stop request attached")
            return False
        if self.restart_by or getattr(self, '_closing', False) or stop.is_set():
            # a second request() would end the process at once (ShutdownRequest: second signal)
            logger.warning(f"PH: restart by {by or '?'} ignored: PoPT is already ending")
            return False
        self.restart_by = str(by or 'unknown')
        try:
            from core.security import get_security
            get_security().audit('core', 'restart', call=str(call or ''), by=self.restart_by)
        except Exception as ex:     # noqa: the audit never stops the restart
            logger.error(f"PH: restart audit not written: {ex!r}")
        logger.warning(f"PH: restart by {self.restart_by}{' (' + str(call) + ')' if call else ''}")
        try:
            stop.request(f'restart by {self.restart_by}')
        except Exception as ex:     # noqa: never raise to the caller (PRP port thread)
            logger.error(f"PH: restart request failed: {ex!r}")
            self.restart_by = ''
            return False
        return True

    def data_dir_ok(self) -> bool:
        """ the data folder is still the one PoPT started with (not removed, renamed or replaced); True when that
            is not known (core stand-ins in tests, a folder that could not be read at the start) """
        start = getattr(self, '_data_dir_id', None)
        return start is None or data_dir_id() == start

    def close_popt(self, save=True):
        """ save=False: nothing is written (failed init). Every step runs, also after a failing one. """
        if getattr(self, '_closing', False):
            logger.warning("PH: close_popt already running/done")
            return
        self._closing   = True
        logger.info("PH: Closing PoPT")
        if save and not self.data_dir_ok():
            # diag F: the folder was renamed or removed while PoPT ran; others create a new, half 'data' then.
            # Writing into it would leave a config without ports/stations: the next start asks for a new setup.
            logger.critical(f"PH: the data folder {os.path.abspath(CFG_data_path)} is gone or was replaced "
                            f"while PoPT ran - nothing is saved at the end")
            save = False
        step = self._close_step
        # Web first: no new web logins/requests while the rest closes (KOORDINATION>CORE-16)
        step('web', self._stop_web)
        # Notifications first: the stop message goes out, closing ports are no 'port down'
        notify_hub = getattr(self, '_notify', None)
        if notify_hub is not None:
            # the stop message first, then uninstall: uninstall drops the BBS provider of pr_mail, the stop message
            # found 'BBS not running' and was lost (live log, KOORDINATION R71)
            step('notify', notify_hub.stop, timeout=3.0)
            step('notify uninstall', uninstall_notify)
        # Services end their own work first (BBS forward, connections PRIO 34, ...) while everything still runs
        if self._shutdown is not None:
            step('services', self._shutdown.run, port_id=None)
        # DX mode ends with PoPT (nothing stored to undo; the areas close themselves)
        if self._dx_mode is not None:
            step('DX mode', self._dx_mode.close)
        # self.block_all_ports(1)
        self.is_running = False
        # Own core tasker thread (no GUI): let it finish its loop before closing modules
        if self._core_tasker is not None:
            step('core tasker', self._core_tasker.stop, timeout=5)
        sched = getattr(self, '_scheduled_tasker', None)
        if hasattr(sched, 'stop_plot_export'):
            step('plot export', sched.stop_plot_export, timeout=10.0)     # PRIO 184 rest e: a draw may end
        # PRIO 164 S3: one last block; from now on the sources write on their own (save paths below)
        if self._stat_batch is not None:
            step('statistics batch', stop_stat_batch, timeout=3.0)
        # before save_popt_data: its save_conn_hist does the last forced write itself
        if self._conn_hist_worker is not None:
            step('connection history', self._conn_hist_worker.stop, timeout=2.0)
        if self.ui_jobs is not None:
            step('ui jobs', self.ui_jobs.stop, timeout=2.0)
        # nobody collects for the Tk window any more: events of other threads must not fill its queue
        step('ui unsubscribe', self._unsubscribe_tk)
        if self.ui_snapshots is not None:
            step('ui snapshots', self.ui_snapshots.close)
        if self._ui_cfg_detach is not None:
            step('ui cfg listener', self._ui_cfg_detach)
        if self._cmdlog_detach is not None:
            step('command log listener', self._cmdlog_detach)
        if self._variant_detach is not None:
            step('text variant listener', self._variant_detach)
        if self._block_notify_detach is not None:
            step('block list listener', self._block_notify_detach)
        step('box mail hub', self._detach_boxmail)     # also after a half start (R62b): the tap is off then
        if self._routing_engine is not None:
            step('routing', self._routing_engine.stop)
        if self._statistics is not None:
            step('statistics', self._statistics.stop, timeout=2.0)
        # close_sound_PH: True = was already closed, False = closing it now
        if self._sound is not None:
            step('sound', lambda: logger.info("PH: sound module " + ("already closed" if self.close_sound_PH()
                                                                      else "closing")))
        # APRS
        logger.info("PH: Closing APRS-Client")
        self._close_msg("Closing APRS-Client")
        step('APRS', self._close_aprs_ais)
        # MQTT (PRIO 107): 'offline' and disconnect while the rest still runs; before the automation
        if self._mqtt_detach is not None:
            step('mqtt listener', self._mqtt_detach)
            self._mqtt_detach = None
        mqtt = getattr(self, '_mqtt', None)
        if mqtt is not None:
            step('mqtt', mqtt.stop, timeout=3.0)
            self._mqtt = None
        # Rule core: no more actions before GPIO sets the rest values
        automation = getattr(self, '_automation', None)
        if automation is not None:
            step('automation', automation.stop)
        # Sensors (reads the GPIO snapshot: stop before GPIO)
        sensors = getattr(self, '_sensors', None)
        if sensors is not None:
            step('sensors', sensors.stop)
        # GPIO
        step('GPIO edge inputs', stop_edge_inputs)
        if hasattr(self._gpio, 'close_gpio_pins'):
            logger.info("PH: Closing GPIO")
            self._close_msg("Closing GPIO")
            step('GPIO', self._gpio.close_gpio_pins)
        # Pipes
        if getattr(self, 'pipe_manager', None) is not None:
            logger.info("PH: Closing Pipes")
            step('pipes', self.pipe_manager.close_all)
        # Ports
        step('timing automatic', stop_timing_auto)
        if getattr(self, 'port_manager', None) is not None:
            step('ports', self.port_manager.close_all_ports)
        # R49 (Testwache R48, AX25>USERDB-3): the peer_params writer after the ports, so the records of the links
        # that ended at the exit (DisconnectAll in 'services', closing ports) are written; then the store closes,
        # before 'save' and 'database'
        # P99: the last part records of the receive quality before the peer_params writer ends
        step('receive quality', stop_rx_quality)
        # A12: after the ports - the end lines of the links that ended at the exit are in the history too
        step('ui history', ui_history.stop, self, save=save)
        if self._peer_params_writer is not None:
            step('peer_params writer', stop_peer_params_writer, timeout=EXIT_FLUSH_S + 1.0, flush_s=EXIT_FLUSH_S)
        step('peer_params store', close_peer_params, self._peer_params)
        # Managed programs after the ports (KISS ports end cleanly first); only own ones (P-15)
        step('external programs', shutdown_ext_process, getattr(self, '_ext_process', None),
             relinker=getattr(self, '_ext_relink', None))
        # Security (after the ports: saves bans and statistics)
        if self._security is not None:
            logger.info("PH: Closing Security")
            step('security', self._security.stop)
            step('security uninstall', uninstall_security)
        # BBS
        if hasattr(self._bbs, 'close'):
            logger.info("PH: Closing BBS")
            self._close_msg("Closing BBS")
            step('BBS', self._bbs.close)
        # Save Date
        if save:
            step('save', self.save_popt_data)
            step('config writer', POPT_CFG.close_saves, timeout=10)    # K2: write pending saves, end the writer
        # Closing SQL-DB
        if self._db is not None:
            logger.info("PH: Closing SQL-DB")
            self._close_msg("Closing SQL-DB")
            step('database', self._close_DB)
        if self._thread_manager is not None:
            logger.info("PH: Checking GC-Threads..")
            step('threads', self._thread_manager.wait_for_GC_threads)
        self._ph_end = True

    def _start_autosave(self, jobs):
        th = getattr(self, '_autosave_thread', None)
        if th is not None and th.is_alive():
            # the last one still writes (a slow disk): its data is at most one interval old, nothing is lost
            log_throttled(logger, logging.WARNING, 'autosave_busy',
                          'PH: autosave of MH/User-DB skipped, the last one is still running')
            return
        th = threading.Thread(target=PoPTCore._run_autosave, args=(jobs,), name='Autosave', daemon=True)
        self._autosave_thread = th
        th.start()

    @staticmethod
    def _run_autosave(jobs):
        for name, fnc in jobs:
            t0 = time.monotonic()
            try:
                fnc()
            except Exception:       # noqa: one failing part must not stop the others
                logger.exception(f"PH: autosave of {name} failed")
                continue
            took = time.monotonic() - t0
            if took > 1.0:
                logger.info(f"PH: autosave of {name} took {took:.1f} s")

    def _wait_autosave(self, timeout=60.0):
        """ end of PoPT: a running autosave writes the same files - let it finish first """
        th = getattr(self, '_autosave_thread', None)       # core stand-ins in tests have none
        if th is None or th is threading.current_thread() or not th.is_alive():
            return
        logger.info("PH: waiting for the running autosave")
        th.join(timeout)
        if th.is_alive():
            logger.error(f"PH: autosave still running after {timeout:.0f} s, saving anyway")

    def get_ph_end(self):
        """ True when close_popt() is done """
        return self._ph_end

    def close_sound_PH(self):
        if self._sound.is_quit():
            return True
        self._sound.close_sound()
        return False

    #######################################################################
    # Saving Cfg/MH/Data
    def save_popt_data(self, background=False):
        """ background=True: the autosave of the core tasker (KOORDINATION>CORE-25). MH and User-DB, the slow
        parts (measured 0.3 s with default sizes, about 1.2 s with 5000 and over 4 s with 20000 User-DB
        entries, hourly overloads of the tasker), are written by the thread 'Autosave'; both take their snapshot
        under their own lock and write outside of it. The rest stays here (small, not checked for threads).
        background=False (end of PoPT): everything here, after a running autosave thread. """
        if background and not PoPTCore.data_dir_ok(self):     # class call: core stand-ins in tests
            # the data folder is gone or replaced (diag F): a save would start a new, half data folder
            log_throttled(logger, logging.ERROR, 'autosave_data_dir',
                          f"PH: autosave skipped: the data folder {os.path.abspath(CFG_data_path)} is gone or was "
                          f"replaced while PoPT ran")
            return
        logger.info("PH: Save PoPT-Data")
        if not background:
            PoPTCore._wait_autosave(self)
        slow = []
        # MH
        if self._mh:
            logger.info("PH: Save MH-Data")
            push_rx_days()          # PRIO 162: the receive quality day values into the MH before it is saved
            slow.append(('MH', self._mh.save_mh_data))
            logger.info("PH: Save Port Statistic-Data")
            self._mh.save_PortStat()
            self._mh.save_conn_hist()
            # gui_pacman is the GUI's area (cfg_mirror.GUI_AREAS): the window saves its paths itself, the core
            # writing them here would overwrite it (KOORDINATION>CORE-104, GUI>KOORDINATION-334)
            self._mh.save_netplan_data()
        slow.append(('User-DB', USER_DB.save_data))
        if getattr(self, 'net_live', None) is not None:         # core stand-ins in tests have none
            from core.netgraph.live import save_store
            save_store(self)            # into the config area, written with the config save below
        if background:
            PoPTCore._start_autosave(self, slow)
        else:
            PoPTCore._run_autosave(slow)
        self._mcast_server.mcast_save_cfgs()
        # one config save per autosave (CONFIG-24). S1 U3: with a window collecting events it hears 'save_all';
        # its save task requests the config after the GUI state, or the Tk adapter requests it when the window
        # declines (quitting). close_popt unsubscribes the window before its own save: then it is requested here
        if not PoPTCore._ui_save_all(self):
            POPT_CFG.request_save()     # K2: written by the background writer (cfg/cfg_writer.py)
        # Planner history file (PRIO 69 S1b, planner_cfg history_file, off by default)
        sched = getattr(self, '_scheduled_tasker', None)     # absent in core stand-ins (tests)
        if hasattr(sched, 'save_history'):
            sched.save_history()

    #######################################################################
    # BBS
    def _init_bbs(self):
        if self._bbs is None:
            try:
                self._bbs = BBS(self)
            except bbsInitError as ex:
                logger.error(f"PH: BBS init failed: {ex}")
                self._bbs = None

    #######################################################################
    # SQL-DB
    def _init_DB(self):
        ###############
        # Init DB
        if not self._db.error:
            # DB.check_tables_exists('bbs')
            # TODO optional Moduls for minimum config
            self._db.check_tables_exists('bbs')
            # self._db.check_tables_exists('user_db')
            self._db.check_tables_exists('aprs')
            self._db.check_tables_exists('port_stat')
            # self._db.check_tables_exists('mh')
            self._db.update_db_tables()
            if self._db.error:
                raise SQLConnectionError
        else:
            raise SQLConnectionError

    def _close_DB(self):
        flush = getattr(self._db, 'aprsWX_flush_pending', None)
        if callable(flush):
            try:
                flush()                 # PRIO 164 S3b: WX rows a slow last StatBatch block left behind
            except Exception as ex:     # noqa: BLE001 - the database closes anyway
                logger.error(f'PH: APRS-WX rows not written at the end: {ex!r}')
        self._db.close_db()

    #######################################################################
    # APRS
    def _start_dx_mode(self):
        """ Builds the DX mode and hands its read-only queries to BBS and routing (their hooks, PRIO 53 E3-E5).
        None on an error: every area then works as without DX mode """
        try:
            from core.dx_mode import DxMode
            dx = DxMode(self)
        except Exception as ex:
            logger.error(f"PH: DX mode init failed: {ex!r}", exc_info=True)
            return None
        for owner, setter, query in ((self._bbs, 'set_port_quiet_query', dx.beacons_quiet),
                                     (self._routing_engine, 'set_dx_factor_query', dx.nodes_factor)):
            fnc = getattr(owner, setter, None)
            if callable(fnc):
                try:
                    fnc(query)
                except Exception as ex:
                    logger.error(f"PH: DX mode: {setter} failed: {ex!r}")
        mh = getattr(self, '_mh', None)
        if mh is not None and hasattr(mh, 'add_station_alarm_listener'):
            try:
                mh.add_station_alarm_listener(dx.on_station_alarm)      # X-H: auto start only for chosen reasons
                dx.station_alarm_on = True
            except Exception as ex:
                logger.error(f"PH: DX mode: station alarm listener failed: {ex!r}")
        if dx.was_active:
            logger.info("PH: DX mode was on when PoPT ended; it stays off (switch it on again by hand)")
        return dx

    def _start_net_inventory(self):
        """ Net inventory of DEV-UserDB (core/net_inventory): None when switched off, without DB or when the
        module is not there; registers its own shutdown step. Never stops the core start """
        try:
            from core.net_inventory.runtime import start_net_inventory
        except ImportError:
            return None
        try:
            return start_net_inventory(self, self._shutdown)
        except Exception as ex:
            logger.error(f"PH: net inventory start failed: {ex!r}", exc_info=True)
            return None

    def _start_stat_batch(self):
        """ core/stat_batch.start with the sources of this PoPT; None (they write as before) on any fault """
        try:
            from ax25.ax25_l3.peer_params import batch_drain
            from core.stat_batch import start
            mh = self._mh
            port_stat = getattr(mh, 'port_statistic', None)
            sources = [('conn_hist', mh.conn_hist_task, True)]
            if port_stat is not None:
                sources.append(('port_stat', port_stat.batch_flush, False))
            sources.append(('peer_params', lambda: batch_drain(self.get_peer_params), False))
            sources.append(('aprs_wx', self._stat_batch_wx, False))        # S3b
            return start(self.get_database, sources)
        except Exception as ex:     # noqa: BLE001 - never stops the core start
            logger.error(f'PH: StatBatch not started, statistics minute by minute: {ex!r}')
            return None

    def _stat_batch_wx(self) -> int:
        """ PRIO 164 S3b: the StatBatch's source for the APRS-WX rows kept by the database """
        flush = getattr(self.get_database(), 'aprsWX_flush_pending', None)
        return flush() if callable(flush) else 0

    def _start_peer_params(self):
        """ UserDB/peer_params.start_peer_params; None on error, never stops the core start """
        try:
            from UserDB.peer_params import start_peer_params
            return start_peer_params(self, self._shutdown)
        except Exception as ex:
            logger.error(f"PH: peer params start failed: {ex!r}")
            return None

    def _start_peer_params_writer(self):
        """ R48 (KOORDINATION>AX25-74): peer parameters are written in their own thread, not in the core tasker;
            None: the tasker writes as before """
        try:
            return start_peer_params_writer(self.get_peer_params)
        except Exception as ex:
            logger.error(f"PH: peer_params writer not started: {ex!r}")
            return None

    def get_peer_params(self):
        """ PeerParamsStore of the running PoPT, or None (start failed); its reads give None without DB """
        return getattr(self, '_peer_params', None)

    def reload_net_inventory(self):
        """ B7: the settings page saved 'net_inventory' - start, stop or restart it in the background (stopping
        writes the last sightings; never in the Tk thread) """
        def run():
            try:
                from core.net_inventory.runtime import reload_locked
                reload_locked(self, lambda: self._net_inventory,
                              lambda inv: setattr(self, '_net_inventory', inv), self._shutdown)
            except Exception as ex:
                logger.error(f"PH: net inventory reload failed: {ex!r}", exc_info=True)
        thread = threading.Thread(target=run, name='NetInventoryReload', daemon=True)
        thread.start()
        return thread

    def net_inventory_running(self) -> bool:
        inv = self._net_inventory
        try:
            return bool(inv is not None and inv.summary().get('running'))
        except Exception:       # diagnosis only: an inventory that cannot say counts as not running
            return False

    def init_aprs_ais(self, aprs_obj=None):
        """ TODO self.sysmsg_to_gui( bla + StringTab ) """
        logger.info("PH: APRS-AIS Init")
        if aprs_obj is None:
            self._aprs_ais = APRSmain(self)
        else:
            logger.info("PH: APRS-AIS ReInit")
            self._aprs_ais = aprs_obj
        if self._aprs_ais is None:
            logger.error("PH: APRS-AIS Init Error! No aprs_ais !")
            return False

        th = threading.Thread(target=self._aprs_ais.ais_rx_task, name='ais_rx_task')
        if not self._thread_manager.add_thread(th):
            logger.error("PH: APRS-AIS Init Error! Can't start AIS Thread")
            return False
        # S1 U7: the APRS monitor window takes the new object in the Tk thread (Tk adapter: set_ais_obj)
        if self.ui_events is not None:
            self.ui_events.publish('aprs_ais_changed')
        logger.info("PH: APRS-AIS Init complete.")
        return True

    def _close_aprs_ais(self):
        """ TODO self.sysmsg_to_gui( bla + StringTab ) """
        if self._aprs_ais is None:
            return False
        logger.info("PH: closing APRS-AIS ...")
        self._aprs_ais.save_conf_to_file()
        self._aprs_ais.ais_close()
        del self._aprs_ais
        self._aprs_ais = None
        return True

    #######################################################################
    # Scheduled Tasks
    def insert_SchedTask(self, sched_cfg, conf):
        if hasattr(self._scheduled_tasker, 'insert_scheduler_Task'):
            self._scheduled_tasker.insert_scheduler_Task(sched_cfg, conf)
    """
    def del_SchedTask(self, conf):
        if hasattr(self._scheduled_tasker, 'del_scheduler_Task'):
            self._scheduled_tasker.del_scheduler_Task(conf)
    """

    def del_SchedTask_by_typ(self, typ: str):
        if hasattr(self._scheduled_tasker, 'del_scheduler_Task_by_Typ'):
            self._scheduled_tasker.del_scheduler_Task_by_Typ(typ)

    def start_SchedTask_man(self, conf):
        if hasattr(self._scheduled_tasker, 'start_scheduler_Task_manual'):
            return self._scheduled_tasker.start_scheduler_Task_manual(conf)
        return None

    def reinit_beacon_task(self):
        if hasattr(self._scheduled_tasker, 'reinit_beacon_tasks'):
            self._scheduled_tasker.reinit_beacon_tasks()

    def init_AutoMail_tasks(self):
        if hasattr(self._scheduled_tasker, 'init_SchedMail_tasks'):
            self._scheduled_tasker.init_SchedMail_tasks()

    def reinit_AutoMail_tasks(self):
        if hasattr(self._scheduled_tasker, 'reinit_SchedMail_tasks'):
            self._scheduled_tasker.reinit_SchedMail_tasks()

    def reinit_aprs_beacon_task(self):
        if hasattr(self._scheduled_tasker, 'reinit_aprs_beacon_tasks'):
            self._scheduled_tasker.reinit_aprs_beacon_tasks()

    def get_scheduled_tasker(self):
        return self._scheduled_tasker

    ######################################################
    # Port Manager
    def get_all_ports(self):
        return self.port_manager.get_all_ports()

    def get_all_port_ids(self):
        return list(self.port_manager.ax25_ports.keys())

    def get_port_by_index(self, index: int):
        return self.port_manager.get_port_by_index(index)

    ##################################
    # Connection Handling
    def get_all_connections(self, with_null=False):
        return self.connection_manager.get_all_connections(with_null)

    ######################################
    # Monitor Buffer Stuff
    def update_monitor(self, ax25frame_conf: dict):
        """ Called from AX25Port """
        # PRP einmal hier dekodieren (Mitlesbarkeit), alle Monitore rendern nur
        try:
            MON_DECODER.feed(ax25frame_conf)
        except Exception as e:
            logger.warning(f"PRP-Mon decoder: {e}")
        # S2 monitor stream (core/ui_port/streams): once read, it replaces the GUI monitor buffer
        streams = self.ui_streams
        if streams is not None and streams.mon_on:
            streams.feed_monitor(ax25frame_conf)
        # GUI Monitor: without GUI nobody reads it (it would only fill up and report drops every minute)
        elif self._gui_app or self._gui is not None:
            self._monitor_buffer.buffer_write(dict(ax25frame_conf))
        # PRP Monitor - N174 R2: only while a connection reads it (set by update_remote_monitor_task, 1 s);
        # before, every frame filled the buffer without any reader (1000 frames, 5-7 MB under load)
        if self._remote_mon_wanted:
            self._remote_monitor_buffer_tx.buffer_write(dict(ax25frame_conf))
        # CLI Monitor
        self._cliMon_manager.add_mon_to_buffer(dict(ax25frame_conf))
        # App monitors (TNC2-EMU): must not block, errors stay here
        for fnc in self._mon_listeners:
            try:
                fnc(dict(ax25frame_conf))
            except Exception as e:
                logger.error(f"Monitor listener {fnc!r}: {e!r}")

    def add_monitor_listener(self, fnc):
        """ fnc(ax25frame_conf) for every monitored frame (port threads; must never block). """
        with self._mon_listeners_lock:
            if fnc not in self._mon_listeners:
                self._mon_listeners = tuple(self._mon_listeners) + (fnc,)     # new tuple: readers need no lock

    def remove_monitor_listener(self, fnc):
        with self._mon_listeners_lock:
            self._mon_listeners = tuple(f for f in self._mon_listeners if f != fnc)

    def get_monitor_data(self):
        data = self._monitor_buffer.buffer_read_n(MON_BATCH_TO_PROCESS)
        return data

    ######################################
    # QSO data without GUI
    def is_gui_app(self):
        return self._gui_app

    def qso_drain_task(self):
        """
        Core tasker (0.5 s): without an attached GUI nobody reads conn.rx_tx_buf_guiData.
        AX25Conn.conn_cleanup() waits for that buffer to be empty, so move it to the QSO store.
        Side-effect free iteration (not get_all_connections(), it renumbers ch_index).
        """
        # S2 QSO stream switched on: the core tasker drains the connections with a channel (ui_task), and channel 0
        # (connections without a channel) goes to the QSO store here, with a window too (GUI>KOORDINATION-301 1)
        streamed = bool(getattr(self.ui_streams, 'qso_on', False))
        if self._gui is not None and not streamed:
            return 0
        n = 0
        for port in list(self.port_manager.ax25_ports.values()):
            conns = getattr(port, 'connections', None)
            if not conns:
                continue
            for conn in list(conns.values()):
                if conn is not None and not (streamed and getattr(conn, 'ch_index', 0)):
                    n += self._qso_store.drain_conn(conn)
        l4_sessions = getattr(self.connection_manager, 'l4_sessions', {})
        for conn in list(l4_sessions.values()):
            if conn is not None and not (streamed and getattr(conn, 'ch_index', 0)):
                n += self._qso_store.drain_conn(conn)
        return n

    def get_qso_store(self):
        return self._qso_store

    def mon_drop_report_task(self):
        """
        Core tasker (30 s): monitor buffers are bounded (BoundedBuffer), frames are dropped
        when nobody reads them. Report the count at most once a minute, only if > 0.
        """
        now = time.monotonic()
        if now < self._mon_drop_report_t:
            return
        self._mon_drop_report_t = now + MON_DROP_REPORT_S
        for name, buf in (('monitor', self._monitor_buffer),
                          ('remote monitor', self._remote_monitor_buffer_tx)):
            dropped = buf.get_dropped(reset=True)
            if dropped:
                logger.warning(f"PH: {name} buffer full (max {buf.maxlen}), {dropped} frames dropped")

    def db_nightjob_task(self):
        """ 30 Sec Task: starts the nightly DB backup/check when due (worker thread) """
        self._db_nightjob.task()

    def db_state_task(self):
        """ Core tasker (1 s), L2: a database lost in operation -> system line in the monitor, notification
            'database'/'db_lost' (category of DEV-Plan-Headless; a hub without it drops it) and one ERROR line """
        if not getattr(self, '_db_fallback_shown', True):
            self._db_fallback_shown = True
            fallback = (self.get_db_state() or {}).get('fallback')
            if fallback:
                text = db_fallback_text(POPT_CFG.get_guiCFG_language())
                logger.warning(f"PH: {text} ({fallback})")
                try:
                    self.api.sysmsg_to_gui(text)
                except Exception as ex:
                    logger.debug(f"PH: db fallback sysmsg: {ex!r}")
        q = getattr(self, '_db_lost_q', None)
        while q is not None:
            try:
                state = q.get_nowait()
            except queue.Empty:
                return
            text = db_lost_text(state, POPT_CFG.get_guiCFG_language())
            logger.error(f"PH: {text}")
            try:
                self.api.sysmsg_to_gui(text)
            except Exception as ex:     # the monitor may be gone (GUI closing); the log line stays
                logger.debug(f"PH: db lost sysmsg: {ex!r}")
            from core import notify
            # one category 'database' for all DB cases (L2 here, L18 db_none/db_fallback/conn_hist_cut by
            # DEV-Statistik): one switch for the user; the key tells the case
            notify.publish('database', text, detail=f"{(state or {}).get('backend', '') or '?'}: "
                                                    f"{(state or {}).get('reason', '') or ''}", key='db_lost')

    def get_db_state(self):
        """ L2: {'ok', 'backend', 'lost_since', 'reason', 'dropped'} of DEV-DB (any thread, no DB access), or
            None with a DB layer without it. No caller yet (only tests): the 'database lost' alarm runs through the
            core tasker. Meant for a status display (status block, plan view, web) when one shows the DB state. """
        fnc = getattr(getattr(self, '_db', None), 'db_state', None)
        if not callable(fnc):
            return None
        try:
            return dict(fnc())
        except Exception as ex:
            logger.debug(f"PH: db_state: {ex!r}")
            return None

    def get_db_nightjob(self):
        """ get_status(), add_listener(cb) - see core/db_nightjob.py """
        return self._db_nightjob

    def get_shutdown_coordinator(self):
        """ register(ShutdownStep), add_listener(cb) - see core/shutdown_steps.py """
        return self._shutdown

    ######################################
    # Remote Monitor Stuff
    def update_remote_monitor_task(self):
        """ Remote Monitor over ax25 | 1 Sec Task"""
        conns = list(self.get_all_connections().values())
        self._remote_mon_wanted = self._remote_mon_readers(conns)
        if not self._remote_mon_wanted:
            self._remote_monitor_buffer_tx.buffer_clear()   # the last reader left: drop what it did not take
            return
        data = self._remote_monitor_buffer_tx.buffer_read_n(30)  # 22 Pi4
        if not data:
            return
        for conn in conns:
            for ax25frame_conf in data:
                conn.remote_monitor_update_tx(ax25frame_conf)

    @staticmethod
    def _remote_mon_readers(conns) -> bool:
        """ N174 R2: True if one connection has the remote monitor on (PRP cli_rem_mon/gui_rem_mon). A connection
        without wants_remote_monitor() counts as a reader, so an unknown kind keeps the old behaviour. """
        for conn in conns:
            wants = getattr(conn, 'wants_remote_monitor', None)
            if wants is None:
                return True
            try:
                if wants():
                    return True
            except Exception as ex:     # a broken connection must not stop the monitor of the others
                logger.debug(f"Remote monitor: wants_remote_monitor failed: {ex!r}")
                return True
        return False

    def handle_remote_monitor_rx(self, ax25pack: dict, remote_uid: str):
        """ Called fm prp._remote_mon_rx_process """
        if self._gui_target('remote_monitor_update_gui', 'remote monitor frame') is not None:
            self._ui_prp('remote_mon', remote_uid, ax25pack)        # S1 U3: as UI event

    def handle_prp_response(self, resp: str, remote_uid: str):
        """ Called fm prp """
        if self._gui_target('prp_response_update', 'PRP response') is not None:
            self._ui_prp('response', remote_uid, resp)              # S1 U3: as UI event

    def _gui_target(self, method: str, what: str):
        """ GUI for a PRP display call, or None. Headless (no GUI) the data has no reader: dropped
        quietly (throttled DEBUG, R34). A GUI without the method is a real fault: throttled ERROR. """
        gui = getattr(self, '_gui', None)
        if gui is None:
            log_throttled(logger, logging.DEBUG, ('popt_core_no_gui', method),
                          f"PRP: no GUI, {what} dropped")
            return None
        if not hasattr(gui, method):
            log_throttled(logger, logging.ERROR, ('popt_core_gui_method', method),
                          f"PRP: GUI has no '{method}', {what} dropped")
            return None
        return gui

    ######################
    # Getta
    @property
    def thread_manager(self):
        return self._thread_manager

    @property
    def get_core_tasker(self):
        return self._core_tasker

    def core_tasker_running(self) -> bool:
        """ True while the core tasker still runs its rounds (engine.core_task, bbs tasker, ...).
        False during the core start, at GUI exit (GUI loop stopped) and after close: then work
        queued for the tasker must be done by the caller (DEV-NetRom D6/S1). Any thread. """
        tasker = getattr(self, '_core_tasker', None)
        try:
            return bool(tasker is not None and tasker.is_ticking())
        except Exception:
            return False

    def wake_routing_task(self):
        """ Any thread: engine.core_task runs in the next tasker round (not up to 0.5 s later) """
        tasker = getattr(self, '_core_tasker', None)
        if tasker is not None:
            tasker.wake_routing()

    def get_gui(self):
        return self._gui

    def get_aprs_ais(self):
        return self._aprs_ais

    @property
    def get_MH(self):
        """ The MH list as a PROPERTY (no call: popt_core.get_MH). Old name, kept for its many callers;
            new code uses get_mh(). gui/guiMain has get_MH() as a METHOD - mixing the two up made several
            MH lookups fail quietly (R41, tests/test_core_get_mh_usage.py) """
        return self._mh

    def get_mh(self):
        """ The MH list (ax25MHList.MH). The one form for new code, as get_mh() on PoPTCore and guiMain """
        return self._mh

    def get_stat_timer(self):
        return self._start_time

    def get_sound_modul(self):
        return self._sound

    def get_database(self):
        return self._db

    def get_userDB(self):
        return self._userDB

    def get_bbs(self):
        return self._bbs

    def get_dx_mode(self):
        """ DX mode (core/dx_mode.DxMode) or None """
        return getattr(self, '_dx_mode', None)

    def get_mcast_server(self):
        return self._mcast_server

    def get_GPIO(self):
        return self._gpio

    def get_sensors(self):
        return self._sensors

    def get_automation(self):
        return getattr(self, '_automation', None)

    def get_loConverse(self):
        return self._local_conv_obj

    @property
    def userDB(self):
        return self._userDB

    @property
    def CliMonManager(self):
        return self._cliMon_manager

    def get_security(self):
        return self._security

    def get_notify(self):
        """ Notification hub (core/notify) or None """
        return getattr(self, '_notify', None)

    def get_ext_process(self):
        """ ExtProcessManager (core/ext_process): snapshot(), get_log(), start/stop/restart by name """
        return getattr(self, '_ext_process', None)

    def get_routing_engine(self):
        return self._routing_engine

    def get_statistics(self):
        return self._statistics
    ######################
    # GUI Handling
    def set_gui(self, gui=None):
        """ PreInit: Set GUI Var """
        logger.info('PH: GUI set')
        if gui is not None:
            self._gui = gui
            self._keep_tk_sub(getattr(gui, 'ui_event_sub', None))
            if self.ui_snapshots is not None:
                # GUI>KOORDINATION-295 a: windows read snapshots while they are built, before the first core round
                self.ui_snapshots.prime()
            self._security_load_to_monitor()
            # L3/L4 (KOORDINATION>CONFIG-42): config notices kept since the config was loaded, and later ones,
            # go to the monitor as system messages
            cfg_notices.set_sink(self._show_cfg_notice)
        else:
            self._unsubscribe_tk()

    def gui_detached(self) -> bool:
        """ R81 'close the GUI only' (PLAN-HEADLESS>CORE-42): the Tk window is gone, its loop ended - the core runs
        on. Forgets the window (its UI event subscription, the config notice sink: notices are kept again until a
        window comes) and hands the beat to an own thread (fast UI jobs wake it). The sound module stays: it plays
        from its own threads, without Tk. Ports, rights and listeners unchanged; close_popt does not run.
        Idempotent; True: the core beats on """
        if not self.is_running:
            return False
        self._gui = None
        self.set_gui(None)
        cfg_notices.set_sink(None)
        tasker = self._core_tasker
        if tasker is None:
            return False
        ok = tasker.start_own()
        logger.info('PH: GUI closed, the core runs on' + ('' if ok else ' - NO core thread'))
        return ok

    def gui_attached(self) -> bool:
        """ R81: a new GUI is built in the calling thread (Tk) - its loop beats the core again. The own thread ends
        after its round (is_running stays). True: the caller builds the GUI now (it calls set_gui as at the
        start); False: the core thread is still in a round (stop_own timeout) - no GUI now, never two beats """
        if not self.is_running:
            return False
        tasker = self._core_tasker
        if tasker is None:
            return False
        ok = tasker.stop_own()
        if ok:
            self.ui_tasker_thread = threading.current_thread()
            logger.info('PH: GUI back, it beats the core')
        return ok

    def _security_load_to_monitor(self):
        """ L29 (gap audit r42 part 2): stored bans / call bans / notices that could not be read at the start
            started empty (blocked hosts come in again) - one system line in the monitor, the notice is in the
            Security Center. Never stops the GUI start. """
        try:
            names = [name for name, _kind in (getattr(self._security, 'load_problems', None) or [])]
            if names:
                from fnc.str_fnc import get_strTab
                self.api.sysmsg_to_gui(get_strTab('sec_sysmsg_load_failed', POPT_CFG.get_guiCFG_language())
                                       .format(', '.join(names)))
        except Exception as ex:
            logger.error(f'PH: security load problems not shown in the monitor ({type(ex).__name__})')

    def _show_cfg_notice(self, key: str, args: tuple):
        from fnc.str_fnc import get_strTab
        self.api.sysmsg_to_gui(get_strTab(key, POPT_CFG.get_guiCFG_language()).format(*args))

    def _keep_tk_sub(self, own):
        """ S1 U8/U8b: the Tk window subscribed itself in the Tk thread (gui/guiMain/ui_events_tk.TkUiCollector) and
        drains it in its tasker. The core only keeps it: save_all goes there while it is active, close_popt
        unsubscribes it. A window without its own subscription gets no UI events (no Tk adapter since U8b) """
        if own is not None and not callable(getattr(own, 'drain', None)):
            own = None
        old = self._ui_tk_sub
        if old is not None and old is not own and self.ui_events is not None:
            self.ui_events.unsubscribe(old)
        self._ui_tk_sub = own
        if own is None:
            logger.info('PH: the window has no UI event subscription: no alarms, channel or LivePath updates')

    def _unsubscribe_tk(self):
        sub, self._ui_tk_sub = self._ui_tk_sub, None
        if sub is not None and self.ui_events is not None:
            self.ui_events.unsubscribe(sub)

    def get_ui_events(self):
        return self.ui_events

    def _ui_prp(self, kind: str, uid: str, data):
        events = getattr(self, 'ui_events', None)
        if events is not None:
            events.publish('prp', kind=kind, uid=str(uid), data=data)

    def _ui_save_all(self) -> bool:
        """ S1 U3: autosave tells the window ('save_all'). True = the Tk window collects events: the config save
        is requested there (by its save task after the GUI state, or by the Tk adapter if the window declines).
        False = no window: the caller requests it """
        events, sub = getattr(self, 'ui_events', None), getattr(self, '_ui_tk_sub', None)
        if events is None or sub is None or not getattr(sub, 'active', False):
            return False
        events.publish('save_all')
        return True

    def ui_save_declined(self) -> bool:
        """ S2 (GUI>KOORDINATION-295 b): the window heard save_all but stores nothing (quitting; command
        core.save_declined). The core decides: while close_popt runs, its own save writes the config (nothing
        here); else the config is written now without the window's state. True = a save was requested """
        if getattr(self, '_closing', False):
            return False
        return POPT_CFG.request_save() is not False

    def ui_task(self):
        """ Core tasker, every round: UI events from other threads to the subscribers of this thread, then the
        short UI jobs. The Tk window's own subscription is drained by the window itself (U8b: one drain a round).
        S2: the snapshots marked dirty by those events are built again before the jobs run.
        F6 (live log 2.127.88, _prio_task up to 1.13 s): a round over UI_TASK_SLOW_S logs its parts (throttled) """
        self.ui_tasker_thread = threading.current_thread()
        clock = time.monotonic
        start = mark = clock()
        parts = {}
        if self.ui_events is not None:
            self.ui_events.drain_owned(skip=(self._ui_tk_sub,))
        parts['events'], mark = clock() - mark, clock()
        if self.ui_streams is not None:
            ui_streams_round(self)                  # S2: QSO buffers into the streams, qso_new / mon_new
            ui_history.tick(self)                   # A12: a checkpoint every 15 min, only when something changed
        parts['streams'], mark = clock() - mark, clock()
        if self.ui_snapshots is not None:
            self.ui_snapshots.refresh()
        parts['snapshots'], mark = clock() - mark, clock()
        if self.ui_jobs is not None:
            self.ui_jobs.run_fast()
        parts['jobs'] = clock() - mark
        total = clock() - start
        if total >= UI_TASK_SLOW_S:
            text = ', '.join(f'{k} {v:.2f}' for k, v in parts.items())
            log_throttled(logger, logging.WARNING, ('ui_task_slow',), f'UI port: core round {total:.2f} s ({text})')
