# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
""" Host links of the converse (conversd Ping-Pong as TNN implements it), as mixin of the engine.

Transport-free: a link is opened with a sink (bytes out) and a closer (disconnect request);
complete input lines come in through link_input(). See berichte/TNN_CONVERSD_PROTOKOLL.md.

Rules taken from TNN:
- each event goes to each other link at most once and never back to the link it came from
  (TNN 'locked' flags); this only terminates in a tree, so a host that becomes reachable over a
  second link is a loop: the link is dropped ('loop detect'), the transport locks it for 1 h;
- only the neighbour that is configured may become a host (checked by the transport);
- the wire is ISO-8859-1.
Deviations on purpose (user decision N27): remote MODE/OPER/TOPI act on channels only, a remote
operator never gets local rights; limits against floods on links (TNN has none).
"""
import logging
import re

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from converse import hostproto as hp
from converse import texts
from converse.guard import facts
from converse.hostlink import HostLink, RemoteUser, Destination, ST_HOST, ST_UNKNOWN

from cfg.converse_const import HOST_LIMITS  # noqa: F401  (R61: pure, the settings page reads it)
TRACE_CHANNEL = 32767
TRACE_OUT_MAX = 2000    # trace lines waiting for the next delivery (window subscribers)
# The state dump to a new neighbour waits in a backlog of its link and goes out in pieces of
# link_queue // DUMP_PARTS bytes, only while the transport has room (Testwache 22.12.: in ONE
# delivery it exceeded link_queue and dropped every new link from ~4000 memberships on)
DUMP_PARTS    = 4
LINK_SHARE    = (3, 4)  # share of remote_users_max/dests_max one link may fill (with other links up)
MODE_NAMES_MAX = 16     # names of one MODE line (+o); more are ignored (hardening R40)
PING_FIRST    = 60      # s after the handshake
HOST_AGAIN_MIN = 30         # s after the handshake: a HOST before is a duplicate, after it a restart of the partner
PING_NOREPLY  = 7300    # s without PONG: rtt reset, destinations unreachable


class SenderView:
    """ Sender of a CMSG/UMSG from a link, for the local distribution code """

    def __init__(self, frm: str, link):
        self.name    = frm.split(':')[0]
        self._disp   = frm
        self.link    = link
        self.host    = ''

    def display_name(self) -> str:
        return self._disp


class ConverseHost:
    """ Needs the engine attributes (_lock, _links, _remote, _dests, _emit, ...) """

    ##########################################################
    # Transport API
    def link_open(self, link_id, sink, closer=None, peer: str = '', outgoing: bool = False,
                  encoding: str = hp.LINK_ENCODING, expect: str = '', on_air: bool = True,
                  net: bool = False, pending=None) -> bool:
        """ A transport link is up. outgoing=True: we connected, so we send /..HOST first
        (the transport has sent 'convers' before). False: refused (closed, full, id in use).
        expect: the host name the partner must announce; '' = the announced name is taken and
        reported to host_learned(peer, host) (KOORDINATION>CONVERSE-21).
        Radio boundary (PRIO 56): on_air = the link goes over radio; net = an internet link: what
        comes from it never goes to on_air links or to local users on radio ports.
        pending: callable() -> bytes the transport still has to send; the state dump to the
        partner is passed on only while it is small (None = always room). """
        with self._lock:
            if self._closed or link_id in self._links or len(self._links) >= int(self.limits['links_max']):
                return False
            link = HostLink(link_id, sink, closer, peer, outgoing, encoding, self._clock())
            link.expect = str(expect or '').lower()
            link.on_air = bool(on_air)
            link.net = bool(net)
            link.pending = pending
            self._links[link_id] = link
            if outgoing:
                self._lsend(link, self._host_line_out())
        self._flush()
        logger.info(f"Converse: host link {link.name or link_id} opened ({'out' if outgoing else 'in'})")
        return True

    def link_input(self, link_id, line: bytes) -> bool:
        """ One complete line (without CR/LF) from a link. False: the link is gone. """
        with self._lock:
            link = self._links.get(link_id)
            if link is None:
                return False
            raw = bytes(line[:self.limits['line']])
            link.bytes_rx += len(raw)
            ok, warn = link.rate_ok(self._clock(), int(self.limits['link_rate_lines']),
                                    float(self.limits['link_rate_window']))
            if not ok:
                self.stats['dropped'] += 1
                if warn:
                    logger.warning(f"Converse: too many lines from host link {link.name}, dropped")
            else:
                text = raw.decode(link.encoding, 'replace').replace('\x00', '')
                link.lines_rx += 1
                self._trace('RX', link, text)
                old, self._net_actor = self._net_actor, link.net
                try:
                    self._host_input(link, text)
                except Exception as ex:
                    log_throttled(logger, logging.ERROR, ('converse-host-line', link.link_id, type(ex).__name__),
                                  f"Converse: error in host line from {link.name}: {ex!r}", exc_info=True)
                finally:
                    self._net_actor = old
            alive = link_id in self._links
        self._flush()
        return alive

    def link_close(self, link_id, reason: str = ''):
        """ The transport lost the link. Safe to call more than once. """
        with self._lock:
            link = self._links.get(link_id)
            if link is None:
                return
            self._link_gone(link, reason or f"{self.hostname}<>{link.name} broken")
        self._flush()

    def link_state(self, link_id) -> str:
        """ 'unknown' (before /..HOST), 'host', or '' if there is no such link """
        with self._lock:
            link = self._links.get(link_id)
            return link.state if link is not None else ''

    def link_items(self) -> list:
        """ Copies for /links, GUI and statistics. No user texts. """
        with self._lock:
            now = self._clock()
            return [{
                'id': l.link_id, 'peer': l.peer, 'host': l.host, 'state': l.state, 'rev': l.rev,
                'features': l.features, 'outgoing': l.outgoing, 'since': l.statetime,
                'age': now - l.statetime, 'rxtime': l.rxtime, 'txtime': l.txtime,
                'lines_rx': l.lines_rx, 'lines_tx': l.lines_tx, 'bytes_rx': l.bytes_rx,
                'bytes_tx': l.bytes_tx, 'dropped': l.dropped, 'net': l.net, 'on_air': l.on_air,
                'users': sum(1 for r in self._remote.values() if r.link_id == l.link_id),
                'pong_time': l.pong_time,
            } for l in self._links.values()]

    def dest_items(self) -> list:
        with self._lock:
            return [{'name': d.name, 'rtt': d.rtt, 'rev': d.rev,
                     'via': self._link_name(d.link_id)} for d in sorted(self._dests.values(), key=lambda x: x.name)]

    def _host_tick(self, now: float):
        # each link on its own: an error on one link must not stop PING and timeouts of the others
        # (long-run review DEV-Cleanup L3)
        for link in list(self._links.values()):
            try:
                self._host_tick_link(link, now)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('converse-tick', link.link_id),
                              f"Converse: clock of host link {link.name or link.link_id} failed: {ex!r}",
                              exc_info=True)

    def _host_tick_link(self, link, now: float):
        if link.state == ST_UNKNOWN:
            if now - link.since > float(self.limits['host_timeout']):
                self._link_drop(link, 'timeout')
            return
        if link.test_next < now:
            if link.test_wait and link.test_wait + PING_NOREPLY < now:
                link.rxtime = link.txtime = 0
                for d in list(self._dests.values()):
                    if d.link_id == link.link_id:
                        self._dest_update(link, d.name, 0, '')
            self._lsend(link, hp.fmt('ping'))
            link.test_wait = now
            link.test_next = now + PING_NOREPLY

    ##########################################################
    # Link helpers
    def _host_line_out(self) -> str:
        return hp.fmt('host', self.hostname, hp.REV, hp.FEATURES)

    def _link_name(self, link_id) -> str:
        link = self._links.get(link_id)
        return link.name if link is not None else ''

    def _host_links(self, exclude=None):
        return [l for l in self._links.values() if l.state == ST_HOST and l is not exclude]

    def _lsend(self, link, line: str):
        if self._local_actor:
            # a local_only user (web, PRIO 42) is invisible in the host network
            self.stats['local_only'] = self.stats.get('local_only', 0) + 1
            return
        if self._net_actor and link.on_air:
            # radio boundary (PRIO 56): lines of an internet link stay off the air
            self.stats['net_held'] = self.stats.get('net_held', 0) + 1
            return
        if not self._guard_line(link, line):
            return
        queue = int(self.limits['link_queue'])
        if queue and not link.burst:
            # first line of this delivery: what the transport still holds counts, so the transport
            # queue (TCP TX_MAX) never takes more than about two pieces (SOLL-3)
            link.burst = self._waiting(link)
        if link.backlog or (queue and link.burst + len(line) > self._part()):
            # the dump is still going out, or this delivery is full (a link that goes away sends all
            # its leave lines at once: SECURITY>CONVERSE-10 MUSS-1, cascade of 'queue overflow'):
            # later lines queue behind and go out in pieces (_pump), in order
            link.backlog.append(line)
            link.backlog_bytes += len(line)
            return
        link.burst += len(line)
        self._out.append((link, line))
        link.lines_tx += 1
        self._trace('TX', link, line)

    def _guard_line(self, link, line: str) -> bool:
        """ Protection (S3) for a line to a link: bans, filters towards the internet """
        cmd, rest = hp.split_command(line.rstrip('\r'))
        return cmd is None or self._guard_ok('out', link, cmd, rest)

    def _guard_ok(self, direction: str, link, cmd: str, rest: str) -> bool:
        """ Protection (PRIO 56 S3, converse/guard.py) of one host line; False: dropped, counted
        and recorded (without text) """
        f = facts(cmd, rest)
        if f['user'] and not f['host']:
            if direction == 'in':
                ru = self._remote_find(f['user'], link_id=link.link_id)
            else:
                ru = None if self.find_login(f['user']) is not None else self._remote_find(f['user'])
            f['host'] = ru.host if ru is not None else (self.hostname if direction == 'out' else '')
        reason = self.guard.check(direction, link, cmd, f, self._clock(), link.net)
        if not reason:
            return True
        self.stats['dropped'] += 1
        self.stats['guard'] = self.stats.get('guard', 0) + 1
        log_throttled(logger, logging.WARNING, ('converse-guard', link.link_id, direction, reason.split()[0]),
                      f"Converse: {cmd.upper()} of {f['user'] or '?'}@{f['host'] or '?'} "
                      f"{'from' if direction == 'in' else 'to'} host link {link.name or link.link_id} "
                      f"dropped ({reason})")
        return False

    def _part(self) -> int:
        """ Bytes per link and delivery: a piece of the dump, the most of live lines at once """
        return max(1024, int(self.limits['link_queue']) // DUMP_PARTS)

    @staticmethod
    def _waiting(link) -> int:
        """ Bytes the transport of a link still has to send (0: unknown) """
        try:
            return max(0, int(link.pending())) if callable(link.pending) else 0
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('converse-pending', type(ex).__name__),
                          f"Converse: send state of host link {link.name} not readable: {ex!r}")
            return 0

    def _pump(self, link):
        """ Under the lock: the next piece of the backlog (dump) of a link, if the transport has room """
        if not link.backlog or self._links.get(link.link_id) is not link:
            return
        part = self._part()
        if link.backlog_bytes > int(self.limits['dump_max']) + int(self.limits['link_queue']):
            # live lines behind the dump pile up: the partner does not take them
            self.stats['dropped'] += 1
            self._link_drop(link, 'queue overflow')
            return
        waiting = self._waiting(link)
        if waiting >= part:
            return                      # the transport is still busy: the next tick tries again
        sent = 0
        while link.backlog and sent < part:
            line = link.backlog.popleft()
            link.backlog_bytes -= len(line)
            sent += len(line)
            link.burst += len(line)
            self._out.append((link, line))
            link.lines_tx += 1
            self._trace('TX', link, line)

    def _lflood(self, line: str, exclude=None):
        for link in self._host_links(exclude):
            self._lsend(link, line)

    def _link_drop(self, link, reason: str):
        """ Engine-side disconnect (loop, timeout, reorg, queue) """
        if reason == 'loop detect':
            self.stats['loops'] = self.stats.get('loops', 0) + 1
        self._link_gone(link, reason)
        if link.closer is not None:
            self._closing.append((link.closer, reason))

    def _link_gone(self, link, reason: str):
        """ TNN bye_command2() for a host: destinations unreachable, its users leave """
        if self._links.get(link.link_id) is not link:
            return
        del self._links[link.link_id]
        old, self._net_actor = self._net_actor, self._net_actor or link.net
        try:
            self._link_gone_users(link, reason)
        finally:
            self._net_actor = old
        logger.info(f"Converse: host link {link.name or link.link_id} closed ({reason})")

    def _link_gone_users(self, link, reason: str):
        if link.state == ST_HOST:
            for d in list(self._dests.values()):
                if d.link_id == link.link_id:
                    self._dest_update(link, d.name, 0, '')
            for key, ru in list(self._remote.items()):
                if ru.link_id != link.link_id:
                    continue
                for number in list(ru.channels):
                    del ru.channels[number]
                    self._drop_channel_if_empty(number)
                    self._user_change(ru, number, -1, reason, when=self._clock())
                del self._remote[key]

    def trace_subscribe(self, callback):
        """ Converse window: callback(time, direction, link name, line) for every host line while
        subscribed, independent of the 'trace' switch (coordinator decision CONVERSE>KOORDINATION-56) """
        with self._lock:
            if callback not in self._trace_subs:
                self._trace_subs.append(callback)

    def trace_unsubscribe(self, callback):
        with self._lock:
            if callback in self._trace_subs:
                self._trace_subs.remove(callback)
            if not self._trace_subs:
                self._trace_out = []

    def _trace(self, direction: str, link, line: str):
        """ TNN protocol trace on channel 32767 (user decision N27: allowed, off by default),
        and to the subscribers of the converse window (delivered by _flush, outside the lock) """
        readers = [u for u in self._users.values() if TRACE_CHANNEL in u.channels] \
            if self.limits.get('trace') else []
        if not readers and not self._trace_subs:
            return
        shown = hp.clean(line.replace(hp.PREFIX, '/..').rstrip('\r\n'), 300)
        name = link.name or str(link.link_id)
        if self._trace_subs and len(self._trace_out) < TRACE_OUT_MAX:
            self._trace_out.append((self._clock(), direction, name, shown))
        if readers:
            out = f"{self._ts()}{direction} {name}: {shown}\r"
            for u in readers:
                self._emit(u, out)

    def _is_looped(self, link, host: str) -> bool:
        """ TNN is_looped(): our own name, or known over another link """
        if host == self.hostname:
            return True
        d = self._dests.get(host)
        if d is None or d.link_id == link.link_id or not d.rtt:
            return False
        # known over the running link of the same partner: a new link of it (TCP, kept until its
        # HOST exchange - DEV-Security S2), not a loop; the reorg below drops the old one
        return not (link.peer and any(o.link_id == d.link_id and o.peer == link.peer and o.host == host
                                      for o in self._links.values()))

    def _share_ok(self, link, entries, key: str) -> bool:
        """ One link may fill at most LINK_SHARE of a table while other host links are up, so one
        partner cannot take all of it (hardening R40 SOLL-2) """
        if len(self._host_links(link)) == 0:
            return True
        mine = sum(1 for x in entries if x.link_id == link.link_id)
        return mine < max(1, int(self.limits[key]) * LINK_SHARE[0] // LINK_SHARE[1])

    def _dest_update(self, link, name: str, rtt: int, rev: str):
        """ TNN update_destinations() """
        d = self._dests.get(name)
        if d is None:
            if len(self._dests) >= int(self.limits['dests_max']) or \
                    not self._share_ok(link, self._dests.values(), 'dests_max'):
                self.stats['dropped'] += 1
                return
            d = Destination(name, link.link_id, rev)
            self._dests[name] = d
        else:
            d.rev = rev
            d.link_id = link.link_id
        if len(name) < 4:
            return
        d.rtt = rtt
        if abs(rtt - d.last_sent) > d.last_sent // 8:
            for other in self._links.values():
                if other.state != ST_HOST or other.link_id == d.link_id:
                    continue
                if rtt:
                    line = hp.fmt('dest', name, rtt + other.rtt(), rev)
                else:
                    line = hp.fmt('dest', name, 0)
                d.last_sent = rtt
                self._lsend(other, line)

    def _remote_find(self, name: str, host: str = None, link_id=None):
        for ru in self._remote.values():
            if ru.name == name and (host is None or ru.host == host) \
                    and (link_id is None or ru.link_id == link_id):
                return ru
        return None

    def _net_time(self, when: int):
        """ A time from a host line: 1..now+1 day, else None (SECURITY>CONVERSE-10 MUSS-2: a time far
        in the future broke localtime() and blocked every later topic) """
        return when if 0 < when <= self._clock() + 86400 else None

    def _wire_time(self, when) -> int:
        """ TNN: a time equal to now is sent as now+1 """
        now = int(self._clock())
        when = int(when)
        return when + 1 if when == now else when

    ##########################################################
    # Local events → links (called by the engine and the user commands)
    def _links_user(self, user, old: int, new: int, pers: str, when, src_link=None):
        if not self._links:
            return
        host = user.host if isinstance(user, RemoteUser) else self.hostname
        when = self._wire_time(when)
        for link in self._host_links(src_link):
            self._lsend(link, hp.fmt('user', user.name, host, when, old, new, hp.pers_for(link.rev, pers)))

    def _links_channel(self, sender, number: int, text: str, conversd: bool, src_link=None):
        """ CMSG to the links that have members on the channel; never for +l channels """
        if not self._links:
            return
        ch = self._channels.get(number)
        if ch is not None and 'l' in ch.flags:
            return
        frm = 'conversd' if conversd else sender.display_name()
        sent = set()
        for ru in self._remote.values():
            if number not in ru.channels or ru.link_id in sent:
                continue
            link = self._links.get(ru.link_id)
            if link is None or link is src_link or link.state != ST_HOST:
                continue
            sent.add(ru.link_id)
            self._lsend(link, hp.fmt('cmsg', frm, number, text))

    def _links_nick(self, user):
        """ TNN send_uaddmsg(): nickname to the hosts that understand it (feature 'n') """
        if not user.nick:
            return
        for link in self._host_links():
            if link.nick_ok:
                self._lsend(link, hp.fmt('uadd', user.name, self.hostname, user.nick, -1,
                                         hp.pers_for(link.rev, user.pers) or '~~'))

    def _links_umsg(self, frm: str, target, text: str, src_link=None):
        link = self._links.get(target.link_id)
        if link is None or link is src_link or link.state != ST_HOST:
            self.stats['dropped'] += 1
            return
        self._lsend(link, hp.fmt('umsg', frm, target.name, text))

    def _reply_umsg(self, link, to: str, text: str):
        """ conversd notice to a remote user, back over the link it came from """
        if link is not None and link.state == ST_HOST:
            self._lsend(link, hp.fmt('umsg', 'conversd', to, text))

    ##########################################################
    # Input dispatch
    def _host_input(self, link, text: str):
        if not hp.is_host_line(text):
            # node banners and prompts before /..HOST, user commands from a host: ignored (TNN)
            return
        cmd, rest = hp.split_command(text)
        if link.state == ST_UNKNOWN:
            if cmd == 'host':
                self._h_host(link, hp.Args(rest))
            elif link.outgoing and cmd is not None:
                logger.info(f"Converse: host link {link.name or link.link_id}: '{cmd}' before the answer "
                            f"to our HOST, the partner still holds the old link - dropped, dialing again")
                self._link_drop(link, hp.STALE_REASON)
            return
        if cmd == 'host':
            # a second HOST right after the handshake is a duplicate (TNN sends it so, replay fixture: 0.1 s);
            # a later one on an incoming link: the partner restarted (_h_host_again)
            if not link.outgoing and self._clock() - link.statetime >= HOST_AGAIN_MIN:
                self._h_host_again(link, rest)
            return
        if cmd is None:
            self._h_unknown(link, text)
            return
        if not self._guard_ok('in', link, cmd, rest):
            return
        getattr(self, '_h_' + cmd)(link, hp.Args(rest))
        if cmd == 'nick':
            self._h_unknown(link, text)     # R80: passed on unchanged as before, only now also read here

    def _h_nick(self, link, a):
        """ NICK <user> <host> <newnick> (R80, live replay PRIO 178, 211 lines in 60 h): a user of another host
        changed the nickname. The remote user table follows it (/who showed the old nick); the line itself goes on
        unchanged (_host_input). An empty new nick or the name itself clears the nick, like UADD. Only a remote
        user behind this link: never a local user, never one of another link. """
        name = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        nick = hp.clean(a.cs(), 9)
        ru = self._remote_find(name, host, link.link_id) if name and host else None
        if ru is None:
            return
        ru.nick = '' if not nick or nick.lower() == name else nick
        self.pers_store.learn(name, host, nick=ru.nick, pers=None, pers_max=hp.TEXT_LEN)    # '' clears it

    def _h_unknown(self, link, text: str):
        """ Spec: unknown host commands are passed on unchanged (TNN: to every other host) """
        if len(text) > int(self.limits['link_fwd_len']) or \
                not link.fwd_ok(self._clock(), int(self.limits['link_fwd_lines']),
                                float(self.limits['link_rate_window'])):
            self.stats['dropped'] += 1
            return
        self._lflood(text + '\r', exclude=link)

    def _h_host_again(self, link, rest: str):
        """ HOST on an established incoming link: the partner restarted and dialed again, and our L2 took
        its SABM as a reset of the old session (AXIP hunt R42: PoPT and TNN do so) - its new handshake
        lands here. Before, it was ignored and the partner waited for PING or its HOST timeout (60-75 s).
        Now the old state of the partner ends (its users leave, its destinations go) and the handshake runs
        again on the same connection: our HOST answer and the dump. A HOST without a name changes
        nothing (it would leave the link without a host until the timeout; SECURITY>CONVERSE-20 NIT). """
        if not hp.cut_name(hp.Args(rest).lc()):
            return
        logger.info(f"Converse: host link {link.name or link.link_id}: HOST again, the partner restarted - "
                    f"its old state ends, new handshake")
        # as _link_gone: out of the table while its users leave, so their USER -1 goes to the other links only
        del self._links[link.link_id]
        old, self._net_actor = self._net_actor, self._net_actor or link.net
        try:
            self._link_gone_users(link, f"{self.hostname}<>{link.host or link.name} broken")
        finally:
            self._net_actor = old
            self._links[link.link_id] = link
        link.state = ST_UNKNOWN
        link.host = ''
        self._h_host(link, hp.Args(rest))

    def _h_host(self, link, a):
        host = hp.cut_name(a.lc())
        if not host:
            return
        rev = hp.clean(a.cs(), 8) or '?'
        features = hp.clean(a.cs(), 16)
        if link.peer and host != self.hostname and any(
                o is not link and o.state == ST_HOST and o.host == host and o.peer != link.peer
                for o in self._links.values()):
            # another configured partner already IS this host (direct link): two partners with one
            # name are a setup error, not a loop - refused, never locked for an hour (CONVERSE-21,
            # test matrix round 26). Our own name and hosts known only further away stay loops (TNN).
            self._link_drop(link, 'host in use: ' + host)
            return
        if self._is_looped(link, host):
            self._link_drop(link, 'loop detect')
            return
        if link.expect and host != link.expect:
            # a fixed name: a partner that calls itself otherwise is refused (the facade warns
            # with both names, throttled)
            logger.debug(f"Converse: host link {link.peer} announced {host}, expected {link.expect}")
            self._link_drop(link, 'wrong host: ' + host)
            return
        if link.peer and not link.expect:
            learned = self.host_learned
            if callable(learned):
                learned(link.peer, host)        # facade: records only (lock order engine -> facade)
        for other in list(self._links.values()):
            if other is link:
                continue
            if (other.host and other.host == host) or (link.peer and other.peer == link.peer):
                self._link_drop(other, 'link reorg')
        now = self._clock()
        link.state     = ST_HOST
        link.host      = host
        link.rev       = rev
        link.features  = features
        link.statetime = now
        link.test_wait = now
        link.test_next = now + PING_FIRST
        if not link.outgoing:
            self._lsend(link, self._host_line_out())
        self._dump(link)
        logger.info(f"Converse: host link to {link.name} ({rev}) established")

    def _dump(self, link):
        """ State to a new neighbour (TNN h_host_command). Collected into the backlog of the link
        (at most dump_max bytes, the rest is cut and counted), then passed on in pieces (_pump). """
        if self._local_actor or (self._net_actor and link.on_air):
            return                      # as _lsend: nothing for this link
        lines = []
        size = [0]
        limit = int(self.limits['dump_max'])
        self._dest_update(link, link.host, 1, link.rev)     # the new host to the other links

        class _Cut(Exception):
            pass

        def put(line):
            if not self._guard_line(link, line):
                return
            if size[0] + len(line) > limit:
                raise _Cut()
            lines.append(line)
            size[0] += len(line)
        try:
            self._dump_lines(link, put)
        except _Cut:
            self.stats['dump_cut'] = self.stats.get('dump_cut', 0) + 1
            log_throttled(logger, logging.WARNING, ('converse-dump-cut', link.link_id),
                          f"Converse: state for host link {link.name} cut at {limit} bytes (dump_max)")
        link.backlog.extend(lines)
        link.backlog_bytes += size[0]
        self._pump(link)

    def _dump_lines(self, link, put):
        for d in sorted(self._dests.values(), key=lambda x: x.name):
            if d.rtt and d.link_id != link.link_id:
                put(hp.fmt('dest', d.name, d.rtt + 99, d.rev))
                # TNN leaves last_sent at 0 here, so a later loss (rtt 0) is never announced
                d.last_sent = d.rtt
        for u in self._users.values():
            if u.local_only:
                continue                # web user: stays on this host (PRIO 42)
            for number, op in u.channels.items():
                put(hp.fmt('user', u.name, self.hostname, int(u.login_time), -1, number,
                           hp.pers_for(link.rev, u.pers)))
                if op:
                    put(hp.fmt('oper', 'conversd', number, u.name))
            if link.nick_ok and u.nick:
                put(hp.fmt('uadd', u.name, self.hostname, u.nick, -1, hp.pers_for(link.rev, u.pers) or '~~'))
            if u.away:
                put(hp.fmt('away', u.name, self.hostname, int(u.away_time), u.away))
        for ru in self._remote.values():
            if ru.link_id == link.link_id:
                continue
            for number, op in ru.channels.items():
                put(hp.fmt('user', ru.name, ru.host, int(ru.join_time.get(number, 0)), -1, number,
                           hp.pers_for(link.rev, ru.pers)))
                if op:
                    put(hp.fmt('oper', 'conversd', number, ru.name))
            if ru.away:
                put(hp.fmt('away', ru.name, ru.host, int(ru.away_time), ru.away))
            if ru.operator:
                put(hp.fmt('oper', 'conversd', -1, ru.name))
        for number in sorted(self._channels):
            ch = self._channels[number]
            if ch.topic:
                put(hp.fmt('topi', ch.topic_by or 'conversd', self.hostname, int(ch.topic_time), number,
                           ch.topic))
            if ch.flags:
                put(hp.fmt('mode', number, '+' + texts.flags_str(ch.flags)))

    def _h_user(self, link, a):
        name = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        when = a.num()
        old  = a.num(-2)
        new  = a.num(-2)
        pers = hp.clean(a.all(), hp.TEXT_LEN)
        if not name or name == 'conversd' or ':' in name or not hp.host_ok(host):
            return
        if self._is_looped(link, host):
            self._link_drop(link, 'loop detect')
            return
        if old < -1 or new < -1 or (old == -1 and new == -1) \
                or old > hp.MAX_CHANNEL or new > hp.MAX_CHANNEL:
            return
        now = self._clock()
        when = self._net_time(when) or now
        ru = self._remote_find(name, host, link.link_id)
        if ru is None:
            if new < 0:
                return                  # unknown user leaves: nothing to do here
            if len(self._remote) >= int(self.limits['remote_users_max']) or \
                    not self._share_ok(link, self._remote.values(), 'remote_users_max'):
                self.stats['dropped'] += 1
                return
            ru = RemoteUser(link.link_id, name, host, now)
            self._remote[(link.link_id, name, host)] = ru
        if old == new:
            # personal text; '@' or empty clears (spec; TNN keeps the old text)
            ru.pers = '' if pers in ('', '@') else pers
            self.pers_store.learn(name, host, pers=ru.pers, pers_max=hp.TEXT_LEN)
        elif new >= 0 and pers and pers != '@':
            ru.pers = pers
            self.pers_store.learn(name, host, pers=pers, pers_max=hp.TEXT_LEN)
        if old >= 0 and old != new:
            ru.channels.pop(old, None)
            ru.join_time.pop(old, None)
        if new >= 0 and new not in ru.channels and not self._member_ok(link, ru, name):
            if old >= 0 and old != new:
                # a switch to a channel over the limit: the user left the old one
                self._user_change(ru, old, -1, ru.pers or '@', when=when, src_link=link)
                self._drop_channel_if_empty(old)
            if not ru.channels:
                self._remote.pop((link.link_id, name, host), None)
            return
        if new >= 0 and new not in ru.channels:
            self._get_channel(new, create=True)
            ru.channels[new] = False
            ru.join_time[new] = when
        self._user_change(ru, old, new, pers if old != new else (ru.pers or '@'), when=when, src_link=link)
        if old >= 0 and old != new:
            self._drop_channel_if_empty(old)
        if not ru.channels:
            self._remote.pop((link.link_id, name, host), None)

    def _member_ok(self, link, ru, name: str) -> bool:
        """ Room for one more channel of a remote user: chan_per_remote per user, remote_members_link
        per link (Testwache 22.12.: unbounded memberships made the state dump too big) """
        if len(ru.channels) >= int(self.limits['chan_per_remote']):
            why = 'channels per user'
        elif sum(len(r.channels) for r in self._remote.values()
                 if r.link_id == link.link_id) >= int(self.limits['remote_members_link']):
            why = 'memberships of the link'
        else:
            return True
        self.stats['dropped'] += 1
        self.stats['members_cut'] = self.stats.get('members_cut', 0) + 1
        log_throttled(logger, logging.WARNING, ('converse-members', link.link_id),
                      f"Converse: host link {link.name}: channel join of {name} dropped (limit of {why})")
        return False

    def _h_cmsg(self, link, a):
        frm = hp.clean(a.sender(lambda w: re.match(r'^[+-]?\d+\Z', w) is not None), hp.FROM_LEN)
        number = a.num(-1)
        text = hp.clean(a.all(), int(self.limits['line']))
        if not frm or not text or not hp.channel_ok(number):
            self._dropped(link, 'cmsg', frm, 'no channel number')
            return
        name, _, nick = frm.partition(':')
        if nick:
            for ru in self._remote.values():
                if ru.name == name and ru.link_id == link.link_id:
                    ru.nick = nick[:hp.NAME_LEN]
        self._send_to_channel(SenderView(frm, link), number, text,
                              conversd=(frm == 'conversd'), src_link=link)

    def _h_umsg(self, link, a):
        # the recipient ends a sender with a nickname: the first word that is a known user
        frm = hp.clean(a.sender(lambda w: self.find_user(hp.cut_name(w.lower())) is not None), hp.FROM_LEN)
        to = hp.cut_name(a.lc())
        text = hp.clean(a.all(), int(self.limits['line']))
        if not frm or not to or not text:
            self._dropped(link, 'umsg', frm, 'incomplete')
            return
        target = self.find_user(to)
        if target is None:
            self._dropped(link, 'umsg', frm, 'unknown recipient')
            return                      # TNN: unknown recipient, silently dropped
        self._send_to_user(SenderView(frm, link), target, text)

    @staticmethod
    def _dropped(link, cmd: str, frm: str, why: str):
        """ A message line from a link that reaches nobody: never silent (TestBBS r37). Only the
        sender, never the text (user data). """
        log_throttled(logger, logging.WARNING, ('converse-drop', link.link_id, cmd),
                      f"Converse: {cmd.upper()} from {frm or '?'} via host link {link.name or link.link_id} "
                      f"dropped ({why})")

    def _h_invi(self, link, a):
        frm = hp.cut_name(a.lc())
        to = hp.cut_name(a.lc())
        number = a.num(-1)
        if not frm or not to or not hp.channel_ok(number):
            return
        target = self.find_user(to)
        ts = self._ts()
        if isinstance(target, RemoteUser):
            if target.link_id != link.link_id:
                self._links_invite(frm, target, number, src_link=link)
            return
        if target is None:
            self._lflood(hp.fmt('invi', frm, to, number), exclude=link)
            return
        if number in target.channels:
            self._reply_umsg(link, frm, f"{ts}User {to} is already on this channel.")
            return
        target.invitation = number
        self._emit(target, f"\a\a{ts}Message from {frm}:\r    Please join convers channel {number}.\r")
        self._reply_umsg(link, frm, f"{ts}Invitation sent to {to} @ {self.hostname}.")

    def _links_invite(self, frm: str, target, number: int, src_link=None):
        link = self._links.get(target.link_id)
        if link is not None and link is not src_link and link.state == ST_HOST:
            self._lsend(link, hp.fmt('invi', frm, target.name, number))

    def _h_away(self, link, a):
        name = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        when = a.num()
        text = hp.clean(a.all(), hp.TEXT_LEN)
        if when <= 32767:
            return                      # old style (spec), ignored like TNN
        if self._net_time(when) is None:
            self.stats['dropped'] += 1
            return
        ru = self._remote_find(name, host, link_id=link.link_id)
        if ru is None or ru.away == text:
            return                      # TNN would crash on an unknown user (cmds:3323)
        ru.away = text
        ru.away_time = when
        self._away_notice(ru, text)
        self._lflood(hp.fmt('away', name, host, when, text), exclude=link)

    def _away_notice(self, user, text: str):
        ts = self._ts()
        if text:
            note = f"{ts}{user.display_name()}@{user.host} has gone away:\r    {text}\r"
        else:
            note = f"{ts}{user.display_name()}@{user.host} is back again.\r"
        for p in self._users.values():
            if p is not user and (p.verbose or set(p.channels) & set(user.channels)):
                self._emit(p, note)

    def _h_oper(self, link, a):
        frm = hp.cut_name(a.lc())
        number = a.num(-2)
        to = hp.cut_name(a.lc())
        if not to:
            return
        if number == -1:
            # global operator: shown for remote users only, never a local right
            for ru in self._remote.values():
                if ru.name == to:
                    ru.operator = True
            self._lflood(hp.fmt('oper', frm, -1, to), exclude=link)
            return
        if not hp.channel_ok(number):
            return
        self._set_chanop(to, number, True)
        self._lflood(hp.fmt('oper', link.host, number, to), exclude=link)

    def _set_chanop(self, name: str, number: int, on: bool):
        """ Channel operator flag of a user (local or remote), channel level only """
        changed = False
        for ru in self._remote.values():
            if ru.name == name and number in ru.channels and ru.channels[number] != on:
                ru.channels[number] = on
                changed = True
        user = self.find_login(name)
        if user is not None and number in user.channels and user.channels[number] != on:
            user.channels[number] = on
            changed = True
        if changed and user is not None:
            self._channel_notice(number, f"{self._ts()}{user.display_name()}@{user.host} is "
                                         f"{'now' if on else 'no longer'} a channel operator.\r")
        return changed

    def _h_mode(self, link, a):
        number = a.num(-1)
        words = a.all().split()
        ch = self._channels.get(number)
        if ch is None or not words:
            return                      # TNN: unknown channel, nothing stored or forwarded
        old = set(ch.flags)
        sign = '+'
        names = words[1:1 + MODE_NAMES_MAX]       # SOLL-1: ~1000 names gave ~1000 OPER lines per link
        for c in words[0].lower():
            if c in '+-':
                sign = c
            elif c == 'o':
                for name in names:
                    name = hp.cut_name(name.lower())
                    if self._set_chanop(name, number, sign == '+') and sign == '+':
                        # OPER only grants; a '-o' is not carried by the MODE line either (TNN)
                        self._lflood(hp.fmt('oper', link.host, number, name), exclude=link)
            elif c in 'sptiml':
                if sign == '+':
                    ch.flags.add(c)
                else:
                    ch.flags.discard(c)
        if number == 0:
            ch.flags.clear()
        if ch.flags != old:
            self._channel_notice(number, f"{self._ts()}{link.host} set mode of channel {number} to "
                                         f"{texts.flags_str(ch.flags) or '-'}.\r")
            self._lflood(self._mode_line(number, ch.flags), exclude=link)

    @staticmethod
    def _mode_line(number: int, flags: set) -> str:
        """ TNN send_mode(): '-sptiml+<set flags upper case>' """
        return hp.fmt('mode', number, '-sptiml+' + texts.flags_str(flags).upper())

    def _h_topi(self, link, a):
        frm = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        when = a.num()
        number = a.num(-1)
        text = hp.clean(a.all(), hp.TOPIC_LEN)
        if self._net_time(when) is None:
            self.stats['dropped'] += 1
            return
        ch = self._channels.get(number)
        if ch is None or ch.topic_time > when:
            return                      # TNN CONVTOPIC_FIX: unknown channel or older topic
        if text == '@':
            text = ''
        ch.set_topic(text, frm, when)
        ts = self._ts()
        if text:
            note = f"{ts}{frm}@{host} set the topic of {self._chan_label(number)}:\r    {text}\r"
        else:
            note = f"{ts}{frm}@{host} removed the topic of {self._chan_label(number)}.\r"
        self._channel_notice(number, note)
        self._lflood(hp.fmt('topi', frm, host, when, number, text), exclude=link)

    def _h_udat(self, link, a):
        name = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        text = hp.clean(a.all(), hp.TEXT_LEN)
        if text == '@':
            text = ''
        ru = self._remote_find(name, host, link.link_id)
        if ru is None or ru.pers == text:
            return
        ru.pers = text
        self.pers_store.learn(name, host, pers=text, pers_max=hp.TEXT_LEN)
        for number in list(ru.channels):
            self._user_change(ru, number, number, text or '@', when=self._clock(), src_link=link)

    def _h_uadd(self, link, a):
        name = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        nick = hp.clean(a.cs(), 9)
        a.num()
        text = hp.clean(a.all(), hp.TEXT_LEN)
        ru = self._remote_find(name, host, link.link_id)
        if ru is None:
            return
        if nick and nick.lower() != name:
            ru.nick = nick
        if text and text != '~~':
            ru.pers = text
        self.pers_store.learn(name, host, nick=ru.nick or None, pers=(text if text and text != '~~' else None),
                              pers_max=hp.TEXT_LEN)
        # TNN: not passed on

    def _h_dest(self, link, a):
        # real TNN traffic sends 'DEST  28 rev' with an empty name; TNN's getarg skips the blank and takes
        # the RTT as the name. Here: an empty name drops the line, and a name must be a host name
        # (host_ok, as for LINK) - else phantom destinations (TESTWACHE>CONVERSE-2)
        if a.blank_first():
            self._dest_dropped(link, 'empty name')
            return
        name = hp.cut_name(a.cs().lower())
        if not name:
            return
        if not hp.host_ok(name):
            self._dest_dropped(link, 'no host name')
            return
        rtt = a.num()
        rev = hp.clean(a.lc(), 8)
        if self._is_looped(link, name):
            self._link_drop(link, 'loop detect')
            return
        if rtt >= 0:
            self._dest_update(link, name, rtt, rev)

    def _dest_dropped(self, link, why: str):
        """ DEST without a valid name: no entry (phantom destinations), counted, INFO throttled per link
        (normal traffic of pp-3.x/TNN, which sends 'DEST  28 rev'); the name itself is not logged """
        self.stats['dropped'] += 1
        log_throttled(logger, logging.INFO, ('converse-dest-name', link.link_id),
                      f"Converse: DEST via host link {link.name or link.link_id} dropped ({why})")

    def _h_ping(self, link, a):
        self._lsend(link, hp.fmt('pong', link.txtime))

    def _h_pong(self, link, a):
        link.rxtime = a.num()
        link.txtime = max(int(self._clock() - link.test_wait), 1)
        if link.rxtime == 0:
            link.rxtime = link.txtime
        if abs(link.rxtime) > 20001 or abs(link.txtime) > 20001:
            link.rxtime = link.txtime = 0
        link.test_next = link.test_wait + max(min(60 * link.txtime, 7200), 120)
        link.pong_time = self._clock()

    def _h_rout(self, link, a):
        dest = hp.cut_name(a.lc())
        to = hp.cut_name(a.lc())
        ttl = a.num()
        d = self._dests.get(dest)
        if d is None or not d.rtt:
            return
        nxt = self._links.get(d.link_id)
        if nxt is None:
            return
        self._notice_to(to, f"*** route: {self.hostname} ({nxt.rtt()}) {nxt.name} -> {dest}", link)
        if ttl > 0 and nxt is not link and nxt.host != dest:
            self._lsend(nxt, hp.fmt('rout', dest, to, ttl - 1))

    def _h_link(self, link, a):
        to = hp.cut_name(a.lc())
        host = hp.cut_name(a.lc())
        if not to or not host:
            return
        if host != self.hostname:
            if hp.host_ok(host):
                self._lflood(hp.fmt('link', to, host), exclude=link)
            return
        self._notice_to(to, f"*** Links at {self.hostname}", link)
        for row in self._links_rows(sysop=False):
            self._notice_to(to, row, link)
        self._notice_to(to, "***", link)

    def _notice_to(self, name: str, text: str, src_link=None):
        """ conversd notice to a user anywhere (TNN send_msg_to_user from 'conversd') """
        target = self.find_user(name)
        if target is None:
            return
        if isinstance(target, RemoteUser):
            self._links_umsg('conversd', target, text)
        else:
            self._emit(target, text + '\r')

    def _links_rows(self, sysop: bool) -> list:
        """ The link table (TNN disp_links): configured partners with state, retry and tries,
        then links without a partner entry. A sysop also sees call, port and digis. """
        now = self._clock()
        rows = ["Host      State        Quality Revision  Since NextTry Tries Queue    RX    TX"]
        try:
            partners = list(self.partner_rows()) if callable(self.partner_rows) else []
        except Exception as ex:
            logger.warning(f"Converse: partner table not available: {ex}")
            partners = []
        by_peer = {(l.peer or l.host): l for l in self._links.values()}
        shown = set()
        for p in partners:
            name = str(p.get('name', '?'))
            link = by_peer.get(name)
            if link is not None:
                shown.add(link.link_id)
                rows.append(self._link_row(link, now, p))
            else:
                if p.get('state') == 'off':
                    state = 'Switched off'
                elif p.get('state') == 'connecting':
                    state = 'Connecting  '
                else:
                    state = 'Disc./locked' if p.get('locked') else 'Disconnected'
                row = f"{name:<9.9} {state}   ---            {texts.ts(p.get('since') or now, now)}"
                if p.get('next_try') is not None:
                    row += f" {texts.ts(now + p['next_try'], now)} {int(p.get('tries', 0)):5d}"
                rows.append(row)
            if sysop:
                rows.append(self._partner_way(p))
            if p.get('loops'):
                rows.append(f" {int(p['loops'])} loops detected.")
        for l in sorted(self._links.values(), key=lambda x: x.name):
            if l.link_id not in shown:
                rows.append(self._link_row(l, now, None))
        return rows

    @staticmethod
    def _partner_way(p: dict) -> str:
        """ TNN operator line: (CALL on port N via DIGI ...) """
        call = str(p.get('call', ''))
        mode = p.get('mode')
        if mode == 'accept':
            return f"({call}, accept only)"
        if mode == 'l4':
            return f"({call} via NET/ROM)"
        via = p.get('via') or []
        return f"({call} on port {p.get('port_id')}" + (f" via {' '.join(via)}" if via else '') + ')'

    def _link_row(self, l, now: float, partner) -> str:
        name = l.name or (partner or {}).get('name', '?')
        if l.state != ST_HOST:
            row = f"{name:<9.9} Connecting     ---            {texts.ts(l.statetime, now)}"
            if partner and partner.get('tries'):
                row += f"       {int(partner['tries']):5d}"
            return row
        quality = f"{texts.duration_short(l.txtime)}/{texts.duration_short(l.rxtime)}" \
            if l.rxtime else '  ---  '
        return (f"{name:<9.9} Connected    {quality:>7} {l.rev:<8.8} {texts.ts(l.statetime, now)}"
                f"               {0:5d} {l.bytes_rx // 1024:4d}K {l.bytes_tx // 1024:4d}K")
