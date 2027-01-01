"""
flags MSG OUT TAB & FWD Q TAB:
F  = Forward (Set to FWD but not FWD Yet)
E  = Entwurf/Draft (Default)
S= = Send (BBS is already receiving MSG fm other BBS) Try again on next connect.
S+ = Send (delivered to BBS)
S- = Send (BBS already has msg)
H  = Send (Message is accepted but will be held)
R  = Reject (Message is rejected)
EE = There is an error in the line
EO = OFFSET Error not implemented yet TODO
EL = Given up: the partner answered '=' / nothing too long (R83, bbs_forward.md 3.4.1); 'Offer again' by hand
DL = Deleted MSG

flags MSG IN TAB :
IN  = Default (New Incoming)
$   = New Incoming - Markt for Forward Check
H  = New Incoming - Set Hold
DL  = Deleted MSG

flags in FWD Q Tab
SW  = (BBS is already receiving MSG fm other BBS) Try again on next connect. Still connected
S=  = Send (BBS is already receiving MSG fm other BBS) Try again on next connect.
"""
import copy
import logging
import re
import threading
import time
from datetime import datetime, timedelta

from bbs.bbs_fwd_partner import axip_without_address, conn_way, partner_cfg, partner_key, prime_hosts, ssid_ignored, \
    sysop_hint, why_not_partner, WAY_LOCAL
from bbs import bbs_web_notify
from bbs import bbs_fwd_window as fwd_window
from bbs import bbs_user_login
from bbs.bbs_Error import bbsInitError
from bbs.bbs_constant import FWD_RESP_TAB, FWD_RESP_ERR, FWD_RESP_OK, FWD_RESP_HLD, GET_MSG_STRUC, LF, CR, CNTRL_Z
from bbs.bbs_constant import clean_address_fields
from bbs import bbs_empty_at
from bbs.bbs_hold import BBSHold
from bbs.bbs_trash import BBSMailTrash
# from bbs.bbs_email_server import BBSMailServer
from bbs.bbs_charset import subject_to_bytes, prop_bid_ok, display_addr, display_text
from bbs.bbs_fnc import generate_sid, h_match, spilt_regio, build_msg_header, get_pathlist_fm_header, encode_fa_header, build_fwd_proposal, \
    join_fwd_header_text, guard_text_eom, split_fwd_message, crlf_lines
from bbs.bbs_fwd_connection import BBSConnection
from bbs.bbs_shutdown import BBSFwdShutdownStep, FWD_STOP_DEADLINE, FWD_STOP_GRACE
from bbs.bbs_service_mail import is_service_address
from bbs.bbs_mail_import import take_mail_import, origin_bbs, import_state, r_block, r_header, R_LINES_MAX, \
    R_LINE_CHARS, header_r_lines
from bbs import bbs_mail_beacon as mail_beacon
from bbs.bbs_passive_fwd import PassiveForward, heard_calls, MARK_HEARD
from bbs import bbs_submit as submit
from bbs import bbs_net_data as net_data
from bbs import bbs_fwdneg as fwdneg
from bbs.bbs_fwdneg_link import FwdNegLink
from bbs import bbs_bl_group as bl_group
from bbs import bbs_route_why as rw
from bbs import bbs_swap
from bbs.bbs_net_data import NetDayStore
from bbs.bbs_status import BBSStatus, ACTIVE_STATES, PENDING_FLAGS, ST_ERROR, ST_BLOCKED, ST_OFF
from bbs.bbs_bid import OwnBids
from bbs import bbs_cfg_check
from cfg.cfg_fnc import init_bbs_dir
from cfg.constant import SQL_TIME_FORMAT, TASK_TYP_FWD, CLI_TYP_SYSOP, VER, CFG_logging_path
from cfg.default_config import getNew_BBS_Port_cfg, getNew_fwdStatistic_cfg
from cfg.popt_config import POPT_CFG
from cfg.port_kind import port_kind
from cfg.log_helpers import Throttle, log_throttled, safe_text
from cfg.logger_config import logger, BBS_LOG
from bbs.bbs_bin_encode import BinEncoder
from core.statistics.hourly import HourlyCounters
from cli.StringVARS import replace_StringVARS
from bbs.bbs_sysop_text import label, spn, wrap_lines
from fnc.str_fnc import format_number, find_eol, get_strTab
from fnc.line_end import to_cr


_REFUSED_LOCK = threading.Lock()
# R73 (KOORDINATION F6 SOLL 2): one speed store file for every BBS instance of the process - also the writer of an
# old instance after a restart of the BBS. Each snapshot gets a generation when it is built; under the lock a
# snapshot older than the one written last is never written (the last os.replace would win otherwise).
_SPEED_LOCK = threading.Lock()             # held for a write (may take long on a slow disk)
_SPEED_GEN_LOCK = threading.Lock()         # only for counting: never waits for the disk
_SPEED_GEN = {'next': 0, 'written': 0}


def _int_or(value, default: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _fixed_axip(add):
    """ a fixed AXIP address of the partner config: (host, port 1..65535), else None (FWDNEG side A) """
    if not isinstance(add, (tuple, list)) or len(add) != 2:
        return None
    host, port = str(add[0] or '').strip(), _int_or(add[1], 0)
    if not host or not 0 < port < 65536:
        return None
    return host, port


def _fwd_backoff_held(call) -> bool:
    """ KOORDINATION>BBS-204: the backoff of the connect script (R63 b, bbs/bbs_fwd_backoff.py) holds call """
    from bbs.bbs_fwd_backoff import BACKOFF
    return BACKOFF.held(call)


# PRIO 163: the bulletins the views show (= bbs_center_facade TYP_BL / IN_HIDDEN: not trashed, not held)
TYP_BL = 'B'
BL_HIDDEN = ('DL', 'H')
# PRIO 158: the way of a forward session (bbs_fwd_partner.conn_way) -> the way of the reachability profile
_REACH_WAY = {'AXIP': 'a', 'TELNET': 'a', 'PORT': 'r', 'LOCAL': 'n', 'L4': 'n'}


class BBS:
    def __init__(self, port_handler):
        self._logTag        = "BBS-Main: "
        logger.info(self._logTag + 'Init')
        BBS_LOG.info(self._logTag + 'Init')
        BBS_LOG.info(self._logTag + 'Checking Directory Structure')
        init_bbs_dir()
        self._port_handler  = port_handler
        self._db            = self._port_handler.get_database()
        ###############
        # Config's
        self._pms_cfg: dict      = POPT_CFG.get_BBS_cfg()
        self._fwd_cfg            = self._pms_cfg.get('fwd_bbs_cfg',  {})
        self._fix_dead_conn_timeouts()
        prime_hosts(self._fwd_cfg)      # AXIP host names, off the CLI thread (R19d SOLL 1)
        # call locks of the BBS login in the security window (SKIZZE_CALL_SPERRE_GUI, variant A)
        from core.security import get_security
        bbs_user_login.register_lock_provider(get_security())
        self._fwd_port_cfg       = self._pms_cfg.get('fwd_port_cfg', {})
        self._pms_cfg_hasChanged = False
        if not self._pms_cfg.get('enable_fwd', True):
            BBS_LOG.info("FWD is disabled. BBS is in PMS Mode")
        self._own_bbs_address = f"{self._pms_cfg.get('user', '')}.{self._pms_cfg.get('regio', '')}"
        ##########################
        # BBS ID Flag ID(Header). R66 B20 (bbs_forward.md 2.2): 'B' only when bin_mode is on globally AND for the
        # partner - that SID is built per partner (bbs_fwd_w0rli.sid_features); this one (greeting of a non-partner,
        # FWDNEG before the login) knows no partner, so never 'B' (it had 'B' with the global switch alone)
        self.features_flag = ["F", "M", "H"]
        self._reinit_stationID_pmsFlag()

        BBS_LOG.info(self._logTag + f"Flag: {self.bbs_id_flag}")
        #######################################
        # Set flag in FWD-Q  'SW' > 'S='
        self._db.bbs_outMsg_release_all_wait()
        # self._db.bbs_outMsg_release_wait_by_list([])
        ####################
        # Set Vars
        self._set_pms_home_bbs()
        ####################
        # Scheduler
        BBS_LOG.info(self._logTag + 'Set Scheduler')
        self._set_pms_fwd_schedule()
        ####################
        # New Msg Noty/Alarm
        ####################
        # Local User
        ####################
        # CTL / CONN / FWD-Q
        self._fwd_connections       = []   # Connects using FWD Port
        self._fwd_alarm_state       = None # last state sent to the FWD icon (None: unknown)
        self._web_pn_q              = []   # (call, event, info) from the BBS-Web thread (web_notify)
        self._web_pn_lock           = threading.Lock()
        self._sys_pn_q              = []   # (call, topic, text) from any thread (queue_system_pn)
        self._sys_pn_lock           = threading.Lock()
        self._sys_bl_q              = []   # (topic, subject, text, bid) from any thread (queue_system_bulletin)
        # webmail N1: mids stored by submit_user_msg from another thread, given to the forward by main_cron
        self._user_msg_q            = []
        self._user_7p_q             = []      # PRIO 102 c: 7PLUS parts of a mail program's mail (after its text)
        self._user_7p_held          = 0       # places taken by a submit_user_7plus still storing (BBS-68 KANN 2)
        # B3 'L' like FBB: highest MID each call has listed with L. In memory only (a persistent table is
        # asked of DEV-DB): after a restart the first L lists everything once, which is harmless.
        self._last_l                = {}
        self._last_l_lock           = threading.Lock()
        self._user_msg_lock         = threading.Lock()
        # PRIO 58c: network data from the R: lines (today in memory, older days in the DB)
        self._net                   = NetDayStore(str(self._pms_cfg.get('user', '') or ''))
        self._net_lock              = threading.Lock()
        self._net_flush_next        = time.time() + self.NET_FLUSH_EVERY
        self._net_prune_day         = ''
        # J3: ports (or None = whole PoPT) where the forward is being stopped -> expiry (time.time())
        self._fwd_stop              = {}
        # GUI-35 system schema: last forward error kept in memory, (text, time.time())
        self._last_fwd_error        = None
        self._fwd_bytes             = {'bytes_rx': 0, 'bytes_tx': 0}   # SY6: forward bytes since start, all partners
        self._incoming_fwd_bids     = []   # Incoming FWD BIDs
        self._import_last           = {}   # R66: the last mail import that did something (import_state)
        # PRIO 57: passive forward (listens only, off by default; hooked by main_cron)
        self._passive_fwd           = PassiveForward(self)
        # PRIO 58b: status overview (side frame tab, FWDINFO STATUS), memory only; R70: the speeds and down times
        # of the partners over a restart (bbs_speed_store, spec 3.18)
        self._status                = BBSStatus()
        self._speed_store_on        = True
        self._fwdneg_persist        = True      # PRIO 127 a F4: drafts and results in bbs_fwdneg.json
        self._service_persist       = True      # NETX S1: service folder and partner SIDs in the BBS data folder
        self._speed_load()
        # KOORDINATION>BBS-52: forward figures per clock hour, 48 h, memory only (core/statistics/bbs_provider)
        self.fwd_hourly             = HourlyCounters()
        # PRIO 87 route audit: start of this BBS and first sight of each forward entry (fwd_id -> epoch), memory
        self._start_ts              = time.time()
        self._fwd_q_seen            = {}

        self._fwd_BBS_q             = {}   # BBS FWD Q
        self._fwd_ports             = {}   # Ports equivalent to port handler ports
        self._build_fwd_BBSq_vars()
        self._build_fwd_port_vars()
        ####################
        # Tasker/crone
        self._tasker_q              = []
        self._tasker_q_prio         = []
        self._check_task_lock       = False
        self._new_man_FWD_wait_t    = time.time()   + 5
        # self._var_task_1sec = time.time()
        self._var_task_5sec         = time.time()   + 5
        self._var_task_60sec        = time.time()   + 30
        self._var_task_fwdQ_timer   = time.time()   + 30
        # GCV-33: the overview's counts (new / hold / refused today) at once, not 30 s after the start - three
        # COUNTs, a step of the plain queue in the core tasker (never the Tk thread); the 60 s task keeps them
        self._tasker_q.append('_status_counts')
        #####################
        BBS_LOG.info(self._logTag + 'Init Auto Mail Tasks')
        self._init_scheduled_tasks()
        # J3: clean forward stop at reinit/exit (only if the core offers it)
        self._register_shutdown_step()

        # BBS-126: mail servers (POP3); nothing listens unless switched on (bbs_mail_servers, local only)
        self._start_mail_servers()
        logger.info(self._logTag + 'Init complete')
        BBS_LOG.info(self._logTag + 'Init complete')

        ###############
        # DEBUG/DEV
        # self._pms_cfg[]
        # ret = self._db.bbs_get_fwdPaths_mostCurrent('FRB024')
        # BBS_LOG.debug(f"_find_most_current_PN_route res: {ret}")
        # self._pms_cfg['pn_auto_path'] = 1
        # self.send_sysop_msg(topic='Test', msg='Test MSG\r')
        # self._reset_bbs_statistic()


    def _reinit(self):
        if not self._fwd_connections:
            logger.info(self._logTag + "ReInit")
            BBS_LOG.info(self._logTag + "ReInit")
            BBS_LOG.info(self._logTag + "ReInit: Saving Fwd-Statistics")
            self._save_bbs_statistic()
            BBS_LOG.info(self._logTag + "ReInit: Delete Scheduler")
            self._del_all_pms_fwd_schedule()
            BBS_LOG.info(self._logTag + "ReInit: Read new Config")
            self._pms_cfg       = POPT_CFG.get_BBS_cfg()
            self._fwd_cfg       = self._pms_cfg.get('fwd_bbs_cfg', {})
            self._fix_dead_conn_timeouts()
            prime_hosts(self._fwd_cfg)
            self._fwd_port_cfg  = self._pms_cfg.get('fwd_port_cfg', {})

            BBS_LOG.info(self._logTag + "ReInit: Bulding Station-ID")
            self._set_pms_home_bbs()
            self._reinit_stationID_pmsFlag()

            BBS_LOG.info(self._logTag + "ReInit: Init Scheduler")
            self._set_pms_fwd_schedule()
            BBS_LOG.info(self._logTag + "ReInit: Init Vars")
            self._build_fwd_port_vars()
            self._build_fwd_BBSq_vars()
            # R83-1 B9 (user live 02.01., NETX 'send now' never went out, both boxes): the forward queue in memory
            # is new and empty, but the DB rows it had loaded stay '$' (and 'SW'); pms_get_active_fwd_q loads only
            # 'F' / 'S=' - so those mails were never offered again until a restart (which released them). No
            # session runs here (checked above): release them as the start does and build the queue again.
            self._db.bbs_outMsg_release_all_wait()
            self._build_new_fwd_Q()
            self._pms_cfg_hasChanged = False
            self._self_loop_done = False         # R48: check the new partner entries again
            if not self._pms_cfg.get('enable_fwd', True):
                BBS_LOG.info(self._logTag + "ReInit: FWD is disabled. BBS is in PMS Mode")
            BBS_LOG.info(self._logTag + 'ReInit: Auto Mail Tasks')
            self._reinit_scheduled_tasks()
            BBS_LOG.info(self._logTag + "ReInit: Done !")
            return True
        return False

    def _reinit_stationID_pmsFlag(self):
        """ the SID without a partner (greeting of a non-partner, FWDNEG before the login), bytes; R66 B20: no 'B'
            (see __init__) """
        self.bbs_id_flag = generate_sid(features=self.features_flag)

        try:
            self.bbs_id_flag = self.bbs_id_flag.encode('ASCII')
        except UnicodeEncodeError:
            raise bbsInitError('UnicodeEncodeError')
        #if self.my_stat_id is None:
        #    raise bbsInitError('my_stat_id is None')
        #if self.my_stat_id.e:
        #    raise bbsInitError('my_stat_id.e Error')

    def _build_fwd_port_vars(self):
        self._fwd_ports = {}  # Ports equivalent to port handler ports
        ports: dict = self._port_handler.get_all_ports()
        for port_id, port in ports.items():
            self._fwd_ports[port_id] = dict(
            block_timer         = time.time(),
            block_byte_c        = 0,
            block_fwd_tasks     = [],
            block_byte_rx       = 0,    # TODO
            block_byte_tx       = 0,    # TODO
        )

    def _build_fwd_BBSq_vars(self):
        self._fwd_BBS_q = {}  # Ports equivalent to port handler ports
        for bbs_call in self._fwd_cfg:
            self._fwd_BBS_q[bbs_call] = self._new_fwd_q_vars(bbs_call)

    @staticmethod
    def _new_fwd_q_vars(bbs_call: str) -> dict:
        return dict(
            bbs_fwd_byte_c  = 0,
            bbs_fwd_error_c = 0,
            bbs_fwd_timeout = time.time(),
            bbs_fwd_q={
                # 'BID' : dict(out_msg)
            },
            bbs_fwd_next_q    = [],  # ['FWD-ID', ...][:5]
            bbs_fwd_statistic = POPT_CFG.get_fwd_statistics(bbs_call)
        )

    ###################################
    # J3: clean stop of the forward at port reinit / PoPT exit (core/shutdown_steps.py, 5 s)
    def _register_shutdown_step(self):
        get_coord = getattr(self._port_handler, 'get_shutdown_coordinator', None)
        if not callable(get_coord):
            BBS_LOG.debug(self._logTag + 'No shutdown coordinator, J3 step not registered')
            return False
        try:
            get_coord().register(BBSFwdShutdownStep(self))
        except Exception as ex:
            logger.error(self._logTag + f'Shutdown step not registered: {ex}')
            return False
        return True

    def _get_fwd_conns(self, port_id=None, call=''):
        ret = []
        for bbs_conn in list(self._fwd_connections):
            if port_id is not None and bbs_conn.get_port_id() != port_id:
                continue
            if call and bbs_conn.get_dest_bbs_call() != str(call).split('-')[0].upper():
                continue
            ret.append(bbs_conn)
        return ret

    def is_fwd_stopping(self, port_id=None) -> bool:
        if None in self._fwd_stop:
            return True
        if port_id is None:
            return False
        expiry = self._fwd_stop.get(port_id)
        if expiry is None:
            return False
        if expiry < time.time():
            del self._fwd_stop[port_id]
            return False
        return True

    def stop_fwd(self, port_id=None, call='', deadline_s=FWD_STOP_DEADLINE, until_resume=False):
        """ Non blocking. No new forward on the port (None = all, PoPT exit), running sessions
        end on their next turn with FQ. Port stops expire, so the port forwards again after reinit.
        until_resume (PRIO 53 DX mode, E4): the port stop holds until resume_fwd(port_id). """
        if not call:
            if port_id is None:
                self._fwd_stop[None] = float('inf')
            elif until_resume:
                self._fwd_stop[port_id] = float('inf')
            elif self._fwd_stop.get(port_id) != float('inf'):     # an expiring stop never shortens a held one
                self._fwd_stop[port_id] = time.time() + float(deadline_s) + FWD_STOP_GRACE
        conns = self._get_fwd_conns(port_id, call)
        for bbs_conn in conns:
            bbs_conn.request_stop()
        BBS_LOG.info(self._logTag + f'Stop FWD: port {port_id} call {call or "*"}: {len(conns)} session(s)')
        return len(conns)

    # ---- quick switch 'FWD active' (DEV-GUI side frame, GUI>BBS-25/26, user decision 22.12.: saved) ----
    # Own key fwd_paused, not enable_fwd: enable_fwd off is the PMS mode, which still forwards to the partners
    # and leaves incoming mail unrouted (no '$'): switched on again, that mail would never be forwarded.
    FWD_PAUSED_KEY = 'fwd_paused'

    def is_fwd_enabled(self) -> bool:
        """ False while the forward is paused by the switch; memory only, any thread """
        return not bool((getattr(self, '_pms_cfg', None) or {}).get(self.FWD_PAUSED_KEY, False))

    def set_fwd_enabled(self, on: bool) -> bool:
        """ Off: no new outgoing forward (schedule, beacon, reverse), running sessions end on their next turn
            with FQ (like stop_fwd); a partner that calls us is still served. On: the next schedule run forwards
            as usual. Saved in the BBS config (no reinit). -> True if the state changed. Any thread. """
        paused = not bool(on)
        with self._APPLY_LOCK:
            cfg = dict(POPT_CFG.get_BBS_cfg() or {})
            changed = bool(cfg.get(self.FWD_PAUSED_KEY, False)) != paused
            if changed:
                cfg[self.FWD_PAUSED_KEY] = paused
                POPT_CFG.set_BBS_cfg(cfg)
                POPT_CFG.request_save()
            if getattr(self, '_pms_cfg', None) is not None:
                self._pms_cfg[self.FWD_PAUSED_KEY] = paused
        if paused:
            conns = self._get_fwd_conns(None, '')
            for bbs_conn in conns:
                bbs_conn.request_stop()
        BBS_LOG.info(self._logTag + f"FWD {'paused' if paused else 'active'} (switch)")
        return changed

    def resume_fwd(self, port_id) -> bool:
        """ PRIO 53 DX mode (E4): ends a port stop of stop_fwd(port_id, until_resume=True); the next schedule run
            forwards as usual. Never lifts the stop of the PoPT exit (port None). -> True if a stop was lifted """
        if port_id is None or port_id not in self._fwd_stop:
            return False
        del self._fwd_stop[port_id]
        BBS_LOG.info(self._logTag + f'Resume FWD: port {port_id}')
        return True

    def set_port_quiet_query(self, fnc=None):
        """ PRIO 53 DX mode (E3): fnc(port_id) -> bool, True = the port is quiet: no MAIL beacon there.
            None removes the query. Set by the DX core (core/dx_mode.py, DEV-Core). """
        self._port_quiet_query = fnc if callable(fnc) else None

    def is_port_quiet(self, port_id) -> bool:
        fnc = getattr(self, '_port_quiet_query', None)
        if fnc is None:
            return False
        try:
            return bool(fnc(port_id))
        except Exception as ex:
            # the query must not stop the beacon task; a broken query counts as 'not quiet'
            log_throttled(logger, logging.ERROR, 'bbs_port_quiet', self._logTag + f'port quiet query: {ex!r}')
            return False

    def fwd_active(self, port_id=None) -> bool:
        return bool(self._get_fwd_conns(port_id))

    def fwd_pending_texts(self, port_id=None) -> list:
        lang = POPT_CFG.get_guiCFG_language()
        ret  = []
        for bbs_conn in self._get_fwd_conns(port_id):
            key = 'bbs_fwd_sd_msg' if bbs_conn.is_busy_with_msg() else 'bbs_fwd_sd_wait'
            ret.append(get_strTab(key, lang).format(bbs_conn.get_dest_bbs_call()))
        return ret

    def force_end_fwd(self, port_id=None):
        for bbs_conn in self._get_fwd_conns(port_id):
            try:
                bbs_conn.force_end()
            except Exception as ex:
                logger.error(self._logTag + f'force_end_fwd {bbs_conn.get_dest_bbs_call()}: {ex}')
                # Make sure it does not block the next run
                if bbs_conn in self._fwd_connections:
                    self._fwd_connections.remove(bbs_conn)
        self._update_fwd_alarm()

    def _start_mail_servers(self):
        self._mail_servers = None
        try:
            from bbs.mail_server.manager import MailServers
            self._mail_servers = MailServers(self)
            self._mail_servers.apply()
        except Exception as ex:
            logger.error(self._logTag + f'Mail servers not started: {ex!r}')

    def mail_servers(self):
        """ the mail servers (bbs/mail_server/manager.py) or None """
        return getattr(self, '_mail_servers', None)

    def close(self):
        # BBS-126: the POP3 listener and its sessions stop before the DB closes (no UPDATE)
        mail = getattr(self, '_mail_servers', None)
        if mail is not None:
            try:
                mail.close()
            except Exception as ex:
                logger.error(self._logTag + f'Mail servers: stop failed: {ex!r}')
        passive = getattr(self, '_passive_fwd', None)
        if passive is not None:
            passive.close()
        inbox = getattr(self, '_7plus_inbox', None)
        if inbox is not None:
            inbox.stop()
        self._step('fwd_check_backlog', self._finish_fwd_check_backlog)
        self._save_bbs_statistic()
        self._step('speed_store', self._speed_store_flush, True)
        self._step('fwdneg_store', self._fwdneg_flush)
        reach = self.__dict__.get('_fwd_reach')
        if reach is not None:
            self._step('fwd_reach_store', reach.save, True)
        back = self.__dict__.get('_back_route')
        if back is not None:
            self._step('back_route_store', back.save, True)
        unassigned = self.__dict__.get('_themes_unassigned')
        if unassigned is not None:
            self._step('themes_store', unassigned.save, True)

    # R70 PRIO 58 rest L2: speeds and down times over a restart (spec 3.18). Only a BBS built by __init__ reads
    # and writes the file (tests building one without it never touch the data folder)
    def _speed_load(self):
        from bbs import bbs_speed_store
        from cfg.constant import CFG_bbs_data_path
        taken = self._st().import_speeds(bbs_speed_store.load(CFG_bbs_data_path))
        self._speed_saved = time.time()
        if taken:
            BBS_LOG.info(self._logTag + f'Forward speeds of {taken} partners taken from the last run')

    SPEED_WRITER = 'BBS speed store'
    SPEED_JOIN_S = 10.0         # close(): the wait for a write still running

    def _speed_store_flush(self, force: bool = False) -> bool:
        """ the 60 s task and close(): write the speeds when they changed, at most every SAVE_S.
            R73 (KOORDINATION F6): the snapshot is built here (core tasker), the file is written (fsync) in a
            small daemon thread - before, the core tasker waited up to 1.7 s for the disk. close() (force) first
            waits for a write still running, then writes what changed since in its own thread: nothing is lost.
            -> True when a write was started (force: done) """
        if not self.__dict__.get('_speed_store_on'):
            return False
        from bbs import bbs_speed_store
        now = time.time()
        if not force and now - self.__dict__.get('_speed_saved', 0) < bbs_speed_store.SAVE_S:
            return False
        writer = self.__dict__.get('_speed_writer')
        if writer is not None and writer.is_alive():
            if not force:
                return False                    # the last write still runs: the next turn
            writer.join(self.SPEED_JOIN_S)
        data = self._st().export_speeds(only_changed=True)
        if data is None:
            return False
        with _SPEED_GEN_LOCK:
            _SPEED_GEN['next'] += 1
            gen = _SPEED_GEN['next']
        self._speed_saved = now
        if force:
            return self._speed_write(data, gen, wait=self.SPEED_JOIN_S)
        writer = threading.Thread(target=self._speed_write, args=(data, gen), name=self.SPEED_WRITER, daemon=True)
        self._speed_writer = writer
        add = getattr(self.__dict__.get('_port_handler'), 'add_thread', None)
        if callable(add):
            add(writer)             # refuses to start while a thread of the same name lives (an old instance's)
        else:
            writer.start()
        if writer.ident is None:    # R73 F6 SOLL 1: not started - the snapshot back, again at the next turn
            self._st().mark_speeds_changed()
            log_throttled(BBS_LOG, logging.WARNING, 'bbs_speed_writer_busy',
                          self._logTag + 'speed store: a writer still runs, written at the next turn')
            return False
        return True

    def _speed_write(self, data, gen: int = None, wait: float = -1) -> bool:
        """ the writer thread (or close(), which waits at most `wait` s for the lock): the snapshot to the file
            unless a newer one is written already (SOLL 2); not written: again at the next turn """
        from bbs import bbs_speed_store
        from cfg.constant import CFG_bbs_data_path
        if not _SPEED_LOCK.acquire(timeout=wait):
            BBS_LOG.error(self._logTag + 'speed store: an older write still hangs, not written')
            self._st().mark_speeds_changed()
            return False
        try:
            if gen is not None and gen < _SPEED_GEN['written']:
                return True                         # a newer snapshot is in the file: this one is outdated
            try:
                if bbs_speed_store.save(CFG_bbs_data_path, data):
                    if gen is not None:
                        _SPEED_GEN['written'] = gen
                    return True
            except Exception as ex:
                BBS_LOG.error(self._logTag + f'speed store: writing failed: {ex!r}')
        finally:
            _SPEED_LOCK.release()
        self._st().mark_speeds_changed()
        return False

    #################################################
    def tasker(self):
        """ Main Loop(Port-Handler) Speed """
        return self._tasker_queue()

    def _fix_dead_conn_timeouts(self) -> list:
        """ On load: t_o_dead_conn 0 / below 1 becomes 5 min, written back once (also for the connect task of
            the scheduler, which reads the saved config) with one log line per partner. -> fixed partners """
        fixed = []
        for call, pcfg in (self._fwd_cfg or {}).items():
            if not isinstance(pcfg, dict) or 't_o_dead_conn' not in pcfg:
                continue
            value = pcfg.get('t_o_dead_conn')
            minutes = bbs_cfg_check.dead_conn_minutes(value)
            if minutes != value:
                pcfg['t_o_dead_conn'] = minutes
                fixed.append(call)
                logger.warning(self._logTag + f'Forward partner {call}: dead connection timeout {value!r} is not '
                                              f'allowed (a silent partner would block the port), set to {minutes} min')
        if fixed:
            try:
                POPT_CFG.set_BBS_cfg(self._pms_cfg)
                POPT_CFG.request_save()
            except Exception as ex:
                logger.error(self._logTag + f'dead connection timeout: saving the fix failed: {ex!r}')
        return fixed

    # R48 (KOORDINATION>BBS-73): BBS.tasker / main_cron took up to 2.6 s of the core tasker (U3, live start).
    # A step that takes longer than STEP_SLOW_S is logged (throttled, per step) so the field names it; main_cron
    # and the forward check of incoming mails stop after TASK_BUDGET_S and go on in the next call.
    STEP_SLOW_S   = 0.3
    TASK_BUDGET_S = 0.25

    def _step(self, name: str, fnc, *args):
        """ Long run (CLEANUP>BBS-7 H2): one failing step must not stop the steps after it - before, a
            mail import failing for good stopped the forward silently. Logged per step, throttled. """
        start = time.monotonic()
        try:
            return fnc(*args)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, f'bbs_step_{name}', self._logTag + f'{name} failed: {ex!r}',
                          exc_info=True)
            return None
        finally:
            took = time.monotonic() - start
            if took > self.STEP_SLOW_S:
                log_throttled(logger, logging.WARNING, f'bbs_step_slow_{name}',
                              self._logTag + f'{name} took {took:.2f} s in the core tasker')

    def _main_cron_steps(self) -> tuple:
        return (('prune_dead_fwd', self._prune_dead_fwd_conns), ('web_pn', self._web_pn_task),
                ('sys_pn', self._sys_pn_task), ('l4_hint', self._l4_hint_task),
                ('mail_beacon', self._mail_beacon_task), ('mail_beacon_rx', self._mail_beacon_rx_task),
                ('passive_fwd', self._passive_fwd_task), ('service_mail', self._service_mail_task),
                ('wp_out', self._wp_out_task), ('netx_send', self._netx_send_task),
                ('netx_auto', self._netx_auto_task), ('fwd_reach', self._fwd_reach_task),
                ('themes', self._themes_task), ('net_data', self._net_task),
                ('status_reader', self._status_reader_task),
                ('user_msg', self._user_msg_task), ('self_loop', self._self_loop_task),
                ('partner_events', self._partner_events_task), ('fwd_reroute_prune', self._reroute_prune_task),
                ('wp_ask', self._wp_ask_task), ('noroute', self._noroute_task))

    def note_noroute(self, msg: dict, partner: str) -> bool:
        """ T6 (bbs_forward.md 3.8.2): the forward session stored a PN of `partner` - queued for the cron """
        from bbs import bbs_noroute
        return bbs_noroute.note(self, msg, partner)

    def _noroute_task(self, now: float = None):
        from bbs import bbs_noroute
        return bbs_noroute.task(self, now)

    def _wp_ask_task(self, now: float = None):
        """ T4 (bbs_netx.md 3.11.2/3.11.3): the due WP requests; once the note that the WP server is off """
        from bbs import bbs_wp_link
        if not self.__dict__.get('_wp_server_noted'):
            self._wp_server_noted = True
            bbs_wp_link.server_note(self)
        return bbs_wp_link.ask_task(self, now)

    def _reroute_prune_task(self, now: float = None):
        """ T3 (3.8.1 'Memory'): the reroute marks go after 90 days at the latest, checked once a UTC day """
        from bbs import bbs_fwd_reroute
        return bbs_fwd_reroute.prune(self, now)

    def main_cron(self):
        """ 2 Sec., called in the core tasker (the thread of the AX.25 timers - there is no BBS worker thread).
            R48: the steps after TASK_BUDGET_S wait for the next call (in turn, none is skipped for good).
            R73 (KOORDINATION F6): the end of a round - reinit and the 60 s task - is one more step under the same
            budget (before it ran after the budget: up to 1.7 s live); the 60 s task only queues its steps. """
        steps = self._main_cron_steps()
        nxt = int(self.__dict__.get('_cron_next', 0)) % (len(steps) + 1)
        start = time.monotonic()
        while True:
            if nxt == len(steps):
                self._cron_next = 0
                self._cron_round_end()
                return
            name, fnc = steps[nxt]
            self._step(name, fnc)
            nxt += 1
            if time.monotonic() - start >= self.TASK_BUDGET_S:
                self._cron_next = nxt
                return

    def _cron_round_end(self):
        if self._pms_cfg_hasChanged:
            if self._step('reinit', self._reinit):
                return
        self._60sec_task()

    # PRIO 58c: network data and partner suggestion (bbs/bbs_net_data.py); read only, no network traffic
    NET_FLUSH_EVERY = 600           # s
    NET_KEEP_DAYS   = 400

    def note_rx_path(self, lines, via_call: str = '', typ: str = '', passive: bool = False, rx_ts=None) -> bool:
        """ A stored mail's R: lines (newest first). From any thread; never raises. """
        try:
            net = getattr(self, '_net', None)
            if net is None:
                return False
            net.own_call = str(self._pms_cfg.get('user', '') or '').upper().split('-')[0]
            with self._net_lock:
                return net.add_mail(list(lines or ()), rx_ts, typ=str(typ or ''), via_call=str(via_call or ''),
                                    src='passive' if passive else 'r', db=self._net_db(), passive=passive)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, 'bbs_net_note', self._logTag + f'net data: {ex!r}')
            return False

    def _net_db(self):
        """ the DB layer if it has the 58c tables (DEV-DB db_bbs_net), else None: data stays in memory """
        db = getattr(self, '_db', None)
        return db if db is not None and hasattr(db, 'bbs_net_edges_upsert') else None

    def _net_task(self, now: float = None):
        now = time.time() if now is None else now
        db = self._net_db()
        if db is not None and getattr(self, '_net_import_state', None) != 'done':
            self._net_import_step(db, now)
        if now < getattr(self, '_net_flush_next', 0):
            return
        self._net_flush_next = now + self.NET_FLUSH_EVERY
        if db is None:
            return
        with self._net_lock:
            self._net.flush(db, now)
        today = net_data.utc_day(now)
        if self._net_prune_day != today:
            self._net_prune_day = today
            db.bbs_net_prune(net_data.utc_day(now - self.NET_KEEP_DAYS * 86400))
            self._net_monthly_pn(db, now)

    # 58c: old mails, once. Progress in bbs_net_hint ('import', 'paths'): state running|done,
    # last_text 'cutoff_day|last MSGID'. Days from cutoff_day on are counted live already.
    NET_IMPORT_KEY  = ('import', 'paths')
    NET_IMPORT_PAGE = 200           # mails per main_cron turn (2 s)

    def _net_import_step(self, db, now: float):
        if getattr(db, 'db', True) is None:
            return                          # DB not reachable now: an empty page must not mean 'done'
        if not hasattr(db, 'bbs_in_paths_page') or not hasattr(db, 'bbs_net_hint_get'):
            self._net_import_state = 'done'     # older DB layer: nothing to read old mails with
            return
        state = getattr(self, '_net_import_state', None)
        if state is None:
            row = db.bbs_net_hint_get(*self.NET_IMPORT_KEY) or {}
            if row.get('state') == 'done':
                self._net_import_state = 'done'
                return
            cutoff, _sep, after = str(row.get('last_text') or '').partition('|')
            if not cutoff:
                # first start: today and the days counted live before stay as they are
                days = [r.get('day', '') for r in (db.bbs_net_origins_since(
                    net_data.utc_day(now - self.NET_KEEP_DAYS * 86400)) or ())]
                cutoff = min([d for d in days if d] + [net_data.utc_day(now)])
                db.bbs_net_hint_set(*self.NET_IMPORT_KEY, 'running', text=f'{cutoff}|0')
                BBS_LOG.info(self._logTag + f'Network data: reading old mails received before {cutoff}')
            self._net_import_state = state = dict(cutoff=cutoff, after=int(after or 0), used=0,
                                                  store=NetDayStore(self._net.own_call))
        rows = db.bbs_in_paths_page(state['after'], self.NET_IMPORT_PAGE)
        if not rows:
            db.bbs_net_hint_set(*self.NET_IMPORT_KEY, 'done', text=f"{state['cutoff']}|{state['after']}")
            BBS_LOG.info(self._logTag + f"Network data: old mails read ({state['used']} used)")
            self._net_import_state = 'done'
            return
        store = state['store']
        store.own_call = str(self._pms_cfg.get('user', '') or '').upper().split('-')[0]
        first_day = net_data.utc_day(now - self.NET_KEEP_DAYS * 86400)
        last, used = net_data.import_page(store, rows, state['cutoff'], first_day, db=db)
        store.flush(db, now)
        state['after'] = max(last, state['after'] + 1)
        state['used'] += used
        db.bbs_net_hint_set(*self.NET_IMPORT_KEY, 'running', text=f"{state['cutoff']}|{state['after']}")

    # 58c: once a month a local PN to the sysop when there are suggestions (never forwarded, nothing changed)
    NET_MONTHLY_KEY = ('monthly', 'pn')

    def _net_monthly_pn(self, db, now: float):
        if not hasattr(db, 'bbs_net_hint_get'):
            return
        month = time.strftime('%Y-%m', time.gmtime(now))
        row = db.bbs_net_hint_get(*self.NET_MONTHLY_KEY) or {}
        if row.get('last_text') == month:
            return
        if not row:
            # the first month only starts the count: no PN before there is a month of data
            db.bbs_net_hint_set(*self.NET_MONTHLY_KEY, 'new', text=month)
            return
        db.bbs_net_hint_set(*self.NET_MONTHLY_KEY, 'new', text=month)
        sysop = str(self._pms_cfg.get('sysop', '') or '').strip()
        if getattr(self, '_net_import_state', None) != 'done' or not sysop:
            return
        sugs = self.get_partner_suggestions(now)
        if sugs:
            self.queue_system_pn(sysop, 'Partner suggestions', net_data.format_suggestions(sugs))

    def _net_reachable(self, call: str) -> str:
        """ '' or how the box is reachable for us, from what is known anyway (no traffic) """
        call = str(call or '').upper().split('-')[0]
        get_engine = getattr(self._port_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is not None and getattr(engine, 'enabled', False):
            engine.want_snapshot('nodes')       # NETROM>BBS-12: ask every time, else the worker stops building it
            snap = engine.latest_snapshot() or {}
            for node in snap.get('nodes') or ():
                if str(node.get('call', '')).upper().split('-')[0] == call and (node.get('best_quality') or 0) > 0:
                    return 'netrom'
        mh = self._get_mh()
        if mh is not None:
            for c in (call, *(f'{call}-{i}' for i in range(1, 16))):
                if mh.mh_get_data_fm_call(c):
                    return 'mh'
        if self._mb_rx_sender_known(call):
            return 'beacon'
        return ''

    def _get_mh(self):
        """ The MH list of the core (CORE>BBS-6): PoPTCore.get_mh() (method); older cores only have get_MH, a
            property there (the list itself) and a method in guiMain. None if there is none. """
        handler = self._port_handler
        get_mh = getattr(handler, 'get_mh', None)
        if callable(get_mh):
            return get_mh()
        mh = getattr(handler, 'get_MH', None)
        return mh() if callable(mh) else mh

    def get_partner_suggestions(self, now: float = None) -> list:
        """ PRIO 58c: suggestions on request (button in the forward settings). Only a list: nothing is saved and
            no connection is made. Runs DB queries: call it off the Tk thread. """
        now = time.time() if now is None else now
        db = self._net_db()
        if db is None:
            return []
        with self._net_lock:
            self._net.flush(db, now)
        rows = db.bbs_net_origins_since(net_data.utc_day(now - net_data.WINDOW_DAYS * 86400)) or []
        nodes = {n.get('callsign'): n.get('address') or '' for n in (db.bbs_net_nodes() or [])}
        hints = {(h.get('kind'), h.get('subject')): h for h in (db.bbs_net_hints() or [])}
        stats = {c: q.get('bbs_fwd_statistic', {}) for c, q in self._fwd_BBS_q.items()}
        return net_data.suggest(rows, list(self._fwd_cfg or {}), str(self._pms_cfg.get('user', '') or ''),
                                reachable=self._net_reachable, nodes=nodes, statistics=stats, hints=hints, now=now)

    def get_fwd_net(self, days: int = 30, partner: str = '', now: float = None) -> dict:
        """ PRIO 101 (c): the forward network of the 58c data over 'days' for the facade bbs.fwd_net (spec 3.20).
            Read only: flushes the day in memory first, as the suggestions do. Runs DB queries: off the Tk thread.
            Without the 58c tables: the partners only, no nodes, edges or origins. """
        from bbs import bbs_fwd_net
        now = time.time() if now is None else now
        db = self._net_db()
        nodes = edges = origins = ()
        if db is not None:
            with self._net_lock:
                self._net.flush(db, now)
            since = net_data.utc_day(now - (int(days) - 1) * 86400)
            nodes = db.bbs_net_nodes() or ()
            edges = db.bbs_net_edges_since(since) or ()
            origins = db.bbs_net_origins_since(since) or ()
        status, hours = self._st(), self._balance_hours()
        groups = {call: name for name, calls in bl_group.groups(self._fwd_cfg, self._pms_cfg).items()
                  for call in calls}
        queue = self._fwd_net_queue()
        partners = {}
        for call, cfg in (self._fwd_cfg or {}).items():
            speed = status.speed(call)
            q = queue.get(call) or {}
            partners[call] = {'bps': speed['bps'], 'runs': speed['runs'], 'aborts': speed['aborts'],
                              'down': status.is_down(call, hours, now), 'fail_since': status.fail_since(call),
                              'last_good': status.last_good(call),
                              'balance_pn': bool((cfg or {}).get('fwd_balance_pn', False)),
                              'bl_group': groups.get(call, ''),
                              # R71 (GUI-2>BBS-20): the sysop block (the lock of the schema) and the open queue
                              'held': bool(status.is_blocked(call)),
                              'queue': {'n': int(q.get('open') or 0), 'oldest': q.get('oldest')}}
        return bbs_fwd_net.build(str(self._pms_cfg.get('user', '') or ''), days, nodes, edges, origins, partners,
                                 reachable=self._net_reachable, partner=partner)

    def _fwd_net_queue(self) -> dict:
        """ the open queue per partner for get_fwd_net (fwd_route_data.queue_of); {} if it cannot be read """
        from bbs import fwd_route_data
        try:
            return fwd_route_data.queue_of(self)
        except (AttributeError, TypeError, ValueError, KeyError) as ex:
            log_throttled(BBS_LOG, logging.WARNING, ('fwd_net_queue', type(ex).__name__),
                          self._logTag + f"fwd_net: queue not readable, left out ({ex!r})")
            return {}

    def get_fwd_edges_in(self, now: float = None) -> list:
        """ R71 (rule B9): the 58c edges partner -> own box of the last 30 days, [{src, dst, n, n_bl, med_s,
            last_day}] summed (bbs_fwd_net.sum_edges); [] without the 58c tables. DB: off the Tk thread. """
        from bbs import bbs_fwd_net
        db = self._net_db()
        own = str(self._pms_cfg.get('user', '') or '').upper().split('-')[0]
        if db is None or not own:
            return []
        now = time.time() if now is None else now
        with self._net_lock:
            self._net.flush(db, now)
        rows = db.bbs_net_edges_since(net_data.utc_day(now - (net_data.WINDOW_DAYS - 1) * 86400)) or ()
        partners = {str(c).upper().split('-')[0] for c in (self._fwd_cfg or {})}
        return [e for e in bbs_fwd_net.sum_edges(rows) if e['dst'] == own and e['src'] in partners]

    def get_bl_group_warnings(self, now: float = None) -> list:
        """ PRIO 58d: [(group, member), ...] - members of a confirmed bulletin group that in the last 30 days
            never got a bulletin from another member (58c network data). Runs DB queries: off the Tk thread. """
        active = bl_group.groups(self._fwd_cfg, self._pms_cfg)
        db = self._net_db()
        if not active or db is None:
            return []
        now = time.time() if now is None else now
        with self._net_lock:
            self._net.flush(db, now)
        rows = db.bbs_net_edges_since(net_data.utc_day(now - bl_group.WINDOW_DAYS * 86400)) or []
        return bl_group.check_groups(active, rows)

    def set_suggestion_state(self, kind: str, subject: str, state: str, text: str = '') -> bool:
        """ 'declined' -> quiet for 3 months; 'accepted' -> never again (the editor is only pre-filled) """
        db = self._net_db()
        if db is None or state not in ('new', 'declined', 'accepted'):
            return False
        until = net_data.decline_until() if state == 'declined' else None
        return bool(db.bbs_net_hint_set(kind, subject, state, until, text))

    # NETX S1 (bbs_netx.md 3.9.1): service intake (NETX@ / WP@ the own box) and the SID of each partner
    def get_service_mail(self):
        """ the service folder (bbs_service_mail.ServiceMail); None for a BBS built without __init__ (tests):
            then a service mail is stored as before """
        service = self.__dict__.get('_service_mail')
        if service is None and self.__dict__.get('_service_persist'):
            from bbs.bbs_service_mail import ServiceMail
            from cfg.constant import CFG_bbs_data_path
            service = self._service_mail = ServiceMail(CFG_bbs_data_path)
            service.register('WP', self._read_wp_pn)                # T1: WP PNs of partners, rank W
            service.register('NETX', self._read_netx_pn)            # R82: routes / links of partners (3.2)
        return service

    # NETX reader (bbs_netx.md 2.3, 3.2.1, 3.4; R82 KOORDINATION>BBS-255): routes / links -> core/netrep
    def get_netx_seq(self):
        """ the NETX seq store (bbs_netx.SeqStore, netx_seq.json): received seq per sender and kind, own seq """
        seq = self.__dict__.get('_netx_seq')
        if seq is None:
            from bbs.bbs_netx import SeqStore
            from cfg.constant import CFG_bbs_data_path
            seq = self._netx_seq = SeqStore(CFG_bbs_data_path, persist=bool(self.__dict__.get('_service_persist')))
        return seq

    def get_netx_reader(self):
        reader = self.__dict__.get('_netx_reader')
        if reader is None:
            from bbs.bbs_netx_reader import Reader
            from core.netrep.store import get_store
            reader = self._netx_reader = Reader(get_store(), self.get_netx_seq(), self._own_box_call(),
                                                keys=self._netx_key, allowed=self._netx_allowed,
                                                udb_take=self._netx_udb_take)
        return reader

    @staticmethod
    def _netx_udb_take(call: str, tail: str, signed: bool, seq, meta: dict):
        """ 3.7 (R83 A6): the UDS1 part of a NETX run of kind udb -> the user DB (review id or an error key) """
        from UserDB.sync import mail
        from UserDB.sync.hub import get_hub
        return mail.take_part(get_hub(), call, tail, signed=signed, seq=seq, meta=meta)

    def _netx_udb_parts(self, call: str, since: int):
        """ 3.7 (R83 A6, Sender.udb_parts): ([Base64 UDS1 part, ...], rev_to) of our user DB since the cursor for
            this partner; None when it is no sync partner, its software reads no udb, or nothing changed """
        if not self._netx_udb_on(call):
            return None
        from UserDB.sync.hub import get_hub
        return self.udb_texts(get_hub(), call, since)

    @staticmethod
    def udb_texts(hub, call: str, since: int):
        """ ([Base64 UDS1 part, ...], rev_to) for a sync partner of the hub; None: no partner or nothing new """
        from UserDB.sync import mail, uds1
        if not hub.partners.accepts(call):
            return None
        parts, rev_to = mail.build_parts(hub, call, since)
        if len(parts) == 1:
            try:
                empty = not uds1.decode(parts[0], key=hub.partners.key_bytes(call), need_signature=False).records
            except uds1.UDSError:
                empty = False
            if empty:
                return None                 # nothing new: no mail
        return [mail.to_text(p) for p in parts], rev_to

    def _netx_allowed(self, call: str, kind: str) -> bool:
        """ 3.2 / 6.4: a configured partner with netx and this kind on """
        from bbs.bbs_cfg_compat import netx_on
        return netx_on((self._fwd_cfg or {}).get(str(call or '').upper()), kind)

    @staticmethod
    def _netx_key(call: str):
        """ (UDS1 key bytes or None, key expected); an error never means allowed (3.10.3 F2) """
        try:
            from UserDB.sync.hub import get_hub
            partners = get_hub().partners
            return partners.key_bytes(call), bool((partners.get(call) or {}).get('key_expected'))
        except Exception as ex:     # noqa: BLE001 - a broken key store: expected, so 'signature'
            log_throttled(BBS_LOG, logging.WARNING, ('netx_key',), f"BBS NETX: no key store ({type(ex).__name__})")
            return None, True

    # NETX sender (bbs_netx.md 2.1, 3.2, 3.2.1; R82): routes / links to PoPT partners with netx on
    NETX_SEND_EVERY_S = 300         # which software speaks NETX: bbs_netx_software.NETX_SOFTWARE (one list)

    def get_netx_sender(self):
        sender = self.__dict__.get('_netx_sender')
        if sender is None:
            from bbs.bbs_netx_send import SendState, Sender
            from cfg.constant import CFG_bbs_data_path, VER
            own = {'call': self._own_box_call().upper().split('-')[0], 'bbs': str(self._own_bbs_address).upper(),
                   'sw': f'PoPT/{VER}'}
            state = SendState(CFG_bbs_data_path, persist=bool(self.__dict__.get('_service_persist')))
            sender = self._netx_sender = Sender(state, self.get_netx_seq(), own)
            sender.wp_part = self._netx_wp_part
            sender.udb_parts = self._netx_udb_parts
        return sender

    # 3.2.3 (variant A): WP and NETX in one mail to a partner that reads it
    def _wp_joinable(self, call: str, pcfg) -> bool:
        """ the partner's SID names a software that reads the joined mail ('wp' in NETX_SOFTWARE) and NETX runs
            go to it (netx with a kind on); never with the kind udb (3.7) """
        from bbs.bbs_cfg_compat import netx_on
        from bbs.bbs_netx_software import partner_capable
        if not isinstance(pcfg, dict) or not any(netx_on(pcfg, k) for k in ('routes', 'links')):
            return False
        return not self._netx_udb_on(call) and partner_capable(self.get_partner_sid(), call, 'wp')

    def _wp_rows_fnc(self):
        try:
            fnc = getattr(self.get_userDB(), 'wp_rows', None)
        except Exception:       # noqa: BLE001 - no user DB: nothing to send
            return None
        return fnc if callable(fnc) else None

    def _netx_wp_part(self, call: str):
        """ the WP part of the NETX run to call (Sender.wp_part): its due lines, None without any. A line with an
            IP address (6.1) is left out and never sent again: the cursor goes past it """
        from bbs.bbs_netx_send import has_ip
        from bbs.bbs_wp_out import LINES_MAX, joined_lines
        pcfg = (self._fwd_cfg or {}).get(call)
        rows_fnc = self._wp_rows_fnc()
        if rows_fnc is None or not self._wp_joinable(call, pcfg):
            return None
        wp_out = self.get_wp_out()
        if not wp_out.due(call, pcfg, time.time(), netx_udb=self._netx_udb_on(call)):
            return None
        cursor = wp_out.cursor(call)
        rows, new_cursor = rows_fnc(cursor, LINES_MAX)
        entries = joined_lines(rows)
        keep = [(line, used) for line, used in entries if not has_ip(line)]
        if len(keep) < len(entries):
            # one WARNING a run with the number, never the line (KOORDINATION zu BBS-561)
            BBS_LOG.warning(self._logTag + f'WP to {call}: {len(entries) - len(keep)} line(s) with an IP address '
                                           f'left out (6.1)')
        if not keep:
            if new_cursor != cursor:
                wp_out.move_cursor(call, new_cursor)
            return None
        return _WpPart(self, wp_out, rows_fnc, call, cursor, new_cursor, keep)

    def _netx_partners(self) -> list:
        """ [(call, pcfg)] of the configured partners with netx on whose SID names a NETX software (2.1,
            bbs_netx_software) """
        from bbs.bbs_cfg_compat import netx_on
        from bbs.bbs_netx_software import partner_capable
        sid, out = self.get_partner_sid(), []
        for call, pcfg in dict(self._fwd_cfg or {}).items():
            if not any(netx_on(pcfg, k) for k in ('routes', 'links', 'udb')):
                continue
            if partner_capable(sid, call):
                out.append((call, pcfg))
        return out

    def _netx_rows_of(self, kind: str):
        """ (rows, trunc) of the own data; an error gives no rows and no run of that kind """
        from bbs import bbs_netx_change as nc
        if kind == 'routes':
            cols = ('path', 'destBBS', 'fromBBS', 'hops', 'destR1', 'destR2', 'destR3', 'destR4', 'destR5',
                    'destR6', 'lastUpdate')
            paths = [dict(zip(cols, row)) for row in (self._db.bbs_get_fwdPaths() or ()) if len(row) >= len(cols)]
            return nc.routes_rows(paths, list(self._fwd_cfg or {}), own_call=self._own_box_call())
        from UserDB.sync import infra
        sources = infra.collect_sources(self._port_handler)
        return nc.links_rows(self._netx_link_candidates(sources), lambda c: infra.infra_kind(c, sources) is not None,
                             tell_ip=self._netx_box_key('netx_tell_ip_links'))

    def _netx_link_candidates(self, sources) -> list:
        """ F: forward partners (age from the last forward session), N: NET/ROM neighbours (state of the link,
            medium of the port), D: digis of the own forward paths; a time the source does not have: age 0 """
        now, out = time.time(), []
        sid = self.get_partner_sid()
        for call in sources.partners:
            ts = sid.get(call).get('ts')
            out.append({'call': call, 'ltype': 'F', 'medium': '', 'state': '', 'ok_pct': None,
                        'age_d': int(max(0, now - ts) // 86400) if isinstance(ts, float) else 0})
        engine = getattr(self._port_handler, 'get_routing_engine', lambda: None)()
        ports = dict(self._port_handler.get_all_ports() or {})
        for peer in list(getattr(getattr(engine, 'db', None), 'peers', ()) or ()):
            kind = str(getattr(ports.get(getattr(peer, 'port_id', None)), 'port_kind', '') or '').upper()
            state = {'up': '1', 'down': '0'}.get(getattr(peer, 'link_state', ''), '')
            heard = getattr(peer, 'heard_t', 0) or 0
            out.append({'call': getattr(peer, 'call', ''), 'ltype': 'N', 'state': state, 'ok_pct': None,
                        'medium': 'I' if kind in ('AXIP', 'TELNET') else 'R',
                        'age_d': int(max(0, now - heard) // 86400) if heard else 0})
        for call in sources.own_path_digis:
            out.append({'call': call, 'ltype': 'D', 'medium': '', 'state': '', 'ok_pct': None, 'age_d': 0})
        return out

    def _netx_box_key(self, key: str):
        from bbs.bbs_cfg_compat import new_key
        return new_key(self._pms_cfg or {}, key)

    def _netx_send_pn(self, call: str, kind: str, seq: int, part: int, n: int, text: str) -> bool:
        """ one NETX part as a PN NETX@own -> NETX@partner, subject 'NETX <kind> <seq36>', BID of 2.1 """
        from bbs import bbs_netx
        pcfg = (self._fwd_cfg or {}).get(call) or {}
        partner_at = submit.full_address(call, self._own_box_call(), partner_regio=str(pcfg.get('regio', '') or ''))
        if not partner_at:
            log_throttled(BBS_LOG, logging.WARNING, f'netx_addr_{call}',
                          self._logTag + f'NETX to {call}: no H address of the partner (regio), not sent')
            return False
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(message_type='P', sender='NETX', sender_bbs=str(self._own_bbs_address),
                            receiver='NETX', recipient_bbs=partner_at, flag='S+',
                            subject=f'NETX {kind} {bbs_netx.seq36(seq)}',
                            bid_mid=bbs_netx.bid(seq, part, self._own_box_call()),
                            msg=(text.replace('\n', '\r') + '\r').encode('ascii', 'replace')))
        mid = self.new_msg(out_msg)
        if not mid or not self.add_local_msg_to_fwd_by_id(mid, fwd_bbs_call=call):
            BBS_LOG.error(self._logTag + f'NETX {kind} to {call}: part {part}/{n} not queued (MID {mid})')
            return False
        BBS_LOG.info(self._logTag + f'NETX {kind} to {call}: part {part}/{n} queued (MID {mid})')
        return True

    def _netx_key_of(self, call: str):
        key, _expected = self._netx_key(call)
        return key

    def _netx_send_task(self, now=None):
        """ every 5 min: interval runs and change updates (bbs_netx_send.Sender.step) """
        now = time.time() if now is None else now
        if now < self.__dict__.get('_netx_send_next', 0):
            return 0
        self._netx_send_next = now + self.NETX_SEND_EVERY_S
        partners = self._netx_partners()
        if not partners:
            return 0
        return self.get_netx_sender().step(partners, self._netx_rows_of, self._netx_key_of, self._netx_send_pn,
                                           change_on=bool(self._netx_box_key('netx_change_update')),
                                           quiet_min=self._netx_box_key('netx_change_quiet_min'), now=now)

    # ------------------------------------------------------------ NETX automatic mode (bbs_netx.md 3.6, R83 A6)
    NETX_AUTO_EVERY_S = 3600

    def netx_auto_stage(self) -> int:
        from bbs import bbs_netx_auto
        return bbs_netx_auto.stage(self._netx_box_key('route_auto'))

    def get_netx_reported(self, now=None) -> list:
        """ what the configured partners reported over NETX (bbs_netx_auto.reported) - [] at stage 0 """
        if self.netx_auto_stage() < 1:
            return []
        from bbs import bbs_netx_auto
        from core.netrep.store import get_store
        return bbs_netx_auto.reported(get_store(), list(self._fwd_cfg or {}), now)

    def get_netx_auto_state(self):
        state = self.__dict__.get('_netx_auto_state')
        if state is None:
            from bbs.bbs_netx_auto import AutoState
            from cfg.constant import CFG_bbs_data_path
            state = self._netx_auto_state = AutoState(CFG_bbs_data_path,
                                                      persist=bool(self.__dict__.get('_service_persist')))
        return state

    def netx_auto_inputs(self, now=None) -> tuple:
        """ (route data, its analysis) as the route audit has them; (src, None) without a section 'reported' """
        from core.route_audit import rules
        from core.statistics import bbs_routes_provider as br
        now = time.time() if now is None else now
        src = self.get_fwd_route_data(now)
        if not src.get('reported'):
            return src, None
        return src, br.analyse(src, now, rules.settings())

    def netx_auto_suggestions(self, now=None) -> tuple:
        """ (B11 list, B12 list) of bbs_netx_auto from the route data, as the route audit has them """
        from bbs import bbs_netx_auto
        src, res = self.netx_auto_inputs(now)
        if res is None:
            return [], []
        return (bbs_netx_auto.b11(res['pairs'], src['reported'], bbs_netx_auto.working(res['partners']), res['own']),
                bbs_netx_auto.b12(res['pairs'], src['reported'], res['own']))

    def _netx_auto_task(self, now=None) -> int:
        """ hourly: the stage 2 check (3.6.2: also the switch-off after stage 2); at stage >= 1 the weekly sysop PN
            with the open B11/B12 suggestions (none: no PN) """
        from bbs import bbs_netx_auto, bbs_netx_auto_run
        now = time.time() if now is None else now
        if now < self.__dict__.get('_netx_auto_next', 0):
            return 0
        self._netx_auto_next = now + self.NETX_AUTO_EVERY_S
        stage = bbs_netx_auto_run.saved_stage()      # review F1: the saved value, not the copy of the last reinit
        done = 0
        try:
            done = bbs_netx_auto_run.check(self, stage, now)
        except Exception as ex:      # noqa: BLE001 - the stage 2 check never stops the cron
            log_throttled(BBS_LOG, logging.ERROR, ('netx_auto_s2', type(ex).__name__),
                          self._logTag + f'NETX stage 2 check failed: {ex!r}')
        if stage < 1:
            return done
        state = self.get_netx_auto_state()
        with bbs_netx_auto_run.lock(self):         # review F4: not between the data() and update() of an undo
            if not bbs_netx_auto.pn_due(state.get('pn_ts'), now):
                return done
            state.set('pn_ts', now)
            state.save()
        s11, s12 = self.netx_auto_suggestions(now)
        text = bbs_netx_auto.pn_text(s11, s12, lambda ts: time.strftime('%Y-%m-%d', time.gmtime(ts)))
        if not text:
            return done
        self.send_sysop_msg('NETX suggestions', text)
        return done + 1

    def route_auto_undo(self, cid: int) -> dict:
        """ bbs.route_auto_undo (3.6.2): one automatic change of stage 2 undone by the sysop -> {ok, state, error} """
        from bbs import bbs_netx_auto_run
        return bbs_netx_auto_run.undo(self, cid)

    def route_auto_changes(self) -> list:
        """ the automatic changes of stage 2, newest first (bbs.netx_state 'auto_changes') """
        from bbs import bbs_netx_auto
        state = self.__dict__.get('_netx_auto_state')
        if state is None and self.netx_auto_stage() < 1:
            return []
        return bbs_netx_auto.change_rows(self.get_netx_auto_state().data().get('changes'))

    def netx_send_now(self, call: str, way: str = 'bbs.netx_send_now') -> int:
        """ the sysop's 'send now' for one partner (3.2): whole runs, at most one a UTC day per kind. One audit
            line each time (KOORDINATION>GUI-308: by, way, partner, runs sent; also when nothing went) """
        call = str(call or '').upper()
        pcfg = dict(self._netx_partners()).get(call)
        sent = 0 if pcfg is None else self.get_netx_sender().send_now(call, pcfg, self._netx_rows_of,
                                                                       self._netx_key_of, self._netx_send_pn)
        try:
            from core.security import get_security
            from core.ui_port.actor import current
            get_security().audit('bbs', 'bbs_netx_send_now', call=call or '-', by=current() or 'system',
                                 way=str(way)[:40], runs=int(sent), sendable=pcfg is not None)
        except Exception as ex:      # noqa: BLE001 - sent; the audit never breaks it
            BBS_LOG.warning(f"NETX: audit not written ({ex!r})")
        return sent

    # NETX facades (bbs_netx.md 6.4, SECURITY>BBS-133): state, switches, send now
    NETX_PARTNER_KEYS = ('netx', 'netx_routes', 'netx_links', 'netx_udb', 'netx_interval')
    NETX_BOX_KEYS = ('netx_tell_ip_links', 'netx_change_update', 'netx_change_quiet_min')

    def netx_state(self) -> dict:
        """ {box: {key: value}, partners: [{call, keys, popt, version, capable, sid_known, sendable,
            kinds: {kind: {seq, ts}}, throttle, wp: {out, interval, last, rx, ask_auto}}],
            reader: counts, sender: counts, auto_changes: [stage 2 changes, newest first]} - numbers and calls
            only, no address. R83 P120: box wp_ask (the switch as the core applies it, F5) and per partner 'wp'
            (WP out mode and interval, when the last WP mail was queued and a WP PN of it came, wp_ask_auto) """
        from bbs import bbs_wp_link
        from bbs.bbs_cfg_compat import new_key
        from bbs.bbs_netx_software import partner_capable
        sid = self.get_partner_sid()
        wp_out = self.get_wp_out()
        sendable = {c for c, _p in self._netx_partners()}
        sender = self.__dict__.get('_netx_sender')        # only what exists: the state view builds nothing
        partners = []
        for call, pcfg in sorted(dict(self._fwd_cfg or {}).items()):
            ent = (sender.state(call) if sender is not None else None) or {}
            kinds = {k: {'seq': v.get('whole_seq'), 'ts': v.get('whole_ts', 0)}
                     for k, v in (ent.get('kinds') or {}).items()}
            if isinstance(ent.get('udb'), dict):        # R83 A6: the last udb run (3.7)
                kinds['udb'] = {'seq': ent['udb'].get('seq'), 'ts': ent['udb'].get('ts', 0)}
            ver = sid.popt_version(call) if sid.is_popt(call) else ()
            partners.append({'call': call, 'keys': {k: new_key(pcfg, k) for k in self.NETX_PARTNER_KEYS},
                             'popt': bool(sid.is_popt(call)), 'version': '.'.join(str(v) for v in ver or ()),
                             'capable': partner_capable(sid, call), 'sid_known': bool(sid.get(call)),
                             'sendable': call in sendable, 'kinds': kinds,
                             'throttle': dict(ent.get('throttle') or {}), 'wp': self._wp_view(wp_out, call, pcfg)})
        reader = self.__dict__.get('_netx_reader')
        box = {k: self._netx_box_key(k) for k in self.NETX_BOX_KEYS}
        box['wp_ask'] = bbs_wp_link.ask_on(self)
        return {'box': box, 'partners': partners,
                'reader': dict(reader.counts) if reader is not None else {},
                'sender': dict(sender.counts) if sender is not None else {},
                'auto_changes': self.route_auto_changes()}

    @staticmethod
    def _wp_view(wp_out, call: str, pcfg) -> dict:
        """ P120 (f): one partner's WP out and WP ask view - modes and time stamps, never a cursor or an address """
        from bbs.bbs_cfg_compat import new_key
        got = wp_out.get(call) if wp_out is not None else {}

        def stamp(key):
            value = got.get(key)
            return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0
        return {'out': str(new_key(pcfg or {}, 'wp_out')), 'interval': str(new_key(pcfg or {}, 'wp_out_interval')),
                'last': stamp('last'), 'rx': stamp('rx'), 'ask_auto': new_key(pcfg or {}, 'wp_ask_auto') is True}

    def netx_set(self, call: str, key: str, value) -> tuple:
        """ one NETX switch -> (ok, errors): a partner key (call given) or a box key (call ''), saved over
            apply_cfg; a value not of the key's form: ValueError; the same value: nothing written """
        from bbs.bbs_cfg_compat import NEW_KEYS
        call = str(call or '').strip().upper()
        if key not in (self.NETX_PARTNER_KEYS if call else self.NETX_BOX_KEYS):
            raise ValueError(f'netx key: {key}')
        spec = NEW_KEYS[key]
        if type(value) is not type(spec['old']) or value not in spec['values']:
            raise ValueError(f'{key}: not allowed {value!r}')       # 1 is no True, 'on' no bool
        old = POPT_CFG.get_BBS_cfg()
        new = copy.deepcopy(old)
        if call:
            target = (new.get('fwd_bbs_cfg') or {}).get(call)
            if not isinstance(target, dict):
                raise ValueError(f'no partner {call}')
        else:
            target = new
        if key in target and target[key] == value and type(target[key]) is type(value):
            return True, []
        target[key] = value
        ok, errors, _pending = self.apply_cfg(new, way='bbs.netx_set')
        if ok:
            BBS_LOG.info(self._logTag + f"NETX: {key} = {value!r}" + (f" for {call}" if call else ''))
            try:
                from core.security import get_security
                get_security().audit('bbs', 'bbs_netx_set', call=call or '-', key=key, value=str(value))
            except Exception as ex:      # noqa: BLE001 - saved; the audit never breaks it
                BBS_LOG.warning(f"NETX: audit not written ({ex!r})")
        return bool(ok), errors

    def _read_netx_pn(self, record: dict):
        """ the NETX reader of the service intake: the result is counted in the reader (netx_state); the WP lines
            before the block of part 1 (3.2.3) go to WP in first - also when the block is damaged """
        try:
            self._read_netx_wp(record)
        except Exception as ex:     # noqa: BLE001 - the WP part never stops the NETX reader
            log_throttled(BBS_LOG, logging.ERROR, ('netx_wp_in',), self._logTag + f'WP part of a NETX mail: {ex!r}')
        self.get_netx_reader().read(record)
        return True

    # a line of the text (re.M): the line end as (?=\n|\Z), not '$' (structure guard test_tw_re_match_dollar_guard)
    _PART_RE = re.compile(r'^part=([0-9]+)/[0-9]+[ \t]*(?=\n|\Z)', re.M)

    def _read_netx_wp(self, record: dict) -> bool:
        """ 3.2.3: lines before -----BEGIN POPT-NETX----- of part 1 from a configured partner's session, the box
            writing as NETX -> WP in (rank W); parts 2-8 carry none (ignored) """
        from bbs import bbs_netx
        msg = record.get('msg') or b''
        text = msg.decode('latin-1') if isinstance(msg, (bytes, bytearray)) else str(msg)
        if len(text) > bbs_netx.MAIL_MAX:
            return False
        at = text.find(bbs_netx.BEGIN)
        if at <= 0 or not text[:at].strip():
            return False
        partner = str(record.get('partner', '') or '').strip().upper().split('-')[0]
        if partner not in (self._fwd_cfg or {}):
            return False
        if str(record.get('sender') or '').strip().upper().split('-')[0] != 'NETX':
            return False
        part = self._PART_RE.search(text[at:].replace('\r', '\n'))
        if part and part.group(1) != '1':
            return False
        if not self.get_wp_in().read_netx_part(text[:at], partner, record.get('bid', '')):
            return False
        self.get_wp_out().note_rx(partner)          # it sends WP: 'auto' may answer (3.9.4)
        return True

    def get_wp_in(self):
        """ NETX T1 (bbs_netx.md 3.9.2): the WP reader; the user DB writes (wp_apply), else rows are only read """
        wp_in = self.__dict__.get('_wp_in')
        if wp_in is None:
            from bbs.bbs_wp_in import WpIn
            wp_in = self._wp_in = WpIn(own_calls=self._wp_own_calls(), apply=self._wp_apply_fnc())
        return wp_in

    def _wp_own_calls(self) -> list:
        """ userdb_sync.md 5.2 rule 0: the BBS call, every station and port call - never changed by WP """
        calls = [str((self._pms_cfg or {}).get('user', '') or '')]
        try:
            from core.routing.config import get_own_calls
            calls += get_own_calls(POPT_CFG)
        except Exception:       # noqa: BLE001 - no station config (tests, early start): the BBS call still counts
            pass
        return calls

    def _wp_apply_fnc(self):
        try:
            user_db = self.get_userDB()
        except Exception:       # noqa: BLE001 - no user DB: the WP lines are only read and counted
            return None
        fnc = getattr(user_db, 'wp_apply', None)
        return fnc if callable(fnc) else None

    def _read_wp_pn(self, record: dict):
        """ the WP reader of the service intake: the partner counts for WP out 'auto' (3.9.4), then rank W """
        from bbs.bbs_wp_in import is_wp_sender
        from bbs import bbs_wp_link
        if bbs_wp_link.on_wp_pn(self, record) == 'answer':     # T4 3.11.2: the answer to our open request, rank W
            return True
        if is_wp_sender(record):                    # SECURITY>BBS-96: a user's PN to WP never counts for 'auto'
            self.get_wp_out().note_rx(record.get('partner', ''))
        return self.get_wp_in().read_pn(record)

    # NETX T1 (bbs_netx.md 3.9.4): WP out per partner off / on / auto
    WP_OUT_EVERY_S = 3600

    def get_wp_out(self):
        wp_out = self.__dict__.get('_wp_out')
        if wp_out is None:
            from bbs.bbs_wp_out import WpOut
            from cfg.constant import CFG_bbs_data_path
            wp_out = self._wp_out = WpOut(CFG_bbs_data_path, persist=bool(self.__dict__.get('_service_persist')))
        return wp_out

    # PRIO 158 (bbs/bbs_fwd_reach.py): reachability profile per partner -> a call window suggestion
    # ------------------------------------------------------------------ PRIO 163: bulletin themes
    THEMES_EVERY_S = 60
    THEMES_FIRST_S = 30

    def get_themes(self):
        """ the bulletin themes of this config (bbs_themes.Assignment; .on False without themes), cached per
            config and local_theme list; any thread """
        from bbs import bbs_themes
        pms = self.__dict__.get('_pms_cfg') or {}
        cfg = bbs_themes.of_cfg(pms)
        local = tuple(pms.get('local_theme') or ())
        key = (repr(cfg), local)
        cached = self.__dict__.get('_themes_cache')
        if cached is None or cached[0] != key:
            cached = self._themes_cache = (key, bbs_themes.Assignment(cfg, local))
        return cached[1]

    def get_themes_unassigned(self):
        unassigned = self.__dict__.get('_themes_unassigned')
        if unassigned is None:
            from bbs.bbs_themes import Unassigned
            from cfg.constant import CFG_bbs_data_path
            unassigned = self._themes_unassigned = Unassigned(
                CFG_bbs_data_path, persist=bool(self.__dict__.get('_service_persist')))
        return unassigned

    def _themes_task(self, now=None):
        """ once a minute: rubrics of the box that no theme takes -> one warning each (BBS log, event log, notify
            'bbs_theme'), one summary when themes were switched on (KOORDINATION>BBS-212). Returns the warnings. """
        now = time.time() if now is None else now
        due = self.__dict__.get('_themes_next')
        if due is None:
            self._themes_next = now + self.THEMES_FIRST_S
            return []
        if now < due:
            return []
        self._themes_next = now + self.THEMES_EVERY_S
        themes = self.get_themes()
        unassigned = self.get_themes_unassigned()
        counts = (self._db.bbs_web_rubrics(TYP_BL, exclude_flags=BL_HIDDEN, limit=1000) or []) if themes.on else []
        warn, summary = unassigned.sync(themes, counts, self._themes_newest)
        default = themes.default
        if summary:
            text = f'{summary} rubrics have no theme, their bulletins go to {default} - see the theme dialog'
            BBS_LOG.warning(self._logTag + f'themes: {text}')
            self.note_event('theme', text=text, severity='warn')
            self._themes_notify('bbs_theme_many', 'summary', '', n=summary, default=default)
        for rubric, bid, box in warn:
            text = f'Bulletin {bid or "?"} / rubric {rubric} has no theme (-> {default})'
            BBS_LOG.warning(self._logTag + f'themes: {text}' + (f', from {box}' if box else ''))
            self.note_event('theme', partner=box, text=text, bid=bid, severity='warn')
            self._themes_notify('bbs_theme', rubric, f'{bid} {box}'.strip(), rubric=rubric, default=default)
        full = unassigned.full_notice()
        if full:
            text = (f'{full} more rubrics have no theme, the list of {len(unassigned.rows())} is full - '
                    f'see the theme dialog')
            BBS_LOG.warning(self._logTag + f'themes: {text}')
            self.note_event('theme', text=text, severity='warn')
            self._themes_notify('bbs_theme_many', 'full', '', n=full, default=default)
        if unassigned.invalid:
            log_throttled(BBS_LOG, logging.INFO, 'themes_invalid',
                          self._logTag + f'themes: {unassigned.invalid} rubrics not of the form A-Z/0-9 (1-8), '
                                         f'not listed')
        if warn or summary or full:
            events = getattr(getattr(self._port_handler, 'ui_events', None), 'publish', None)
            if callable(events):
                events('bbs_changed', what='themes')
        unassigned.save()
        return warn

    THEMES_COUNTS_S = 10        # the rubric counts of the dialog preview are read at most this often

    def themes_preview(self, value) -> dict:
        """ PRIO 163, the theme dialog (sketch 4.2/4.3, bbs.themes_preview): the assignment of an unsaved bl_themes
            value with the counts of the box, the rubrics without a theme (first/last seen) and the NNTP group of each
            theme. Read only; one GROUP BY at most every THEMES_COUNTS_S (SECURITY>BBS-101 SOLL 2) """
        from bbs import bbs_themes
        from bbs.mail_server.newsfeed import group_name
        now = time.time()
        cached = self.__dict__.get('_themes_counts')
        if cached is None or now - cached[0] >= self.THEMES_COUNTS_S or now < cached[0]:
            rows = self._db.bbs_web_rubrics(TYP_BL, exclude_flags=BL_HIDDEN,
                                            limit=bbs_themes.PREVIEW_RUBRICS) or []
            cached = self._themes_counts = (now, [(str(r), int(c)) for r, c in rows])
        nntp = {}
        try:
            from cfg.mail_srv_cfg import normalize_mail_srv_cfg
            from cfg.popt_config import POPT_CFG
            nntp = normalize_mail_srv_cfg(POPT_CFG.get_CFG_mail_srv())['nntp']
        except Exception as ex:     # no mail server config: no group names, no hidden rubrics
            BBS_LOG.debug(self._logTag + f'themes preview: no NNTP config ({ex!r})')
        prefix = str(nntp.get('group_prefix') or 'bbs')
        case = 'upper' if nntp.get('group_case') == 'upper' else 'lower'
        unassigned = self.__dict__.get('_themes_unassigned')
        return bbs_themes.preview(value, cached[1], local=(self._pms_cfg or {}).get('local_theme') or (),
                                  unassigned_rows=unassigned.rows() if unassigned is not None else (),
                                  hidden=nntp.get('hide_rubrics') or (),
                                  group_of=lambda tid: group_name(prefix, tid, case))

    def themes_lt(self, arg: str = '', text_of=None) -> list:
        """ PRIO 163: the lines of the CLI command LT [<no>|<id>|ALL] (read only, the rubric counts of the box) """
        from bbs import bbs_themes
        counts = self._db.bbs_web_rubrics(TYP_BL, exclude_flags=BL_HIDDEN, limit=1000) or []
        unassigned = self.__dict__.get('_themes_unassigned')
        n = len(unassigned.rows()) if unassigned is not None else 0
        return bbs_themes.format_lt(self.get_themes(), counts, box=(self._pms_cfg or {}).get('user', ''), arg=arg,
                                    text_of=text_of, unassigned=n)

    def _themes_newest(self, rubric: str) -> tuple:
        rows = self._db.bbs_web_in_page(TYP_BL, to_call=rubric, exclude_flags=BL_HIDDEN, limit=1) or []
        return (str(rows[0][1] or ''), str(rows[0][3] or '')) if rows else ('', '')

    @staticmethod
    def _themes_notify(text_key: str, key: str, detail: str, **fmt):
        """ notify 'bbs_theme': short text of the GUI language (rubric, count); BID and box only as detail """
        try:
            from core import notify
            notify.publish('bbs_theme', notify.message(text_key, **fmt), detail=detail, key=f'theme_{key}')
        except Exception as ex:     # the log line is written; the popup is a view
            log_throttled(BBS_LOG, logging.WARNING, 'themes_notify', f'themes: notify: {ex!r}')

    FWD_REACH_EVERY_S = 600

    def get_fwd_reach(self):
        reach = self.__dict__.get('_fwd_reach')
        if reach is None:
            from bbs.bbs_fwd_reach import FwdReach
            from cfg.constant import CFG_bbs_data_path
            reach = self._fwd_reach = FwdReach(CFG_bbs_data_path,
                                               persist=bool(self.__dict__.get('_service_persist')))
        return reach

    def note_fwd_reach(self, call, ok: bool, way: str) -> bool:
        """ one real try of a configured partner (AutoConnTask) or a forward session it opened; never raises """
        try:
            base = str(call or '').upper().split('-')[0]
            if base not in (self._fwd_cfg or {}):
                return False
            return self.get_fwd_reach().note(base, ok, way)
        except Exception as ex:         # noqa: BLE001 - the profile must never stop a forward
            log_throttled(BBS_LOG, logging.ERROR, 'fwd_reach_note', self._logTag + f'reach: {ex!r}')
            return False

    @staticmethod
    def reach_probe_on(cfg: dict) -> bool:
        """ the weekly probe runs only for a partner whose call window is the adopted suggestion (F3): reach_probe
            on and conn_window == reach_window (a window changed by hand ends it) """
        from bbs.bbs_cfg_compat import new_key
        adopted = new_key(cfg, 'reach_window')
        if new_key(cfg, 'reach_probe') is not True or not adopted:
            return False
        return fwd_window.norm((cfg or {}).get('conn_window'))[0] == adopted

    def reach_profile(self, call: str, way: str = '') -> dict:
        """ PRIO 158: the profile of one configured partner for the BBS window / CLI / facade - times and counts only,
            no address (SECURITY>BBS-98): {call, grid {n, k}, hours, reached, since, suggestion, conn_window,
            adopted, probe} or {} for an unknown partner """
        base = str(call or '').upper().split('-')[0]
        cfg = (self._fwd_cfg or {}).get(base)
        if not cfg:
            return {}
        from bbs.bbs_cfg_compat import new_key
        reach = self.get_fwd_reach()
        grid = reach.grid(base, way or None)
        return {'call': base, 'way': way or '', 'grid': {'n': grid['n'], 'k': grid['k']}, 'hours': grid['hours'],
                'reached': grid['reached'], 'since': grid['since'].timestamp() if grid['since'] else None,
                'suggestion': reach.suggest(base, way or None),
                'conn_window': fwd_window.norm(cfg.get('conn_window'))[0],
                'adopted': new_key(cfg, 'reach_window'), 'probe': self.reach_probe_on(cfg)}

    def reach_apply(self, call: str, key: str) -> tuple:
        """ PRIO 158, SECURITY>BBS-98 MUSS 1: takes the CURRENT suggestion of a configured partner over - the window is
            computed here anew, the caller only names it by its key. Writes conn_window, reach_window and reach_probe
            of this one partner through the one save path (apply_cfg) and nothing else. -> (ok, reason) """
        base = str(call or '').upper().split('-')[0]
        if base not in (self._fwd_cfg or {}):
            return False, 'unknown partner'
        win = self.get_fwd_reach().check_key(base, key)
        if win is None:
            return False, 'not the current suggestion'
        new = copy.deepcopy(POPT_CFG.get_BBS_cfg() or {})
        entry = (new.get('fwd_bbs_cfg') or {}).get(base)
        if not isinstance(entry, dict):
            return False, 'unknown partner'
        old = fwd_window.text(entry.get('conn_window')) or 'always'
        entry['conn_window'] = dict(win)
        entry['reach_window'] = dict(win)
        entry['reach_probe'] = True
        ok, errors, _pending = self.apply_cfg(new, way='bbs.netx_set')
        if not ok:
            return False, f'not saved: {errors[:1]}'
        BBS_LOG.info(self._logTag + f'reach: call window of {base} taken over from the suggestion: {old} -> '
                                    f'{fwd_window.text(win)}, weekly probe on')
        return True, ''

    def reach_decline(self, call: str, key: str) -> bool:
        base = str(call or '').upper().split('-')[0]
        if base not in (self._fwd_cfg or {}):
            return False
        ok = self.get_fwd_reach().decline(base, key)
        if ok:
            BBS_LOG.info(self._logTag + f'reach: suggestion for {base} declined, quiet for 91 days')
        return ok

    def _fwd_reach_task(self, now=None):
        """ every 10 min: drop partners no longer configured, the weekly probe outside an adopted window, save """
        now = time.time() if now is None else now
        if now < self.__dict__.get('_fwd_reach_next', 0):
            return 0
        self._fwd_reach_next = now + self.FWD_REACH_EVERY_S
        reach, probed = self.get_fwd_reach(), 0
        reach.keep_only(list(self._fwd_cfg or {}))
        for call, cfg in list((self._fwd_cfg or {}).items()):
            if not self.reach_probe_on(cfg) or fwd_window.conn_open(cfg, now):
                continue
            if not reach.probe_due(call, now):
                continue
            reason = self._auto_fwd_blocker(call, cfg, window=False)
            if reason:
                BBS_LOG.debug(self._logTag + f'reach probe {call}: not now ({reason})')
                continue
            reach.probe_done(call, now)
            BBS_LOG.info(self._logTag + f'reach probe {call}: weekly try outside the call window')
            if self.start_autoFwd(call, probe=True) is not None:
                probed += 1
                self.set_bbs_timeout(call)
        reach.save()
        self._back_route_task()
        return probed

    # PRIO 154 T2 (bbs_forward.md 3.26): PN back route ---------------------------------------------------
    def get_back_route(self):
        store = self.__dict__.get('_back_route')
        if store is None:
            from bbs.bbs_back_route import BackRoute
            from cfg.constant import CFG_bbs_data_path
            store = self._back_route = BackRoute(CFG_bbs_data_path,
                                                 persist=bool(self.__dict__.get('_service_persist')))
            store.keep_only(list(self._fwd_cfg or {}))
        return store

    @staticmethod
    def back_route_on(cfg) -> bool:
        from bbs.bbs_cfg_compat import new_key
        return new_key(cfg, 'pn_back_route') is True

    def note_back_route(self, msg: dict, partner: str) -> bool:
        """ 3.26 learning: a PN stored from the forward session of `partner`. Learned only from a configured
            partner with pn_back_route on, when the origin (the sender's BBS) is the BBS of the lowest R: line
            (SECURITY>BBS-103 F2) and the top R: line is the partner's own stamp (KANN); never the own box or the
            partner itself. True if learned. """
        from bbs.bbs_back_route import base
        from bbs.bbs_fnc import r_hops
        partner = base(partner)
        cfg = (self._fwd_cfg or {}).get(partner)
        if cfg is None or not self.back_route_on(cfg):
            return False
        if str(msg.get('message_type', '')).upper() != 'P' or str(msg.get('flag', '')).upper() == 'H':
            return False
        origin = base(msg.get('sender_bbs'))
        hops = r_hops(msg.get('path') or ())
        if not hops or base(hops[-1][0]) != origin or base(hops[0][0]) != partner:
            return False
        if origin in (base((self._pms_cfg or {}).get('user')), partner):
            return False
        return self.get_back_route().note(origin, partner)

    def _back_route_pick(self, recv_bbs_call: str, cands: list, now=None):
        """ 3.26 pass 1b: (partner, origin, age_d) of the newest back route partner that passed the checks of
            pass 1 (cands), has pn_back_route on and is no alternative-route partner; None if there is none """
        if not recv_bbs_call:
            return None
        now = time.time() if now is None else now
        for partner, last, _n in self.get_back_route().partners(recv_bbs_call, now):
            cfg = (self._fwd_cfg or {}).get(partner)
            if partner not in cands or cfg is None or not self.back_route_on(cfg):
                continue
            if cfg.get('pn_fwd_alter_path', False):
                continue
            return partner, recv_bbs_call, int((now - last) // 86400)
        return None

    def _back_route_task(self):
        """ with the reach step (every 10 min, no cron step of its own): partners no longer configured go, save """
        store = self.__dict__.get('_back_route')
        if store is not None:
            store.keep_only(list(self._fwd_cfg or {}))
            store.save()

    def _netx_udb_on(self, call: str) -> bool:
        """ 3.7 (R83 A6): a PoPT partner with the NETX kind udb on and a software that reads udb gets its user
            data by NETX and no WP lines; below that version (or without SID) WP goes on as before """
        from bbs.bbs_cfg_compat import netx_on
        from bbs.bbs_netx_software import partner_capable
        call = str(call or '').upper()
        return netx_on((self._fwd_cfg or {}).get(call), 'udb') and partner_capable(self.get_partner_sid(), call, 'udb')

    def _wp_out_task(self, now=None):
        """ once an hour: a WP mail to every partner that is due (at most one a day each) """
        now = time.time() if now is None else now
        if now < self.__dict__.get('_wp_out_next', 0):
            return 0
        self._wp_out_next = now + self.WP_OUT_EVERY_S
        rows_fnc = None
        try:
            rows_fnc = getattr(self.get_userDB(), 'wp_rows', None)
        except Exception:       # noqa: BLE001 - no user DB: nothing to send
            rows_fnc = None
        if not callable(rows_fnc):
            return 0
        wp_out, sent = self.get_wp_out(), 0
        for call, pcfg in dict(self._fwd_cfg or {}).items():
            if not wp_out.due(call, pcfg, now, netx_udb=self._netx_udb_on(call)):
                continue
            if self._wp_joinable(call, pcfg) and self._wp_waits(wp_out, rows_fnc, call, pcfg, now):
                continue            # 3.2.3: waits for the next NETX run, one interval at most
            try:
                sent += bool(self._wp_out_one(wp_out, rows_fnc, call, pcfg, now))
            except Exception as ex:     # noqa: BLE001 - one partner never stops the others
                log_throttled(BBS_LOG, logging.ERROR, f'wp_out_{call}', self._logTag + f'WP out to {call}: {ex!r}')
        return sent

    @staticmethod
    def _wp_waits(wp_out, rows_fnc, call: str, pcfg: dict, now: float) -> bool:
        """ 3.2.3: due lines of a partner that reads the joined mail wait (from the first look, kept); without a
            line nothing waits """
        from bbs.bbs_wp_out import LINES_MAX
        rows, _cursor = rows_fnc(wp_out.cursor(call), LINES_MAX)
        if not wp_out.lines(rows):
            wp_out.end_wait(call)
            return False            # _wp_out_one moves the cursor over rows without a line
        return not wp_out.waited_out(call, pcfg, now)

    def _wp_out_one(self, wp_out, rows_fnc, call: str, pcfg: dict, now: float) -> bool:
        from bbs.bbs_wp_out import LINES_MAX, SUBJECT
        cursor = wp_out.cursor(call)
        rows, new_cursor = rows_fnc(cursor, LINES_MAX)
        lines = wp_out.lines(rows)
        if not lines:
            if new_cursor != cursor:
                wp_out.move_cursor(call, new_cursor)        # only the cursor moves
            wp_out.end_wait(call)
            return False
        partner_at = submit.full_address(call, str(self._pms_cfg.get('user', '') or ''),
                                         partner_regio=str(pcfg.get('regio', '') or ''))
        if not partner_at:
            log_throttled(BBS_LOG, logging.WARNING, f'wp_out_addr_{call}',
                          self._logTag + f'WP out to {call}: no H address of the partner (regio), not sent')
            return False
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(message_type='P', sender='WP', sender_bbs=str(self._own_bbs_address), receiver='WP',
                            recipient_bbs=partner_at, subject=SUBJECT, flag='S+',
                            msg=('\r'.join(lines) + '\r').encode('ascii', 'replace')))
        mid = self.new_msg(out_msg)         # a machine mail: no footer
        if not mid or not self.add_local_msg_to_fwd_by_id(mid, fwd_bbs_call=call):
            BBS_LOG.error(self._logTag + f'WP out to {call}: mail not queued (MID {mid})')
            return False
        wp_out.sent(call, new_cursor, now)
        BBS_LOG.info(self._logTag + f'WP out to {call}: {len(lines)} line(s) queued (MID {mid})')
        return True

    def note_wp_bulletin(self, msg: dict, partner: str) -> bool:
        """ a bulletin to WP stored from the forward session of a configured partner (3.9.2, rank B) """
        if str(partner or '').upper().split('-')[0] not in (self._fwd_cfg or {}):
            return False
        return self.get_wp_in().read_bulletin(msg, partner)

    def get_status_reader(self):
        """ NETX S2 (bbs_netx.md 3.3): the reader of the POPT-STATUS reports of other stations """
        reader = self.__dict__.get('_status_reader')
        if reader is None:
            from bbs.bbs_status_reader import StatusReader
            from core.netrep.store import get_store
            reader = self._status_reader = StatusReader(store_getter=get_store, own_call_getter=self._own_box_call,
                                                        topic_getter=self._report_topic)
        return reader

    def _own_box_call(self) -> str:
        return str((self._pms_cfg or {}).get('user', '') or '')

    @staticmethod
    def _report_topic() -> str:
        from cfg.notify_cfg import normalize_report_cfg
        from cfg.popt_config import POPT_CFG
        return normalize_report_cfg((POPT_CFG.get_notify_cfg() or {}).get('status_report'))['topic']

    def note_status_bulletin(self, msg: dict, partner: str) -> bool:
        """ a bulletin stored from the forward session of a configured partner (3.3) """
        if str(partner or '').upper().split('-')[0] not in (self._fwd_cfg or {}):
            return False
        return self.get_status_reader().take(msg, partner)

    def _status_reader_task(self):
        reader = self.__dict__.get('_status_reader')
        if reader is not None:
            reader.run()

    def get_partner_sid(self):
        store = self.__dict__.get('_partner_sid')
        if store is None:
            from bbs.bbs_partner_sid import PartnerSid
            from cfg.constant import CFG_bbs_data_path
            store = self._partner_sid = PartnerSid(CFG_bbs_data_path,
                                                   persist=bool(self.__dict__.get('_service_persist')))
        return store

    def note_partner_sid(self, call: str, software: str, version: str) -> bool:
        """ a forward session read the SID of a configured partner """
        if str(call or '').upper().split('-')[0] not in (self._fwd_cfg or {}):
            return False
        return self.get_partner_sid().note(call, software, version)

    def _service_mail_task(self):
        service = self.__dict__.get('_service_mail')
        if service is None:
            return
        service.run()
        service.cron()

    def _passive_fwd_task(self):
        passive = getattr(self, '_passive_fwd', None)
        if passive is None:
            return
        try:
            passive.cron()
        except Exception:
            logger.exception(self._logTag + 'passive forward')

    def get_passive_fwd(self):
        return getattr(self, '_passive_fwd', None)

    ###################################
    # Task Q
    # R73 (KOORDINATION F6): the queue runs one step per call of tasker() (core tasker, every 0.1 s). The plain
    # queue gets its turn at the latest after PRIO_STREAK_MAX steps of the prio queue (the forward check queues
    # itself again while it has a backlog), so no step waits for good.
    PRIO_STREAK_MAX = 4
    # the steps of the 60 s task, in this order, one per call (before all of them in one call of main_cron)
    MIN_STEPS = ('_mail_import', '_check_msg2fwd', '_status_counts', '_pn_balance', '_bl_group_warn_check',
                 '_sysop_gate', '_speed_store')

    def _plain_tasks(self) -> dict:
        return {
            '_mail_import':             self._mail_import_task,
            '_check_msg2fwd':           self._check_msg2fwd,
            '_status_counts':           self._status_counts_task,
            '_pn_balance':              self._pn_balance_schedule,
            '_bl_group_warn_check':     self._bl_group_warn_schedule,
            '_sysop_gate':              self._sysop_gate_flush,
            '_speed_store':             self._speed_store_flush,
        }

    def _tasker_queue(self):
        streak = self.__dict__.get('_prio_streak', 0)
        if self._tasker_q_prio and not (self._tasker_q and streak >= self.PRIO_STREAK_MAX):
            self._prio_streak = streak + 1
            task = self._tasker_q_prio.pop(0)
            self._step(task, {
                '_in_msg_fwd_check':        self._in_msg_fwd_check_task,
                '_fwd_port_tasks':          self._fwd_port_task,
                '_build_new_fwd_Q':         self._build_new_fwd_Q_task,
                '_check_new_port_tasks':    self._check_new_port_task,
                '_exec_fwdQ':               self._exec_fwdQ_task,
                '_pn_balance_move':         self._pn_balance_move_task,
                '_bl_group_warn':           self._bl_group_warn_task,
            }[task])            # the schedulers queue it again (60 s check, 5 s ports)
            return True
        elif self._tasker_q:
            self._prio_streak = 0
            task = self._tasker_q.pop(0)
            self._step(task, self._plain_tasks()[task])
            return True
        self._prio_streak = 0
        return False

    def _add_tasker_q(self, fnc_name: str, prio=True):
        if prio:
            if fnc_name in self._tasker_q_prio:
                return
            self._tasker_q_prio.append(
                fnc_name
            )
        else:
            if fnc_name in self._tasker_q:
                return
            self._tasker_q.append(
                fnc_name
            )
    ###################################
    # Tasks
    def _5sec_task(self):
        if time.time() > self._var_task_5sec:
            self._var_task_5sec = time.time() + 5
            self._step('fwd_port_tasks', self._fwd_port_tasks)  # Checks Block Timer / Resets Block timer

    def _60sec_task(self):
        if time.time() > self._var_task_60sec:
            self._var_task_60sec = time.time() + 60
            for name in self.MIN_STEPS:         # R73 F6: one step per tasker() call, in this order
                self._add_tasker_q(name, prio=False)

    # B13 (Lücken-Audit R42): the 58d group warning reached no one. Checked once a day in the BBS task queue; a warning
    # is sent to the sysop as a PN, the same one again only after BL_GROUP_REWARN_S (memory only).
    BL_GROUP_CHECK_S = 86400
    BL_GROUP_REWARN_S = 7 * 86400

    def _bl_group_warn_schedule(self):
        now = time.time()
        if now < self.__dict__.get('_bl_group_next', 0):
            return
        self._bl_group_next = now + self.BL_GROUP_CHECK_S
        if bl_group.groups(self._fwd_cfg, self._pms_cfg):
            self._add_tasker_q('_bl_group_warn')

    def _bl_group_warn_task(self, now: float = None):
        now = time.time() if now is None else now
        warned = self.__dict__.setdefault('_bl_group_warned', {})
        lang = POPT_CFG.get_guiCFG_language()
        lines = []
        for group, member in self.get_bl_group_warnings(now):
            key = (str(group), str(member))
            if now - warned.get(key, 0) < self.BL_GROUP_REWARN_S:
                continue
            warned[key] = now
            lines.append(get_strTab('bbs_bl_group_warn_edge', lang).format(group, member))
        if lines:
            self.send_sysop_msg(spn('bbs_spn_t_bl_group'), '\r'.join(lines) + '\r')
        return lines

    def _pn_balance_schedule(self):
        """ 58d stage 2: only with a partner that has the switch; the move runs in the BBS task queue """
        if any((cfg or {}).get('fwd_balance_pn', False) for cfg in self._fwd_cfg.values()):
            self._add_tasker_q('_pn_balance_move')

    def _status_counts_task(self):
        """ PRIO 58b: mailbox counts for the overview, a step of the BBS task queue in the core tasker (never in the
        Tk thread) """
        try:
            new = self._db.bbs_web_in_count('P', exclude_flags=('DL', 'H'), new_only=True)
            total = self._db.bbs_count_active(exclude_flags=())
            hold = total - self._db.bbs_count_active(exclude_flags=('H',))
        except Exception as ex:
            BBS_LOG.debug(self._logTag + f'status counts: {ex!r}')
            return
        self._st().set_counts(new=new, hold=max(0, hold), reject_today=self._reject_today())
        self._held_counts_task()

    def _reject_today(self, now: float = None):
        """ R70 PRIO 58 rest L5: proposals this box refused, R/E, since local midnight ('mail_rx_rej' of all partners in
            the hourly ring, memory: since the start when that was later); None without the ring """
        hourly = self.__dict__.get('fwd_hourly')
        if hourly is None:
            return None
        now = time.time() if now is None else now
        day = time.localtime(now)
        midnight = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))
        return sum(n for _h, counts in hourly.hours(midnight) for name, n in counts.items()
                   if name.startswith('mail_rx_rej:'))

    def _held_counts_task(self):
        """ R41: counts of held mails for held_summary() (BBS task queue in the core tasker, DB). Before
            DEV-DB's bbs_hold_counts the summary stays empty (no hint). """
        if not callable(getattr(self._db, 'bbs_hold_counts', None)):
            return
        try:
            summary = BBSHold(self._db).counts()
        except Exception as ex:
            BBS_LOG.debug(self._logTag + f'held counts: {ex!r}')
            return
        self._held_summary = summary
        self._held_notify(summary)

    HELD_NOTIFY_EVERY_S = 3600      # B7: the default gap between two 'bbs_held' notices (notify 'held_every_min')

    def _held_every_s(self) -> float:
        """ B7 (KOORDINATION): notify cfg 'held_every_min' (5-1440, default 60) in seconds; read at each notice """
        try:
            from cfg.notify_cfg import normalize_notify_cfg
            return 60.0 * normalize_notify_cfg(POPT_CFG.get_notify_cfg())['held_every_min']
        except Exception as ex:     # noqa: BLE001  the default gap then
            BBS_LOG.debug(getattr(self, '_logTag', '') + f'held notify gap: {ex!r}')
            return float(self.HELD_NOTIFY_EVERY_S)

    def _held_notify(self, summary: dict, now: float = None):
        """ B7: notify 'bbs_held' when more mails are held than at the last notice, at most once in
            'held_every_min' minutes (the count runs every 60 s: mails held within that time come in the next
            notice). No held mail left: the next one notifies again. Never raises """
        try:
            count = int((summary or {}).get('count', 0) or 0)
            now = time.time() if now is None else now
            told, told_at = self.__dict__.get('_held_told', (0, None))
            if count < told:                # released or discarded: a mail held later counts as new
                told = count
                self._held_told = (count, told_at)
            if count <= 0:
                return
            if count <= told or (told_at is not None and now - told_at < self._held_every_s()):
                return
            self._held_told = (count, now)
            from core import notify
            notify.publish('bbs_held', notify.message('bbs_held', n=count), key='bbs_held')
        except Exception as ex:     # the GUI tab and BOX LH still show them
            log_throttled(BBS_LOG, logging.WARNING, 'held_notify', f'held mails: notify: {ex!r}')

    def held_summary(self) -> dict:
        """ R41 (agreement DEV-CLI CLI>BBS-31): dict(count, pn, bl, oldest_ts) of the held mails, from memory
            (counted in the BBS task queue every 60 s): no DB, no file, no lock; any thread, never blocks.
            count 0 until the first count: then no hint. """
        summary = getattr(self, '_held_summary', None) or {}
        return dict(count=int(summary.get('count', 0) or 0), pn=int(summary.get('pn', 0) or 0),
                    bl=int(summary.get('bl', 0) or 0), oldest_ts=summary.get('oldest_ts'))

    def get_hold(self) -> BBSHold:
        """ R41: the facade for held mails (DB calls: not from the port/RX thread) """
        return BBSHold(self.get_db, on_event=self.note_event)

    def get_mail_trash(self) -> BBSMailTrash:
        """ R43: incoming mails to the trash and back, with log (DB calls: not from the port/RX thread) """
        return BBSMailTrash(self.get_db)

    def _30sec_task(self):
        """ Dynamic Timing """
        if time.time() > self._var_task_fwdQ_timer:
            self._var_task_fwdQ_timer = time.time() + 30  # Maybe 120 ?

    def _check_msg2fwd(self):
        if self._check_task_lock:
            return
        self._check_task_lock = True
        try:
            if self._pms_cfg.get('enable_fwd', True):
                # BBS-Mode (S&F enabled)
                self._in_msg_fwd_check()
            self._fwd_port_tasks()          # Checks Block Timer / Resets Block timer
            self._build_new_fwd_Q()
            self._check_new_port_tasks()    # Check for new Port-Tasks
            self._exec_fwdQ()
        finally:
            self._check_task_lock = False   # never left set: it would stop every later check


    ######################################
    # Add SYSOP-Msg (Noty) to the system
    def housekeeping_possible(self) -> bool:
        """ A7, for DEV-Core's night job (CORE>BBS-30): the DB layer has all housekeeping methods """
        from bbs import bbs_hk_run
        return bbs_hk_run.possible(self._db)

    def _hk_returner(self):
        """ A7 spec 5: the noroute(row) of one night - the memory loaded once (SECURITY>BBS-130 KANN 1); when it
            cannot be written, no further return this night (SOLL 1, fail-closed) """
        from bbs import bbs_hk_return, bbs_hk_step
        from cfg.constant import CFG_data_path
        folder = bbs_hk_step.bbs_dir(CFG_data_path)
        state = dict(returns=bbs_hk_return.Returns(folder) if folder else None)

        def noroute(row: dict) -> bool:
            if state['returns'] is None:
                return False
            res = self._hk_return(row, state['returns'])
            if res is None:
                state['returns'] = None
            return bool(res)
        return noroute

    def _hk_return(self, row: dict, returns):
        """ A7 spec 5: the return of a PN that has stood with no way for n days, as a PN of this box to its sender
            at the box of the lowest R: line - once per BID, at most hk_return_per_day a UTC day; only when there
            is still no way (a partner may have come meanwhile). The BID is saved BEFORE the send
            (SECURITY>BBS-130 SOLL 1). -> True sent, False not, None the memory cannot be written (stop) """
        from bbs import bbs_housekeeping as hk
        cfg = hk.merged(self._pms_cfg.get('bbs_hk_cfg', {}))
        bid = str(row.get('bid') or '')
        if not returns.may(bid, cfg['hk_return_per_day']):
            return False
        mail = self.get_trash_msg_fm_BID(row.get('msgid'), tag='IN') or {}
        if str(mail.get('bid') or '') != bid:
            return False
        probe = dict(mid=row.get('msgid'), receiver=mail.get('to_call', ''), recipient_bbs=mail.get('to_bbs', ''),
                     recipient_bbs_call=str(mail.get('to_bbs', '')).split('.')[0], sender=mail.get('from_call', ''),
                     sender_bbs=mail.get('from_bbs', ''), message_type='P', bid_mid=bid)
        if self._get_fwd_bbs_pn(msg=probe, trace=[]):
            return False                        # a way exists now: the next forward run takes it, no return
        own = str(self._pms_cfg.get('user', ''))
        # KANN 2: the foreign target box in the reason only short and printable
        target = ''.join(c for c in str(mail.get('to_bbs', '')) if c.isprintable())[:40]
        reason = spn('bbs_spn_hk_return_noroute', target, cfg['hk_noroute_return_days'])
        back = hk.return_mail(dict(mail, typ=mail.get('typ'), bid=bid), own, reason,
                              time.strftime('%d.%m.%y %H:%M', time.gmtime()), cfg['hk_return_lines'])
        if back is None:
            return False
        if not returns.reserve(bid):
            BBS_LOG.warning(self._logTag + "BBS housekeeping: the return memory cannot be written - no returns "
                                           "this night")
            return None
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(message_type='P', sender=own, sender_bbs=str(self._own_bbs_address),
                            receiver=back['to_call'], recipient_bbs=back['to_bbs'], subject=back['subject'],
                            msg=back['msg'].encode('UTF-8', 'ignore'), flag='S+'))
        mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
        if not mid:
            return False                        # the BID stays used: rather no return than two
        self.add_local_msg_to_fwd_by_id(mid=mid)
        BBS_LOG.info(self._logTag + f"BBS housekeeping: {bid} returned to {back['to_call']}@{back['to_bbs']} (no way)")
        return True

    def housekeeping_restore(self, msgids, by_call: str = '') -> list:
        """ A7: expired mails ('X') back to their flag before (DB pms_in_hk) -> the MSGIDs restored """
        restore = getattr(self._db, 'bbs_hk_restore', None)
        ids = [m for m in dict.fromkeys(msgids or ()) if isinstance(m, int) and not isinstance(m, bool)]
        if not ids or not callable(restore):
            return []
        done = list(restore(ids) or [])
        if done:
            BBS_LOG.info(self._logTag + f"BBS housekeeping: {len(done)} expired mail(s) restored by {by_call or '?'}")
        return done

    def housekeeping_night(self, now=None, should_stop=None, pace=None) -> dict:
        """ A7 (doc/protokolle/bbs_housekeeping.md 1): the step of DEV-Core's night job - expire, archive and delete
            in portions (bbs/bbs_hk_step.py); waits for a running forward session. -> the report """
        from bbs import bbs_hk_step
        from cfg.constant import CFG_data_path
        report = bbs_hk_step.night(self._db, self._pms_cfg.get('bbs_hk_cfg', {}), CFG_data_path,
                                   str(self._pms_cfg.get('user', '')), now, should_stop, pace,
                                   fwd_busy=lambda: bool(self._fwd_connections), notify=self.send_sysop_msg,
                                   hold=self.get_hold(), noroute=self._hk_returner())
        if not report.get('off'):
            BBS_LOG.info(self._logTag + bbs_hk_step.result_line(report))
        return report

    def housekeeping_status(self) -> dict:
        """ A7 facade bbs.hk_status: the settings in force, the last run and its numbers (no DB access) """
        from bbs import bbs_hk_step, bbs_housekeeping as hk
        from cfg.constant import CFG_data_path
        cfg = hk.merged(self._pms_cfg.get('bbs_hk_cfg', {}))
        folder = bbs_hk_step.bbs_dir(CFG_data_path)
        state = bbs_hk_step.load_state(folder) if folder else {}
        keys = ('hk_on', 'hk_dry_run', 'hk_pn_read_days', 'hk_pn_unread_days', 'hk_pn_fwd_days', 'hk_bl_days',
                'hk_trash_days', 'hk_archive', 'hk_archive_keep', 'hk_hold_hours', 'hk_noroute_return_days')
        return dict(cfg={k: cfg[k] for k in keys}, rules=len(cfg['hk_rules']), last_run=state.get('last_run', ''),
                    last_result=state.get('last_result') or {}, confirmed=state.get('confirmed_ts') or 0)

    def housekeeping_confirm(self) -> bool:
        """ A7 facade bbs.hk_confirm: ends the dry run once (the next runs delete for real). False: already over
            or the save was refused """
        from bbs import bbs_hk_step, bbs_housekeeping as hk
        from cfg.constant import CFG_data_path
        cfg = POPT_CFG.get_BBS_cfg()
        hk_cfg = dict(cfg.get('bbs_hk_cfg') or {})
        if not hk.merged(hk_cfg)['hk_dry_run']:
            return False
        hk_cfg['hk_dry_run'] = False
        cfg['bbs_hk_cfg'] = hk_cfg
        ok, _errors, _pending = self.apply_cfg(cfg)
        if ok:
            folder = bbs_hk_step.bbs_dir(CFG_data_path)
            state = bbs_hk_step.load_state(folder) if folder else {}
            state['confirmed_ts'] = time.time()
            bbs_hk_step.save_state(folder, state)
            BBS_LOG.info(self._logTag + 'BBS housekeeping: dry run ended by the sysop')
        return bool(ok)

    _UNSET_LOG = Throttle(interval=3600)     # BBS-288: 'not set up' once an hour, not at every note

    def send_sysop_msg(self, topic: str , msg: str):
        log_tag = self._logTag + 'Send SYSOP MSG> '
        # KOORDINATION>BBS-288: a half set up BBS (setup broken off) has no box call or no sysop - the note can not
        # be stored (bbs_insert_msg_fm_fwd needs both) and the store logged an ERROR for each one; one clear line
        if not str(self._pms_cfg.get('user', '') or '').strip() or not str(self._pms_cfg.get('sysop', '') or '').strip():
            log_throttled(BBS_LOG, logging.WARNING, 'sysop_msg_unset',
                          log_tag + 'BBS not set up (box call or sysop missing): sysop note not stored',
                          throttle=self._UNSET_LOG)
            return
        top     = f"*** {topic} ***"
        msg     = wrap_lines(msg).encode('UTF-8', 'ignore')     # lines of 79 at most (GUI-2>KOORDINATION-186)
        msg     = msg.replace(LF, CR)
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(
            message_type    = 'P',
            sender          = str(self._pms_cfg.get('user', '')),
            sender_bbs      = str(self._own_bbs_address),
            receiver        = str(self._pms_cfg.get('sysop', '')),
            recipient_bbs   = '',
            subject         = top,
            msg             = msg,
            flag            = 'S+'  # TODO

        ))
        mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
        msg = out_msg['msg']                # the copy carries the same footer (replaced there, never twice)
        self.add_local_msg_to_fwd_by_id(mid=mid)
        BBS_LOG.info(log_tag + f"Topic: {topic}")
        BBS_LOG.info(log_tag + f"MID: {mid}")
        BBS_LOG.info(log_tag + f"Msg: {msg}")
        self._sysop_copy(top, msg)
        self._port_handler.api.set_pmsMailAlarm()

    # S7 (SECURITY>KOORDINATION-405, R68): notes a forward partner causes, gated per partner and cause
    _GATE_CAUSES = {'no_route': 'bbs_spn_gate_c_no_route', 'rx_error': 'bbs_spn_gate_c_rx_error',
                    'rx_big': 'bbs_spn_gate_c_rx_big'}

    def _sysop_gate(self):
        gate = self.__dict__.get('_sysop_gate_obj')
        if gate is None:
            from bbs.bbs_sysop_gate import SysopGate
            gate = self._sysop_gate_obj = SysopGate()
        return gate

    def gated_sysop_msg(self, partner: str, cause: str, topic: str, msg: str) -> bool:
        """ send_sysop_msg at most once per WINDOW_S for (partner, cause); the cases between are counted and
            told later (_sysop_gate_flush) or with the next PN. True if the PN went out now. """
        send, before = self._sysop_gate().offer(partner, cause)
        if not send:
            BBS_LOG.info(self._logTag + f"sysop PN '{cause}' of {safe_text(partner, 12)} only counted (gate)")
            return False
        if before:
            msg = str(msg) + spn('bbs_spn_gate_more', before)
        self.send_sysop_msg(topic, msg)
        return True

    def _sysop_gate_flush(self):
        """ 60 s task: one summary PN per (partner, cause) whose hour is over and that has counted cases """
        gate = self.__dict__.get('_sysop_gate_obj')
        if gate is None:
            return
        for partner, cause, count, since in gate.due():
            when = time.strftime('%H:%M', time.localtime(since)) if since else '?'
            what = spn(self._GATE_CAUSES[cause]) if cause in self._GATE_CAUSES else safe_text(cause, 20)
            self.send_sysop_msg(spn('bbs_spn_t_gate_sum', partner), spn('bbs_spn_gate_sum', count, partner, what, when))

    @staticmethod
    def _rx_partner(path_col, fallback: str = '') -> str:
        """ the BBS that handed this mail to us: the newest R: line of the stored path, else fallback """
        try:
            for line in net_data.path_lines_from_column(path_col):
                hop = net_data.parse_r_line(line)
                if hop:
                    return hop[0]
        except Exception:           # noqa: BLE001  a broken path only loses the partner name of the note
            pass
        return str(fallback or '?').split('.')[0].upper() or '?'

    # PRIO 54 (KOORDINATION R52): the same PN also to a sysop elsewhere ('sysop_msg_to' = CALL@BBS, '' = off)
    SYSOP_COPY_PER_H = 30           # copies per hour at most: a storm of notes must not flood the forward

    def _sysop_copy(self, top: str, msg: bytes):
        """ A normal PN with forward, the way of the CC copy (add_cli_msg_to_fwd_by_id). Never a loop:
            * no copy to the own box (the local sysop has it already);
            * no copy of a note that names a copy sent before (BID) - e.g. its forward failed;
            * no copy while one is being queued (a NO ROUTE note about it stays local);
            * no copy when the CC table sends the sysop's PN to the same address already;
            * at most SYSOP_COPY_PER_H per hour. Returns the BID or None. """
        addr = str(self._pms_cfg.get('sysop_msg_to', '') or '').strip().upper()
        if not addr or getattr(self, '_sysop_copy_busy', False):
            return None
        log_tag = self._logTag + 'Sysop copy> '
        call, _sep, bbs = addr.partition('@')
        bbs_call = bbs.split('.')[0]
        if not call or not bbs_call or bbs_call == str(self._pms_cfg.get('user', '')).upper().split('-')[0]:
            BBS_LOG.debug(log_tag + f"{addr}: not a sysop elsewhere, no copy")
            return None
        state = self.__dict__.setdefault('_sysop_copy_state', dict(bids=[], times=[], warned=False))
        text = msg.decode('latin-1', 'ignore') if isinstance(msg, bytes) else str(msg)
        if any(bid and (bid in text or bid in top) for bid in state['bids']):
            BBS_LOG.info(log_tag + f"note about a copy sent before, not again to {addr}")
            return None
        if self._cc_covers(str(self._pms_cfg.get('sysop', '')).upper(), call, addr):
            BBS_LOG.debug(log_tag + f"the CC table sends it to {addr} already")
            return None
        now = time.time()
        state['times'] = [t for t in state['times'] if now - t < 3600]
        if len(state['times']) >= self.SYSOP_COPY_PER_H:
            if not state['warned']:
                state['warned'] = True
                BBS_LOG.warning(log_tag + f"more than {self.SYSOP_COPY_PER_H} notes in one hour, "
                                          f"no further copies to {addr} this hour")
            return None
        state['warned'] = False
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(message_type='P', sender=str(self._pms_cfg.get('user', '')),
                            sender_bbs=str(self._own_bbs_address), receiver=call, recipient_bbs=bbs,
                            recipient_bbs_call=bbs_call, subject=top, msg=msg, flag='$'))
        self._sysop_copy_busy = True
        try:
            mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
            res = self.add_cli_msg_to_fwd_by_id(mid, cc_check=False) if mid else None
        finally:
            self._sysop_copy_busy = False
        if not res:
            BBS_LOG.warning(log_tag + f"copy to {addr} not queued (MID {mid or '-'})")
            return None
        bid = str(res[0])
        state['times'].append(now)
        state['bids'] = (state['bids'] + [bid])[-200:]
        BBS_LOG.info(log_tag + f"{top} also to {addr} (BID {bid})")
        return bid

    def _cc_covers(self, sysop: str, call: str, addr: str) -> bool:
        """ the CC table already copies PN to the sysop to this address (or to this call's home BBS) """
        for key, targets in (self._pms_cfg.get('cc_tab', {}) or {}).items():
            if str(key).upper() not in (sysop, 'SYSOP'):
                continue
            for target in targets or []:
                target = str(target).strip().upper()
                if target == addr or target == call:
                    return True
        return False

    #############################################
    # 58e FWDNEG (doc/protokolle/bbs_fwdneg.md): negotiation between two PoPT BBS. Off by default
    # ('fwdneg_accept'). The result is a draft for the partner dialog; nothing is stored without the sysop's click.
    FWDNEG_DRAFTS_MAX = 20

    def _fwdneg_shared(self) -> dict:
        shared = getattr(self, '_fwdneg_state', None)
        if shared is None:
            # PRIO 127 a F4: drafts and results over a restart (bbs_fwdneg_store); only a BBS built by __init__
            # reads and writes the file (tests building one without it never touch the data folder)
            from bbs.bbs_fwdneg_store import FwdNegStore
            from cfg.constant import CFG_bbs_data_path
            store = FwdNegStore(CFG_bbs_data_path, persist=bool(self.__dict__.get('_fwdneg_persist')))
            shared = self._fwdneg_state = dict(rate=fwdneg.RateGuard(), codes=fwdneg.OneTimeCodes(), busy=set(),
                                               store=store, lock=threading.Lock())
        return shared

    def _fwdneg_flush(self):
        """ the BBS stop: a draft or result not written yet goes to the file now """
        shared = getattr(self, '_fwdneg_state', None)
        if shared is not None:
            shared['store'].flush()

    def fwdneg_caps(self, peer: str = '') -> dict:
        """ what this box offers / can do (side A offer, side B decision); bin: PoPT knows FBB B only.
            peer (side A): PATH = how the peer reaches us (spec bbs_fwdneg.md 2.4, 10.2) """
        bin_caps = ['B'] if self._pms_cfg.get('bin_mode', True) else []
        return fwdneg.new_offer(str(self._own_bbs_address).upper(), self._fwdneg_path(peer), bin_caps, True, True,
                                loc=self._own_locator(), netx=self.NETX_READS)

    def _fwdneg_path(self, peer: str) -> list:
        """ KOORDINATION>BBS-249: PATH of the offer - the digis of the partner config for `peer` (via_calls, how we
            reach it), reversed: how the peer reaches us. Calls only (an entry that is no call, e.g. an address, is
            left out), at most 8 (AX.25). No partner config or no digis: [] (no PATH line, spec 2.4). """
        peer = str(peer or '').upper().split('-')[0]
        if not peer:
            return []
        for key, val in (self._fwd_cfg or {}).items():
            if str(key or '').upper().split('-')[0] == peer and isinstance(val, dict):
                via = val.get('via_calls') or []
                if not isinstance(via, (list, tuple)):
                    return []
                calls = [str(c).strip().upper() for c in via if isinstance(c, str)]
                return [c for c in reversed(calls) if fwdneg.call_ok(c)][:8]
        return []

    # T4 (bbs_netx.md 3.11.4): NEG NETX - information only, the kinds this box reads. Only kinds with a reader
    # here (KOORDINATION>BBS-244, audit A6): status (R79), routes and links (R82), udb (R83 A6).
    NETX_READS = ('status', 'routes', 'links', 'udb')

    @staticmethod
    def _own_locator() -> str:
        """ NEG LOC: the 6-character locator of the station (as the status report), '' when unset or longer """
        from bbs.bbs_fwdneg import loc_of
        try:
            return loc_of(str(POPT_CFG.get_guiCFG_locator() or '')[:6])
        except Exception:       # noqa: BLE001 - no station config: no LOC line
            return ''

    def fwdneg_sf_password(self, call: str) -> str:
        """ S&F password of a call the UserDB knows as BBS (spec 6.1 a); '' else. Never logged. """
        try:
            ent = self.get_userDB().get_entry(str(call or '').upper().split('-')[0], add_new=False)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('bbs_fwdneg_pw', type(ex).__name__),
                          self._logTag + f'FWDNEG: UserDB not readable ({type(ex).__name__}), access fails')
            return ''
        # A17 (Lücken-Audit R42): a 'SYS-BBS' entry has the S&F password too (the partner tab shows it as there)
        if not ent or str(getattr(ent, 'TYP', '') or '').upper() not in ('BBS', 'SYS-BBS'):
            return ''
        return str(getattr(ent, 'bbs_pw', '') or '')

    def fwdneg_env(self, via_digi: bool = False) -> dict:
        """ environment of side B (cliBOX) for bbs_fwdneg.NegB """
        shared = self._fwdneg_shared()
        block = self._pms_cfg.get('fwdneg_block', []) or []
        return dict(enabled=bool(self._pms_cfg.get('fwdneg_accept', False)), via_digi=bool(via_digi),
                    blocked={str(c).upper().split('-')[0] for c in block},
                    sf_password=self.fwdneg_sf_password, codes=shared['codes'], rate=shared['rate'],
                    busy=shared['busy'], caps=self.fwdneg_caps(),
                    send_path=bool(self._pms_cfg.get('fwdneg_send_path', True)))

    def fwdneg_issue_code(self, call: str) -> str:
        """ one-time code for the sysop of the other box (spec 6.1 b): sysop only (GUI / sysop CLI) """
        call = str(call or '').upper().split('-')[0]
        if not call:
            return ''
        BBS_LOG.info(self._logTag + f'FWDNEG: one-time code released for {call}')
        return self._fwdneg_shared()['codes'].issue(call)

    def fwdneg_draft(self, draft: dict) -> bool:
        """ a finished negotiation: keep the draft for the partner dialog and tell the sysop by PN. Never stored
            as a partner here. """
        if not isinstance(draft, dict) or not draft.get('call'):
            return False
        self._fwdneg_shared()['store'].add_draft(draft)        # F4: kept over a restart, never a secret
        BBS_LOG.info(self._logTag + f"FWDNEG: draft for {draft['call']} ready (side {draft.get('side', '?')})")
        yes_no = {True: spn('bbs_spn_yes'), False: spn('bbs_spn_no')}
        text = spn('bbs_spn_fwdneg', draft['call'], draft.get('haddr') or '-', yes_no[bool(draft.get('pn'))],
                   yes_no[bool(draft.get('bl'))], ','.join(draft.get('bin') or ()) or '-',
                   draft.get('window') or spn('bbs_spn_always'))
        try:
            self.send_sysop_msg(spn('bbs_spn_t_fwdneg'), text)
        except Exception as ex:
            BBS_LOG.error(self._logTag + f'FWDNEG: sysop PN failed: {ex!r}')
        return True

    def fwdneg_start(self, call: str, secret_kind: str = 'AUTH', code: str = '', port_id: int = -1) -> tuple:
        """ Side A, button 'Partner aushandeln' (sysop only, GUI): connect to `call` with the BBS call, without
            digipeaters (B refuses them), and negotiate after B's PoPT SID. secret_kind 'AUTH': our S&F password
            for `call` from the UserDB (BBS entry); 'CODE': the one-time code sysop B gave us. -> (ok, message) """
        call = str(call or '').upper().split('-')[0]
        own = str(self._pms_cfg.get('user', '') or '').upper()
        if not call or not own or call == own.split('-')[0]:
            return False, 'no call'
        kind = 'CODE' if str(secret_kind).upper() == 'CODE' else 'AUTH'
        secret = str(code or '').strip().upper() if kind == 'CODE' else self.fwdneg_sf_password(call)
        if not secret:
            return False, 'no code' if kind == 'CODE' else 'no S&F password for this BBS'
        target, why = self._fwdneg_target(call, port_id)
        if target is None:
            BBS_LOG.warning(self._logTag + f'FWDNEG: no connection to {call}: {why}')
            return False, why
        shared = self._fwdneg_shared()
        with shared['lock']:
            running = shared.setdefault('a_running', set())
            if call in running:
                return False, 'busy'
            running.add(call)
        try:
            conn, msg = self._port_handler.connection_manager.new_outgoing_connection(
                dest_call=target['dest'], own_call=own, via_calls=[], port_id=target['port'],
                axip_add=target['axip'], exclusive=True,
                is_service=True)        # a service channel like every forward: no connect sound (CORE-54)
        except Exception as ex:
            conn, msg = False, f'{type(ex).__name__}'
        if not conn:
            self._fwdneg_a_release(call)
            BBS_LOG.warning(self._logTag + f'FWDNEG: no connection to {call}: {msg}')
            self._fwdneg_result(call, 'A', fwdneg.RESULT_NO_CONN)
            return False, str(msg or 'no connection')
        offer = self.fwdneg_caps(call)
        neg = fwdneg.NegA(call, offer, (kind, secret), send_path=bool(self._pms_cfg.get('fwdneg_send_path', True)))
        self.fwdneg_begin(neg, 'A')
        conn.bbs_connection = FwdNegLink(self, conn, neg, log=lambda text: BBS_LOG.info(self._logTag + text))
        BBS_LOG.info(self._logTag + f'FWDNEG: connecting {call} (access by {kind.lower()})')
        return True, 'connecting'

    def _fwdneg_target(self, call: str, port_id) -> tuple:
        """ FWDNEG side A (Security MUSS): port and destination only from the partner config or a port the sysop
            chose explicitly. Never the MH lookup (port -1), never AXIP without a fixed address from the partner
            config (an MH/UserDB address could be planted). -> ({'port', 'dest', 'axip'} | None, reason) """
        cfg = {}
        for key, val in (self._fwd_cfg or {}).items():
            if str(key or '').upper().split('-')[0] == call and isinstance(val, dict):
                cfg = val
                break
        port = _int_or(port_id, -1)
        if port < 0:
            port = _int_or(cfg.get('port_id', -1), -1)
        if port < 0:
            return None, 'no port'
        port_cfg = POPT_CFG.get_port_CFG_fm_id(port)
        if not port_cfg:
            return None, 'no port'
        axip = ('', 0)
        if str(port_cfg.get('parm_PortTyp', '') or '').upper() == 'AXIP':
            axip = _fixed_axip(cfg.get('axip_add'))
            if not axip:
                return None, 'no AXIP address'
        dest = str(cfg.get('dest_call', '') or '').upper()
        if dest.split('-')[0] != call:
            dest = call
        return {'port': port, 'dest': dest, 'axip': axip}, ''

    def _fwdneg_a_release(self, call: str):
        shared = self._fwdneg_shared()
        with shared['lock']:
            shared.setdefault('a_running', set()).discard(str(call or '').upper())

    # PRIO 127 a F2/F3 (bbs_netx.md 3.1): the running negotiations and their results
    FWDNEG_AUTH_PN_DAY = 1      # F3 (SECURITY SOLL 6): PNs about a wrong secret per peer call and UTC day
    FWDNEG_AUTH_PN_ALL = 3      # SECURITY>BBS-91: ... and over all peers a day; more only counted (window)
    FWDNEG_TRANSCRIPTS = 10     # F6: transcripts of the last runs, memory only (masked, bbs_fwdneg.masked)
    FWDNEG_AUTH_KEPT = 200      # SECURITY>BBS-90 / RECHTE>BBS-5: calls counted for wrong accesses, in memory
    FWDNEG_AUTH_SHOWN = 50      # ... and in the status answer (the most tries first)

    def fwdneg_begin(self, neg, side: str):
        """ a negotiation runs (A: fwdneg_start, B: cliBOX); for bbs.fwdneg_status. A peer that is no valid
            call is not shown (SECURITY>BBS-90 2) """
        call = fwdneg.checked_call(getattr(neg, 'peer', ''))
        if not call:
            return
        shared = self._fwdneg_shared()
        with shared['lock']:
            shared.setdefault('running', {})[(call, side)] = neg
        neg.on_log = lambda text, c=call, s=side: self._fwdneg_step(c, s, text)

    FWDNEG_STEPS = 200          # P120 (bbs.fwdneg_log): step lines of the running and last runs, memory only

    def _fwdneg_step(self, call: str, side: str, text):
        """ one step line (log_lines of bbs_fwdneg: never the answer or a code) into the ring of bbs.fwdneg_log """
        shared = self._fwdneg_shared()
        with shared['lock']:
            seq = shared['step_seq'] = shared.get('step_seq', 0) + 1
            ring = shared.setdefault('steps', [])
            ring.append({'seq': seq, 'ts': time.time(), 'call': call, 'side': side,
                         'text': ''.join(ch if ' ' <= ch <= '~' else '?' for ch in str(text))[:200]})
            del ring[:-self.FWDNEG_STEPS]

    HOLD_LOG_PAGE = 100
    HOLD_LOG_MAX = 1000         # the DB gives at most HOLD_LIST_MAX rows: pages past it stay empty

    def get_hold_log(self, offset: int = 0, limit: int = HOLD_LOG_PAGE) -> dict:
        """ P120: a page of pms_hold_log, newest first - {rows [{ts, bid, msgid, action, reason, reason_key,
            reason_arg, reason_text, by_call, via}], offset, next (offset or None)} """
        from bbs import bbs_hold
        offset = max(0, min(int(offset), self.HOLD_LOG_MAX))
        limit = max(1, min(int(limit), self.HOLD_LOG_PAGE))
        db = self.get_db()
        rows = list(db.bbs_hold_log_list(min(offset + limit + 1, self.HOLD_LOG_MAX)) or ()) if db else []
        out = []
        for ts, bid, msgid, action, reason, by_call, via in rows[offset:offset + limit]:
            key, arg = bbs_hold.reason_parts(reason)
            words = bbs_hold.reason_words(reason)
            if str(action or '') == bbs_hold.ACT_UNQUEUE:
                key, arg, words = '', str(reason or ''), str(reason or '')     # BBS-295 b: '<partner>:<flag>'
            out.append({'ts': float(ts or 0), 'bid': str(bid or ''), 'msgid': msgid, 'action': str(action or ''),
                        'reason': str(reason or ''), 'reason_key': key, 'reason_arg': arg,
                        'reason_text': words, 'by_call': str(by_call or ''),
                        'via': str(via or '')})
        more = len(rows) > offset + limit
        return {'rows': out, 'offset': offset, 'next': offset + limit if more else None}

    def get_fwdneg_log(self, since_seq: int = 0) -> dict:
        """ P120: {steps [{seq, ts, call, side, text}] oldest first after since_seq, last_seq} """
        shared = self._fwdneg_shared()
        with shared['lock']:
            steps = [dict(s) for s in shared.get('steps', []) if s['seq'] > since_seq]
            last = shared.get('step_seq', 0)
        return {'steps': steps, 'last_seq': last}

    def fwdneg_end(self, neg, side: str, lost: bool = False) -> str:
        """ a negotiation ended (or its link went): the result kept (file, status), one BBS log line and one
            monitor line; side B with 'NO auth': one PN to the sysop a day per peer call, more only counted.
            Never raises (the link and the BOX call it while closing) -> the result """
        try:
            return self._fwdneg_end(neg, side, lost)
        except Exception as ex:     # noqa: BLE001 - the result is a view, the connection ends anyway
            log_throttled(BBS_LOG, logging.ERROR, ('fwdneg_end', type(ex).__name__),
                          self._logTag + f'FWDNEG: result not kept ({type(ex).__name__})')
            return ''

    def _fwdneg_end(self, neg, side: str, lost: bool) -> str:
        shared = self._fwdneg_shared()
        call = fwdneg.checked_call(getattr(neg, 'peer', ''))
        with shared['lock']:
            running = shared.setdefault('running', {})
            if not call or running.get((call, side)) is not neg:
                return ''                       # ended before (done, then the link went): one result per run
            running.pop((call, side), None)
        result = fwdneg.result_of(neg, lost)
        lines = getattr(neg, 'transcript_lines', None)
        if result and callable(lines):
            entry = dict(call=call, side=side, result=result, time=time.time(), lines=list(lines()))
            with shared['lock']:
                kept = shared.setdefault('transcripts', [])
                kept.append(entry)
                del kept[:-self.FWDNEG_TRANSCRIPTS]
        return self._fwdneg_result(call, side, result)

    def _fwdneg_result(self, call: str, side: str, result: str) -> str:
        call = fwdneg.checked_call(call)
        if not result or not call:
            return ''
        self._fwdneg_shared()['store'].add_result(call, side, result)
        BBS_LOG.info(self._logTag + f'FWDNEG {call} (side {side}): {result}')
        self._fwdneg_monitor(call, side, result)
        if side == 'B' and result == f'NO {fwdneg.R_AUTH}':
            self._fwdneg_auth_pn(call)
        return result

    def _fwdneg_monitor(self, call: str, side: str, result: str):
        api = getattr(self.__dict__.get('_port_handler'), 'api', None)
        say = getattr(api, 'sysmsg_to_gui', None)
        if not callable(say):
            return
        try:
            say(get_strTab('bbs_fwdneg_mon', POPT_CFG.get_guiCFG_language()).format(call, side, result))
        except Exception as ex:     # noqa: BLE001 - the monitor line is a hint only
            log_throttled(BBS_LOG, logging.WARNING, ('fwdneg_monitor', type(ex).__name__),
                          self._logTag + f'FWDNEG: monitor line not shown ({type(ex).__name__})')

    def _fwdneg_auth_pn(self, call: str):
        """ F3: someone tried a wrong secret for call - one PN a day per call and at most FWDNEG_AUTH_PN_ALL a day
            over all calls (SECURITY>BBS-91: changing calls make no flood of PNs), further tries only counted """
        shared = self._fwdneg_shared()
        day = int(time.time() // 86400)
        with shared['lock']:
            seen = shared.setdefault('auth_pn', {})
            n = seen[call][1] + 1 if call in seen and seen[call][0] == day else 1
            seen[call] = (day, n)
            if len(seen) > self.FWDNEG_AUTH_KEPT:      # bounded: the oldest days, then the fewest tries go
                others = sorted((c for c in seen if c != call), key=lambda c: seen[c])
                for old in others[:len(seen) - self.FWDNEG_AUTH_KEPT]:
                    seen.pop(old, None)
            if n > self.FWDNEG_AUTH_PN_DAY:
                return
            sent_day, sent = shared.get('auth_pn_all', (day, 0))
            sent = sent if sent_day == day else 0
            if sent >= self.FWDNEG_AUTH_PN_ALL:
                held_day, held = shared.get('auth_pn_held', (day, 0))
                shared['auth_pn_held'] = (day, (held if held_day == day else 0) + 1)
                return
            shared['auth_pn_all'] = (day, sent + 1)
        try:
            self.send_sysop_msg(spn('bbs_spn_t_fwdneg_auth', call), spn('bbs_spn_fwdneg_auth', call))
        except Exception as ex:     # noqa: BLE001
            BBS_LOG.error(self._logTag + f'FWDNEG: sysop PN failed ({type(ex).__name__})')

    def get_fwdneg_status(self, now: float = None) -> dict:
        """ F2: {running [{call, side, state, seconds}], results [{call, side, result, time}] (the last per call
            and side, newest first), auth_tries {call: tries today}, transcripts [{call, side, result, time,
            lines}] (F6: the last 10 runs, newest first, masked), auth_pn_held: PNs about a wrong access not sent
            today (more than FWDNEG_AUTH_PN_ALL) } """
        now = time.time() if now is None else now
        shared = self._fwdneg_shared()
        with shared['lock']:
            running = [dict(call=call, side=side, state=str(neg.state),
                            seconds=max(0, int(now - float(getattr(neg, 'state_since', now) or now))))
                       for (call, side), neg in sorted(shared.get('running', {}).items())]
            today = int(now // 86400)
            today_tries = sorted(((n, c) for c, (d, n) in shared.get('auth_pn', {}).items() if d == today),
                                 reverse=True)[:self.FWDNEG_AUTH_SHOWN]
            tries = {c: n for n, c in today_tries}
            transcripts = [dict(t, lines=list(t['lines'])) for t in reversed(shared.get('transcripts', []))]
            held_day, held = shared.get('auth_pn_held', (today, 0))
        last = {}
        for res in shared['store'].results():
            last[(res['call'], res['side'])] = res
        results = sorted(last.values(), key=lambda r: r['time'], reverse=True)
        return dict(running=running, results=results, auth_tries=tries, transcripts=transcripts,
                    auth_pn_held=held if held_day == today else 0)

    def get_fwdneg_drafts(self) -> list:
        """ the drafts not expired (14 days), oldest first """
        return self._fwdneg_shared()['store'].drafts()

    def drop_fwdneg_draft(self, call: str) -> bool:
        """ after the sysop stored or rejected it """
        return self._fwdneg_shared()['store'].drop_draft(call)

    #############################################
    # Forward refused on the way (KOORDINATION>BBS-42)
    def note_refused_fwd(self, call: str, fwd_cfg: dict, reason: str):
        """ One sysop PN per partner and reason while running: which setting refuses the forward. """
        base = str(call).upper().split('-')[0]
        key = (base, reason)
        with _REFUSED_LOCK:     # port threads of several links (review R23d NIT)
            noted = getattr(self, '_refused_fwd_noted', None)
            if noted is None:
                noted = self._refused_fwd_noted = set()
            if key in noted:
                return False
            noted.add(key)
        dest = str((fwd_cfg or {}).get('dest_call', '') or base)
        if reason == 'way L4 not allowed':
            fix = spn('bbs_spn_fix_l4', base, label('bbs_fwd_in_l4'))
        elif reason.startswith('call '):
            fix = spn('bbs_spn_fix_call', base, dest, call)
        elif reason.startswith('port ') or reason.startswith('AXIP'):
            fix = spn('bbs_spn_fix_port', base, reason)
        elif reason.startswith('SID '):
            # TESTBBS-112 O3: entry and way are right, the partner's side sent text before its SID
            fix = spn('bbs_spn_fix_sid', base, reason)
        else:
            fix = spn('bbs_spn_fix_other', base, reason)
        msg = spn('bbs_spn_refused', call, reason, fix)
        BBS_LOG.warning(self._logTag + f'Forward of {call} refused ({reason})')
        self.send_sysop_msg(topic=spn('bbs_spn_t_fwd_refused', base), msg=msg)
        return True

    #############################################
    # MAIL beacon (PRIO 9, user decisions F1-F9): FBB BEACONx.SYS format per port, off by default
    def _mail_beacon_cfg(self) -> dict:
        """ port_id -> port config of the ports whose MAIL beacon is switched on """
        ports = (self._pms_cfg or {}).get('mail_beacon', {}) or {}
        out = {}
        for port_id, pcfg in ports.items():
            if isinstance(pcfg, dict) and pcfg.get('enabled', False):
                try:
                    out[int(port_id)] = pcfg
                except (TypeError, ValueError):
                    continue
        return out

    def _mail_beacon_task(self, now=None):
        try:
            active = self._mail_beacon_cfg()
        except Exception as ex:
            logger.error(self._logTag + f'MAIL beacon cfg: {ex!r}')
            return
        timer = getattr(self, '_mb_timer', None)
        if timer is None:
            timer = self._mb_timer = mail_beacon.SendTimer()
        timer.forget(list(active))
        now = time.time() if now is None else now
        for port_id, pcfg in active.items():
            interval = mail_beacon.parse_beacon_file(pcfg.get('text') or mail_beacon.DEFAULT_TEMPLATE)['interval']
            if not interval:
                continue                    # '%0' in the beacon text: off like FBB (E6)
            if not timer.due(port_id, interval, now):
                continue
            if self.is_port_quiet(port_id):
                # DX mode (E3, SKIZZE_DXMODUS): skipped in its rhythm; the timer runs on, nothing is caught up
                self._mb_note(port_id, now, 'skipped', 'DX mode')
                continue
            try:
                sent = self.send_mail_beacon(port_id, pcfg)
            except Exception as ex:
                logger.error(self._logTag + f'MAIL beacon port {port_id}: {ex!r}', exc_info=True)
                self._mb_note(port_id, now, 'error', 'see log')
                continue
            if sent:
                self._mb_note(port_id, now, 'ok', '')
            else:
                self._mb_note(port_id, now, 'skipped',
                              'no new mail' if not pcfg.get('send_if_empty', False) else 'nothing sent')

    def _mb_note(self, port_id, ts, result, reason):
        """ last result of the MAIL beacon of a port, for plan_status (main_cron only writes) """
        last = getattr(self, '_mb_last', None)
        if last is None:
            last = self._mb_last = {}
        last[port_id] = dict(ts=float(ts), result=result, reason=reason)

    def plan_status(self) -> list:
        """ PRIO 69 S3 (SCHEDULER>BBS-5, schedule/plan_observe.py): the MAIL beacon of each switched on port for
            the planner view, display only; the timing stays here. Cheap, no DB, never blocks or raises
            (core thread, every 5 s). Beacon off (default) -> []. """
        try:
            active = self._mail_beacon_cfg()
        except Exception:       # display only, called every 5 s: a broken cfg shows nothing, the task logs it
            return []
        timer = getattr(self, '_mb_timer', None)
        last = dict(getattr(self, '_mb_last', None) or {})
        out = []
        for port_id, pcfg in sorted(active.items()):
            try:
                interval = mail_beacon.parse_beacon_file(pcfg.get('text') or mail_beacon.DEFAULT_TEMPLATE)['interval']
            except Exception:   # display only: the task itself logs a broken beacon text
                interval = mail_beacon.DEFAULT_INTERVAL_MIN
            off = interval == 0                 # '%0' (E6)
            interval = max(mail_beacon.MIN_INTERVAL_MIN, int(interval or mail_beacon.DEFAULT_INTERVAL_MIN))
            note = last.get(port_id)
            out.append(dict(eid=f'mailbeacon:{port_id}', title=f'MAIL-Bake Port {port_id}',
                            next_due=None if off or timer is None else timer.next_due(port_id),
                            rule_text='aus (%0)' if off else f'alle {interval} min', note='', enabled=not off,
                            port_ids=(port_id,),
                            last=[dict(note)] if note else []))
        return out

    def _mail_beacon_calls(self) -> list:
        rows = self._db.bbs_get_pn_msg_Tab_for_GUI() or []
        # M7: the rx time query matches to_call exactly, so ask for the stored calls (with SSID) as well
        unread = [str(r[4] or '').upper().strip() for r in rows if len(r) > 9 and int(r[8] or 0) == 1]
        cand = sorted({c for c in unread if c} | {mail_beacon.base_call(c) for c in unread if c})
        rx_by_bid = {}
        if cand:
            for row in self._db.bbs_get_pn_msg_Tab_for_PMS(pms_user=cand) or []:
                try:
                    bid, rx = row[0], row[6]            # BID -> rx_time (the query returns bytes)
                except (IndexError, TypeError):
                    continue
                bid = bid.decode('utf-8', 'replace') if isinstance(bid, bytes) else str(bid)
                rx_by_bid[bid] = rx.decode('utf-8', 'replace') if isinstance(rx, bytes) else rx
        return mail_beacon.beacon_calls_from_rows(
            rows, rx_by_bid, self._pms_cfg.get('user', ''),
            max_age_days=self._pms_cfg.get('mail_beacon_days', mail_beacon.DEFAULT_MAX_AGE_DAYS))

    def _mail_beacon_values(self) -> dict:
        user = str(self._pms_cfg.get('user', '') or '')
        regio = str(self._pms_cfg.get('regio', '') or '')
        try:
            rows = list(self._db.bbs_get_pn_msg_Tab_for_GUI() or []) + list(self._db.bbs_get_bl_msg_Tab_for_GUI() or [])
        except Exception as ex:
            # N2: the beacon goes out with N=0 rather than not at all, but say why
            log_throttled(BBS_LOG, logging.WARNING, 'mb_values', self._logTag + f'MAIL beacon values: {ex!r}')
            rows = []
        # KOORDINATION 322: a held mail (flag, column 9) is not counted - else $N/$L would tell that one was held
        rows = [row for row in rows if not (len(row) > 9 and str(row[9] or '').upper() == 'H')]
        count, newest = len(rows), 0
        for row in rows:                    # $L (E8): number of the newest message, first column MSGID
            try:
                newest = max(newest, int(row[0]))
            except (TypeError, ValueError, IndexError):
                continue
        return {'O': user, 'V': user, 'c': regio, 'N': count, 'L': newest, 'E': f'PoPT {VER}',
                '%O': str(self._pms_cfg.get('sysop', '') or user), '%R': f'{user}.{regio}' if regio else user}

    def send_mail_beacon(self, port_id: int, pcfg: dict) -> int:
        """ One MAIL beacon on a port (every frame to every path). -> number of UI frames sent. """
        own_call = str(self._pms_cfg.get('user', '') or '')
        if not own_call or own_call == 'NOCALL':
            return 0
        rotations = getattr(self, '_mb_rotation', None)
        if rotations is None:
            rotations = self._mb_rotation = {}
        rotation = rotations.setdefault(port_id, mail_beacon.CallRotation())
        try:
            paclen = int((POPT_CFG.get_port_CFG_fm_id(port_id) or {}).get('parm_PacLen', 0) or 0)
        except Exception:
            paclen = 0
        paths, frames = mail_beacon.build_beacon(
            pcfg.get('text') or mail_beacon.DEFAULT_TEMPLATE, self._mail_beacon_calls(), self._mail_beacon_values(),
            rotation, max_calls=self._pms_cfg.get('mail_beacon_calls', mail_beacon.DEFAULT_MAX_CALLS),
            paclen=paclen or mail_beacon.DEFAULT_PACLEN, send_if_empty=bool(pcfg.get('send_if_empty', False)))
        api = getattr(self._port_handler, 'api', None)
        sent = 0
        for frame in frames:
            for dest, digis in paths:
                ok = api.send_UI({
                    'port_id': port_id,
                    'own_call': own_call,
                    'add_str': ' '.join([dest] + list(digis)),
                    'text': frame,
                    'cmd_poll': (False, False),
                    'pid': 0xF0,
                })
                sent += 1 if ok is not False else 0
        if sent:
            BBS_LOG.info(self._logTag + f'MAIL beacon port {port_id}: {len(frames)} frame(s) to {len(paths)} path(s)')
        return sent

    # MAIL beacons of other boxes (user decisions F6/F7, BBS-15..17)
    # M1 (CONVERSE>BBS-5): 3 s split a beacon at 1200 Bd, over a digi or with DAMA; frames without the head lost their
    # calls. Now a beacon is complete after MB_RX_GROUP_S without a further frame of the sender, at the latest
    # MB_RX_GROUP_MAX_S after its first frame.
    MB_RX_GROUP_S = 30
    MB_RX_GROUP_MAX_S = 120
    MB_RX_MAX_Q = 50
    MB_RX_MAX_Q_PER_SENDER = 5      # S2 (SECURITY>BBS-25): one sender cannot fill the queue
    MB_RX_MAX_GROUPS = 20

    def on_ui_frame(self, port_id: int, frame_conf: dict) -> bool:
        """ Port thread, cheap: a UI frame to MAIL/MAILS with PID F0 is queued for main_cron.
            True if taken. Text in UI frames can be faked: only listed stations count (later). """
        try:
            if str(frame_conf.get('to_call', '')).upper() not in mail_beacon.BEACON_DESTS:
                return False
            if str(frame_conf.get('pid_hex', '')).lower() != '0xf0':
                return False
            item = (time.time(), int(port_id), str(frame_conf.get('from_call_str', '')).upper(),
                    bytes(frame_conf.get('payload', b''))[:256])
            # M6: unknown senders are dropped here, before the queue, so a flood cannot push out real beacons
            if self._pms_cfg.get('mail_beacon_rx_known_only', True) and \
                    not self._mb_rx_sender_known(mail_beacon.base_call(item[2])):
                return False
        except (TypeError, ValueError, AttributeError):
            return False
        with _REFUSED_LOCK:
            q = getattr(self, '_mb_rx_q', None)
            if q is None:
                q = self._mb_rx_q = []
            if len(q) >= self.MB_RX_MAX_Q:
                return False
            base = mail_beacon.base_call(item[2])
            if sum(1 for i in q if mail_beacon.base_call(i[2]) == base) >= self.MB_RX_MAX_Q_PER_SENDER:
                return False
            q.append(item)
        return True

    def _mb_rx_sender_known(self, sender_base: str) -> bool:
        if sender_base in (self._fwd_cfg or {}):
            return True
        listed = self._pms_cfg.get('mail_beacon_rx_calls', []) or []
        return sender_base in {mail_beacon.base_call(c) for c in listed}

    def _mail_beacon_rx_task(self, now=None):
        now = time.time() if now is None else now
        with _REFUSED_LOCK:
            q = getattr(self, '_mb_rx_q', None) or []
            groups = getattr(self, '_mb_rx_groups', None)
            if groups is None:
                groups = self._mb_rx_groups = {}
            for rx_time, port_id, sender, data in q:
                # S2: one group per base call, so SSID variants of one (faked) call take one slot; the first
                # SSID owns the group, frames of another SSID are dropped while it is open
                key = (port_id, mail_beacon.base_call(sender))
                grp = groups.get(key)
                if grp is None:
                    if len(groups) >= self.MB_RX_MAX_GROUPS:
                        continue        # M6: bounded, also with mail_beacon_rx_known_only off
                    grp = groups[key] = [rx_time, b'', rx_time, set(), sender]
                elif grp[4] != sender:
                    continue
                grp[0] = rx_time
                if data in grp[3]:
                    continue            # M4: the same frame again (digipeated copy, second path), taken once
                grp[3].add(data)
                grp[1] = (grp[1] + data)[-2048:]
            self._mb_rx_q = []
            ready = [(key, grp[4], grp[1]) for key, grp in groups.items()
                     if now - grp[0] >= self.MB_RX_GROUP_S or now - grp[2] >= self.MB_RX_GROUP_MAX_S]
            for key, _sender, _data in ready:
                del groups[key]
        for (port_id, _base), sender, data in ready:
            try:
                self._on_mail_beacon(port_id, sender, data.decode('latin-1'), now)
            except Exception as ex:
                # S1: a faked beacon must not write a traceback every 30 s
                # the key is (port, reason), never the heard call: changing senders must not fill the shared
                # throttle table (KOORDINATION, like SECURITY KANN 1 at Core); the call only in the text
                log_throttled(logger, logging.ERROR, ('mb_rx', port_id, type(ex).__name__),
                              self._logTag + f'MAIL beacon of {safe_text(sender, 12)}: {safe_text(repr(ex), 120)}')
        trigger = getattr(self, '_mb_trigger', None)
        if trigger is None:
            return
        for partner in trigger.due(now):
            # M2 (CONVERSE>BBS-5): the same checks as the normal forward start, at start time (not only at rx).
            # due() has used up the start also when a check refuses it: the next beacon plans a new one.
            reason = self._beacon_fwd_blocker(partner)
            if reason:
                BBS_LOG.info(self._logTag + f'MAIL beacon of {partner}: no forward ({reason})')
                continue
            BBS_LOG.info(self._logTag + f'MAIL beacon of {partner}: forward started')
            fwd_conn = self.start_autoFwd(partner)
            self.set_bbs_timeout(partner)
            if not fwd_conn:
                self.note_fwd_error(partner, 'connect failed')
                self.count_opt_statistic(partner, 'connect_fail')

    def _beacon_fwd_blocker(self, call: str) -> str:
        """ '' if a forward started by a MAIL beacon may connect `call` now, else the reason. The checks of
            _exec_fwdQ_task / _check_new_port_task: switch, PMS mode, stop/DX quiet, send limit, noConnect,
            sysop block, retry timeout, running session, port connect limit; plus fwd_on_beacon still on. """
        cfg = (self._fwd_cfg or {}).get(call) or {}
        if not cfg:
            return 'no partner'
        if not cfg.get('fwd_on_beacon', False):
            return 'forward on beacon off'
        return self._auto_fwd_blocker(call, cfg, window=True)

    def _auto_fwd_blocker(self, call: str, cfg: dict, window: bool = True) -> str:
        """ '' if an automatic forward start may connect `call` now, else the reason. window=False only for the
            weekly reachability probe (PRIO 158): it passes the call window and nothing else (SECURITY>BBS-98
            MUSS 2: switches, block, backoff, shutdown / DX stop and port send limits all hold) """
        if not self.is_fwd_enabled():
            return 'forward paused'
        if not self._pms_cfg.get('enable_fwd', True):
            return 'PMS mode'
        port_id = cfg.get('port_id', -1)
        if self.is_fwd_stopping(port_id):
            return 'forward stopped on the port (DX / shutdown)'
        if self._is_block_limit(port_id):
            return 'port send limit'
        if cfg.get('noConnect', False):
            return 'no outgoing connect'
        if not self.outgoing_calls_on():
            return 'outgoing calls off'
        if window and not fwd_window.conn_open(cfg):
            return 'outside the call window'
        if self._st().is_blocked(call):
            return 'blocked by the sysop'
        if (self._fwd_BBS_q.get(call) or {}).get('bbs_fwd_timeout', 0) > time.time():
            return 'waiting for the retry time'
        if _fwd_backoff_held(call):
            return 'connect script failed, waiting (backoff)'       # KOORDINATION>BBS-204
        if self._is_bbs_connected(call) or self._is_bbs_connected(str(cfg.get('dest_call', '') or '')):
            return 'already connected'
        if self._autoconn_running(call):
            return 'connect still running'          # KOORDINATION>BBS-83: no 'connect failed' for a running connect
        limit = self._port_cfg(port_id).get('conn_limit', 1)
        if len(self._get_port_connections(port_id)) >= limit:
            return 'port connect limit'
        return ''

    def _on_mail_beacon(self, port_id: int, sender: str, text: str, now: float):
        if not mail_beacon.has_call_list(text):
            return
        base = mail_beacon.base_call(sender)
        known = self._mb_rx_sender_known(base)
        if self._pms_cfg.get('mail_beacon_rx_known_only', True) and not known:
            return
        calls = mail_beacon.beacon_calls(text)
        bbs_call = mail_beacon.base_call(self._pms_cfg.get('user', ''))
        own = [c for c in list(POPT_CFG.get_stat_CFG_keys()) + [bbs_call] if c and c != 'NOCALL']
        if self._pms_cfg.get('mail_beacon_rx', True):
            watch = getattr(self, '_mb_watch', None)
            if watch is None:
                watch = self._mb_watch = mail_beacon.BeaconWatch()
            for call in watch.on_beacon(base, calls, own, now):
                self._note_beacon_mail(call, base)
        # forward start (F7): only a configured partner with fwd_on_beacon, when it lists one of our calls
        partner_cfg = (self._fwd_cfg or {}).get(base) or {}
        if not partner_cfg.get('fwd_on_beacon', False) or not self._pms_cfg.get('enable_fwd', True) or \
                not self.is_fwd_enabled():
            return
        if not set(calls) & {mail_beacon.base_call(c) for c in own}:
            return
        trigger = getattr(self, '_mb_trigger', None)
        if trigger is None:
            trigger = self._mb_trigger = mail_beacon.FwdTrigger()
        delay = list(self._pms_cfg.get('mail_beacon_fwd_delay', [60, 600]) or [60, 600]) + [60, 600]
        if trigger.on_beacon(base, now, delay[0], delay[1]):
            BBS_LOG.info(self._logTag + f'MAIL beacon of {base} lists us: forward planned')

    def _note_beacon_mail(self, call: str, bbs: str):
        """ 'New mail for <call> at <bbs>' (F6: log, notification hub; the GUI reads get_beacon_notes). """
        text = f'New mail for {call} at {bbs}'
        BBS_LOG.info(self._logTag + f'MAIL beacon: {text}')
        notes = getattr(self, '_mb_notes', None)
        if notes is None:
            notes = self._mb_notes = []
        notes.append((time.time(), call, bbs))
        del notes[:-20]
        try:
            from core import notify
            notify.publish('pms_mail', text, key=f'mb_{bbs}_{call}')
        except Exception as ex:
            logger.debug(self._logTag + f'MAIL beacon note: {ex!r}')

    def get_beacon_notes(self) -> list:
        """ [(time, call, bbs)] of the last notes from MAIL beacons, newest last (for the GUI). """
        return list(getattr(self, '_mb_notes', None) or [])

    # Once per partner (KOORDINATION>BBS-42, migration of rights review L7): a partner reachable over
    # NET/ROM with 'fwd_in_l4' off may have forwarded over L4 before the update and is refused now.
    L4_HINT_FIRST = 180     # s after start: the routing table fills from the NODES broadcasts
    L4_HINT_EVERY = 600     # s: partners that become reachable later
    L4_HINT_FIELD = 'l4_hint_sent'

    # R48 (KOORDINATION>BBS-74): partner entries from the time node and box were two instances point at this one
    # (via = own call, AXIP address = this computer with our own AXIP port): the forward loops into our own digi.
    # Checked once after start and after each reinit; logged every time, the sysop gets a PN once per finding
    # (fingerprint in the partner entry). Nothing is changed.
    SELF_LOOP_FIELD = 'self_loop_hint'

    def _self_loop_task(self):
        if self.__dict__.get('_self_loop_done'):
            return
        self._self_loop_done = True
        self._self_loop_check()

    def _self_loop_check(self) -> list:
        """ -> base calls of the partners with a self loop finding """
        own = [str(self._pms_cfg.get('user', '') or '')] + list(POPT_CFG.get_stat_CFG_keys() or ())
        own_ports = bbs_cfg_check.own_axip_ports(POPT_CFG)
        bbs_cfg = POPT_CFG.get_BBS_cfg()
        found, changed = [], False
        for base, cfg in dict(bbs_cfg.get('fwd_bbs_cfg', {}) or {}).items():
            if not isinstance(cfg, dict):
                continue
            warns = bbs_cfg_check.self_loop_warnings(cfg, own, own_ports)
            mark = '|'.join(sorted(f'{field}={value}' for field, _key, value in warns))
            if warns:
                found.append(base)
                text = '; '.join(get_strTab(key, 1).format(value) for _f, key, value in warns)
                logger.warning(self._logTag + f'Forward partner {base}: {text}')
                BBS_LOG.warning(self._logTag + f'Forward partner {base}: {text}')
            if cfg.get(self.SELF_LOOP_FIELD, '') == mark:
                continue
            if warns:
                self.send_sysop_msg(
                    topic=spn('bbs_spn_t_fwd_loop', base),
                    msg=(spn('bbs_spn_loop_head', base)
                         + ''.join(f"- {label(key).format(value)}\r" for _f, key, value in warns)
                         + spn('bbs_spn_loop_tail')))
            cfg[self.SELF_LOOP_FIELD] = mark
            live = (getattr(self, '_fwd_cfg', None) or {}).get(base)
            if isinstance(live, dict):
                live[self.SELF_LOOP_FIELD] = mark
            changed = True
        if changed:
            POPT_CFG.set_BBS_cfg(bbs_cfg)
            POPT_CFG.request_save()
        return found

    def _l4_hint_task(self, now=None):
        now = time.time() if now is None else now
        due = getattr(self, '_l4_hint_next', None)
        if due is None:
            self._l4_hint_next = now + self.L4_HINT_FIRST
            return
        if now < due:
            return
        self._l4_hint_next = now + self.L4_HINT_EVERY
        try:
            self._l4_hint_check()
        except Exception as ex:
            logger.error(self._logTag + f'L4 hint: {ex!r}')

    def _l4_hint_check(self) -> list:
        """ Sysop PN for each partner reachable as NET/ROM node with fwd_in_l4 off, once (flag in the
            partner config). Returns the base calls noted. """
        get_engine = getattr(self._port_handler, 'get_routing_engine', None)
        engine = get_engine() if callable(get_engine) else None
        if engine is None or not getattr(engine, 'enabled', False):
            return []
        bbs_cfg = POPT_CFG.get_BBS_cfg()
        noted = []
        for base, cfg in dict(bbs_cfg.get('fwd_bbs_cfg', {}) or {}).items():
            if not isinstance(cfg, dict) or cfg.get('fwd_in_l4', False) or cfg.get(self.L4_HINT_FIELD, False):
                continue
            dest = str(cfg.get('dest_call', '') or base).upper()
            node = ''
            for call in dict.fromkeys((dest, str(base).upper())):
                try:
                    node = engine.l4_target(call)
                except Exception:
                    node = ''
                if node:
                    break
            if not node:
                continue
            self.send_sysop_msg(
                topic=spn('bbs_spn_t_fwd_l4', base),
                msg=spn('bbs_spn_l4_hint', dest, node, base, label('bbs_fwd_in_l4')))
            BBS_LOG.warning(self._logTag + f'Partner {base} reachable over NET/ROM, fwd_in_l4 off: sysop noted')
            cfg[self.L4_HINT_FIELD] = True
            own = (getattr(self, '_fwd_cfg', None) or {}).get(base)
            if isinstance(own, dict):
                own[self.L4_HINT_FIELD] = True
            noted.append(base)
        if noted:
            POPT_CFG.set_BBS_cfg(bbs_cfg)
            # write it now: after a crash the PN must not come again (review R23d SOLL 1)
            POPT_CFG.request_save()
        return noted

    #############################################
    # System PN to a user (BBS-Web, DEV-Web B-0230)
    WEB_PN_Q_MAX = 50

    def web_notify(self, call: str, event: str, info=None):
        """ notify hook of web/register.py: (call, event, info) -> PN to the owner of the web account.
            Called from the web thread: only queued here, written by main_cron (2 s). Never raises. """
        try:
            with self._web_pn_lock:
                if len(self._web_pn_q) >= self.WEB_PN_Q_MAX:
                    BBS_LOG.warning(self._logTag + 'Web PN queue full, PN dropped')
                    return
                self._web_pn_q.append((str(call or ''), str(event or ''), dict(info or {})))
        except Exception as ex:
            logger.error(self._logTag + f'web_notify: {ex!r}')

    def _web_pn_task(self):
        if not getattr(self, '_web_pn_q', None):
            return
        with self._web_pn_lock:
            todo, self._web_pn_q[:] = list(self._web_pn_q), []
        for call, event, info in todo:
            try:
                base = call.upper().split('-')[0]
                pn = bbs_web_notify.build_pn(event, base, info, self._user_lang(base))
                if pn is None:
                    BBS_LOG.warning(self._logTag + f'Web PN: unknown event {event!r} for {base}')
                    continue
                self.send_user_pn(base, pn[0], pn[1])
            except Exception as ex:
                logger.error(self._logTag + f'Web PN to {call}: {ex!r}')

    ###################################
    # One way to send a user mail: box prompt and BBS web (webmail N1, bbs/bbs_submit.py)
    USER_MSG_Q_MAX = 200
    USER_7P_Q_MAX = 2000                # 7PLUS parts waiting for the forward task (2 s): 255 parts of 7 mails

    def check_address(self, typ: str, to: str, at: str = '') -> dict:
        """ Read only: dict(ok, receiver, recipient_bbs, route 'local'|'fwd', text_key, args). to may be
            'CALL @ BBS' (then at stays empty). """
        call, bbs_addr = submit.split_address(f'{to}@{at}' if at else to)
        cfg = self._pms_cfg or {}
        try:
            user_db = self.get_userDB()
        except Exception:
            user_db = None      # no user DB: check_address answers 'bbs_err_no_user_db' for a PN
        return submit.check_address(str(typ or '').upper(), call, bbs_addr, str(cfg.get('user', '') or ''),
                                    user_db, cfg.get('local_dist', []) or [], cfg.get('local_theme', []) or [])

    RUBRIC_CACHE_S = 60

    def is_rubric(self, name: str) -> bool:
        """ R74: a rubric the bulletin DB already has (bbs_submit.mail_type, BOX S and SMTP). Read from the DB at
            most every RUBRIC_CACHE_S; False without a DB (any thread) """
        now = time.monotonic()
        cache = self.__dict__.get('_rubric_cache')
        if cache is None or now - cache[0] > self.RUBRIC_CACHE_S:
            try:
                rows = self._db.bbs_web_rubrics('B', exclude_flags=('DL',), limit=1000) or []
                names = frozenset(str(row[0] or '').upper() for row in rows)
            except Exception as ex:
                BBS_LOG.debug(self._logTag + f'rubrics: {ex!r}')
                names = frozenset()
            cache = self._rubric_cache = (now, names)
        return str(name or '').upper() in cache[1]

    def is_user_call(self, call: str) -> bool:
        """ R74: the user DB has an entry of this call (then a rubric-like name gets a PN); never adds one """
        try:
            user_db = self.get_userDB()
            return user_db is not None and user_db.get_entry(str(call or ''), add_new=False) is not None
        except Exception:       # noqa: BLE001 - no user DB: no real call known, the rubric rule decides
            return False

    def submit_user_msg(self, sender: str, typ: str, to: str, at: str, subject, body,
                        max_bytes=submit.WEB_MAX_BYTES, sync: bool = False, origin: str = '', src: str = '') -> dict:
        """ Web (any thread): address check, text check, store; the forward follows within 2 s (main_cron).
            sender = the logged-in call; callers must never take it from user input (SECURITY>BBS-10, the BBS
            trusts the caller and checks only the form: full call incl. SSID).
            origin: who sends, for the log only ('' = web; e.g. 'route_audit', KOORDINATION>BBS-113).
            src: the way of a user's mail for the log ('' = Web, 'SMTP' PRIO 102); a user mail (footer 'user').
            -> dict(ok, mid, bid, fwd_bbs, queued, text_key, args); nothing is stored when ok is False before
            the store. """
        if not submit.is_call(str(sender or '').upper()):
            return self._submit_res(False, text_key='bbs_err_invalid_call', args=(sender,))
        addr = self.check_address(typ, to, at)
        if not addr['ok']:
            return self._submit_res(False, text_key=addr['text_key'], args=addr['args'])
        if str(typ).upper() == 'B':
            # web bulletins only into distributors of the sysop list web_bl_dist (empty by default = none;
            # DEV-Security M2, decision DEV-Koordination 21.12.), any case
            dist = str(addr['recipient_bbs'] or '').upper()
            allowed = [str(x).upper() for x in ((self._pms_cfg or {}).get('web_bl_dist') or [])]
            if not dist or dist not in allowed:
                return self._submit_res(False, text_key='bbs_err_web_bl_dist', args=(dist,))
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(message_type=str(typ).upper(), sender=str(sender).upper(),
                            sender_bbs=str(self._own_bbs_address), receiver=addr['receiver'],
                            recipient_bbs=addr['recipient_bbs'], subject=subject, msg=body))
        # PRIO 90: a program's report (origin, e.g. route_audit) is an automatic mail, the web user's is not
        res = self.submit_prepared(out_msg, max_bytes=max_bytes, sync=sync, normalize=True,
                                   kind='auto' if origin else 'user')
        if res.get('ok'):
            # LOGS>BBS-4 W1: where a mail came from (never subject or text)
            to_txt = safe_text(str(to).upper(), 40)
            src = safe_text(str(origin or src), 20) if (origin or src) else 'Web'
            BBS_LOG.info(getattr(self, '_logTag', '') +
                         f"{src} mail {res.get('mid')} from {str(sender).upper()} ({typ} to {to_txt})")
        return res

    def submit_prepared(self, out_msg: dict, max_bytes=None, sync: bool = True, normalize: bool = False,
                        kind: str = 'user', enc: str = '') -> dict:
        """ The common part: text check, new_msg, forward. The prompt calls it with the address checked at
            SP/SB/SR (sync: answer with BID and forward partners at once, as before). """
        subject, body, key, args = submit.check_text(out_msg.get('subject', ''), out_msg.get('msg', b''),
                                                     max_bytes, normalize)
        if key:
            return self._submit_res(False, text_key=key, args=args)
        msg = dict(out_msg)
        msg.update(subject=subject, msg=body)
        mid = self.new_own_msg(msg, kind, enc)     # PRIO 90: after the text check (the limit is without it)
        if not mid:
            BBS_LOG.error(self._logTag + 'submit: no mid')
            return self._submit_res(False, text_key='bbs_err_store')
        if not sync:
            with self._user_msg_lock:
                if len(self._user_msg_q) >= self.USER_MSG_Q_MAX:
                    BBS_LOG.error(self._logTag + f'submit: queue full, mail {mid} stays for the 60 s forward check')
                else:
                    self._user_msg_q.append(mid)
            return self._submit_res(True, mid=mid, queued=True, size=len(body))
        ret = self.add_cli_msg_to_fwd_by_id(mid)
        if ret is None:
            if self._was_bl_no_route(mid):      # logged (WARNING) and told once a day (A3); the answer as before
                return self._submit_res(False, mid=mid, text_key='bbs_err_fwd', no_route=True)
            BBS_LOG.error(self._logTag + f'submit: mail {mid} not given to the forward')
            return self._submit_res(False, mid=mid, text_key='bbs_err_fwd')
        bid, fwd_bbs = ret
        return self._submit_res(True, mid=mid, bid=bid, fwd_bbs=list(fwd_bbs), size=len(body))

    @staticmethod
    def _submit_res(ok, mid=None, bid='', fwd_bbs=(), queued=False, text_key='', args=(), size=0,
                    no_route=False) -> dict:
        return dict(ok=ok, mid=mid, bid=bid, fwd_bbs=list(fwd_bbs), queued=queued, text_key=text_key,
                    args=tuple(args), size=size, no_route=no_route)

    def _user_msg_task(self):
        if not getattr(self, '_user_msg_q', None) and not getattr(self, '_user_7p_q', None):
            return
        with self._user_msg_lock:
            todo, self._user_msg_q[:] = list(self._user_msg_q), []
            parts = list(getattr(self, '_user_7p_q', ()))
            if parts:
                self._user_7p_q[:] = []
        for mid in todo:
            if self.add_cli_msg_to_fwd_by_id(mid) is None and not self._was_bl_no_route(mid):
                BBS_LOG.error(self._logTag + f'Web mail {mid}: not given to the forward')
        # the 7PLUS parts after the text mails, as the message center queues them (attach.queue: the forward of a
        # mail written here, no CC copy of a part)
        for mid in parts:
            if not self.add_local_msg_to_fwd_by_id(mid):
                BBS_LOG.error(self._logTag + f'7plus part {mid} of a user mail: not given to the forward')

    def submit_user_7plus(self, sender: str, typ: str, to: str, at: str, parts: list, src: str = '') -> dict:
        """ PRIO 102 c (bbs_smtp.md 5, any thread): the 7PLUS parts [(subject, body)] of a user's mail (bbs_attach
            plan), one mail each to the same address as its text mail, given to the forward within 2 s after the
            text (main_cron). The address is checked as for submit_user_msg (a bulletin only into web_bl_dist).
            No footer and no text check: the parts are coded data. -> dict(ok, mids, text_key) """
        if not submit.is_call(str(sender or '').upper()):
            return dict(ok=False, mids=[], text_key='bbs_err_invalid_call')
        typ = str(typ).upper()
        addr = self.check_address(typ, to, at)
        if not addr['ok'] or typ not in ('P', 'B'):
            return dict(ok=False, mids=[], text_key=addr.get('text_key') or 'bbs_err_store')
        if typ == 'B':
            allowed = [str(x).upper() for x in ((self._pms_cfg or {}).get('web_bl_dist') or [])]
            if str(addr['recipient_bbs'] or '').upper() not in allowed:
                return dict(ok=False, mids=[], text_key='bbs_err_web_bl_dist')
        n = len(parts)
        with self._user_msg_lock:       # the places are taken here (SECURITY>BBS-68 KANN 2), given back after
            if len(self._user_7p_q) + self._user_7p_held + n > self.USER_7P_Q_MAX:
                BBS_LOG.error(self._logTag + f'7plus parts of {sender}: queue full, nothing stored')
                return dict(ok=False, mids=[], text_key='bbs_err_store')
            self._user_7p_held += n
        mids = []
        try:
            mids = self._store_7plus_parts(sender, typ, addr, parts)
        finally:
            with self._user_msg_lock:
                self._user_7p_held -= n
                self._user_7p_q.extend(mids)
        if not mids:
            return dict(ok=False, mids=[], text_key='bbs_err_store')
        BBS_LOG.info(getattr(self, '_logTag', '') + f"{safe_text(str(src or 'Web'), 20)} 7plus: {n} parts "
                                                     f"from {str(sender).upper()} ({typ})")
        return dict(ok=True, mids=mids, text_key='')

    def _store_7plus_parts(self, sender: str, typ: str, addr: dict, parts: list) -> list:
        """ all parts or none (SECURITY>BBS-68 KANN 3): a part not stored takes the stored ones back (flag DL,
            never in the forward), so never half a 7PLUS set goes on the air -> the mids or [] """
        mids = []
        for title, body in parts:
            msg = GET_MSG_STRUC()
            msg.update(dict(message_type=typ, sender=str(sender).upper(), sender_bbs=str(self._own_bbs_address),
                            receiver=addr['receiver'], recipient_bbs=addr['recipient_bbs'], subject=title,
                            msg=bytes(body)))
            mid = None
            try:
                mid = self.new_msg(msg)
            finally:
                if not mid:
                    BBS_LOG.error(self._logTag + f'7plus part of {sender}: not stored ({len(mids)} of '
                                                 f'{len(parts)}), the stored parts are taken back')
                    for done in mids:
                        self.del_sv_by_MID(done)
                    mids = []
            if not mid:
                break
            mids.append(mid)
        return mids

    def _user_lang(self, call: str) -> str:
        try:
            ent = self.get_userDB().get_entry(call, add_new=False)
            return bbs_web_notify.LANG_BY_INDEX.get(int(getattr(ent, 'Language', 1)), 'en')
        except Exception:
            return 'en'

    def send_user_pn(self, call: str, topic: str, msg: str):
        """ Local system PN from the BBS to `call` (like send_sysop_msg). """
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(
            message_type    = 'P',
            sender          = str(self._pms_cfg.get('user', '')),
            sender_bbs      = str(self._own_bbs_address),
            receiver        = str(call).upper(),
            recipient_bbs   = '',
            subject         = str(topic)[:79],
            msg             = msg.encode('UTF-8', 'ignore').replace(LF, CR),
            flag            = 'S+'
        ))
        mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
        self.add_local_msg_to_fwd_by_id(mid=mid)
        BBS_LOG.info(self._logTag + f'System PN to {call}: {topic} (MID {mid})')
        return mid

    #############################################
    # Local system PN from any thread (notify target PR-Mail, DEV-Plan-Headless R31)
    SYS_PN_Q_MAX = 50

    def queue_system_pn(self, call: str, topic: str, text: str) -> bool:
        """ Thread safe: queues a local P mail to `call`, written by main_cron (2 s). Delivered on this
            box only: never forwarded, no redirect to the home BBS of `call`. False when the queue is
            full or `call` is no call. Never raises. """
        try:
            call = str(call or '').strip().upper()
            if not call or not call.replace('-', '').isalnum() or len(call) > 9:
                log_throttled(BBS_LOG, logging.WARNING, 'sys_pn_call', self._logTag + 'System PN: no valid call, dropped')
                return False
            with self._sys_pn_lock:
                if len(self._sys_pn_q) >= self.SYS_PN_Q_MAX:
                    log_throttled(BBS_LOG, logging.WARNING, 'sys_pn_full', self._logTag + 'System PN queue full, PN dropped')
                    return False
                self._sys_pn_q.append((call, str(topic or ''), str(text or '')))
            return True
        except Exception as ex:
            logger.error(self._logTag + f'queue_system_pn: {ex!r}')
            return False

    #############################################
    # Local system bulletin from any thread (monthly report, DEV-Plan-Headless PRIO 54)
    SYS_BL_Q_MAX = 10

    def queue_system_bulletin(self, topic: str, subject: str, text: str, bid: str, dist: str = '') -> bool:
        """ Thread safe: queues a bulletin (typ B to `topic`), written by main_cron; no mail bell. `bid` is fixed by
            the caller (1-12 of A-Z0-9); a BID this box knows already is skipped when written, so a second run gives
            no double. dist '' (default): stored in this box only, no forward. dist set (1-6 of A-Z0-9 and '#',
            e.g. DL or EU; PLAN-HEADLESS>BBS-5, set by the sysop): topic@dist on the normal bulletin forward;
            without a route it stays local. False on invalid values or a full queue. Never raises. """
        try:
            topic = str(topic or '').strip().upper()
            bid = str(bid or '').strip().upper()
            subject = str(subject or '').strip()
            dist = str(dist or '').strip().upper()
            if dist and not (len(dist) <= 6 and dist.replace('#', '').isalnum() and dist.isascii()):
                log_throttled(BBS_LOG, logging.WARNING, 'sys_bl_arg', self._logTag + 'System bulletin: invalid values')
                return False
            if not (topic.isalnum() and len(topic) <= 6 and bid.isalnum() and len(bid) <= 12
                    and topic.isascii() and bid.isascii() and subject):
                log_throttled(BBS_LOG, logging.WARNING, 'sys_bl_arg', self._logTag + 'System bulletin: invalid values')
                return False
            with self._sys_pn_lock:
                q = self.__dict__.setdefault('_sys_bl_q', [])
                if len(q) >= self.SYS_BL_Q_MAX:
                    log_throttled(BBS_LOG, logging.WARNING, 'sys_bl_full', self._logTag + 'System bulletin queue full')
                    return False
                q.append((topic, subject, str(text or ''), bid, dist))
            return True
        except Exception as ex:
            logger.error(self._logTag + f'queue_system_bulletin: {ex!r}')
            return False

    def _deliver_local_bulletin(self, topic: str, subject: str, text: str, bid: str, dist: str = ''):
        """ -> MID, or None when the BID is known already (mail present, or noted in the BID table) """
        if self.is_bid_in_db(bid) != FWD_RESP_OK:
            BBS_LOG.info(self._logTag + f'Local system bulletin {bid}: known, skipped')
            return None
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(
            message_type    = 'B',
            sender          = str(self._pms_cfg.get('user', '')),
            sender_bbs      = str(self._own_bbs_address),
            receiver        = topic,
            recipient_bbs   = dist,
            subject         = subject[:79],
            msg             = text.encode('UTF-8', 'ignore').replace(LF, CR),
            flag            = 'S+'
        ))
        mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
        if dist and self.add_local_msg_to_fwd_by_id(mid, bid=bid):
            self.note_rx_bid(bid, mid)
            BBS_LOG.info(self._logTag + f'System bulletin {bid} to {topic}@{dist}: {subject[:79]} (MID {mid})')
            return mid
        msg_fm_db = self._db.bbs_get_msg_fm_outTab_by_mid(mid)
        if not msg_fm_db:
            raise ValueError(f'MID {mid} not in the out table')
        if not self._db.bbs_insert_msg_fm_fwd(
                msg_struc=build_msg_header(msg_fm_db, self._own_bbs_address, lambda _mid: bid)):
            raise ValueError(f'bulletin {bid} not stored')
        self.note_rx_bid(bid, mid)       # stays known when the sysop deletes it: no new copy next run
        BBS_LOG.info(self._logTag + f'Local system bulletin {bid} to {topic}: {subject[:79]} (MID {mid})')
        return mid

    def _sys_pn_task(self):
        bl_q = getattr(self, '_sys_bl_q', None)
        if bl_q:
            with self._sys_pn_lock:
                todo_bl, bl_q[:] = list(bl_q), []
            for topic, subject, text, bid, dist in todo_bl:
                try:
                    self._deliver_local_bulletin(topic, subject, text, bid, dist)
                except Exception as ex:
                    log_throttled(BBS_LOG, logging.ERROR, 'sys_bl_write', self._logTag + f'System bulletin {bid}: {ex!r}')
        if not getattr(self, '_sys_pn_q', None):
            return
        with self._sys_pn_lock:
            todo, self._sys_pn_q[:] = list(self._sys_pn_q), []
        for call, topic, text in todo:
            try:
                self._deliver_local_pn(call.split('-')[0], topic, text)
            except Exception as ex:
                log_throttled(BBS_LOG, logging.ERROR, 'sys_pn_write', self._logTag + f'System PN to {call}: {ex!r}')

    def _service_user_local(self, msg: dict, log_tag: str, mid) -> bool:
        """ NETX S1 (bbs_netx.md 3.9.1): a PN that would stay here for a service user (NETX, WP) is never stored -
            every local way (import, message center, attachments, system PNs) ends here, not only check_address """
        if str(msg.get('message_type', '')).upper() != 'P':
            return False
        user = is_service_address(msg.get('receiver', ''), '', '')        # this branch keeps it here: own box
        if not user:
            return False
        BBS_LOG.warning(log_tag + f"Msg: {mid}: PN to the service user {user} of this box refused (only by forward)")
        return True

    def _deliver_local_pn(self, call: str, topic: str, text: str):
        """ Like send_user_pn, but stored in this box only (the local branch of add_local_msg_to_fwd_by_id
            without the home BBS redirect and without the CC list). """
        if is_service_address(call, '', ''):
            raise ValueError(f'{call}: a service user takes mails only by forward (bbs_netx.md 3.9.1)')
        out_msg = GET_MSG_STRUC()
        out_msg.update(dict(
            message_type    = 'P',
            sender          = str(self._pms_cfg.get('user', '')),
            sender_bbs      = str(self._own_bbs_address),
            receiver        = call,
            recipient_bbs   = '',
            subject         = topic[:79],
            msg             = text.encode('UTF-8', 'ignore').replace(LF, CR),
            flag            = 'S+'
        ))
        mid = self.new_own_msg(out_msg, 'auto', 'UTF-8')
        msg_fm_db = self._db.bbs_get_msg_fm_outTab_by_mid(mid)
        if not msg_fm_db:
            raise ValueError(f'MID {mid} not in the out table')
        built = build_msg_header(msg_fm_db, self._own_bbs_address, self._new_own_bid)
        if not built.get('bid_mid'):
            raise ValueError(f'MID {mid}: no BID (BID table)')
        self._db.bbs_insert_msg_fm_fwd(msg_struc=built)
        BBS_LOG.info(self._logTag + f'Local system PN to {call}: {topic[:79]} (MID {mid})')
        return mid

    #############################################
    # Add preconfigured Mail to the system
    def send_scheduled_mail(self, conf: dict):
        """ AutoMail of the scheduler. -> mid (int) when stored, '' when subject or text is empty (nothing to
            send), False when storing failed (SCHEDULER>BBS-3: None stays 'old version without a result'). """
        log_tag = self._logTag + 'Send Scheduled MSG> '

        msg_conf = GET_MSG_STRUC()          # the stored task has no header (bbs_constant.automail_*): every mail field
        msg_conf.update(conf.get('msg_conf') or {})
        conf_enc = conf.get('encoding', 'ASCII')
        env_vars = conf.get('env_vars', False)


        raw_msg = str(msg_conf.get('raw_msg', ''))
        subject = msg_conf.get('subject', '')
        if any((not raw_msg, not subject)):
            return ''

        raw_msg = "\n*** This message was generated automatically ***\n\n" + raw_msg

        if env_vars:
            raw_msg = replace_StringVARS(raw_msg, port_handler=self._port_handler)
        raw_msg = raw_msg.encode(conf_enc, 'ignore')
        msg_conf['msg']    = raw_msg.replace(LF, CR)
        msg_conf['x_info'] = "This message was generated automatically"

        mid = self.new_own_msg(msg_conf, 'auto', conf_enc)
        if not mid:
            BBS_LOG.error(log_tag + f"not stored: {msg_conf.get('subject')}")
            return False
        self.add_local_msg_to_fwd_by_id(mid=mid)
        BBS_LOG.info(log_tag + "Exec Task")
        BBS_LOG.info(log_tag + f"  To   : {msg_conf.get('receiver', '')} @ {msg_conf.get('recipient_bbs', '')}")
        BBS_LOG.info(log_tag + f"  MID  : {mid}")
        BBS_LOG.info(log_tag + f"  Topic: {msg_conf.get('subject')}")
        return mid

    def _init_scheduled_tasks(self):
        if hasattr(self._port_handler, 'init_AutoMail_tasks'):
            self._port_handler.init_AutoMail_tasks()

    def _reinit_scheduled_tasks(self):
        if hasattr(self._port_handler, 'reinit_AutoMail_tasks'):
            self._port_handler.reinit_AutoMail_tasks()

    ###################################
    # Mail Import system
    def _mail_import(self):
        self._add_tasker_q('_mail_import', prio=False)

    def _mail_import_task(self):
        """ the mail import file (doc/protokolle/bbs_mail_import.md): each mail stored, then queued; the file goes
            only when all are stored. A format error, a refused store or a mail not queued: a PN to the sysop """
        log_tag   = self._logTag + 'Mail Import Task> '
        refused = []

        def store(mail):
            # R66 Fund 4 (a): a valid BID this box does not know goes out with the mail (no duplicate in the net);
            # a known or invalid one: the mail is refused (into '.failed', the reason in the PN)
            bid = str(mail.get('bid') or '').strip().upper()
            what = f"{mail.get('receiver', '')} '{display_text(mail.get('subject', ''))[:30]}'"
            if bid and not (bid.isascii() and prop_bid_ok(bid)):
                refused.append(f"{what}: invalid BID {display_addr(bid)[:20]}")
                return 0
            if bid and self.is_bid_in_db(bid) != FWD_RESP_OK:
                refused.append(f"{what}: BID {bid} known")
                return 0
            mail['bid'] = bid
            # Fund 4 (A): an R: line at the start of the text names the sender BBS
            mail['sender_bbs'] = (origin_bbs(mail.get('msg', b''))
                                  or self._pms_cfg.get('user', '') + f".{self._pms_cfg.get('regio', '')}")
            if not self._import_r_block(mail, refused, log_tag):
                return 0
            BBS_LOG.info(log_tag + f"Import Mail: {format_number(mail.get('message_size', 0))} Bytes")
            BBS_LOG.info(log_tag + f"  From: {mail.get('sender', '')}")
            BBS_LOG.info(log_tag + f"  To  : {mail.get('receiver', '')} @ {mail.get('recipient_bbs', '')}")
            BBS_LOG.info(log_tag + f"  Subj: {display_text(mail.get('subject', ''))[:20]}..")
            BBS_LOG.info(log_tag + f"  Typ : {mail.get('message_type', '')}")
            BBS_LOG.info(log_tag + f"  BID : {mail.get('bid', '')}")
            mid = self.new_own_msg(mail, 'user')     # PRIO 90: a block of another PoPT in the file is replaced
            if mid and bid:
                self.note_rx_bid(bid, mid)      # known from now: a second copy (file, partner) is refused
            return mid

        taken = take_mail_import(store)
        not_queued = []
        try:
            self._mail_import_report(taken, refused, not_queued)
        finally:
            self._note_import(taken, not_queued)

    def _import_r_block(self, mail: dict, refused: list, log_tag: str) -> bool:
        """ KOORDINATION>BBS-151 (1), bbs_forward.md 3.15: the R: block at the start of the text goes into the header
            (the form of a received mail's header), cut from the text with one blank line after it. False (refused,
            the reason in `refused`): the own box is in the block (a loop) or nothing is left of the text. """
        from bbs.bbs_net_data import parse_r_line
        moved, rest, found = r_block(mail.get('msg', b''))
        what = f"{mail.get('receiver', '')} '{display_text(mail.get('subject', ''))[:30]}'"
        own = str(self._pms_cfg.get('user', '') or '').upper().split('-')[0]
        if own and any((parse_r_line(line) or ('',))[0] == own for line in found):
            BBS_LOG.warning(log_tag + f"{what}: own BBS {own} in the R: lines (a loop), refused")
            refused.append(f"{what}: own BBS in the R: lines")
            return False
        if found and not moved:
            BBS_LOG.info(log_tag + f"{what}: {len(found)} R: line(s) beyond the limits "
                                   f"({R_LINES_MAX} lines, {R_LINE_CHARS} characters, ASCII), left in the text")
            return True
        if not moved:
            return True
        if not rest.strip():
            BBS_LOG.warning(log_tag + f"{what}: no text after the R: lines, refused")
            refused.append(f"{what}: no text after the R: lines")
            return False
        mail['msg'] = rest
        mail['message_size'] = len(rest)
        mail['header'] = r_header(mail.get('subject', ''), moved, f"{mail.get('sender', '')}@{mail['sender_bbs']}",
                                  f"{mail.get('receiver', '')}@{mail.get('recipient_bbs', '')}")
        BBS_LOG.info(log_tag + f"{what}: {len(moved)} R: line(s) moved into the header")
        return True

    def _note_import(self, taken, not_queued):
        """ R66 (gap audit): the last import that did something, for the settings tab (bbs.import_state) """
        if not (taken.mails or taken.bad_file or taken.failed_file or taken.skipped):
            return
        self._import_last = dict(time=time.time(), stored=len(taken.mails), failed=int(taken.failed or 0),
                                 skipped=int(taken.skipped or 0), bad=bool(taken.bad_file),
                                 not_queued=len(not_queued))
        last = self._import_last          # PRIO 119 (b)
        self.note_event('import', '', f"stored {last['stored']}, failed {last['failed']}, skipped {last['skipped']}"
                                      f"{', file refused' if last['bad'] else ''}",
                        severity='warn' if last['failed'] or last['bad'] or last['not_queued'] else 'info')

    def import_state(self) -> dict:
        """ R66: the import folder (absolute, on this computer), the file name and the last import ({} none yet) """
        return import_state(getattr(self, '_import_last', None))

    def _mail_import_report(self, taken, refused, not_queued):
        if taken.bad_file:
            # L28: the file is kept, nothing of it imported; the sysop has to fix and put it back
            self.send_sysop_msg(spn('bbs_spn_t_import'), spn('bbs_spn_imp_bad', taken.error, taken.bad_file))
        # BBS hunt R65: a mail the DB refused (mid 0) is never queued; it stays in the '.failed' file
        not_queued.extend(mail['mid'] for mail in taken.mails
                          if not self.add_local_msg_to_fwd_by_id(mid=mail['mid'], bid=mail.get('bid', '')))
        if taken.failed_file or not_queued or taken.skipped:
            text = spn('bbs_spn_imp_head')
            if taken.failed_file and taken.whole:
                # R66 B12 (spec 4.3): the '.failed' could not be written, the whole file is kept - the stored mails
                # are in it too; put back, they are left out (BID, or as stored from this file while PoPT runs)
                # BBS-149 (spec M1): put back while PoPT runs, the stored ones are left out by themselves; only after
                # a restart they have to be removed by hand
                text += spn('bbs_spn_imp_whole', taken.failed, taken.failed_file, len(taken.mails))
                text += ''.join(spn('bbs_spn_imp_stored', mail['mid'], mail.get('receiver', ''),
                                    display_text(mail.get('subject', ''))[:30]) for mail in taken.mails)
                text += ''.join(spn('bbs_spn_imp_refused', why) for why in refused)
            elif taken.failed_file:
                text += spn('bbs_spn_imp_failed', taken.failed, taken.failed_file, len(taken.mails))
                text += ''.join(spn('bbs_spn_imp_refused', why) for why in refused)
            if taken.skipped:
                text += spn('bbs_spn_imp_skipped', taken.skipped)
            if not_queued:
                text += spn('bbs_spn_imp_not_queued', ', '.join(str(mid) for mid in not_queued))
            self.send_sysop_msg(spn('bbs_spn_t_import'), text)

    ###################################
    # Add Msg to system
    def add_local_msg_to_fwd_by_id(self, mid: int, fwd_bbs_call='', bid=''):
        """ bid: a fixed BID for a mail without one (system bulletin); else a new own BID """
        log_tag   = self._logTag + 'Forward Check - Local> '
        msg_fm_db = self._db.bbs_get_msg_fm_outTab_by_mid(mid)
        if not msg_fm_db:
            BBS_LOG.error(log_tag + 'No msg_fm_db')
            return False
        if msg_fm_db.get('header') and not msg_fm_db.get('path'):
            # BBS-151 (3.15): an imported mail with a moved R: block - its lines are the path (path check)
            msg_fm_db['path'] = header_r_lines(msg_fm_db['header'])
        self.swap_msg(msg_fm_db, transit=False)     # PRIO 185: before the header is built (To: from the fields)
        new_msg = build_msg_header(msg_fm_db, self._own_bbs_address, (lambda _mid, fixed=bid: fixed) if bid else self._new_own_bid)

        bid     = new_msg.get('bid_mid', '')
        msg_typ = new_msg.get('message_type', '')

        BBS_LOG.info(log_tag + f"Msg: {mid} - BID: {bid} - Typ: {msg_typ} - Flag: {new_msg.get('flag', '')}")
        BBS_LOG.debug(log_tag + f"Msg: {mid} - Header: {new_msg.get('header', '')}")
        if not msg_typ:
            BBS_LOG.error(log_tag + f'Msg: {mid} - BID: {bid} - Typ: {msg_typ} - No msg_typ')
            return False

        # Local CC-List
        self._check_cc_tab(new_msg)
        # Overwrite all FWD Settings.
        if fwd_bbs_call:
            new_msg['fwd_bbs_call'] = fwd_bbs_call
            if not self._db.bbs_insert_local_msg_to_fwd(new_msg):
                BBS_LOG.error(log_tag + f"Msg: {mid}: not stored for forward to {fwd_bbs_call}")
                return False
            self._build_new_fwd_Q()
            return True

        # Local BBS
        if self._is_fwd_local(msg=new_msg):
            new_msg = self._check_redir_hbbs(msg=new_msg)
            if self._is_fwd_local(msg=new_msg):
                if self._service_user_local(new_msg, log_tag, mid):
                    return False
                BBS_LOG.info(log_tag + f"Msg: {mid} is Local. No Forwarding needed")
                # CLEANUP>BBS-12: an empty text or a DB error stores nothing; the GUI must not close as if sent
                if not self._db.bbs_insert_msg_fm_fwd(msg_struc=new_msg):
                    BBS_LOG.error(log_tag + f"Msg: {mid}: local mail not stored")
                    return False
                self.note_rx_mail(new_msg)
                return True

        # Private Mails
        if msg_typ == 'P':
            # Forwarding BBS
            fwd_bbs_call = self._get_fwd_bbs_pn(msg=new_msg)
            if not fwd_bbs_call:
                # logger.error(self._logTag + "Error no BBS to FWD: add_msg_to_fwd_by_id PN")
                # BBS_LOG.error(log_tag + "Error no BBS to FWD: add_msg_to_fwd_by_id PN")
                if fwd_bbs_call is not None:
                    BBS_LOG.info(log_tag + f"Msg: {mid}: No BBS to FWD - PN")
                    self.send_sysop_msg(spn('bbs_spn_t_no_route'), spn('bbs_spn_no_route_short', mid, 'PN'))
                return False
            BBS_LOG.info(log_tag + f"Msg: {mid}  PN FWD to {fwd_bbs_call}")
            new_msg['fwd_bbs_call'] = fwd_bbs_call
            if not self._db.bbs_insert_local_msg_to_fwd(new_msg):
                BBS_LOG.error(log_tag + f"Msg: {mid}: PN not stored for forward to {fwd_bbs_call}")
                return False
            self._build_new_fwd_Q()
            return True

        # Bulletins
        if msg_typ == 'B':
            fwd_bbs_list: list = self._get_fwd_bbs_bl(msg=new_msg)
            if not fwd_bbs_list:
                self._bl_no_route(log_tag, mid, new_msg)
                return False
            BBS_LOG.info(log_tag + f"Msg: {mid}  BL FWD to {fwd_bbs_list}")
            self._db.bbs_insert_msg_fm_fwd(msg_struc=new_msg)
            failed = []
            for fwd_call in fwd_bbs_list:
                new_msg['fwd_bbs_call'] = fwd_call
                ret = self._db.bbs_insert_msg_to_fwd(new_msg)
                if not ret:
                    BBS_LOG.error(log_tag + f"Msg: {mid}: can't insert BL into FWD-Q ({fwd_call})")
                    failed.append(fwd_call)
            if failed:
                self._fwd_q_insert_failed(mid, new_msg.get('bid_mid', ''), 'B', failed)
            self._build_new_fwd_Q()
            return True

        BBS_LOG.error(log_tag + f"Error no BBS msgType: {msg_typ} - add_msg_to_fwd_by_id")
        return False

    BL_NO_ROUTE_MIDS_MAX = 50

    def _bl_no_route(self, log_tag: str, mid, msg: dict):
        """ R67 log levels (KOORDINATION go A3): no BL partner takes this own bulletin - a WARNING (throttled per
            distributor), the sysop PN once per distributor and day (bbs_bl_no_route, over a restart). The mid is
            noted so the callers do not log the same as an ERROR again. """
        from bbs.bbs_bl_no_route import NoRouteNotes, distributor
        key = distributor(msg)
        log_throttled(BBS_LOG, logging.WARNING, ('bbs_bl_no_route', key),
                      log_tag + f"Msg: {mid}: No BBS to FWD - BL @ {key}")
        mids = self.__dict__.setdefault('_bl_no_route_mids', [])
        mids.append(mid)
        del mids[:-self.BL_NO_ROUTE_MIDS_MAX]
        notes = self.__dict__.get('_bl_no_route_notes')
        if notes is None:
            from cfg.constant import CFG_bbs_data_path
            notes = self._bl_no_route_notes = NoRouteNotes(CFG_bbs_data_path)
        if notes.first_today(key):
            self.send_sysop_msg(spn('bbs_spn_t_no_route'), spn('bbs_spn_no_route_short', mid, f'BL @ {key}'))

    def _was_bl_no_route(self, mid) -> bool:
        return mid in self.__dict__.get('_bl_no_route_mids', ())

    def add_cli_msg_to_fwd_by_id(self, mid: int, cc_check=True):
        log_tag   = self._logTag + 'Forward Check - BOX-CLI> '
        msg_fm_db = self._db.bbs_get_msg_fm_outTab_by_mid(mid)
        if not msg_fm_db:
            BBS_LOG.error(log_tag + 'No msg_fm_db')
            return None
        new_msg     = build_msg_header(msg_fm_db, self._own_bbs_address, self._new_own_bid)

        bid         = new_msg.get('bid_mid', '')
        msg_typ     = new_msg.get('message_type', '')
        if not bid:
            BBS_LOG.error(log_tag + f'Msg: {mid} - no BID (BID table), not stored for forward')
            return None

        BBS_LOG.info( log_tag + f"Msg: {mid} - BID: {bid} - Typ: {msg_typ} - Flag: {new_msg.get('flag', '')}")
        BBS_LOG.debug(log_tag + f"Msg: {mid} - Header: {new_msg.get('header', '')}")
        if not msg_typ:
            BBS_LOG.error(log_tag + f'Msg: {mid} - BID: {bid} - Typ: {msg_typ} - No msg_typ')
            return None

        # Local CC-List
        if cc_check:
            self._check_cc_tab(new_msg)
        # Local BBS
        if self._is_fwd_local(msg=new_msg):
            new_msg = self._check_redir_hbbs(msg=new_msg)
            if self._is_fwd_local(msg=new_msg):
                if self._service_user_local(new_msg, log_tag, mid):
                    return None
                BBS_LOG.info(log_tag + f"Msg: {mid} is Local. No Forwarding needed")
                if not self._db.bbs_insert_msg_fm_fwd(msg_struc=new_msg):
                    BBS_LOG.error(log_tag + f"Msg: {mid}: local mail not stored")
                    return None
                self.note_rx_mail(new_msg)
                return bid, []

        # Private Mails
        if msg_typ == 'P':
            # Forwarding BBS
            fwd_bbs_call = self._get_fwd_bbs_pn(msg=new_msg)
            if not fwd_bbs_call:
                if fwd_bbs_call is not None:
                    BBS_LOG.info(log_tag + f"Msg: {mid}: No BBS to FWD - PN")
                    self.send_sysop_msg(spn('bbs_spn_t_no_route'), spn('bbs_spn_no_route_short', mid, 'PN'))
                return None
            BBS_LOG.info(log_tag + f"Msg: {mid}  PN FWD to {fwd_bbs_call}")
            new_msg['fwd_bbs_call'] = fwd_bbs_call
            if self._db.bbs_insert_local_msg_to_fwd(new_msg):
                #self._build_new_fwd_Q()
                return bid, [fwd_bbs_call]
            return None

        # Bulletins
        if msg_typ == 'B':
            fwd_bbs_list: list = self._get_fwd_bbs_bl(msg=new_msg)
            if not fwd_bbs_list:
                self._bl_no_route(log_tag, mid, new_msg)
                return None
            BBS_LOG.info(log_tag + f"Msg: {mid}  BL FWD to {fwd_bbs_list}")
            self._db.bbs_insert_msg_fm_fwd(msg_struc=new_msg)
            failed = []
            for fwd_call in fwd_bbs_list:
                new_msg['fwd_bbs_call'] = fwd_call
                ret = self._db.bbs_insert_msg_to_fwd(new_msg)
                if not ret:
                    BBS_LOG.error(log_tag + f"Msg: {mid}: can't insert BL into FWD-Q ({fwd_call})")
                    failed.append(fwd_call)
            if failed:
                self._fwd_q_insert_failed(mid, new_msg.get('bid_mid', ''), 'B', failed)
            #self._build_new_fwd_Q()
            return bid, fwd_bbs_list

        BBS_LOG.error(log_tag + f"Error no BBS msgType: {msg_typ} - add_msg_to_fwd_by_id")
        return None
    ###################################
    # Check FWD TX Q Task
    def _in_msg_fwd_check(self):
        self._add_tasker_q("_in_msg_fwd_check")

    def _in_msg_fwd_check_task(self):
        """ All 60 Secs. Check Incoming MSG to need forwarded.
            R48: the DB hands over all new mails at once (and marks them); they are routed in turns of
            TASK_BUDGET_S, the rest waits in memory and the task queues itself again. """
        backlog = self.__dict__.setdefault('_fwd_check_backlog', [])
        continued = bool(backlog)
        if not backlog:
            backlog.extend(self._db.bbs_get_msg_fwd_check() or ())
        log_tag   = self._logTag + 'Forward Check> '
        start = time.monotonic()
        while backlog:
            raw_msg = backlog.pop(0)
            try:
                self._fwd_check_one(raw_msg, log_tag)
            except Exception as ex:
                # one broken mail must not drop the rest of the backlog (it would never be checked again). The DB
                # marked it checked already: the sysop needs its MSGID for every such mail (H48-BBS-5), the
                # traceback only once per cause
                mid = raw_msg[0] if isinstance(raw_msg, (list, tuple)) and raw_msg else '?'
                BBS_LOG.error(log_tag + f'mail MSGID {mid} not routed for forward: {type(ex).__name__}: {ex}')
                log_throttled(logger, logging.ERROR, ('bbs_fwd_check_one', type(ex).__name__),
                              log_tag + f'mail MSGID {mid} not checked: {type(ex).__name__}: {ex}', exc_info=True)
            if backlog and time.monotonic() - start >= self.TASK_BUDGET_S:
                BBS_LOG.debug(log_tag + f'{len(backlog)} mails wait for the next turn')
                self._in_msg_fwd_check()
                return
        if continued:
            # the last turn of a split check: the queue build and the call follow at once, not with the next 60 s
            self._build_new_fwd_Q()
            self._check_new_port_tasks()
            self._exec_fwdQ()

    CLOSE_BACKLOG_S = 3.0

    def _finish_fwd_check_backlog(self) -> int:
        """ R48: at the end the mails still waiting from a split forward check are routed now (the DB marked
            them checked already: left over they would never be forwarded). Up to CLOSE_BACKLOG_S; what is left
            then is logged with its message IDs. -> mails left """
        backlog = self.__dict__.get('_fwd_check_backlog') or []
        log_tag = self._logTag + 'Forward Check> '
        start = time.monotonic()
        while backlog and time.monotonic() - start < self.CLOSE_BACKLOG_S:
            raw_msg = backlog.pop(0)
            try:
                self._fwd_check_one(raw_msg, log_tag)
            except Exception as ex:
                logger.error(log_tag + f'mail not checked at the end: {type(ex).__name__}: {ex}')
        if backlog:
            ids = ', '.join(str((row or ('?',))[0]) for row in backlog[:20])
            logger.error(log_tag + f'{len(backlog)} incoming mails not routed for forward at the end (MSGID {ids})')
        return len(backlog)

    def _fwd_check_one(self, raw_msg, log_tag: str):
        """ route one incoming mail into the forward queue (body of the old loop) """
        for raw_msg in (raw_msg,):          # one pass: the 'continue's of the old loop body end this mail
            if not raw_msg:
                BBS_LOG.error(log_tag + 'No msg')
                continue
            sender_bbs_call   = raw_msg[3].split('.')[0]
            receiver_bbs_call = raw_msg[5].split('.')[0]
            msg = {
                'mid':                  raw_msg[0],
                'bid_mid':              raw_msg[1],
                'sender':               raw_msg[2],
                'sender_bbs':           raw_msg[3],
                'sender_bbs_call':      sender_bbs_call,
                'receiver':             raw_msg[4],
                'recipient_bbs':        raw_msg[5],
                'recipient_bbs_call':   receiver_bbs_call,
                'message_size':         raw_msg[6],
                'subject':              raw_msg[7],
                'header':               raw_msg[8],
                'msg':                  raw_msg[9],
                'path':                 raw_msg[10],
                'time':                 raw_msg[11],
                'tx-time':              datetime.now().strftime(SQL_TIME_FORMAT),
                'utctime':              raw_msg[12],
                'flag':                 'E',
                'message_type':         raw_msg[15],
            }
            msg_id  = msg.get('mid', '')
            bid     = msg.get('bid_mid', '')
            msg_typ = msg.get('message_type', '')

            BBS_LOG.info(log_tag + f"Msg: {msg_id} - BID: {bid} - Typ: {msg.get('message_type', '')} - Flag: {msg.get('flag', '')}")
            BBS_LOG.debug(log_tag + f"Msg: {msg_id} - Header: {msg.get('header', '')}")
            if not msg_typ:
                BBS_LOG.error(log_tag + 'no msg_typ')
                continue

            # Local CC-List
            self._check_cc_tab(msg)

            # Local BBS
            if self._is_fwd_local(msg=msg):
                msg = self._check_redir_hbbs(msg=msg)
                if self._is_fwd_local(msg=msg):
                    BBS_LOG.info(log_tag + f"Msg: {msg_id} - {bid} is Local. No Forwarding needed")
                    continue

            msg = build_msg_header(msg, self._own_bbs_address)

            # Private Mails
            if msg_typ == 'P':
                # Forwarding BBS
                fwd_bbs_call = self._get_fwd_bbs_pn(msg=msg)
                if not fwd_bbs_call:
                    if fwd_bbs_call is not None:
                        # R67 log levels (A2): mostly a typing error of the address; the lookup logged why
                        BBS_LOG.warning(log_tag + f"Msg: {msg_id} - {bid}: No BBS to FWD - PN")
                        # S7: gated per delivering partner (a partner could flood the sysop)
                        self.gated_sysop_msg(
                            self._rx_partner(raw_msg[10], sender_bbs_call), 'no_route', spn('bbs_spn_t_no_route'),
                            spn('bbs_spn_no_route', msg_id, 'P', bid,
                                f"{msg.get('receiver', '')}@{msg.get('recipient_bbs', '')}", msg.get('subject', '')))
                    continue
                mid = self._db.bbs_insert_incoming_msg_to_fwd(msg)
                if not mid:
                    # CLEANUP>BBS-12 SOLL: without an out row the PN would never be forwarded, say so
                    BBS_LOG.error(log_tag + f"Msg: {msg_id} - {bid}: PN not taken into the out table")
                    self.send_sysop_msg(spn('bbs_spn_t_fwd_error'), spn('bbs_spn_pn_not_queued', msg_id, bid))
                    continue
                msg['fwd_bbs_call'] = fwd_bbs_call
                msg['mid'] = mid
                BBS_LOG.info(log_tag + f"Msg: {msg_id} - {bid}: PN FWD to {fwd_bbs_call} - MID: {mid}")
                if not self._db.bbs_insert_msg_to_fwd(msg):
                    BBS_LOG.error(log_tag + f"Msg: {msg_id} - {bid}: can't insert PN into FWD-Q ({fwd_bbs_call})")
                    self._fwd_q_insert_failed(msg_id, bid, 'P', [fwd_bbs_call])
                continue

            # Bulletins
            if msg_typ == 'B':
                fwd_bbs_list: list = self._get_fwd_bbs_bl(msg=msg)
                if not fwd_bbs_list:
                    BBS_LOG.info(log_tag + f"Msg: {msg_id} - {bid}: No BBS to FWD - BL")
                    #self.send_sysop_msg('NO ROUTE', log_tag + f"Msg: {msg_id} - {bid}: No BBS to FWD - BL")
                    continue
                BBS_LOG.info(log_tag + f"Msg: {msg_id} - {bid}: BL FWD to {fwd_bbs_list}")
                mid = self._db.bbs_insert_incoming_msg_to_fwd(msg)
                if not mid:
                    BBS_LOG.error(log_tag + f"Msg: {msg_id} - {bid}: BL not taken into the out table")
                    self._fwd_q_insert_failed(msg_id, bid, 'B', fwd_bbs_list)
                    continue
                msg['mid'] = mid
                failed = []
                for fwd_call in fwd_bbs_list:
                    msg['fwd_bbs_call'] = fwd_call
                    BBS_LOG.info(log_tag + f"Msg: {msg_id} - {bid}: BL FWD to {fwd_call} - MID: {mid}")
                    ret = self._db.bbs_insert_msg_to_fwd(msg)
                    if not ret:
                        BBS_LOG.error(log_tag + f"Msg: {msg_id} - {bid}: can't insert BL into FWD-Q ({fwd_call})")
                        failed.append(fwd_call)
                if failed:
                    self._fwd_q_insert_failed(msg_id, bid, 'B', failed)
                continue
            BBS_LOG.error(log_tag + f"Error no BBS msgType: {msg_typ}")

    def _fwd_q_insert_failed(self, msg_id, bid: str, typ: str, calls: list):
        """ L8 (Lücken-Audit R42 T2): a mail that did not get into the FWD-Q is never forwarded: tell the sysop,
            like the parallel case 'PN not queued for forward' (CLEANUP>BBS-12) """
        self.send_sysop_msg(spn('bbs_spn_t_fwd_error'),
                            spn('bbs_spn_not_queued', msg_id, typ, bid, ', '.join(str(c) for c in calls)))

    ################
    def del_bbs_fwdQ(self, bbs_call: str):
        if bbs_call not in self._fwd_BBS_q:
            BBS_LOG.debug(f"Error bbs_call not in self._fwd_BBS_q: {bbs_call}")
            return
        self._fwd_BBS_q[bbs_call]['bbs_fwd_q']      = {}
        self._fwd_BBS_q[bbs_call]['bbs_fwd_next_q'] = []
        self._build_new_fwd_Q()

    def _build_new_fwd_Q(self):
        self._add_tasker_q('_build_new_fwd_Q')

    def _b1_ready(self):
        """ encoder thread: a background B1 encoding is done. Queue it and look for a call right away - a call
            waiting for it (_b1_pending) would else start only with the next 60 s check (TESTBBS>BBS-56) """
        self._build_new_fwd_Q()
        self._check_new_port_tasks()

    def _bin_encoder_obj(self) -> BinEncoder:
        enc = self.__dict__.get('_bin_encoder')
        if enc is None:
            enc = self._bin_encoder = BinEncoder(
                on_ready=self._b1_ready,
                encode=lambda content, title: encode_fa_header(mail_content=content, title=title))
        return enc

    def _bin_encode(self, bid: str, title: str, content: bytes):
        return self._bin_encoder_obj().get(bid, title, content)

    def _note_gone_partners(self, gone: dict, log_tag: str):
        """ mails in the forward queue of a partner that is no longer entered (KOORDINATION r50, TestBBS-112 b).
            Before: one ERROR per mail every minute. Now once per partner and run a WARNING and a sysop PN, after that
            DEBUG only (memory: the note comes again after a restart, while the mails still wait). """
        noted = self.__dict__.setdefault('_gone_partner_noted', set())
        for call, count in sorted(gone.items()):
            if call in noted:
                BBS_LOG.debug(log_tag + f"No BBS FWD-Q-CFG for: {call} ({count} mails waiting, noted)")
                continue
            noted.add(call)
            BBS_LOG.warning(log_tag + f"{count} mails wait for {call}, which is no forward partner any more")
            try:
                self.send_sysop_msg(topic=spn('bbs_spn_t_removed', call), msg=spn('bbs_spn_removed', count, call))
            except Exception as ex:         # the note must never stop the queue build
                BBS_LOG.warning(log_tag + f"sysop PN for {call}: {ex!r}")
        for call in [c for c in noted if c not in gone]:
            noted.discard(call)             # nothing waits any more: a later case is noted again

    def _build_new_fwd_Q_task(self):
        """
        Get active Fwd-Msg fm DB and prepare them for BBS-FWD-Q (self._fwd_cfg[bbs_call])
        """
        log_tag = self._logTag + 'Build FWD-Q> '
        self._bin_encoder_obj().begin_round()     # Umstiegstest MD2BBS: B1 at once only within SYNC_BUDGET_S
        db_fwd_q: list = self._db.pms_get_active_fwd_q()
        bid_list       = [x[1] for x in db_fwd_q]
        out_msg_list   = self._db.bbs_get_outMsg_by_BID(bid_list)
        if len(db_fwd_q) != len(out_msg_list):
            # Expected while the same BID is queued for several partners (F15)
            BBS_LOG.debug(log_tag + f"FWD-Q entries ({len(db_fwd_q)}) != out msgs ({len(out_msg_list)})")
            BBS_LOG.debug(log_tag + f"  bid_list    : {', '.join(bid_list)}")
            BBS_LOG.debug(log_tag + f"  out_msg_list: {', '.join([x[0] for x in out_msg_list])}")

        msg_tab = {}
        for x in out_msg_list:
            msg_tab[x[0]] = x
        if msg_tab:
            BBS_LOG.debug(log_tag + f"msg_tab.keys()  : {msg_tab.keys()}")
        new_fwd_id_s   = []
        gone_partners  = {}         # KOORDINATION r50 (TestBBS-112 b): call -> mails waiting for a removed partner
        for fwd_task in db_fwd_q:
            fwd_id          = fwd_task[0]
            bid             = fwd_task[1]
            fwd_bbs_call    = fwd_task[9]
            flag            = fwd_task[13]
            fwd_cfg         = self._fwd_cfg.get(fwd_bbs_call, {})
            fwd_bbs         = fwd_cfg.get('dest_call', '')
            bbs_fwd_q_cfg   = self._fwd_BBS_q.get(fwd_bbs_call, {})
            bbs_fwd_q       = bbs_fwd_q_cfg.get('bbs_fwd_q', {})
            out_msg         = msg_tab.get(bid, [])
            if not out_msg:
                BBS_LOG.error(log_tag + "Msg not found in DB Out-Tab")
                BBS_LOG.error(log_tag + f"  q_bid  : {bid}")
                BBS_LOG.error(log_tag + f"  msg_tab.K: {', '.join(list(msg_tab.keys()))}")
                BBS_LOG.error(log_tag + f"  skipping BID: {bid}") # TODO Delete/Mark BID in db.fwd_q_tab
                continue
            if not bbs_fwd_q_cfg and fwd_cfg:
                # O7 (TestBBS 118): the partner is entered, only its queue entry is missing (entered or changed
                # while the reinit waits, start): create it, the mail goes on as usual - no ERROR, no PN
                BBS_LOG.debug(log_tag + f"queue vars for {fwd_bbs_call} created")
                bbs_fwd_q_cfg = self._fwd_BBS_q[fwd_bbs_call] = self._new_fwd_q_vars(fwd_bbs_call)
                bbs_fwd_q     = bbs_fwd_q_cfg['bbs_fwd_q']
            if not bbs_fwd_q_cfg:
                if partner_key(self._fwd_cfg, fwd_bbs_call)[0] is None:
                    gone_partners[fwd_bbs_call] = gone_partners.get(fwd_bbs_call, 0) + 1     # really not entered
                else:
                    BBS_LOG.debug(log_tag + f"{fwd_bbs_call}: queued under another key than its partner entry")
                continue
            if not fwd_bbs:
                BBS_LOG.error(log_tag + f"Error FWD-CFG ID for ({bid})")
                for k, val in fwd_cfg.items():
                    BBS_LOG.error(log_tag + f"fwd_cfg ({k}): {val}")
                continue
            if not fwd_cfg:
                BBS_LOG.warning(log_tag + f"No Forward Config for {fwd_bbs_call}")
                BBS_LOG.warning(log_tag + f"  skipping BID: {bid}")  # TODO Delete/Mark BID in db.fwd_q_tab
                continue
            if bid in bbs_fwd_q:
                if bbs_fwd_q.get(bid, {}).get('flag', '') == 'SW':
                    bbs_fwd_q[bid]['flag'] = flag
                    try:
                        bbs_fwd_q[bid]['trys'] = int(fwd_task[14]) + 1
                    except ValueError:
                        bbs_fwd_q[bid]['trys'] = 1
                    BBS_LOG.debug(log_tag + f"BID ({bid}) try to send again ({fwd_bbs_call})BBS-FWD-Q")
                    if fwd_id not in new_fwd_id_s:
                        new_fwd_id_s.append(fwd_id)
                    continue
                BBS_LOG.debug(log_tag + f"BID ({bid}) already in ({fwd_bbs_call})BBS-FWD-Q")
                continue

            msg_sub: str = out_msg[1]
            msg_header   = out_msg[2]
            msg_raw      = out_msg[3]

            bin_mode     = False
            eol = find_eol(msg_header)
            msg_header   = msg_header.replace(subject_to_bytes(msg_sub) + eol, b'')
            # GCV-68: the text with CR line ends (BBS-311) - an old mail stored with LF goes out like a new one
            mail_content = join_fwd_header_text(msg_header, to_cr(msg_raw))
            # ^Z on a line of its own (<CR>^Z<CR>, OpenBCM/MBL expect it; R22d N3)
            eom_sep      = b'' if mail_content.endswith((CR, LF)) else CR
            # F-R2: a text line '/EX...' or a ^Z would end the mail at the partner (binary is not affected)
            text_msg     = (subject_to_bytes(msg_sub) + CR + LF +
                            guard_text_eom(mail_content) + eom_sep + CNTRL_Z + CR)

            if self._pms_cfg.get('bin_mode', True):
                # Bin Mode
                bin_mode = True
                # comp_msg = bytes(encode_fa_header(mail_content=msg_raw, title=msg_sub))
                # TESTBBS #8: CR LF on every line, OpenBCM splits the unpacked mail at LF only
                # TESTBBS>BBS-45 F1: a long mail is encoded once, off the main thread; queued when ready
                comp_msg = self._bin_encode(bid, msg_sub, crlf_lines(mail_content))
                if comp_msg is None:
                    BBS_LOG.debug(log_tag + f"BID ({bid}) B1 encoding in background, queued when ready")
                    # TESTBBS>BBS-52/53 B2: a new call waits for this mail (_b1_pending)
                    bbs_fwd_q_cfg.setdefault('b1_wait', {}).setdefault(bid, time.time())
                    continue
            else:
                comp_msg = text_msg
            to_send_len = len(comp_msg)
            try:
                comp_ratio  = len(text_msg) / to_send_len
            except ZeroDivisionError:
                comp_ratio = 0

            try:
                msg_size = int(fwd_task[10])
            except ValueError:
                msg_size = len(msg_raw)

            try:
                trys = int(fwd_task[14])
            except ValueError:
                trys = 0

            from_call   = fwd_task[3]
            to_call     = fwd_task[6]
            to_bbs      = fwd_task[7]
            to_bbs_call = fwd_task[8]
            typ         = fwd_task[12]
            fwd_header  = build_fwd_proposal(typ, from_call, to_bbs, to_bbs_call, to_call, bid, msg_size)
            msg_to_fwd = dict(
                fwd_id=         fwd_id,
                bid=            bid,
                mid=            fwd_task[2],
                from_call=      from_call,
                from_bbs=       fwd_task[4],
                from_bbs_call=  fwd_task[5],
                to_call=        to_call,
                to_bbs=         to_bbs,
                to_bbs_call=    to_bbs_call,
                fwd_bbs_call=   fwd_task[9],
                msg_size=       msg_size,
                bytes_to_send=  int(to_send_len),
                comp_rate    =  comp_ratio,
                q_subject=      fwd_task[11],
                typ=            typ,
                flag=           flag,
                trys=           trys,
                tx_time=        fwd_task[15],
                # fwd_cfg=        fwd_cfg,
                msg_subject=    msg_sub,
                comp_msg=       comp_msg,
                text_msg=       text_msg,
                bin_mode=       bin_mode,
                fwd_header=     fwd_header,
            )
            BBS_LOG.info(log_tag + f"Add Msg to FWD-Q for: {msg_to_fwd.get('fwd_bbs_call', '')}")
            BBS_LOG.info(log_tag + f"  From   : {msg_to_fwd.get('from_call', '')}@{msg_to_fwd.get('from_bbs', '')}")
            BBS_LOG.info(log_tag + f"  To     : {msg_to_fwd.get('to_call', '')}@{msg_to_fwd.get('to_bbs', '')}")
            BBS_LOG.info(log_tag + f"  BID    : {msg_to_fwd.get('bid', '')}")
            BBS_LOG.info(log_tag + f"  Typ    : {msg_to_fwd.get('typ', '')}")
            BBS_LOG.info(log_tag + f"  toSend : {to_send_len} Bytes")
            BBS_LOG.info(log_tag + f"  CompRat: {comp_ratio:.2f}:1")
            BBS_LOG.info(log_tag + f"  BinMode: {bin_mode}")
            BBS_LOG.info(log_tag + f"  Try's  : {msg_to_fwd.get('trys', '')}")
            BBS_LOG.info(log_tag + f"  LastTry: {msg_to_fwd.get('tx_time', '')}")
            BBS_LOG.debug(log_tag + f"  Subj.  : {msg_to_fwd.get('q_subject', '')[:30]}")
            BBS_LOG.debug(log_tag + f"  FWD-ID : {msg_to_fwd.get('fwd_id', '')}")
            BBS_LOG.debug(log_tag + f"  FWD_HEA: {fwd_header}")
            BBS_LOG.debug(log_tag + f"  Flag   : {msg_to_fwd.get('flag', '')}")  # F
            BBS_LOG.debug(log_tag + f"  Size   : {msg_to_fwd.get('msg_size', '')} Bytes")
            BBS_LOG.debug(log_tag + f"  MID    : {msg_to_fwd.get('mid', '')}")

            bbs_fwd_q[bid] = msg_to_fwd
            self.__dict__.setdefault('_fwd_q_seen', {}).setdefault(fwd_id, time.time())
            bbs_fwd_q_cfg.get('b1_wait', {}).pop(bid, None)
            if fwd_id not in new_fwd_id_s:
                new_fwd_id_s.append(fwd_id)

        self._note_gone_partners(gone_partners, log_tag)
        self._b1_wait_prune(db_fwd_q)
        seen = self.__dict__.get('_fwd_q_seen')
        if seen:            # PRIO 87: only the entries still active in the DB keep their first sight
            active = {task[0] for task in db_fwd_q}
            for gone in [key for key in seen if key not in active]:
                seen.pop(gone, None)
        if new_fwd_id_s:
            # Set Flag in DB
            BBS_LOG.debug(log_tag + f"DB set_fwd_q_fwdActive")
            self._db.bbs_set_fwd_q_fwdActive(fwd_id_list=new_fwd_id_s)

    def _fwd_port_tasks(self):
        self._add_tasker_q('_fwd_port_tasks')

    def _fwd_port_task(self):
        # Check Block Timer
        for fwd_port_id, fwd_port_vars in self._fwd_ports.items():
            fwd_port_cfg = self._port_cfg(fwd_port_id)
            # Reset Port Block Timer
            if ((fwd_port_cfg.get('block_time', 30) * 60) <
                    (time.time() - fwd_port_vars.get('block_timer', time.time()))):
                self._reset_port_block(fwd_port_id)

        #######################################
        # Debugging
        """
        for bbs_call, bbs_q_cfg in self._fwd_BBS_q.items():
            if  bbs_q_cfg.get('bbs_fwd_q', {}):
                BBS_LOG.debug(f"BBS-FWD-Q ({bbs_call})")
                BBS_LOG.debug(f"  BID's: ({', '.join(list(bbs_q_cfg.get('bbs_fwd_q', {}).keys()))})")
            if bbs_q_cfg.get('bbs_fwd_next_q', {}):
                BBS_LOG.debug(f"BBS-FWD-NEXT-Q ({bbs_call})")
                BBS_LOG.debug(f"  BID's: ({', '.join(bbs_q_cfg.get('bbs_fwd_next_q', []))})")
            if bbs_q_cfg.get('bbs_fwd_byte_c', 0):
                BBS_LOG.debug(f"BBS-Byte-C ({bbs_call})")
                BBS_LOG.debug(f"  BBS-Byte-C - total: {round((bbs_q_cfg.get('bbs_fwd_byte_c', 1) / 1024), 1)} kB")
            if bbs_q_cfg.get('bbs_fwd_error_c', 0):
                BBS_LOG.debug(f"BBS-Error-C ({bbs_call})")
                BBS_LOG.debug(f"  BBS-Error-C: {(bbs_q_cfg.get('bbs_fwd_error_c', 0))}")
            try:
                timeout = round(((bbs_q_cfg.get('bbs_fwd_timeout', 0) - time.time()) / 60), 1)
            except ZeroDivisionError:
                timeout = 0
            if timeout > 0:
                BBS_LOG.debug(f"BBS-Timeout ({bbs_call})")
                BBS_LOG.debug(f"  BBS-Timeout: {timeout} Min")
        for port_id, fwd_port in self._fwd_ports.items():
            BBS_LOG.debug(f"BBS-FWD-Port ({port_id})")
            BBS_LOG.debug(f"  Block-C: {fwd_port.get('block_byte_c', -1)}")
            BBS_LOG.debug(f"  Block-T: {int((time.time() - fwd_port.get('block_timer', 0)) / 60)} min")
        """

    def _check_new_port_tasks(self):
        self._add_tasker_q('_check_new_port_tasks')

    def _check_new_port_task(self):
        log_tag = self._logTag + "Check new Port-Tasks> "
        updated = []
        for bbs_call, fwd_q_vars in self._fwd_BBS_q.items():
            fwd_cfg         = self._fwd_cfg.get(bbs_call, {})
            port_id         = fwd_cfg.get('port_id', -1)
            bbs_fwd_q       = fwd_q_vars.get('bbs_fwd_q', {})
            next_q          = fwd_q_vars.get('bbs_fwd_next_q', [])
            # bbs_fwd_error_c = fwd_q_vars.get('bbs_fwd_error_c', 0)
            bbs_fwd_timeout = fwd_q_vars.get('bbs_fwd_timeout', 0)
            #print(f"check - {(bbs_fwd_timeout - time.time()) / 60}")
            #print(f"check - {bbs_fwd_timeout} - {time.time()}")
            if self._is_block_limit(port_id):
                BBS_LOG.debug(log_tag + f"Block limit Port {port_id}.. Skipping.")
                continue
            if self._st().is_blocked(bbs_call):
                continue
            if bbs_fwd_timeout > time.time():
                # Timeout Check ..
                #BBS_LOG.debug(log_tag + f"{bbs_call} wait for Timeout. Skipping.")
                #BBS_LOG.debug(
                #    log_tag + f"  {bbs_call} Timeout: {int(((self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_timeout', -1)) - time.time()) / 60)} Min.")
                continue
            if self._is_bbs_connected(bbs_call):
                BBS_LOG.debug(log_tag + f"{bbs_call} is connected.. Skipping.")
                self.set_bbs_timeout(bbs_call)
                continue
            if bbs_fwd_q and not fwd_window.conn_open(fwd_cfg):
                self._note_window_wait(bbs_call)     # Block A: mails wait for the call window
                continue
            self._release_closed_next_q(bbs_call, bbs_fwd_q, next_q)   # Block A: no call for a stale next queue
            if not next_q and self._b1_pending(bbs_call, fwd_q_vars):
                continue
            # Updating Next Q
            if all((
                not next_q,
                bbs_fwd_q,
                not bbs_call in updated,
            )):
                next_q = self._process_bbs_next_fwd_q(bbs_call)
            if not next_q:
                # BBS_LOG.debug(log_tag + f"{bbs_call} No new Tasks.. Skipping.")
                continue
            p_tasks = self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', [])
            if bbs_call not in p_tasks:
                p_tasks.append(bbs_call)
                updated.append(bbs_call)
                BBS_LOG.debug(log_tag + f"{bbs_call} added to FWD-Port Tasks.")
                BBS_LOG.debug(log_tag + f"  {self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', [])}")

            self._fwd_ports[port_id]['block_fwd_tasks'] = p_tasks

    B1_WAIT_S = 120         # longest wait of a call for a mail in the B1 encoder (62 kB: ~6 s on a small box)

    def _b1_pending(self, bbs_call: str, fwd_q_vars: dict) -> bool:
        """ TESTBBS>BBS-52/53 B2: since the B1 encoding of a long mail runs in the background (F1) the call to the
            partner started before the mail was queued. The first block went without it (a PN despite 'PN before
            bulletins'), and after that block the send limit ended the session with FF: the mail missed the call
            altogether and waited for the next one. A new call waits for such a mail, at most B1_WAIT_S (a mail
            gone from the queue in the meantime is not waited for longer). """
        wait = fwd_q_vars.get('b1_wait') or {}
        if not wait:
            return False
        now = time.time()
        # R68 J1: an entry over its time stays (expired) until the mail is queued or leaves the queue
        # (_b1_wait_prune) - deleted here, the next queue build put it back with a new time and the call waited
        # B1_WAIT_S again and again
        waiting = [b for b, since in wait.items() if now - since <= self.B1_WAIT_S]
        if waiting:
            BBS_LOG.debug(self._logTag + f"{bbs_call}: call waits for the B1 encoding of {', '.join(waiting)}")
        return bool(waiting)

    def _b1_wait_prune(self, db_fwd_q):
        """ R68 J1: the waits of mails no longer in the forward queue of their partner go (queue build) """
        active = {}
        for task in db_fwd_q:
            active.setdefault(task[9], set()).add(task[1])
        for call, q_vars in self._fwd_BBS_q.items():
            wait = q_vars.get('b1_wait') if isinstance(q_vars, dict) else None
            if wait:
                for bid in [b for b in wait if b not in active.get(call, ())]:
                    del wait[bid]

    def _process_bbs_next_fwd_q(self, bbs_call: str):
        log_tag         = self._logTag + f'Process BBS-FWD-Next-Q({bbs_call})> '
        bbs_fwd_q_cfg   = self._fwd_BBS_q.get(bbs_call, {})
        if not bbs_fwd_q_cfg:
            BBS_LOG.error(log_tag + "No bbs_fwd_q_cfg")
            return []
        bbs_fwd_q       = bbs_fwd_q_cfg.get('bbs_fwd_q',      {})
        if not bbs_fwd_q:
            BBS_LOG.debug(log_tag + "No Msg in BBS-FWD-Q")
            return []
        bbs_fwd_next_q  = bbs_fwd_q_cfg.get('bbs_fwd_next_q', [])
        self._release_closed_next_q(bbs_call, bbs_fwd_q, bbs_fwd_next_q)
        # FIXME: Single Batch FWD (Non Feat-Flag "F" F6FBB Batch)
        if len(bbs_fwd_next_q) >= 5:
            if len(bbs_fwd_next_q) == 5:
                # Good Girl
                BBS_LOG.debug(log_tag + "Next-Q full")
                return bbs_fwd_next_q
            # Bad Girl
            BBS_LOG.warning(log_tag + f"Next-Q len > 5: len({len(bbs_fwd_next_q)})")
            return bbs_fwd_next_q[:5]
        fwd_cfg         = self._fwd_cfg.get(bbs_call, {})
        fwd_port_id     = fwd_cfg.get('port_id', -1)
        if fwd_port_id == -1:
            BBS_LOG.error(log_tag + "No Port-ID or no fwd_cfg")
            return []
        fwd_ports       = self._fwd_ports.get(fwd_port_id, {})


        # Block limit reached
        # block_b_c  = fwd_ports.get('block_byte_c', 0)
        # send_limit = fwd_port_cfg.get('send_limit', 1) * 1024
        if self._is_block_limit(fwd_port_id):
            BBS_LOG.debug(log_tag + f"Block-limit Port({fwd_port_id}) reached: {fwd_ports.get('block_byte_c', 0)} bytes")
            # TESTBBS>BBS-46 F2: the mails already queued (their bytes made the limit) still go out. With [] the
            # call made for them only sent FF; a mail over send_limit (1 kB from the factory) waited for the reset.
            return bbs_fwd_next_q[:5]

        pn_bid_s = []
        bl_bid_s = []
        now = time.time()
        closed = {t for t in ('P', 'B') if not fwd_window.type_open(fwd_cfg, t, now)}   # Block A: per type
        waiting = False
        for bid, msg_to_fwd in bbs_fwd_q.items():
            typ  = msg_to_fwd.get('typ', '')
            flag = msg_to_fwd.get('flag', 'F')
            if flag not in ['F', 'S=']:
                continue
            if typ in closed:
                waiting = True
                continue
            if typ == 'P':
                pn_bid_s.append(bid)
            elif typ == 'B':
                bl_bid_s.append(bid)
        if waiting:
            self._note_window_wait(bbs_call, now)
        else:
            self._window_wait_done(bbs_call)

        # PN-Prio FWD
        if fwd_cfg.get('pn_prio', True):
            for bid in pn_bid_s + bl_bid_s:
                msg_to_fwd = bbs_fwd_q.get(bid, {})
                if not msg_to_fwd:
                    BBS_LOG.error(log_tag + "PN-Prio: No msg_to_fwd")
                    continue
                msg_to_fwd['flag'] = '$'
                bytes_to_send = msg_to_fwd.get('bytes_to_send', 0)
                bbs_fwd_next_q.append(bid)
                self._fwd_ports[fwd_port_id]['block_byte_c'] += bytes_to_send
                if self._is_block_limit(fwd_port_id):
                    BBS_LOG.debug(log_tag + f"PN-Prio Block limit")
                    # Block Limit
                    break
                if len(bbs_fwd_next_q) == 5: # FIXME: Single Batch FWD (Non Feat-Flag "F" F6FBB Batch)
                    # Next-Q full
                    BBS_LOG.debug(log_tag + f"PN-Prio next-q full")
                    break
            if bbs_fwd_next_q:
                BBS_LOG.debug(
                    log_tag + f"PN-Prio next-q: {self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_next_q', [])}")
            return bbs_fwd_next_q

        for bid, msg_to_fwd in bbs_fwd_q.items():
            if not msg_to_fwd:
                BBS_LOG.error(log_tag + "No msg_to_fwd")
                continue
            bytes_to_send = msg_to_fwd.get('bytes_to_send', 0)
            flag          = msg_to_fwd.get('flag', 'F')
            # R42 BBS hunt: 'S=' (partner said '=' / sent when PoPT stopped, released at start) goes again like
            # with pn_prio; with pn_prio off only 'F' went and such a mail stayed in the queue for good
            if flag not in ('F', 'S='):
                continue
            if msg_to_fwd.get('typ', '') in closed:
                continue                            # Block A: outside the window of its type
            msg_to_fwd['flag'] = '$'
            bbs_fwd_next_q.append(bid)
            self._fwd_ports[fwd_port_id]['block_byte_c'] += bytes_to_send
            if self._is_block_limit(fwd_port_id):
                BBS_LOG.debug(log_tag + f"Block limit")
                # Block Limit
                break
            if len(bbs_fwd_next_q) == 5: # FIXME: Single Batch FWD (Non Feat-Flag "F" F6FBB Batch)
                # Next-Q full
                BBS_LOG.debug(log_tag + f"next-q full")
                break

        if bbs_fwd_next_q:
            BBS_LOG.debug(
                log_tag + f"next-q: {self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_next_q', [])}")
        return bbs_fwd_next_q

    def _set_bbs_byte_c(self, bbs_call: str, bid: str):
        log_tag = self._logTag + f"Set BBS Byte C - BBS:({bbs_call}) - BID:({bid})> "
        if bbs_call not in self._fwd_BBS_q:
            BBS_LOG.error(log_tag + f"bbs_call not in ..")
            return False
        if bid not in self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}):
            BBS_LOG.error(log_tag + f"bid not in ..")
            return False
        flag = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {}).get('flag', '')
        if flag in ['S+', 'H']:
            # Mail Bytes
            bytes_send = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {}).get('bytes_to_send', 0)
            msg_len    = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {}).get('msg_size', 0)
            self._fwd_BBS_q[bbs_call]['bbs_fwd_byte_c'] += bytes_send
            self.set_bbs_statistic(bbs_call, 'mail_bytes_tx', msg_len)
            # Mail Counter by Typ
            typ = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {}).get('typ', '')
            if typ == 'B':
                self.set_bbs_statistic(bbs_call, 'mail_bl_tx', 1)
            elif typ == 'P':
                self.set_bbs_statistic(bbs_call, 'mail_pn_tx', 1)
        # Mail Counter by Flag
        if flag == 'S-':
            self.count_opt_statistic(bbs_call, 'mail_tx_no')       # partner has it already
        if flag == 'H':
            self.set_bbs_statistic(bbs_call, 'mail_tx_hold', 1)
        elif flag == 'R':
            self.set_bbs_statistic(bbs_call, 'mail_tx_rej', 1)
        elif flag in ['EE', 'EO', 'EL']:
            self.set_bbs_statistic(bbs_call, 'mail_tx_error', 1)
            #self._fwd_BBS_q[bbs_call]['bbs_fwd_error_c'] += 1

        return True

    def set_bbs_timeout(self, bbs_call: str):
        log_tag = self._logTag + "Set BBS-TO> "
        if bbs_call not in self._fwd_BBS_q:
            BBS_LOG.error(log_tag + f"{bbs_call} not in  self._fwd_BBS_q")
            return
        if bbs_call not in self._fwd_cfg:
            BBS_LOG.error(log_tag + f"{bbs_call} not in  self._fwd_cfg")
            return
        self._fwd_BBS_q[bbs_call]['bbs_fwd_timeout'] = time.time() + (self._fwd_cfg.get(bbs_call,{}).get('t_o_next_conn', 30) * 60)
        BBS_LOG.debug(
            log_tag + f"New Timeout({bbs_call}): {int(((self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_timeout', -1)) - time.time()) / 60)} Min.")

    def reset_bbs_timeout_fnc(self, bbs_call: str):
        if bbs_call not in self._fwd_BBS_q:
            BBS_LOG.error(self._logTag + f"reset_bbs_timeout_fnc> bbs_call:{bbs_call} not in self._fwd_BBS_q")
            return
        self._fwd_BBS_q[bbs_call]['bbs_fwd_timeout'] = time.time()
        self._check_msg2fwd()

    def _port_cfg(self, port_id) -> dict:
        """ the saved fwd_port_cfg entry of the port, else the factory values for its kind: radio 1 kB per 3 min,
            an IP link (AXIP, Telnet, ...; cfg.port_kind incl. the 'is radio' switch) without send limit (R43) """
        entry = self._fwd_port_cfg.get(port_id)
        if entry:
            return entry
        return getNew_BBS_Port_cfg(port_kind(POPT_CFG.get_port_CFG_fm_id(port_id)))

    # Block
    def _is_block_limit(self, port_id: int):
        fwd_port_cfg = self._port_cfg(port_id)
        send_limit   = fwd_port_cfg.get('send_limit', 1)
        if send_limit:
            send_limit = send_limit  * 1024
        if not port_id in self._fwd_ports:
            return True
        if self._fwd_ports[port_id].get('block_byte_c', 0) > send_limit and send_limit:
            # BBS_LOG.debug(self._logTag + f"Block limit reached Port({port_id}): {self._fwd_ports[port_id].get('block_byte_c', 0)} Bytes")
            # BBS_LOG.debug(self._logTag + f"  Block-T: {int((time.time() - self._fwd_ports[port_id].get('block_timer', 0)) / 60)} min")
            return True
        return False

    def _release_closed_next_q(self, bbs_call: str, bbs_fwd_q: dict, next_q: list):
        """ Block A: a next queue built while a type window was open must not be offered once it closed (a failed
            call keeps the next queue): its mails go back to the queue ('F') with their bytes. Called where a new
            proposal round starts, never while one is open. """
        fwd_cfg = self._fwd_cfg.get(bbs_call, {})
        now = time.time()
        closed = {t for t in ('P', 'B') if not fwd_window.type_open(fwd_cfg, t, now)}
        if not closed or not next_q:
            return
        for bid in [b for b in next_q if (bbs_fwd_q.get(b) or {}).get('typ', '') in closed]:
            self._sub_block_c(bbs_call, bid)
            bbs_fwd_q[bid]['flag'] = 'F'
            next_q.remove(bid)

    def _sub_block_c(self, bbs_call: str, bid: str):
        log_tag = self._logTag + f"Sub Block Byte C - BBS:({bbs_call}) - BID:({bid})> "
        port_id = self._fwd_cfg.get(bbs_call, {}).get('port_id', -1)
        if port_id not in self._fwd_ports:
            BBS_LOG.error(log_tag + f"No cfg for {bbs_call}")
            return
        if bbs_call not in self._fwd_BBS_q:
            BBS_LOG.error(log_tag + f"bbs_call not in self._fwd_BBS_q")
            return
        if bid not in self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}):
            BBS_LOG.error(log_tag + f"bid not in ..")
            return
        bytes_send = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {}).get('bytes_to_send', 0)
        self._fwd_ports[port_id]['block_byte_c'] = max(0, (self._fwd_ports[port_id]['block_byte_c'] - int(bytes_send)))

    def reset_port_block_fnc(self, port_id: int):
        if port_id not in self._fwd_ports:
            BBS_LOG.error(self._logTag + f"reset_port_block_fnc> Port:{port_id} not in self._fwd_ports")
            return
        self._reset_port_block(port_id)
        self._check_msg2fwd()

    def _reset_port_block(self, port_id: int):
        if port_id not in self._fwd_ports:
            BBS_LOG.error(self._logTag + f"_reset_port_block> Port:{port_id} not in self._fwd_ports")
            return
        # BBS_LOG.debug(self._logTag + "Block Reset")
        # BBS_LOG.debug(self._logTag + f"  port        : {port_id}")
        # BBS_LOG.debug(self._logTag + f"  block_byte_c: {self._fwd_ports[port_id]['block_byte_c']}")
        # BBS_LOG.debug(self._logTag + f"  block_timer : {int((time.time() - self._fwd_ports[port_id].get('block_timer', 0)) / 60)}")
        self._fwd_ports[port_id]['block_timer']     = time.time()
        self._fwd_ports[port_id]['block_byte_c']    = 0
    # FWD-Q
    def fwd_refused(self, bid: str, fwd_id: str, partner: str) -> dict:
        """ a partner refused our proposal (FS 'R' / W0RLI 'R'): the sysop PN, and for a PN one automatic reroute
            (PRIO 154 T3, bbs_forward.md 3.8.1, bbs/bbs_fwd_reroute.py). The row is acked 'R' by the caller. """
        from bbs import bbs_fwd_reroute
        return bbs_fwd_reroute.refused(self, bid, fwd_id, partner)

    def ack_next_fwd_q(self, fwd_id: str , flag: str):
        log_tag = self._logTag + f'ACK BBS-FWD-Next-Q({fwd_id})> '
        if flag != 'SW':
            self.__dict__.get('_fwd_later_c', {}).pop(fwd_id, None)    # R83: an answer other than later ends the count
            self.__dict__.get('_fwd_later_before', {}).pop(fwd_id, None)
        res     = self._db.bbs_ack_fwdQ_by_FWD_ID(fwd_id, flag)
        if not res:
            BBS_LOG.error(log_tag + f"No result fm DB for fwd_id: {fwd_id} - res: {res}")
            return
        try:
            bid, bbs_call = res[0]
        except (ValueError, IndexError) as e:
            BBS_LOG.error(log_tag + f"{e} - fwd_id: {fwd_id} - res: {res}")
            return

        if not all((bid, bbs_call)):
            BBS_LOG.error(log_tag + f"No bid or bbs_call - bid: {bid} - bbs_call: {bbs_call}")
            return
        bbs_fwd_q_cfg = self._fwd_BBS_q.get(bbs_call, {})
        if not bbs_fwd_q_cfg:
            BBS_LOG.error(log_tag + "No bbs_fwd_q_cfg")
            return
        bbs_fwd_q = bbs_fwd_q_cfg.get('bbs_fwd_q', {})
        if not bbs_fwd_q:
            BBS_LOG.debug(log_tag + "No Msg in BBS-FWD-Q")
            return
        bbs_fwd_next_q = bbs_fwd_q_cfg.get('bbs_fwd_next_q', [])
        if bid in bbs_fwd_q and bid not in bbs_fwd_next_q:
            # O5: already acknowledged (another session to this partner had the same BID); the DB has the flag
            BBS_LOG.info(log_tag + f"BID({bid}) already acknowledged, flag {flag} noted in the DB")
            return
        if any((
            bid not in bbs_fwd_q,
            bid not in bbs_fwd_next_q
        )):
            BBS_LOG.error(log_tag + f"BID({bid}) not in bbs_fwd_q or bbs_fwd_next_q")
            BBS_LOG.error(log_tag + f"  bbs_fwd_q: {bbs_fwd_q}")
            BBS_LOG.error(log_tag + f"  bbs_fwd_next_q: {bbs_fwd_next_q}")
            return
        bbs_fwd_q[bid]['flag'] = flag
        self._set_bbs_byte_c(bbs_call, bid)
        if not flag in ['S+', 'H']:
            self._sub_block_c(bbs_call, bid)

        bbs_fwd_next_q.remove(bid)
        # self._process_bbs_next_fwd_q(bbs_call)
        return

    def ack_fwd_q(self):
        to_ack_flags = ['S+', 'S-', 'H', 'R', 'EE', 'EO', 'EL']
        prio_flag    = 'S+'
        all_bid_s = {}
        for bbs_call, bbs_q_cfg in self._fwd_BBS_q.items():
            bbs_q = bbs_q_cfg.get('bbs_fwd_q', {})
            for bid, msg2fwd in bbs_q.items():
                msg_flag = msg2fwd.get('flag', '')
                flag     = all_bid_s.get(bid, '')
                if msg_flag in to_ack_flags:
                    if flag == prio_flag:
                        continue
                    all_bid_s[bid] = msg_flag

        for bid, bid_flag in all_bid_s.items():
            BBS_LOG.debug(f"ack_fwd_q> BID: {bid} - Flag: {bid_flag}")
            self._db.bbs_ack_outMsg_by_BID(bid, bid_flag)
        self._prune_done_fwd_q(to_ack_flags)

    FWD_Q_PENDING = PENDING_FLAGS             # still to send (SW: the partner said later); one list with the status

    def _prune_done_fwd_q(self, done_flags):
        """ Long run (R38): a sent or refused mail left its entry - with the whole mail - in the queue until
            restart, and every ack wrote all of them again. Acked in the DB now: drop it, but only when no
            partner has the BID still open, so S+ keeps winning over a later S- in ack_fwd_q. """
        open_bids = set()
        for q_cfg in self._fwd_BBS_q.values():
            for bid, entry in (q_cfg.get('bbs_fwd_q') or {}).items():
                if (entry or {}).get('flag', 'F') in self.FWD_Q_PENDING:
                    open_bids.add(bid)
        for q_cfg in self._fwd_BBS_q.values():
            queue = q_cfg.get('bbs_fwd_q') or {}
            next_q = q_cfg.get('bbs_fwd_next_q') or []
            done = [bid for bid, entry in queue.items()
                    if (entry or {}).get('flag', '') in done_flags and bid not in open_bids and bid not in next_q]
            for bid in done:
                del queue[bid]
            if done:
                q_cfg['bbs_fwd_done_c'] = q_cfg.get('bbs_fwd_done_c', 0) + len(done)

    def _exec_fwdQ(self):
        self._add_tasker_q('_exec_fwdQ')

    def _exec_fwdQ_task(self):
        log_tag = self._logTag + 'Exec FWD-Q> '

        if not self.is_fwd_enabled():
            return                                  # paused by the switch: no new outgoing session
        if not self.outgoing_calls_on():
            return                                  # A-F2: main switch 'outgoing calls' off, tasks stay
        for port_id, fwd_port in self._fwd_ports.items():
            if self.is_fwd_stopping(port_id):
                continue
            fwd_port_cfg       = self._port_cfg(port_id)
            conn_limit: int    = fwd_port_cfg.get('conn_limit', 1)
            port_tasks: list   = fwd_port.get('block_fwd_tasks', [])
            port_conn_c        = len(self._get_port_connections(port_id))
            if self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', []):
                BBS_LOG.debug(log_tag + f"Port: {port_id}")
                BBS_LOG.debug(log_tag + f"  Old-Tasks: {self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', [])}")

            for to_bbs_call in list(port_tasks):
                if port_conn_c >= conn_limit:
                    BBS_LOG.debug(log_tag + f"Port{port_id} connect limit: {port_conn_c} >= {conn_limit}")
                    continue
                bbs_fwd_q_vars  = self._fwd_BBS_q.get(to_bbs_call, {})
                fwd_bbs_cfg     = self._fwd_cfg.get(to_bbs_call, {})
                bbs_fwd_error_c = bbs_fwd_q_vars.get('bbs_fwd_error_c', 0)
                bbs_fwd_timeout = bbs_fwd_q_vars.get('bbs_fwd_timeout', 0)
                noConnect       = fwd_bbs_cfg.get('noConnect', False)
                #print(f"exec - {(bbs_fwd_timeout - time.time()) / 60}")
                #print(f"exec - {bbs_fwd_timeout} - {time.time()}")

                if self._is_bbs_connected(to_bbs_call):
                    self.set_bbs_timeout(to_bbs_call)
                    BBS_LOG.info(log_tag + f"{to_bbs_call} is already connected.")
                    continue
                if bbs_fwd_timeout > time.time():
                    # Timeout Check ..
                    BBS_LOG.debug(log_tag + f"{to_bbs_call} wait for BBS-Timeout.")
                    continue
                if self._autoconn_running(to_bbs_call):
                    # KOORDINATION>BBS-83: the connect (script, node) of this partner still runs: no new start, no
                    # 'connect failed' (before: ERROR 'fwd_conn Error' and an error count each timeout)
                    BBS_LOG.debug(log_tag + f"{to_bbs_call} connect still running.")
                    continue
                if self._st().is_blocked(to_bbs_call):
                    BBS_LOG.debug(log_tag + f"{to_bbs_call} forward blocked by the sysop.")
                    continue
                if _fwd_backoff_held(to_bbs_call):
                    # KOORDINATION>BBS-204: the connect script failed in a row, the next try waits (R63 b); before,
                    # mail in the queue started a new try after every BBS timeout (5 min) past the backoff
                    BBS_LOG.debug(log_tag + f"{to_bbs_call} connect script failed, next try after the backoff.")
                    continue
                if noConnect:
                    BBS_LOG.debug(log_tag + f"{to_bbs_call} no outgoing connect. Skipping.")
                    continue
                if not fwd_window.conn_open(fwd_bbs_cfg):
                    # Block A: no call outside the partner's call window; the task stays, mails stay queued
                    self._note_window_wait(to_bbs_call)
                    continue
                # port_id = fwd_bbs_cfg.get('port_id'),
                # own_call    = fwd_bbs_cfg.get('own_call'),
                # dest_call   = fwd_bbs_cfg.get('dest_call'),
                via_calls = fwd_bbs_cfg.get('via_calls'),
                axip_add  = fwd_bbs_cfg.get('axip_add'),
                fwd_conn  = self.start_autoFwd(to_bbs_call)
                self.set_bbs_timeout(to_bbs_call)
                if not fwd_conn:
                    bbs_fwd_error_c += 1
                    self.note_fwd_error(to_bbs_call, 'connect failed')
                    self.count_opt_statistic(to_bbs_call, 'connect_fail')
                    BBS_LOG.error(log_tag + f"fwd_conn Error: {to_bbs_call}")
                    continue
                BBS_LOG.info(log_tag + f"Next Fwd to: {to_bbs_call}")
                BBS_LOG.info(log_tag + f"  Port     : {port_id}")
                BBS_LOG.info(log_tag + f"  via      : {via_calls}")
                BBS_LOG.info(log_tag + f"  AXIP-Addr: {axip_add}")
                port_tasks.remove(to_bbs_call)
                port_conn_c += 1

            if self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', []):
                BBS_LOG.debug(log_tag + f"Port: {port_id}")
                BBS_LOG.debug(log_tag + f"  New-Tasks: {self._fwd_ports.get(port_id, {}).get('block_fwd_tasks', [])}")

    def _is_bbs_connected(self, bbs_call: str):
        for bbs_conn in self._fwd_connections:
            if bbs_call == bbs_conn.get_dest_bbs_call():
                return True
        return False

    def _autoconn_running(self, bbs_call: str) -> bool:
        """ an AutoConnTask (connect, script, over the own node) of this partner still runs in the scheduler: until
            it ends (at the latest after t_o_dead_conn) the scheduler refuses each new start (max_conn/fwd_running) """
        try:
            tasker = self._port_handler.get_scheduled_tasker()
        except Exception:               # no scheduler (tests, shutdown): nothing runs
            return False
        running = getattr(tasker, 'auto_connections', None) or {}
        dest = str(self._fwd_cfg.get(bbs_call, {}).get('dest_call') or bbs_call)
        return any(str(k) in (dest, bbs_call) for k in list(running))

    def _get_port_connections(self, port_id: int):
        ret = []
        for bbs_conn in self._fwd_connections:
            if port_id == bbs_conn.get_port_id():
                ret.append(bbs_conn.get_dest_bbs_call())
        return ret

    ###################################
    # CFG Stuff
    def _set_pms_home_bbs(self):
        # Used in guiBBS_newMSG
        self._own_bbs_address = f"{self._pms_cfg.get('user', '')}.{self._pms_cfg.get('regio', '')}"
        home_bbs = []
        for h_bbs_k, h_bbs_cfg in self._fwd_cfg.items():
            h_bbs_cfg: dict
            regio = h_bbs_cfg.get('regio', '')
            if regio:
                home_bbs.append((h_bbs_k + '.' + regio))
        self._pms_cfg['home_bbs'] = home_bbs

    def _set_pms_fwd_schedule(self):
        #if not self._pms_cfg.get('auto_conn', True):
        #    return False
        for h_bbs_k, cfg in self._fwd_cfg.items():
            sched_cfg           = {}
            revers_fwd          = cfg.get('reverseFWD', False)
            # Block A S0: the partner has no key 'auto_conn' (it was always True); its switch is noConnect
            outgoing_fwd        = not cfg.get('noConnect', False) and self.outgoing_calls_on()
            if all((revers_fwd, outgoing_fwd)):
                sched_cfg       = fwd_window.with_conn_window(cfg.get('scheduler_cfg', {}), cfg)
            self._port_handler.insert_SchedTask(sched_cfg, self._autoconn_cfg(cfg))

    def _autoconn_cfg(self, cfg: dict) -> dict:
        """ The one task conf of a forward partner. The scheduler finds a task by comparing this dict
            (start_scheduler_Task_manual: task[1] == conf), so schedule, start_autoFwd and start_man_autoFwd
            must build it the same way (TESTWACHE>BBS-11 H48-BBS-1). """
        return {
            'task_typ':     TASK_TYP_FWD,
            'max_conn':     int(self._pms_cfg.get('single_auto_conn', True)),
            'port_id':      cfg.get('port_id'),
            'own_call':     self._pms_cfg.get('user', ''),
            'dest_call':    cfg.get('dest_call'),
            'via_calls':    cfg.get('via_calls'),
            'axip_add':     cfg.get('axip_add'),
            'conn_script':  cfg.get('conn_script', []),
            'via_node':     bool(cfg.get('fwd_via_node', False)),
            # KOORDINATION>BBS-84: 'C <dest> <port>' to the own node only with this switch (default off: the node
            # routes itself and may take NET/ROM L4)
            'node_port':    bool(cfg.get('fwd_node_port', False)),
        }

    def _del_all_pms_fwd_schedule(self):
        """
        for h_bbs_k, cfg in self._fwd_cfg.items():
            if cfg:
                autoconn_cfg = {
                    'task_typ':     TASK_TYP_FWD,
                    'max_conn':     int(self._pms_cfg.get('single_auto_conn', True)),
                    'port_id':      cfg.get('port_id'),
                    'own_call':     self._pms_cfg.get('user', ''),
                    'dest_call':    cfg.get('dest_call'),
                    'via_calls':    cfg.get('via_calls'),
                    'axip_add':     cfg.get('axip_add'),
                    'conn_script':  cfg.get('conn_script', []),
                }
        """
        self._port_handler.del_SchedTask_by_typ(TASK_TYP_FWD)

    ###################################
    def init_tx_fwd(self, ax25_conn):
        if self.is_fwd_stopping(getattr(ax25_conn, 'port_id', None)):
            BBS_LOG.info(self._logTag + f"init_tx_fwd: forward is stopping (J3), no new session")
            return None
        if not self.is_fwd_enabled():
            BBS_LOG.info(self._logTag + "init_tx_fwd: forward paused (switch), no new session")
            return None
        dest = str(getattr(ax25_conn, 'to_call_str', '') or '').upper().split('-')[0]
        if dest and dest not in self._fwd_cfg and self._is_own_station(dest):
            # KOORDINATION>BBS-243 b (live 2.127.97): the link ends at one of our own stations (the own node) - one
            # line, no forward session and no error chain (No fwd_cfg / End-Conn / Set BBS-TO)
            BBS_LOG.warning(self._logTag + f"init_tx_fwd: forward to the own station {dest} refused")
            return None
        bbs_conn = BBSConnection(self, ax25_conn, tx=True)
        if bbs_conn.e:
            return None
        self._fwd_connections.append(bbs_conn)
        self._update_fwd_alarm()
        return bbs_conn

    @staticmethod
    def _is_own_station(base_call: str) -> bool:
        """ base call of a station of this PoPT (station configs, port station calls, the node call) """
        try:
            from core.routing.config import get_own_calls, resolve_node_call
            from core.routing.local_link import node_routing_cfg
            calls = set(get_own_calls(POPT_CFG))
            calls.add(resolve_node_call(POPT_CFG, node_routing_cfg(POPT_CFG)))
        except Exception as ex:     # noqa: BLE001 - unknown: the forward session decides as before
            log_throttled(logger, logging.WARNING, ('bbs_own_station', type(ex).__name__),
                          f'BBS: own stations not readable ({type(ex).__name__})')
            return False
        return base_call in {str(c).upper().split('-')[0] for c in calls if c}

    ###################################
    # Man. FWD when already connected
    def init_rev_fwd_conn(self, ax25_conn):
        if self.is_fwd_stopping(getattr(ax25_conn, 'port_id', None)):
            BBS_LOG.info(self._logTag + f"init_rev_fwd_conn: forward is stopping (J3), no new session")
            return None
        if not self.is_fwd_enabled():
            BBS_LOG.info(self._logTag + "init_rev_fwd_conn: forward paused (switch), no new session")
            return None
        if ax25_conn.cli.stat_identifier is None:
            logger.error("No ax25_conn.cli.stat_identifier")
            return None
        # if ax25_conn.cli.stat_identifier.bbs_rev_fwd_cmd
        conn = BBSConnection(self, ax25_conn)
        if conn.e:
            return None
        self._fwd_connections.append(conn)
        self._update_fwd_alarm()
        return conn

    def init_fwd_conn(self, ax25_conn):
        if self.is_fwd_stopping(getattr(ax25_conn, 'port_id', None)):
            BBS_LOG.info(self._logTag + f"init_fwd_conn: forward is stopping (J3), no new session")
            return None
        # Incoming forward only from the partner with the exact call and way (rights review L7)
        cfg = partner_cfg(self._fwd_cfg, getattr(ax25_conn, 'to_call_str', ''))
        reason = why_not_partner(cfg, ax25_conn)
        if reason:
            hint = sysop_hint(cfg, ax25_conn, reason) if cfg else ''      # what the partner entry lacks (R47)
            BBS_LOG.warning(self._logTag + f"init_fwd_conn: {getattr(ax25_conn, 'to_call_str', '')} "
                                           f"is no forward partner ({reason})" + (f" - {hint}" if hint else ''))
            return None
        if ssid_ignored(cfg, ax25_conn):
            # BBS-76 (user): digis and nodes change the SSID; the log names the one that came
            BBS_LOG.info(self._logTag + f"init_fwd_conn: {getattr(ax25_conn, 'to_call_str', '')} accepted as forward "
                                        f"partner {cfg.get('dest_call', '')} (way {conn_way(ax25_conn)}), SSID "
                                        f"not checked")
        if axip_without_address(cfg, ax25_conn):
            # N148: accepted without an address check; the sysop sees it for every session
            # TESTBBS-112 O4: over the own node the local link proves only that the node's caller is this call;
            # the caller came to the node over AXIP and its call is still not checked by an address
            way = ('over the local link of the node, at the node over AXIP' if conn_way(ax25_conn) == WAY_LOCAL
                   else 'over AXIP')
            if str(cfg.get('sf_pw_type', 'OFF') or 'OFF').upper() == 'OFF':
                # KOORDINATION>BBS-148: a WARNING once per partner, way and config while PoPT runs, then debug
                level = logging.WARNING if self._first_open_note(cfg, way) else logging.DEBUG
                BBS_LOG.log(level, self._logTag + f"init_fwd_conn: {getattr(ax25_conn, 'to_call_str', '')} accepted "
                                                  f"as forward partner {way} without address and without password, "
                                                  f"call not checked by address")
            else:
                BBS_LOG.info(self._logTag + f"init_fwd_conn: {getattr(ax25_conn, 'to_call_str', '')} {way} "
                                            f"without address, the forward password is checked")
        conn = BBSConnection(self, ax25_conn, tx=False)
        conn.connection_rx(ax25_conn.rx_buf_last_data)
        if conn.e:
            return None
        self.note_fwd_reach(cfg.get('dest_call', ''), True, _REACH_WAY.get(conn_way(ax25_conn), 'r'))   # PRIO 158
        self._fwd_connections.append(conn)
        self._update_fwd_alarm()
        return conn

    OPEN_NOTES_MAX = 500        # partner/way/config keys kept (a config change makes a new one)

    def _first_open_note(self, cfg: dict, way: str) -> bool:
        """ True the first time this partner over this way with this config is accepted without address and
            password (since the start): the sysop sees it once, not at every session (live log) """
        try:
            key = (str(cfg.get('dest_call', '')).upper(), way, repr(sorted((str(k), repr(v)) for k, v in cfg.items())))
        except Exception:       # noqa: BLE001  never stops a session; then it is said every time, as before
            return True
        seen = getattr(self, '_open_notes', None)
        if seen is None:
            seen = self._open_notes = set()
        if key in seen:
            return False
        if len(seen) >= self.OPEN_NOTES_MAX:
            seen.clear()
        seen.add(key)
        return True

    def end_fwd_conn(self, bbs_conn):
        logTag = self._logTag + "End FWD-Conn > "
        if bbs_conn in self._fwd_connections:
            # Leave the list first: an error in the cleanup must not keep the FWD icon on (bug report)
            self._fwd_connections.remove(bbs_conn)
            self._update_fwd_alarm()
            try:
                self._st().session_end(bbs_conn.get_dest_bbs_call(), getattr(bbs_conn, '_created', 0.0),
                                       rx=getattr(bbs_conn, '_rx_total', 0), tx=getattr(bbs_conn, '_tx_total', 0))
            except Exception as ex:
                logger.debug(logTag + f'status: {ex!r}')
            try:
                fwd_header_bids = bbs_conn.get_fwd_header()
                bbs_call        = bbs_conn.get_dest_bbs_call()
                # Cleanup Global FWD Headers
                for bid in fwd_header_bids:
                    if not self.delete_incoming_fwd_bid(bid):
                        BBS_LOG.error(logTag + f'Error, delete_incoming_fwd_bid() - {bbs_call} - BID: {bid}')
            except Exception as ex:
                logger.error(logTag + f'BID cleanup failed: {ex!r}')
            self._check_msg2fwd()
            return True
        self._update_fwd_alarm()
        return False

    def _update_fwd_alarm(self):
        """ FWD icon on while a forward session is in the list, off with the last one. Kept here for
            every way a session starts or ends (incoming, outgoing, reverse, abort, stop_fwd); sent
            only on a change. """
        state = bool(self._fwd_connections)
        if state == getattr(self, '_fwd_alarm_state', None):
            return
        self._fwd_alarm_state = state
        try:
            self._port_handler.api.set_pmsFwdAlarm(state)
        except Exception as ex:
            logger.error(self._logTag + f'set_pmsFwdAlarm failed: {ex!r}')

    def _prune_dead_fwd_conns(self):
        """ Sessions that cannot run any more (closed, or their link no longer points to them) leave
            the list without a disconnect: the link may already be gone or be in use for other things. """
        for bbs_conn in list(self._fwd_connections):
            try:
                dead = bbs_conn.is_dead()
            except Exception:
                dead = True
            if not dead:
                continue
            try:
                BBS_LOG.warning(self._logTag + f'Removing dead forward session {bbs_conn.get_dest_bbs_call()}')
                bbs_conn.abandon()
            except Exception as ex:
                logger.error(self._logTag + f'abandon forward session: {ex!r}')
            if bbs_conn in self._fwd_connections:
                self.end_fwd_conn(bbs_conn)
        self._update_fwd_alarm()

    ###################################
    # Auto FWD
    def start_autoFwd(self, fwd_bbs: str, force: bool = False, probe: bool = False):
        """ force: a start by the sysop (fwd_now), also outside the partner's call window (Block A).
            probe: the weekly reachability probe (PRIO 158) - passes the call window only """
        fwd_bbs_cfg = self._fwd_cfg.get(fwd_bbs, {})
        if not fwd_bbs_cfg:
            BBS_LOG.error(f"AutoFWD start: No cfg for {fwd_bbs}")
            return None
        if not force and not self.outgoing_calls_on():
            BBS_LOG.info(self._logTag + f"AutoFWD start: {fwd_bbs}: outgoing calls switched off, no connect")
            return None
        if not force and not probe and not fwd_window.conn_open(fwd_bbs_cfg):
            BBS_LOG.info(self._logTag + f"AutoFWD start: {fwd_bbs} outside its call window, no connect")
            return None
        if not force and _fwd_backoff_held(fwd_bbs):
            # KOORDINATION>BBS-204: no automatic way past the backoff; the sysop's start (force) goes
            BBS_LOG.info(self._logTag + f"AutoFWD start: {fwd_bbs}: connect script failed, next try after the "
                                        f"backoff")
            return None
        return self._port_handler.start_SchedTask_man(self._autoconn_cfg(fwd_bbs_cfg))

    def fwd_slot_wanted(self, call) -> bool:
        """ B38 (D5, bbs_forward.md 3.14.1): a planned call of this partner (the scheduler's slot and its catch-up)
            goes on - always, unless the partner has fwd_only_queue and no PN / bulletin waits in its queue. The
            sysop's start (fwd_now) never asks this. Unknown partner: True (the old way decides) """
        from bbs.fwd_route_data import QUEUE_OPEN
        base = str(call or '').upper().split('-')[0]
        pcfg = self._fwd_cfg.get(base)
        if not isinstance(pcfg, dict):
            pcfg = next((c for c in self._fwd_cfg.values() if isinstance(c, dict)
                         and str(c.get('dest_call') or '').upper().split('-')[0] == base), None)
        if not isinstance(pcfg, dict) or pcfg.get('fwd_only_queue') is not True:
            return True
        q_vars = (self._fwd_BBS_q or {}).get(base) or {}
        return any(isinstance(e, dict) and str(e.get('flag', 'F')) in QUEUE_OPEN
                   for e in dict(q_vars.get('bbs_fwd_q') or {}).values())

    def start_man_autoFwd(self):
        """
        if not self._pms_cfg.get('auto_conn', True):
            return
        """
        if time.time() < self._new_man_FWD_wait_t:
            return
        self._new_man_FWD_wait_t = time.time() + 10
        for fwd_bbs_call, fwd_bbs_cfg in self._fwd_cfg.items():
            # H48-BBS-4: a partner without outgoing connect is never called (also not by 'all partners')
            if fwd_bbs_cfg and not fwd_bbs_cfg.get('noConnect', False):
                self._port_handler.start_SchedTask_man(self._autoconn_cfg(fwd_bbs_cfg))

    ####################################
    # Incoming FWD Headers
    # R66 hunt (c): the BIDs being received are compared in upper case, as the BID table (db_bbs_bid._bid_text):
    # two partners offering '123_MD2BBS' and '123_md2bbs' at the same time both got '+', the mail was stored twice
    @staticmethod
    def _incoming_key(bid) -> str:
        return str(bid or '').strip().upper()

    def get_incoming_fwd_bids(self):
        """ the BIDs being received now, upper case """
        return self._incoming_fwd_bids

    def is_incoming_fwd_bid(self, bid) -> bool:
        return self._incoming_key(bid) in self._incoming_fwd_bids

    def insert_incoming_fwd_bid(self, bid: str):
        key = self._incoming_key(bid)
        if not key or key in self._incoming_fwd_bids:
            return False
        self._incoming_fwd_bids.append(key)
        return True

    def delete_incoming_fwd_bid(self, bid: str):
        key = self._incoming_key(bid)
        if key not in self._incoming_fwd_bids:
            return False
        self._incoming_fwd_bids.remove(key)
        return True

    ########################################################################
    #
    def new_msg(self, msg_struc: dict):
        clean_address_fields(msg_struc)         # R74: no 'TEST ' rubric from any way in (an old auto-mail task)
        msg_struc['message_size'] = int(len(msg_struc['msg']))
        return self._db.bbs_insert_new_msg(msg_struc)

    def new_own_msg(self, msg_struc: dict, kind: str = 'user', enc: str = ''):
        """ PRIO 90: a mail made at this station (message center send, box CLI, webmail, import, automatic mails):
            new_msg with the mail footer (bbs_footer_out). Never for copies, received or passing mails, drafts,
            templates, 7PLUS parts - those keep new_msg. A footer that the store refuses: stored without it, one
            log line (a mail is never lost for its footer, spec 5.1). """
        from bbs import bbs_footer_out
        plain = msg_struc.get('msg', b'')
        try:
            msg_struc['msg'] = bbs_footer_out.with_footer(plain, kind=kind, typ=msg_struc.get('message_type', 'P'),
                                                          enc=enc)
        except Exception as ex:     # noqa: BLE001  the footer never stops a mail
            log_throttled(BBS_LOG, logging.ERROR, 'mail_footer_build', self._logTag + f'Mail footer: {ex!r}')
            msg_struc['msg'] = plain
        mid = self.new_msg(msg_struc)
        if not mid and msg_struc['msg'] is not plain:
            log_throttled(BBS_LOG, logging.WARNING, 'mail_footer_store',
                          self._logTag + 'Mail footer: not stored with the footer, stored without it')
            msg_struc['msg'] = plain
            mid = self.new_msg(msg_struc)
        return mid

    ########################################################################
    # Routing
    # LOCAL ####################################################
    def _is_fwd_local(self, msg: dict):
        log_tag = self._logTag + 'Forward Lookup LOCAL> '
        mid             = msg.get('mid', 0)
        msg_typ         = msg.get('message_type', 'P')
        recv_call       = msg.get('receiver', '')
        recv_bbs        = msg.get('recipient_bbs', '')
        recv_bbs_call   = msg.get('recipient_bbs_call', '')
        # CFGs
        local_theme     = self._pms_cfg.get('local_theme', [])
        local_dist      = [self._pms_cfg.get('user', '')] + self._pms_cfg.get('local_dist', [])
        local_user      = list(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP))
        # local_user     += ['SYSOP']     # TODO Swap
        # TODO local_user     += list(user_db.bla......)
        BBS_LOG.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs}")

        if msg_typ == 'B':
            if not recv_bbs_call:
                BBS_LOG.debug(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs} - IS Local - No Distributor")
                return True
            if recv_bbs_call in local_dist:
                BBS_LOG.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs} - IS Local - Local Distributor")
                return True
            if recv_call in local_theme:
                BBS_LOG.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs} - IS Local - Local Theme")
                return True
            return False


        if not recv_bbs_call:
            BBS_LOG.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs} - IS Local - No Distributor BBS")
            return True
        if recv_bbs_call in local_dist:
            BBS_LOG.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs} - IS Local - Local Distributor")
            return True
        if recv_call in local_user:
            BBS_LOG.info(log_tag + f"Msg: {mid}  - {recv_call}@{recv_bbs} - IS Local - Local User")
            return True
        return False

    def _path_and_heard(self, msg: dict) -> list:
        """ Calls on the R: path, plus the stations a passively heard mail was taken from (R37): those have it
            already, like a BBS on the path. """
        path_list = get_pathlist_fm_header(msg.get('path', []))
        try:
            heard = heard_calls(self._db.bbs_get_in_marks(msg.get('bid_mid', '')))
        except Exception as ex:
            BBS_LOG.error(self._logTag + f"Passive marks of {msg.get('bid_mid', '')}: {ex!r}")
            heard = []
        return path_list + [c for c in heard if c not in path_list]

    # PN #######################################################
    BALANCE_MAX = 8         # 58d: partners compared at most

    def _get_fwd_bbs_pn(self, msg: dict, skip=(), trace=None):
        """ Partner for a private mail. 58d stage 2 (off by default): is the first hit a partner with
            'fwd_balance_pn', the other hits with it are collected and the fastest one that is not down wins.
            A direct partner (the target BBS itself) always wins; partners without the switch keep first-hit.
            trace: a list for route_why (BBS-86): every partner looked at with its reason, the log quiet.
            A7 3.8.3 b: a partner with a no-route block for this recipient is skipped. """
        if self.__dict__.get('_noroute_blocks') is not None or self.__dict__.get('_service_persist'):
            from bbs.bbs_noroute_react import blocked_for
            blocked = blocked_for(self, msg)
            if blocked:
                skip = tuple(sorted(set(skip) | blocked))
        first = self._pn_lookup(msg, skip, trace)
        if not first or first == msg.get('recipient_bbs_call', '') \
                or not (self._fwd_cfg.get(first) or {}).get('fwd_balance_pn', False):
            return first
        cands, seen = [first], set(skip) | {first}
        self._route_changes_on = False      # 3.16: only the first lookup is the mail's route
        try:
            while len(cands) < self.BALANCE_MAX:
                nxt = self._pn_lookup(msg, seen, None if trace is None else [])
                if not nxt:
                    break
                seen.add(nxt)
                if (self._fwd_cfg.get(nxt) or {}).get('fwd_balance_pn', False):
                    cands.append(nxt)
        finally:
            self._route_changes_on = True
        best = self._pick_balanced(cands, quiet=trace is not None)
        if trace is not None:
            rw.balance(trace, best, cands)
        return best

    BALANCE_MOVE_MAX = 20   # 58d: moves per run at most

    def _pn_balance_move_task(self):
        """ 58d stage 2: a PN waiting for a partner with 'fwd_balance_pn' that is down for fwd_balance_fail_h
            hours goes to the best other partner with the switch (_get_fwd_bbs_pn without the old one). The PN
            stays in exactly one queue: the entry leaves the memory queue first, then the old partner must have
            no forward session, then one DB UPDATE (bbs_fwd_q_move) hands the row over; if that does not happen
            the entry goes back unchanged. Never for a direct partner (the target BBS itself). """
        status = self._st()
        hours = self._balance_hours()
        moved = 0
        for old, q_vars in list(self._fwd_BBS_q.items()):
            if not (self._fwd_cfg.get(old) or {}).get('fwd_balance_pn', False) or not status.is_down(old, hours):
                continue
            if self._get_fwd_conns(call=old):
                continue
            fwd_q = q_vars.get('bbs_fwd_q', {})
            for bid, entry in list(fwd_q.items()):
                if moved >= self.BALANCE_MOVE_MAX:
                    return moved
                if entry.get('typ') != 'P' or entry.get('flag') != 'F' or entry.get('to_bbs_call') == old:
                    continue
                new = self._get_fwd_bbs_pn(self._balance_msg(entry), skip=(old,))
                if not new or new == old or not (self._fwd_cfg.get(new) or {}).get('fwd_balance_pn', False) \
                        or status.is_down(new, hours):
                    continue
                if self._balance_move_one(old, new, bid, entry):
                    moved += 1
        return moved

    def _balance_msg(self, entry: dict) -> dict:
        """ routing input of a queued PN: address and the R: path from the queued text (loop check) """
        text = to_cr(entry.get('text_msg') or b'')
        stamps = split_fwd_message(text, CR)['stamps'] if text else []
        return dict(mid=entry.get('mid', 0), bid_mid=entry.get('bid', ''), message_type='P',
                    receiver=entry.get('to_call', ''), recipient_bbs=entry.get('to_bbs', ''),
                    recipient_bbs_call=entry.get('to_bbs_call', ''),
                    path=[line.decode('ASCII', 'ignore') for line in stamps])

    def _balance_move_one(self, old: str, new: str, bid: str, entry: dict, label: str = 'PN balance') -> bool:
        q_vars = self._fwd_BBS_q.get(old, {})
        fwd_q = q_vars.get('bbs_fwd_q', {})
        next_q = q_vars.get('bbs_fwd_next_q', [])
        if fwd_q.pop(bid, None) is None:
            return False
        was_next = bid in next_q
        if was_next:
            next_q.remove(bid)
        res, err = '', ''
        if self._get_fwd_conns(call=old):
            err = 'session started'             # it may have seen the entry: leave it there
        else:
            try:
                res = self._db.bbs_fwd_q_move(entry.get('fwd_id', ''), new, reserved=True)
            except (TypeError, ValueError) as ex:   # TypeError: a DB without 'reserved' (DB>BBS-17 follow up)
                err = repr(ex)
        if not res:
            fwd_q[bid] = entry                  # unchanged in the DB: back into the old queue
            if was_next:
                next_q.append(bid)
            log_throttled(BBS_LOG, logging.INFO, f'pn_balance_{bid}',
                          self._logTag + f"{label}: {bid} stays with {old} ({err or 'DB did not move it'})")
            return False
        BBS_LOG.info(self._logTag + f"{label}: {bid} moved from {old} to {new} ({res})")
        self._build_new_fwd_Q()
        return True

    ###################################
    # PRIO 86 stage B (KOORDINATION>BBS-86/87): why this partner, reroute one entry (bbs/bbs_route_why.py)
    def route_why(self, bid: str, partner: str = '') -> dict:
        """ Why the mail goes to partner (default: the first queue entry of the BID, else the lookup's pick).
            The real lookup runs with a trace: quiet log, no sysop PN, nothing written. {} if the mail is unknown.
            Keys: bid, typ, partner, reason (direct|rule|auto_path|balance|manual), rule (trace reason), arg, via,
            hops, learned_at (None: the path table is not read with its time), hold_rule (index of the matching
            hold rule or None), queued [{fwd_id, partner, flag, tx_time}], picks (the lookup now), candidates
            [{partner, reason, arg}] (all others, with the reason they are out) """
        bid = str(bid or '').strip()
        rows = self._db.bbs_get_out_msg_for_GUI(bid) if bid else []
        if not rows:
            return {}
        msg = rw.lookup_msg(rows[0])
        typ = msg.get('message_type', '')
        queued = []
        for q in self._db.pms_get_fwd_q_for_GUI(active_only=False) or []:
            if rw._text(q[1]) == bid:
                queued.append(dict(fwd_id=rw._text(q[0]), partner=rw._text(q[6]), flag=rw._text(q[10]),
                                   tx_time=rw._text(q[11])))
        trace = []
        if typ == 'P':
            self._get_fwd_bbs_pn(msg, trace=trace)
        elif typ == 'B':
            self._get_fwd_bbs_bl(msg, trace=trace)
        picks = [e['partner'] for e in trace if e.get('ok') and e.get('partner')]
        seen = {e['partner'] for e in trace}
        for call in self._fwd_cfg:
            if call not in seen:
                trace.append(dict(partner=call, reason=rw.AFTER_PICK if picks else rw.NO_RULE, arg='', ok=False))
        partner = str(partner or '').strip().upper() or (queued[0]['partner'] if queued else (picks or [''])[0])
        hit = next((e for e in trace if e.get('ok') and e.get('partner') == partner), None)
        try:
            hold_rule = self.reject_rule_index(msg)
        except Exception as ex:      # a broken reject rule must not hide the explanation
            BBS_LOG.debug(self._logTag + f'route_why {bid}: hold rule: {ex!r}')
            hold_rule = None
        return dict(bid=bid, typ=typ, partner=partner,
                    reason=rw.why_of(hit) if hit else rw.WHY_MANUAL,
                    rule=(hit or {}).get('reason', rw.MANUAL), arg=(hit or {}).get('arg', ''),
                    via=(hit or {}).get('via', ''), hops=(hit or {}).get('hops'), learned_at=None,
                    hold_rule=hold_rule, queued=queued, picks=picks,
                    candidates=[dict(partner=e['partner'], reason=e['reason'], arg=e.get('arg', ''))
                                for e in trace if e.get('partner') and e.get('partner') != partner],
                    auto_reroute=self._auto_reroute_of(bid))

    def _auto_reroute_of(self, bid: str):
        """ T3 (3.8.1): {from, to, time} of the one automatic reroute of this BID, None when it had none """
        from bbs import bbs_fwd_reroute
        return bbs_fwd_reroute.auto_reroute(self._db, bid)

    def sysop_call(self) -> str:
        """ KOORDINATION>BBS-113: the call a mail of the station's sysop goes out with (a reply reaches him):
            the sysop call of the BBS settings (pms 'sysop') when it is a valid call, else the box call """
        cfg = self._pms_cfg or {}
        sysop = str(cfg.get('sysop', '') or '').strip().upper()
        return sysop if submit.is_call(sysop) else str(cfg.get('user', '') or '').strip().upper()

    def pn_route(self, to_call: str, at: str) -> dict:
        """ KOORDINATION>BBS-113 (route audit sysop report, any thread): where a PN to_call@at would go, read
            only: nothing stored, quiet log, no sysop PN. The same address check as submit_user_msg (with at made
            whole by submit.full_address) and the same lookup as the forward (route_why's trace).
            -> {ok, partner, reason, at_full}: reason 'direct'|'rule'|'auto_path'|'balance' with a partner,
            'local' (stays here, ok, no partner), 'no_route', or the text key of a refused address. """
        return self._pn_route_trace(to_call, at)[0]

    def _pn_route_trace(self, to_call: str, at: str) -> tuple:
        """ pn_route and the trace of its lookup: (out, trace); trace [] when the lookup did not run """
        cfg = self._pms_cfg or {}
        own = str(cfg.get('user', '') or '')
        base = str(at or '').strip().upper().split('.')[0].split('-')[0]
        partner_regio = ''
        for key, p_cfg in list(self._fwd_cfg.items()):
            if str(key).upper().split('-')[0] == base:
                partner_regio = str((p_cfg or {}).get('regio', '') or '')
                break
        learned = ''
        if base and '.' not in str(at or ''):
            try:
                learned = self.get_userDB().get_PRmail(base) or ''
            except Exception:       # noqa: BLE001  no user DB: no learned address
                learned = ''
        at_full = submit.full_address(at, own, str(cfg.get('regio', '') or ''), partner_regio, learned)
        out = dict(ok=False, partner='', reason='', at_full=at_full)
        addr = self.check_address('P', to_call, at_full or at)
        if not addr['ok']:
            out['reason'] = addr['text_key']
            return out, []
        to_bbs = str(addr['recipient_bbs'] or '').upper()
        to_bbs_call = to_bbs.split('.')[0]
        # as _is_fwd_local decides for a PN: own box or a local distributor, or a sysop call of this station
        local_dist = [str(c).upper() for c in [own] + list(cfg.get('local_dist', []) or [])]
        local_user = [str(c).upper() for c in POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)]
        if addr['route'] == submit.ROUTE_LOCAL or not to_bbs_call or to_bbs_call in local_dist \
                or addr['receiver'] in local_user:
            out.update(ok=True, reason='local')
            return out, []
        msg = dict(mid=0, bid_mid='', message_type='P', receiver=addr['receiver'], recipient_bbs=to_bbs,
                   recipient_bbs_call=to_bbs_call, path=[])
        trace = []
        try:
            partner = self._get_fwd_bbs_pn(msg, trace=trace) or ''
        except RuntimeError as ex:  # the partner settings changed while reading them: ask again
            BBS_LOG.debug(self._logTag + f'pn_route {to_call}@{to_bbs}: {ex!r}')
            out['reason'] = 'retry'
            return out, []
        if not partner:
            out['reason'] = 'no_route'
            return out, trace
        hit = next((e for e in trace if e.get('ok') and e.get('partner') == partner), None)
        out.update(ok=True, partner=partner, reason=rw.why_of(hit))
        return out, trace

    ROUTE_WHY_BOX_BLOCKS = ('call_block', 'bbs_block', 'h_block', 'global_block', 'pn_off')

    def route_why_box(self, address: str, now: float = None) -> dict:
        """ R71 (PRIO 101 c, KOORDINATION>BBS-402): which partner a PN to the box at 'address' (a BBS call or
            an H address) would take and why - the lookup of pn_route ('SYSOP' at the box) with its trace, read
            only (nothing stored, quiet log, no sysop PN). Only BBS calls, H addresses, text keys and numbers.
            -> {at (the address made whole), box, kind 'pn', partner ('' = none), reason: the trace reason of the partner taken
                (direct, rule_call, rule_bbs, rule_h, auto_path, balance) or local / no_route / retry /
                bad_address (then refused: the text key of the address check, else ''),
                steps [{partner, reason, arg}] the trace in the order of the partner list,
                alternatives [{partner, reason, arg}] other partners that would take it: in the trace, or
                    reason 'reroute' (not held, not down, no block rule: rw.refuses, as a reroute of 3.8),
                blocked [{partner, why}] why: 'held' (sysop block), 'down' (58d) or a block rule of the trace}
            Text keys: 'bbs_rw_' + reason / why. """
        now = time.time() if now is None else now
        out, trace = self._pn_route_trace('SYSOP', address)
        at_full = str(out.get('at_full') or '').upper()
        box = at_full.split('.')[0] if at_full else str(address or '').strip().upper().split('.')[0]
        partner = str(out.get('partner') or '')
        status, hours = self._st(), self._balance_hours()
        seen, steps, alternatives, blocked = set(), [], [], []
        out_of_order = set()
        for e in trace:
            call = str(e.get('partner') or '').upper()
            if not call:
                continue
            step = {'partner': call, 'reason': str(e.get('reason') or ''), 'arg': str(e.get('arg') or '')[:40]}
            steps.append(step)
            if e.get('ok') and call != partner and call not in seen:
                alternatives.append(dict(step))
            seen.add(call)
            if step['reason'] in self.ROUTE_WHY_BOX_BLOCKS:
                blocked.append({'partner': call, 'why': step['reason']})
                out_of_order.add(call)
        for call in self._fwd_cfg or {}:
            call = str(call).upper()
            if status.is_blocked(call):
                blocked.append({'partner': call, 'why': 'held'})
                out_of_order.add(call)
            elif status.is_down(call, hours, now):
                blocked.append({'partner': call, 'why': 'down'})
                out_of_order.add(call)
        if partner:
            # the lookup stops at its first hit: who else would take it on a reroute (3.8, the block rules only)
            msg = dict(message_type='P', receiver='SYSOP', recipient_bbs=at_full, recipient_bbs_call=box, path=[])
            blocks = self._global_block_list('block_bbs', 'block_call', 'reject_bbs', 'reject_call')
            taken = {a['partner'] for a in alternatives} | {partner} | out_of_order
            for call, p_cfg in list((self._fwd_cfg or {}).items()):
                call = str(call).upper()
                if call not in taken and not rw.refuses(call, p_cfg, msg, (), blocks)[0]:
                    alternatives.append({'partner': call, 'reason': rw.REROUTE_TAKES, 'arg': ''})
        reason, refused = str(out.get('reason') or ''), ''
        if partner:
            hit = next((e for e in trace if e.get('ok') and e.get('partner') == partner), {})
            reason = str(hit.get('reason') or reason)
        elif reason not in ('local', 'no_route', 'retry'):
            reason, refused = 'bad_address', reason
        return {'at': at_full or str(address or '').strip().upper()[:40], 'box': box[:9], 'kind': 'pn',
                'partner': partner, 'reason': reason, 'refused': refused, 'steps': steps,
                'alternatives': alternatives, 'blocked': blocked}

    def reroute(self, fwd_id: str, partner: str) -> tuple:
        """ One waiting entry to another partner, once (no fixed route). (ok, key): key one of rw.REROUTE_*, or
            'bbs_rw_<reason>' when the partner does not take the mail (the reason of the lookup, e.g. on_path) """
        fwd_id, new = str(fwd_id or '').strip(), str(partner or '').strip().upper()
        if new not in self._fwd_cfg:
            return False, rw.REROUTE_NO_PARTNER
        row = next((q for q in self._db.pms_get_fwd_q_for_GUI(active_only=False) or []
                    if rw._text(q[0]) == fwd_id), None)
        if row is None:
            return False, rw.REROUTE_NO_ENTRY
        bid, old, flag = rw._text(row[1]), rw._text(row[6]), rw._text(row[10])
        if flag not in rw.MOVABLE_FLAGS:
            return False, rw.REROUTE_NOT_WAITING
        if old == new:
            return False, rw.REROUTE_SAME
        out = self._db.bbs_get_out_msg_for_GUI(bid)
        msg = rw.lookup_msg(out[0]) if out else dict(message_type=rw._text(row[7]), receiver=rw._text(row[4]),
                                                     recipient_bbs_call=rw._text(row[5]), bid_mid=bid)
        blocks = self._global_block_list('block_bbs', 'block_call', 'reject_bbs', 'reject_call')
        why, arg = rw.refuses(new, self._fwd_cfg.get(new), msg, self._path_and_heard(msg), blocks)
        if why:
            BBS_LOG.info(self._logTag + f"Reroute (sysop): {bid} not to {new} ({' '.join(filter(None, (why, arg)))})")
            return False, rw.refused_key(why)
        if self._get_fwd_conns(call=old):
            return False, rw.REROUTE_RUNNING
        entry = self._fwd_BBS_q.get(old, {}).get('bbs_fwd_q', {}).get(bid)
        if entry is not None and entry.get('fwd_id', fwd_id) == fwd_id:
            moved = self._balance_move_one(old, new, bid, entry, label='Reroute (sysop)')
            return (True, rw.REROUTE_OK) if moved else (False, rw.REROUTE_NOT_MOVED)
        try:
            res = self._db.bbs_fwd_q_move(fwd_id, new, reserved=True)
        except (TypeError, ValueError) as ex:
            BBS_LOG.warning(self._logTag + f"Reroute (sysop): {bid} stays with {old} ({ex!r})")
            return False, rw.REROUTE_FAILED
        if not res:
            return False, rw.REROUTE_NOT_MOVED
        BBS_LOG.info(self._logTag + f"Reroute (sysop): {bid} moved from {old} to {new} ({res})")
        self._build_new_fwd_Q()
        return True, rw.REROUTE_OK

    def _balance_hours(self) -> float:
        try:
            return min(168.0, max(1.0, float(self._pms_cfg.get('fwd_balance_fail_h', 6))))
        except (TypeError, ValueError):
            return 6.0

    def _bl_group_apply(self, targets: list, path_list, log_tag: str = '', quiet=False) -> list:
        """ PRIO 58d: bulletin partner groups (bbs/bbs_bl_group.py), nothing changes without a confirmed group """
        active = bl_group.groups(self._fwd_cfg, self._pms_cfg)
        if not active:
            return targets
        ret, notes = bl_group.reduce_targets(targets, path_list, active,
                                             lambda cands: self._pick_balanced(cands, quiet=quiet))
        for note in notes:
            (BBS_LOG.debug if quiet else BBS_LOG.info)(log_tag + 'BL ' + note)
        return ret

    def _pick_balanced(self, cands: list, quiet=False) -> str:
        """ The fastest partner that is not down for fwd_balance_fail_h; unmeasured ones after measured ones,
            among equals the first (rule order) """
        status = self._st()
        hours = self._balance_hours()
        up = [c for c in cands if not status.is_down(c, hours)]
        pool = up or cands
        best = max(pool, key=lambda c: (status.speed(c)['bps'] is not None, status.speed(c)['bps'] or 0,
                                        -pool.index(c)))
        if len(cands) > 1 and not quiet:
            BBS_LOG.info(self._logTag + f"PN balance: {best} of {cands}")
        return best

    ROUTE_NOTED_KEY = 'pn_route_change_noted'   # spec 3.16: pairs 'P>X' told once (BBS config, over a restart)
    ROUTE_NOTED_MAX = 50
    ROUTE_DAY_KEY = 'pn_route_change_day'       # [date, count] of the notes told today (BBS config, over a restart)
    ROUTE_DAY_MAX = 5                           # SECURITY>BBS-63: at most 5 notes per calendar day

    def _route_changed(self, msg: dict, picked: str, way: str, h_first, trace):
        """ spec 3.16 'not silently rerouted': pass 1 picked `picked` (direct / call / BBS rule) and an earlier
            partner P had a matching H rule - up to R67 the mail went to P. One WARNING and one sysop PN per pair
            (P, picked), noted in the BBS config (at most ROUTE_NOTED_MAX, the oldest dropped); at most ROUTE_DAY_MAX notes per
            calendar day (ROUTE_DAY_KEY, a pair over the cap is not noted: told on a later day). Never for a
            route_why query (trace) or the extra lookups of the 58d balance. """
        if trace is not None or not h_first or not getattr(self, '_route_changes_on', True):
            return
        hub, el = h_first
        pair = f'{hub}>{picked}'
        # read, check and write under one lock: two forward threads never tell the same new pair twice (SECURITY>BBS-63)
        with self._APPLY_LOCK:
            pms = self._pms_cfg
            noted = [str(x) for x in (pms.get(self.ROUTE_NOTED_KEY) or []) if isinstance(x, str)]
            if pair in noted:
                return
            today = time.strftime('%Y-%m-%d', time.localtime(time.time()))
            day = pms.get(self.ROUTE_DAY_KEY)
            if not (isinstance(day, (list, tuple)) and len(day) == 2 and day[0] == today and isinstance(day[1], int)):
                day = [today, 0]
            if day[1] >= self.ROUTE_DAY_MAX:
                # over the cap: not noted, so told on a later day; one throttled line with the day's count
                held = getattr(self, '_route_held', None)
                held = held if held and held[0] == today else [today, set()]
                held[1].add(pair)
                self._route_held = held
                log_throttled(BBS_LOG, logging.WARNING, 'bbs_route_changed_cap', self._logTag +
                              f'3.16: {len(held[1])} more PN route change(s) today not told (at most '
                              f'{self.ROUTE_DAY_MAX} per day); route_why shows the way')
                return
            day = [today, day[1] + 1]
            pms[self.ROUTE_DAY_KEY] = day
            noted = (noted + [pair])[-self.ROUTE_NOTED_MAX:]
            pms[self.ROUTE_NOTED_KEY] = noted
            self._save_route_notes(noted, day)
        # bid and target come from the foreign mail (SECURITY>BBS-63 KANN 1)
        bid = safe_text(str(msg.get('bid_mid', '') or msg.get('bid', '') or msg.get('mid', '')), 12)
        target = safe_text(str(msg.get('recipient_bbs_call', '') or ''), 40)
        BBS_LOG.warning(self._logTag + f"PN {bid} to {picked} now ({way}), up to R67 over {hub} (H {el}); "
                                       f"to keep {hub}: BBS rule {target} at {hub}")
        self.send_sysop_msg(spn('bbs_spn_t_route_changed'),
                            spn('bbs_spn_route_changed', bid, picked, way, hub, el, target))

    def _save_route_notes(self, noted: list, day: list):
        """ the noted pairs and the day count into the BBS config, saved (caller holds _APPLY_LOCK) """
        try:
            cfg = dict(POPT_CFG.get_BBS_cfg() or {})
            cfg[self.ROUTE_NOTED_KEY] = list(noted)
            cfg[self.ROUTE_DAY_KEY] = list(day)
            POPT_CFG.set_BBS_cfg(cfg)
            POPT_CFG.request_save()
        except Exception as ex:     # noqa: BLE001  told anyway; only the memory over a restart is lost
            log_throttled(BBS_LOG, logging.WARNING, 'bbs_route_noted_save', self._logTag + f'3.16 note: {ex!r}')

    def _pn_lookup(self, msg: dict, skip=(), trace=None):
        """ trace (route_why, BBS-86): a list getting (partner, reason, arg) of every partner looked at; the log
            lines go to DEBUG then. Same order and rules as the real lookup, so the explanation cannot drift. """
        log = BBS_LOG if trace is None else rw.QUIET
        note = rw.Note(trace, self._fwd_cfg)
        log_tag = self._logTag + 'Forward Lookup PN> '
        mid             = msg.get('mid',                0)
        recv_call       = msg.get('receiver',           '')
        recv_bbs        = msg.get('recipient_bbs',      '')
        recv_bbs_call   = msg.get('recipient_bbs_call', '')
        recv_bbs_regio  = spilt_regio(recv_bbs)
        log.info(log_tag + f"Msg: {mid} - {recv_call}@{recv_bbs}")
        if not recv_bbs_regio:
            # TESTBBS>KOORDINATION-124: '@ MD3BBS' without hierarchy (a user's input, not an error): a partner of
            # that call, the call / BBS rules and AutoPath still find the way (as FBB); only H rules cannot match
            log.info(log_tag + f"Msg: {mid} - {recv_bbs}: no hierarchy, only a direct partner, the call / BBS "
                               f"rules or AutoPath can route it")
        rej_bbs, rej_call = self._global_block_list('block_bbs'), self._global_block_list('block_call')
        if recv_bbs_call in rej_bbs:
            log.warning(log_tag + f"Msg: {mid} - Global Rule - BBS-Rejected/Blocked: {recv_bbs_call} global")
            note.all_out(rw.GLOBAL_BLOCK, recv_bbs_call)
            return ''
        if recv_call in rej_call:
            log.warning(log_tag + f"Msg: {mid} - Global Rule - CALL-Rejected/Blocked: {recv_call} global")
            note.all_out(rw.GLOBAL_BLOCK, recv_call)
            return ''

        path_list = self._path_and_heard(msg)
        on_path = []        # partners left out because the mail came over them (R63: the normal case, not an error)

        def no_way(text: str):
            """ no partner left: an error only if partners were left out for being on the path """
            if trace is None and recv_call:     # T4 3.11.2: the need list of the automatic WP ask
                from bbs.bbs_wp_link import need_add
                need_add(self, [recv_call])
            if on_path:
                log.error(log_tag + text + f" Partners on the mail's path left out: {', '.join(on_path)}")
            else:
                log.warning(log_tag + text)

        # FWD Config Lookup (spec 3.16, R68): pass 1 'named' (per partner its blocks, then direct, call rule, BBS
        # rule), pass 2 'region' (the H rules), both in list order, first hit; then AutoPath
        h_first = None          # (partner, element): the first partner whose H rule matched in pass 1
        h_cands = []            # partners left for pass 2: (partner, h_route, alt_route)
        for fwd_bbs, fwd_cfg in self._fwd_cfg.items():
            fwd_cfg: dict
            if fwd_bbs in skip:
                note.out(fwd_bbs, rw.SKIPPED)
                continue
            h_route     = fwd_cfg.get('pn_fwd_h_out',           [])
            h_block     = fwd_cfg.get('pn_fwd_not_h_out',       [])
            call_block  = fwd_cfg.get('pn_fwd_not_call_out',    [])
            call_fwd    = fwd_cfg.get('pn_fwd_call_out',        [])
            bbs_fwd     = fwd_cfg.get('pn_fwd_bbs_out',         [])
            bbs_block   = fwd_cfg.get('pn_fwd_not_bbs_out',     [])
            alt_route   = fwd_cfg.get('pn_fwd_alter_path',      False)
            pn_fwd      = fwd_cfg.get('pn_fwd',                 True)

            # BL FWD is not allowed to this BBS
            if not pn_fwd:
                log.warning(log_tag + f"Msg: {mid} - Private Mail Forward not enabled for {fwd_bbs}.")
                note.out(fwd_bbs, rw.PN_OFF)
                continue
            # PL Loop Check
            if fwd_bbs in path_list:
                log.info(log_tag + f"Msg: {mid} - No FWD to {fwd_bbs}: the mail came over it (on its path).")
                on_path.append(fwd_bbs)
                note.out(fwd_bbs, rw.ON_PATH)
                continue
            # Call Block
            if recv_call in call_block:
                log.warning(log_tag + f"Msg: {mid} - Rule - Call-Rejected/Blocked: {recv_call} for {fwd_bbs}.")
                note.out(fwd_bbs, rw.CALL_BLOCK, recv_call)
                continue
            # BBS Block
            if recv_bbs_call in bbs_block:
                log.warning(log_tag + f"Msg: {mid} - Rule - BBS-Rejected/Blocked: {recv_bbs_call} for {fwd_bbs}.")
                note.out(fwd_bbs, rw.BBS_BLOCK, recv_bbs_call)
                continue
            # Regio Block H-Route (F4: a hit must skip this partner, not only the inner loop)
            regio_blocked = h_match(recv_bbs_regio, h_block)       # BBS-267 2: a dotted entry as one run
            if regio_blocked is not None:
                log.info(log_tag + f"Msg: {mid} - Rule - BBS/REGIO-Rejected/Blocked: {regio_blocked} "
                                   f"({recv_bbs_regio}) for {fwd_bbs}.")
                note.out(fwd_bbs, rw.H_BLOCK, regio_blocked)
                continue
            if fwd_bbs == recv_bbs_call:
                log.info(log_tag + f"Msg: {mid} - Direct FWD to {fwd_bbs}.")
                note.pick(fwd_bbs, rw.DIRECT, fwd_bbs)
                self._route_changed(msg, fwd_bbs, 'direct', h_first, trace)
                return fwd_bbs
            # Call Check
            if recv_call in call_fwd and not alt_route:
                log.info(log_tag + f"Msg: {mid} - Rule - Call FWD to {fwd_bbs}.")
                note.pick(fwd_bbs, rw.RULE_CALL, recv_call)
                self._route_changed(msg, fwd_bbs, 'call rule', h_first, trace)
                return fwd_bbs
            # BBS Check
            if recv_bbs_call in bbs_fwd and not alt_route:
                log.info(log_tag + f"Msg: {mid} - Rule - BBS FWD to {fwd_bbs}.")
                note.pick(fwd_bbs, rw.RULE_BBS, recv_bbs_call)
                self._route_changed(msg, fwd_bbs, 'BBS rule', h_first, trace)
                return fwd_bbs
            # H rule: only in pass 2; up to R67 it was taken here (3.16 'not silently rerouted')
            el = None if alt_route else h_match(recv_bbs_regio, h_route)
            if el is not None:
                if h_first is None:
                    h_first = (fwd_bbs, el)
                note.out(fwd_bbs, rw.H_AFTER_NAMED, el)     # pass 2 overwrites it if nothing named matched
            else:
                note.out(fwd_bbs, rw.NO_RULE)
            h_cands.append((fwd_bbs, el))

        # pass 1b (spec 3.26, PRIO 154 T2): the back route - after the sysop's named rules, before the H rules
        back = self._back_route_pick(recv_bbs_call, [c for c, _el in h_cands])
        if back is not None:
            fwd_bbs, origin, age = back
            log.info(log_tag + f"Msg: {mid} - Back route FWD to {fwd_bbs} (PN from {origin} {age} d ago).")
            note.pick(fwd_bbs, rw.BACK_ROUTE, f'{origin}, {age} d')
            self._route_changed(msg, fwd_bbs, 'back route', h_first, trace)
            return fwd_bbs

        # pass 2: the H rules (the blocks were checked in pass 1)
        for fwd_bbs, el in h_cands:
            if el is not None:
                log.info(log_tag + f"Msg: {mid} - Rule - H FWD to {fwd_bbs}.")
                note.pick(fwd_bbs, rw.RULE_H, el)
                if trace is not None:       # route_why as before: the partners after the hit were not looked at
                    order = list(self._fwd_cfg)
                    for later in order[order.index(fwd_bbs) + 1:]:
                        note.out(later, rw.AFTER_PICK)
                return fwd_bbs

        ###################
        # Auto Path Lookup
        #
        if self._pms_cfg.get('pn_auto_path', 0) == 0:
            # Disabled
            no_way(f"Msg: {mid} - AutoPath - No FWD-Path found: {recv_call}@{recv_bbs}. AutoPath disabled.")
            note.no_auto()
            return ''
        if self._pms_cfg.get('pn_auto_path', 0) == 1:
            # most current
            fwd_bbs = self._find_most_current_PN_route(recv_bbs_call, list(path_list) + list(skip), note)
            if not fwd_bbs:
                no_way(f"Msg: {mid} - AutoPath - No FWD-Path found: {recv_call}@{recv_bbs}. "
                       f"AutoPath most current.")
                return fwd_bbs
            return fwd_bbs
        if self._pms_cfg.get('pn_auto_path', 0) == 2:
            # best (low hops)
            fwd_bbs = self._find_lowHop_PN_route(recv_bbs_call, list(path_list) + list(skip), note)
            if not fwd_bbs:
                no_way(f"Msg: {mid} - AutoPath - No FWD-Path found: {recv_call}@{recv_bbs}. "
                       f"AutoPath best (low hops).")
                return fwd_bbs
            return fwd_bbs

        # TODO Regio Lookup to send Msg to Regional BBS (optional)

        no_way(f"Msg: {mid} - No FWD-Path found: {recv_call}@{recv_bbs}.")
        return ''

    # PN-Auto Routing ##########################################
    def _auto_path_rows(self, query: str, bbs_address: str) -> list:
        """ PRIO 185 G (plan BBS G, spec bbs_forward 3.16.1): the learned ways to bbs_address for AutoPath. With
            pn_auto_path_pn_only (default on) only ways a PN came over within pn_auto_path_days (G-F1, 90); none of
            them: all ways as before (G-F2). A DB without pn_since (older fake / DB part not there): all ways """
        fnc = getattr(self._db, query)
        from bbs.bbs_cfg_compat import new_key
        # K1 keys (bbs_cfg_compat.NEW_KEYS): missing or not allowed (an old or edited file) -> on, 90 days
        if new_key(self._pms_cfg or {}, 'pn_auto_path_pn_only') is not True:
            return fnc(bbs_address)
        days = new_key(self._pms_cfg or {}, 'pn_auto_path_days')
        since = datetime.now() - timedelta(days=days)
        try:
            rows = fnc(bbs_address, pn_since=since)
        except TypeError:
            rows = None
        return rows if rows else fnc(bbs_address)

    def _find_lowHop_PN_route(self, bbs_address: str, excluded_bbs=None, note=None):
        if not bbs_address:
            return ''
        if excluded_bbs is None:
            excluded_bbs = []
        is_excluded = False
        ret = self._auto_path_rows('bbs_get_fwdPaths_lowHop', bbs_address)
        (BBS_LOG if note is None else rw.QUIET).debug(f"_find_lowHop_PN_route res: {ret}")
        for bbs, hops, path in ret:
            fwd_bbs_cfg = self._fwd_cfg.get(bbs, {})
            (BBS_LOG if note is None else rw.QUIET).debug(f"_find_lowHop_PN_route: SUCHE: {bbs}")
            (BBS_LOG if note is None else rw.QUIET).debug(f"HOPS: {hops}")
            (BBS_LOG if note is None else rw.QUIET).debug(f"PATH: {path}")
            if note is not None:
                note.auto_seen(bbs, path, bbs in excluded_bbs, fwd_bbs_cfg)
            if bbs in excluded_bbs:
                (BBS_LOG if note is None else rw.QUIET).debug(f"BBS in exclude list: {bbs_address} - {excluded_bbs}")
                is_excluded = True
                continue
            if fwd_bbs_cfg.get('pn_fwd_auto_path', False):
                (BBS_LOG if note is None else rw.QUIET).debug(f"_find_lowHop_PN_route: Treffer, FWD via {bbs}")
                (BBS_LOG if note is None else rw.QUIET).debug(f"HOPS: {hops}")
                (BBS_LOG if note is None else rw.QUIET).debug(f"PATH: {path}")
                if note is not None:
                    note.auto_pick(bbs, hops, path, 2)
                return bbs

        if not is_excluded:
            (BBS_LOG if note is None else rw.QUIET).debug(f"_find_lowHop_PN_route: Kein Treffer !!: {bbs_address}")
            return ''
        (BBS_LOG if note is None else rw.QUIET).debug(f"_find_lowHop_PN_route: Excluded ..: {bbs_address}")
        return None

    def _find_most_current_PN_route(self, bbs_address: str, excluded_bbs=None, note=None):
        if not bbs_address:
            return ''
        if excluded_bbs is None:
            excluded_bbs = []
        is_excluded = False

        ret = self._auto_path_rows('bbs_get_fwdPaths_mostCurrent', bbs_address)
        (BBS_LOG if note is None else rw.QUIET).debug(f"_find_most_current_PN_route res: {ret}")
        for bbs, hops, path in ret:
            fwd_bbs_cfg = self._fwd_cfg.get(bbs, {})
            (BBS_LOG if note is None else rw.QUIET).debug(f"_find_most_current_PN_route: SUCHE: {bbs}")
            (BBS_LOG if note is None else rw.QUIET).debug(f"HOPS: {hops}")
            (BBS_LOG if note is None else rw.QUIET).debug(f"PATH: {path}")
            (BBS_LOG if note is None else rw.QUIET).debug(f"fwd_bbs_cfg: {fwd_bbs_cfg}")
            if note is not None:
                note.auto_seen(bbs, path, bbs in excluded_bbs, fwd_bbs_cfg)
            if bbs in excluded_bbs:
                (BBS_LOG if note is None else rw.QUIET).debug(f"BBS in exclude list: {bbs_address} - {excluded_bbs}")
                is_excluded = True
                continue
            if fwd_bbs_cfg.get('pn_fwd_auto_path', False):
                (BBS_LOG if note is None else rw.QUIET).debug(f"_find_most_current_PN_route: Treffer, FWD via {bbs}")
                (BBS_LOG if note is None else rw.QUIET).debug(f"HOPS: {hops}")
                (BBS_LOG if note is None else rw.QUIET).debug(f"PATH: {path}")
                if note is not None:
                    note.auto_pick(bbs, hops, path, 1)
                return bbs

        if not is_excluded:
            (BBS_LOG if note is None else rw.QUIET).debug(
                f"_find_most_current_PN_route: Kein Treffer !!: {bbs_address}")
            return ''
        (BBS_LOG if note is None else rw.QUIET).debug(f"_find_most_current_PN_route: Excluded ..: {bbs_address}")
        return None

    def _global_block_list(self, *keys) -> list:
        """ Global block entries as an upper case list (a str value gave substring matches). """
        ret = []
        for key in keys:
            val = self._pms_cfg.get(key, [])
            if isinstance(val, str):
                val = val.split()
            ret += [str(el).strip().upper() for el in val if str(el).strip()]
        return ret

    # BL #######################################################
    def _get_fwd_bbs_bl(self, msg: dict, trace=None):
        """ trace (route_why, BBS-86): see _pn_lookup. No sysop PN here (SECURITY>KOORDINATION-405 S1): an own
            bulletin without partner is told by _bl_no_route (once per distributor and day), an incoming one
            only logged - before, this sent a second, unthrottled PN for every own SB. """
        log = BBS_LOG if trace is None else rw.QUIET
        note = rw.Note(trace, self._fwd_cfg)
        log_tag             = self._logTag + 'Forward Lookup BL> '
        mid                 = msg.get('mid', 0)
        topic               = msg.get('receiver', '')
        distributor         = msg.get('recipient_bbs', '')
        # F10/B0.9: the GUI writes block_bbs/block_call (default_config), reject_* is only read as legacy
        rej_dist            = self._global_block_list('block_bbs',  'reject_bbs')
        rej_topic           = self._global_block_list('block_call', 'reject_call')
        log.info(log_tag + f"Msg: {mid} - {topic}@{distributor}")

        # Global Reject Checks
        if distributor in rej_dist:
            log.warning(log_tag + f"Msg: {mid} - Global Rule - Distributor-Rejected/Blocked: {distributor} global")
            note.all_out(rw.GLOBAL_BLOCK, distributor)
            return []
        if topic in rej_topic:
            log.warning(log_tag + f"Msg: {mid} - Global Rule - Topic-Rejected/Blocked: {topic} global")
            note.all_out(rw.GLOBAL_BLOCK, topic)
            return []

        path_list = self._path_and_heard(msg)
        ret       = []

        # Prüfen, ob irgendeine BBS-Konfiguration cfg_dist oder cfg_topic enthält
        any_dist_configured  = any(fwd_cfg.get('bl_dist_out', []) for fwd_cfg in self._fwd_cfg.values())
        any_topic_configured = any(fwd_cfg.get('bl_top_out',  []) for fwd_cfg in self._fwd_cfg.values())

        # FWD Config Lookup
        for fwd_bbs, fwd_cfg in self._fwd_cfg.items():
            fwd_cfg: dict
            cfg_dist        = fwd_cfg.get('bl_dist_out', [])
            cfg_dist_block  = fwd_cfg.get('bl_dist_not_out', [])
            cfg_topic       = fwd_cfg.get('bl_top_out', [])
            cfg_topic_block = fwd_cfg.get('bl_top_not_out', [])
            cfg_bl_allowed  = fwd_cfg.get('bl_fwd', True)

            # BL FWD is not allowed to this BBS
            if not cfg_bl_allowed:
                log.info(log_tag + f"Msg: {mid} - Bulletin Forward not enabled for {fwd_bbs}.")
                note.out(fwd_bbs, rw.BL_OFF)
                continue
            # BL Loop Check
            if fwd_bbs in path_list:
                log.info(log_tag + f"Msg: {mid} - No FWD to {fwd_bbs}. BBS already on Path.")
                note.out(fwd_bbs, rw.ON_PATH)
                continue
            # Topic Block
            if topic in cfg_topic_block:
                log.info(log_tag + f"Msg: {mid} - Rule - Topic-Rejected/Blocked: {topic} for {fwd_bbs}.")
                note.out(fwd_bbs, rw.TOPIC_BLOCK, topic)
                continue
            # Distributor Block
            if distributor in cfg_dist_block:
                log.info(
                    log_tag + f"Msg: {mid} - Rule - Distributor-Rejected/Blocked: {distributor} for {fwd_bbs}.")
                note.out(fwd_bbs, rw.DIST_BLOCK, distributor)
                continue

            # Distributor Check
            if distributor in cfg_dist or (not any_dist_configured and not any_topic_configured and distributor not in cfg_dist_block):
                if fwd_bbs not in ret:
                    log.info(
                        log_tag + f"Msg: {mid} - Rule - Distributor-Check: {distributor} forward to {fwd_bbs}.")
                    ret.append(fwd_bbs)
                    note.pick(fwd_bbs, rw.RULE_DIST if distributor in cfg_dist else rw.RULE_ALL, distributor)

            # Topic Check
            if topic in cfg_topic or (not any_dist_configured and not any_topic_configured and topic not in cfg_topic_block):
                if fwd_bbs not in ret:
                    log.info(log_tag + f"Msg: {mid} - Rule - Topic-Check: {topic} forward to {fwd_bbs}.")
                    ret.append(fwd_bbs)
                    note.pick(fwd_bbs, rw.RULE_TOPIC if topic in cfg_topic else rw.RULE_ALL, topic)
            if fwd_bbs not in ret:
                note.out(fwd_bbs, rw.NO_RULE)

        before = list(ret)
        ret = self._bl_group_apply(ret, path_list, log_tag + f"Msg: {mid} - ", quiet=trace is not None)
        note.groups(before, ret)
        if not ret:
            log.info(log_tag + f"Msg: {mid} - No BBS to FWD found: {topic}@{distributor}")
        return ret

    ########################################################################
    # Reject/Hold - Tab
    def _match_reject_rule(self, msg: dict) -> tuple:
        """ (index, rule) of the first reject rule matching msg, (None, None) if none """
        message_type =   msg.get('message_type', '')
        sender =         msg.get('sender', '')
        sender_bbs =     msg.get('sender_bbs', '')
        receiver =       msg.get('receiver', '')
        recipient_bbs =  msg.get('recipient_bbs', '')
        bid_mid =        msg.get('bid_mid', '')
        try:
            message_size=   int(msg.get('message_size', '0'))
        except ValueError:
            message_size = 0
        # FB P MD2BBS MD2SAW MD2SAW 18248-MD2BBS 502
        # FB B DBO527 SAW STATUS 4CWDBO527004 109836
        # FB B MD2SAW SAW TEST 11139-MD2BBS 5
        for rule_no, rule in enumerate(self._pms_cfg.get('reject_tab', [])):
            rule: dict
            if message_type != rule.get('msg_typ', ''):
                continue
            tmp_from = [sender, sender_bbs]
            rule_bid = rule.get('bid', '').split('*')
            res_bid = False
            index = 0
            for el in rule_bid:
                if not el:
                    continue
                if el in bid_mid[index:]:
                    res_bid = True
                    index = bid_mid.index(el) + len(el)
                else:
                    res_bid = False

            if all((
                    (not rule.get('from_call', '') or rule.get('from_call', '') in tmp_from),
                    (not rule.get('to_call', '')   or receiver == rule.get('to_call', '')),
                    (not rule.get('via', '')       or recipient_bbs == rule.get('via', '')),
                    (not rule.get('bid', '')       or res_bid),
                    (not message_size              or message_size > rule.get('msg_len', 0))
            )):
                BBS_LOG.info(self._logTag + f"Rej-Tab: Rule found for BID: {bid_mid} ")
                BBS_LOG.info(self._logTag + f"Rej-Tab: {rule} ")
                """
                return {
                    FWD_RESP_REJ: FWD_RESP_N_OK,
                    FWD_RESP_HLD: FWD_RESP_HLD,
                    '': ''
                }.get(rule.get('r_h', ''))
                """
                return rule_no, rule

        return None, None

    ########################################################################
    # SWAP - Tab (PRIO 185, plan BBS B, bbs/bbs_swap.py)
    def swap_msg(self, msg: dict, transit=None) -> bool:
        """ the first matching SWAP rule rewrites receiver / recipient_bbs of msg in place (BID, sender and the
            R: lines stay); X-Info notes 'swapped by <own call>'. transit None: a PN whose BBS is not ours (the
            first part of recipient_bbs). Once per mail. True if swapped; never raises (a bad rule: no swap) """
        try:
            tab = self._pms_cfg.get('swap_tab', [])
            if not tab or not isinstance(msg, dict):
                return False
            own = str(self._pms_cfg.get('user', '') or '').upper().split('-')[0]
            if transit is None:
                via = str(msg.get('recipient_bbs', '') or '').upper().split('.')[0]
                transit = str(msg.get('message_type', '')).upper() == 'P' and bool(via) and via != own
            new, index = bbs_swap.apply_swap(msg, tab, transit=bool(transit))
            if index is None:
                return False
            old = (msg.get('receiver', ''), msg.get('recipient_bbs', ''))
            msg.update(new)
            note = f"{bbs_swap.SWAPPED_INFO} {own}" if own else bbs_swap.SWAPPED_INFO
            info = str(msg.get('x_info', '') or '')
            msg['x_info'] = f"{info} / {note}" if info else note
            BBS_LOG.info(self._logTag + f"SWAP rule {index + 1}: BID {msg.get('bid_mid', '')}: "
                                        f"{old[0]}@{old[1]} -> {msg.get('receiver', '')}@{msg.get('recipient_bbs', '')}")
            return True
        except Exception as ex:     # noqa: BLE001 - a SWAP fault never stops a forward
            BBS_LOG.error(self._logTag + f"SWAP: {type(ex).__name__}")
            return False

    def check_reject_tab(self, msg: dict):
        """ Action of the first matching reject rule: 'R' (reject), 'H' (hold) or '' """
        _index, rule = self._match_reject_rule(msg)
        return (rule or {}).get('r_h', '') if rule is not None else ''

    def reject_rule_index(self, msg: dict):
        """ R41 hold reason: index (0 = first) of the matching reject rule with action H, else None """
        index, rule = self._match_reject_rule(msg)
        if rule is not None and rule.get('r_h', '') == FWD_RESP_HLD:
            return index
        return None

    ########################################################################
    # CC - Tab
    def _check_cc_tab(self, msg: dict):
        cc_tab_cfg = self._pms_cfg.get('cc_tab', {})
        """
        cc_tab_cfg = {
            'SYSOP'    : ['MD2SAW',],
            'TEST@SAW' : ['MD2SAW', 'DAC527'],
        }
        """
        receiver            = msg.get('receiver', '')
        recipient_bbs       = msg.get('recipient_bbs', '')

        if receiver == 'SYSOP':
            sysop_call = self._pms_cfg.get('sysop', '')
            if sysop_call:
                self._cc_msg(msg, sysop_call)
                # return
        # print(cc_tab_cfg)
        for k, cc_s in cc_tab_cfg.items():
            if '@' in k:
                if k in f"{receiver}@{recipient_bbs}":
                    for recv_call in cc_s:
                        #print(recv_call)
                        self._cc_msg(msg, recv_call)
                    return
            if k == receiver:
                for recv_call in cc_s:
                    self._cc_msg(msg, recv_call)
                    #print(recv_call)
                return

    def _cc_msg(self, msg: dict, receiver_call: str):
        logTag = self._logTag + '_cc_msg()> '
        if '@' in receiver_call:
            receiver_address = receiver_call
            receiver_call    = receiver_call.split('@')[0]
        else:
            user_db          = self._port_handler.get_userDB()
            receiver_address = user_db.get_PRmail(receiver_call)
        if not receiver_address:
            return
        if not '@' in receiver_address:
            return
        receiver_bbs       = receiver_address.split('@')[-1]
        recipient_bbs_call = receiver_bbs.split('.')[0]
        new_subject        = f"CP {msg.get('receiver', '')}: " + msg.get('subject', '')

        new_text           = f"Original to {msg.get('receiver', '')}@{msg.get('recipient_bbs', '')}".encode('ASCII', 'ignore')
        new_text           = new_text + CR + CR + msg.get('msg', b'')
        #logger.debug("------------------------------------------")
        #logger.debug(f"new_subject: {new_subject}")
        #logger.debug(f"msg_subject: {msg.get('subject', '')}")
        #logger.debug(f"new_text   : {new_text}")
        #logger.debug("------------------------------------------")
        new_msg = GET_MSG_STRUC()
        new_msg.update(msg)
        new_msg['bid_mid']              = receiver_call
        new_msg['receiver']             = receiver_call
        new_msg['recipient_bbs']        = receiver_bbs
        new_msg['recipient_bbs_call']   = recipient_bbs_call
        new_msg['tx-time']              = datetime.now().strftime(SQL_TIME_FORMAT)
        new_msg['subject']              = new_subject[:80]
        new_msg['msg']                  = new_text
        new_msg['message_type']         = 'P'
        new_msg['flag']                 = '$'
        # KOORDINATION>BBS-297: the copy is a new mail of this box with its own BID - its R: block starts with its own
        # stamp (FBB), never the original's lines with the original's BID (other boxes' audits saw the own box twice)
        new_msg['path']                 = []
        new_msg['fwd_path']             = []
        new_msg['header']               = b''
        #
        #########################
        # SQL
        mid = self.new_msg(new_msg)
        if not mid:
            BBS_LOG.error(logTag + f"Nachricht BID: {msg.get('bid_mid', '')}")
            BBS_LOG.error(logTag + f"fm {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")
            BBS_LOG.error(logTag + "konnte nicht in die DB geschrieben werden. Keine MID")
            return
        res = self.add_cli_msg_to_fwd_by_id(mid, cc_check=False)
        if not res:
            BBS_LOG.error(logTag + f"Nachricht BID: {msg.get('bid_mid', '')}")
            BBS_LOG.error(logTag + f"fm {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")
            BBS_LOG.error(logTag + f"konnte nicht in die DB geschrieben werden. Keine BID: {res}")
            return
        bid = res[0]
        BBS_LOG.debug(logTag + f"Nachricht BID: {bid}")
        BBS_LOG.debug(logTag + f"fm {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")
        BBS_LOG.debug(logTag + f"CC an: {receiver_address}")

    # Home-BBS Check and redirecting
    def _check_redir_hbbs(self, msg: dict):
        receiver            = msg.get('receiver',           '')
        recipient_bbs       = msg.get('recipient_bbs',      '')
        recipient_bbs_call  = msg.get('recipient_bbs_call', '')
        user_db = self._port_handler.get_userDB()
        db_user_ent         = user_db.get_entry(receiver, add_new=True)
        if not db_user_ent:
            return msg
        if hasattr(db_user_ent, 'PRmail'):
            if not db_user_ent.PRmail:
                db_user_ent.PRmail = f"{receiver}@{recipient_bbs}"
                return msg
        else:
            return msg
        db_bbs_addr = str(db_user_ent.PRmail).split('@')[-1].upper()
        db_bbs_call = str(db_bbs_addr).split('.')[0].upper()
        if db_bbs_call != recipient_bbs_call:
            BBS_LOG.info("---- Msg redirected to other HomeBBS ----")
            BBS_LOG.info(f"Msg     : {msg.get('bid_mid', '')}")
            BBS_LOG.info(f"Receiver: {receiver}")
            BBS_LOG.info(f"BBS     : {recipient_bbs}")
            BBS_LOG.info(f"to BBS  : {db_bbs_addr}")
            new_text =  f"Original   to {msg.get('receiver', '')}@{msg.get('recipient_bbs', '')}\r".encode('ASCII', 'ignore')
            new_text += f"Redirected to {msg.get('receiver', '')}@{db_bbs_addr}\r".encode('ASCII', 'ignore')
            new_text = new_text + CR + CR + msg.get('msg', b'')
            msg['recipient_bbs_call']   = db_bbs_call
            msg['recipient_bbs']        = db_bbs_addr
            msg['msg']                  = new_text
            # TODO: optional
            # self._redir_msg(msg)

        return msg

    def _redir_msg(self, msg: dict):
        receiver                = msg.get('receiver', '')
        recipient_bbs           = msg.get('recipient_bbs', '')
        sender                  = msg.get('sender', '')
        sender_bbs              = msg.get('sender_bbs', '')
        sender_bbs_call         = msg.get('sender_bbs_call', '')
        subj                    = msg.get('subject', '')

        new_subject = f"*** Redirected to {recipient_bbs}"
        new_text  = f"*** This is a automated Mail fm {self._pms_cfg.get('user', '')} PoPT-BOX\r\r"
        new_text += f"Message subject: {subj}\r"
        new_text += f"Message to {receiver}@{self._pms_cfg.get('user', '')}.{self._pms_cfg.get('regio', '')}\r"
        new_text += f"is redirected to {msg.get('receiver', '')}@{msg.get('recipient_bbs', '')}.\r"

        new_msg = GET_MSG_STRUC()
        # new_msg.update(msg)
        new_msg['bid_mid'] = self._pms_cfg.get('user', '')
        new_msg['sender'] = self._pms_cfg.get('user', '')
        new_msg['sender_bbs'] = f"{self._pms_cfg.get('user', '')}.{self._pms_cfg.get('regio', '')}"
        new_msg['receiver'] = sender
        new_msg['recipient_bbs'] = sender_bbs
        new_msg['recipient_bbs_call'] = sender_bbs_call
        new_msg['tx-time'] = datetime.now().strftime(SQL_TIME_FORMAT)
        new_msg['subject'] = new_subject[:80]
        new_msg['msg'] = new_text.encode('ASCII', 'ignore')
        new_msg['message_type'] = 'P'
        new_msg['flag'] = '$'
        #########################
        # SQL
        mid = self.new_msg(new_msg)
        if not mid:
            BBS_LOG.error(f"Nachricht BID: {msg.get('bid_mid', '')}")
            BBS_LOG.error(f"to {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")
            BBS_LOG.error("konnte nicht in die DB geschrieben werden. Keine MID")
            return
        res = self.add_cli_msg_to_fwd_by_id(mid, cc_check=False)
        if not res:
            BBS_LOG.error(f"Nachricht BID: {msg.get('bid_mid', '')}")
            BBS_LOG.error(f"to {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")
            BBS_LOG.error(f"konnte nicht in die DB geschrieben werden. Keine BID: {res}")
            return
        bid = res[0]
        BBS_LOG.debug(f"REDIR Nachricht BID: {bid}")
        BBS_LOG.debug(f"to {msg.get('sender', '')}@{msg.get('sender_bbs', '')}")

    ########################################################################
    # FWD handling
    def _bids_in_flight(self, bbs_call: str, conn) -> set:
        """ TESTBBS-112 O5: BIDs another running session to this partner has proposed and not finished. Two sessions
            to one partner (both sides called at the same second) took the same next_q and proposed the same BIDs:
            the second acknowledgement found none left (ERROR). Never raises. """
        busy = set()
        for other in list(self._fwd_connections):
            if other is conn:
                continue
            try:
                if other.get_dest_bbs_call() != bbs_call:
                    continue
                busy.update(str(b) for b in (getattr(other, '_tx_msg_BIDs', None) or ()))
                w_bid = getattr(other, '_w_bid', None)
                if w_bid:
                    busy.add(str(w_bid))
            except Exception:           # a half built session: it holds nothing yet
                continue
        return busy

    def get_bbs_next_fwd_header_fm_next_q(self, bbs_call: str, bin_mode=False, conn=None):
        """ conn: the asking session; BIDs in flight in another session to the same partner are left out (O5) """
        log_tag = self._logTag + f'Next FW-Header fm Next-Q({bbs_call})> '
        next_q    = self._process_bbs_next_fwd_q(bbs_call)
        if conn is not None and next_q:
            busy = self._bids_in_flight(bbs_call, conn)
            if busy:
                BBS_LOG.debug(log_tag + f"in flight in another session: {sorted(busy & set(next_q))}")
                next_q = [bid for bid in next_q if bid not in busy]
        bbs_q_cfg = self._fwd_BBS_q.get(bbs_call, {})
        bbs_q     = bbs_q_cfg.get('bbs_fwd_q', {})
        # next_q    = bbs_q_cfg.get('bbs_fwd_next_q', [])
        BBS_LOG.debug(log_tag + f"bbs_q:  ({bbs_q.keys()}) ")
        BBS_LOG.debug(log_tag + f"next_q: ({next_q}) ")
        if not next_q:
            BBS_LOG.debug(log_tag + "Empty Next-Q")
            return b'', []

        ret      = ""
        ret_bids = []
        for bid in next_q:
            msg2fwd = bbs_q.get(bid, {})
            if bin_mode != msg2fwd.get('bin_mode', True):
                # normal with B1 off for the partner (bin_mode=0): the mail goes as text (TESTBBS>BBS-57, was WARNING)
                BBS_LOG.debug(log_tag + f"{bid}: session bin mode {bin_mode}, mail {msg2fwd.get('bin_mode', True)}"
                                        f" -> {'B1' if bin_mode and msg2fwd.get('bin_mode', True) else 'text'}")
            msgCfg_binMode = msg2fwd.get('bin_mode', True)
            if not all((bin_mode, msgCfg_binMode)):
                bin_mode = False
            if bin_mode:
                st_flag = 'FA'
            else:
                st_flag = 'FB'
            msg2fwd['bin_mode'] = bool(bin_mode)
            fwd_header          = msg2fwd.get('fwd_header', '')
            if not fwd_header:
                BBS_LOG.error(log_tag + f"No Fwd Header for BID({bid})")
                msg2fwd['flag'] = 'IE'  # Internal Error
                continue
            ret_bids.append(bid)
            ret += f"{st_flag} {fwd_header}\r"

        try:
            BBS_LOG.debug(log_tag + f"ret     : {ret})")
            BBS_LOG.debug(log_tag + f"ret_bids: {ret_bids})")
            return ret.encode('ASCII'), ret_bids
        except UnicodeEncodeError as e:
            # print(self._logTag + "build_fwd_header UnicodeEncodeError")
            # logger.error(self._logTag + "build_fwd_header UnicodeEncodeError")
            BBS_LOG.error(log_tag + f"{e}")
            BBS_LOG.error(log_tag + f"  ret:  {ret}")
            return b'', ret_bids

    def get_fwd_q_msg(self, bbs_call: str, bid: str) -> dict:
        """ Copy of a queue entry without the mail bytes (W0RLI forward builds its SEND line from it) """
        msg2fwd = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {})
        return {k: val for k, val in msg2fwd.items() if k not in ('comp_msg', 'text_msg')}

    def bbs_get_msg2fwd_by_BID(self, bbs_call: str, bid: str):
        msg2fwd = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_q', {}).get(bid, {})
        if not msg2fwd:
            return b''
        bin_mode = msg2fwd.get('bin_mode')
        if bin_mode:
            return msg2fwd.get('comp_msg', b'')
        return msg2fwd.get('text_msg', b'')

    def is_bid_in_db(self, bid_mid: str):
        if not bid_mid:
            return FWD_RESP_ERR
        # PRIO 58a: also BIDs of mails no longer stored (BID table: own and foreign)
        ret = bool(self._db.bbs_check_mid_exists(bid_mid)) or self._bids().known(bid_mid)
        return FWD_RESP_TAB[ret]    # +/-

    def passive_held_copy(self, bid) -> int:
        """ PRIO 121 (live log 28.12.): MSGID of a held copy from the passive forward with this BID (flag 'H' and a
            PF_HEARD: mark), 0 if there is none. Such a copy never went on and may hold an incomplete or forged
            text: the original of the regular forward replaces it (bbs_forward.md 3.6). """
        try:
            row = self._db.bbs_hold_get(str(bid or ''))
            if not row or row[-1] != 'H':
                return 0
            marks = self._db.bbs_get_in_marks(str(bid)) or []
        except Exception as ex:     # noqa: BLE001 - no DB / no hold tables: the BID stays known as before
            log_throttled(BBS_LOG, logging.WARNING, ('bbs_passive_held', type(ex).__name__),
                          self._logTag + f'passive held copy of {bid}: {ex!r}')
            return 0
        if not any(str(m).startswith(MARK_HEARD) for m in marks):
            return 0
        return int(row[0] or 0)

    def replace_passive_copy(self, bid, copy_id: int, log_tag: str = '') -> bool:
        """ PRIO 121: the original of a held passive copy (copy_id, taken before the original was stored) is in: the
            copy goes - only after the original is in and only that MSGID, so no mail is ever lost and an original
            held by a rule stays. Its PF_HEARD: marks go to the original (the heard stations have the mail). """
        tag = log_tag or self._logTag
        try:
            rows = self._db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (str(bid),)) or ()
            ids = {int(r[0]) for r in rows}
            if copy_id not in ids or len(ids) < 2:          # the original is not in: never delete the only text
                return False
            heard = [m for m in (self._db.bbs_get_in_marks(str(bid)) or []) if str(m).startswith(MARK_HEARD)]
            self._db.bbs_trash_in_msg_by_MID([copy_id])
            if heard:
                self._db.bbs_add_in_marks(str(bid), heard)
        except Exception as ex:     # noqa: BLE001 - the copy stays held next to the original, the sysop sees both
            BBS_LOG.warning(tag + f"BID {bid}: held passive copy not replaced ({ex!r})")
            return False
        BBS_LOG.info(tag + f"BID {bid}: the held passive copy (MSGID {copy_id}) is replaced by the original of the "
                           "regular forward")
        return True

    # PRIO 58a: own BIDs from the BID table (bbs/bbs_bid.py)
    def _bids(self) -> OwnBids:
        bids = getattr(self, '_own_bids', None)
        call = str((getattr(self, '_pms_cfg', {}) or {}).get('user', '') or '')
        if bids is None or bids._db is not self._db or bids._call != call.split('-')[0].upper():
            bids = self._own_bids = OwnBids(self._db, call)
        return bids

    def _new_own_bid(self, mid) -> str:
        return self._bids().new_bid(mid)

    def note_rx_bid(self, bid, msg_ref=None):
        """ A foreign mail was stored: its BID stays known after the mail is gone """
        self._bids().note_foreign(bid, msg_ref)

    # PRIO 88 stage 2: 7plus parts in PN to the own calls are collected (bbs_7plus_rx, spec bbs_forward.md 3.10)
    def sevenplus_inbox(self):
        inbox = getattr(self, '_7plus_inbox', None)
        if inbox is None:
            from bbs.bbs_7plus_rx import SevenPlusInbox
            from cfg.constant import CFG_bbs_data_path
            inbox = self._7plus_inbox = SevenPlusInbox(CFG_bbs_data_path + 'files', self._attach_calls,
                                                       unzip_on=self._attach_unzip_on,
                                                       on_change=self._attach_changed)
        return inbox

    def _attach_changed(self):
        """ PRIO 88 stage 4: the attachment snapshots of the facade are built again (bbs/bbs_ui_port.py) """
        events = getattr(self._port_handler, 'ui_events', None)
        if events is not None:
            events.publish('bbs_attach_changed')

    def _attach_calls(self) -> list:
        """ PN to these calls are collected: the sysop stations and the BBS sysop """
        cfg = getattr(self, '_pms_cfg', {}) or {}
        return list(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)) + [str(cfg.get('sysop', '') or '')]

    def _attach_unzip_on(self) -> bool:
        return (getattr(self, '_pms_cfg', {}) or {}).get('attach_unzip', False) is True

    def note_rx_mail(self, msg: dict):
        """ A mail was stored (forward, passive forward, local delivery). Cheap: only looks, never raises. """
        try:
            self.sevenplus_inbox().offer(msg or {})
        except Exception as ex:     # noqa: BLE001  the mail is stored; collecting is a side job
            BBS_LOG.error(self._logTag + f'7plus: note failed ({type(ex).__name__})')

    def note_rx_footer(self, msg: dict, partner: str = '') -> bool:
        """ PRIO 90 (bbs_mail_fusszeile 3.4/3.5): the footer at the very end of a mail stored here - a bulletin, or
            a PN to this box - as unconfirmed hint into the user DB entry of the sender BBS (UserDB/userdb_mail_hint:
            existing entries only, 1 write per BBS and hour). partner: the connected, authenticated forward partner
            that delivered it (USERDB>KOORDINATION-156 SOLL 1): read only when it is the mail's own sender BBS, and
            stored under the partner's call - a forged @BBS of a mail never sets another station's hint. Never for
            held mails, never for own mails. Gives nothing rights, never a format or charset. Never raises; True if
            a hint was stored. """
        try:
            msg = msg or {}
            partner = str(partner or '').strip().upper().split('-')[0]
            if not partner:
                return False
            if msg.get('hold') or str(msg.get('flag') or '') == 'H':
                return False
            own = str((self._pms_cfg or {}).get('user', '')).strip().upper().split('-')[0]
            typ = str(msg.get('message_type') or '').upper()
            to_bbs = str(msg.get('recipient_bbs') or '').strip().upper().split('.')[0].split('-')[0]
            if typ not in ('P', 'B') or (typ == 'P' and to_bbs not in ('', own)):
                return False                    # a PN in transit: never read (3.4)
            sender_bbs = str(msg.get('sender_bbs') or '').strip().upper().split('.')[0].split('-')[0]
            if not sender_bbs or sender_bbs == own or sender_bbs != partner or not submit.is_call(partner):
                return False                    # not delivered by its own sender BBS: never read
            body = msg.get('msg', b'')
            text = body.decode('latin-1') if isinstance(body, (bytes, bytearray)) else str(body or '')
            from bbs.bbs_mail_footer import parse_footer
            hint = parse_footer(text.replace('\r\n', '\r').replace('\n', '\r'))
            if hint is None:
                return False
            from UserDB.userdb_mail_hint import store_mail_hint
            return bool(store_mail_hint(self.get_userDB(), partner, hint, time.time()))
        except Exception as ex:     # noqa: BLE001  the mail is stored; the hint is a side note (5.2)
            log_throttled(BBS_LOG, logging.WARNING, 'mail_footer_hint', self._logTag + f'Mail footer hint: {ex!r}')
            return False

    def update_msg(self, msg_struc: dict, flags=None):
        """ an own draft / template again; flags: what the row may be (None: draft or template, the DB's
            OUT_EDIT_FLAGS; bbs.msg_save passes ('E',)) """
        if not msg_struc.get('mid', ''):
            return False
        msg_struc['message_size'] = int(len(msg_struc['msg']))
        if flags is None:
            return self._db.bbs_update_out_msg(msg_struc)
        return self._db.bbs_update_out_msg(msg_struc, flags=tuple(flags))

    ####################################################################################
    def note_fwd_error(self, bbs_call: str, text: str):
        """ Last forward error for fwd_state() (system schema), memory only """
        self._last_fwd_error = (f"{bbs_call}: {text}"[:80], time.time())
        self._st().note_error(bbs_call, text)

    # PRIO 58b: status overview and the sysop actions of its partner lines
    def note_event(self, kind: str, partner: str = '', text: str = '', bid: str = '', severity: str = 'info'):
        """ PRIO 119 (b): one event of the BBS event log (bbs_events; memory, any thread, never raises) """
        try:
            self._st().log.add(kind, partner, text, bid, severity)
        except Exception as ex:     # noqa: BLE001 - the log is a view, never a reason to stop
            log_throttled(BBS_LOG, logging.WARNING, ('bbs_event', type(ex).__name__), self._logTag + f'event: {ex!r}')

    def get_events(self, **query) -> dict:
        """ PRIO 119 (b): the event log (bbs_events.EventLog.query: kinds, partner, severity, since_seq, limit);
            ValueError for a wrong argument """
        return self._st().log.query(**query)

    def _st(self) -> BBSStatus:
        """ The overview model; created on first use for BBS objects built without __init__ (tests) """
        status = getattr(self, '_status', None)
        if status is None:
            status = self._status = BBSStatus()
        return status

    def get_status_snapshot(self) -> dict:
        """ Overview from memory (no DB), any thread; cached for 1 s """
        now = time.time()
        cached = getattr(self, '_status_snap', None)
        if cached is not None and now - cached['ts'] < 1.0:
            return cached
        snap = self._st().snapshot(self, now)
        self._status_snap = snap
        return snap

    def note_fwd_offset(self, fwd_id: str) -> int:
        """ R42 BBS hunt: counts the '!offset' answers (resume not negotiated) per forward entry; at
            BBSConnection.FWD_OFFSET_MAX the entry is given up and its count starts again """
        counts = self.__dict__.setdefault('_fwd_offset_c', {})
        count = counts.get(fwd_id, 0) + 1
        if count >= BBSConnection.FWD_OFFSET_MAX:
            counts.pop(fwd_id, None)
        else:
            counts[fwd_id] = count
        return count

    def note_fwd_later(self, fwd_id: str) -> tuple:
        """ R83 user finding (bbs_forward.md 3.4.1): one more '=' / missing FS answer for this forward entry.
            -> (count, hours): count = the answers of this kind in all, from the column try at the first one of this
            run (kept over a restart), hours since that first one. BBSConnection gives the mail up ('EL') at its
            limits; any other answer (ack_next_fwd_q) ends the count. """
        counts = self.__dict__.setdefault('_fwd_later_c', {})
        now = time.time()
        entry = counts.get(fwd_id)
        if entry is None:
            try:
                before = int(self._db.bbs_fwd_q_tries(fwd_id) or 0)
            except (AttributeError, TypeError, ValueError):
                before = 0
            entry = counts[fwd_id] = [max(0, before), now]
            self.__dict__.setdefault('_fwd_later_before', {})[fwd_id] = max(0, before)
        entry[0] += 1
        return entry[0], max(0.0, now - entry[1]) / 3600

    def fwd_later_run(self, fwd_id: str) -> tuple:
        """ R83-1 C12 (KOORDINATION>CORE-354): (answers of this run, unix time of its first one) of note_fwd_later -
            the sysop mail tells them apart from the count in all (column try, live 953 over months); (0, 0.0)
            without a count """
        entry = self.__dict__.get('_fwd_later_c', {}).get(fwd_id)
        if not entry:
            return 0, 0.0
        before = int(self.__dict__.get('_fwd_later_before', {}).get(fwd_id, 0) or 0)
        return max(0, int(entry[0]) - before), float(entry[1])

    FWD_GIVEN_UP = ('EL', 'EO', 'EE')       # R83: the flags 'Offer again' takes back to 'F'

    def fwd_reoffer_db(self, fwd_ids: list) -> list:
        """ R83: the sysop's 'Offer again', DB part (worker thread): given-up forward entries (EL / EO / EE) get 'F'
            and try 0. -> [(FWDID, BID, partner)] of the rows changed, for fwd_reoffer_memory in the core round """
        fwd_ids = [str(f) for f in fwd_ids or () if f]
        if not fwd_ids:
            return []
        return list(self._db.bbs_fwd_q_reoffer(fwd_ids, self.FWD_GIVEN_UP) or [])

    def fwd_reoffer_memory(self, rows: list) -> int:
        """ R83: 'Offer again', core round: the counters of those entries end and a given-up memory entry goes, so
            the next build loads the row again ('F'). -> rows taken """
        for fwd_id, bid, call in rows or ():
            self.__dict__.get('_fwd_later_c', {}).pop(fwd_id, None)
            self.__dict__.get('_fwd_later_before', {}).pop(fwd_id, None)
            self.__dict__.get('_fwd_offset_c', {}).pop(fwd_id, None)
            queue = self._fwd_BBS_q.get(call, {}).get('bbs_fwd_q', {})
            if (queue.get(bid) or {}).get('flag', '') in self.FWD_GIVEN_UP:
                del queue[bid]
            BBS_LOG.info(self._logTag + f"Offer again: {bid} to {call} (sysop)")
        if rows:
            self._check_msg2fwd()
        return len(rows or ())

    # KOORDINATION>BBS-83: the reasons of fwd_start, string keys in cfg/string_tab_bbs
    FWD_START_OK, FWD_START_NO_CFG = 'bbs_fwd_start_ok', 'bbs_fwd_start_no_cfg'
    FWD_START_NO_CONNECT, FWD_START_CONNECTED = 'bbs_fwd_start_no_connect', 'bbs_fwd_start_connected'
    FWD_START_RUNNING, FWD_START_FAILED = 'bbs_fwd_start_running', 'bbs_fwd_start_failed'

    def fwd_start(self, bbs_call: str) -> tuple:
        """ Sysop: forward to this partner now (also while blocked, waiting for the timeout or outside the call
            window). -> (ok, reason): reason one of FWD_START_*, a string key, so the GUI can tell the sysop why
            nothing started (KOORDINATION>BBS-83; before: start_autoFwd gave None without a word) """
        bbs_call = str(bbs_call or '').strip().upper()
        cfg = self._fwd_cfg.get(bbs_call)
        if not cfg:
            return False, self.FWD_START_NO_CFG
        if cfg.get('noConnect', False):
            return False, self.FWD_START_NO_CONNECT
        if self._is_bbs_connected(bbs_call):
            return False, self.FWD_START_CONNECTED
        if self._autoconn_running(bbs_call):
            return False, self.FWD_START_RUNNING
        self._st().event('fwd_now', bbs_call, 'forward started by sysop')
        if bbs_call in self._fwd_BBS_q:
            self._fwd_BBS_q[bbs_call]['bbs_fwd_timeout'] = time.time()
        self._status_snap = None
        if self.start_autoFwd(bbs_call, force=True) is None:
            BBS_LOG.warning(self._logTag + f"Forward start by the sysop: {bbs_call} not started (see ConnTask/Sched)")
            return False, self.FWD_START_FAILED
        return True, self.FWD_START_OK

    def fwd_start_all(self) -> dict:
        """ Sysop: fwd_start for every partner with outgoing connect -> {call: (ok, reason)} """
        return {call: self.fwd_start(call) for call, cfg in list(self._fwd_cfg.items())
                if cfg and not cfg.get('noConnect', False)}

    def fwd_now(self, bbs_call: str) -> bool:
        """ Sysop: forward to this partner now (also while blocked or waiting for the timeout); see fwd_start """
        return self.fwd_start(bbs_call)[0]

    def fwd_block(self, bbs_call: str) -> bool:
        """ Sysop: no outgoing forward connect to this partner until fwd_unblock (memory only) """
        if bbs_call not in self._fwd_cfg:
            return False
        self._status_snap = None
        return self._st().block(bbs_call)

    def fwd_unblock(self, bbs_call: str) -> bool:
        """ Sysop: release the block and the error timeout of this partner """
        if bbs_call not in self._fwd_cfg:
            return False
        released = self._st().unblock(bbs_call)
        self._status_snap = None
        self.reset_bbs_timeout_fnc(bbs_call)
        return released

    def fwd_state(self) -> dict:
        """ GUI-35 system schema: cheap state from memory, no DB access, safe from any thread.
            queued may lag behind up to one BBS tasker run (<= 30 s); held is only in the DB (None). """
        queued = 0
        for q_vars in list(self._fwd_BBS_q.values()):
            try:
                queued += len(q_vars.get('bbs_fwd_q', {}))
            except (AttributeError, TypeError):
                pass
        last = self._last_fwd_error
        return dict(
            active=len(self._fwd_connections),
            queued=queued,
            held=None,
            last_error=last[0] if last else None,
            last_error_ts=last[1] if last else None,
            # SY6 (GUI>BBS-58): bytes of all forward links since the start, only rising (a deleted partner keeps
            # its share), the GUI makes the rate of them
            rx_bytes=int(self.__dict__.get('_fwd_bytes', {}).get('bytes_rx', 0)),
            tx_bytes=int(self.__dict__.get('_fwd_bytes', {}).get('bytes_tx', 0)),
        )

    def fwd_partner_info(self) -> dict:
        """ PRIO 101 c (forward window, tab 'Partner'): {call: {bps, measured, runs, aborts, fail_since,
            last_good, balance_pn, bl_group}} of the configured partners, from memory and config only (no DB),
            safe from any thread. bps None: not measured; fail_since / last_good: epoch or None """
        fwd_cfg = dict(getattr(self, '_fwd_cfg', {}) or {})
        try:
            groups = bl_group.groups(fwd_cfg, getattr(self, '_pms_cfg', {}) or {})
        except Exception as ex:     # noqa: BLE001 - the window shows no group then
            log_throttled(BBS_LOG, logging.WARNING, 'fwd_partner_info_groups', self._logTag +
                          f'forward window: BL groups not readable ({type(ex).__name__})')
            groups = {}
        group_of = {call: name for name, calls in groups.items() for call in calls}
        status = getattr(self, '_status', None)
        ret = {}
        for call, cfg in fwd_cfg.items():
            if not cfg:
                continue
            speed = status.speed(call) if status is not None else {}
            ret[str(call)] = dict(
                bps=speed.get('bps'), measured=int(speed.get('measured', 0) or 0),
                runs=int(speed.get('runs', 0) or 0), aborts=int(speed.get('aborts', 0) or 0),
                fail_since=status.fail_since(call) if status is not None else None,
                last_good=status.last_good(call) if status is not None else None,
                balance_pn=(cfg or {}).get('fwd_balance_pn', False) is True if isinstance(cfg, dict) else False,
                bl_group=str(group_of.get(call, '')))
        return ret

    def set_error(self, bbs_call: str):
        self.note_fwd_error(bbs_call, 'session error')
        try:
            self._fwd_BBS_q[bbs_call]['bbs_fwd_error_c'] += 1
        except Exception as ex:
            logger.error(f"Error set Error Counter for: {bbs_call}")
            logger.error(ex)
            BBS_LOG.error(ex)
        self.set_bbs_statistic(bbs_call, 'connect_e', 1)

    ###################################################################################
    def get_fwd_connections(self):
        return self._fwd_connections

    ####################################################################################
    # Get it
    def get_fwd_partner_calls(self) -> list:
        """ Calls of the configured forward partners, sorted (menu 'Start forward now ...') """
        return sorted(str(call) for call, cfg in dict(getattr(self, '_fwd_cfg', {}) or {}).items() if cfg)

    def get_fwdCfg(self, fwd_bbs_call: str):
        """ The partner entry for this call (key, base call or full call with SSID): the same entry the partner
            check takes (bbs_fwd_partner.partner_key, H48F-BBS-2); {} if none or not unique. """
        cfgs = self._fwd_cfg
        if fwd_bbs_call in cfgs:            # a key as before (queue, status, scheduler)
            return cfgs.get(fwd_bbs_call, {})
        key, _several = partner_key(cfgs, fwd_bbs_call)
        return cfgs.get(key, {}) if key is not None else {}

    def get_bbsQ_vars(self):
        return self._fwd_BBS_q

    def get_fwd_q_first_seen(self, fwd_id: str):
        """ PRIO 87: epoch this forward entry was first queued since start, None if unknown (memory) """
        return dict(self.__dict__.get('_fwd_q_seen') or {}).get(fwd_id)

    def get_start_ts(self):
        """ PRIO 87: epoch of the BBS start, None for a BBS built without __init__ (tests) """
        return self.__dict__.get('_start_ts')

    def get_fwd_route_data(self, now=None) -> dict:
        """ PRIO 87 route audit (statistics provider DEV-Statistik): read only, see bbs/fwd_route_data """
        from bbs.fwd_route_data import build
        return build(self, now)

    def get_fwdPort_vars(self):
        return self._fwd_ports

    def get_l_since_last(self, call: str, mark_call: str = '') -> list:
        """ B3 'L' like FBB/OpenBCM: own PN and bulletins (rows like get_ll) newer than the last L of
            mark_call (default call), newest first. The mark moves on to the newest mail listed.
            call is whose PN are listed ('-' for a guest without login: bulletins only). """
        rows = list(self._db.bbs_get_ll(call) or [])
        key = str(mark_call or call or '').upper().split('-')[0]
        with self._last_l_lock:
            last = self._last_l.get(key, 0)
            new = [row for row in rows if int(row[0]) > last]
            if new:
                self._last_l[key] = max(int(row[0]) for row in new)
        return new

    def get_ll(self, numbers: int ,call: str):
        return self._db.bbs_get_ll(call)[:numbers]

    def get_l_from(self, from_call: str):
        return self._db.bbs_get_l_from(from_call)

    def get_l_to(self, to_call: str, own_call: str):
        return self._db.bbs_get_l_to(to_call, own_call)

    def get_l_at(self, to_bbs: str, own_call: str):
        return self._db.bbs_get_l_at(to_bbs, own_call)

    def get_active_fwd_q_tab(self, active_only=None):
        """ GUI forward queue. active_only True/False: filtered in the DB (R46); None: the whole table as before """
        if active_only is None:
            return self._db.pms_get_active_fwd_q_for_GUI()
        return self._db.pms_get_fwd_q_for_GUI(active_only=bool(active_only))

    def get_fwd_q_tab(self):
        return self._db.bbs_get_fwd_q_Tab_for_GUI()

    def get_out_tab(self):
        return self._db.bbs_get_out_Tab_for_GUI()

    def get_fwd_q_tab_pms(self):
        local_user = list(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP))
        return self._db.bbs_get_fwd_q_Tab_for_PMS(pms_user=local_user)

    def get_fwd_q_tab_bbs(self):
        return self._db.bbs_get_fwd_q_Tab_for_BBS_gui()

    def get_hold_tab_bbs(self):
        return self._db.bbs_get_hold_Tab_for_BBS_gui()

    def get_trash_tab_bbs(self):
        return  (self._db.bbs_get_trash_inTab_for_BBS_gui(),
                 self._db.bbs_get_trash_outTab_for_BBS_gui())

    def get_pn_msg_tab_by_call(self, call: str):
        return self._db.bbs_get_pn_msg_Tab_by_call(call)

    def get_pn_msg_tab(self):
        return self._db.bbs_get_pn_msg_Tab_for_GUI()

    def get_pn_msg_tab_pms_user(self):
        local_user = list(POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP))
        return self._db.bbs_get_pn_msg_Tab_for_PMS(pms_user=local_user)

    def get_bl_msg_tab(self):
        return self._db.bbs_get_bl_msg_Tab_for_GUI()

    def get_bl_msg_tabCLI(self):
        return self._db.bbs_get_bl_msg_Tab_for_CLI()

    def get_bl_msg_fm_BID(self, bid):
        data = self._db.bbs_get_bl_msg_for_GUI(bid)
        if not data:
            return {}
        return {
            'typ':          data[0][15],
            'bid':          data[0][1],
            'from_call':    data[0][2],
            'from_bbs':     data[0][3],
            'to_call':      data[0][4],
            'to_bbs':       data[0][5],
            'size':         data[0][6],
            'subject':      data[0][7],
            'header':       data[0][8],
            'msg':          data[0][9],
            'path':         data[0][10],
            'time':         data[0][11],
            'rx-time':      data[0][12],
            'new':          data[0][13],
            'flag':         data[0][14],
        }

    def set_in_msg_notNew(self, bid):
        self._db.bbs_set_in_msg_notNew(bid)

    def set_all_bl_msg_notNew(self):
        self._db.bbs_set_all_bl_msg_notNew()

    def get_pn_msg_fm_BID(self, bid):
        data = self._db.bbs_get_in_msg_by_BID(bid)
        if not data:
            return {}
        return {
            'typ':          data[0][15],
            'bid':          data[0][1],
            'from_call':    data[0][2],
            'from_bbs':     data[0][3],
            'to_call':      data[0][4],
            'to_bbs':       data[0][5],
            'size':         data[0][6],
            'subject':      data[0][7],
            'header':       data[0][8],
            'msg':          data[0][9],
            'path':         data[0][10],
            'time':         data[0][11],
            'rx-time':      data[0][12],
            'new':          data[0][13],
            'flag':         data[0][14],
        }

    def set_all_pn_msg_notNew(self):
        self._db.bbs_set_all_pn_msg_notNew()

    def set_all_pms_pn_msg_notNew(self):
        """ U9: 'all read' in the PMS tab: only the PNs that tab shows (to the local sysop calls), not every PN """
        for call in POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP):
            self._db.bbs_set_all_pn_msg_notNew_for_call(str(call))

    def set_all_pn_msg_notNew_by_call(self, call: str):
        self._db.bbs_set_all_pn_msg_notNew_for_call(call)

    def get_new_pn_count_by_call(self, call: str):
        return self._db.bbs_get_new_pn_msgCount_for_Call(call)

    def get_pn_msg_by_id(self, msg_id: int, call: str):
        return self._db.bbs_get_pn_msg_by_msg_id(msg_id=msg_id, call=call)

    def get_bl_msg_by_id(self, msg_id: int):
        return self._db.bbs_get_bl_msg_by_msg_id(msg_id=msg_id)

    def get_out_msg_fm_BID(self, bid):
        data = self._db.bbs_get_out_msg_for_GUI(bid)
        if not data:
            return {}
        return {
            'bid': data[0][1],
            'from_call': data[0][2],
            'from_bbs': data[0][3],
            'from_bbs_call': data[0][4],
            'to_call': data[0][5],
            'to_bbs': data[0][6],
            'fwd_bbs': data[0][7],
            'size': data[0][8],
            'subject': data[0][9],
            'header': data[0][10],
            'msg': data[0][11],
            # 'path': data[0][9],
            'time': data[0][12],
            'tx-time': data[0][13],
            'typ': data[0][15],
            'flag': data[0][16],
        }

    def get_trash_msg_fm_BID(self, mid, tag='IN'):
        if tag == 'IN':
            data = self._db.bbs_get_in_msg_by_MID(mid)
        else:
            data = self._db.bbs_get_out_msg_by_MID(mid)
        if not data:
            return {}
        if tag == 'IN':
            return {
                'typ':          data[0][0],
                'bid':          data[0][1],
                'from_call':    data[0][2],
                'from_bbs':     data[0][3],
                'to_call':      data[0][4],
                'to_bbs':       data[0][5],
                'size':         data[0][6],
                'subject':      data[0][7],
                'header':       data[0][8],
                'msg':          data[0][9],
                'path':         data[0][10],
                'time':         data[0][11],
                'rx-time':      data[0][12],
                'new':          data[0][13],
                'flag':         data[0][14],
            }
        return {
            'typ':          data[0][0],
            'bid':          data[0][1],
            'from_call':    data[0][2],
            'from_bbs':     data[0][3],
            'to_call':      data[0][4],
            'to_bbs':       data[0][5],
            'size':         data[0][6],
            'subject':      data[0][7],
            'header':       data[0][8],
            'msg':          data[0][9],
            'path':         '',
            'time':         data[0][10],
            'rx-time':      data[0][11],
            'new':          '',
            'flag':         data[0][12],
        }


    def get_pms_cfg(self):
        if not self._pms_cfg:
            self._pms_cfg = POPT_CFG.get_BBS_cfg()
        return dict(self._pms_cfg)

    # not reentrant on purpose: nothing called under it saves the config (apply_cfg_change -> change(); the NETX
    # dry run route_why_box with a trace never writes - review F10). A save path inside it would deadlock.
    _APPLY_LOCK = threading.Lock()

    # B39 (bbs_forward.md 3.27): the fixed route of the message center = the call / BBS rule of one partner
    def man_routes(self) -> list:
        from bbs import bbs_man_route
        return bbs_man_route.routes(POPT_CFG.get_BBS_cfg())

    def man_route_set(self, kind: str, value: str, partner: str) -> tuple:
        """ -> (ok, errors, moved_from): the value only at this partner, saved over apply_cfg (all its checks) """
        from bbs import bbs_man_route
        old = POPT_CFG.get_BBS_cfg()
        new, moved = bbs_man_route.set_route(old, kind, value, partner)
        if new == old:
            return True, [], []                 # SECURITY>BBS-131 KANN 1: already so - nothing written (P164)
        ok, errors, _pending = self.apply_cfg(new, way='bbs.man_route_set')
        if ok:
            BBS_LOG.info(self._logTag + f"Fixed route: {kind} {value} over {partner}"
                         + (f" (was {', '.join(moved)})" if moved else ''))
            self._man_route_audit('bbs_man_route_set', kind, value, partner=partner, moved_from=moved)
        return bool(ok), errors, moved if ok else []

    def man_route_del(self, kind: str, value: str) -> tuple:
        """ -> (ok, errors, removed_from) """
        from bbs import bbs_man_route
        new, removed = bbs_man_route.del_route(POPT_CFG.get_BBS_cfg(), kind, value)
        if not removed:
            return True, [], []
        ok, errors, _pending = self.apply_cfg(new, way='bbs.man_route_del')
        if ok:
            BBS_LOG.info(self._logTag + f"Fixed route removed: {kind} {value} (was {', '.join(removed)})")
            self._man_route_audit('bbs_man_route_del', kind, value, removed_from=removed)
        return bool(ok), errors, removed if ok else []

    @staticmethod
    def _man_route_audit(action: str, kind: str, value: str, **detail):
        """ RECHTE>BBS-10 SOLL: one audit entry per change of a fixed route (it steers mail of others) """
        try:
            from core.security import get_security
            get_security().audit('bbs', action, kind=str(kind), value=str(value).upper(),
                                 **{k: (list(v) if isinstance(v, (list, tuple)) else str(v).upper())
                                    for k, v in detail.items()})
        except Exception as ex:      # noqa: BLE001 - the change is saved; the audit never breaks it
            BBS_LOG.warning(f"Fixed route: audit not written ({ex!r})")

    def apply_cfg(self, cfg: dict, way: str = 'bbs.cfg_apply') -> tuple:
        """ One save path for GUI, CLI, Web, wizard (BS1b). -> (ok, errors, pending).
            Errors (bbs/bbs_cfg_check.check_all): nothing set, nothing saved. Else the config is set and saved, and
            the BBS reinits; pending=True while a forward session runs (the reinit waits for its end). way: the
            command for the audit of the sharing switches (bbs_share_audit, one line per change). """
        return self.apply_cfg_change(lambda _old: (cfg, ''), way)[:3]

    def apply_cfg_change(self, change, way: str) -> tuple:
        """ apply_cfg for a change made on the config as it is at that moment: change(cfg) -> (new cfg or None,
            note) runs under _APPLY_LOCK, so no save of another path is lost in between (NETX stage 2, 3.6.2).
            -> (ok, errors, pending, note); new None: nothing written, (False, [], False, note) """
        from bbs import bbs_cfg_compat, bbs_share_audit
        with self._APPLY_LOCK:
            before = POPT_CFG.get_BBS_cfg()
            cfg, note = change(before)
            if cfg is None:
                return False, [], False, note
            ok, errors, _warnings, new = bbs_cfg_check.prepare(cfg, POPT_CFG)
            if not ok:
                return False, errors, False, note
            POPT_CFG.set_BBS_cfg(new)
            self.set_pms_cfg()
            POPT_CFG.request_save()
            pending = bool(self._fwd_connections)
        bbs_share_audit.audit(before, new, way)
        bbs_swap.audit(before, new, way)        # PRIO 185 / SECURITY>BBS-144 b: rule numbers, never a value
        if bbs_cfg_compat.new_key(before or {}, 'route_auto') != bbs_cfg_compat.new_key(new or {}, 'route_auto'):
            self._netx_auto_next = 0            # 3.6.2: the stage changed - the next cron step checks at once
        return True, [], pending, note

    PARTNER_STATE = {ST_ERROR: 'error', ST_BLOCKED: 'blocked', ST_OFF: 'pms'}

    def get_partner_speeds(self) -> dict:
        """ PRIO 58d: {call: dict(bps, measured, runs, aborts)} of the last forward sessions; memory only, any
            thread (statistics, status view) """
        return self._st().speeds()

    def outgoing_calls_on(self) -> bool:
        """ A-F2: global main switch 'outgoing calls' (pms_cfg auto_conn). Off: no automatic call to any partner
            (queue, schedule, MAIL beacon); partners that call us and the sysop's 'FWD now' still work. """
        return bool((self._pms_cfg or {}).get('auto_conn', True))

    def _note_window_wait(self, call: str, now: float = None):
        """ Block A: mails of `call` wait for a window. Memory only; one warning in the BBS log when the wait
            passes OLD_WARN_H (plan A risk), again after the next wait. """
        now = time.time() if now is None else now
        waits = getattr(self, '_window_wait', None)
        if waits is None:
            waits = self._window_wait = {}
        since, warned = waits.get(call, (now, False))
        if not warned and now - since >= fwd_window.OLD_WARN_H * 3600:
            BBS_LOG.warning(self._logTag + f"{call}: mails wait for the forward window for more than "
                                           f"{fwd_window.OLD_WARN_H} h, check the window")
            warned = True
        waits[call] = (since, warned)

    def window_wait_since(self, call: str):
        """ epoch since when mails of `call` wait for a window, None if not (memory, any thread) """
        ent = (getattr(self, '_window_wait', None) or {}).get(call)
        return ent[0] if ent else None

    def _window_wait_done(self, call: str):
        waits = getattr(self, '_window_wait', None)
        if waits:
            waits.pop(call, None)

    def get_partner_states(self) -> dict:
        """ {call: dict(state, mode, next_try, last_ok, last_err, queued_pn, queued_bl)} for the partner tab, any
            thread; from the status overview (memory only, cached 1 s). state: connected / waiting / error /
            blocked (sysop) / off (no connect and no reverse forward) / pms (forward off).
            Promise to the partner tab (BS3, polled every 2 s in the Tk thread, MULTICAST>BBS-7): never blocks:
            no DB, no file I/O, no lock held by the forward (only the overview's short copy lock). Tested in
            test_bbs_apply_cfg TestPartnerStates.test_no_db_no_file_no_config; tell DEV-Multicast before
            changing it. """
        try:
            snap = self.get_status_snapshot()
        except RuntimeError:            # a queue changed while it was read: the last overview
            snap = getattr(self, '_status_snap', None) or {'partners': []}
        sessions = {c.get_dest_bbs_call(): c for c in list(self._fwd_connections)}
        ret = {}
        for part in snap.get('partners', []):
            call = part['call']
            cfg = self._fwd_cfg.get(call) or {}
            if part['state'] in ACTIVE_STATES:
                state = 'connected'
            elif part['state'] in self.PARTNER_STATE:
                state = self.PARTNER_STATE[part['state']]
            elif cfg.get('noConnect', False) and not cfg.get('reverseFWD', False):
                state = 'off'
            else:
                state = 'waiting'
            conn = sessions.get(call)
            ret[call] = dict(state=state, mode=str(getattr(conn, '_mode', '') or '') if conn else '',
                             next_try=part.get('next_ts'), last_ok=part.get('last_ts') if part.get('last_ok') else None,
                             last_err=part.get('reason', ''), queued_pn=part['q_pn'], queued_bl=part['q_bl'],
                             # Block A: {conn_window/pn_window/bl_window: None open or epoch of the next opening}
                             window=fwd_window.state(cfg), window_wait=self.window_wait_since(call))
        return ret

    PARTNER_EVENT_S = 1.0       # KOORDINATION>BBS-150: at most one bbs_changed(partners) per partner and second
    PARTNER_ERR_CHARS = 80      # the error reason in the signature: cut, numbers and blanks normalized
    PARTNER_STAMP_KEEP_S = 60.0     # throttle stamp of a removed partner: kept this long (gone and back, 1 s)
    _ERR_NUM = re.compile(r'\d+')
    _ERR_BLANK = re.compile(r'\s+')

    @classmethod
    def _err_sig(cls, text) -> str:
        """ KOORDINATION 26.12.: a new error reason is a real change (the GUI shows it), but numbers and times in
            the text (seconds, counters, epochs) must not trigger every round: each digit run is '#' """
        text = cls._ERR_BLANK.sub(' ', cls._ERR_NUM.sub('#', str(text or ''))).strip()
        return text[:cls.PARTNER_ERR_CHARS]

    @classmethod
    def _partner_sig(cls, st: dict) -> tuple:
        """ what makes a real change of a partner for the GUI: state, mode, which windows are closed, waiting for a
            window, the error reason (normalized) - not the times and counters, which move at every round """
        win = st.get('window') or {}
        return (st.get('state'), st.get('mode'), tuple(sorted(str(k) for k, v in win.items() if v is not None)),
                st.get('window_wait') is not None, cls._err_sig(st.get('last_err')))

    def _partner_events_task(self):
        """ KOORDINATION>BBS-150: the forward loop changes bbs.partner_states without an event, so the GUI had to
            poll. In the 2 s cron: bbs_changed(what='partners') when a partner really changed (or came or went),
            at most once per partner and PARTNER_EVENT_S. The first round only takes the baseline. The stamp of a
            removed partner stays (gone and back within a second: one event), dropped after PARTNER_STAMP_KEEP_S. """
        events = getattr(self._port_handler, 'ui_events', None)
        if events is None:
            return
        sigs = {call: self._partner_sig(st) for call, st in (self.get_partner_states() or {}).items()}
        last = getattr(self, '_partner_sigs', None)
        if last is None:
            self._partner_sigs, self._partner_event_ts = dict(sigs), {}
            return
        now, sent = time.monotonic(), self._partner_event_ts
        due = [call for call in set(sigs) | set(last) if sigs.get(call) != last.get(call)
               and now - sent.get(call, float('-inf')) >= self.PARTNER_EVENT_S]
        for call in due:
            sent[call] = now
            if call in sigs:
                last[call] = sigs[call]
            else:
                last.pop(call, None)
        for call in [c for c, ts in sent.items() if c not in last and now - ts >= self.PARTNER_STAMP_KEEP_S]:
            sent.pop(call, None)
        if due:
            events.publish('bbs_changed', what='partners')

    def set_pms_cfg(self):
        self._pms_cfg_hasChanged = True
        logger.info(self._logTag + "Config has changed, awaiting reinit.")
        BBS_LOG.info("Config has changed, awaiting reinit.")

    def get_sv_msg_tab(self):
        return self._db.bbs_get_sv_msg_Tab_for_GUI()

    def get_sv_msg_fm_BID(self, mid):
        data = self._db.bbs_get_sv_msg_for_GUI(mid)
        if not data:
            return {}
        return {
            'mid': data[0][0],
            'bid': data[0][1],
            'from_call': data[0][2],
            'from_bbs': data[0][3],
            'from_bbs_call': data[0][4],
            'to_call': data[0][5],
            'to_bbs': data[0][6],
            'to_bbs_call': data[0][7],
            'size': data[0][8],
            'subject': data[0][9],
            'header': data[0][10],
            'msg': data[0][11],
            'time': data[0][12],
            'tx-time': data[0][13],
            'utctime': data[0][14],
            'typ': data[0][15],
            'flag': data[0][16],
        }

    def mark_read(self, call: str, mid) -> bool:
        """ Web (any thread, webmail stage 2): mark the user's own PN as read, like 'R' at the prompt.
            call = the logged-in call (SSID ignored, like the prompt); never from user input.
            Ownership is checked by the query (to_call); a foreign, deleted or unknown mid answers False
            (the web shows it as 'not there'). Bulletins have no read flag per user: False. """
        call, mid = self._own_mail_args(call, mid)
        if not call:
            return False
        msg = self._db.bbs_get_pn_msg_by_msg_id(msg_id=mid, call=call)
        if not msg:
            return False
        self._db.bbs_set_in_msg_notNew(msg[0][1])
        return True

    def delete_own(self, call: str, mid) -> bool:
        """ Web (any thread, webmail stage 2): delete the user's own received PN, like 'K' at the prompt:
            local only (flag DL), no kill forward. Ownership in the query; foreign or unknown mid: False. """
        call, mid = self._own_mail_args(call, mid)
        if not call:
            return False
        ok = bool(self._db.bbs_del_pn_in_msg_by_IDs([mid], call))
        if ok:
            BBS_LOG.info(getattr(self, '_logTag', '') + f"Web: {call} deleted mail {mid}")     # LOGS>BBS-4 W2
        return ok

    @staticmethod
    def _own_mail_args(call, mid) -> tuple:
        call = str(call or '').upper().split('-')[0]
        try:
            mid = int(mid)
        except (TypeError, ValueError):
            return '', 0
        if mid <= 0 or not submit.is_call(call):
            return '', 0
        return call, mid

    def del_old_pn_msg_by_call(self, call: str):
        return self._db.bbs_del_old_pn_msg_by_call(call)

    def del_pn_in_by_IDs(self, msg_ids: list, call: str):
        return self._db.bbs_del_pn_in_msg_by_IDs(msg_ids, call)

    def del_in_by_BID(self, bid):
        return self._db.bbs_del_in_msg_by_BID(bid)

    def del_in_by_BID_list(self, bid_list: list):
        return self._db.bbs_del_in_msg_by_BID_list(bid_list)

    def del_out_by_BID_list(self, bid_list: list):
        return self._db.bbs_del_out_msg_by_BID_list(bid_list)

    def del_trash_in_by_BID(self, mid: list):
        return self._db.bbs_trash_in_msg_by_MID(mid)

    def del_trash_out_by_BID(self, mid: list):
        return self._db.bbs_trash_out_msg_by_MID(mid)

    def del_out_by_BID(self, bid):
        return self._db.bbs_del_out_msg_by_BID(bid)

    def del_sv_by_MID(self, mid):
        return self._db.bbs_del_sv_msg_by_MID(mid)

    def del_fwd_q_by_FWD_ID(self, fwdid_list: list):
        return self._db.bbs_del_fwdQ_by_FWDID(fwdid_list)

    def set_bid(self, bid):
        return self._db.pms_set_bid(bid)

    def get_bid(self):
        return self._db.pms_get_bid()

    ##########################################
    # KOORDINATION>BBS-106 repair: bulletins stored with an empty @BBS before the fix (bbs/bbs_empty_at.py)
    def empty_at_preview(self) -> list:
        """ read only: [{mid, bid, from_call, from_bbs, to_call, subject, rx_time, flag, proposal}]; proposal is the
            @BBS of the FB/FA proposal when the BBS logs still have it, else '' """
        return bbs_empty_at.preview(self._db, self._pms_cfg.get('user', ''), log_dir=CFG_logging_path)

    def empty_at_apply(self, mids, to_bbs: str, by: str = '') -> list:
        """ explicit sysop command only: set the @BBS, then the forward check runs again -> [mid changed] """
        changed = bbs_empty_at.apply(self._db, mids, to_bbs, by)
        if changed:
            self._in_msg_fwd_check()
        return changed

    def get_db(self):
        return self._db

    def get_userDB(self):
        return self._port_handler.get_userDB()

    def commit_db(self):
        self._db.db_commit()

    def get_port_handler(self):
        return self._port_handler

    ############################################
    # Statistics
    def set_bbs_statistic(self, bbs_call: str, stat_key: str, val: int):
        totals = self.__dict__.get('_fwd_bytes')
        if totals is not None and stat_key in totals and isinstance(val, int) and val > 0:
            totals[stat_key] += val         # SY6: also for a partner without statistic (the bytes went on air)
        bbs_stat = self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_statistic', {})
        if not bbs_stat:
            logger.error(f'BBS-Statistic not found for: {bbs_call}')
            BBS_LOG.error(f'BBS-Statistic not found for: {bbs_call}')
            return
        if stat_key not in bbs_stat:
            logger.error(f'BBS-Statistic Key({stat_key}) not found in: {bbs_call} Stat')
            BBS_LOG.error(f'BBS-Statistic Key({stat_key}) not found in: {bbs_call} Stat')
            return
        try:
            bbs_stat[stat_key] += val
        except Exception as ex:
            logger.error(f'BBS-Statistic Error({bbs_call}): {ex}')
            BBS_LOG.error(f'BBS-Statistic Error({bbs_call}): {ex}')
            return
        hourly = self.__dict__.get('fwd_hourly')
        if hourly is not None:
            try:
                hourly.add(f'{stat_key}:{bbs_call}', int(val))
            except (TypeError, ValueError) as ex:
                BBS_LOG.error(f'BBS-Statistic hourly ({bbs_call}, {stat_key}): {ex!r}')

    # counting patch (KOORDINATION>BBS-52, DEV-Config CONFIG-39): keys a config before 7ebed756 does not have
    OPT_STAT_KEYS = ('mail_rx_no', 'mail_tx_no', 'connect_fail', 'sessions_fbb', 'sessions_w0rli')

    def count_opt_statistic(self, bbs_call: str, stat_key: str, val: int = 1):
        """ like set_bbs_statistic for the optional keys: silent while the stored statistic lacks the key """
        if stat_key not in self._fwd_BBS_q.get(bbs_call, {}).get('bbs_fwd_statistic', {}):
            return
        self.set_bbs_statistic(bbs_call, stat_key, val)

    def _save_bbs_statistic(self):
        for bbs_call, fwd_BBS_q in self._fwd_BBS_q.items():
            POPT_CFG.set_fwd_statistics(
                bbs_call=bbs_call,
                stat_dict=fwd_BBS_q.get('bbs_fwd_statistic', getNew_fwdStatistic_cfg())
                )

    def reset_bbs_statistic(self):
        for bbs_call, fwd_BBS_q in self._fwd_BBS_q.items():
            fwd_BBS_q['bbs_fwd_statistic'] = getNew_fwdStatistic_cfg()


class _WpPart:
    """ the WP part of one NETX run (bbs_netx.md 3.2.3): its lines; take(n) once part 1 with the first n is queued,
        separate() when not one fits beside the block """
    def __init__(self, bbs, wp_out, rows_fnc, call, cursor, new_cursor, keep):
        self._bbs, self._wp_out, self._rows_fnc = bbs, wp_out, rows_fnc
        self._call, self._cursor, self._new_cursor, self._keep = call, cursor, new_cursor, keep
        self.lines = [line for line, _used in keep]

    def take(self, n: int):
        if n >= len(self._keep):
            cursor = self._new_cursor
        else:                       # the rest waits behind the cursor: the user DB's cursor after the rows sent
            _rows, cursor = self._rows_fnc(self._cursor, self._keep[n - 1][1])
        self._wp_out.sent(self._call, cursor, time.time())
        BBS_LOG.info(self._bbs._logTag + f'WP to {self._call}: {n} line(s) in the NETX mail')

    def separate(self):
        self._wp_out.go_alone(self._call)
