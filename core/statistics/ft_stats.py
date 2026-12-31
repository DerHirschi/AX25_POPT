"""
    PoPT - file transfer counters for the statistics window (provider 'filetransfer').

    The file transfer (ax25/ax25_ft/ax25FileTransfer.FileTransport.ft_end, DEV-FileTransfer) reports every
    finished transfer once:
        from core.statistics.ft_stats import FT_STATS
        FT_STATS.count_end(ft, result)          # result as for the FT protocol log: 'DONE', 'ABORT (reason)', 'ERROR'
    Read only from ft: param_protocol, dir ('RX'/'TX'), rx_count (RX: bytes written, also of an aborted file)
    and raw_data_len (TX: counted only for a finished transfer - an abort flushes the buffers, so the part
    really sent is not known any more at the end). Never raises.

    Kept in memory: totals since start per (protocol, direction) and hourly counters (48 h,
    core/statistics/hourly.HourlyCounters) under the names
        n:<proto>  done:<proto>  abort:<proto>  error:<proto>  bytes_rx:<proto>  bytes_tx:<proto>
    and refusal / abort reasons since start. No file names, no calls: nothing confidential.
"""
import threading

from core.statistics.hourly import HourlyCounters

RESULTS = ('done', 'abort', 'error')
MAX_REASONS = 50                # distinct reasons kept (the rest counted as OVERFLOW_REASON)
OVERFLOW_REASON = '…'


def _result(result: str) -> tuple:
    """ 'ABORT (no space)' -> ('abort', 'no space') """
    text = str(result or '').strip()
    head, _sep, rest = text.partition(' ')
    kind = head.lower()
    if kind not in RESULTS:
        kind = 'error' if kind else 'done'
    reason = rest.strip().strip('()').strip()
    return kind, reason[:60]


class FtCounters:
    def __init__(self, clock=None):
        self.hourly = HourlyCounters() if clock is None else HourlyCounters(clock=clock)
        self._lock = threading.Lock()
        self._totals = {}           # (protocol, direction) -> {n, done, abort, error, bytes}
        self._reasons = {}          # reason -> count

    def count_end(self, ft, result) -> None:
        try:
            proto = str(getattr(ft, 'param_protocol', '') or '?')
            direction = 'RX' if str(getattr(ft, 'dir', '')).upper() == 'RX' else 'TX'
            kind, reason = _result(result)
            if direction == 'RX':
                nbytes = int(getattr(ft, 'rx_count', 0) or 0)
            else:
                nbytes = int(getattr(ft, 'raw_data_len', 0) or 0) if kind == 'done' else 0
            self.add(proto, direction, kind, nbytes, reason)
        except Exception:
            pass                    # never disturb the transfer

    def add(self, proto: str, direction: str, kind: str, nbytes: int = 0, reason: str = ''):
        with self._lock:
            tot = self._totals.setdefault((proto, direction), dict(n=0, done=0, abort=0, error=0, bytes=0))
            tot['n'] += 1
            tot[kind] = tot.get(kind, 0) + 1
            tot['bytes'] += nbytes
            if reason and kind != 'done':
                if reason not in self._reasons and len(self._reasons) >= MAX_REASONS:
                    reason = OVERFLOW_REASON
                self._reasons[reason] = self._reasons.get(reason, 0) + 1
        self.hourly.add(f'n:{proto}')
        self.hourly.add(f'{kind}:{proto}')
        if nbytes:
            self.hourly.add(f'bytes_{direction.lower()}:{proto}', nbytes)

    def totals(self) -> dict:
        """ {(protocol, direction): {n, done, abort, error, bytes}} since start (copy) """
        with self._lock:
            return {k: dict(v) for k, v in self._totals.items()}

    def reasons(self) -> dict:
        with self._lock:
            return dict(self._reasons)

    def protocols(self) -> list:
        """ protocols seen since start or within the hourly ring, sorted """
        names = {p for p, _d in self.totals()}
        for _h, counts in self.hourly.hours():
            names.update(k.split(':', 1)[1] for k in counts if ':' in k)
        return sorted(names)

    def clear(self):
        with self._lock:
            self._totals.clear()
            self._reasons.clear()
        self.hourly.clear()


FT_STATS = FtCounters()         # the one instance of the process (file transfer writes, hub thread reads)
