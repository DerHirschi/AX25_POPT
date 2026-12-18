# prp/prp_admin/prpAdmin_processor.py
from collections import defaultdict, deque
from datetime import datetime
from cfg.logger_config import PRP_ADMIN_LOG

logger = PRP_ADMIN_LOG


class PRPAdminProcessor:
    def __init__(self, admin_handler):
        self._prp_admin_root = admin_handler

        # Incoming (Server): Sequenz-Tracking pro Remote-UID
        self._seq_state = defaultdict(lambda: {
            'expected_seq': 0,
            'recv_buffer': deque(),
            'last_seen': datetime.now()
        })

        # Outgoing (Client): nächste zu sendende Seq pro UID
        self._tx_seq = defaultdict(lambda: 0)

    def process_request(self, uid, sub_op_id, seq, payload):
        """
        AX.25-L2 und NET/ROM-L4 liefern vollständig und in Reihenfolge: eine Lücke in den Seq-Nummern
        heißt nur, dass der Client eine Nummer verbraucht hat (z. B. Sendefehler), nicht dass etwas
        nachkommt. Vorher wurde auf die Lücke gewartet - nach einem abgelehnten Request (NACK ohne
        Seq-Fortschritt, z. B. Anfrage vor dem Login) blieb jede weitere Anfrage für immer liegen.
        Jetzt: neue Seq sofort ausführen und weiterzählen, alte/doppelte ignorieren.
        """
        state = self._seq_state[uid]
        state['last_seen'] = datetime.now()
        if (seq - state['expected_seq']) % 256 >= 128:
            logger.info(f"PRP Admin [{uid}]: Ignoriere altes/dupliziertes Paket Seq {seq}")
            return
        if seq != state['expected_seq']:
            logger.info(f"PRP Admin [{uid}]: Seq {seq} statt {state['expected_seq']} - weiter ab {seq}")
        # vor der Ausführung weiterzählen: eine Exception in einem Modul darf die Folge nicht blockieren
        state['expected_seq'] = (seq + 1) % 256
        self._prp_admin_root.execute_sub_op(uid, sub_op_id, payload, request_seq=seq)

    def consume(self, uid, seq):
        """ Abgelehnter Request (NACK ist raus): Seq gilt als verbraucht """
        state = self._seq_state[uid]
        if (seq - state['expected_seq']) % 256 < 128:
            state['expected_seq'] = (seq + 1) % 256

    # Client: nächste zu sendende Seq (eigenständig, unabhängig von _seq_state)
    def get_next_seq(self, uid):
        seq = self._tx_seq[uid]
        self._tx_seq[uid] = (seq + 1) % 256
        return seq
