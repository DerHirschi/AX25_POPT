""" Converse engine: local users, channels and the distribution rules of TNN's conversd.

Thread model: port threads, L4 sessions and Telnet call in concurrently. All state is
changed under one RLock; output is only collected there and handed to the sinks after
the lock is released (sinks may take connection locks of their own).

Host links: converse/hostcmds.py (mixin). IRC (V5) is not part of this module yet.
"""
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from converse import charset
from converse import hostproto as hp
from converse import texts
from converse.channel import Channel
from converse.commands import ConverseCommands
from converse.console import ConverseConsole
from converse.guard import Guard
from converse.hostcmds import ConverseHost, HOST_LIMITS, SenderView
from converse.hostlink import HostLink, RemoteUser
from converse.pers_store import PersStore
from converse.session import LocalUser

# Defaults, overridable per engine (later from POPT_CFG['converse'], DEV-Config)
DEFAULT_LIMITS = {
    'line':         2000,   # longest input line (TNN)
    'rate_lines':   20,     # flood protection: lines per window and user ...
    'rate_window':  10,     # ... in seconds (0 lines = off)
    'queue':        32768,  # max output bytes per user and delivery
}
DEFAULT_LIMITS.update(HOST_LIMITS)


class ConverseEngine(ConverseCommands, ConverseConsole, ConverseHost):

    def __init__(self, hostname: str = '', limits: dict = None, version: str = '', clock=time.time):
        self._lock      = threading.RLock()
        self._send_lock = threading.RLock()     # keeps the order of deliveries; a sink may call back
        self._clock     = clock
        self.hostname   = str(hostname).lower()
        self.version    = str(version)
        self.limits     = dict(DEFAULT_LIMITS)
        self.limits.update(limits or {})
        self.start_time = clock()
        self._users     = {}    # handle -> LocalUser
        self._channels  = {}    # number -> Channel
        # nick and personal text over a restart (R73 user bug); the facade gives it its file (set_pers_path)
        self.pers_store = PersStore(clock=clock)
        self._out       = []    # (user or HostLink, str) collected under the lock
        self._closing   = []    # (closer, reason) of links the engine dropped, called after output
        self._audits    = []    # (action, who, detail) for audit_hook, called after output (outside the lock)
        self._local_actor = False   # True while a local_only user acts: no host link output
        self._net_actor   = False   # True while lines of an internet link are handled: none on the air
        self._links     = {}    # link_id -> HostLink
        self._remote    = {}    # (link_id, name, host) -> RemoteUser
        self._dests     = {}    # host name -> Destination
        # callable -> configured partners (LocalConverse.link_rows), for the /links table; None: none.
        # Called under the engine lock: lock order engine -> facade (_plock). The facade must
        # never call the engine while holding its own lock, or the two can deadlock.
        self.partner_rows = None
        # callable() -> (ok, text): /restart of a sysop (LocalConverse.restart_links); None: no links
        self.restart_hook = None
        # facade: set_hostname(name) -> (ok, reason) for the sysop's /hostname (stores the setting)
        self.hostname_hook = None
        # callable(peer, host): a partner without a fixed host name announced this one (LocalConverse
        # stores it). Called under the engine lock: it must only record (lock order engine -> facade)
        self.host_learned = None
        # callable(arg, user) -> str: /help from help files (LocalConverse); '' or None: built-in list
        self.help_provider = None
        # protection of the host network (PRIO 56 S3): rates, bans, filters, drop record
        self.guard      = Guard()
        self._console_init()           # admins, fixed channel operators (N118)
        # facade: store_guard(cfg) -> (ok, text) stores the changed 'guard' settings (/ban, GUI) and
        # configures self.guard; None: changes only in memory (tests, no facade)
        self.guard_hook = None
        # facade: audit(action, who, **detail) of a ban change into the security audit (SECURITY>CONVERSE-8)
        self.audit_hook = None
        self._closed    = False
        self.stats      = {'logins': 0, 'logouts': 0, 'msgs': 0, 'privmsgs': 0, 'dropped': 0, 'rejected': 0,
                           'loops': 0, 'net_held': 0}
        # protocol trace for the converse window: callables(time, direction, link name, line), called
        # outside the engine lock, any thread; holds user texts: the subscriber keeps them in memory only
        self._trace_subs = []
        self._trace_out  = []

    ##########################################################
    # Frontend API
    def login(self, handle, call: str, sink, encoding: str = 'UTF-8', channel: int = 0,
              sysop: bool = False, host: str = '', tag: str = '', local_only: bool = False,
              on_air: bool = False, may_admin: bool = False) -> bool:
        """ Logs a user in (TNN name_command). False: refused (closed engine, double login).
        tag: shown in /who on this host ('web'); local_only: the user stays on this host, nothing
        of him goes to the host links (web users, PRIO 42); on_air: the user is on a radio port and
        gets no lines of internet host links (radio boundary, PRIO 56); may_admin: the call is proven
        (AX.25/NET/ROM, no telnet guest, no call taken from text of the other side), so the admin list
        may apply to it (SECURITY>CONVERSE-12 MUSS 1); bridges and web users never """
        name = self.name_of(call)
        user = None
        with self._lock:
            if self._closed or not name:
                return False
            if not self.hostname:
                self.hostname = self.name_of(host) or name
            if handle in self._users:
                self._logout(self._users[handle], '/quit')
            remote = self._remote_find(name)
            if self.guard.banned('call', name, self._clock()) is not None:
                self.stats['rejected'] += 1
                self._emit_raw(sink, encoding, '*** none login possible!\r'
                                                f'*** {name} is barred from this convers.\r')
            elif self.find_login(name) is not None:
                # TNN: one login per name in the whole network (CONV_CHECK_USER).
                # Login names only: a nick must never lock out a station
                self.stats['rejected'] += 1
                self._emit_raw(sink, encoding, '*** none login possible!\r'
                                                f'*** {name} is already logged in.\r')
            elif remote is not None:
                self.stats['rejected'] += 1
                self._emit_raw(sink, encoding, '*** none login possible!\r'
                                                f'*** call {name} is logged in at the host {remote.host}!\r')
            else:
                user = LocalUser(handle, name, str(call), self.hostname, sink, encoding, sysop, self._clock())
                user.may_admin = may_admin is True
                user.sysop = user.node_sysop or (user.may_admin and self._is_admin(name))
                user.tag = str(tag or '')[:8]
                user.local_only = bool(local_only)
                user.on_air = bool(on_air)
                self._restore_pers(user)
                for other in self._users.values():
                    if other.nick and other.nick.lower() == name:
                        # the name is a login name now: no one else may use it as nick
                        other.nick = ''
                        self._emit(other, f"*** Nickname removed, {name} has logged in.\r")
                self._users[handle] = user
                self.stats['logins'] += 1
                try:
                    self._as_actor(user, self._login, user, channel)
                except Exception as ex:
                    # never half logged in (in _users without a channel): SECURITY>CONVERSE-10 MUSS-2
                    log_throttled(logger, logging.ERROR, ('converse-login', type(ex).__name__),
                                  f"Converse: login of {call} failed: {ex!r}", exc_info=True)
                    try:
                        self._logout(user, 'error')
                    except Exception as ex2:
                        logger.warning(f"Converse: cleanup after the failed login of {call}: {ex2!r}")
                    self._users.pop(handle, None)
                    user = None
        self._flush()
        if user is None:
            logger.info(f"Converse: login of {call} refused (already logged in or barred)")
            return False
        logger.info(f"Converse: {call} logged in, channel {user.channel}")
        return True

    def logout(self, handle, reason: str = '/quit'):
        """ Removes a user from all channels; safe to call more than once """
        with self._lock:
            user = self._users.get(handle)
            if user is None:
                return
            self._as_actor(user, self._logout, user, reason)
        self._flush()

    def set_pers_path(self, path: str):
        """ the facade's file for nick and personal text (read now, written by tick); '' memory only """
        with self._lock:
            self.pers_store = PersStore(path, clock=self._clock)

    def _restore_pers(self, user):
        """ under the lock, at login: what the user set here before, else the newest personal text the host
            network told of the name (as TNN). The nick only if no one uses it now """
        from converse.commands import NAME_MAX, PERS_MAX
        store = self.pers_store
        nick, pers = store.local(user.name)
        if not store.has_local(user.name):
            pers = store.net_pers(user.name)
        user.pers = pers[:PERS_MAX]
        nick = nick[:NAME_MAX]
        if nick and nick.lower() != user.name and self.find_user(nick) is None \
                and self.find_login(self.name_of(nick)) is None:          # as /nick checks it
            user.nick = nick

    # ------------------------------------------------- stored nick / personal text, sysop view (KOORDINATION>CORE-152)
    def pers_rows(self, kind: str, offset: int = 0, limit: int = 200, match: str = '') -> dict:
        rows, total = self.pers_store.rows(kind, offset, limit, match)
        return {'kind': kind, 'rows': rows, 'total': total, 'offset': int(offset)}

    def pers_set(self, name: str, host: str = '', nick=None, pers=None) -> tuple:
        """ the sysop changes a stored entry (None: field kept). A local entry reaches a logged-in user at once
            and goes to the host links as if he had typed /nick or /pers; a net entry only changes the store """
        from converse.commands import NAME_MAX, PERS_MAX
        from converse.pers_store import clean
        name = self.name_of(name)
        host = clean(host, hp.NAME_LEN).lower()
        if not name or len(name) > hp.NAME_LEN:
            return False, 'bad name'
        with self._lock:
            if host:
                self.pers_store.learn(name, host, nick=nick, pers=pers, nick_max=NAME_MAX, pers_max=hp.TEXT_LEN)
                return True, 'stored'
            nick = None if nick is None else clean(nick, NAME_MAX)
            pers = None if pers is None else clean(pers, PERS_MAX)
            user = self.find_login(name)
            if nick:
                other = self.find_user(nick)
                if other is None and self.name_of(nick) != nick.lower():
                    other = self.find_login(self.name_of(nick))
                if other is not None and other is not user:          # as /nick checks it
                    return False, f'nickname {nick} is in use'
            self.pers_store.set_local(name, nick=nick, pers=pers, nick_max=NAME_MAX, pers_max=PERS_MAX)
            if user is not None:
                self._as_actor(user, self._pers_live, user, nick, pers)
        self._flush()
        return True, 'stored'

    def pers_delete(self, name: str, host: str = '') -> tuple:
        from converse.pers_store import clean
        name = self.name_of(name)
        host = clean(host, hp.NAME_LEN).lower()
        with self._lock:
            if not self.pers_store.delete(name, host):
                return False, 'no such entry'
            user = None if host else self.find_login(name)
            if user is not None:
                self._as_actor(user, self._pers_live, user, '', '')
        self._flush()
        return True, 'deleted'

    def _pers_live(self, user, nick, pers):
        """ under the lock: the sysop's change on a logged-in user, as his own /nick, /nonick, /pers """
        if nick is not None and nick != user.nick:
            user.nick = nick
            self._emit(user, f"*** Nickname set up: {nick}\r" if nick else "*** Nickname removed.\r")
            self._links_nick(user)
        if pers is not None and pers != user.pers:
            user.pers = pers
            self._emit(user, f"{self._ts()}Personal text {'and data set' if pers else 'deleted'}.\r")
            self._user_change(user, user.channel, user.channel, user.pers or '@')

    def _as_actor(self, user, fnc, *args):
        """ Runs fnc for an action of user; a local_only user sends nothing to the host links """
        old, self._local_actor = self._local_actor, bool(getattr(user, 'local_only', False))
        try:
            return fnc(*args)
        finally:
            self._local_actor = old

    def on_line(self, handle, line: bytes) -> bool:
        """ One complete input line (without CR). False: the user has left (quit/bye) """
        with self._lock:
            user = self._users.get(handle)
            if user is None:
                return False
            text = charset.decode_input(line[:self.limits['line']], user.encoding)
            text = text.replace('\x00', '')
            user.last_input = self._clock()
            user.lines_rx  += 1
            try:
                self._as_actor(user, self._input, user, text)
            except Exception as ex:
                # A broken command must not take the port thread down
                logger.error(f"Converse: error in input of {user.call}: {ex}", exc_info=True)
                self._emit(user, '*** Internal error, sorry.\r')
            alive = handle in self._users
        self._flush()
        return alive

    def _input(self, user, text: str):
        if text.startswith('/'):
            self._command(user, text[1:])
        elif text:
            self._text(user, text)

    def system_message(self, text: str, channel: int = None, exclude=None):
        """ conversd notice to all users (or one channel), e.g. from the sysop """
        with self._lock:
            line = texts.timestamp(self._clock()) + text + '\r'
            for user in self._users.values():
                if user.handle is exclude:
                    continue
                if channel is None or channel in user.channels:
                    self._emit(user, line)
        self._flush()

    def tick(self):
        """ 1-s clock from the core: PING, timeouts of host links """
        self.pers_store.tick()          # a writer thread at most every SAVE_S, never the write itself
        with self._lock:
            if not self._links:
                return
            self._host_tick(self._clock())
            for link in list(self._links.values()):
                self._pump(link)        # the next piece of a state dump
        self._flush()

    def ban_set(self, kind: str, value, reason: str = '', minutes: int = 0, on: bool = True,
                who: str = '') -> tuple:
        """ Sets (on) or lifts a ban of the host network (S3). minutes 0 = no end. (ok, text);
        a barred call that is logged in here is logged out. """
        from cfg.converse_cfg import normalize_guard
        with self._lock:
            now = self._clock()
            item = {'kind': kind, 'value': value, 'reason': reason,
                    'until': now + int(minutes) * 60 if minutes and int(minutes) > 0 else 0}
            probe = normalize_guard({'bans': [item]})['bans']
            if not probe:
                return False, 'invalid'
            ban = probe[0]
            key = (ban['kind'], ban['value'])
            bans = [b for b in self.guard.cfg['bans']
                    if (b['kind'], b['value']) != key and (not b.get('until') or b['until'] > now)]
            if on:
                bans.append(ban)
            elif len(bans) == len([b for b in self.guard.cfg['bans'] if not b.get('until') or b['until'] > now]):
                return False, 'unknown'
            new = dict(self.guard.cfg, bans=bans)
            hook = self.guard_hook
            if callable(hook):
                ok, text = hook(new)        # lock order engine -> facade, like /hostname
                if not ok:
                    return False, text or 'not stored'
            else:
                self.guard.configure(new)
            if on and ban['kind'] == 'call':
                user = self.find_login(ban['value'])
                if user is not None:
                    self._emit(user, "*** You are barred from this convers.\r")
                    self._as_actor(user, self._logout, user, 'barred')
        self._flush()
        logger.info(f"Converse: ban of {ban['kind']} {ban['value']} {'set' if on else 'lifted'}")
        hook = self.audit_hook
        if callable(hook):
            try:
                hook('conv_ban' if on else 'conv_unban', who, kind=ban['kind'], value=ban['value'],
                     minutes=int(minutes or 0) if on else 0, reason=ban['reason'] if on else '')
            except Exception as ex:
                # the ban holds anyway; the audit is a record of it
                log_throttled(logger, logging.WARNING, ('converse-ban-audit',),
                              f"Converse: audit of the ban of {ban['kind']} {ban['value']} failed: {ex!r}")
        return True, ban['value']

    def guard_state(self) -> dict:
        """ Protection for GUI and diagnosis (S3): settings, bans in force, counters, drop record """
        with self._lock:
            now = self._clock()
            return {'cfg': dict(self.guard.cfg), 'bans': self.guard.bans(now), 'counts': dict(self.guard.counts),
                    'hits': dict(self.guard.hits), 'drops': self.guard.drops()}

    def shutdown(self, reason: str = 'shutdown'):
        """ Logs every user out; no new logins afterwards """
        with self._lock:
            self._closed = True
            for link in list(self._links.values()):
                self._link_drop(link, reason)
            for user in list(self._users.values()):
                self._emit(user, f"{texts.timestamp(self._clock())}conversd is going down ({reason}).\r")
                self._logout(user, reason)
        self._flush()
        self.pers_store.flush()
        logger.info("Converse: shut down")

    @property
    def closed(self) -> bool:
        return self._closed

    def reopen(self):
        with self._lock:
            self._closed = False

    ##########################################################
    # Read access (GUI model, statistics, facade). Copies only.
    def is_logged_in(self, handle) -> bool:
        with self._lock:
            return handle in self._users

    def node_cmd_ok(self, handle) -> bool:
        """ A '!' node command of this user (R75 converse interop F3): the same flood protection as a line of
            text (rate_lines in rate_window). Nothing else of the line reaches the engine (no channel, no link,
            no trace). False: not logged in or too many lines (the user got the warning). """
        with self._lock:
            user = self._users.get(handle)
            if user is None:
                return False
            user.last_input = self._clock()
            ok = self._rate(user)
        self._flush()
        return ok

    def get_user(self, handle):
        with self._lock:
            return self._users.get(handle)

    def user_items(self) -> list:
        """ [(handle, {'call', 'channel', 'since'})] of the local users (copies) """
        with self._lock:
            return [(u.handle, {'call': u.call, 'channel': u.channel, 'since': u.login_time})
                    for u in self._users.values()]

    def user_count(self) -> int:
        with self._lock:
            return len(self._users)

    def channel_numbers(self) -> list:
        with self._lock:
            return sorted(self._channels)

    def channel_rows(self, handle=None) -> list:
        """ Read only (web side panel, PRIO 42): [{'channel', 'topic', 'flags', 'users'}], users local
        and remote. Secret and invisible channels only for their members (handle), no user texts """
        with self._lock:
            viewer = self._users.get(handle) if handle is not None else None
            rows = []
            for number in sorted(self._channels):
                ch = self._channels[number]
                member = viewer is not None and number in viewer.channels
                if ('s' in ch.flags or 'i' in ch.flags) and not member:
                    continue
                rows.append({'channel': number, 'topic': ch.topic, 'flags': texts.flags_str(ch.flags),
                             'users': self.count_users(number)})
            return rows

    def channel_members(self, number: int) -> dict:
        """ handle -> LocalUser of one channel """
        with self._lock:
            return {u.handle: u for u in self._users.values() if number in u.channels}

    def snapshot(self) -> dict:
        """ Tk-free state for GUI/CLI. No user texts but the channel topic (the sysop's window shows it, KOORDINATION
        27.12.; converse.win_view leaves it out for secret/private channels) """
        with self._lock:
            now = self._clock()
            return {
                'hostname': self.hostname,
                'uptime':   now - self.start_time,
                'closed':   self._closed,
                'stats':    dict(self.stats),
                'users': [{
                    'name': u.name, 'call': u.call, 'nick': u.nick, 'host': u.host,
                    'channel': u.channel, 'channels': sorted(u.channels),
                    'ops': sorted(c for c, op in u.channels.items() if op),
                    'since': u.login_time, 'idle': now - u.last_input,
                    'away': bool(u.away), 'encoding': u.encoding, 'sysop': u.sysop,
                    'rx': u.lines_rx, 'tx': u.lines_tx, 'dropped': u.dropped,
                } for u in self._users.values()],
                'channels': [{
                    'number': c.number, 'flags': texts.flags_str(c.flags),
                    'topic': str(c.topic or ''),
                    'topic_set': bool(c.topic), 'topic_by': c.topic_by, 'topic_time': c.topic_time,
                    'members': self.count_users(c.number),
                } for c in sorted(self._channels.values(), key=lambda ch: ch.number)],
                'remote_users': [{
                    'name': r.name, 'host': r.host, 'nick': r.nick, 'channels': sorted(r.channels),
                    'ops': sorted(c for c, op in r.channels.items() if op), 'away': bool(r.away),
                    'operator': r.operator, 'via': self._link_name(r.link_id),
                } for r in self._remote.values()],
                'links': self.link_items(),
                'dests': self.dest_items(),
            }

    ##########################################################
    # Helpers
    @staticmethod
    def name_of(call: str) -> str:
        """ TNN: name = call without SSID, lower case """
        return str(call or '').split('-')[0].strip().lower()

    def find_login(self, name: str):
        """ Local user by login name only """
        name = str(name).lower()
        for user in self._users.values():
            if user.name == name:
                return user
        return None

    def find_user(self, name: str):
        """ Local user by login name, else by nick (case-insensitive); then remote users """
        user = self.find_login(name)
        if user is not None:
            return user
        name = str(name).lower()
        for user in self._users.values():
            if user.nick and user.nick.lower() == name:
                return user
        user = self._remote_find(name)
        if user is not None:
            return user
        for user in self._remote.values():
            if user.nick and user.nick.lower() == name:
                return user
        return None

    def _members(self, number: int) -> list:
        """ Local and remote users on a channel """
        return [u for u in list(self._users.values()) + list(self._remote.values()) if number in u.channels]

    def count_users(self, number: int) -> int:
        return len(self._members(number))

    def _get_channel(self, number: int, create=False):
        ch = self._channels.get(number)
        if ch is None and create:
            ch = Channel(number, self._clock())
            self._channels[number] = ch
        return ch

    def _drop_channel_if_empty(self, number: int):
        if number in self._channels and not self.count_users(number):
            del self._channels[number]

    def _ts(self) -> str:
        return texts.timestamp(self._clock())

    def _chan_label(self, number: int) -> str:
        ch = self._channels.get(number)
        if ch is not None and 'i' in ch.flags:
            return 'this invisible channel'
        if ch is not None and 's' in ch.flags:
            return 'secret channel'
        return f"channel {number}"

    ##########################################################
    # Output
    def online_text(self, sysop: bool = False) -> str:
        """ The /who list for someone outside the converse (TNN 'CONVERS O' at the node prompt):
        hidden (+s, +i) channels only for a sysop """
        with self._lock:
            viewer = LocalUser(None, '', '', self.hostname, None, 'UTF-8', sysop, self._clock())
            return self._list_text(viewer)

    def _emit(self, user, text: str):
        if self._net_actor and getattr(user, 'on_air', False):
            self.stats['net_held'] += 1         # radio boundary: internet lines stay off the air
            return
        self._out.append((user, text))

    def _emit_raw(self, sink, encoding, text: str):
        """ Output to someone who is not (yet) a user, e.g. a refused login """
        tmp = LocalUser(None, '', '', '', sink, encoding, False, 0)
        self._out.append((tmp, text))

    def _flush(self):
        with self._send_lock:
            with self._lock:
                out, self._out = self._out, []
                for link in self._links.values():
                    link.burst = 0
                closing, self._closing = self._closing, []
                audits, self._audits = self._audits, []
                traced, self._trace_out = self._trace_out, []
                subs = list(self._trace_subs)
            for entry in traced:
                for cb in subs:
                    try:
                        cb(*entry)
                    except Exception as ex:
                        logger.warning(f"Converse: trace subscriber failed: {ex}")
            self._run_audits(audits)
            if not out and not closing:
                return
            # one delivery per user, bounded
            per_user = {}
            order    = []
            for user, text in out:
                if id(user) not in per_user:
                    per_user[id(user)] = [user, []]
                    order.append(id(user))
                per_user[id(user)][1].append(text)
            overflow = []
            for key in order:
                user, parts = per_user[key]
                text = ''.join(parts)
                if not isinstance(user, HostLink):
                    text = charset.repair_output(text)
                try:
                    data = text.encode(user.encoding, 'replace')
                except (LookupError, TypeError) as ex:
                    # unknown encoding (user DB): latin-1 instead of losing the whole delivery
                    # (long-run review DEV-Cleanup L3)
                    log_throttled(logger, logging.WARNING, ('converse-encoding', str(user.encoding)),
                                  f"Converse: encoding {user.encoding!r} of {user.call} not usable "
                                  f"({ex}), latin-1 used")
                    data = text.encode('latin-1', 'replace')
                if isinstance(user, HostLink):
                    # a cut host line would be wrong protocol: drop the link instead
                    limit = int(self.limits['link_queue'])
                    if limit and len(data) > limit:
                        overflow.append(user)
                        continue
                    user.bytes_tx += len(data)
                else:
                    limit = int(self.limits['queue'])
                    if limit and len(data) > limit:
                        data = data[:limit] + b'\r*** Output truncated.\r'
                        self.stats['dropped'] += 1
                try:
                    user.sink(data)
                except Exception as ex:
                    log_throttled(logger, logging.WARNING, ('converse-sink', str(user.call), type(ex).__name__),
                                  f"Converse: output to {user.call} failed: {ex!r}")
            for closer, reason in closing:
                try:
                    closer(reason)
                except Exception as ex:
                    log_throttled(logger, logging.WARNING, ('converse-closer', type(ex).__name__),
                                  f"Converse: closing a host link failed: {ex!r}")
            if overflow:
                with self._lock:
                    for link in overflow:
                        self.stats['dropped'] += 1
                        self._link_drop(link, 'queue overflow')
                self._flush()

    def _audit_later(self, action: str, who: str, **detail):
        """ Into the security audit after this delivery, outside the engine lock (SECURITY>CONVERSE-12 SOLL 1).
        Never user texts: only names, numbers, lengths. """
        self._audits.append((action, who, detail))

    def _run_audits(self, audits):
        hook = self.audit_hook
        if not audits or not callable(hook):
            return
        for action, who, detail in audits:
            try:
                hook(action, who, **detail)
            except Exception as ex:
                # the command was done anyway; the audit is a record of it
                log_throttled(logger, logging.WARNING, ('converse-audit', action),
                              f"Converse: audit of {action} failed: {ex!r}")

    ##########################################################
    # Login / logout (TNN name_command, bye_command2)
    def _login(self, user, channel):
        ts = self._ts()
        try:
            channel = int(channel)
        except (TypeError, ValueError):
            channel = 0
        self._emit(user, f"{texts.CONVTYPE} @ {self.hostname} PoPT-Converse {self.version} - "
                         f"Type /HELP for help.\r")
        if not 0 <= channel <= texts.MAX_CHANNEL:
            self._emit(user, f"{ts}Channel numbers must be in the range 0..{texts.MAX_CHANNEL}.\r")
            channel = 0
        ch = self._channels.get(channel)
        if ch is not None and 'p' in ch.flags and not user.sysop:
            self._emit(user, f"{ts}You need an invitation to join channel {channel}.\r")
            self._channel_notice(channel, f"{ts}{user.display_name()}@{user.host} try to join your privat channel.\r")
            channel, ch = 0, self._channels.get(0)
        if ch is not None:
            cnt = self.count_users(channel)
            self._emit(user, f"{ts}You are now talking to channel {channel}. "
                             + ("You're alone.\r" if not cnt else f"There are {cnt + 1} users.\r"))
            self._show_topic_short(user, ch)
            op = not self._has_op(channel) or self._fixed_op(user, channel)
        else:
            self._get_channel(channel, create=True)
            self._emit(user, f"*** You created a new channel {channel}.\r")
            op = True
        user.channels[channel] = op
        user.channel = channel
        self._user_change(user, -1, channel, user.pers)
        if op:
            self._lflood(hp.fmt('oper', 'conversd', channel, user.name))
            self._emit(user, texts.op_text(ts, channel))
        self._links_nick(user)
        if user.pers:
            # TNN: the stored text on its own line, a closing '***' (R75 converse interop F4)
            self._emit(user, f"*** Personal text and data set.\r{user.pers}\r***\r")
        else:
            self._emit(user, "*** Please set your personal text. ( /H PERS )\r")

    def _logout(self, user, reason):
        for number in list(user.channels):
            del user.channels[number]
            self._drop_channel_if_empty(number)
            self._user_change(user, number, -1, reason)
        user.channel = -1
        self._users.pop(user.handle, None)
        self.stats['logouts'] += 1
        logger.info(f"Converse: {user.call} logged out")

    def _has_op(self, number: int) -> bool:
        return any(u.channels.get(number) for u in self._members(number))

    def _show_topic_short(self, user, ch):
        if ch.topic:
            self._emit(user, f"*** current Topic by: {ch.topic_by} ({texts.ts(ch.topic_time, self._clock())}):\r"
                             f"               {ch.topic}\r")

    ##########################################################
    # Distribution (TNN send_user_change_msg, send_msg_to_channel, send_msg_to_user)
    def _user_change(self, user, old: int, new: int, pers: str, when=None, src_link=None):
        """ join / leave / personal text notices to the other local users, USER to the links.
        user may be a RemoteUser (src_link: the link it came from). """
        if when is None:
            when = self._clock() if new < 0 else user.login_time
        self._links_user(user, old, new, pers, when, src_link)
        ts   = self._ts()
        who  = f"{user.display_name()}@{user.host}"
        for p in self._users.values():
            if p is user:
                continue
            if old == new and new != -1:
                ch = self._channels.get(new)
                inv = ch is not None and 'i' in ch.flags
                if (p.verbose and not inv) or new in p.channels:
                    if pers and pers != '@':
                        self._emit(p, f"{ts}{who} on {self._chan_label(new)} set personal text:\r    {pers}\r")
                    else:
                        self._emit(p, f"{ts}{who} on {self._chan_label(new)} removed personal text.\r")
                continue
            if old >= 0:
                ch = self._channels.get(old)
                inv = ch is not None and 'i' in ch.flags
                if (p.verbose and not inv) or old in p.channels:
                    if len(pers or '') < 2:
                        self._emit(p, f"{ts}{who} left {self._chan_label(old)}.\r")
                    else:
                        self._emit(p, f"{ts}{who} left {self._chan_label(old)} ({pers}).\r")
            if new >= 0:
                ch = self._channels.get(new)
                inv = ch is not None and 'i' in ch.flags
                if new in p.channels or (not inv and (p.verbose or user.name in p.notify)):
                    self._emit(p, f"{ts}{who} joined {self._chan_label(new)}\r")

    def _channel_notice(self, number: int, line: str, exclude=None):
        for p in self._users.values():
            if p is not exclude and number in p.channels:
                self._emit(p, line)

    def _send_to_channel(self, sender, number: int, text: str, exclude=None, conversd=False, src_link=None):
        """ TNN send_msg_to_channel. conversd=True: text is a ready notice (e.g. /me) """
        self.stats['msgs'] += 1
        self._links_channel(sender, number, text, conversd, src_link)
        # No user text in the log (user data), only who and how much
        logger.debug(f"Converse CH {number}: message from {getattr(sender, 'call', '?')}, len={len(text)}")
        for p in self._users.values():
            if p is sender or p is exclude or number not in p.channels:
                continue
            if sender is not None and sender.name in p.filter:
                continue
            if conversd:
                self._emit(p, text + '\r')
            else:
                addchan = '' if p.channel == number else f"{number}:"
                self._emit(p, texts.formline(f"<{addchan}{sender.display_name()}>:", text, p.width))
            p.lines_tx += 1

    def _local_only_note(self, target) -> str:
        return (f"{self._ts()}{target.display_name()}@{target.host} is not reachable from here "
                f"(local only).\r")

    def _send_to_user(self, sender, target, text: str):
        """ TNN send_msg_to_user. sender may be a SenderView (from a link), target a RemoteUser """
        self.stats['privmsgs'] += 1
        src_link = getattr(sender, 'link', None)
        if isinstance(target, RemoteUser):
            if getattr(sender, 'local_only', False):
                # web user that stays on this host (PRIO 42): say so instead of dropping silently
                self._emit(sender, self._local_only_note(target))
                return
            self._links_umsg(sender.display_name(), target, text, src_link)
            return
        if sender.name in target.filter:
            note = f"{self._ts()}Your messages are ignored by {target.name}"
            if isinstance(sender, SenderView):
                self._reply_umsg(src_link, sender.name, note)
            else:
                self._emit(sender, note + '\r')
            return
        if isinstance(sender, SenderView) and sender.name == 'conversd':
            self._emit(target, text + '\r')        # notice of a host (route, links, invite)
            return
        bell = '\a' if target.beep else ''
        self._emit(target, bell + texts.formline(f"<*{sender.display_name()}*>:", text, target.width))
        target.lines_tx += 1

    def _text(self, user, text: str):
        """ A line without '/': to the default channel or the query partner """
        if not self._rate(user):
            return
        if user.away:
            self._emit(user, "*** You are away, aren't you ? :-)\r")
        if not user.query:
            ch = self._channels.get(user.channel)
            if ch is None:
                return
            if user.is_op(user.channel) or 'm' not in ch.flags:
                self._send_to_channel(user, user.channel, text)
            else:
                self._emit(user, "*** This is a moderated channel. Only channel operators may write.\r")
            return
        target = self.find_user(user.query)
        if target is None:
            self._emit(user, "*** Queried user left convers.\r")
        else:
            self._send_to_user(user, target, text)

