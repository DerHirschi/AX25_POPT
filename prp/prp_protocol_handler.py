import logging
import time

from ax25.ax25Error import AX25DecodingERROR
from ax25.ax25_l2.ax25dec_enc import bytearray2hexstr, AX25Frame
from cfg.log_helpers import fmt_hex, log_throttled
from cfg.logger_config import logger
from fnc.crc_fnc import crc16_ccitt
from fnc.lzhuf import LZHUF_Comp, LzhufError, LzhufTimeout, MAX_OUT_PRP
from prp.prp_const import PRP_FESC, PRP_FEND, PRP_FESC_TFESC, PRP_FESC_TFEND, PRP_FLAG, PRP_OPT_20, PRP_OPT_21, \
    PRP_OPT_DISCO, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP, PRP_OPT_LOGOUT, PRP_OPT_STATE_UPDATE, PRP_OPT_ESC_CLI, \
    PRP_OPT_PRP_BATCH, PRP_DONT_ACK, PRP_NACK, PRP_BATCH_MAX_PAY, PRP_BATCH_MIN_PACK, \
    PRP_OPT_PRP_ADMIN, PRP_TX_META_OPT_IDS, PRP_OPT_LOG_STREAM, PRP_OPT_USERDB_SYNC, PRP_FRAME_OVERHEAD, PRP_ESC_MIN_GAIN
from prp.prp_dec_fnc import pack_6bit_int_and_bool, unpack_6bit_int_and_bool, unpack_time_hms_to_datetime
from prp.prp_errors import PrpDecodeError
from prp.prp_rx_budget import RxBudget, BatchBudget


def _log_unknown_opt(uid, opt_id):
    """ An OPT-ID without a handler (a newer PoPT on the other side): one WARNING per (remote, OPT-ID) and
    minute instead of two lines for every frame (logscan r42-6fdf, LOGS>KOORDINATION-82). """
    log_throttled(logger, logging.WARNING, ('prp_unknown_opt', uid, opt_id),
                  f"PRP: Unknown OPT-ID({opt_id}) from {uid} - possibly an older PoPT version here or there",
                  stacklevel=3)


class PRPProtocolHandler:
    """
    Verantwortlich für:
    - Encoding und Decoding von PRP-Frames
    - Dispatching aller Control-Commands (OPT 20–63)
    - ACK/NACK-Handling
    """

    def __init__(self, prp_root):
        """
        :param prp_root: Referenz auf PRPremote-Instanz (für Zugriff auf prp_rx_process, Status-Meldungen etc.)
        """
        self._prp_root       = prp_root
        self._rx_process     = prp_root.prp_rx_processor
        self._state_manager  = prp_root.prp_state_manager
        self._prp_tx_buffer  = prp_root.prp_tx_buffer
        self._prp_handshake  = prp_root.prp_handshake
        self._prp_auth       = prp_root.prp_auth
        self._cli_esc        = prp_root.prp_cli_esc
        self._prp_admin      = prp_root.prp_admin
        self._transport      = prp_root.prp_transport
        # Geschätzte Kompressionsrate (roh/komprimiert) der Batch-Frames, wird laufend nachgeführt
        self._batch_ratio    = 2.0
        # LZHUF unpack budget per batch and, before the login, per connection (SECURITY>PRP-35)
        self._rx_budget      = RxBudget()

        # Command Dispatch
        self._handler_map = {
            PRP_OPT_20:             self._handle_handshake,
            PRP_OPT_21:             self._handle_abort,
            PRP_OPT_DISCO:          self._handle_disco,
            PRP_OPT_LOGIN_REQ:      self._handle_login_req,
            PRP_OPT_LOGIN_RESP:     self._handle_login_resp,
            PRP_OPT_LOGOUT:         self._handle_logout,
            PRP_OPT_STATE_UPDATE:   self._handle_state_update,
            PRP_OPT_PRP_ADMIN:      self._handle_prp_admin,
            PRP_OPT_LOG_STREAM:     self._handle_log_stream,
            PRP_OPT_USERDB_SYNC:    self._handle_userdb_sync,
            PRP_OPT_ESC_CLI:        self._handle_cli_esc,
            PRP_OPT_PRP_BATCH:      self._handle_batch,
        }

    # ===================================================================
    # Encoding
    # ===================================================================
    def encode_frame(self, opt_id: int, tx: bool, data: bytes, compress=True, send_uncompressed=True, layer3=False):
        send_compressed = False
        data_len        = len(data)
        comp_data_len   = len(data)
        if data:
            if compress:
                # LZHUF it
                lzhuf = LZHUF_Comp()
                compressed_data = lzhuf.encode(data)
                len_compressed = len(compressed_data)
                if len_compressed < data_len:
                    comp_data_len   = len_compressed
                    send_compressed = True
                    data = compressed_data
            # Wenn nicht zu komprimieren geht und nicht send_uncompressed, nicht senden!
            # Für CLI-ESC Mode
            if not send_compressed and not send_uncompressed:
                return None
            # Escaping
            data = data.replace(PRP_FESC, PRP_FESC_TFESC)
            data = data.replace(PRP_FEND, PRP_FESC_TFEND)
            # CLI-ESC: nur wenn das fertige Frame spürbar kürzer ist als der Klartext. Sonst geht der Text
            # normal raus - kürzer oder gleich lang auf dem Band und für jeden Mithörer lesbar (Phase 3a).
            if not send_uncompressed and len(data) + PRP_FRAME_OVERHEAD + PRP_ESC_MIN_GAIN > data_len:
                return None

        # Meta Date für Status Msg (nur CLI-ESC/Admin, siehe PRP_TX_META_OPT_IDS)
        if opt_id in PRP_TX_META_OPT_IDS:
            self._rx_process.set_last_pack_meta((data_len, comp_data_len))
        # Building Packet
        data_to_send  = bytearray()
        data_to_send += pack_6bit_int_and_bool(value=int(opt_id), flag1=tx, flag2=send_compressed)
        # Wird über L3 gesendet, keine Len und CRC nötig
        if layer3:
            data_to_send += data
            return data_to_send

        # Layer 3
        try:
            data_to_send += len(data).to_bytes(2, 'little')
        except OverflowError:
            logger.error(f"PRP encode_frame: data too large ({len(data)} bytes) for opt_id={opt_id}, max 65535")
            return None
        data_to_send += data
        # CRC
        crc           = crc16_ccitt(data_to_send)   # 2 Bytes - little
        # Adding Flag and CRC / Flag + Packet + CRC
        data_to_send  = PRP_FLAG + data_to_send + crc
        return data_to_send

    @staticmethod
    def encode_l3_frame(l3_opt_id: int, seq: int, flag1: bool, flag2: bool, data: bytes):
        if data:
            # Escaping
            data = data.replace(PRP_FESC, PRP_FESC_TFESC)
            data = data.replace(PRP_FEND, PRP_FESC_TFEND)

        # Meta Date für Status Msg
        #self._rx_process.set_last_pack_meta((data_len, comp_data_len))
        # Building Packet
        data_to_send = bytearray()
        data_to_send += pack_6bit_int_and_bool(value=int(l3_opt_id), flag1=flag1, flag2=flag2)
        data_to_send += (len(data) + 1).to_bytes(2, 'little')
        data_to_send += int(seq).to_bytes(1, 'big')
        data_to_send += data
        # CRC
        crc = crc16_ccitt(data_to_send)  # 2 Bytes - little
        # Adding Flag and CRC / Flag + Packet + CRC
        data_to_send = PRP_FLAG + data_to_send + crc

        return data_to_send
    # ===================================================================
    # LZHUF unpack with budget (SECURITY>PRP-35)
    # ===================================================================
    def _peer_logged_in(self) -> bool:
        """ True only if the peer proved the admin password to us (own 'login_ok'). Our own login
            at the peer (remote 'login_ok') is the peer's word and does not count. Error -> False. """
        try:
            # P5/P6: through the auth handler - a login ended by a remote lock or a new password counts no more
            return self._prp_auth.login_valid() is True
        except Exception as ex:     # fail-closed: unknown state = before the login
            log_throttled(logger, logging.WARNING, ('prp_rx_login_state', self._prp_root.uid),
                          f"PRP: login state unreadable, budget as before the login - UID: "
                          f"{self._prp_root.uid}: {ex!r}")
            return False

    def _mon_subscribed(self) -> bool:
        """ Remote monitor frames (OPT 0-19) only while our own subscription runs: remote 'gui_rem_mon' is
            set only when the peer ACKs our request (SECURITY>PRP-38 SOLL-2). Error -> no. """
        try:
            if self._state_manager.get_remote('gui_rem_mon') is True:
                return True
        except Exception as ex:     # fail-closed: unknown subscription = none
            log_throttled(logger, logging.WARNING, ('prp_mon_sub_state', str(self._prp_root.uid)),
                          f"PRP: monitor subscription unreadable, frame dropped - UID: {self._prp_root.uid}: {ex!r}")
            return False
        log_throttled(logger, logging.WARNING, ('prp_mon_unsubscribed', str(self._prp_root.uid)),
                      f"PRP: remote monitor frame without own subscription dropped - UID: {self._prp_root.uid}")
        return False

    def _unpack(self, opt_id: int, payload: bytes):
        """ LZHUF payload -> bytes, or None: frame dropped (bomb, broken data or budget used up). """
        logged_in = self._peer_logged_in()
        allow = self._rx_budget.allowance(logged_in)
        uid = self._prp_root.uid
        if allow.empty:
            log_throttled(logger, logging.WARNING, ('prp_rx_budget', uid),
                          f"PRP: unpack budget used up, compressed frame OPT {opt_id} dropped - UID: {uid}")
            return None
        start = time.monotonic()
        try:
            out = LZHUF_Comp().decode(payload, max_out=allow.max_out, max_s=allow.max_s)
        except (LzhufError, IndexError) as ex:
            self._rx_budget.spend(logged_in, 0, time.monotonic() - start)
            announced = int.from_bytes(bytes(payload[:4]), 'little') if len(payload) >= 4 else 0
            if allow.reduced and isinstance(ex, LzhufError) and MAX_OUT_PRP >= announced > allow.max_out:
                # cut by the budget, not by the frame limit: no abuse report
                log_throttled(logger, logging.WARNING, ('prp_rx_budget', uid),
                              f"PRP: unpack budget used up, compressed frame OPT {opt_id} dropped - "
                              f"UID: {uid}: {ex}")
                return None
            log_throttled(logger, logging.WARNING, ('prp_lzhuf_drop', uid),
                          f"PRP: compressed frame OPT {opt_id} dropped - UID: {uid}: {ex}")
            # report only what the sender provably forged (SECURITY>PRP-36): a length above the frame limit,
            # no length head or input ending before the length. A timeout depends on our CPU, an
            # IndexError may be our decoder: drop only.
            if not logged_in and isinstance(ex, LzhufError) and not isinstance(ex, LzhufTimeout):
                self._report_bomb(opt_id, ex)
            return None
        self._rx_budget.spend(logged_in, len(out), time.monotonic() - start)
        return out

    def _report_bomb(self, opt_id: int, ex):
        """ A frame no PoPT sends (lying length, truncated, too slow) before the login: security
            event protocol_probe (rule protocol_probe; only with an IP, i.e. direct AXIP). """
        try:
            from core.security import report_conn
            conn = getattr(self._prp_root, 'connection', None) or self._prp_root
            report_conn(conn, 'prp', 'protocol_probe', probe='prp_lzhuf',
                        detail=f'LZHUF OPT {opt_id}: {str(ex)[:80]}')
        except Exception as rex:     # the frame is dropped anyway; the report is extra
            log_throttled(logger, logging.WARNING, ('prp_lzhuf_report', self._prp_root.uid),
                          f"PRP: LZHUF abuse not reported - UID: {self._prp_root.uid}: {rex!r}")

    # ===================================================================
    # Decoding + Dispatch
    # ===================================================================
    def decode_and_dispatch(self, data: bytes):
        """
        Dekodiert ein vollständiges PRP-Frame und dispatched es.
        Wird von prp_rx_process() aufgerufen.
        Gibt CLI-Payload zurück (falls vorhanden).
        """
        opt_byte = data[2:3]
        # length = data[3:5] # little
        payload  = data[5:-2]
        checksum = data[-2:]
        ################################################################
        # Checking Checksum
        crc16 = crc16_ccitt(data[2:-2])
        if crc16 != checksum:
            # spec 2.1: a CRC error is normal resync (8D 81 in plain text) - one throttled line, details at debug
            # (TESTWACHE>PRP-3 b: before 5 ERROR lines per damaged frame)
            log_throttled(logger, logging.WARNING, ('prp_crc', str(self._prp_root.uid)),
                          f"PRP: checksum error, frame dropped - UID: {self._prp_root.uid}")
            logger.debug(f"PRP: packet CRC {bytes(checksum).hex()} - calc CRC {bytes(crc16).hex()} - "
                         f"frame {bytearray2hexstr(data)}")
            raise PrpDecodeError
        ################################################################
        # Unescaping
        payload = payload.replace(PRP_FESC_TFEND, PRP_FEND)
        payload = payload.replace(PRP_FESC_TFESC, PRP_FESC)
        ################################################################
        # Decoding OPT Byte
        unpacked_prp_opt          = unpack_6bit_int_and_bool(opt_byte)
        opt_id, tx, is_compressed = unpacked_prp_opt

        # =============================================
        # L3 - PRP-Transporter
        if opt_id in range(30, 40): # range(30, 40) - 30'iger Bereich L3
            """
            OPTBYTE:
              Bit 7 = F2 (Compressed-Flag):
                      1 = Prio-Paket
                      0 = Nicht-Prio-Paket
              Bit 6 = F1 (TX-Flag):
                      1 = Mehr Fragments folgen
                      0 = Letztes Fragment
            """
            if not self._transport.use_transporter:
                # L3 ist auf diesem Verbindungstyp aus (B9): nicht antworten, nur verwerfen
                logger.debug(f"PRP: L3-Frame {opt_id} ohne aktiven Transport verworfen - UID: {self._prp_root.uid}")
                return b''
            return self._transport.handle_transport_frame(unpacked_prp_opt, payload)

        # =============================================
        # Weiter mit L4
        prp_payload_len = len(payload)
        if is_compressed:
            payload = self._unpack(opt_id, payload)
            if payload is None:
                return b''

        # Frame Status (CLI-ESC)
        self._rx_process.set_comp_pack_meta((opt_id, prp_payload_len, len(payload)))
        ################################################################
        # 0 - 19 = Port ID
        if opt_id < 20:
            if not self._mon_subscribed():
                return b''
            try:
                mon_conf = self._decode_remote_mon_frame(payload, opt_id, tx)
                self._prp_root.prp_mon_feed(mon_conf)   # PRP der Gegenstation mitlesbar (3a)
                self._prp_root.port_handler.handle_remote_monitor_rx(mon_conf, self._prp_root.uid)
                return b''
            except (IndexError, ValueError, KeyError, TypeError, AX25DecodingERROR) as e:
                # TESTWACHE>PRP-3 a: a broken AX.25 part drops this frame only, never the rest of the block
                log_throttled(logger, logging.WARNING, ('prp_mon_decode', str(self._prp_root.uid)),
                              f"PRP Remote Monitor: decoding error, frame dropped - UID: {self._prp_root.uid}: "
                              f"{type(e).__name__}")
                logger.debug(f"PRP Frame HEX: {bytearray2hexstr(data)}")
                return b''

        ################################################################
        # TX = Send CMD(True) / Response CMD(False) /
        # 20 - 63 = CMD'S

        # =============================================
        # tx=False → Zentrale Response/ACK-Behandlung
        # Nur für PRP States !!
        # =============================================
        if not tx:
            ack = True
            if opt_id not in PRP_DONT_ACK:
                if payload == PRP_NACK:
                    ack = False
                if ack and opt_id == PRP_OPT_STATE_UPDATE:
                    # Die Antwort trägt die tatsächlich übernommenen States: rx_resp_remote_state_update
                    # gleicht sie ab. Pauschal-ACK würde abgelehnte Keys als übernommen eintragen.
                    pass
                elif ack:
                    # ACK CFG und update Remote-States
                    self._state_manager.ack_pending_remote_states(opt_id)
                else:
                    # Optional: Pending löschen oder retry
                    self._state_manager.del_pending(opt_id)
            # Response Handler / GUI Updates usw.
            self._prp_root.handle_response(opt_id, resp_ok=ack)

        # Handler für OPT-ID's
        handler = self._handler_map.get(opt_id)
        if handler:
            return handler(tx, payload)

        _log_unknown_opt(self._prp_root.uid, opt_id)
        return b''

    def l3_decode_and_dispatch(self, payload: bytes):
        """
        Dekodiert ein vollständiges PRP-Frame und dispatched es.
        Wird von prp_rx_process() aufgerufen.
        Gibt CLI-Payload zurück (falls vorhanden).
        """
        opt_byte = payload[0:1]
        payload  = payload[1:]

        ################################################################
        # Unescaping
        payload = payload.replace(PRP_FESC_TFEND, PRP_FEND)
        payload = payload.replace(PRP_FESC_TFESC, PRP_FESC)
        ################################################################
        # Decoding OPT Byte
        unpacked_prp_opt = unpack_6bit_int_and_bool(opt_byte)
        opt_id, tx, is_compressed = unpacked_prp_opt

        ################################################################
        #  Wurde vorher schon dekomprimiert / dekodiert.
        prp_payload_len = len(payload)
        # Frame Status
        self._rx_process.set_comp_pack_meta((opt_id, prp_payload_len, len(payload)))
        ################################################################
        # 0 - 19 = Port ID
        if opt_id < 20:
            if not self._mon_subscribed():
                return b''
            try:
                mon_conf = self._decode_remote_mon_frame(payload, opt_id, tx)
                self._prp_root.prp_mon_feed(mon_conf)   # PRP der Gegenstation mitlesbar (3a)
                self._prp_root.port_handler.handle_remote_monitor_rx(mon_conf, self._prp_root.uid)
                return b''
            except (IndexError, ValueError, KeyError, TypeError, AX25DecodingERROR) as e:
                # TESTWACHE>PRP-3 a: a broken AX.25 part drops this frame only, never the rest of the block
                log_throttled(logger, logging.WARNING, ('prp_mon_decode', str(self._prp_root.uid)),
                              f"PRP Remote Monitor: decoding error, frame dropped - UID: {self._prp_root.uid}: "
                              f"{type(e).__name__}")
                logger.debug(f"PRP Frame HEX: {bytearray2hexstr(payload)}")
                return b''

        ################################################################
        # TX = Send CMD(True) / Response CMD(False) /
        # 20 - 63 = CMD'S

        # =============================================
        # tx=False → Zentrale Response/ACK-Behandlung
        # Nur für PRP States !!
        # =============================================
        if not tx:
            ack = True
            if opt_id not in PRP_DONT_ACK:
                if payload == PRP_NACK:
                    ack = False
                if ack and opt_id == PRP_OPT_STATE_UPDATE:
                    # Die Antwort trägt die tatsächlich übernommenen States: rx_resp_remote_state_update
                    # gleicht sie ab. Pauschal-ACK würde abgelehnte Keys als übernommen eintragen.
                    pass
                elif ack:
                    # ACK CFG und update Remote-States
                    self._state_manager.ack_pending_remote_states(opt_id)
                else:
                    # Optional: Pending löschen oder retry
                    self._state_manager.del_pending(opt_id)
            # Response Handler / GUI Updates usw.
            self._prp_root.handle_response(opt_id, resp_ok=ack)

        handler = self._handler_map.get(opt_id)
        if handler:
            return handler(tx, payload)

        _log_unknown_opt(self._prp_root.uid, opt_id)
        return b''


    @staticmethod
    def _decode_remote_mon_frame(ax25_data, port_id, tx):
        rx_time = unpack_time_hms_to_datetime(ax25_data[:3])
        payload = ax25_data[3:]
        ax25frame = AX25Frame()
        ax25frame.decode_ax25frame(payload)
        ax25frame_conf = ax25frame.get_frame_conf()
        ax25frame_conf['tx']      = tx
        ax25frame_conf['rx_time'] = rx_time
        ax25frame_conf['port']    = port_id
        return ax25frame_conf

    # ===================================================================
    # Individual Command Handlers
    # ===================================================================
    def _handle_handshake(self, tx, payload):
        """ Handshake 20 """
        if tx:
            self._prp_handshake.handle_cmd(payload)
        else:
            success = self._prp_handshake.handle_resp(payload)
            # Optional: weitere Aktionen bei Erfolg
        return b''

    def _handle_abort(self, tx, payload):
        """ PRP-Frame Abort - 21 """
        self._prp_root.prp_control.handle_abort(tx, payload)
        return b''

    def _handle_disco(self, tx, payload):
        """ Disconnect 22 """
        self._prp_root.prp_control.handle_disconnect(tx, payload)
        return b''

    def _handle_login_req(self, tx, payload):
        """ Login Request 23 """
        self._prp_auth.handle_login_req(tx, payload)
        return b''

    def _handle_login_resp(self, tx, payload):
        """ Login Response 24 """
        self._prp_auth.handle_login_resp(tx, payload)
        return b''

    def _handle_logout(self, tx, payload):
        """ Logout 25 """
        self._prp_auth.handle_logout(tx, payload)
        return b''

    def _handle_state_update(self, tx, payload):
        """ State Update 26 """
        if tx:
            self._state_manager.rx_remote_state_update(payload)
        else:
            self._state_manager.rx_resp_remote_state_update(payload)
        return b''

    def _handle_prp_admin(self, tx, payload):
        """ PRP-Admin 27 """
        self._prp_admin.handle_admin_frame(payload=payload, is_tx=tx)
        return b''

    def _handle_log_stream(self, tx, payload):
        """ Log-Stream 28 (nur Server -> Client) """
        if tx:
            self._prp_root.prp_log_stream.handle_rx(payload)
        return b''

    def _handle_userdb_sync(self, tx, payload):
        """ User-DB sync 29 (UDS1, both directions, no ACK) """
        self._prp_root.prp_userdb_sync.handle_rx(tx, payload)
        return b''

    def _handle_cli_esc(self, tx, payload):
        """ CLI Escape 62 """
        if tx:
            return self._cli_esc.handle_received_cli_data(payload)
        return b''

    def _handle_batch(self, tx, payload):
        """ Batch Mode 63. A batch inside a batch is dropped: PoPT never nests batches, and nesting had no
            depth limit (SECURITY>PRP-38 MUSS-2: ~350 levels in 64 KiB, CRC per level, RecursionError). """
        if not tx:
            return b''
        if self._rx_budget.batch is not None:
            log_throttled(logger, logging.WARNING, ('prp_batch_nested', str(self._prp_root.uid)),
                          f"PRP-Batch: batch inside a batch dropped - UID: {self._prp_root.uid}")
            return b''
        return self._prp_rx_batch(payload)


    # ===================================================================
    # ====== PRP Batch Mode I/O
    # ===================================================================
    def _prp_rx_batch(self, payload: bytes):
        """ Empfange PRP-Paket Batch """
        data_len  = len(payload)
        cli_data  = bytearray() # CLI ESC Data
        outer = self._rx_budget.batch is None
        if outer:
            self._rx_budget.batch = BatchBudget()   # inner frames share one budget (B-0428)
        try:
            self._prp_rx_batch_frames(payload, data_len, cli_data)
        finally:
            if outer:
                self._rx_budget.batch = None
        return cli_data

    def _prp_rx_batch_frames(self, payload: bytes, data_len: int, cli_data: bytearray):
        uid = str(self._prp_root.uid)
        i = 0
        while i < data_len:
            if payload[i:i + 2] != PRP_FLAG:
                # jump to the next flag: one throttled line per UID, shortened hex (SECURITY>PRP-38 MUSS-1;
                # before: 3 WARNING lines with the whole batch as hex per byte)
                nxt = payload.find(PRP_FLAG, i + 1)
                end = data_len if nxt < 0 else nxt
                log_throttled(logger, logging.WARNING, ('prp_batch_noflag', uid),
                              f"PRP-Batch: {end - i} bytes without PRP flag skipped at {i} of {data_len} - "
                              f"UID: {uid}: {fmt_hex(payload[i:end], 32)}")
                if nxt < 0:
                    break
                i = nxt
                continue
            length    = int.from_bytes(payload[i + 3:i + 5], 'little')
            #        Header(5)+ len+ CRC(2)
            frame_end = i + 5 + length + 2
            # Komplettes Frame extrahiert!
            rem_mon_pack = payload[i:frame_end]
            try:
                cli_data += self.decode_and_dispatch(rem_mon_pack)
            except PrpDecodeError:
                log_throttled(logger, logging.WARNING, ('prp_batch_bad_frame', uid),
                              f"PRP-Batch: broken inner frame at {i} of {data_len} dropped - UID: {uid}: "
                              f"{fmt_hex(rem_mon_pack, 32)}")
            # Springe zum nächsten Byte nach dem Frame
            i = frame_end

    def prp_batch_tx(self, prp_frames, max_frame_len=None):
        """
        Fasst mehrere PRP-Frames zu komprimierten Batch-Frames zusammen.
        :param max_frame_len: Max. Größe eines Batch-Frames auf dem Band (Phase 2: ein L2-Sendefenster,
                              PacLen × MaxFrame). None = altes Verhalten (PRP_BATCH_MAX_PAY Rohdaten).
        """
        if not prp_frames:
            return
        if not max_frame_len:
            self._prp_batch_tx_legacy(prp_frames)
            return

        n = len(prp_frames)
        i = 0
        while i < n:
            # Gruppe anhand der geschätzten Kompressionsrate wählen
            target_raw = max_frame_len * self._batch_ratio
            j, raw = i, 0
            while j < n and (j == i or raw + len(prp_frames[j]) <= target_raw):
                raw += len(prp_frames[j])
                j   += 1
            data2send = None
            for _ in range(3):  # Max. 3 Kompressionsläufe (LZHUF ≈ 25-30 ms/KB)
                data2send = self.encode_frame(opt_id=PRP_OPT_PRP_BATCH, tx=True,
                                              data=b''.join(prp_frames[i:j]), compress=True)
                if not data2send or len(data2send) <= max_frame_len or j - i == 1:
                    break
                # Zu groß: Gruppe anteilig verkleinern
                shrink_to = raw * max_frame_len / len(data2send) * 0.9
                while j - i > 1 and raw > shrink_to:
                    j   -= 1
                    raw -= len(prp_frames[j])
            if data2send:
                self._batch_ratio = min(4.0, max(1.0, raw / len(data2send)))
                logger.debug(f"PRP-Batch: {j - i} Frames, {raw} -> {len(data2send)} Bytes "
                             f"(max {max_frame_len})")
                self._prp_tx_buffer.write_to_buffer((PRP_OPT_PRP_BATCH, data2send), prio=False)
            i = j

    def _prp_batch_tx_legacy(self, prp_frames):
        batch_data = bytearray()
        n = 0
        for prp_frame in prp_frames:
            batch_data += prp_frame
            n += 1
            # Max Rohdaten Größe erreicht ?
            batch_data_len = len(batch_data)
            if (batch_data_len >= PRP_BATCH_MAX_PAY and
                    len(prp_frames) - n > PRP_BATCH_MIN_PACK):
                data2send = self.encode_frame(opt_id=PRP_OPT_PRP_BATCH, tx=True, data=batch_data,
                                                        compress=True)
                if not data2send:
                    batch_data = bytearray()
                    continue
                self._prp_tx_buffer.write_to_buffer((PRP_OPT_PRP_BATCH, data2send), prio=False)
                batch_data = bytearray()
        # Und den Rest
        if batch_data:
            data2send = self.encode_frame(opt_id=PRP_OPT_PRP_BATCH, tx=True, data=batch_data, compress=True)
            if not data2send:
                return
            self._prp_tx_buffer.write_to_buffer((PRP_OPT_PRP_BATCH, data2send), prio=False)

    # ===================================================================
    # Public TX Helpers (werden von PRPremote aufgerufen) (Wird nicht verwendet)
    # ===================================================================
    def send_command(self, opt_id: int, data: bytes = b'', prio: bool = False,
                     compress: bool = True, send_uncompressed: bool = True):
        """
        Bequeme Methode zum Senden von Control-Commands.
        """
        return self._prp_root.prp_tx(opt_id=opt_id, tx_flag=True, data=data,
                                     prio=prio, compress=compress,
                                     send_uncompressed=send_uncompressed)

    def send_response(self, opt_id: int, data: bytes = b'', prio: bool = True):
        """
        Sendet eine Response (tx=False)
        """
        return self._prp_root.prp_tx(opt_id=opt_id, tx_flag=False, data=data, prio=prio)