from collections import deque

from ax25aprs import aprs_constant
from ax25aprs.aprs_decisions import DecisionLog
from ax25aprs.aprs_constant import APRS_IGATE_RATE_LIMIT, APRS_INET_PORT_ID
from ax25aprs.aprs_rate import RateCounter
from cfg.popt_config import POPT_CFG
from cfg.logger_config import logger
from datetime import datetime
import time

_NOT_FOR_IS = ('TCPIP', 'TCPXX', 'NOGATE', 'RFONLY')


def is_q_construct(hop) -> bool:
    """ APRS-IS q construct (qAR, qAO, qAC, ...): 'q' + 'A' + one letter, case as sent """
    hop = str(hop or '').rstrip('*')
    return len(hop) == 3 and hop[0] == 'q' and hop[1] == 'A' and hop[2].isalpha()


def dupe_key(raw) -> str:
    """ R20c: source, destination and info only - the same packet heard direct and via a digi (other
    path) is one packet """
    raw = str(raw or '')
    head, sep, info = raw.partition(':')
    if not sep:
        return raw
    src, _, rest = head.partition('>')
    return f"{src}>{rest.split(',', 1)[0]}:{info}"


class APRSiGate:
    def __init__(self, aprs_ais, port_handler):
        logger.info("APRS-IGate: Init")
        self._aprs_ais     = aprs_ais
        self._port_handler = port_handler
        # ====================
        # CFG
        igate_cfg                = POPT_CFG.get_CFG_aprs_igate()
        self._igate_active       = igate_cfg.get('igate_active',       True)   # Globaler Schalter
        self._igate_rf_to_is     = igate_cfg.get('igate_rf_to_is',     True)   # RF → IS (meist immer an)
        self._igate_is_to_rf     = igate_cfg.get('igate_is_to_rf',     False)  # IS → RF (vorsichtig!)
        self._igate_max_distance = igate_cfg.get('igate_max_distance', 80)     # km für IS→RF
        self._igate_local_time   = igate_cfg.get('igate_local_time',   45)     # Minuten, wie lange eine Station "lokal" gilt
        self._igate_ports        = igate_cfg.get('igate_ports',        [])     # port ids the IGate works on (empty = none: off by default, B2)
        self._igate_dup_time     = igate_cfg.get('igate_dup_time',     30)     # Block Duplicate Packet for x sec.

        ais_cfg                  = POPT_CFG.get_CFG_aprs_ais()
        self._igate_call         = ais_cfg.get('ais_call', '').upper()
        # ====================
        if not self._igate_call:
            logger.info("APRS-IGate: No APRS Station (Call) configured yet. APRS-IGate disabled!")
            self._igate_active = False
        self._log_is_to_rf_lock()
        # ====================
        self._dupe_cache = {}
        self._dupe_purge_time = 0
        self._tx_counter = []
        # ====================
        # === Verlauf/Monitor
        self._monitor_buffer = deque([], maxlen=10000)
        # G4: why a packet was (not) gated - display only, the decisions below are unchanged
        self.decisions       = DecisionLog()
        # === Counters for status displays (aprs_state)
        self._rf_to_is_count = RateCounter()
        self._is_to_rf_count = RateCounter()
        # ====================
        self._get_node = lambda call: self._aprs_ais.get_node(call)     # copy of one node entry

    def reinit(self):
        # ====================
        # CFG
        ais_cfg = POPT_CFG.get_CFG_aprs_igate()

        self._igate_active       = ais_cfg.get('igate_active',       True)  # Globaler Schalter
        self._igate_rf_to_is     = ais_cfg.get('igate_rf_to_is',     True)   # RF → IS (meist immer an)
        self._igate_is_to_rf     = ais_cfg.get('igate_is_to_rf',     False)  # IS → RF (vorsichtig!)
        self._igate_max_distance = ais_cfg.get('igate_max_distance', 80)     # km für IS→RF
        self._igate_local_time   = ais_cfg.get('igate_local_time',   45)     # Minuten, wie lange eine Station "lokal" gilt
        self._igate_ports        = ais_cfg.get('igate_ports',        [])     # port ids the IGate works on (empty = none: off by default, B2)
        self._igate_dup_time     = ais_cfg.get('igate_dup_time',     30)     # Block Duplicate Packet for x sec.

        ais_cfg          = POPT_CFG.get_CFG_aprs_ais()
        self._igate_call = ais_cfg.get('ais_call', '').upper()
        if not self._igate_call:
            # same rule as at start
            logger.info("APRS-IGate: No APRS Station (Call) configured yet. APRS-IGate disabled!")
            self._igate_active = False
        self._log_is_to_rf_lock()

    def _log_is_to_rf_lock(self):
        if self._igate_active and self._igate_is_to_rf and not aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED:
            logger.warning("APRS-IGate: IS→RF ist eingeschaltet, aber bis zur Überarbeitung gesperrt. "
                           "Es wird nichts vom APRS-IS auf HF gesendet.")

    def _why(self, raw, code, detail=''):
        log = getattr(self, 'decisions', None)
        if log is not None:
            log.note(raw, code, detail)

    ##########################
    # I-Gate Helper
    def should_gate_to_is(self, aprs_pack: dict):
        raw0 = aprs_pack.get('raw', '') if isinstance(aprs_pack, dict) else ''     # G4: as the monitor shows it
        if not (self._igate_active and self._igate_rf_to_is):
            self._why(raw0, 'ig_is_off')
            return None

        port_id = aprs_pack.get('port_id', '')
        if str(port_id) not in map(str, self._igate_ports):
            self._why(raw0, 'ig_port', str(port_id))
            return None

        packet_format = aprs_pack.get('format', '')
        via  = aprs_pack.get('via', '') or ''
        path = aprs_pack.get('path', [])

        # =========================
        # 1. Internet Müll raus filtern
        # =========================
        # R20c: q constructs are case sensitive ('qAR') and stand in the path (aprslib), not only in via -
        # a packet that already passed APRS-IS is never gated again (it would get a second q construct)
        if any(x in via.upper() for x in ('TCPIP', 'TCPXX')) or is_q_construct(via) \
                or any(is_q_construct(p) for p in path):
            self._why(raw0, 'ig_internet', via or ','.join(p for p in path if is_q_construct(p)))
            return None

        if any(p.rstrip('*').upper() in ['TCPIP', 'TCPXX', 'NOGATE', 'RFONLY'] for p in path):   # N59: also 'TCPIP*'
            self._why(raw0, 'ig_nogate')
            return None

        # =========================
        # 2. Thirdparty unwrap
        # =========================
        if packet_format == 'thirdparty':
            # N59: the usual rule for third party packets - the inner path must not mark it as internet
            # or 'not for the internet' either (before only the outer path was checked)
            inner_path = (aprs_pack.get('subpacket') or {}).get('path') or []
            if any(str(p).rstrip('*').upper() in _NOT_FOR_IS or is_q_construct(p) for p in inner_path):
                self._why(raw0, 'ig_nogate')
                return None
            aprs_pack = self._unwrap_thirdparty(aprs_pack)
            if not aprs_pack:
                self._why(raw0, 'ig_thirdparty_empty')
                return None

            # OPTIONAL STRICT MODE:
            # Wenn du KEIN Re-Gating willst:
            # return False, None

            # sonst weiter verarbeiten → qAO später

            # Update nach unwrap
            path = aprs_pack.get('path', [])
            # via = aprs_pack.get('via', '') or ''

        # =========================
        # 3. (removed, user decision N59) packets heard directly - no used digi in the path - are gated
        #    like every IGate does; internet packets are excluded by step 1 (TCPIP/TCPXX/q constructs)
        # =========================

        # =========================
        # 4. Rate Limit
        # =========================
        if not self._allow_tx():
            self._why(raw0, 'ig_rate')
            return None

        # =========================
        # 5. Duplikate
        # =========================
        raw = aprs_pack.get('raw', '')
        if self._is_duplicate(raw):
            self._why(raw0, 'ig_dupe')
            return None

        # =========================
        # 6. Queries raus
        # =========================
        if packet_format == 'query' or aprs_pack.get('raw_message_text', '').startswith('?'):
            self._why(raw0, 'ig_query')
            return None

        # =========================
        # 7. Ungültige Calls
        # =========================
        from_call = aprs_pack.get('from', '').upper()
        if from_call.startswith(('WIDE', 'RELAY', 'TRACE', 'NOCALL', 'N0CALL')):
            self._why(raw0, 'ig_bad_call', from_call)
            return None

        # =========================
        # 8. Eigene Calls
        # =========================
        """
        to_call = aprs_pack.get('addresse', '').upper()
        if (to_call in POPT_CFG.get_stat_CFG_keys() or
                from_call in POPT_CFG.get_stat_CFG_keys()):
            logger.info("APRS I-Gate: To/From Call is own Station. No I-Gating...")
            return False, None
        """

        # =========================
        # OK → darf ins IS
        # =========================
        self._why(raw0, 'ig_is_ok')
        aprs_pack['dir'] = 'in'
        self._monitor_buffer.append(aprs_pack)
        self._update_igate_mon_gui(aprs_pack)
        return aprs_pack

    def should_gate_to_rf(self, aprs_pack: dict):
        """Entscheidet, ob ein Paket vom APRS-IS auf RF gesendet werden soll.
           Sehr restriktiv! Standard ist nur Messages + Positions von lokalen Stationen."""
        raw0 = aprs_pack.get('raw', '') if isinstance(aprs_pack, dict) else ''
        if not (self._igate_active and self._igate_is_to_rf):
            self._why(raw0, 'ig_rf_off')
            return None
        if not aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED:
            # locked until round A3 (user decision N8, question 5)
            self._why(raw0, 'ig_rf_locked')
            return None

        packet_format = aprs_pack.get('format', '')

        raw = aprs_pack.get('raw', '')
        if self._is_duplicate(raw):
            self._why(raw0, 'ig_rf_dupe')
            return None
        # 1. Nur Messages und Positions sind sinnvoll für IS→RF
        if packet_format not in ['message', 'position', 'object', 'item', 'wx']:
            return None

        # 2. Keine Pakete, die schon über RF kamen oder NOGATE/RFONLY haben
        via  = aprs_pack.get('via', '') or ''
        path = aprs_pack.get('path', [])
        if any(x.upper() in [p.upper() for p in path] for x in ['NOGATE', 'RFONLY']):
            return None
        if ',qAX,' in via or 'TCPXX' in via.upper():   # ungültiger Login auf IS
            return None

        # 3. Bei Messages: Zielstation muss kürzlich lokal gehört worden sein
        if packet_format == 'message':
            to_call = aprs_pack.get('address', '') or aprs_pack.get('addresse', '') or aprs_pack.get('to', '')
            if not to_call:
                return None

            # Schau in node_tab, ob wir die Station kürzlich gehört haben
            node = self._get_node(to_call.upper())
            if not node:
                return None

            rx_time = node.get('rx_time')
            if not rx_time:
                return None

            age_minutes = (datetime.now() - rx_time).total_seconds() / 60
            if age_minutes > self._igate_local_time:
                return None

            # Optional: Entfernung prüfen
            dist = node.get('distance', -1)
            if dist > 0 and dist > self._igate_max_distance:
                return None

            if not node.get('port_id', ''):
                return None

            # Auf HF Port empfange?
            if node.get('port_id', '') == APRS_INET_PORT_ID:
                return None

            aprs_pack['dir'] = 'in'
            aprs_pack['tx_port'] = node.get('port_id')
            return aprs_pack

        # 4. Bei Positions/Objects/WX: nur wenn Station kürzlich gehört wurde (oder eigene Config-Regel)
        # Hier kannst du später erweitern (z.B. nur innerhalb 50 km)
        node = self._get_node(aprs_pack.get('from', '').upper())
        if node and node.get('port_id', '') and node.get('port_id', '') != APRS_INET_PORT_ID:
            age_minutes = (datetime.now() - node.get('rx_time', datetime.now())).total_seconds() / 60
            if age_minutes < self._igate_local_time * 2:   # etwas großzügiger für Positions
                dist = node.get('distance', -1)
                if dist <= self._igate_max_distance or dist < 0:
                    aprs_pack['dir'] = 'in'
                    aprs_pack['tx_port'] = node.get('port_id')
                    return aprs_pack

        self._why(raw0, 'ig_rf_rule')
        return None

    def gated_to_rf(self, aprs_pack: dict):
        """ IS -> RF: show the packet in the IGate monitor only after the port accepted the frame """
        self._is_to_rf_count.add()
        self._why(aprs_pack.get('raw', ''), 'ig_rf_ok')
        self._monitor_buffer.append(aprs_pack)
        self._update_igate_mon_gui(aprs_pack)

    def _is_duplicate(self, raw):
        now = time.time()
        self._purge_dupes(now)
        raw = dupe_key(raw)
        if raw in self._dupe_cache:
            if now - self._dupe_cache[raw] < self._igate_dup_time:
                return True
        self._dupe_cache[raw] = now
        return False

    def _purge_dupes(self, now):
        """ Drop expired entries (at most once per dup time). Expired entries never count as
        duplicate, so the gating decisions stay the same; the cache no longer grows without end. """
        if now < self._dupe_purge_time:
            return
        self._dupe_purge_time = now + max(1, self._igate_dup_time)
        self._dupe_cache = {k: t for k, t in self._dupe_cache.items()
                            if now - t < self._igate_dup_time}

    def _allow_tx(self):
        now = time.time()
        self._tx_counter = [t for t in self._tx_counter if now - t < 60]

        if len(self._tx_counter) >= APRS_IGATE_RATE_LIMIT:     # at most the limit a minute (R80: was +1)
            return False

        self._tx_counter.append(now)
        return True

    @staticmethod
    def _unwrap_thirdparty(aprs_pack: dict):
        """Extrahiert ein Third-Party Paket und macht ein normales APRS-Pack daraus"""
        if aprs_pack.get('format') != 'thirdparty':
            return aprs_pack

        sub = aprs_pack.get('subpacket', {})
        if not sub:
            return None

        # Original RF Path behalten!
        path     = aprs_pack.get('path', [])

        new_pack = dict(sub)

        # WICHTIG: Path vom äußeren Paket übernehmen
        new_pack['path']            = path
        new_pack['via']             = aprs_pack.get('via', '')
        new_pack['port_id']         = aprs_pack.get('port_id')
        new_pack['rx_time']         = aprs_pack.get('rx_time')
        new_pack['was_thirdparty']  = True

        return new_pack

    def send_full_aprs_to_is(self, aprs_pack: dict):
        """Sendet RF-Paket als korrekten flachen TNC2-String an APRS-IS"""
        ais = self._aprs_ais.get_ais
        if ais is None or not self._igate_active or not self._igate_call:
            if not self._igate_call:
                logger.error("APRS I-Gate: Kein igate_call (ais_call) gesetzt!")
            return

        try:
            # Thirdparty unwrap
            if aprs_pack.get('format') == 'thirdparty':
                aprs_pack = self._unwrap_thirdparty(aprs_pack)
                if not aprs_pack:
                    return

            # From / To
            from_call = aprs_pack.get('from', '').strip()
            to_call   = aprs_pack.get('to', 'APRS').strip()

            raw = aprs_pack.get('raw', '')

            if ':' in raw:
                info = raw.split(':', 1)[1]
            else:
                info = ''

            # Path sauber machen
            original_path = aprs_pack.get('path', [])
            clean_path = [p.strip() for p in original_path
                          if p.replace('*', '').strip().upper() not in _NOT_FOR_IS and not is_q_construct(p.strip())]

            # === WICHTIG: Voller TNC2-String ===
            # q_con = "qAR" if self._igate_is_to_rf else "qA????????"
            is_thirdparty = aprs_pack.get('was_thirdparty', False)
            q_flag = "qAO" if is_thirdparty else "qAR"
            if clean_path:
                path_str = ','.join(clean_path)
                packet_str = f"{from_call}>{to_call},{path_str},{q_flag},{self._igate_call}:{info}"
            else:
                packet_str = f"{from_call}>{to_call},{q_flag},{self._igate_call}:{info}"

            # Senden
            if self._aprs_ais.ais_tx(packet_str):
                self._rf_to_is_count.add()

            logger.info(f"IGate RF→IS: {from_call} via {clean_path or 'direct'} → IS")
            logger.debug(f"Sent to IS: {packet_str}")
            logger.debug(f"Sent to IS aprs-pack: {aprs_pack}")
            aprs_pack['dir'] = 'in'
            aprs_pack['tx_port'] = APRS_INET_PORT_ID
            aprs_pack['tx_time'] = datetime.now()
        except Exception as e:
            logger.error(f"send_full_aprs_to_is Fehler: {e}", exc_info=True)


    ############################################################
    def igate_state(self) -> dict:
        """ Snapshot for status displays; plain values only, callable from any thread """
        active   = bool(self._igate_active)
        rf_to_is = active and bool(self._igate_rf_to_is)
        is_to_rf = active and bool(self._igate_is_to_rf)
        locked   = is_to_rf and not aprs_constant.APRS_IGATE_IS_TO_RF_ALLOWED
        return {
            'active':          active,
            'rf_to_is':        rf_to_is,
            'is_to_rf':        is_to_rf and not locked,
            'is_to_rf_locked': locked,
            'rf_to_is_pkts':   self._rf_to_is_count.total,
            'is_to_rf_pkts':   self._is_to_rf_count.total,
            'rf_to_is_10min':  self._rf_to_is_count.count(600),
            'is_to_rf_10min':  self._is_to_rf_count.count(600),
        }

    def get_igate_mon_buf(self):
        return self._monitor_buffer

    def _update_igate_mon_gui(self, aprs_pack: dict):
        self._aprs_ais.gui_add_igate_mon_pack(aprs_pack)