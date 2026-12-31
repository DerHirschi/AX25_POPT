"""
(P)oPT (R)emote (P)rotocol
"""
from UserDB.rights_manager import PRPRightsManager
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from .prp_admin.prpAdmin_handler import PRPAdminHandler
from .prp_auth_handler import PRPAuthHandler, stored_prp_hash
from .prp_cli_stream_handler import PRPCLIStreamHandler
from .prp_const import PRP_OPT_21, PRP_OPT_LOGIN_RESP, PRP_OPT_LOGOUT, PRP_OPT_STATE_UPDATE, \
    PRP_OPT_ESC_CLI, PRP_RM_RESP_LOGOUT, PRP_RM_RESP_LOGIN, PRP_TX_META_OPT_IDS, PRP_FLAG
from .prp_control_handler import PRPControlHandler
from .prp_handshake_handler import PRPHandshakeHandler
from .prp_l3.prp_tx_scheduler import PRPTxScheduler
from .prp_log_stream import PRPLogStream
from .prp_userdb_sync import PRPUserDBSync
from .prp_mon_decoder import PRPMonDecoder
from .prp_mon_ring import MonRing
from .prp_errors import PrpDecodeError
from .prp_protocol_handler import PRPProtocolHandler
from .prp_remote_monitor import PRPRemoteMonitor
from .prp_rx_processor import PRP_RX_Processor
from .prp_state_manager import PRPStateManager
from .prp_l3.prp_transport_layer import PRPTransportLayer
from .prp_tx_buffer import PrpTxBuffer


class PRPremote:
    def __init__(self, port_handler,
                 prp_config:dict,
                 connection=None,
                 transport_adapter=None):
        # == Port Handler
        self._port_handler = port_handler

        # == Connection
        self._connection   = connection
        self._stream_warned = False

        # == PRP-Config
        try:
            self._uid         = prp_config['uid']
            self._remote_uid  = prp_config['remote_uid']
            self._to_call_str = prp_config['to_call_str']
            conn_typ          = prp_config['conn_typ']
        except KeyError:
            logger.error(f"PRP: Init Error (KeyError PRP-Config): {prp_config}")
            raise KeyError

        # ===================================================================
        # == Rechte
        self._rights         = PRPRightsManager(port_handler, prp_root=self)
        # Vom Admin-Fenster gewählte Monitor-Einstellungen (Port, Filter, Batch). Die Seitenleiste
        # schickt sie beim Starten mit, sonst lief der Monitor immer mit dem alten Port weiter.
        self.rem_mon_wish    = {}

        # ===================================================================
        # ======== PRP-Classes
        # == State Manager
        self._state_manager  = PRPStateManager(self)
        # == Handshake
        self._handshake      = PRPHandshakeHandler(self)
        # == Auth
        self._prp_auth       = PRPAuthHandler(self)
        # == TX Buffer
        self._tx_buffer      = PrpTxBuffer()
        self._tx_buffer.gate = lambda: self.stream_ok(warn=False)
        # KOORDINATION>PRP-36: every PRP frame passes the BINARY gate. The gate asks quietly: it runs on every
        # I-frame of a plain text session too (69af72cd); the buffer warns only when it holds back PRP data
        # == RX Processor
        self._rx_processor   = PRP_RX_Processor(self)
        # == Transport Layer (L3, EXPERIMENTELL): auf AX.25-L2 aus (L2 sichert bereits, W8).
        # Der Scheduler entsteht erst, wenn der Verbindungstyp L3 wirklich nutzt (B9).
        self._transport      = PRPTransportLayer(self, adapter=transport_adapter)
        self._tx_scheduler   = None
        # == CLI-ESC
        self._cli_esc        = PRPCLIStreamHandler(self)
        # == PRP-Admin
        self._prp_admin      = PRPAdminHandler(self)
        # == Protocol
        self._protocol       = PRPProtocolHandler(self)
        # == Control
        self._prp_control    = PRPControlHandler(self)
        # == Remote Monitor
        self._remote_monitor = PRPRemoteMonitor(self)
        # == Log-Stream (OPT 28)
        self._log_stream     = PRPLogStream(self)
        # == User-DB-Sync (OPT 29, PRIO 91 S3e)
        self._userdb_sync    = PRPUserDBSync(self)
        # == Remote-Monitor: PRP der Gegenstation mitlesbar (Phase 3a), Zustand je Verbindung
        self._prp_mon_decoder = PRPMonDecoder()
        self._mon_ring       = MonRing()     # R56 2b: the window reads it (prp.mon_lines)
        self.no_auto_login_once = False      # R56 2b: prp.chan_handshake - no login after that handshake

        # ===================================================================
        # Helper TX-Buffer
        self.is_tx_buffer             = lambda: self._tx_buffer.is_tx_buffer
        self.has_user_tx              = lambda: self._tx_buffer.has_user_data   # disconnect: still to send
        self.tx_pending_bytes         = lambda: self._tx_buffer.pending_bytes
        self.is_prp_opt_id_in_tx_buff = lambda opt_id: self._tx_buffer.is_prp_opt_id_in_tx_buff(opt_id)

        # ===================================================================
        # Set Transport Typ
        self._transport.set_conn_type(conn_typ)
        # = Helper
        self._use_transporter = lambda : self._transport.use_transporter
        if self._use_transporter():
            self._tx_scheduler = PRPTxScheduler(self)


    def stream_ok(self, warn: bool = True) -> bool:
        """ PRP needs an 8-bit transparent stream. A Telnet session gives one only with TRANSMIT-BINARY in both
        directions (RFC 856, KOORDINATION>TELNET-23, telnet_login.md 2.2): without it no PRP is sent and an
        incoming PRP frame is not answered (its bytes go to the CLI as text). Every other port: True. """
        port = getattr(getattr(self, '_connection', None), 'own_port', None)
        check = getattr(port, 'prp_transparent', None)
        if not callable(check):
            return True
        try:
            ok = bool(check(self._to_call_str))
        except Exception as ex:
            # called for every frame in and out, so a check that keeps failing must not flood the log
            log_throttled(logger, logging.WARNING, ('prp_binary_check', str(getattr(self, '_uid', '?'))),
                          f"PRP [{getattr(self, '_uid', '?')}]: Telnet BINARY check failed: {ex}")
            ok = False          # fail closed: no PRP on a stream that may not be transparent
        if not ok and warn and not getattr(self, '_stream_warned', False):
            self._stream_warned = True
            logger.warning(f"PRP [{getattr(self, '_uid', '?')}]: Telnet session without BINARY: PRP not possible")
        return ok

    @property
    def to_call_str(self):
        return self._to_call_str

    @property
    def uid(self):
        return self._uid

    @property
    def port_handler(self):
        return self._port_handler

    @property
    def connection(self):
        return self._connection

    @property
    def cli(self):
        if not hasattr(self._connection, 'cli'):
            return None
        return self._connection.cli

    @property
    def ui_events(self):
        """ S1 (CORE>PRP-2/-3): the core's UI event bus (core/ui_port) or None (no core, tests); PRP never calls
        the GUI directly """
        return getattr(self._port_handler, 'ui_events', None)

    # ==== Rechte
    @property
    def prp_rights(self):
        """ Rechte-Manager mit PRP-Zugriff(PRP-Auth) """
        return self._rights

    # ==== PRP Classes
    @property
    def prp_tx_buffer(self):
        return self._tx_buffer

    @property
    def prp_rx_processor(self):
        return self._rx_processor

    @property
    def prp_protocol(self):
        return self._protocol

    @property
    def prp_transport(self):
        return self._transport

    #@property
    #def prp_transport_adapter(self):
    #    return self._transport_adapter

    @property
    def prp_tx_scheduler(self):
        return self._tx_scheduler

    @property
    def prp_remote_monitor(self):
        return self._remote_monitor

    @property
    def prp_state_manager(self):
        return self._state_manager

    @property
    def prp_handshake(self):
        return self._handshake

    @property
    def prp_auth(self):
        return self._prp_auth

    @property
    def prp_control(self):
        return self._prp_control

    @property
    def prp_cli_esc(self):
        return self._cli_esc

    @property
    def prp_log_stream(self):
        return self._log_stream

    @property
    def prp_userdb_sync(self):
        return self._userdb_sync

    @property
    def prp_admin(self):
        return self._prp_admin

    def close(self):
        """ Connection cleanup (conn_cleanup): release what outlives the link. Never raises. """
        try:
            # R42 hunt (KOORDINATION 22.12.): RESTART_POPT etc. wait for their answer to get through; the link
            # ended first -> not done, logged (before: kept silently, nothing said why no restart came)
            self._prp_admin.drop_deferred('link closed')
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: dropping the planned admin actions failed: {ex!r}", exc_info=True)
        try:
            self._log_stream.close()
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: closing the log stream failed: {ex!r}", exc_info=True)
        try:
            self._userdb_sync.close()
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: closing the user DB sync failed: {ex!r}", exc_info=True)
        try:
            self._remote_monitor.close()
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: closing the remote monitor failed: {ex!r}", exc_info=True)
        client = getattr(self, '_prp_admin_client', None)     # set by get_admin_client (admin window)
        if client is not None:
            try:
                client.link_closed()
            except Exception as ex:
                logger.warning(f"PRP [{self._uid}]: ending the admin jobs failed: {ex!r}", exc_info=True)
        try:
            self._prp_admin.close_shell('link')     # PRIO 104: link gone, the shell ends
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: closing the shell failed: {ex!r}", exc_info=True)
        closed = getattr(getattr(self, '_prp_auth', None), 'link_closed', None)
        if callable(closed):
            closed()                                # L4: the open challenge goes back at once (never raises)

    def end_streams(self):
        """ Disconnect requested (conn_disco): end the subscriptions served on this link (remote monitor,
        log stream), drop the admin answers not yet queued and the stream queue, so the DISC does not wait for stream data that keeps coming.
        User text (prio queue, CLI-ESC) is still sent. Final like close(). Never raises. """
        dropped = 0
        try:
            # admin answers in parts (v2) too: the server would queue the next part every task and the DISC
            # waited for the whole rest (R42 hunt, L4 radio model: 7 parts, about 300 s at 1200 Bd)
            self._prp_admin.abort_responses()
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: dropping the admin answers failed: {ex!r}", exc_info=True)
        try:
            dropped = self._tx_buffer.drop_stream()
        except Exception as ex:
            logger.warning(f"PRP [{self._uid}]: dropping the stream queue failed: {ex!r}", exc_info=True)
        self.close()
        if dropped:
            logger.info(f"PRP [{self._uid}]: disconnect requested, {dropped} stream bytes dropped")
        return dropped

    # ===================================================================
    # == Tasker (ax25Conn)
    # ===================================================================
    def tasker(self):
        """ Called fm ax25Conn (Port-Thread) - Fehler werden geloggt, nie weitergereicht """
        try:
            return self._tasker()
        except Exception as ex:
            logger.exception(f"PRP Tasker [{self._uid}]: {ex}")
            return False

    def recheck_rights(self):
        """ B1: the connection calls it while the tasker stands (link, file transfer, forward, pipe) - a remote
        lock or a loss of rights ends the subscriptions then too. Never raises (fail closed in _recheck_rights)
        R73 (DEV-PRP): a running shell is held to its limits here too - before, they were checked only in the
        tasker, so a shell outlived its session time, switching off and a revoked right while the tasker stood """
        self._recheck_rights()
        limits = getattr(getattr(self, '_prp_admin', None), 'shell_limits', None)
        if callable(limits):
            try:
                limits()
            except Exception as ex:     # shell_limits never raises; if it does, the shell ends
                log_throttled(logger, logging.ERROR, ('prp_shell_limits', self._uid),
                              f"PRP [{self._uid}]: shell limits not checked: {ex!r}, shell ends")
                self._prp_admin.close_shell('error')

    def _recheck_rights(self):
        """ P3/P4: running subscriptions against lock and rights again. B-0318: if the check fails, they end. """
        try:
            self._state_manager.recheck_rights()
        except Exception as ex:     # fail-closed: switch the subscriptions off rather than let them run on
            log_throttled(logger, logging.ERROR, ('prp_recheck', self._uid),
                          f"PRP [{self._uid}]: rights recheck failed, subscriptions switched off: {ex!r}")
            own = getattr(self._state_manager, 'own', None)
            for key in ('gui_rem_mon', 'cli_rem_mon', 'cli_esc', 'log_stream'):
                if isinstance(own, dict) and own.get(key) is True:
                    own[key] = False

    def _auth_task(self):
        """ our own login request ends after its time limit (prp_auth_handler.LOGIN_WAIT_S) """
        auth = getattr(self, '_prp_auth', None)
        task = getattr(auth, 'task', None)
        if not callable(task):
            return
        try:
            task()
        except Exception as ex:     # never stop the PRP tasker; the login then ends with the next ACK/NACK
            log_throttled(logger, logging.WARNING, ('prp_auth_task', self._uid),
                          f"PRP [{self._uid}]: login time limit check failed: {ex!r}")

    def _tasker(self):
        self._handshake.tasker()
        self._recheck_rights()
        self._auth_task()
        self._remote_monitor.task()
        self._log_stream.task()
        self._userdb_sync.task()
        self._prp_admin.task()
        self._poll_admin_client()
        # == PRP L3
        if self._use_transporter():
            self._transport.tasker()
            if self._tx_scheduler is not None:
                self._tx_scheduler.tasker()
            #self._transport_adapter.tasker()
        return True

    def _poll_admin_client(self):
        """ R56 (KOORDINATION>PRP-58): the admin client of this link (if a window made one) runs its progress,
        timeouts and finished jobs here in the PRP tasker; the window reads them through the facade
        (prp/prp_ui_port_admin.py). Its on_done callbacks run here too (facade jobs have none). """
        client = getattr(self, '_prp_admin_client', None)
        if client is None:
            return
        try:
            client.poll()
        except Exception as ex:     # a broken client must not stop the PRP tasker
            log_throttled(logger, logging.WARNING, ('prp_admin_client_poll', self._uid),
                          f"PRP [{self._uid}]: admin client poll failed: {ex!r}")

    # ===================================================================
    # == Response Handler
    # ===================================================================
    def handle_response(self, opt_id: int, resp_ok=True):
        """ Lokaler Response Handler / Bei erhalten eines RESP Paketes, nach ACK """
        uid = self._uid

        # ==== Opt bezogener RESP
        # == Handshake
        #if opt_id == PRP_OPT_20:
        #    # if resp_ok:
        #    self._gui_resp_handshake()  # Jetzt erst nach ACK

        # == Login
        if opt_id == PRP_OPT_LOGIN_RESP:
            if resp_ok:
                self._port_handler.handle_prp_response(PRP_RM_RESP_LOGIN, uid)
                return
            self._port_handler.handle_prp_response(PRP_RM_RESP_LOGOUT, uid)
            return

        # == Logout
        elif opt_id == PRP_OPT_LOGOUT:
            self._port_handler.handle_prp_response(PRP_RM_RESP_LOGOUT, uid)
            return
        #################################
        # Globaler RESP für Remote Monitor
        self._port_handler.handle_prp_response('', uid)

    # ===================================================================
    # == PRP I/O - TX/RX
    # ===================================================================
    # == L3
    def prp_tx_l3_handshake(self):
        self._transport.send_l3_handshake()

    def prp_tx_reliable(self, opt_id: int, tx_flag: bool, data: bytes, prio=False, pac_size=None):
        """ PRP Frame encode ohne len und weiter an prp._transport """
        # Wenn L3-Transport für diese OPT-ID nicht aktiv, direkt als L4 senden
        if not self._transport.is_transport_enabled(opt_id):
            return self.prp_tx(opt_id, tx_flag, data, prio=prio)

        frame = self._protocol.encode_frame(opt_id,
                                            tx_flag,
                                            data,
                                            True,     # B8: L3 komprimiert wie L4
                                            True,
                                            True)
        if not frame:
            logger.error(f"PRP prp_tx_reliable: No Frame Decoded")
            if opt_id in PRP_TX_META_OPT_IDS:
                self._rx_processor.clear_last_pack_meta()
            return None
        """
        # TODO: L3 Abort Frame Handling / Rücksetzen des Seq Zählers
        abort = (opt_id == PRP_OPT_21 and not tx_flag)
        if abort:
            self._tx_buffer.write_to_buffer((opt_id, frame), prio=prio, is_abort_frame=abort)
            return None
        """

        return self._transport.send_reliable(opt_id=opt_id,
                                             data=frame,
                                             prio=prio,
                                             callback=None,
                                             pac_size=pac_size)

    # == L3 TX
    def prp_tx_l3(self, l3_opt_id: int, l3_frame: bytes, prio=True):
        if not self.stream_ok():
            return False
        if not l3_frame:
            logger.error("PRP: prp_tx_l3 encode_l3_frame: no frame")
            return False

        return self._tx_buffer.write_to_buffer((l3_opt_id, l3_frame), prio=prio)

    def prp_tx_l3_ctrl(self, l3_opt_id: int, l3_frame: bytes, prio=True):
        if not self.stream_ok():
            return False
        if not l3_frame:
            logger.error("PRP: prp_tx_l3 encode_l3_frame: no frame")
            return False

        return self._tx_buffer.insert_to_buffer((l3_opt_id, l3_frame), prio=prio)

    # == L4
    def prp_tx(self, opt_id: int, tx_flag: bool, data: bytes,
               prio=False, compress=True, send_uncompressed=True):
        if not self.stream_ok():
            return False
        frame = self._protocol.encode_frame(opt_id, tx_flag, data, compress, send_uncompressed)
        if not frame:
            if opt_id in PRP_TX_META_OPT_IDS:
                self._rx_processor.clear_last_pack_meta()
            return False

        abort = (opt_id == PRP_OPT_21 and not tx_flag)
        self._tx_buffer.write_to_buffer((opt_id, frame), prio=prio, is_abort_frame=abort)
        return True

    def prp_rx(self, data: bytes):
        """
        Eingehende Daten vom AX25-Layer.
        Leitet einfach an den RX-Processor weiter.
        Telnet ohne BINARY: kein PRP, die Bytes gehen unverändert an die CLI.
        """
        # every received byte passes here: the warning only for a PRP frame start, a plain text session is the
        # normal case on Telnet and must not log once per login
        if not self.stream_ok(warn=PRP_FLAG in bytes(data or b'')):
            return data
        try:
            return self._rx_processor.process(data)
        except PrpDecodeError:
            return b''
        except Exception as ex:  # Läuft im Port-Thread: ein PRP-Fehler darf den Port nie beenden
            logger.exception(f"PRP RX [{self._uid}]: unerwarteter Fehler, Daten verworfen: {ex}")
            return b''

    # ====== Processing PRP-Frame
    def prp_mon_feed(self, mon_conf: dict):
        """ Remote-Monitor-Frame: PRP-Inhalte zusammensetzen (conf['prp_mon']) """
        try:
            self._prp_mon_decoder.feed(mon_conf)
        except Exception as e:  # Monitor darf die Verbindung nie stören
            logger.warning(f"PRP-Mon decoder: {e}")
        self._mon_ring.append(mon_conf)

    @property
    def mon_ring(self):
        return self._mon_ring

    def prp_rx_process(self, frame: bytes):
        """
        Wird vom RX_Processor aufgerufen, sobald ein vollständiges Frame extrahiert wurde.
        """
        try:
            return self._protocol.decode_and_dispatch(frame)
        except PrpDecodeError:
            raise
        except (TypeError, ValueError, OSError, AttributeError) as e:
            logger.error(f"Unexpected error in protocol handler: {e}")
            raise

    # ===================================================================
    # ====== Remote Monitor Stream - OPT 0 - 19
    # ===================================================================
    def wants_remote_monitor(self) -> bool:
        """ N174 R2: the core fills its remote monitor buffer only while one connection says True here """
        return bool(self._state_manager.get_own('cli_rem_mon') or self._state_manager.get_own('gui_rem_mon'))

    def remote_monitor_update(self, ax25frame_conf: dict):
        """ Called fm port_handler > connection.update_monitor() """
        if not self.wants_remote_monitor():
            return

        self._remote_monitor.update(ax25frame_conf)

    # ===================================================================
    # ====== CTL CMD's - OPT 20 - 63
    # ===================================================================
    # == OPT-ID 20 - Handshake
    def init_prp_handshake(self, remote_identy, purpose: str = ''):
        """ Bekommt Station Identy Objekt von CLI; PRIO 171: sends only from a sysop station or for a named
        purpose (prp_handshake_handler.AUTO_HANDSHAKE_PURPOSES) """
        if not self.stream_ok():
            return
        self._handshake.init_from_cli(remote_identy, purpose=purpose)

    def manual_handshake(self, short_format=False):
        """Startet den PRP-Handshake manuell aus der GUI."""
        if not self.stream_ok():
            return False
        return self._handshake.initiate(short_format=short_format)

    @property
    def is_handshake(self):
        return self._handshake.is_completed

    @property
    def is_handshake_pending(self):
        return self._handshake.is_pending

    # ===================================================================
    # == OPT-ID 21 - Abort
    # CLI Abort
    def cli_abort(self):
        if not self.is_handshake:
            return False

        # == Prüfe ob CLI-ESC Pakte im TX-Buffer sind
        if not self._tx_buffer.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI):
            return False
        # == Sende ABORT-RESP Frame
        self._prp_control.send_cli_esc_abort_request()
        return True

    # ===================================================================
    # == OPT-ID 22 - Disconnect CMD
    def cmd_disco(self):
        """ TX Start Disco CMD """
        if not self.is_handshake:
            return
        self._prp_control.send_disconnect()
        # self.prp_tx(opt_id=PRP_OPT_DISCO, tx_flag=True, data=b'', prio=True)

    # ===================================================================
    # == OPT-ID 23/24 -Login Stuff
    def cmd_login_request(self, password=''):
        """Client fordert Login-Challenge an"""
        if not self.is_handshake:
            logger.warning("PRP Auth: Login-Request ohne Handshake")
            return False
        # N169: without a typed password the stored PRP secret (H only) - the auth handler answers with it
        use_secret = not password and stored_prp_hash(self._rights, self._to_call_str) is not None
        if not password and not use_secret:
            self._no_prp_secret()
            return False
        if self._call_unproven():
            # SECURITY>PRP-61 KANN 2: auto_login never gets here on such a link, so this is the user's own
            # login - it stays possible, but the user should know whom the login response goes to
            logger.warning(f"PRP Auth: login to {self._to_call_str} by hand, its call is only claimed on this "
                           f"link, not proven - UID: {getattr(self, 'uid', '-')}")
        return bool(self._prp_auth.request_login(None if use_secret else password))

    def _call_unproven(self) -> bool:
        """ the peer's call is only claimed on this link (core.routing.local_link.call_unproven, fail closed) """
        try:
            from core.routing.local_link import call_unproven
            conn = getattr(self, '_connection', None)
            if conn is None:        # SECURITY>PRP-60 KANN 1: no connection, nothing proven
                return True
            return call_unproven(conn) is not False
        except Exception as ex:     # fail closed (B-0318): unknown = unproven
            log_throttled(logger, logging.ERROR, ('prp_call_unproven', type(ex).__name__),
                          f"PRP Auth: call proof unknown, no auto login: {ex!r}")
            return True

    def auto_login(self):
        """Automatischer PRP-Login nach erfolgreichem ausgehendem Handshake."""
        if not self.is_handshake:
            return False
        if getattr(self, 'no_auto_login_once', False):        # getattr: instances built without __init__
            # the side bar's handshake of a link the station list does not take (prp.chan_handshake,
            # SECURITY condition 25.12.): the handshake only, a login is the user's own step
            self.no_auto_login_once = False
            return False
        # R66 bug hunt: our login there (remote login_ok), not the peer's login here (own login_ok): a peer
        # that logged in here first must not keep us from logging in there
        try:
            logged_in = self._state_manager.get_remote('login_ok')
        except Exception as ex:     # fail closed (SECURITY>PRP-59 KANN): unknown state = no auto login, quietly
            log_throttled(logger, logging.ERROR, ('prp_auto_login_state', getattr(self, '_uid', '-')),
                          f"PRP Auth: login state unreadable, no auto login: {ex!r}")
            return False
        if logged_in:
            return False
        if not self._rights.get_prp_auto_login(self._to_call_str):
            return False
        if self._call_unproven():
            # KOORDINATION-379 (Security SOLL): the call is only claimed (alias, 'reconnected to', guest): our
            # login response to its password could be guessed offline - no auto login, a manual one stays
            if not getattr(self, '_unproven_logged', False):
                self._unproven_logged = True
                logger.warning(f"PRP Auth: no auto login to {self._to_call_str}, its call is not proven on this "
                               f"link (manual login possible) - UID: {getattr(self, 'uid', '-')}")
            return False
        if PRP_OPT_LOGIN_RESP in self._state_manager.pending_states:
            return False
        if stored_prp_hash(self._rights, self._to_call_str) is None:
            self._no_prp_secret()
            return False
        self.cmd_login_request()
        return True

    def _no_prp_secret(self):
        """ no PRP secret for the peer: no login (R68, SECURITY>PRP-62 SOLL 2). The SYS password of the peer
        (sys_pw) is no PRP secret any more - its H in a login response could be guessed offline by the other end.
        One throttled line per call, with the way to set it; never a password. """
        call = self._to_call_str
        try:
            has_sys = bool(self._rights.get_sys_password(call))
        except Exception:           # only for the wording of the hint; the login stays off either way
            has_sys = False
        reason = 'only a SYS password, no longer used for PRP' if has_sys else 'none stored'
        log_throttled(logger, logging.WARNING, ('prp_no_secret', call),
                      f"PRP Auth: no PRP password for {call} ({reason}), no PRP login - set it: "
                      f"--set-password {call} --for prp")

    # ===================================================================
    # == OPT-ID 25 - Logout Stuff
    def cmd_logout(self):
        """ Client sendet Logout """
        if not self.is_handshake:
            return
        self._prp_auth.initiate_logout()

    # ===================================================================
    # == OPT-ID 26 - States Update via Remote / By Grok AI
    def send_remote_state_update(self, state_updates: dict, expect=None):
        # send_remote_state_update({'batch_mode': 'off', 'cli_esc': True})
        # expect {key: the remote value a GUI showed}: another value now -> nothing sent (GCV-38)
        if not self.is_handshake:
            return False
        if any(self._state_manager.get_remote(k) != v for k, v in dict(expect or {}).items()):
            logger.info(f"PRP: {self._uid}: state update not sent, the remote state changed since it was shown")
            return False

        # update abgleichen mit _remote_states was sich geändert hat
        update_to_send = {}
        for k, v in state_updates.items():
            if self._state_manager.get_remote(k) != v:
                update_to_send[k] = v
        # Keine Updates?
        if not update_to_send:
            return False

        # Logger
        logger.debug(f"PRP: Sende State Update: {self._uid}")
        for k, v in update_to_send.items():
            logger.debug(f"PRP: {k}:{v}")

        # Pending für ACK
        self._state_manager.add_pending(PRP_OPT_STATE_UPDATE, update_to_send)

        bin_payload = self._state_manager.encode_updates(update_to_send)
        if not bin_payload:
            return False

        return self.prp_tx(
            opt_id=PRP_OPT_STATE_UPDATE,
            tx_flag=True,
            data=bin_payload,
            prio=True,
            compress=True
        )

    # ===================================================================
    # == OPT-ID 27 - PRP-Admin

    # ===================================================================
    # == OPT-ID 62 - PRP CLI-ESC I/O -
    def prp_tx_esc_cli(self, payload: bytes):
        """ Sende CLI Escape - AX25Conn.send_data() """
        if not self.is_handshake:
            return False
        if not self._state_manager.own.get('cli_esc', False):
            return False

        if not self._rights.get_prp_cli_esc_always(self._to_call_str):
            if not self._rights.is_function_allowed(self._to_call_str, 'cli_esc'):
                return False
        # Reihenfolge der CLI-Ausgabe wahren: CLI-ESC läuft über die Prio-Queue und würde
        # sonst an noch wartender Raw-CLI vorbeiziehen -> dann ebenfalls raw senden.
        if self._raw_cli_waiting():
            return False

        return self._cli_esc.send_cli_data(payload)

    # ===================================================================
    # ==== TX-Status / Stream-Steuerung (Phase 2)
    # ===================================================================
    def _raw_cli_waiting(self):
        raw_buf = getattr(self._connection, 'tx_buf_rawData', None)
        return bool(raw_buf is not None and not raw_buf.is_empty)

    def can_send_stream(self):
        """ Stream-Erzeuger (Remote-Monitor, Log-Stream) dürfen neue Daten einreihen """
        return self._tx_buffer.can_send_stream(raw_waiting=self._raw_cli_waiting())

    def get_stream_frame_budget(self):
        """ Max. Größe eines Stream-Frames: ein L2-Sendefenster (PacLen × MaxFrame) """
        conn = self._connection
        try:
            return max(64, int(conn.get_PacLen) * int(conn.get_MaxPac))
        except (AttributeError, TypeError, ValueError):
            return 256

    def get_tx_stats(self):
        """ Momentaufnahme der TX-Puffer für die GUI """
        stats = self._tx_buffer.get_stats()
        raw_buf = getattr(self._connection, 'tx_buf_rawData', None)
        stats['raw_cli_bytes'] = raw_buf.length if raw_buf is not None else 0
        return stats

    # CLI-ESC Status Meldungen für gui.QSO
    def get_cli_esc_sender_status(self):
        """
        TX.
        Gibt den Status eines gesendeten CLI-ESC-Frames zurück, falls vorhanden.
        """
        return self._cli_esc.get_sender_status()

    # ===================================================================
    # ==== Public State I/O API
    # ===================================================================
    # == Own States
    @property
    def get_own_states(self):
        return dict(self._state_manager.own)

    def set_own_state(self, state_key: str, value):
        return self._state_manager.set_own(state_key, value)

    def update_own_states(self, state_cfg: dict):
        """
        Validator für GUI Parameter
        by Grok-AI
        Updated mehrere _own_states auf einmal aus einem Dict.
        Validiert jeden Eintrag (Key, Typ, Wert) vor dem Setzen.
        Bei einem einzigen Fehler wird KEINE Änderung vorgenommen.

        Beispiel:
            self.update_own_states({
                'gui_rem_mon': True,
                'rem_mon_port': 5,
                'batch_mode': 'off',
                'rem_mon_incl': ['DB0LJ', 'DL1ABC']
            })

        Rückgabe: True = alles erfolgreich gesetzt, False = mind. ein Fehler
        """
        return self._state_manager.update_own(state_cfg)

    # == Remote States
    @property
    def get_rem_states(self):
        return dict(self._state_manager.remote)

    def get_rem_state_by_key(self, state_key: str):
        if not state_key in self._state_manager.remote:
            return None
        return self._state_manager.get_remote(state_key)
