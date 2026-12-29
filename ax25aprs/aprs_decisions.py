"""
    PoPT - why the own node did or did not gate / digipeat a packet (PRIO 23 G4, SKIZZE_APRS_GUI §3.4, F5).

    Display only: IGate and digi note a short code at each point where they decide; the decisions
    themselves are not changed by this (F5: the transmit behaviour stays as it is).
    Written from the port RX / APRS-IS threads, read by the monitor in the Tk thread: guarded by a lock,
    bounded, and note() never raises into the RX path.
"""
import threading
import time
from collections import OrderedDict

DECISION_MAX_PACKETS = 3000     # distinct RAW strings kept
DECISION_PER_PACKET  = 4        # decisions kept per RAW (dupes of the same packet add one each)

# code -> True: the packet was sent (gated / digipeated); every other code: not sent
SENT_CODES = ('digi_ok', 'ig_is_ok', 'ig_rf_ok')

DIGI_CODES = ('digi_ok', 'digi_off', 'digi_port', 'digi_own_call', 'digi_no_path', 'digi_dupe', 'digi_loop',
              'digi_no_alias', 'digi_wide1_not_direct', 'digi_fillin_wide', 'digi_hops_used',
              'digi_trace_nossid', 'digi_hops_cap')
IGATE_CODES = ('ig_is_ok', 'ig_is_off', 'ig_port', 'ig_internet', 'ig_nogate', 'ig_thirdparty_empty',
               'ig_rate', 'ig_dupe', 'ig_query', 'ig_bad_call',
               'ig_rf_ok', 'ig_rf_off', 'ig_rf_locked', 'ig_rf_dupe', 'ig_rf_rule')


class DecisionLog:
    def __init__(self, max_packets=DECISION_MAX_PACKETS, per_packet=DECISION_PER_PACKET):
        self._lock = threading.Lock()
        self._data = OrderedDict()          # raw -> [(epoch, code, detail), ...]
        self._max_packets = max(1, int(max_packets))
        self._per_packet = max(1, int(per_packet))
        self.listener = None                # optional callable(code): monitor statistics (G5)

    def note(self, raw, code: str, detail: str = '', now=None):
        """ never raises: a display aid must not disturb the RX thread """
        try:
            if not raw:
                return
            raw = str(raw)
            entry = (time.time() if now is None else float(now), str(code), str(detail or ''))
            with self._lock:
                items = self._data.pop(raw, None) or []
                items.append(entry)
                self._data[raw] = items[-self._per_packet:]
                while len(self._data) > self._max_packets:
                    self._data.popitem(last=False)
            listener = self.listener
            if listener is not None:
                listener(entry[1])
        except Exception:   # noqa: BLE001 - see docstring
            pass

    def get(self, raw) -> list:
        """ copies, oldest first: [(epoch, code, detail), ...] """
        if not raw:
            return []
        with self._lock:
            return list(self._data.get(str(raw), ()))

    def __len__(self):
        with self._lock:
            return len(self._data)


def is_sent(code: str) -> bool:
    return code in SENT_CODES
