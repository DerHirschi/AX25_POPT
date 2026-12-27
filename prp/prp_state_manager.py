# prp/prp_state_manager.py
import copy
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_const import PRP_OPT_STATE_UPDATE, PRP_OPT_LOGOUT, PRP_ACK, PRP_NACK, PRP_IS_ACK

RIGHTS_RECHECK_S = 2.0     # s: running subscriptions are checked against lock and rights again (P3/P4)
# our subscriptions at the peer (remote state True = the peer sends us that stream): switched on only by the
# peer's ACK of our own request (SECURITY>PRP-38 SOLL-2); a handshake or an answer we did not ask for may switch
# them off, never on (R72 bug hunt B2)
OWN_REQUEST_ONLY = ('gui_rem_mon', 'cli_rem_mon', 'log_stream')
LOG_VALUE_MAX = 40          # characters of a state value in a log line


def safe_value(value, n: int = LOG_VALUE_MAX) -> str:
    """ a state value for the log (the remote may send anything, SECURITY>KOORDINATION-266 S3): repr without
    control characters, cut - no CR/LF into the log, no flood of one line """
    text = ''.join(c for c in repr(value) if c.isprintable())
    return text if len(text) <= n else text[:n] + '...'


class PRPStateManager:
    """
    Verantwortlich für:
    - Lokale States (_own_states)
    - Remote States (_remote_states)
    - Pending ACKs für State-Updates
    - Encoding/Decoding von State-Payloads (Handshake + OPT 26)
    - Validierung bei lokalen State-Änderungen
    - Private-State-Schutz
    """

    def __init__(self, prp_root):
        self._prp_root = prp_root

        # =======================================================
        # Init Own States / States der eigenen Station
        self._own_states = dict(
            # == Handshake / Station Cap
            stat_identy     = None,  # Station Identy Obj / !! PRIVATE !!!

            # == Remote Monitor
            cli_rem_mon     = False,    # TODO Remote Monitor CLI Stream
            gui_rem_mon     = False,    # Remote Monitor Stream
            rem_mon_port    = 0,        # Port Filter
            rem_mon_incl    = [],       # Incl Filter
            rem_mon_excl    = [],       # Excl Filter

            # == Batch Mode / vorrest nur für Mon Stream
            batch_mode      = 'auto',   # 'auto', 'on', 'off'
            batch_wait      = 60,       # Sekunden Pakete sammeln

            # == Remote CTL/States
            cli_esc         = False,    # CLI-ESC Mode (sendet CLI Stream komprimiert)

            # == Login/Auth
            login_ok        = False,    # Auth OK / !! PRIVATE !!!

            # == Log-Stream (Phase 4) - neue Keys nur hier anhängen (Key-ID = Position)
            log_stream      = False,    # Log-Stream an (OPT 28)
            log_level       = 30,       # ab Stufe (10/20/30/40/50)
            log_src         = 0b00111,  # Quellen-Bitmaske, siehe prp_log_stream.LOG_SOURCES
            log_wait        = 30,       # Sekunden Zeilen sammeln (ERROR sofort)
        )

        # == Benötigt Rechte
        self._check_rights = ('gui_rem_mon', 'cli_rem_mon', 'cli_esc', 'log_stream')
        # Recht, das ein State-Key prüft (sonst der Key selbst); Logs sind Admin-Daten
        self._rights_fnc   = {'log_stream': 'prp_admin'}
        # Nur für angemeldete Gegenstationen
        self._needs_login  = ('log_stream',)
        self._rights_next  = 0.0            # recheck_rights: next check (monotonic)

        # =======================================================
        # Init Remote States / Bestätigt States der Gegenstation
        self._remote_states     = copy.deepcopy(self._own_states)

        # == !! PRIVATE STATES !!
        self._private_states    = {'login_ok', 'stat_identy'}

        # == Remote States ACK
        self._pending_remote_states = {}  # opt_id → state_cfg

        # Key-Index für stabile Serialisierung
        self._ordered_keys  = list(self._own_states.keys())

    # ===================================================================
    # Lokale States (Own)
    # ===================================================================
    def get_own(self, key: str):
        return self._own_states.get(key)

    def set_own(self, key: str, value):
        if key not in self._own_states:
            logger.error(f"PRPStateManager: unknown key '{key}'")
            return False

        current = self._own_states[key]
        current_type = type(current)

        # Typprüfung
        if current_type is list:
            if not isinstance(value, (list, tuple)):
                logger.error(f"PRPStateManager: key '{key}' expects list/tuple")
                return False
        elif key == 'batch_mode':
            if value not in ('auto', 'on', 'off'):
                logger.error(f"PRPStateManager: invalid batch_mode {safe_value(value)}")
                return False
        elif current is not None and not isinstance(value, current_type):
            logger.error(f"PRPStateManager: key '{key}' expects {current_type.__name__}, got {type(value).__name__}")
            return False

        # Plausibilität
        if key == 'rem_mon_port' and not (0 <= value <= 19):
            logger.error(f"PRPStateManager: rem_mon_port outside 0-19: {safe_value(value)}")
            return False
        if not self._plausible(key, value):
            logger.error(f"PRPStateManager: {key} unplausibel: {safe_value(value)}")
            return False

        if key in self._private_states:
            # own code sets its private states (e.g. stat_identy at every session start): normal, DEBUG
            logger.debug(f"PRPStateManager: private state '{key}' set locally")

        self._own_states[key] = value
        logger.debug(f"PRP State updated: {key} = {safe_value(value)}")
        return True

    def _refused(self, key, text):
        """ a state the remote asked for and this station refuses: ERROR, throttled per link and key (a partner
        could flood the log), the value already safe_value'd """
        uid = getattr(self._prp_root, 'uid', '-')
        log_throttled(logger, logging.ERROR, ('prp_state_refused', str(uid), safe_value(key)),
                      f"PRPStateManager: {text} ({uid})")

    def update_own(self, cfg: dict):
        """Validiert und setzt mehrere States atomar"""
        if not isinstance(cfg, dict):
            logger.error("PRPStateManager: update_own expects dict")
            return False
        if not cfg:
            return True

        validated = {}
        for key, value in cfg.items():
            if key not in self._own_states:
                self._refused(key, f"unknown key {safe_value(key)}")
                return False

            current_type = type(self._own_states[key])
            if current_type is list and not isinstance(value, (list, tuple)):
                self._refused(key, f"key '{key}' expects list/tuple")
                return False
            if key == 'batch_mode' and value not in ('auto', 'on', 'off'):
                self._refused(key, f"invalid batch_mode {safe_value(value)}")
                return False
            if not isinstance(value, current_type):
                self._refused(key, f"key '{key}' expects {current_type.__name__}")
                return False
            if key == 'rem_mon_port' and not (0 <= value <= 19):
                self._refused(key, f"rem_mon_port outside 0-19: {safe_value(value)}")
                return False
            if not self._plausible(key, value):
                self._refused(key, f"{key} unplausibel: {safe_value(value)}")
                return False

            validated[key] = value

        for key, value in validated.items():
            if not self.is_key_allowed(key, value):
                continue
            self._own_states[key] = value
            logger.debug(f"PRP State updated: {key} = {safe_value(value)}")

        logger.info(f"PRPStateManager: {len(validated)} States aktualisiert")
        return True

    @property
    def own(self):
        return self._own_states

    @property
    def own_public(self):
        """ Own states without the private ones: what a handshake announces (the private filter in encode_updates
        stays as a guard; it warns only when a caller really tries to send a private state) """
        return {k: v for k, v in self._own_states.items() if k not in self._private_states}

    @property
    def remote(self):
        return self._remote_states
    # ===================================================================
    # Remote States
    # ===================================================================
    def get_remote(self, key: str):
        return self._remote_states.get(key)

    def set_remote(self, key: str, value):
        if key in self._remote_states:
            self._remote_states[key] = value

    def update_remote(self, cfg: dict):
        self._remote_states.update(cfg)

    def update_remote_unasked(self, cfg: dict, asked=None) -> dict:
        """ remote states the peer sent on its own (handshake states, an answer beyond our request): a
        subscription of OWN_REQUEST_ONLY is taken only when it ends it, or when asked (our pending request) holds
        that very value; -> what was taken """
        asked = asked if isinstance(asked, dict) else {}
        taken = {}
        for key, value in (cfg or {}).items():
            if key in OWN_REQUEST_ONLY and value is not False and asked.get(key) != value:
                log_throttled(logger, logging.WARNING, ('prp_state_unasked', str(getattr(self._prp_root, 'uid', '-')),
                                                         key),
                              f"PRP: remote {key}={safe_value(value)} without our request ignored "
                              f"({getattr(self._prp_root, 'uid', '-')})")
                continue
            taken[key] = value
        self._remote_states.update(taken)
        return taken

    # ===================================================================
    # Pending ACKs
    # ===================================================================
    def add_pending(self, opt_id: int, cfg: dict):
        if opt_id in self._pending_remote_states:
            logger.warning(f"PRPStateManager: OPT-ID {opt_id} already pending, overwriting")
        self._pending_remote_states[opt_id] = cfg

    def ack_pending_remote_states(self, opt_id: int):
        if not self._ack_pending(opt_id):
            if opt_id == PRP_OPT_LOGOUT:
                return                  # the server's own logout (debug in _ack_pending); OPT 25 clears it
            logger.error(
                f"RPR: ACK-BufferError: OPT-ID({opt_id}) nicht gefunden in self._pending_remote_states.")
            logger.error("RPR:   self._pending_remote_states:")
            for k, val in self._pending_remote_states.items():
                logger.error(f"RPR:   {k}: {val}")
            return
        # _ack_pending took the states over and removed them (R66, KOORDINATION>PRP-66: a second call here logged
        # "ACK for unknown OPT-ID" after every acknowledged state, e.g. every logout, ID 25)

    def _ack_pending(self, opt_id: int):
        if opt_id not in self._pending_remote_states:
            if opt_id == PRP_OPT_LOGOUT:
                # the server ended our login itself (lock, password changed, bad signatures): nothing was pending
                logger.debug(f"PRPStateManager: logout from the server ({getattr(self._prp_root, 'uid', '-')})")
                return False
            logger.warning(f"PRPStateManager: ACK for unknown OPT-ID {opt_id} ({getattr(self._prp_root, 'uid', '-')})")
            return False
        cfg = self._pending_remote_states.pop(opt_id)
        self.update_remote(cfg)
        return True

    def del_pending(self, opt_id: int):
        self._pending_remote_states.pop(opt_id, None)

    @property
    def pending_states(self):
        return self._pending_remote_states

    # ===================================================================
    # State Encoding / Decoding
    # ===================================================================
    def encode_updates(self, updates: dict):
        """Serialisiert nur öffentliche States"""
        payload = bytearray()
        for key, value in updates.items():
            if key not in self._ordered_keys:
                continue
            if key in self._private_states:
                logger.warning(f"PRPStateManager: Versuch privaten State '{key}' zu senden – blockiert")
                continue

            key_id = self._ordered_keys.index(key)
            value_bytes = self._encode_value(key, value)
            if value_bytes is None:
                continue

            payload.append(key_id)
            payload.append(len(value_bytes))
            payload.extend(value_bytes)

        return bytes(payload)

    def decode_payload(self, payload: bytes):
        """Dekodiert State-Payload (Handshake oder OPT 26)"""
        i = 0
        updates = {}
        while i + 2 <= len(payload):
            key_id = payload[i]
            val_len = payload[i + 1]
            i += 2
            if i + val_len > len(payload):
                break

            if key_id >= len(self._ordered_keys):
                i += val_len
                continue

            key = self._ordered_keys[key_id]
            if key in self._private_states:
                logger.warning(f"PRPStateManager: Empfangen privater State '{key}' – ignoriert")
                i += val_len
                continue

            value_data = payload[i:i + val_len]
            value = self._decode_value(key, value_data)
            if value is not None:
                updates[key] = value

            i += val_len

        return updates

    @staticmethod
    def _encode_value(key: str, value):
        if key in ['cli_rem_mon', 'gui_rem_mon', 'cli_esc', 'login_ok', 'log_stream']:
            return bytes([1 if value else 0])
        if key in ('rem_mon_port', 'log_level', 'log_src'):
            return bytes([value & 0xFF])
        if key in ('batch_wait', 'log_wait'):
            return int(value).to_bytes(2, 'little')
        if key == 'batch_mode':
            modes = {'auto': 0, 'on': 1, 'off': 2}
            return bytes([modes.get(value, 0)])
        if key in ['rem_mon_incl', 'rem_mon_excl']:
            if not value:
                return b'\x00\x00'
            return '\x00'.join(value).encode('UTF-8', 'ignore') + b'\x00\x00'
        return None

    @staticmethod
    def _decode_value(key: str, data: bytes):
        if not data:
            return None
        if key in ['cli_rem_mon', 'gui_rem_mon', 'cli_esc', 'login_ok', 'log_stream']:
            return bool(data[0])
        if key in ('rem_mon_port', 'log_level', 'log_src'):
            return data[0]
        if key in ('batch_wait', 'log_wait'):
            return int.from_bytes(data, 'little')
        if key == 'batch_mode':
            modes = {0: 'auto', 1: 'on', 2: 'off'}
            return modes.get(data[0], 'auto')
        if key in ['rem_mon_incl', 'rem_mon_excl']:
            if len(data) < 2 or data[-2:] != b'\x00\x00':
                return []
            parts = data[:-2].split(b'\x00')
            return [p.decode('UTF-8', 'ignore') for p in parts if p]
        return None

    # ===================================================================
    # Helper
    # ===================================================================
    def is_private(self, key: str):
        return key in self._private_states

    def has_changed(self, updates: dict, key: str):
        return key in updates and updates[key] != self.get_own(key)

    # ===================================================================
    # API für PRP Protokoll handler
    # ===================================================================

    def rx_remote_state_update(self, payload: bytes):
        updates = self.decode_payload(payload)
        if not updates:
            self._tx_resp_remote_state_update(applied_updates=None)
            self._prp_root.handle_response(PRP_OPT_STATE_UPDATE)
            return

        # Prüfe Rechte + Validierung → sammle erlaubte
        applied_updates = {}
        changed = {}
        for key, value in updates.items():
            if not self.is_key_allowed(key, value):
                logger.info(f"PRP State: {key} abgelehnt (Rechte fehlen)")
                continue
            old = self.get_own(key)
            if self.set_own(key, value):
                applied_updates[key] = value
                if old != value:
                    changed[key] = value

        # Response mit tatsächlich übernommenen States. Nichts übernommen -> NACK,
        # sonst hielte der Client ein abgelehntes Update (leeres ACK) für angenommen.
        self._tx_resp_remote_state_update(applied_updates=applied_updates or None)

        # Aktionen ausführen (z. B. Monitor abort bei gui_rem_mon=False) - nur echte Änderungen
        self._response_state_update(changed)

        self._prp_root.handle_response(PRP_OPT_STATE_UPDATE)

    # == Response
    def _tx_resp_remote_state_update(self, applied_updates: dict = None):
        """Sendet Response mit den tatsächlich übernommenen States"""
        if applied_updates is None:
            # Fallback: Alles abgelehnt → NACK + leer
            data = PRP_NACK
        else:
            # Encode nur die übernommenen Keys (oder alle relevanten)
            data = self.encode_updates(applied_updates)
            if not data:
                data = PRP_ACK  # Leeres ACK wenn nichts geändert

        self._prp_root.prp_tx(
            opt_id=PRP_OPT_STATE_UPDATE,
            tx_flag=False,
            data=data,
            prio=True
        )

    def rx_resp_remote_state_update(self, payload: bytes):
        """Empfängt Response auf eigenes State-Update"""
        pending = self.pending_states.get(PRP_OPT_STATE_UPDATE, {})

        if len(payload) == 1:
            if payload == PRP_NACK:
                logger.warning(f"PRP: state update refused completely ({getattr(self._prp_root, 'uid', '-')})")
                # Pending behalten für Retry? Oder löschen?
                self.del_pending(PRP_OPT_STATE_UPDATE)  # Optional: löschen
                return

            if payload == PRP_ACK:
                logger.debug("PRP: state update accepted (no change needed)")
                # Alles übernommen → remote = pending
                self.update_remote(pending)
                self.del_pending(PRP_OPT_STATE_UPDATE)
                return

        # Vollständige Response: Parse die bestätigten States
        confirmed_states = self.decode_payload(payload)
        logger.debug(f"PRP: state update confirmed: {safe_value(confirmed_states, 200)}")

        # remote_states with the confirmed values; a subscription only as far as we asked for it (B2)
        self.update_remote_unasked(confirmed_states, asked=pending)

        if not pending:
            logger.debug("PRP: no pending update")
            return

        # Vergleich: Welche gesendeten States wurden übernommen?
        all_confirmed = True
        for key, sent_val in pending.items():
            recv_val = confirmed_states.get(key)
            if recv_val != sent_val:
                uid = getattr(self._prp_root, 'uid', '-')
                log_throttled(logger, logging.WARNING, ('prp_state_not_taken', str(uid), key),
                              f"PRP: state {key} not taken over (sent {safe_value(sent_val)}, "
                              f"confirmed {safe_value(recv_val)}) ({uid})")
                all_confirmed = False
            else:
                logger.debug(f"PRP: state {key} taken over")

        # Nur pending löschen, wenn alles bestätigt wurde
        if all_confirmed:
            logger.debug("PRP: all sent states confirmed, pending cleared")
        else:
            logger.debug("PRP: states partly taken over")
            # TODO Optional: Retry-Logik später

        self.del_pending(PRP_OPT_STATE_UPDATE)

    # == Response nach, erhalten eines Updates
    def _response_state_update(self, changed: dict):
        """ Aktionen für tatsächlich geänderte States (changed = neue Werte, bereits gesetzt) """
        # == Remote Monitor STOP: TX-Buffer löschen & ABORT senden
        if 'gui_rem_mon' in changed and not changed['gui_rem_mon']:
            self._prp_root.prp_remote_monitor.abort()
        # == Log-Stream an/aus
        if 'log_stream' in changed:
            if changed['log_stream']:
                self._prp_root.prp_log_stream.start()
            else:
                self._prp_root.prp_log_stream.stop()
        # == CLI-ESC Sync
        if 'cli_esc' in changed:
            self.set_remote('cli_esc', changed['cli_esc'])

    def recheck_rights(self, now=None) -> dict:
        """ P3/P4 (R43, Rechte-Fehlerjagd): a running subscription (remote monitor, CLI-ESC, log stream) is
        checked again every RIGHTS_RECHECK_S - a remote lock, a block or a lower level ends it, not only the
        next request. Cheap: nothing to do while none runs. """
        now = time.monotonic() if now is None else now
        if now < self._rights_next:
            return {}
        self._rights_next = now + RIGHTS_RECHECK_S
        if not any(self._own_states.get(key) is True for key in self._check_rights):
            return {}
        return self.drop_unallowed()

    def drop_unallowed(self):
        """ R34: after the other station's logout - switch off every subscription it may no longer have
        (right only with login). B-0318 fail-closed: an error in the rights check switches it off, too.
        Returns the keys switched off. """
        changed = {}
        for key in self._check_rights:
            if self._own_states.get(key) is not True:
                continue
            try:
                allowed = self.is_key_allowed(key, True)
            except Exception as ex:
                log_throttled(logger, logging.ERROR, ('prp_drop_unallowed', key),
                              f"PRPStateManager: rights check for '{key}' failed, switched off: {ex!r}")
                allowed = False
            if not allowed:
                self._own_states[key] = False
                changed[key] = False
        if changed:
            logger.info(f"PRP State: no longer allowed (logout, lock or rights), switched off {sorted(changed)} "
                        f"({getattr(self._prp_root, 'uid', '-')})")
            self._response_state_update(changed)
        return changed

    # ===================================================================
    # Rechte / Plausibilität
    # ===================================================================
    def is_key_allowed(self, key: str, value=True):
        """ Ausschalten ist immer erlaubt; Einschalten prüft Recht (und ggf. Login) der Gegenstation """
        if key not in self._check_rights or value is False:
            return True
        call = self._prp_root.to_call_str
        if key in self._needs_login and not self._prp_root.prp_auth.is_authenticated(call):
            return False
        return bool(self._prp_root.prp_rights.is_function_allowed(call, self._rights_fnc.get(key, key)))

    @staticmethod
    def _plausible(key: str, value):
        if key == 'log_level':
            return value in (10, 20, 30, 40, 50)
        if key == 'log_src':
            return 0 <= value <= 0xFF
        if key == 'log_wait':
            return 0 <= value <= 600
        return True
