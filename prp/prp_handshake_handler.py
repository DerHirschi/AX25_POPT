# prp/prp_handshake_handler.py
import logging
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_NO_CLI, VER
from cli.cliStationIdent import get_station_id_obj
from prp.prp_const import PRP_OPT_20, PRP_NACK

# PRIO 171 (user 29.12.): a handshake on its own only from a sysop station (the user CLI); a node, a BBS (BOX), a
# converse (link), MCAST or a station without CLI never sends one - also not with "yes" in the partner's UserDB entry
AUTO_HANDSHAKE_CLI = frozenset({CLI_TYP_SYSOP})
# purpose-bound exceptions for an automation that needs PRP on such a station (e.g. a BBS forward negotiation);
# a caller names its purpose, init_from_cli(..., purpose=...). None yet.
AUTO_HANDSHAKE_PURPOSES = frozenset()


class PRPHandshakeHandler:
    """
    Verantwortlich für den kompletten PRP-Handshake (OPT 20)
    inkl. Station-Identität und initialem State-Exchange.
    """

    def __init__(self, prp_root):
        self._prp_root      = prp_root
        self._state_manager = self._prp_root.prp_state_manager

        self._set_own_identy    = lambda val: self._state_manager.set_own('stat_identy', val)

        self._get_remote_identy = lambda:     self._state_manager.get_remote('stat_identy')
        self._set_remote_identy = lambda val: self._state_manager.set_remote('stat_identy', val)

        # Eigenen Stat Identy setzen
        self._set_own_identy(self.get_own_stat_identy())

        self._pending       = False  # Warte auf Response?
        self._pending_since = None
        self._done          = False  # B3: a valid identity was exchanged (answer or request of the peer)

    @property
    def is_pending(self):
        return self._pending

    @property
    def is_completed(self):
        """ B3 (R72 bug hunt, spec section 4): done after a valid answer or a valid request of the peer; a new
        attempt of ours does not end it while it runs (the peer's login would be refused 'no handshake' in
        between), only its timeout or NACK does """
        return getattr(self, '_done', False) is True and self._state_manager.get_remote('stat_identy') is not None

    def tasker(self):
        if not self._pending or self._pending_since is None:
            return
        timeout = self._prp_root.prp_rights.get_prp_handshake_timeout()
        if time.monotonic() - self._pending_since < timeout:
            return
        logger.warning(f"PRP: Handshake-Timeout nach {timeout}s – UID: {self._prp_root.uid}")
        self._attempt_failed()

    def _attempt_failed(self):
        """ our attempt ended without success (timeout, NACK) """
        self._pending = False
        self._pending_since = None
        self._done = False
        self._set_remote_identy(None)
        # B4 (R72 bug hunt): "no auto login after this handshake" belonged to this attempt only; left standing it
        # would silently skip the auto login of the next good handshake
        if getattr(self._prp_root, 'no_auto_login_once', False):
            self._prp_root.no_auto_login_once = False
        self._notify_gui()

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def initiate(self, short_format=False):
        """
        Startet den Handshake (CMD senden).
        Wird z. B. von CLI oder GUI aufgerufen.
        """
        own_identy = self.get_own_stat_identy()
        if not own_identy or not hasattr(own_identy, 'id_str'):
            logger.error("PRP Handshake: no own station identity available")
            return False

        logger.info(f"PRP: Initiere Handshake mit {self._prp_root.uid}")

        self._set_own_identy(own_identy)
        self._pending = True
        self._pending_since = time.monotonic()
        self._notify_gui()

        identy_bytes = str(own_identy.id_str).encode('ASCII', 'ignore')

        if short_format:
            self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=True, data=identy_bytes, prio=True)
            return True

        # Langes Format mit initialen States
        self._apply_cli_esc_option()
        states_bytes = self._state_manager.encode_updates(self._state_manager.own_public)
        data = identy_bytes + b'\x00' + states_bytes

        self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=True, data=data, prio=True)
        return True

    def handle_cmd(self, payload: bytes):
        """Empfängt Handshake-CMD (tx=True)"""
        # Globale Remote-Zugriff-Prüfung – vor allem anderen!
        if not self._prp_root.prp_rights.is_remote_access_allowed(self._prp_root.to_call_str):
            logger.info(f"PRP Handshake: Remote access globally disabled for {self._prp_root.to_call_str} – rejecting handshake")
            self._send_response(success=False)  # Sendet NACK
            return False

        if b'\x00' not in payload:
            return self._handle_short_format(payload)

        return self._handle_long_format(payload)

    def handle_resp(self, payload: bytes):
        """Empfängt Handshake-RESP (tx=False). Gibt True bei Erfolg zurück."""
        if not self._pending:
            # an answer we never asked for (or after our timeout) must not start auto_login (SECURITY>PRP-38 SOLL-3)
            log_throttled(logger, logging.WARNING, ('prp_hs_unasked', str(self._prp_root.uid)),
                          f"PRP: handshake answer without own request ignored - UID: {self._prp_root.uid}")
            return False
        if payload == PRP_NACK:
            logger.warning(f"PRP: Handshake abgelehnt von {self._prp_root.uid}")
            self._attempt_failed()
            return False

        # CORE-345 (audit PRP 3, prp.md 3.1): an answer is never answered - neither the short form (before: our short
        # answer went back) nor a broken one (before: F back). A broken answer ends our attempt as a NACK does
        if b'\x00' not in payload:
            success = self._handle_short_format(payload, is_response=True)
        else:
            success = self._handle_long_format(payload, is_response=True)
        if success:
            self._finish_handshake()
        else:
            self._attempt_failed()
        return success

    def _send_response(self, success: bool, short_format=False):
        """Sendet Handshake-Response"""
        if not success:
            self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=False, data=PRP_NACK, prio=True)
            return

        own_identy = self.get_own_stat_identy()
        if not own_identy or not hasattr(own_identy, 'id_str'):
            self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=False, data=PRP_NACK, prio=True)
            logger.warning(f"PRP Handshake: no own identity ({self._prp_root.uid})")
            return

        identy_bytes = str(own_identy.id_str).encode('ASCII', 'ignore')

        if short_format:
            self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=False, data=identy_bytes, prio=True)
            return

        self._apply_cli_esc_option()
        states_bytes = self._state_manager.encode_updates(self._state_manager.own_public)
        data = identy_bytes + b'\x00' + states_bytes
        self._prp_root.prp_tx(opt_id=PRP_OPT_20, tx_flag=False, data=data, prio=True)

    # ===================================================================
    # Interne Handler
    # ===================================================================
    def _handle_short_format(self, payload: bytes, is_response=False):
        """Altes Format: Nur Station-Identität. Bad identities come from outside: warnings throttled per uid
        (LOGS>PRP-7)."""
        try:
            identy_str = payload.decode('ASCII')
        except UnicodeDecodeError:
            log_throttled(logger, logging.WARNING, ('prp_hs_ascii', str(self._prp_root.uid)),
                          f"PRP Handshake: identity not ASCII ({self._prp_root.uid})")
            if not is_response:
                self._send_response(False)
            return False

        remote_identy = get_station_id_obj(identy_str)
        if remote_identy is None:
            log_throttled(logger, logging.WARNING, ('prp_hs_identity', str(self._prp_root.uid)),
                          f"PRP Handshake: invalid identity received ({self._prp_root.uid})")
            if not is_response:
                self._send_response(False)
            return False

        logger.info(f"PRP Handshake: {self._prp_root.uid} identity {remote_identy.software} {remote_identy.version}")
        self._set_remote_identy(remote_identy)
        self._done = True

        if not is_response:
            self._send_response(True, short_format=True)

        return True

    def _handle_long_format(self, payload: bytes, is_response=False):
        """Neues Format: Identität + States"""
        identy_part, states_part = payload.split(b'\x00', 1)

        try:
            identy_str = identy_part.decode('ASCII')
        except UnicodeDecodeError:
            log_throttled(logger, logging.WARNING, ('prp_hs_ascii', str(self._prp_root.uid)),
                          f"PRP Handshake: identity not ASCII ({self._prp_root.uid})")
            if not is_response:
                self._send_response(False)
            return False

        remote_identy = get_station_id_obj(identy_str)
        if remote_identy is None:
            log_throttled(logger, logging.WARNING, ('prp_hs_identity', str(self._prp_root.uid)),
                          f"PRP Handshake: invalid identity received ({self._prp_root.uid})")
            if not is_response:
                self._send_response(False)
            return False

        self._set_remote_identy(remote_identy)
        self._done = True
        logger.info(f"PRP Handshake: {self._prp_root.uid} identity {remote_identy.software} {remote_identy.version}")

        # States verarbeiten
        if states_part:
            updates = self._state_manager.decode_payload(states_part)
            if updates:
                # the peer's initial states: never one of our subscriptions switched on (B2, SOLL-2)
                updates = self._state_manager.update_remote_unasked(updates)
                logger.debug(f"PRP: initial remote states: {updates}")

        if not is_response:
            self._send_response(True)
            self._notify_gui()

        return True

    def _finish_handshake(self):
        self._pending = False
        self._pending_since = None
        self._notify_gui()
        self._prp_root.auto_login()

    def _apply_cli_esc_option(self):
        if self._prp_root.prp_rights.get_prp_cli_esc_always(self._prp_root.to_call_str):
            self._state_manager.set_own('cli_esc', True)

    def _notify_gui(self):
        """ handshake state changed: event for the user interface (S1 U6, CORE>PRP-3; the Tk adapter calls
        init_popt_remote(uid)). publish() never blocks and never raises. """
        ev = getattr(self._prp_root, 'ui_events', None)
        if ev is not None:
            ev.publish('prp', kind='init', uid=str(self._prp_root.uid))

    # ===================================================================
    # Helper
    # ===================================================================
    def get_own_stat_identy(self):
        """ Holt eigens Stat Identy Obj von CLI. GCV-77: a station without CLI (NO-CLI, the operator's terminal) has
        no identity of its own, so 'Handshake' did nothing there and an incoming handshake got a NACK. Handbook
        (PRP-Handshake senden): such stations never send on their own, but incoming handshakes are always answered
        and 'Handshake starten' always works - they speak as a PoPT terminal ({PoPT-<VER>-4}, UTF-8) """
        if not hasattr(self._prp_root.cli, 'get_own_stat_identy'):
            logger.error("PRP: CLI has no get_own_stat_identy")
            return None
        own = self._prp_root.cli.get_own_stat_identy()
        if own is None and self._cli_name() == CLI_TYP_NO_CLI:
            own = get_station_id_obj('{' + f'PoPT-{VER}-4' + '}')
        return own

    # ===================================================================
    # CLI-Integration
    # ===================================================================
    def _cli_name(self):
        """ the CLI type of the connection (cli_name), None if it cannot be read """
        try:
            name = getattr(self._prp_root.cli, 'cli_name', None)
        except Exception:       # noqa: BLE001 - no connection / CLI any more: no type, nothing is sent (fail-closed)
            return None
        return name if isinstance(name, str) else None

    def may_send_on_its_own(self, purpose: str = '') -> bool:
        """ PRIO 171: may this connection start a handshake by itself? A named purpose only if it is one of
        AUTO_HANDSHAKE_PURPOSES (an automation brings its own switch); else only the sysop CLI, and there the
        option (partner entry before the global one). Unreadable: no. The manual start (initiate) is not asked """
        if purpose:
            return purpose in AUTO_HANDSHAKE_PURPOSES
        if self._cli_name() not in AUTO_HANDSHAKE_CLI:
            return False
        return bool(self._prp_root.prp_rights.get_prp_handshake_always(self._prp_root.to_call_str))

    def init_from_cli(self, remote_identy, purpose: str = ''):
        """Wird von CLI aufgerufen, wenn Gegenstation identifiziert wurde"""
        if not self.may_send_on_its_own(purpose):
            # PRIO 171: off, or no sysop station (node, BBS, converse ...) - the incoming one is still answered
            logger.debug(f"PRP: no outgoing handshake to {self._prp_root.to_call_str} "
                         f"(CLI {self._cli_name()!r}, purpose {purpose!r})")
            return

        logger.info(f"PRP: handshake forced for {self._prp_root.to_call_str}")
        self._set_remote_identy(remote_identy)
        if not self.initiate(short_format=False):
            # B5 (R72 bug hunt): nothing sent (no own identity): the identity from the CLI alone is no handshake -
            # left set, is_completed would be True without any PRP exchange
            self._set_remote_identy(None)
        self._notify_gui()
