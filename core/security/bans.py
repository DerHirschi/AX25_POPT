"""
PoPT security: ban table, protection list, whitelists.

Reading (is_banned / NetSet.contains) happens in port and server threads for every packet and
must never block: the table publishes immutable views (dict of single addresses + tuple of
networks) that are replaced as a whole under the mutation lock (copy on write). A reader gets
either the old or the new view, both consistent. Expired bans are treated as not banned at
once, even before the worker removes them.

Increasing ban time (fail2ban bantime.increment, user decision 4):
    duration = base * factor ** (n - 1), capped at max
    n = number of bans of this IP whose predecessor ended less than `forget` seconds ago, + 1
    permanent_after > 0: the n-th ban (n >= permanent_after) is permanent
"""
import ipaddress
import threading
import time

from cfg.log_helpers import mask_host
from cfg.logger_config import logger

PERMANENT = 0.0         # 'until' of a permanent ban

MAX_BANS = 50000        # guard: entries in the table
MAX_HISTORY = 50000     # guard: remembered repeat counters
MAX_EVIDENCE = 10       # events kept as proof of a ban
NET_CACHE = 20000       # guard: cached results of the network lookup
_NO_MATCH = -1.0


def norm_ip(ip):
    """ Canonical text of an address ('::ffff:1.2.3.4' -> '1.2.3.4'); '' if invalid. """
    try:
        addr = ipaddress.ip_address(str(ip).strip())
    except (ValueError, TypeError):
        return ''
    mapped = getattr(addr, 'ipv4_mapped', None)
    return str(mapped or addr)


def hot_ip(ip):
    """ Cheap normalisation for the hot path (review S8): IPv4 text is used as is, only text with ':' is
        parsed - a dual-stack socket reports '::ffff:198.51.100.7', which must hit the ban of 198.51.100.7.
        Also canonicalises IPv6 ('2001:DB8::0:1' -> '2001:db8::1'). Invalid text is returned unchanged. """
    if isinstance(ip, str) and ':' in ip:
        return norm_ip(ip) or ip
    return ip


def norm_target(target):
    """ '203.0.113.5' -> ('203.0.113.5', None); '203.0.113.0/24' -> ('203.0.113.0/24', network).
    A /32 (/128) network is a single address. ('', None) if invalid. """
    text = str(target).strip()
    if '/' not in text:
        ip = norm_ip(text)
        return ip, None
    try:
        net = ipaddress.ip_network(text, strict=False)
    except (ValueError, TypeError):
        return '', None
    if net.num_addresses == 1:
        return str(net.network_address), None
    return str(net), net


class NetSet:
    """ Immutable-view set of addresses and networks (protection list, whitelist). """

    def __init__(self, entries=()):
        self._lock = threading.Lock()
        self._exact = {}            # ip -> note
        self._nets = ()             # ((network, text, note), ...)
        self.replace(entries)

    def replace(self, entries):
        """ entries: iterable of 'net' strings or {'net', 'note'} dicts. """
        exact, nets = {}, []
        for ent in entries or ():
            if isinstance(ent, dict):
                text, note = ent.get('net', ''), ent.get('note', '')
            elif isinstance(ent, (tuple, list)):
                text, note = ent[0], (ent[1] if len(ent) > 1 else '')
            else:
                text, note = ent, ''
            key, net = norm_target(text)
            if not key:
                continue
            if net is None:
                exact[key] = str(note)
            else:
                nets.append((net, key, str(note)))
        with self._lock:
            self._exact = exact
            self._nets = tuple(nets)

    def contains(self, ip) -> bool:
        ip = hot_ip(ip)
        exact, nets = self._exact, self._nets
        if ip in exact:
            return True
        if not nets:
            return False
        try:
            addr = ipaddress.ip_address(ip)
        except (ValueError, TypeError):
            return False
        return any(addr in net for net, _key, _note in nets)

    def note_of(self, ip) -> str:
        ip = hot_ip(ip)
        exact, nets = self._exact, self._nets
        if ip in exact:
            return exact[ip]
        try:
            addr = ipaddress.ip_address(ip)
        except (ValueError, TypeError):
            return ''
        for net, key, note in nets:
            if addr in net:
                return note or key
        return ''

    def overlaps(self, network) -> list:
        """ Entries (texts) inside or around network (ipaddress network), e.g. protected addresses
            that a network ban would hit. """
        exact, nets = self._exact, self._nets
        hits = []
        for ip in exact:
            try:
                if ipaddress.ip_address(ip) in network:
                    hits.append(ip)
            except ValueError:
                continue
        for net, key, _note in nets:
            if net.version == network.version and net.overlaps(network):
                hits.append(key)
        return hits

    def entries(self) -> list:
        exact, nets = self._exact, self._nets
        return ([{'net': ip, 'note': note} for ip, note in exact.items()] +
                [{'net': key, 'note': note} for _net, key, note in nets])

    def __len__(self):
        return len(self._exact) + len(self._nets)


class BanTable:
    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.RLock()
        self._bans = {}             # key -> ban dict (mutable, only under lock)
        self._history = {}          # key -> {'count': n, 'last_end': ts}
        self._view_exact = {}       # published: ip -> until
        self._view_nets = ()        # published: ((network, until), ...)
        self._net_cache = {}        # ip -> until of the matching network ban / _NO_MATCH (reset on publish)
        self.generation = 0         # +1 on every change (GUI change detection)
        self.dirty = False          # persist needed
        # increment parameters (seconds)
        self.base = 600.0
        self.factor = 2.0
        self.max = 7 * 86400.0
        self.forget = 30 * 86400.0
        self.permanent_after = 0

    # ------------------------------------------------------------------ parameters
    def set_params(self, cfg: dict):
        with self._lock:
            self.base = float(cfg.get('ban_base_min', 10)) * 60
            self.factor = float(cfg.get('ban_factor', 2.0))
            self.max = float(cfg.get('ban_max_min', 10080)) * 60
            self.forget = float(cfg.get('ban_forget_days', 30)) * 86400
            self.permanent_after = int(cfg.get('ban_permanent_after', 0))

    # ------------------------------------------------------------------ reading (any thread, no lock)
    def is_banned(self, ip) -> bool:
        ip = hot_ip(ip)
        exact, nets = self._view_exact, self._view_nets
        until = exact.get(ip)
        if until is not None and (until == PERMANENT or until > self._clock()):
            return True
        if not nets:
            return False
        cache = self._net_cache
        until = cache.get(ip)
        if until is None:
            until = _NO_MATCH
            try:
                addr = ipaddress.ip_address(ip)
            except (ValueError, TypeError):
                addr = None
            if addr is not None:
                for net, net_until in nets:
                    if addr in net and (net_until == PERMANENT or net_until > until):
                        until = net_until
                        if until == PERMANENT:
                            break
            if len(cache) < NET_CACHE:
                cache[ip] = until
        return until == PERMANENT or until > self._clock()

    def get(self, key):
        with self._lock:
            ban = self._bans.get(norm_target(key)[0])
            return dict(ban) if ban else None

    def list(self) -> list:
        with self._lock:
            return [dict(ban) for ban in self._bans.values()]

    def repeat_count(self, key) -> int:
        """ Bans of this key still remembered (for the next duration). """
        with self._lock:
            hist = self._history.get(norm_target(key)[0])
            if not hist:
                return 0
            if self.forget and self._clock() - hist['last_end'] > self.forget:
                return 0
            return int(hist['count'])

    def __len__(self):
        return len(self._bans)

    # ------------------------------------------------------------------ increment
    def duration_for(self, key, current: bool = False) -> float:
        """ Seconds of the next ban of key (PERMANENT = 0). current=True: duration of the ban that is
        active now (extension, no new step). """
        n = max(self.repeat_count(key) + (0 if current else 1), 1)
        if self.permanent_after and n >= self.permanent_after:
            return PERMANENT
        try:
            duration = self.base * (self.factor ** (n - 1))
        except OverflowError:
            duration = self.max
        return min(duration, self.max)

    # ------------------------------------------------------------------ changes
    def ban(self, target, duration=None, reason='', rule='', source='auto', note='', service='',
            evidence=None):
        """ Ban (or extend) target. duration None = increasing ban time, 0 = permanent, else seconds.
        Returns the ban dict or None (invalid target / table full). """
        key, net = norm_target(target)
        if not key:
            return None
        now = self._clock()
        with self._lock:
            old = self._bans.get(key)
            if old is None and len(self._bans) >= MAX_BANS:
                return None
            if duration is None:
                duration = self.duration_for(key, current=old is not None)
            until = PERMANENT if not duration else now + float(duration)
            hist = self._history.get(key)
            if hist and self.forget and now - hist['last_end'] > self.forget:
                hist = None
            count = (hist['count'] if hist else 0) + (0 if old else 1)
            ban = {
                'key': key,
                'is_net': net is not None,
                'start': old['start'] if old else now,
                'until': until,
                'count': max(count, 1),
                'reason': str(reason)[:300],
                'rule': str(rule),
                'source': str(source),
                'service': str(service),
                'note': str(note)[:300] or (old or {}).get('note', ''),
                'evidence': list(evidence or [])[-MAX_EVIDENCE:],
            }
            if old and old['until'] != PERMANENT and until != PERMANENT and old['until'] > until:
                ban['until'] = old['until']         # never shorten an existing ban
            if old and old['until'] == PERMANENT:
                ban['until'] = PERMANENT
            self._bans[key] = ban
            self._history[key] = {'count': ban['count'], 'last_end': ban['until'] or now}
            self._trim_history()
            self._publish()
            return dict(ban)

    def unban(self, target) -> bool:
        key = norm_target(target)[0]
        with self._lock:
            ban = self._bans.pop(key, None)
            if ban is None:
                return False
            hist = self._history.get(key)
            if hist:
                hist['last_end'] = self._clock()
            self._publish()
            return True

    def reset_history(self, target) -> bool:
        key = norm_target(target)[0]
        with self._lock:
            return self._history.pop(key, None) is not None

    def set_note(self, target, note: str) -> bool:
        key = norm_target(target)[0]
        with self._lock:
            ban = self._bans.get(key)
            if not ban:
                return False
            ban['note'] = str(note)[:300]
            self._publish()
            return True

    def expire(self) -> list:
        """ Remove expired bans; returns the removed ban dicts. """
        now = self._clock()
        with self._lock:
            gone = [key for key, ban in self._bans.items()
                    if ban['until'] != PERMANENT and ban['until'] <= now]
            removed = [self._bans.pop(key) for key in gone]
            if removed:
                self._publish()
            return removed

    def _trim_history(self):
        if len(self._history) <= MAX_HISTORY:
            return
        for key in sorted(self._history, key=lambda k: self._history[k]['last_end'])[:len(self._history) - MAX_HISTORY]:
            if key not in self._bans:
                del self._history[key]

    def _publish(self):
        exact, nets = {}, []
        for key, ban in self._bans.items():
            if ban['is_net']:
                nets.append((ipaddress.ip_network(key), ban['until']))
            else:
                exact[key] = ban['until']
        self._view_exact = exact
        self._view_nets = tuple(nets)
        self._net_cache = {}
        self.generation += 1
        self.dirty = True

    # ------------------------------------------------------------------ persistence
    def to_dict(self) -> dict:
        with self._lock:
            return {'bans': [dict(ban) for ban in self._bans.values()],
                    'history': {key: dict(hist) for key, hist in self._history.items()}}

    def load_dict(self, data: dict):
        """ Load persisted bans (expired ones are kept only in the repeat history). A broken entry is
            skipped and logged, never stops the start of PoPT (review S10); an entry without 'until' is
            skipped too (it would otherwise become permanent). """
        now = self._clock()
        data = data if isinstance(data, dict) else {}
        history = data.get('history', {})
        bans = data.get('bans', [])
        with self._lock:
            self._bans, self._history = {}, {}
            for key, hist in (history.items() if isinstance(history, dict) else ()):
                try:
                    key = norm_target(key)[0]
                    if key and isinstance(hist, dict):
                        self._history[key] = {'count': int(hist.get('count', 1)),
                                              'last_end': float(hist.get('last_end', 0))}
                except (TypeError, ValueError, AttributeError) as ex:
                    logger.error(f'Security: bans.json: history entry {mask_host(key)} skipped: {type(ex).__name__}')
            for ban in (bans if isinstance(bans, list) else ()):
                try:
                    if not isinstance(ban, dict) or 'until' not in ban:
                        raise ValueError('no until')
                    key, net = norm_target(ban.get('key', ''))
                    if not key:
                        continue
                    until = float(ban['until'])
                    if until != PERMANENT and until <= now:
                        continue
                    ent = dict(ban)
                    ent['key'], ent['is_net'], ent['until'] = key, net is not None, until
                    ent['count'] = int(ent.get('count', 1))
                    ent['start'] = float(ent.get('start', now))
                    if not isinstance(ent.get('evidence'), list):
                        ent['evidence'] = []
                    self._bans[key] = ent
                except (TypeError, ValueError, AttributeError) as ex:
                    # R47: the address masked like in the audit (LOG_LEITFADEN rule 7 exempts only security
                    # events; a load error is none), no repr of the entry or its error text (both may carry it)
                    what = mask_host(ban.get('key', '')) if isinstance(ban, dict) else type(ban).__name__
                    logger.error(f'Security: bans.json: entry {what or "-"} skipped: {type(ex).__name__}')
            self._publish()
            self.dirty = False
