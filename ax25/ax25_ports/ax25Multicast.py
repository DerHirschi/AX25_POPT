"""
Idea: "Multicast" Server handels all Connections in Virtual Channels and
      echos all Frames to other Clients in Virtual Channels
TODO:
    ✓ Timeout (Nicht mehr gehört seit) für Members, sonst Datenschleuder
    - Remote CMDs Registrieren
    ✓ Remote CMDs IP/DNS Eingeben
    - StringVars
    ✓ Baken
    - Baken an Kanal
    ✓ Private Channel
    ✓ MCast-Server Call fm StatCFG
    ✓ Config GUI
    ✓ Feste DN bevorzugen
    ✓ save configs wenn MCast beendet
"""
import copy
import logging
import functools
import threading
import time
from types import SimpleNamespace

from ax25.ax25Error import AX25DeviceERROR, MCastInitError
from ax25.ax25_ports import port_events
from cfg.default_config import getNew_mcast_channel_cfg
from cfg.logger_config import logger
from cfg.log_helpers import mask_host, log_throttled
from cfg.popt_config import POPT_CFG
from core.security import get_security
from fnc.socket_fnc import check_ip_add_format, get_ip_by_hostname
from fnc.str_fnc import get_strTab
from .mcast.limits import WelcomeLimiter, PartnerCache, partner_source, learned_to_drop, REPORT_INTERVAL, \
    WELCOME_MAX_PER_MIN, WELCOME_COOLDOWN_MIN, clamp_cooldown, MemberRateLimiter, MEMBER_MAX_PPS
from .mcast.hosts import HostCache
from .mcast.dupfilter import DupFilter, frame_key


def _fmt_add(axip_add) -> str:
    """ (host, port) -> 'host-<hash>:port' for DEBUG lines (no addresses in the logs) """
    if not axip_add or not axip_add[0]:
        return '-'
    return f'{mask_host(axip_add[0])}:{axip_add[1] if len(axip_add) > 1 else ""}'


# notice to non-members (KOORDINATION>MULTICAST-3), plain ASCII for every terminal
WELCOME_TEXT_DEFAULT = ('-= MCast: Bitte zuerst anmelden: connect $serverCall / '
                        'Please register first: connect $serverCall =-')


def _locked(method):
    """ Serialises access to members/channels: port RX thread, CLI threads, Tk thread, shutdown (B9) """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper



def _is_server_notice(frame, server_call: str) -> bool:
    """ CORE-171: a UI response (source C bit set, destination C bit clear) to the server call or to CH2ALL: how
        a server sends its notices and channel texts (send_UI_frame cmd_poll=(False, ...)). Two servers that do
        not know each other would answer each other's notices without end. Beacons and other UI frames (also
        responses: PoPT sends its UI frames so) to other destinations stay answered; AX.25 v1 frames (both bits
        equal) count as no response. """
    if getattr(getattr(frame, 'ctl_byte', None), 'flag', '') != 'UI':
        return False
    if not getattr(getattr(frame, 'from_call', None), 'c_bit', False) \
            or getattr(getattr(frame, 'to_call', None), 'c_bit', False):
        return False
    to = getattr(frame, 'to_call', None)
    dest = {str(getattr(to, 'call_str', '')), str(getattr(to, 'call', ''))}
    return 'CH2ALL' in dest or bool(server_call and server_call in dest)


class MCastChannel:
    def __init__(self, ch_conf: dict):
        self._ch_conf = copy.deepcopy(dict(ch_conf))
        self._ch_id = ch_conf.get('ch_id', -1)
        # self._ch_member_list = ch_conf.get('ch_members', [])

    def get_ch_members(self):
        return list(self._ch_conf.get('ch_members', []))

    def del_ch_member(self, member_call: str):
        if not member_call:
            return False
        member_list = self.get_ch_members()
        if member_call not in member_list:
            # normal when a member is moved: every channel is asked
            logger.debug(f"MCast CH {self._ch_id}: del member {member_call}: not in this channel")
            return False
        member_list.remove(member_call)
        self._ch_conf['ch_members'] = list(member_list)
        logger.info(f"MCast CH {self._ch_id}: Del member {member_call} fm Channel")
        return True

    def add_ch_member(self, member_call: str):
        if not member_call:
            return False
        member_list = self.get_ch_members()
        if member_call in member_list:
            logger.warning(f"MCast CH {self._ch_id}: add_ch_member() Member {member_call} already exists !")
            return False
        member_list.append(member_call)
        self._ch_conf['ch_members'] = list(member_list)
        logger.info(f"MCast CH {self._ch_id}: Add member {member_call} to Channel")
        return True

    def is_member(self, member_call: str):
        if not member_call:
            return False
        if member_call in self.get_ch_members():
            return True
        return False

    def is_private(self):
        return self._ch_conf.get('ch_private', False)

    def feeds_own(self):
        """ Frames of the own station / RX echo sent on the MCast port go to this channel (question 6) """
        return bool(self._ch_conf.get('ch_rx_feed', False))

    def get_channel_name(self):
        return str(self._ch_conf.get('ch_name', ''))

    def get_channel_conf(self):
        return copy.deepcopy(self._ch_conf)


class ax25Multicast:
    def __init__(self, port_handler):
        ##########################
        self._mcast_port_handler = port_handler
        self._mcast_port = None
        self._lock = threading.RLock()
        self._audit_active = set()      # members active at the last prune: who left within the timeout (B28 A4)
        # growth/flood limits (user decisions 1, 2, 7)
        # notice UI to non-members: once per call/IP and cooldown (N17), total cap with security event
        self._welcome = WelcomeLimiter()
        self._new_report = WelcomeLimiter(interval=REPORT_INTERVAL, max_per_min=20)
        self._brake_reported = 0.0
        # frames per second and member (decision A, 22.12.): a flooding member is not multiplied to all members
        self._member_rate = MemberRateLimiter()
        self._rate_report = WelcomeLimiter(interval=REPORT_INTERVAL, max_per_min=20)
        self._partners = PartnerCache(partner_source(POPT_CFG, port_handler.get_userDB()))
        self._next_prune = 0.0
        # host name members: resolved IPs cached, no lookup per frame (question 5)
        self._hosts = HostCache(lambda host: get_ip_by_hostname(host))
        # duplicate/loop filter, window from the port (question 4)
        self._dup = DupFilter(window=2.0)
        self._dup_last = (None, False)
        self._getTabStr  = lambda str_k: get_strTab(str_k, POPT_CFG.get_guiCFG_language())
        ##########################
        # own deep copy: the RX thread never changes POPT_CFG behind its lock (B9)
        self._mcast_conf: dict              = copy.deepcopy(POPT_CFG.get_MCast_CFG())
        self._mcast_default_ch: int         = self._mcast_conf.get('mcast_default_ch', 0)
        self._mcast_ch_conf: dict           = self._mcast_conf.get('mcast_ch_conf', {})
        self._mcast_server_call: str        = self._get_server_call()
        self._apply_welcome_limits()
        self._mcast_member_add_list: dict   = self._mcast_conf.get('mcast_axip_list', {})
        # addresses set by the sysop or by SETAXIP: frames from another address are dropped (question 3)
        self._fixed_add: set                = set(self._mcast_conf.get('mcast_fixed_add', []) or [])
        self._spoof_limit = WelcomeLimiter(interval=REPORT_INTERVAL, max_per_min=20)
        # 'ip_change' of a member: once per call/IP in 10 min (a call heard alternately from two IPs reported on
        # every frame and pushed other evidence out of the security event buffer, bug hunt 22.12.)
        self._ip_change_limit = WelcomeLimiter(interval=REPORT_INTERVAL, max_per_min=20)
        self._spoof_last = None
        self.spoof_dropped = 0
        # counters since start for mcast_snapshot() / statistics provider 'mcast' (M4)
        self._rx_pkts = 0
        self._tx_pkts = 0
        self._notices = 0
        ##########################
        # Channel Init
        self._mcast_member_timeout = {}
        self._mcast_channels = {}
        self._init_mcast_channels()
        ##########################
        self._ui_frame_cfg = dict(
            own_call=str(self._mcast_server_call),
            add_str='ALL',
            text= b'',
            cmd_poll= (False, False),
            pid=0xF0,
            axip_add=()
        )
        logger.info(f'MCast: Init complete, {self._mcast_summary()}')

    #################################################################
    # Init Stuff
    def _init_mcast_channels(self):
        init_to = (time.time() -
                   (self._mcast_conf.get('mcast_member_timeout', 60) * 60) +
                   (self._mcast_conf.get('mcast_member_init_timeout', 5) * 60))
        logger.debug(f'MCast: Member Init-Timeout: {round((init_to - time.time()) / 60)} Min.')
        if not self._mcast_ch_conf:
            logger.warning("Mcast: No Channels configured. creating new Default Channel")
            self._mcast_ch_conf[0] = getNew_mcast_channel_cfg(0)
        user_db = self._mcast_port_handler.get_userDB()
        for ch_id, conf in self._mcast_ch_conf.items():
            self._mcast_channels[ch_id] = MCastChannel(ch_conf=conf)
            members = conf.get('ch_members', [])
            logger.info(f'MCast: CH {ch_id} ({conf.get("ch_name", "")}): {len(members)} members'
                        + (f": {', '.join(str(m) for m in members)}" if members else ''))
            for member_call in members:
                self._mcast_member_timeout[str(member_call)] = init_to
                # address from the UserDB: fills a missing entry too (spec 3.6; before, only members that already
                # had an entry in mcast_axip_list were looked up)
                if not hasattr(user_db, 'get_AXIP'):
                    continue
                user_db_add: tuple = tuple(user_db.get_AXIP(member_call) or ())
                if len(user_db_add) < 2 or not user_db_add[0]:
                    continue
                mcast_add = self._mcast_member_add_list.get(member_call, ())
                if not mcast_add or not mcast_add[0]:
                    self._update_member_ip_list(member_call, user_db_add)
                    continue
                if user_db_add == mcast_add:
                    continue
                # 'prefer fixed domain names' (spec 3.6): an IP is replaced by the host name of the user DB. The check
                # was inverted: an IP was never replaced (a host name stayed only thanks to _update_member_ip_list)
                if all((check_ip_add_format(mcast_add[0]),
                        not check_ip_add_format(user_db_add[0]))):
                    self._update_member_ip_list(member_call, user_db_add)

        logger.debug('MCast: member addresses: ' + ', '.join(
            f'{member_call}>{_fmt_add(member_add)}' for member_call, member_add in self._mcast_member_add_list.items()))

    @_locked
    def reinit_mcast_cfgs(self):
        self._hosts.clear()
        old_heard = dict(self._mcast_member_timeout)
        old_learned = {call: add for call, add in self._mcast_member_add_list.items()
                       if call not in self._member_set()}
        ##########################
        self._mcast_conf: dict = copy.deepcopy(POPT_CFG.get_MCast_CFG())
        self._mcast_default_ch: int = self._mcast_conf.get('mcast_default_ch', 0)
        self._mcast_ch_conf: dict = self._mcast_conf.get('mcast_ch_conf', {})
        self._mcast_server_call: str = self._get_server_call()
        self._apply_welcome_limits()
        self._mcast_member_add_list: dict = self._mcast_conf.get('mcast_axip_list', {})
        self._fixed_add = set(self._mcast_conf.get('mcast_fixed_add', []) or [])
        if hasattr(self._mcast_port, 'port_id'):
            # duplicate window of the port, edited in the MCast settings (gap audit 22.12.)
            self._dup.set_window(self._get_anti_spam(self._mcast_port.port_id))
        ##########################
        # Channel Init
        self._mcast_member_timeout = {}
        self._mcast_channels = {}
        self._init_mcast_channels()
        # B17: keep what was heard before the reinit (last-heard times, learned non-member addresses)
        for call, add in old_learned.items():
            if call not in self._mcast_member_add_list and call not in self._member_set():
                self._mcast_member_add_list[call] = add
        for call, heard in old_heard.items():
            if call in self._mcast_member_add_list:
                self._mcast_member_timeout[call] = heard
        ##########################
        self._ui_frame_cfg = dict(
            own_call=str(self._mcast_server_call),
            add_str='ALL',
            text=b'',
            cmd_poll=(False, False),
            pid=0xF0,
            axip_add=(),
        )
        logger.info(f'MCast: Reinit complete, {self._mcast_summary()}')

    def _get_server_call(self) -> str:
        """ Server call = the station with CLI type MCAST (user decision, question 8). Without one the server is
            inactive: nothing is learned, forwarded or answered. """
        call = str(POPT_CFG.get_MCast_server_call() or '')
        self._mcast_conf['mcast_server_call'] = call
        if not call:
            # normal without a multicast port: INFO (DEV-Logs LOGS>MULTICAST-1); set_mcast_port warns
            logger.info('MCast: no station with CLI type MCAST configured, multicast server inactive')
        return call

    def is_active(self) -> bool:
        return bool(self._mcast_server_call)

    def _mcast_summary(self) -> str:
        return (f'{len(self._mcast_channels)} channels, {len(self._mcast_member_add_list)} member addresses, '
                f'server {self._mcast_server_call or "-"}')

    def set_mcast_port(self, port):
        if self._mcast_port is not None:
            logger.error(f"MCast: set_port ! Just one MCast possible !")
            raise MCastInitError
        if not hasattr(port, 'port_id'):
            logger.error(f"MCast: set_port ! Attribut Error !")
            raise MCastInitError
        logger.info(f"MCast: Set Multicast to Port {port.port_id}")
        if not self._mcast_server_call:
            # a port has multicast on, but the server cannot work: worth a WARNING
            logger.warning(f'MCast: port {port.port_id} has multicast on, but no station has CLI type MCAST: '
                           f'multicast server inactive')
        self._mcast_port = port
        self._dup.set_window(self._get_anti_spam(port.port_id))

    @staticmethod
    def _get_anti_spam(port_id) -> float:
        """ parm_Multicast_anti_spam of the MCast port in s (0 = duplicate filter off) """
        try:
            return float((POPT_CFG.get_port_CFG_fm_id(port_id) or {}).get('parm_Multicast_anti_spam', 2) or 0)
        except (TypeError, ValueError, AttributeError):
            return 2.0

    def _check_dup(self, frame) -> bool:
        """ Same frame within the anti spam window? Decided once per frame (address update and forwarding) """
        if self._dup_last[0] is frame:
            return self._dup_last[1]
        dup = self._dup.is_dup(frame_key(frame))
        self._dup_last = (frame, dup)
        if dup:
            log_throttled(logger, logging.DEBUG, ('mcast_dup',),
                          f'MCast: duplicate frame dropped (loop/duplicate, {self._dup.dropped} total)')
        return dup

    def get_dup_stats(self) -> dict:
        return dict(window=self._dup.window, dropped=self._dup.dropped, passed=self._dup.passed)

    #################################################################
    # State for GUI/statistics (M4, contract MULTICAST>GUI-1)
    def _heard_within_timeout(self, member_call: str, now: float) -> bool:
        last_seen = self._mcast_member_timeout.get(member_call, 0)
        return now - last_seen <= self._mcast_conf.get('mcast_member_timeout', 60) * 60

    @_locked
    def mcast_snapshot(self) -> dict:
        """ State NOW as a new plain dict: numbers only, no addresses and no calls. Any thread, no DNS/DB,
            O(members); meant to be polled every 2 s (system schema). Counters run since start; keys may be
            added, none is removed. """
        now = time.time()
        members = self._member_set()
        channels = {}
        for ch_id, channel in self._mcast_channels.items():
            channels[ch_id] = len(channel.get_ch_members())
        return {
            'active': bool(self._mcast_server_call) and self._mcast_port is not None,
            'members': len(members),
            'members_active': sum(1 for call in members
                                  if self._mcast_member_add_list.get(call) and self._heard_within_timeout(call, now)),
            'learned': sum(1 for call in self._mcast_member_add_list if call not in members),
            'channels': channels,
            'rx_pkts': int(self._rx_pkts),
            'tx_pkts': int(self._tx_pkts),
            'dups': int(self._dup.dropped),
            'spoofed': int(self.spoof_dropped),
            'notices': int(self._notices),
            'ts': now,
        }

    @_locked
    def mcast_member_rows(self) -> list:
        """ Sysop view (statistics provider 'mcast', not public): one dict per channel member with call,
            channel, seconds since heard (None = never), active, fixed and the host (plain since R83 point 6:
            the statistics facade masks it for a remote client without standing, the system schema drops it) """
        now = time.time()
        rows = []
        for ch_id, channel in self._mcast_channels.items():
            for call in channel.get_ch_members():
                add = self._mcast_member_add_list.get(call, ())
                last_seen = self._mcast_member_timeout.get(call)
                rows.append({
                    'call': str(call),
                    'ch_id': ch_id,
                    'idle_s': (max(0.0, now - last_seen) if last_seen else None),
                    'active': bool(add) and self._heard_within_timeout(call, now),
                    'fixed': call in self._fixed_add,
                    'host': str(add[0]) if add and add[0] else '',
                })
        return rows

    @_locked
    def mcast_channel_rows(self) -> list:
        """ [{ch_id, name, private, rx_feed, members, active}] for the statistics provider """
        now = time.time()
        rows = []
        for ch_id, channel in self._mcast_channels.items():
            members = channel.get_ch_members()
            rows.append({
                'ch_id': ch_id,
                'name': str(channel.get_channel_name() or ''),
                'private': bool(channel.is_private()),
                'rx_feed': bool(channel.feeds_own()),
                'members': len(members),
                'active': sum(1 for call in members
                              if self._mcast_member_add_list.get(call) and self._heard_within_timeout(call, now)),
            })
        return rows

    def get_mcast_port(self):
        return self._mcast_port

    def get_mcast_port_id(self):
        if not hasattr(self._mcast_port, 'port_id'):
            return None
        return self._mcast_port.port_id

    def del_mcast_port(self):
        logger.info(f"MCast: Delete Multicast Port ")
        self._mcast_port = None

    #################################################################
    # CFG Stuff
    def mcast_save_cfgs(self):
        conf = self.get_mcast_cfgs()
        POPT_CFG.set_MCast_CFG(conf)
        logger.info('MCast: settings saved')

    def cfg_lock(self):
        """ Lock of the server state, for a caller that reads get_mcast_cfgs(), changes it, stores it in
            POPT_CFG and calls reinit_mcast_cfgs() (remote admin SET, KOORDINATION R27): held over all of it,
            no registration, channel move or SETAXIP can fall between reading and the reinit and get lost.
            RLock: the server methods called inside take it again. RX of the MCast port waits meanwhile, so
            keep the critical part short (no network I/O). Use: with server.cfg_lock(): ... """
        return self._lock

    @_locked
    def get_mcast_cfgs(self):
        """ deep copy of the current server state (channels, member addresses, settings) """
        ch_conf = {}
        for ch_id, channel in self._mcast_channels.items():
            if hasattr(channel, 'get_channel_conf'):
                ch_conf[ch_id] = dict(channel.get_channel_conf())
            else:
                logger.error(f"MCast: Attribut Error Channel: {ch_id}")

        conf: dict = copy.deepcopy(self._mcast_conf)
        # only addresses of channel members are kept; learned non-members live in memory (question 1)
        members = self._member_set()
        conf['mcast_axip_list'] = {call: add for call, add in self._mcast_member_add_list.items() if call in members}
        conf['mcast_fixed_add'] = sorted(call for call in self._fixed_add if call in conf['mcast_axip_list'])
        conf['mcast_ch_conf'] = ch_conf
        return conf

    @_locked
    def get_mcast_timeout_list(self):
        return dict(self._mcast_member_timeout)

    @_locked
    def move_member_to_channel(self, member_call: str, channel_id: int):
        if not all((member_call, channel_id is not None)):
            return False
        if channel_id not in self._mcast_channels:
            return False
        if not self._move_member_to_channel(member_call, channel_id):
            return False
        return True

    @_locked
    def del_member(self, member_call: str):
        if not member_call:
            return False
        channels = self._get_channels_fm_member(member_call)
        for ch_id in channels:
            channel = self._mcast_channels.get(ch_id, None)
            if hasattr(channel, 'del_ch_member'):
                channel.del_ch_member(member_call)
        if member_call in self._mcast_member_add_list:
            del self._mcast_member_add_list[member_call]
        self._fixed_add.discard(member_call)
        if channels:
            self._audit(port_events.MCAST_GONE, member_call)
        self._audit_active.discard(member_call)
        return True

    def _audit(self, kind: str, call: str = ''):
        """ B28 A4: a line in the audit window's ring (throttled, the call only - never an address) """
        try:
            port_id = self.get_mcast_port_id()
            port_events.record_limited(-1 if port_id is None else port_id, kind, key=str(call), text=str(call))
        except Exception:       # noqa: BLE001 - an audit note must never stop the server
            logger.debug('MCast: audit note failed', exc_info=True)

    def _audit_timeouts(self, now: float, members: set):
        """ members active at the last prune and not heard within the member timeout now: 'gone' """
        active = {call for call in members
                  if self._mcast_member_add_list.get(call) and self._heard_within_timeout(call, now)}
        for call in sorted(self._audit_active - active):
            self._audit(port_events.MCAST_GONE, call)
        self._audit_active = active

    #################################################################
    # RX/TX/Tasker Stuff
    def _prefetch_host(self, frame):
        """ Resolve a host name address of the sender BEFORE taking the server lock (a slow resolver must not
            block RX, GUI and CLI); under the lock only the cache is read (HostCache.peek). """
        try:
            member_call = self._get_member_call(str(frame.from_call.call_str))
            add = self._mcast_member_add_list.get(member_call, ()) if member_call else ()
            if add:
                self._hosts.resolve(add[0])
        except Exception as ex:
            log_throttled(logger, logging.DEBUG, ('mcast_prefetch',), f'MCast: host prefetch: {ex!r}')

    def _call_blocked(self, ax25frame, report: bool) -> bool:
        """ KOORDINATION>SECURITY-229 (idea.txt 'Suspended filter: MCast'): the call block list of the MCast's port,
        as the port's own RX path checks it (AX25Port._block_match: exact entries and patterns; 1 ignore, 2 reject).
        A blocked call is neither learned as a member nor sent on to the members. report: one block hit to the
        security (AX25Port._report_block_hit, throttled there) - only from mcast_rx, the same frame comes to
        mcast_update_member_ip first. Any error here: not blocked (logged), as the port's check """
        port = self._mcast_port
        if port is None or not hasattr(ax25frame, 'from_call'):
            return False
        from ax25.ax25_ports.ax25Port import AX25Port
        try:
            state, entry = AX25Port._block_match(port, ax25frame)
        except Exception as ex:     # noqa: BLE001 - a broken check must not stop the MCast
            log_throttled(logger, logging.ERROR, ('mcast_block',),
                          f'MCast: call block list not checked: {ex!r}')
            return False
        if state not in (1, 2):
            return False
        if report:
            # one line per call and level within the throttle window: a blocked flood never fills the log
            log_throttled(logger, logging.INFO, ('mcast_blocked', str(ax25frame.from_call.call), state),
                          f"MCast: frame of {ax25frame.from_call.call} not forwarded (block list: "
                          f"{'ignore' if state == 1 else 'reject'})")
            try:
                AX25Port._report_block_hit(port, ax25frame, state, entry)
            except Exception as ex:     # noqa: BLE001 - blocked all the same, only the report is missing
                log_throttled(logger, logging.WARNING, ('mcast_block_report',),
                              f'MCast: block hit not reported: {ex!r}')
        return True

    def mcast_update_member_ip(self, ax25frame):
        if not self._mcast_server_call:
            return
        if self._call_blocked(ax25frame, report=False):
            return                      # SECURITY-229: a blocked call is never learned as a member
        if hasattr(ax25frame, 'from_call'):
            self._prefetch_host(ax25frame)
        with self._lock:
            self._mcast_update_member_ip(ax25frame)

    def _mcast_update_member_ip(self, ax25frame):
        if not self._mcast_server_call:
            return
        if not all((
                hasattr(ax25frame, 'from_call'),
                hasattr(ax25frame, 'axip_add'),
        )):
            logger.error(f"MCast: Attribut Error mcast_update_member_ip ")
            return
        if str(ax25frame.from_call.call_str) == self._mcast_server_call:
            # our own call from outside (loop over another server, or forged): never learned; mcast_rx notes it
            return
        if self._check_dup(ax25frame):
            # a looped/duplicated frame does not move a member address
            return
        call = str(ax25frame.from_call.call)
        call_str = str(ax25frame.from_call.call_str)
        if not self._is_member(call_str) and not self._is_candidate(ax25frame):
            return
        if self._is_spoofed(ax25frame):
            return
        self._report_ip_change(call if call in self._mcast_member_add_list else call_str, ax25frame.axip_add)
        is_new = call not in self._mcast_member_add_list and call_str not in self._mcast_member_add_list
        if call in self._mcast_member_add_list:
            self._update_member_ip_list(call, tuple(ax25frame.axip_add))
            self._set_member_timeout(call)
        else:
            self._update_member_ip_list(call_str, tuple(ax25frame.axip_add))
            self._set_member_timeout(call_str)
        if is_new or time.time() > self._next_prune:
            self._prune_learned()

    def _member_set(self) -> set:
        ret = set()
        for channel in self._mcast_channels.values():
            ret.update(channel.get_ch_members())
        return ret

    def _is_member(self, call_str: str) -> bool:
        member_call = self._get_member_call(call_str)
        return bool(member_call) and member_call in self._member_set()

    def _is_candidate(self, frame) -> bool:
        """ May a frame of a non-member be learned and answered? (question 7)
            Always for frames to the server call (registration). Not for frames to other own station calls and
            not from known AXIP partners (routing links; UserDB AXIP entries no more, CORE-172). """
        to_call = getattr(getattr(frame, 'to_call', None), 'call_str', '')
        to_base = getattr(getattr(frame, 'to_call', None), 'call', '')
        if self._mcast_server_call and self._mcast_server_call in (to_call, to_base):
            return True
        own_calls = self._partners.own_calls()
        if to_call in own_calls or to_base in own_calls:
            return False
        ip = frame.axip_add[0] if frame.axip_add else ''
        return not self._partners.is_partner(str(frame.from_call.call_str), str(frame.from_call.call), ip)

    def _prune_learned(self):
        """ Forget learned non-member addresses: older than 24 h, more than 256 (question 1) """
        now = time.time()
        self._next_prune = now + 60
        members = self._member_set()
        self._audit_timeouts(now, members)
        learned = {call: self._mcast_member_timeout.get(call, 0) for call in self._mcast_member_add_list
                   if call not in members}
        drop = learned_to_drop(learned, now)
        for call in drop:
            self._mcast_member_add_list.pop(call, None)
            self._mcast_member_timeout.pop(call, None)
            self._fixed_add.discard(call)
        if drop:
            logger.debug(f'MCast: forgot {len(drop)} learned addresses, {len(learned) - len(drop)} left')

    def is_fixed(self, member_call: str) -> bool:
        member_call = self._get_member_call(str(member_call))
        return bool(member_call) and member_call in self._fixed_add

    def _is_spoofed(self, frame) -> bool:
        """ Frame with the call of a member with a fixed address, heard from another address (question 3).
            Decided once per frame (address update and forwarding); reported limited per call/IP. """
        if self._spoof_last is frame:
            return True
        member_call = self._get_member_call(str(frame.from_call.call_str))
        if not member_call or member_call not in self._fixed_add:
            return False
        fixed = self._mcast_member_add_list.get(member_call, ())
        heard = tuple(frame.axip_add or ())
        if not fixed or not heard:
            return False
        # only the IP counts (review MULTICAST-5): NAT may change the UDP source port
        fixed_ip = self._hosts.peek(fixed[0])
        if not fixed_ip:
            # host name not resolvable (or not yet): never drop on a DNS failure, note it
            if self._spoof_limit.allow(member_call, '?dns'):
                get_security().report('mcast', heard[0], 'ip_change', call=member_call, old_ip=str(fixed[0]),
                                      action='unresolved')
                log_throttled(logger, logging.INFO, ('mcast_unresolved', member_call),
                              f'MCast: fixed address of {member_call} not resolvable, frames accepted')
            return False
        if fixed_ip == heard[0]:
            return False
        self._spoof_last = frame
        self.spoof_dropped += 1
        ip = heard[0] if heard else ''
        if self._spoof_limit.allow(member_call, ip):
            get_security().report('mcast', ip, 'ip_change', call=member_call, old_ip=str(fixed[0]), action='dropped')
            log_throttled(logger, logging.INFO, ('mcast_spoof', member_call),
                          f'MCast: frames of {member_call} from another address dropped (fixed address)')
            logger.debug(f'MCast: {member_call} heard from {_fmt_add(heard)}, fixed {_fmt_add(fixed)}')
        return True

    def _report_ip_change(self, member_call: str, axip_add):
        """ Security: a member call heard from another IP than before (hint only, spoofing check) """
        old_add = self._mcast_member_add_list.get(member_call, ())
        if not old_add or not axip_add or not check_ip_add_format(old_add[0]):
            return
        if old_add[0] != axip_add[0] and self._ip_change_limit.allow(member_call, axip_add[0]):
            get_security().report('mcast', axip_add[0], 'ip_change', call=member_call, old_ip=old_add[0])

    def _update_member_ip_list(self, member_call: str, axip_add: tuple):
        if not all((member_call, axip_add)):
            logger.error(f"MCast: Attribut Error _update_member_ip_list ")
            return False
        if member_call == self._mcast_conf.get('mcast_server_call', ''):
            logger.warning(f'MCast: loop detected while updating address of {member_call} ({_fmt_add(axip_add)})')
            self._audit(port_events.MCAST_LOOP, member_call)
            return False
        if not member_call in self._mcast_member_add_list:
            self._mcast_member_add_list[member_call] = tuple(axip_add)
            logger.debug(f"MCast: setAXIP for {member_call} - {_fmt_add(axip_add)} - 1")
            return True
        old_member_add = self._mcast_member_add_list.get(member_call, ())
        if not old_member_add:
            self._mcast_member_add_list[member_call] = tuple(axip_add)
            logger.debug(f"MCast: setAXIP for {member_call} - {_fmt_add(axip_add)} - 2")
            return True
        # Check Address Format DomainName | IP
        if check_ip_add_format(old_member_add[0]):
            # Keeping DomainName instead of IP
            self._mcast_member_add_list[member_call] = tuple(axip_add)
            logger.debug(f"MCast: setAXIP for {member_call} - {_fmt_add(axip_add)} - 3")
            return True
        # Check if DomainName returns an IP (cache only: resolved before the lock, see _prefetch_host)
        if self._hosts.peek(old_member_add[0]) == '':
            # Replacing DomainName with IP
            self._mcast_member_add_list[member_call] = tuple(axip_add)
            logger.debug(f"MCast: setAXIP for {member_call} - {_fmt_add(axip_add)} - 4")
            return True
        # 'prefer fixed domain names': the stored name still resolves, keep it (not an error, B8)
        logger.debug(f"MCast: {member_call}: keeping host name, heard from {_fmt_add(axip_add)}")
        return False

    def mcast_rx(self, ax25frame):
        """ Input from AXIP-RX (port thread). Decides under the lock, sends outside of it. """
        if not self._mcast_server_call:
            return
        if not all((
                hasattr(ax25frame, 'from_call'),
                hasattr(ax25frame, 'axip_add'),
                hasattr(ax25frame, 'addr_uid'),
                hasattr(self._mcast_port, 'connections')
        )):
            return
        call = str(ax25frame.from_call.call_str)
        uid = str(ax25frame.addr_uid)
        if call == self._mcast_conf.get('mcast_server_call', ''):
            # throttled: every such frame (loop, forged sender) was a WARNING line, a flood could fill the log
            log_throttled(logger, logging.WARNING, ('mcast_loop',),
                          f'MCast: Loop detected - frame with the server call {call} dropped')
            self._audit(port_events.MCAST_LOOP, call)      # throttled per call, like the line above
            return

        if uid in self._mcast_port.connections.keys():
            return
        if self._call_blocked(ax25frame, report=True):
            return                      # SECURITY-229: a blocked call is not sent on to the members
        self._prefetch_host(ax25frame)
        with self._lock:
            self._rx_pkts += 1
            if self._check_dup(ax25frame):
                return
            if self._is_spoofed(ax25frame):
                return
            members = self._get_channel_members_fm_member_call(member_call=call)
            over_rate, rate_dropped = False, 0
            # per base call: other SSIDs of the member share its limit
            rate_call = str(getattr(ax25frame.from_call, 'call', '') or call)
            if members is not None and not self._member_rate.allow(rate_call):
                # over mcast_member_max_pps: dropped; reported once per call in 10 min
                over_rate = True
                if self._rate_report.allow(rate_call, ''):
                    rate_dropped = self._member_rate.take_dropped(rate_call)
            elif members is not None:
                targets = self._get_tx_targets(frame=ax25frame, member_list=members)
        if over_rate:
            if rate_dropped:
                self._report_member_rate(rate_call, ax25frame.axip_add[0] if ax25frame.axip_add else '', rate_dropped)
            return
        if members is not None:
            # question 5: a host name member is not sent its own frame back (lookup outside of the lock)
            targets = self._without_sender(targets, tuple(ax25frame.axip_add))
        if members is None:
            ip = ax25frame.axip_add[0] if ax25frame.axip_add else ''
            if not self._mcast_conf.get('mcast_welcome_on', True) \
                    or _is_server_notice(ax25frame, self._mcast_server_call):
                # CORE-171: switch off, or the notice/CH2ALL of another server: never a notice on it (no loop)
                return
            # CORE-171: the cooldown per station (base call, all SSIDs and addresses), the total cap stays
            station = str(getattr(ax25frame.from_call, 'call', '') or call)
            with self._lock:
                # question 7: only candidates. Once per station and cooldown (N17), total cap per minute
                if not self._is_candidate(ax25frame):
                    return
                braked_before = self._welcome.braked
                if not self._welcome.allow(station, ''):
                    if self._welcome.braked > braked_before:
                        self._report_brake(ip)
                    return
                self._handle_new_member(str(call))
                report = self._new_report.allow(call, ip)
            if report:
                # B18: security report and log line once per call/IP in 10 min, not per frame
                get_security().report('mcast', ip, 'mcast_new_member', call=call)
                logger.info(f'MCast: new station {call} heard, registration notice sent')
                logger.debug(f'MCast: new station {call} from {_fmt_add(ax25frame.axip_add)} ({uid})')
            return
        self._mcast_tx_to_targets(frame=ax25frame, targets=targets)

    def mcast_tx(self, ax25frame):
        """ Input from AXIP-TX (port thread): a frame the own station or the RX echo sends on the MCast port.
            Copied to the members of channels with 'ch_rx_feed' (question 6, default off). Forwarded member
            frames do not come here (tx_multicast). Never raises. """
        try:
            self._mcast_tx(ax25frame)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('mcast_tx',), f'MCast: feeding own frame failed: {ex!r}')

    def _mcast_tx(self, ax25frame):
        if not self._mcast_server_call or not hasattr(ax25frame, 'from_call'):
            return
        with self._lock:
            channels = [ch for ch in self._mcast_channels.values() if ch.feeds_own()]
            if not channels:
                return
            if str(ax25frame.from_call.call_str) == self._mcast_server_call:
                # server messages are meant for one member or one channel
                return
            if self._dup.is_dup(frame_key(ax25frame)):
                return
            members = []
            for channel in channels:
                members.extend(m for m in channel.get_ch_members() if m not in members)
            sent_to = tuple(getattr(ax25frame, 'axip_add', ()) or ())
            targets = self._get_tx_targets(frame=SimpleNamespace(axip_add=sent_to), member_list=members)
        # the addressed station already got the frame directly
        targets = self._without_sender(targets, sent_to)
        if targets:
            logger.debug(f'MCast: own frame of {ax25frame.from_call.call_str} fed to {len(targets)} members')
        self._mcast_tx_to_targets(frame=ax25frame, targets=targets)

    def _get_tx_targets(self, frame, member_list: list):
        """ [(member, address)] for one received frame: every address once, never the sender's (call under lock) """
        if not all((hasattr(frame, 'axip_add'), member_list)):
            return []
        ip = tuple(frame.axip_add)
        ip_list = []
        targets = []
        for member in member_list:
            member_ip = self._get_member_ip(member)
            if not member_ip:
                # not heard within the member timeout: normal, no warning per frame
                logger.debug(f"MCast: no address for {member} (timeout)")
                continue
            if member_ip in ip_list or member_ip == ip:
                continue
            ip_list.append(member_ip)
            targets.append((member, tuple(member_ip)))
        return targets

    def _without_sender(self, targets: list, heard_add: tuple) -> list:
        return [(member, add) for member, add in targets if not self._hosts.same_address(add, heard_add)]

    def _mcast_tx_to_targets(self, frame, targets: list):
        """ Sends outside of the lock (DNS lookup and socket in the port's TX code) """
        port = self._mcast_port
        if not targets or not hasattr(port, 'tx_multicast'):
            return
        sent = 0
        try:
            for member, member_ip in targets:
                frame_copy = copy.deepcopy(frame)
                frame_copy.axip_add = member_ip
                try:
                    port.tx_multicast(frame_copy)
                except AX25DeviceERROR as ex:
                    logger.error(f"MCast: TX to {member} ({_fmt_add(member_ip)}) failed, multicast stopped: {ex}")
                    self._mcast_port = None
                    return
                sent += 1
        finally:
            if sent:
                with self._lock:
                    self._tx_pkts += sent

    def _mcast_tx_to_members(self, frame, member_list: list):
        with self._lock:
            targets = self._get_tx_targets(frame, member_list)
        if hasattr(frame, 'axip_add'):
            targets = self._without_sender(targets, tuple(frame.axip_add))
        self._mcast_tx_to_targets(frame, targets)

    #########################################################
    # Remote Stuff
    @_locked
    def register_new_member(self, member_call: str, port_id=None):
        """ Called from CLI with the port of the connection: registration only via the MCast port """
        call_str = str(member_call)
        mcast_port_id = getattr(self._mcast_port, 'port_id', None)
        if port_id is None or mcast_port_id is None or port_id != mcast_port_id:
            # e.g. connected via a radio port, even if an AXIP address was heard recently (question 15, review)
            logger.info(f"MCast: {call_str} tries to register via port {port_id}, not the MCast port")
            return "MCast: Registration only via AXIP. Please connect this server via AXIP."
        member_call = self._get_member_call(member_call)
        if not member_call or not self._get_member_ip(member_call):
            # e.g. connected via a radio port: no AXIP address heard (user decision, question 15)
            logger.info(f"MCast: {call_str} tries to register, no AXIP address heard")
            return "MCast: Registration only via AXIP. Please connect this server via AXIP."
        if self._get_channels_fm_member(member_call):
            return f"MCast: {member_call} already registered !"
        # True = YES, False = NO JUST by SYSOP via GUI(Config)
        if not self._mcast_conf.get('mcast_new_user_reg', True):
            logger.info(f"MCast: {member_call} tries to register to the server")
            return "MCast: Please contact Sysop to get registered to the MCast-Server"

        default_ch_id = self._mcast_conf.get('mcast_default_ch', 0)
        if not self._move_member_to_channel(
            member_call=str(member_call),
            ch_id=default_ch_id
        ):
            logger.error(f"MCast: Channel move !")
            return f"MCast: Error, Channel move !"
        logger.info(f"MCast: New Member {member_call} registered!")
        self._audit(port_events.MCAST_NEW, str(member_call))

        ch_name = self._get_channel_name(default_ch_id)
        # Send UI to New Member
        text = self._getTabStr('mcast_new_user_reg_beacon')
        text = text.format(default_ch_id, ch_name)
        if all((member_call, text)):
            self._send_UI_to_user(user_call=member_call, text=text)

        return f"MCast: New Member {member_call} registered!"

    @_locked
    def move_channel(self, member_call: str, channel_id: int):
        if not all((member_call, channel_id is not None)):
            return "\r # MCast: Error ! no Member-Call or Channel selected.\r"
        if not self._get_channels_fm_member(member_call):
            # CH is for members only (bug hunt 22.12.): before, a learned non-member could join any public channel
            # this way, past 'registration by sysop only' and 'registration only via AXIP' (question 15)
            logger.info(f'MCast: {member_call} (not registered) tried to change to channel {channel_id}')
            return "\r # MCast: Error ! You are not registered.\r"
        if self._is_channel_private(channel_id=channel_id):
            return f"\r # MCast: Error ! Channel {channel_id} is Private.\r"
        if channel_id not in self._mcast_channels:
            return f"\r # MCast: Error ! Channel {channel_id} not exists.\r"
        if not self._move_member_to_channel(member_call, channel_id):
            return (f"\r # MCast: Error ! while try to move to Channel {channel_id}.\r"
                    f" # MCast: Please contact Sysop!\r")
        return f"\r # MCast: You are now in Channel {channel_id} ({self._get_channel_name(channel_id)})\r"

    @_locked
    def get_channel_info_fm_member(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return "\r # MCast: Error no Member-Call or Channel selected.\r"
        ch_id = self._get_channels_fm_member(member_call)
        if not ch_id:
            # CHINFO of a non-member: user input, no program error
            logger.info(f"MCast: CHINFO of {member_call}: not in any channel")
            return "\r # MCast: Error Member is not in any channel .\r"
        ch_id = ch_id[0]
        ch_conf = self._get_channel_conf(channel_id=ch_id)
        if not ch_conf:
            logger.error(f"MCast: No Config found for CH {ch_id}.")
            return "\r # MCast: No Channel-Config found.\r"
        ret = '\r'
        for cfg_name, cfg_val in ch_conf.items():
            cfg_name = cfg_name.split('ch_')[1]
            if cfg_name == 'members':
                ret += f" # {cfg_name}:\r"
                for el in cfg_val:
                    ret += f" # > {el}\r"
            else:
                ret += f" # {cfg_name}: {cfg_val}\r"
        ret += '\r'
        return ret

    @_locked
    def get_channels(self):
        ret = f'\r ### Total Channels: {len(list(self._mcast_channels.keys()))}\r'
        for ch_id, channel in self._mcast_channels.items():
            ret += f" # Channel {str(ch_id).ljust(2)} "
            if channel.is_private():
                ret += 'P'
            else:
                ret += ' '
            ret += f" - {self._get_channel_name(ch_id).ljust(10)} - Members: {len(self._get_channel_members_fm_ch_id(ch_id))}\r"
        ret += '\r'
        return ret

    def is_own_connection(self, member_call: str, port_id, axip_add) -> bool:
        """ Is a CLI connection really from this station? Only over the MCast port and from the IP the station is
            heard from (bug hunt 22.12.): over L4, telnet, radio or another port anyone can use any call, and
            SETAXIP showed the member's IP, fixed it, CH moved the member. Host names are resolved outside the lock. """
        mcast_port_id = getattr(self._mcast_port, 'port_id', None)
        if port_id is None or mcast_port_id is None or port_id != mcast_port_id:
            return False
        heard = tuple(axip_add or ())
        if not heard or not heard[0]:
            return False
        with self._lock:
            stored = tuple(self._get_member_ip(str(member_call)))
        if not stored or not stored[0]:
            return False
        if stored[0] == heard[0]:
            return True
        ip = self._hosts.resolve(stored[0])
        return bool(ip) and ip == heard[0]

    @_locked
    def get_member_ip(self, member_call: str):
        return tuple(self._get_member_ip(member_call))

    @_locked
    def set_member_ip(self, member_call: str, axip_add: tuple, fixed: bool = True):
        """ Address set by the sysop (GUI) or the member (SETAXIP): fixed unless fixed=False (question 3) """
        if not all((member_call, axip_add)) or len(tuple(axip_add)) < 2:
            return False
        member_call = self._get_member_call(str(member_call)) or str(member_call)
        if member_call == self._mcast_conf.get('mcast_server_call', ''):
            return False
        self._mcast_member_add_list[member_call] = tuple(axip_add)
        if fixed:
            self._fixed_add.add(member_call)
        else:
            self._fixed_add.discard(member_call)
        self._spoof_last = None
        logger.info(f'MCast: address of {member_call} set{" (fixed)" if fixed else ""}')
        logger.debug(f'MCast: {member_call} -> {_fmt_add(axip_add)}')
        return True

    @_locked
    def release_fixed(self, member_call: str) -> bool:
        """ Sysop (gap L-M2): the address stays, but follows the member again (question 3); False if not fixed """
        member_call = self._get_member_call(str(member_call))
        if not member_call or member_call not in self._fixed_add:
            return False
        self._fixed_add.discard(member_call)
        self._spoof_last = None
        logger.info(f'MCast: address of {member_call} no longer fixed')
        return True

    @_locked
    def get_member_channel(self, member_call: str ):
        try:
            return self._get_channels_fm_member(member_call)[0]
        except IndexError:
            return None

    @_locked
    def del_channel(self, channel_id: int):
        """ Sysop (GUI): delete a channel. The default channel stays; members of the deleted channel move to the
            default channel instead of becoming non-members (user decision, question 14). Returns '' or an error. """
        default_ch = self._mcast_conf.get('mcast_default_ch', 0)
        if channel_id == default_ch:
            return 'default channel'
        if channel_id not in self._mcast_channels:
            return 'no channel'
        members = self._mcast_channels[channel_id].get_ch_members()
        del self._mcast_channels[channel_id]
        self._mcast_ch_conf.pop(channel_id, None)
        for member_call in members:
            if not self._get_channels_fm_member(member_call):
                self._add_member_to_channel(member_call, default_ch)
        logger.info(f'MCast: CH {channel_id} deleted, {len(members)} members moved to CH {default_ch}')
        return ''

    def get_default_channel(self) -> int:
        return self._mcast_conf.get('mcast_default_ch', 0)

    #########################################################
    # Member Stuff
    def _apply_welcome_limits(self):
        """ mcast_welcome_cooldown (minutes, 0 = every frame) and mcast_welcome_max_per_min (0 = off) """
        cooldown = clamp_cooldown(self._mcast_conf.get('mcast_welcome_cooldown', WELCOME_COOLDOWN_MIN))
        self._welcome.set_interval(cooldown * 60)
        self._welcome.set_max_per_min(self._mcast_conf.get('mcast_welcome_max_per_min', WELCOME_MAX_PER_MIN))
        if hasattr(self, '_member_rate'):
            self._member_rate.set_rate(self._mcast_conf.get('mcast_member_max_pps', MEMBER_MAX_PPS))

    def _report_member_rate(self, call: str, ip: str, dropped: int):
        """ A member sent more than mcast_member_max_pps: monitor line and security evidence (no rule) """
        limit = self._member_rate.rate
        get_security().report('mcast', ip, 'mcast_member_rate', call=call, dropped=dropped, limit=limit)
        logger.warning(f'MCast: {call} over the rate limit ({limit}/s), frames dropped')
        api = getattr(self._mcast_port_handler, 'api', None)
        if hasattr(api, 'sysmsg_to_gui'):
            try:
                api.sysmsg_to_gui(f'MCast: {call} > {limit} frames/s, excess dropped')
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('mcast_rate_msg',), f'MCast: monitor message failed: {ex!r}')

    def _report_brake(self, ip: str):
        """ Total notice cap hit (flood, forged sender IPs?): security event once a minute """
        now = time.time()
        if now - self._brake_reported < 60:
            return
        self._brake_reported = now
        get_security().report('mcast', ip, 'mcast_notice_limit', suppressed=self._welcome.braked)
        logger.warning(f'MCast: registration notice limit reached ({self._welcome.braked} suppressed so far)')

    def _get_welcome_text(self, member_call: str) -> str:
        """ Notice for non-members: 'mcast_welcome_text' of the config, else the short DE/EN default.
            $serverCall/$ownCall = server call, $destCall = the station, other StringVars as in beacons. """
        text = str(self._mcast_conf.get('mcast_welcome_text', '') or WELCOME_TEXT_DEFAULT)
        text = (text.replace('$serverCall', self._mcast_server_call)
                .replace('$ownCall', self._mcast_server_call)
                .replace('$destCall', str(member_call)))
        if '$' not in text:
            return text
        try:
            from cli.StringVARS import replace_StringVARS
            return replace_StringVARS(text, port=self._mcast_port, port_handler=self._mcast_port_handler)
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('mcast_welcome_vars',), f'MCast: notice text variables: {ex!r}')
            return text

    def _handle_new_member(self, member_call: str):
        text = self._get_welcome_text(member_call)
        if not all((member_call, text)):
            return
        if self._send_UI_to_user(member_call, text):
            self._notices += 1

    def _get_member_ip(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return ()
        if self._is_member_timeout(member_call):
            return ()
        return self._mcast_member_add_list.get(member_call, ())

    def _is_member_timeout(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return True
        last_seen = self._mcast_member_timeout.get(member_call, 0)
        if time.time() - last_seen > (self._mcast_conf.get('mcast_member_timeout', 60) * 60):
            logger.debug(f"MCast: Member Timeout: {member_call} - {round(time.time() - last_seen)}")
            return True
        return False

    def _set_member_timeout(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return False
        self._mcast_member_timeout[str(member_call)] = time.time()

    def _get_member_call(self, member_call: str):
        """ Is looking for Call's w or w/o SSID's"""
        if member_call in self._mcast_member_add_list:
            return member_call
        member_call = member_call.split('-')[0]
        if member_call in self._mcast_member_add_list:
            return member_call
        return ''

    #########################################################
    # Channel Stuff
    def _move_member_to_channel(self, member_call: str, ch_id: int):
        if not member_call:
            return False
        member_call = self._get_member_call(member_call)
        if not member_call:
            logger.error(f"MCast: new Member not in Add-List !")
            return False

        member_channels = self._get_channels_fm_member(member_call)
        if len(member_channels) > 1:
            # TODO Del multiple channel members
            logger.warning(f"MCast: !!! Member {member_call} in multiple Channels: {', '.join(str(ch) for ch in member_channels)} !!!")

        if not self._del_member_fm_channel(member_call) and member_channels:
            logger.warning(f"MCast: CH-Move: Member {member_call} not found in Channel")

        if not self._add_member_to_channel(member_call, ch_id):
            logger.error(f"MCast: CH-Move: Can not add {member_call} to Ch {ch_id}")
            return False
        return True

    def _add_member_to_channel(self, member_call: str, channel_id: int):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return False
        """
        member_ip = self._get_member_ip(member_call)
        if not member_ip:
            logger.error(f"MCast: Member not in Add-List ! _add_member_to_channel()")
            return False
        """
        mcast_channel = self._mcast_channels.get(channel_id, None)
        if hasattr(mcast_channel, 'add_ch_member'):
            if mcast_channel.add_ch_member(member_call):
                logger.info(f"MCast: CH-ADD: {member_call} add to Ch {channel_id}")
                # Send UI to all Channel Members
                text = self._getTabStr('mcast_user_enters_channel_beacon')
                text = text.format(member_call)
                if text:
                    self._send_UI_to_channel(channel_id=channel_id, text=text)
                return True

        logger.warning(f"MCast: Attribut Error _add_member_to_channel() - channel_id; {channel_id}")
        return False

    def _del_member_fm_channel(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return False
        deleted = False
        # from every channel: a member is in one channel only (B17, multiple membership)
        for ch_id, mcast_channel in self._mcast_channels.items():
            if not mcast_channel.is_member(member_call):
                continue
            if mcast_channel.del_ch_member(member_call=member_call):
                deleted = True
                logger.info(f"MCast: CH-DEL: {member_call} deleted fm Ch {ch_id}")
                # Send UI to all Channel Members
                text = self._getTabStr('mcast_user_left_channel_beacon')
                text = text.format(member_call)
                if text:
                    self._send_UI_to_channel(channel_id=ch_id, text=text)
        return deleted

    def _get_channels_fm_member(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return []
        ret = []
        for ch_id, mcast_channel in self._mcast_channels.items():
            if not hasattr(mcast_channel, 'is_member'):
                logger.error("MCast: Attribut Error _get_channels_fm_member()")
                return []
            if mcast_channel.is_member(member_call):
                ret.append(ch_id)
        return ret

    def _get_channel_members_fm_member_call(self, member_call: str):
        member_call = self._get_member_call(member_call)
        if not member_call:
            return None
        for ch_id, mcast_channel in self._mcast_channels.items():
            channel_members = mcast_channel.get_ch_members()
            if member_call in channel_members:
                return channel_members
        return None

    def _get_channel_members_fm_ch_id(self, channel_id: int):
        ch_conf = self._get_channel_conf(channel_id)
        return list(ch_conf.get('ch_members', []))

    def _get_channel_name(self, channel_id: int):
        if channel_id not in self._mcast_channels:
            logger.error(f"MCast: _get_channel_name() - Channel {channel_id} not found !")
            return ''
        channel = self._mcast_channels.get(channel_id)
        if not hasattr(channel, 'get_channel_name'):
            logger.error(f"MCast: _get_channel_name() - Attribut Error !")
            return ''
        return channel.get_channel_name()

    def _get_channel_conf(self, channel_id: int):
        if channel_id not in self._mcast_channels:
            logger.error(f"MCast: _get_channel_conf() - Channel {channel_id} not found !")
            return {}
        channel: MCastChannel = self._mcast_channels.get(channel_id)
        if not hasattr(channel, 'get_channel_conf'):
            logger.error(f"MCast: _get_channel_conf() - Attribut Error !")
            return {}
        return channel.get_channel_conf()

    def _is_channel_private(self, channel_id: int):
        if channel_id not in self._mcast_channels:
            # e.g. 'CH 99' typed by a member: answered 'not exists' by the caller, no ERROR line
            return False
        ch_conf: dict = self._get_channel_conf(channel_id)
        if not ch_conf:
            return False
        return ch_conf.get('ch_private', False)

    #########################################################
    # TX/Build UI Frames
    def _send_UI_to_user(self, user_call: str, text: str, to_call=''):
        """
        ui_frame_cfg = {
            'port_id': self._conf.get('port_id', 0),
            'own_call': self._conf.get('own_call', 'NOCALL'),
            'add_str': add_str,
            'text': self._text.encode('UTF-8', 'ignore')[:256],
            'cmd_poll': self._conf.get('cmd_poll', (False, False)),
            'pid': self._conf.get('pid', 0xF0)
        }

        """
        if not all((
                user_call,
                text,
        )):
            return False
        axip_add = self._get_member_ip(user_call)
        if not axip_add:
            logger.debug("MCast: No Member IP _send_UI_to_user() - Timeout ...")
            return False
        data = text.encode('UTF-8', 'ignore')[:256]

        if not all((
                user_call,
                data,
                axip_add
        )):
            logger.error("MCast: Attribut Error _send_UI_to_user() 1")
            return False
        if not hasattr(self._mcast_port, 'send_UI_frame'):
            logger.error("MCast: Attribut Error _send_UI_to_user() 2")
            return False
        if not to_call:
            to_call = str(user_call)
        logger.debug(f"MCast: Send UI to {to_call} - {_fmt_add(axip_add)}")
        logger.debug(f"MCast: {data}")
        self._mcast_port.send_UI_frame(
            own_call=str(self._mcast_server_call),
            add_str=str(to_call),
            text=data[:256],
            axip_add=axip_add,
            cmd_poll=(False, True)
        )
        return True

    def _send_UI_to_channel(self, channel_id: int, text: str):
        if not all((
                channel_id is not None,
                text,
        )):
            return False
        if channel_id not in self._mcast_channels:
            return False
        mcast_channel = self._mcast_channels[channel_id]
        if not hasattr(mcast_channel, 'get_ch_members'):
            logger.error("MCast: Attribut Error _send_UI_to_channel()")
            return False
        members = mcast_channel.get_ch_members()
        axip_list = []
        for member_call in members:
            axip_add = self._get_member_ip(member_call)
            if not axip_add:
                logger.debug("MCast: No Member IP _send_UI_to_user() - Timeout ...")
                continue
            if axip_add not in axip_list:
                self._send_UI_to_user(member_call, text, to_call='CH2ALL')
                axip_list.append(axip_add)

    @_locked
    def send_UI_to_all(self, ui_conf: dict):
        if not all((
                ui_conf.get('own_call', ''),
                ui_conf.get('add_str', ''),
                ui_conf.get('text', b'')
        )):
            return False
        mem_list = []
        axip_list = []
        for ch_id, channel in self._mcast_channels.items():
            channel: MCastChannel
            for member in channel.get_ch_members():
                if member in mem_list:
                    continue
                axip_add = self._get_member_ip(member_call=member)
                if not axip_add:
                    logger.debug("MCast: No Member IP send_UI_to_all() - Timeout ...")
                    continue
                if axip_add in axip_list:
                    continue
                self._mcast_port.send_UI_frame(
                    own_call=str(ui_conf.get('own_call', '')),
                    add_str=str(ui_conf.get('add_str', '')),
                    text=ui_conf.get('text', b'')[:256],
                    axip_add=axip_add,
                    cmd_poll=ui_conf.get('cmd_poll', (False, True))
                )
                mem_list.append(member)
                axip_list.append(axip_add)
                logger.debug(f"MCast: Send UI to {ui_conf.get('add_str', '')} - {_fmt_add(axip_add)}")
                logger.debug(f"MCast: {ui_conf.get('text', b'')}")

