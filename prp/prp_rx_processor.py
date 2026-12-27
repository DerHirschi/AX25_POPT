# prp/prp_rx_processor.py / With help of Grok AI
from ax25.ax25_l2.ax25dec_enc import bytearray2hexstr
from cfg.logger_config import logger
from prp.prp_const import PRP_FLAG, PRP_ABORT_FRAME, PRP_FEND
from prp.prp_errors import PrpDecodeError
from prp.prp_dec_fnc import unpack_6bit_int_and_bool


def _escaping_ok(data, start: int, end: int) -> bool:
    """ Payload-Bereich data[start:end] eines (evtl. unvollständigen) Frames gegen die Escape-Regel prüfen """
    seg = data[start:end]
    if PRP_FEND[0] in seg:
        return False
    j = seg.find(b'\x8f')
    while j != -1:
        if j + 1 < len(seg) and seg[j + 1] not in (0x92, 0x9B):
            return False
        j = seg.find(b'\x8f', j + 2)
    return True


class PRP_RX_Processor:
    """
    Verarbeitet eingehende Rohdaten (aus AX25-Connection).
    Erkennt PRP-Frames, handhabt unvollständige Frames, ABORT-Sequenzen
    und gibt Nicht-PRP-Daten (CLI-ESC oder anderer Stream) zurück.
    """

    def __init__(self, prp_root):
        """
        :param prp_root: Referenz auf PRPremote-Instanz (für Zugriff auf prp_rx_process, Status-Meldungen etc.)
        """
        self._prp_root       = prp_root

        #################################
        self._rest_buffer    = bytearray()       # Puffer für unvollständige Daten

        #################################
        # Meta Daten für QSO-Status Msg
        self._next_pack_meta = None              # (opt_id, length) für Status-Meldungen
        self._comp_pack_meta = None              # Nach erfolgreichem Decode (opt_id, prp_len, payload_len)
        self._last_pack_meta = None              # TX (org-payload-len, prp-pack-len) Für Status Meldungen

    def process(self, data: bytes):
        """
        Hauptmethode – wird von PRPremote.prp_rx() aufgerufen.
        :param data: Rohdaten vom AX25-Layer
        :return: Nicht-PRP-Daten (z. B. CLI-ESC oder normaler Text-Stream)
        """
        # Opt by Grok-AI
        # == Kombiniere mit Buffer, falls vorhanden
        if self._rest_buffer:
            data = self._rest_buffer + data
            self._rest_buffer = bytearray()

        rest_data = bytearray()  # Sammelt den Non-Remote-Monitor-Stream
        tail_raw = False           # B6: the last byte of rest_data is the raw last byte of data
        data_len  = len(data)
        i = 0

        while i < data_len:

            # == Suche nächsten Frame-Start (8D 81)
            if data[i:i + 2] == PRP_FLAG:

                # == Potenzieller Frame-Start gefunden
                self._next_pack_meta = None
                if i + 5 > data_len:
                    # == Header unvollständig -> puffern
                    self._rest_buffer = data[i:]
                    break

                # == Entpacke Header Daten
                opt_id, _, _ = unpack_6bit_int_and_bool(data[i + 2:i + 3])
                length = int.from_bytes(data[i + 3:i + 5], 'little')
                frame_end = i + 5 + length + 2  # Header(5)+ len+ CRC(2)
                # == Layer 3 Frame
                if opt_id not in range(30, 40):  # 30 - 39
                    #frame_end += 1    # + 1 Byte Seq
                    #else:
                    # == Layer 4 CLI-ESC
                    # == Speicher Frame Status (CLI-ESC Meta)
                    self._next_pack_meta = opt_id, length

                # ===============================================
                # == Potenziellen ABORT Frame im Datensatz suchen
                # Nur innerhalb des aktuellen Frames suchen: Ein ABORT verwirft nur das gerade
                # angefangene Frame. Ein ABORT nach frame_end gehört zu einem späteren Frame und
                # darf das (vollständige) aktuelle Frame nicht verwerfen.
                if i + len(PRP_ABORT_FRAME) <= data_len:  # Min len ABORT Frame
                    search_end = min(data_len, frame_end + len(PRP_ABORT_FRAME) - 1)
                    abort_pos  = data.find(PRP_ABORT_FRAME, i, search_end)
                    if abort_pos != -1:
                        abort_index = abort_pos - i
                        logger.info("PRP: Abort-Sequence im Payload gefunden. Verwerfe bereits empfangenes Paket")

                        self._prp_root.prp_cli_esc.send_abort_recv_status()  # Rufe immer, filter intern

                        self._comp_pack_meta = None
                        self._next_pack_meta = None
                        self._rest_buffer    = bytearray()

                        # == Entferne ABORT aus data gegen Loop
                        full_abort_index = i + abort_index + len(PRP_ABORT_FRAME)
                        i = full_abort_index
                        continue

                # == R1: falscher Kopf (8D 81 im Klartext)? Im echten Payload gibt es kein rohes 8D und
                # 8F steht nur vor 92/9B. Dann ist das Flag Text: ein Byte weiter neu suchen, statt den
                # folgenden Klartext bis zur vermeintlichen Länge zu verschlucken.
                if opt_id not in range(30, 40) and not _escaping_ok(data, i + 5, min(data_len, i + 5 + length)):
                    self._next_pack_meta = None
                    tail_raw = i == data_len - 1      # B6: the last input byte, raw
                    rest_data.append(data[i])
                    i += 1
                    continue

                # == Immer noch kein komplettes PRP-Frame ?
                if frame_end > data_len:
                    # Frame unvollständig -> puffern
                    self._rest_buffer = data[i:]
                    self._prp_root.prp_cli_esc.send_recv_status()
                    break

                # == Komplettes Frame extrahiert!
                rem_mon_pack = data[i:frame_end]

                try:
                    # == Process PRP-Frame
                    rest_data += self._prp_root.prp_rx_process(rem_mon_pack)
                    tail_raw = False               # unpacked text (CLI-ESC) may end in 8D: never a flag start
                except (AttributeError, TypeError, ValueError, KeyError, IndexError, OSError) as ex:
                    # Fehler beim Verarbeiten eines gültigen Frames: Frame verwerfen, weiterlesen.
                    # Darf nie bis in den Port-Thread durchschlagen (der Port würde sterben).
                    logger.exception(f"PRP: Frame OPT {opt_id} nicht verarbeitet: {ex}")
                    self._next_pack_meta = None
                    i = frame_end
                    continue
                except PrpDecodeError:
                    # R1: CRC falsch -> kein PRP-Frame. Das Flag-Byte ist Text, ab dem nächsten Byte
                    # weitersuchen (vorher ging der ganze Block samt Klartext und Folge-Frames verloren).
                    logger.debug(f"PRP: CRC-Fehler, Resync ab Byte {i + 1}: {bytearray2hexstr(data[i:frame_end])}")
                    self._next_pack_meta = None
                    tail_raw = i == data_len - 1      # B6: the last input byte, raw
                    rest_data.append(data[i])
                    i += 1
                    continue

                self._next_pack_meta = None
                # == Springe zum nächsten Byte nach dem Frame
                i = frame_end
                continue

            # =================== KEIN FRAME ===================
            tail_raw = i == data_len - 1      # B6: the last input byte, raw
            rest_data.append(data[i])
            i += 1

        # Wenn Rest nach letztem Frame übrig zu rest_data hinzufügen (aber hier schon in Schleife gehandhabt)
        # R72 bug hunt B6: only a raw last input byte 8D may be the start of a flag split over two chunks; unpacked
        # CLI-ESC text ending in 8D (UTF-8 of e.g. 'э' D1 8D) goes out now and is never parsed again as raw input
        if tail_raw and rest_data[-1:] == PRP_FEND:  # == 8D ?
            self._rest_buffer = rest_data[-1:]
            logger.debug(
                f"PRP_RX-!!!: Potenzieller Flag-Start (letztes Byte) gepuffert: {bytearray2hexstr(rest_data[-1:])}")
            logger.debug(
                f"PRP_RX-!!!: Return CLI-Data (Länge: {len(rest_data[:-1])}) HEX: {bytearray2hexstr(rest_data[:-1])}")
            return bytes(rest_data[:-1])

        return bytes(rest_data)

    # Optional: Zugriff auf Meta-Daten für Status-Anzeige (falls nötig)
    @property
    def last_pack_meta(self):
        return self._last_pack_meta

    @property
    def next_pack_meta(self):
        return self._next_pack_meta

    @property
    def comp_pack_meta(self):
        return self._comp_pack_meta

    @property
    def rest_buffer_len(self):
        return len(self._rest_buffer)

    def set_last_pack_meta(self, value):
        self._last_pack_meta = value

    def clear_last_pack_meta(self):
        self._last_pack_meta = None

    def set_comp_pack_meta(self, value):
        self._comp_pack_meta = value

    def clear_comp_pack_meta(self):
        self._comp_pack_meta = None
