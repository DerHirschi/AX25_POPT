from cfg.logger_config import logger
from classes.CLbuffers import ListBuffer, ByteArrayBuffer
from prp.prp_const import PRP_OPT_PRP_BATCH

MAX_FRAMES = 50
#MAX_BYTES  = 1024 * 20

class PrpTxBuffer:
    def __init__(self):
        self._tx_buf_prp_Q: ListBuffer        = ListBuffer()  # Buffer Prio Data (Remote Protocol)
        self._tx_buf_prp_prio_Q: ListBuffer   = ListBuffer()  # Buffer Prio Data (Remote Protocol)
        self._tx_buf_prp_Rest:ByteArrayBuffer = ByteArrayBuffer()  # Buffer Prio-Frame Rest Data (Remote Protocol)
        self._prp_tx_rest_opt_id              = None  # Im PRP-Rest-Frame Buffer befindliche OPT-ID

    def write_to_buffer(self, data: tuple, prio=False, is_abort_frame=False):
        """ PRP-Frames vom PRP Encoder """
        if not data:
            return False
        if not isinstance(data[1], (bytes, bytearray, int)):
            logger.error(f"Incorrect Datatype: data({type(data[1])}) should be bytes or bytearray")
            return False
        #if self._total_frames >= MAX_FRAMES:
        #    logger.warning("PRP TX buffer overflow (frames)")
        #    return False
        # Thread Lock
        if prio or is_abort_frame:  # Abort Frames immer PRIO
            # Abort Frames immer an Anfang der Q
            if is_abort_frame:
                self._tx_buf_prp_prio_Q.buffer_insert(data)
            else:
                self._tx_buf_prp_prio_Q.buffer_write(data)
        else:
            self._tx_buf_prp_Q.buffer_write(data)
        return True

    def insert_to_buffer(self, data: tuple, prio=False, is_abort_frame=False):
        """ PRP-Frames vom PRP Encoder """
        if not data:
            return False
        if not isinstance(data[1], (bytes, bytearray, int)):
            logger.error(f"Incorrect Datatype: data({type(data[1])}) should be bytes or bytearray")
            return False
        #if self._total_frames >= MAX_FRAMES:
        #    logger.warning("PRP TX buffer overflow (frames)")
        #    return False
        # Thread Lock
        if prio or is_abort_frame:  # Abort Frames immer PRIO
            # Abort Frames immer an Anfang der Q
            if is_abort_frame:
                self._tx_buf_prp_prio_Q.buffer_insert(data)
            else:
                self._tx_buf_prp_prio_Q.buffer_write(data)
        else:
            self._tx_buf_prp_Q.buffer_insert(data)
        return True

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

    def get_payload_fm_tx_buffer(self, payload_len: int):
        """

        :param payload_len:
        :return: bytearray
        """
        data, data_len = bytearray(), 0
        # ====================================
        # PRP Rest  (Remote Protocol)
        if self._tx_buf_prp_Rest.length:
            data    += self._tx_buf_prp_Rest.buffer_read(payload_len)
            data_len = len(data)

        # ====================================
        # PRP Prio (Remote Protocol)                    #
        while self._tx_buf_prp_prio_Q.length and data_len < payload_len:
            opt_id, prp_pack = self._tx_buf_prp_prio_Q.buffer_read  # Get next PRP Packet fm prio Q
            pac_len     = payload_len - data_len
            data       += prp_pack[:pac_len]
            data_len    = len(data)
            rest        = prp_pack[pac_len:]
            if rest:
                self._tx_buf_prp_Rest.buffer_set(prp_pack[pac_len:])
                self._prp_tx_rest_opt_id = opt_id  # OPT-ID speichern für PRP-ABORT


        # ====================================
        # PRP Non Prio (Remote Protocol)
        while self._tx_buf_prp_Q.length and data_len < payload_len:
            opt_id, prp_pack = self._tx_buf_prp_Q.buffer_read  # Get next PRP Packet fm Q
            pac_len     = payload_len - data_len
            data       += prp_pack[:pac_len]  #
            data_len    = len(data)  #
            rest        = prp_pack[pac_len:]
            if rest:
                self._tx_buf_prp_Rest.buffer_set(prp_pack[pac_len:])
                self._prp_tx_rest_opt_id = opt_id  # OPT-ID speichern für PRP-ABORT

            #self._tx_buf_prp_Rest.buffer_set(prp_pack[pac_len:])
            #self._prp_tx_rest_opt_id = opt_id              # OPT-ID speichern für PRP-ABORT

        if not self._tx_buf_prp_Rest.length:
            self._prp_tx_rest_opt_id = None

        return data

    def del_tx_buff(self, opt_id):
        """
        Löscht Frames aus Prio- und Normal-Queue (+ ggf. angefangenes Rest-Frame).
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
            self._prp_tx_rest_opt_id = None

    @property
    def is_tx_buffer(self):
        return bool(self._tx_buf_prp_Q.length or
                    self._tx_buf_prp_prio_Q.length or
                    self._tx_buf_prp_Rest.length)

    def can_send_next_prp_batch(self, payload_len: int):
        """ Prüfen ob prp-tx-buffer noch voll ist """
        return (
                not bool(self._tx_buf_prp_Q.length)      and
                not bool(self._tx_buf_prp_prio_Q.length) and
                bool(self._tx_buf_prp_Rest.length < payload_len)
                )

    def is_prp_opt_id_in_tx_buff(self, opt_id: int):
        """ Liegt (noch) ein Frame dieser OPT-ID im Rest-, Prio- oder Normal-Buffer? """
        if self._tx_buf_prp_Rest.length and self._prp_tx_rest_opt_id == opt_id:
            return True
        for q in (self._tx_buf_prp_prio_Q, self._tx_buf_prp_Q):
            if any(x[0] == opt_id for x in q.buffer_get):
                return True
        return False

    @property
    def l3_pack_to_send(self):
        total_packets = self._tx_buf_prp_Q.length + self._tx_buf_prp_prio_Q.length
        return max(0, MAX_FRAMES - total_packets)