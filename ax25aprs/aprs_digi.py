import threading
import time
from collections import deque
from datetime import datetime

from ax25aprs.aprs_decisions import DecisionLog
from ax25aprs.aprs_limits_constant import DIGI_MAX_HOPS_DEFAULT, DIGI_MAX_HOPS_RANGE
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG


DIGI_DUPE_DEFAULT = 30               # s, APRS standard / Direwolf
DIGI_DUPE_RANGE = (0, 600)           # 0 = duplicate check off (N137, user 22.12.)
MAX_PATH = 8                         # repeater entries of an AX.25 path (AX.25 2.2, digipeater.md 5.4)
RING_DIGI_DUPE_PORT = 'digi_dupe:'   # + port id, statistics hour ring


def max_hops(value) -> int:
    """ digi_max_hops from the settings: total hops (n of WIDEn-N / TRACEn-N) we help a packet to, 1..7;
    unreadable -> default 2 (New-N paradigm) """
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DIGI_MAX_HOPS_DEFAULT
    return min(DIGI_MAX_HOPS_RANGE[1], max(DIGI_MAX_HOPS_RANGE[0], value))


def capped_hop(base: str, n_left: int, limit: int):
    """ the path element after our hop for <base>-<n_left> under the hop limit: (element or '', None) or
    (None, 'digi_hops_cap') if we must not repeat. Requested total = the digit of WIDEn/TRACEn (else n_left),
    used = total - n_left. We repeat only if used < limit; after our hop at most limit - used - 1 hops are
    left. A total above the limit is written as the limit (WIDE7-7 -> WIDE2-1), so the next digi counts the
    hops already done right (New-N: n - N = hops done). '' = no hop left (only our call* stays). """
    stem = base.rstrip('0123456789')
    digits = base[len(stem):]
    total = int(digits) if digits else n_left
    used = max(0, total - n_left)
    if used >= limit:
        return None, 'digi_hops_cap'
    rest = max(0, min(n_left - 1, limit - used - 1))
    if not rest:
        return '', None
    if digits and total > limit:
        return f"{stem}{used + 1 + rest}-{rest}", None
    return f"{base}-{rest}", None


def dupe_window(value) -> int:
    """ digi_dup_time from the settings: int seconds in DIGI_DUPE_RANGE, 0 = off; unreadable -> default """
    try:
        value = int(value)
    except (TypeError, ValueError):
        return DIGI_DUPE_DEFAULT
    return max(DIGI_DUPE_RANGE[0], min(DIGI_DUPE_RANGE[1], value))


class APRSDigiPeater:
    def __init__(self, aprs_main):
        logger.info("APRS-DIGI: Init")
        self._aprs_main     = aprs_main
        self._dupe_cache    = {}
        self._dupe_time     = 30
        # Fehlerjagd r42: several port RX threads call handle_rx at the same time; check-and-set of the dupe
        # cache and its purge under one lock (before: the same packet went out more than once under load)
        self._dupe_lock     = threading.Lock()
        self._dupe_purge_at = 0.0
        # === Verlauf/Monitor
        self._monitor_buffer = deque([], maxlen=10000)
        # G4: why a packet was (not) digipeated - display only, the decisions below are unchanged
        self.decisions      = DecisionLog()
        # ====================
        # CFG
        self._load_cfg()

    def _why(self, aprs_pack, code, detail=''):
        log = getattr(self, 'decisions', None)
        if log is not None and isinstance(aprs_pack, dict):
            log.note(aprs_pack.get('raw', ''), code, detail)

    def reinit(self):
        """ Re-read the settings (same as at start); dupe cache and monitor are kept. """
        self._load_cfg()

    def _load_cfg(self):
        ais_cfg             = POPT_CFG.get_CFG_aprs_ais()
        self._mycall        = ais_cfg.get('ais_call', '').upper()

        # Betriebsmodi
        digi_cfg            = POPT_CFG.get_CFG_aprs_digi()
        self._enabled       = digi_cfg.get('digi_active',       True)
        self._is_fillin     = digi_cfg.get('digi_fillin',       True)   # Fill-In Digi (WIDE1-1 only)
        self._trace_enabled = digi_cfg.get('digi_trace_active', True)
        self._trace_all     = digi_cfg.get('digi_trace_all',    True)
        self._dupe_time     = dupe_window(digi_cfg.get('digi_dup_time', DIGI_DUPE_DEFAULT))
        self._digi_ports    = digi_cfg.get('digi_ports',        [])     # empty = none (B2)
        self._max_hops      = max_hops(digi_cfg.get('digi_max_hops', DIGI_MAX_HOPS_DEFAULT))

        # === Config Check
        if not self._mycall:
            logger.info("APRS-DIGI: No APRS Station (Call) configured yet. APRS-DIGI disabled!")
            self._enabled = False

    @property
    def is_enabled(self) -> bool:
        return bool(self._enabled)

    ############################################################
    def handle_rx(self, aprs_pack: dict):
        if not self._enabled:
            self._why(aprs_pack, 'digi_off')
            return None

        if not aprs_pack:
            return None

        port_id = aprs_pack.get('port_id', '')
        if str(port_id) not in map(str, self._digi_ports):
            self._why(aprs_pack, 'digi_port', str(port_id))
            return None

        # 8. Eigene Calls
        from_call = aprs_pack.get('from', '').upper()
        to_call   = aprs_pack.get('addresse', '').upper()
        if (to_call in POPT_CFG.get_stat_CFG_keys() or
                from_call in POPT_CFG.get_stat_CFG_keys()):
            logger.info("APRS-DIGI: To/From Call is own Station. No Digipeating...")
            self._why(aprs_pack, 'digi_own_call')
            return None

        path = aprs_pack.get('path', [])
        if not path:
            self._why(aprs_pack, 'digi_no_path')
            return None

        if self._dupe_time and self._is_duplicate(self.dupe_key(aprs_pack)):
            self._why(aprs_pack, 'digi_dupe')
            self._count_dupe(port_id)
            return None

        # Loop Protection (mein Call schon im Path?)
        if self._has_mycall(path):
            self._why(aprs_pack, 'digi_loop')
            return None

        new_path, reason = self._process_path(aprs_pack)

        if not new_path:
            self._why(aprs_pack, reason)
            return None

        new_pack                     = dict(aprs_pack)
        new_pack['path']             = new_path
        raw                          = aprs_pack.get('raw', '')
        if ':' in raw:
            new_pack['raw_message_text']  = raw.split(':', 1)[1]
            aprs_pack['raw_message_text'] = raw.split(':', 1)[1]
        else:
            new_pack['raw_message_text']  = ''
            aprs_pack['raw_message_text'] = ''

        logger.debug(f"APRS-DIGI ({self._mycall}): {aprs_pack.get('from')} → {new_path}")
        logger.debug(f"APRS-DIGI ({self._mycall}): APRS-Pack → {aprs_pack}")
        logger.debug(f"APRS-DIGI ({self._mycall}): New-Pack → {new_pack}")
        # ==== DIGI Monitor
        self._why(aprs_pack, 'digi_ok', ','.join(new_path))
        new_pack['tx_time'] = datetime.now()
        new_pack['dir']     = 'out'
        new_pack['txport']  = port_id
        aprs_pack['dir']    = 'in'
        self._monitor_buffer.append(aprs_pack)
        self._monitor_buffer.append(new_pack)
        self._aprs_main.gui_add_digi_mon_pack(aprs_pack)
        self._aprs_main.gui_add_digi_mon_pack(new_pack)
        return new_pack

    ############################################################
    def _process_path(self, aprs_pack):
        """ -> (new path or None, reason code); the reason is for display only (G4) and is returned,
        not kept in the instance: several port RX threads may call this at the same time.
        digipeater.md 5.2 (KOORDINATION>CORE-337 DG83-4/6/7): only the first element without H counts - nothing
        behind an unrepeated element is ours (AX.25: H is set on a leading run of the path only); our own call
        there is repeated (explicitly addressed), WIDEn-N / TRACEn-N only with 1 <= N <= n. 5.4 (DG83-5): the path
        never grows beyond MAX_PATH entries - with no room for the further hop only our call* goes on. """
        path = [str(p).upper() for p in aprs_pack.get('path', [])]
        for i, call in enumerate(path):
            if call.endswith('*'):
                continue                            # repeated already: H stays
            front, rest = path[:i], path[i + 1:]
            if call == self._mycall:
                return self._fit(front, f"{self._mycall}*", '', rest), 'digi_ok'
            base, n = self._parse_path(call)
            stem = base.rstrip('0123456789')
            digits = base[len(stem):]
            if stem == 'TRACE' and not self._trace_enabled:
                return None, 'digi_no_alias'
            if stem == 'TRACE' and n is None:
                return None, 'digi_trace_nossid'    # TRACE without SSID (before: TypeError in the port RX thread)
            if stem not in ('WIDE', 'TRACE') or n is None or not digits:
                return None, 'digi_no_alias'
            if n <= 0:
                return None, 'digi_hops_used'
            if n > int(digits):
                return None, 'digi_no_alias'        # N > n: no valid New-N element (DG83-6)
            if base == 'WIDE1' and n == 1:
                # WIDE1-1 (fill-in)
                if self._is_fillin and self._is_direct(aprs_pack):
                    return self._fit(front, f"{self._mycall}*", '', rest), 'digi_ok'
                return None, 'digi_wide1_not_direct'
            if stem == 'WIDE' and self._is_fillin and not self._trace_all and base != 'WIDE1':
                return None, 'digi_fillin_wide'     # a fill-in digi takes no WIDE2+
            hop, cap = capped_hop(base, n, self._max_hops)
            if hop is None:
                return None, cap
            return self._fit(front, f"{self._mycall}*", hop, rest), 'digi_ok'
        return None, 'digi_no_alias'

    @staticmethod
    def _fit(front, own, hop, rest):
        """ front + our call* (+ the further hop) + rest; the hop is left out when the path would get longer
        than MAX_PATH (5.4: the path never grows beyond 8 entries, AX.25 2.2) """
        if hop and len(front) + 2 + len(rest) <= MAX_PATH:
            return front + [own, hop] + rest
        return front + [own] + rest

    @staticmethod
    def _parse_path(call):
        """ 'WIDE2-1' -> ('WIDE2', 1); no or invalid SSID -> (call, None) """
        if '-' not in call:
            return call, None
        base, ssid = call.split('-', 1)
        try:
            return base, int(ssid)
        except ValueError:
            # invalid path element from the air: external cause, no error
            logger.debug(f"APRS-DIGI: invalid SSID in path element {call!r}")
            return call, None

    ############################################################
    @staticmethod
    def _is_direct(aprs_pack):
        """
        Direkt empfangen = kein '*' im Path
        """
        path = aprs_pack.get('path', [])
        return not any('*' in p for p in path)

    def _has_mycall(self, path):
        """ our call repeated in the path (H set): our own copy heard back or a loop (5.5). Our call without H is
        the explicit address of the next hop (5.2, DG83-7), _process_path repeats it """
        return any(str(p).upper() == f"{self._mycall}*" for p in path)
    ############################################################
    @staticmethod
    def dupe_key(aprs_pack: dict):
        """ APRS dupe rule (APRS 1.0.1 / new-N paradigm): per sending port (the digi sends on the port it heard
        on; TESTWACHE>APRS-4, like Direwolf/aprx) source, destination and information field - without the
        path. Before, the whole raw packet with its path was the key: the same packet heard direct and
        again after another digi (MD2DIG*, WIDE2*) counted as new and went out again. """
        raw = str(aprs_pack.get('raw', '') or '')
        head, _sep, info = raw.partition(':')
        source, _gt, rest = head.partition('>')
        dest = rest.split(',', 1)[0]
        return str(aprs_pack.get('port_id', '')), source.upper(), dest.upper(), info

    def _count_dupe(self, port_id):
        """ N137 (user 22.12.): dropped duplicates per port in the APRS statistics ring ('digi_dupe:<port>');
        the total is 'dec:digi_dupe' (decision listener). Counting never stops the digi. """
        count = getattr(self._aprs_main, 'count_stat', None)
        if callable(count):
            count(f'{RING_DIGI_DUPE_PORT}{port_id}')

    def _is_duplicate(self, key):
        now = time.time()
        with self._dupe_lock:
            if now >= self._dupe_purge_at:
                self._dupe_purge_at = now + 1.0
                for old in [k for k, t in self._dupe_cache.items() if now - t >= self._dupe_time]:
                    del self._dupe_cache[old]
            seen = self._dupe_cache.get(key)
            if seen is not None and now - seen < self._dupe_time:
                return True
            self._dupe_cache[key] = now
            return False

    def _cleanup_dupes(self):
        """ purge of old entries (also done in _is_duplicate at most once a second) """
        now = time.time()
        with self._dupe_lock:
            for old in [k for k, t in self._dupe_cache.items() if now - t >= self._dupe_time]:
                del self._dupe_cache[old]

    ############################################################
    def get_digi_mon_buf(self):
        return self._monitor_buffer

