"""
PRP TX-Buffer

TX-Reihenfolge (Phase 2, ROADMAP_PRP_ADMIN.md W1/W2):
    1. Rest eines angefangenen PRP-Frames   - ein Frame darf nie durch andere Bytes unterbrochen werden
    2. PRP-Prio   (Ctrl, Handshake, Login, State, CLI-ESC, Admin)
    3. normale CLI (Raw-TX-Buffer der Verbindung, wird von ax25Connection übergeben)
    4. PRP-Stream (Normal-Queue: Remote-Monitor, später Log-Stream)

Stream-Frames haben die niedrigste Priorität:
    - Ein Stream-Frame beginnt in einem I-Frame, das schon Prio-/CLI-Bytes enthält, nur, wenn es
      dort komplett hineinpasst. Größere Stream-Frames starten erst, wenn sonst nichts wartet.
    - Läuft ein Stream-Frame noch über mehr als ein Paket und warten Prio-/CLI-Daten, wird es per
      PRP-ABORT abgebrochen (Preemption). Der Empfänger verwirft das angefangene Frame.
      OPT-IDs in requeue_opt_ids werden danach komplett neu eingereiht, alle anderen verworfen
      (Remote-Monitor-Daten sind "live").
    - Die Stream-Queue ist auf stream_max_bytes begrenzt; bei Überlauf fallen die ältesten
      verwerfbaren Stream-Frames weg (veraltete Live-Daten belegen sonst nur das Band).
"""
import logging

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from classes.CLbuffers import ListBuffer, ByteArrayBuffer
from prp.prp_const import PRP_OPT_PRP_BATCH, PRP_OPT_21, PRP_ABORT_FRAME

MAX_FRAMES = 50
STREAM_MAX_BYTES = 4096     # Max. Bytes in der Stream-Queue (≈ 2-3 min bei 200 bit/s)


class PrpTxBuffer:
    def __init__(self):
        self._tx_buf_prp_Q: ListBuffer        = ListBuffer()  # Stream-Queue (Remote-Monitor, Log-Stream)
        self._tx_buf_prp_prio_Q: ListBuffer   = ListBuffer()  # Prio-Queue (Ctrl, CLI-ESC, Admin)
        self._tx_buf_prp_Rest:ByteArrayBuffer = ByteArrayBuffer()  # Rest eines angefangenen Frames
        self._prp_tx_rest_opt_id              = None   # OPT-ID des Rest-Frames
        self._prp_tx_rest_is_prio             = False  # Rest-Frame stammt aus der Prio-Queue
        self._prp_tx_rest_frame               = b''    # Komplettes Rest-Frame (für Requeue)
        # == Stream-Verhalten
        self.requeue_opt_ids                  = set()  # nach Preemption neu einreihen statt verwerfen
        self.stream_max_bytes                 = STREAM_MAX_BYTES
        # == Statistik (GUI / Statusanzeige)
        self.preempt_count                    = 0
        self.preempt_bytes                    = 0      # verworfene, bereits gesendete Frame-Teile
        self.dropped_frames                   = 0      # wegen Überlauf verworfene Stream-Frames
        self.dropped_bytes                    = 0
        # == Riegel (KOORDINATION>PRP-36): callable -> bool, False = the stream is not 8-bit transparent (Telnet
        #    without BINARY both ways). Then no PRP frame goes in or out, whoever wrote it (log stream, batch,
        #    control, admin); only the plain CLI bytes pass. None = always open (every other port).
        self.gate                             = None
        self.gate_dropped                     = 0      # PRP bytes dropped because the gate was closed

    # ======================================================================
    # Schreiben
    # ======================================================================
    @staticmethod
    def _check_data(data: tuple):
        if not data:
            return False
        if not isinstance(data[1], (bytes, bytearray, int)):
            logger.error(f"Incorrect Datatype: data({type(data[1])}) should be bytes or bytearray")
            return False
        return True

    def _gate_open(self) -> bool:
        gate = self.gate
        if gate is None:
            return True
        try:
            return bool(gate())
        except Exception as ex:   # fail closed (B-0318): no PRP on a stream that may not be transparent
            log_throttled(logger, logging.WARNING, ('prp_tx_gate', type(ex).__name__),
                          f"PRP TX: gate check failed ({type(ex).__name__}), PRP frames held back")
            return False

    def _held_back(self, n: int):
        """ PRP data held back by the closed gate: a real PRP attempt on a stream that is not transparent
        (Telnet without BINARY). Logged throttled; a plain text session never gets here. """
        if n <= 0:
            return
        self.gate_dropped += n
        log_throttled(logger, logging.WARNING, ('prp_tx_gate_drop', id(self)),
                      f"PRP TX: stream not transparent (Telnet without BINARY), {n} bytes of PRP not sent")

    def _drop_all_prp(self):
        """ gate closed: every queued PRP frame and a started rest are dropped (the peer drops a cut frame by
        its CRC/timeout); nothing is sent into a stream that is not transparent """
        dropped = 0
        for queue in (self._tx_buf_prp_prio_Q, self._tx_buf_prp_Q):
            frames = queue.buffer_get_and_lock
            dropped += sum(len(frame) for _id, frame in frames if isinstance(frame, (bytes, bytearray)))
            queue.buffer_set_and_unlock([])
        if self._tx_buf_prp_Rest.length:
            dropped += self._tx_buf_prp_Rest.length
            self._tx_buf_prp_Rest.buffer_clear()
        self._clear_rest_meta()
        self._held_back(dropped)
        return dropped

    def write_to_buffer(self, data: tuple, prio=False, is_abort_frame=False):
        """ PRP-Frames vom PRP Encoder """
        if not self._check_data(data):
            return False
        if not self._gate_open():
            self._held_back(len(data[1]) if isinstance(data[1], (bytes, bytearray)) else 0)
            return False
        if prio or is_abort_frame:  # Abort Frames immer PRIO
            # Abort Frames immer an Anfang der Q
            if is_abort_frame:
                self._tx_buf_prp_prio_Q.buffer_insert(data)
            else:
                self._tx_buf_prp_prio_Q.buffer_write(data)
        else:
            self._tx_buf_prp_Q.buffer_write(data)
            self._limit_stream_queue()
        return True

    def insert_to_buffer(self, data: tuple, prio=False, is_abort_frame=False):
        """ PRP-Frames vom PRP Encoder (an den Anfang der Queue) """
        if not self._check_data(data):
            return False
        if not self._gate_open():
            self._held_back(len(data[1]) if isinstance(data[1], (bytes, bytearray)) else 0)
            return False
        if prio or is_abort_frame:
            self._tx_buf_prp_prio_Q.buffer_insert(data)
        else:
            self._tx_buf_prp_Q.buffer_insert(data)
        return True

    def _limit_stream_queue(self):
        """ Älteste verwerfbare Stream-Frames entfernen, solange die Queue zu groß ist """
        tx_q  = self._tx_buf_prp_Q.buffer_get_and_lock
        total = sum(len(f) for _, f in tx_q)
        if total <= self.stream_max_bytes:
            self._tx_buf_prp_Q.buffer_set_and_unlock(tx_q)
            return
        new_q = []
        last  = len(tx_q) - 1
        for idx, (opt_id, frame) in enumerate(tx_q):
            # Das neueste Frame bleibt immer erhalten, requeue-Frames (z.B. Log) werden nie verworfen
            if total > self.stream_max_bytes and idx < last and opt_id not in self.requeue_opt_ids:
                total -= len(frame)
                self.dropped_frames += 1
                self.dropped_bytes  += len(frame)
                continue
            new_q.append((opt_id, frame))
        self._tx_buf_prp_Q.buffer_set_and_unlock(new_q)

    # ======================================================================
    # Lesen (wird von ax25Connection je I-Frame aufgerufen)
    # ======================================================================
    def get_TEST_payload_fm_tx_buffer(self):
        """
        :return: list
        """
        test_payload = []
        n = 0
        while self._tx_buf_prp_prio_Q.length and n < MAX_FRAMES:
            test_payload.append(self._tx_buf_prp_prio_Q.buffer_read)
            n += 1

        while self._tx_buf_prp_Q.length and n < MAX_FRAMES:
            test_payload.append(self._tx_buf_prp_Q.buffer_read)
            n += 1

        return test_payload

    def get_payload_fm_tx_buffer(self, payload_len: int, raw_buf=None):
        """
        Payload für ein I-Frame zusammenstellen.
        :param payload_len: max. Bytes (PacLen)
        :param raw_buf:     ByteArrayBuffer der normalen CLI (Raw-TX-Buffer) oder None
        :return: bytearray
        """
        raw_waiting = bool(raw_buf is not None and not raw_buf.is_empty)
        if not self._gate_open():
            # Telnet without BINARY (also switched off in the middle of a PRP session): only the CLI text
            if self._tx_buf_prp_Rest.length or not self._tx_buf_prp_prio_Q.is_empty or not self._tx_buf_prp_Q.is_empty:
                self._drop_all_prp()
            return raw_buf.buffer_read(payload_len) if raw_waiting else bytearray()
        self._preempt_if_needed(payload_len, raw_waiting)

        # 1. Rest + 2. Prio
        data = self._read_rest(payload_len)
        data = self._read_queue(self._tx_buf_prp_prio_Q, data, payload_len, is_prio=True)

        # 3. Normale CLI - nur zwischen PRP-Frames
        if raw_waiting and len(data) < payload_len and not self._tx_buf_prp_Rest.length:
            data += raw_buf.buffer_read(payload_len - len(data))

        # 4. Stream
        self._read_stream(data, payload_len)

        if not self._tx_buf_prp_Rest.length:
            self._clear_rest_meta()
        return data

    def _read_rest(self, payload_len: int):
        data = bytearray()
        if self._tx_buf_prp_Rest.length:
            data += self._tx_buf_prp_Rest.buffer_read(payload_len)
            if not self._tx_buf_prp_Rest.length:
                self._clear_rest_meta()
        return data

    def _read_queue(self, queue: ListBuffer, data: bytearray, payload_len: int, is_prio: bool):
        while queue.length and len(data) < payload_len and not self._tx_buf_prp_Rest.length:
            opt_id, prp_pack = queue.buffer_read
            self._append_frame(data, payload_len, opt_id, prp_pack, is_prio)
        return data

    def _read_stream(self, data: bytearray, payload_len: int):
        # I-Frame enthält schon Prio-/CLI-Bytes: nur komplett passende Stream-Frames anhängen
        only_complete = bool(data)
        while (self._tx_buf_prp_Q.length and len(data) < payload_len
               and not self._tx_buf_prp_Rest.length):
            q = self._tx_buf_prp_Q.buffer_get
            opt_id, prp_pack = q[0]
            if only_complete and len(prp_pack) > payload_len - len(data):
                return
            self._tx_buf_prp_Q.buffer_read
            self._append_frame(data, payload_len, opt_id, prp_pack, False)

    def _append_frame(self, data: bytearray, payload_len: int, opt_id, prp_pack, is_prio: bool):
        pac_len = payload_len - len(data)
        data   += prp_pack[:pac_len]
        rest    = prp_pack[pac_len:]
        if rest:
            self._tx_buf_prp_Rest.buffer_set(bytearray(rest))
            self._prp_tx_rest_opt_id  = opt_id      # OPT-ID speichern für PRP-ABORT
            self._prp_tx_rest_is_prio = is_prio
            self._prp_tx_rest_frame   = bytes(prp_pack)

    def _clear_rest_meta(self):
        self._prp_tx_rest_opt_id  = None
        self._prp_tx_rest_is_prio = False
        self._prp_tx_rest_frame   = b''

    def _preempt_if_needed(self, payload_len: int, raw_waiting: bool):
        """ Laufendes Stream-Frame zugunsten von Prio-/CLI-Daten abbrechen """
        rest_len = self._tx_buf_prp_Rest.length
        if not rest_len or self._prp_tx_rest_is_prio:
            return
        if not (raw_waiting or self._tx_buf_prp_prio_Q.length):
            return
        if rest_len <= payload_len:
            return  # Nur noch ein Paket: fertig senden ist billiger als ABORT (+7 Byte)
        opt_id, frame = self._prp_tx_rest_opt_id, self._prp_tx_rest_frame
        logger.debug(f"PRP-TX: Preemption OPT {opt_id}: {len(frame) - rest_len} Byte gesendet, "
                     f"{rest_len} Byte Rest verworfen")
        self.preempt_count += 1
        self.preempt_bytes += len(frame) - rest_len
        self._tx_buf_prp_Rest.buffer_clear()
        self._clear_rest_meta()
        # ABORT schließt das angefangene Frame beim Empfänger ab (wird dort verworfen)
        self._tx_buf_prp_prio_Q.buffer_insert((PRP_OPT_21, PRP_ABORT_FRAME))
        if opt_id in self.requeue_opt_ids and frame:
            self._tx_buf_prp_Q.buffer_insert((opt_id, frame))

    # ======================================================================
    # Löschen
    # ======================================================================
    def del_tx_buff(self, opt_id):
        """
        Löscht Frames aus Prio- und Stream-Queue (+ ggf. angefangenes Rest-Frame).
        opt_id None              -> Disco: alles
        opt_id PRP_OPT_PRP_BATCH -> Remote-Monitor: OPT 0-19 + Batch
        sonst                    -> alle Frames dieser OPT-ID (z.B. CLI-ESC)
        """
        if opt_id is None:
            # == Disco
            self._tx_buf_prp_Q.buffer_clear()
            self._tx_buf_prp_prio_Q.buffer_clear()
        else:
            if opt_id == PRP_OPT_PRP_BATCH:
                # == Remote Monitor
                keep = lambda id_: id_ > 19 and id_ != PRP_OPT_PRP_BATCH
            else:
                # == CLI-ESC u.a.
                keep = lambda id_: id_ != opt_id
            for q in (self._tx_buf_prp_prio_Q, self._tx_buf_prp_Q):
                tx_q = q.buffer_get_and_lock
                q.buffer_set_and_unlock([(id_, data) for id_, data in tx_q if keep(id_)])
        self._clear_tx_buff_prp_rest(opt_id)

    def drop_stream(self) -> int:
        """ Disconnect requested: drop the stream queue (remote monitor, log stream) at once; the prio queue
        (control, CLI-ESC = user text) stays and is still sent. A started stream frame is ended with ABORT,
        so the receiver drops its part. Returns the number of stream bytes dropped. """
        tx_q = self._tx_buf_prp_Q.buffer_get_and_lock
        dropped = sum(len(frame) for _id, frame in tx_q)
        self._tx_buf_prp_Q.buffer_set_and_unlock([])
        if self._tx_buf_prp_Rest.length and not self._prp_tx_rest_is_prio:
            dropped += self._tx_buf_prp_Rest.length
            self._tx_buf_prp_Rest.buffer_clear()
            self._clear_rest_meta()
            self._tx_buf_prp_prio_Q.buffer_insert((PRP_OPT_21, PRP_ABORT_FRAME))
        return dropped

    def _clear_tx_buff_prp_rest(self, opt_id):
        rest_id = self._prp_tx_rest_opt_id
        if opt_id is None:
            hit = True
        elif opt_id == PRP_OPT_PRP_BATCH:
            hit = rest_id is not None and (rest_id <= 19 or rest_id == PRP_OPT_PRP_BATCH)
        else:
            hit = rest_id == opt_id
        if hit:
            self._tx_buf_prp_Rest.buffer_clear()
            self._clear_rest_meta()

    # ======================================================================
    # Status
    # ======================================================================
    @property
    def is_tx_buffer(self):
        return bool(self._tx_buf_prp_Q.length or
                    self._tx_buf_prp_prio_Q.length or
                    self._tx_buf_prp_Rest.length)

    @property
    def pending_bytes(self):
        """ Bytes waiting in all PRP queues and the started frame (disconnect wish: progress) """
        return (sum(len(frame) for _id, frame in self._tx_buf_prp_prio_Q.buffer_get) +
                sum(len(frame) for _id, frame in self._tx_buf_prp_Q.buffer_get) +
                self._tx_buf_prp_Rest.length)

    @property
    def has_user_data(self):
        """ Disconnect wish: data that must still go out - priority queue (control, CLI-ESC = user text) or a
        started priority frame. Stream data (monitor, log stream) does not count: end_streams() drops it. """
        return bool(self._tx_buf_prp_prio_Q.length or
                    (self._tx_buf_prp_Rest.length and self._prp_tx_rest_is_prio))

    @property
    def has_open_frame(self):
        """ Ein PRP-Frame ist angefangen und noch nicht komplett gesendet """
        return bool(self._tx_buf_prp_Rest.length)

    def can_send_next_prp_batch(self, payload_len: int):
        """ Prüfen ob prp-tx-buffer noch voll ist """
        return (
                not bool(self._tx_buf_prp_Q.length)      and
                not bool(self._tx_buf_prp_prio_Q.length) and
                bool(self._tx_buf_prp_Rest.length < payload_len)
                )

    def can_send_stream(self, raw_waiting=False):
        """
        Neue Stream-Daten (Monitor/Log) erst erzeugen, wenn nichts Wichtigeres wartet und die
        Stream-Queue leer ist. So bleiben die Daten beim Erzeuger (Batch-Buffer), werden dort
        zusammengefasst und veralten nicht in der TX-Queue.
        """
        return not (raw_waiting or
                    self._tx_buf_prp_prio_Q.length or
                    self._tx_buf_prp_Q.length or
                    self._tx_buf_prp_Rest.length)

    def is_prp_opt_id_in_tx_buff(self, opt_id: int):
        """ Liegt (noch) ein Frame dieser OPT-ID im Rest-, Prio- oder Stream-Buffer? """
        if self._tx_buf_prp_Rest.length and self._prp_tx_rest_opt_id == opt_id:
            return True
        for q in (self._tx_buf_prp_prio_Q, self._tx_buf_prp_Q):
            if any(x[0] == opt_id for x in q.buffer_get):
                return True
        return False

    def get_stats(self):
        """ Momentaufnahme für GUI (Auftragsleiste / Statuszeile) """
        prio_q   = self._tx_buf_prp_prio_Q.buffer_get
        stream_q = self._tx_buf_prp_Q.buffer_get
        return {
            'prio_frames':    len(prio_q),
            'prio_bytes':     sum(len(f) for _, f in prio_q),
            'stream_frames':  len(stream_q),
            'stream_bytes':   sum(len(f) for _, f in stream_q),
            'open_opt_id':    self._prp_tx_rest_opt_id,
            'open_rest':      self._tx_buf_prp_Rest.length,
            'preempt_count':  self.preempt_count,
            'preempt_bytes':  self.preempt_bytes,
            'dropped_frames': self.dropped_frames,
            'dropped_bytes':  self.dropped_bytes,
        }

    @property
    def l3_pack_to_send(self):
        total_packets = self._tx_buf_prp_Q.length + self._tx_buf_prp_prio_Q.length
        return max(0, MAX_FRAMES - total_packets)
