"""
PoPT security: traffic monitor of the IP services.

count() is called by port and server threads for every datagram / TCP chunk. It takes one
short lock (dict update, no I/O). The security worker rolls the counters once a second:

    * per IP and service the packets of the last seconds (flood detection, rule 'flood': a service with
      its own limit is measured on its own - review R18 S1)
    * per service/port the bytes and packets of the current minute; the last 60 minutes are kept
      for the GUI chart (like core/routing/traffic.py)
    * per IP the totals since start (top talkers), limited to MAX_IPS (least recently seen dropped)

Keys: service = 'axip', 'tnc_emu', ...; port_id = PoPT port number (-1 if none). Inside the monitor the key is
the tuple (service, port_id); snapshot() gives it as the string 'service|port_id' (key_str), because a snapshot
goes through core/ui_port/plain.plain(), which takes str and int keys only (live finding R65: a tuple key emptied
the traffic tab). split_key() reads both forms.
"""
import threading
import time
from collections import OrderedDict, deque

MINUTES = 60            # minute buckets kept
MAX_IPS = 4000          # guard: IPs with totals
MAX_SECOND_IPS = 4000   # guard: IPs counted within one second
FLOOD_SECONDS = 60      # longest window kept for the packet rate
KEY_SEP = '|'


def key_str(service, port_id) -> str:
    """ the snapshot key of a service/port: 'axip|3', 'web_bbs|-1' (service names have no '|') """
    return f'{service}{KEY_SEP}{int(port_id)}'


def split_key(key) -> tuple:
    """ (service, port_id) of a snapshot key: 'service|port' or, from older callers, a tuple/list """
    if isinstance(key, (tuple, list)):
        parts = (tuple(key) + ('', -1))[:2]
        service, port = parts
    else:
        service, _sep, port = str(key).rpartition(KEY_SEP)
        if not _sep:
            service, port = str(key), -1
    try:
        port = int(port)
    except (TypeError, ValueError):
        port = -1
    return str(service), port


class _Totals:
    __slots__ = ('rx_b', 'tx_b', 'rx_p', 'tx_p', 'first', 'last', 'services')

    def __init__(self, now):
        self.rx_b = self.tx_b = self.rx_p = self.tx_p = 0
        self.first = self.last = now
        self.services = set()

    def as_dict(self, ip):
        return {'ip': ip, 'rx_bytes': self.rx_b, 'tx_bytes': self.tx_b, 'rx_pkts': self.rx_p,
                'tx_pkts': self.tx_p, 'first': self.first, 'last': self.last,
                'services': sorted(self.services)}


class TrafficMonitor:
    def __init__(self, clock=time.time):
        self._clock = clock
        self._lock = threading.Lock()
        self._second = {}                       # (ip, service) -> rx packets in the running second
        self._minute = {}                       # (service, port_id) -> [rx_b, tx_b, rx_p, tx_p]
        self._minute_start = self._minute_floor(clock())
        self._minutes = deque(maxlen=MINUTES)   # [(minute_ts, {(service, port_id): [..]}), ...]
        self._ips = OrderedDict()               # ip -> _Totals (LRU order)
        self._services = {}                     # (service, port_id) -> [rx_b, tx_b, rx_p, tx_p] since start
        self._rates = {}                        # (ip, service) -> deque of per-second rx packets (worker only)
        self.dropped_ips = 0                    # totals dropped by MAX_IPS

    @staticmethod
    def _minute_floor(ts):
        return ts - ts % 60

    # ------------------------------------------------------------------ hot path (port threads)
    def count(self, service: str, ip: str, rx: int = 0, tx: int = 0, port_id: int = -1, packets: int = 1):
        now = self._clock()
        key = (service, port_id)
        with self._lock:
            minute = self._minute.get(key)
            if minute is None:
                minute = self._minute[key] = [0, 0, 0, 0]
            total = self._services.get(key)
            if total is None:
                total = self._services[key] = [0, 0, 0, 0]
            if rx:
                minute[0] += rx
                minute[2] += packets
                total[0] += rx
                total[2] += packets
                if ip:
                    skey = (ip, service)
                    if skey in self._second:
                        self._second[skey] += packets
                    elif len(self._second) < MAX_SECOND_IPS:
                        self._second[skey] = packets
            if tx:
                minute[1] += tx
                minute[3] += packets
                total[1] += tx
                total[3] += packets
            if not ip:
                return
            ent = self._ips.get(ip)
            if ent is None:
                ent = self._ips[ip] = _Totals(now)
                if len(self._ips) > MAX_IPS:
                    self._ips.popitem(last=False)
                    self.dropped_ips += 1
            else:
                self._ips.move_to_end(ip)
            ent.last = now
            ent.services.add(service)
            if rx:
                ent.rx_b += rx
                ent.rx_p += packets
            if tx:
                ent.tx_b += tx
                ent.tx_p += packets

    # ------------------------------------------------------------------ worker (once a second)
    def tick(self):
        """ Roll the second (packet rates) and, at a new minute, the minute bucket. """
        now = self._clock()
        with self._lock:
            second, self._second = self._second, {}
            minute_due = now - self._minute_start >= 60
            if minute_due:
                minute, self._minute = self._minute, {}
                start, self._minute_start = self._minute_start, self._minute_floor(now)
        for key in list(self._rates):
            if key not in second:
                rates = self._rates[key]
                rates.append(0)
                if not any(rates):
                    del self._rates[key]
        for key, packets in second.items():
            rates = self._rates.get(key)
            if rates is None:
                if len(self._rates) >= MAX_SECOND_IPS:
                    continue
                rates = self._rates[key] = deque(maxlen=FLOOD_SECONDS)
            rates.append(packets)
        if minute_due:
            self._minutes.append((start, minute))

    def rate(self, ip: str, seconds: int) -> float:
        """ Average rx packets/s of ip (all services) over the last `seconds` seconds (worker thread). """
        if seconds <= 0:
            return 0.0
        return sum(sum(list(rates)[-seconds:]) for (key_ip, _svc), rates in list(self._rates.items())
                   if key_ip == ip) / float(seconds)

    def flood_candidates(self, pps: float, seconds: int, services=None, exclude=()) -> list:
        """ [(ip, rate, service)] whose average rate over `seconds` is above pps (worker thread).
            services: only these services, each measured on its own; else the sum per IP over all services
            not in `exclude` (service = the busiest of them). """
        seconds = max(1, min(int(seconds), FLOOD_SECONDS))
        sums = {}           # ip or (ip, service) -> [packets, busiest service, its packets]
        for (ip, service), rates in list(self._rates.items()):
            if services is not None:
                if service not in services:
                    continue
                key = (ip, service)
            elif service in exclude:
                continue
            else:
                key = ip
            # a young entry is judged against the whole window, too (no false alarm at start)
            num = sum(list(rates)[-seconds:])
            ent = sums.get(key)
            if ent is None:
                sums[key] = [num, service, num]
            else:
                ent[0] += num
                if num > ent[2]:
                    ent[1], ent[2] = service, num
        ret = []
        for key, (num, service, _top) in sums.items():
            rate = num / float(seconds)
            if rate > pps:
                ret.append((key[0] if isinstance(key, tuple) else key, rate, service))
        return ret

    # ------------------------------------------------------------------ snapshot
    def snapshot(self, top: int = 50) -> dict:
        with self._lock:
            current = {key_str(*key): list(val) for key, val in self._minute.items()}
            minutes = [(ts, {key_str(*key): list(val) for key, val in data.items()}) for ts, data in self._minutes]
            services = {key_str(*key): list(val) for key, val in self._services.items()}
            ips = sorted(self._ips.items(), key=lambda item: item[1].rx_b + item[1].tx_b, reverse=True)[:top]
            top_ips = [ent.as_dict(ip) for ip, ent in ips]
            ip_count = len(self._ips)
        rates = {}
        for (ip, _svc), last in [(key, val[-1]) for key, val in list(self._rates.items()) if val]:
            rates[ip] = rates.get(ip, 0) + last
        for ent in top_ips:
            ent['pps'] = rates.get(ent['ip'], 0)
        return {
            'current_minute': {'start': self._minute_start, 'data': current},
            'minutes': minutes,
            'services': services,
            'top_ips': top_ips,
            'ip_count': ip_count,
            'busy_ips': sorted(rates.items(), key=lambda item: item[1], reverse=True)[:top],
        }

    def ip_totals(self, ip: str):
        with self._lock:
            ent = self._ips.get(ip)
            return ent.as_dict(ip) if ent else None
