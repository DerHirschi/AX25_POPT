"""
Phase 6 (R1): 8D 81 im Klartext darf weder Text verschlucken noch den Block verwerfen.
Escape-Regel erkennt falsche Köpfe sofort, CRC-Fehler führen zum Resync ab dem nächsten Byte.
"""
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_rx_processor import PRP_RX_Processor
from prp.prp_protocol_handler import PRPProtocolHandler
from tests.test_prp_mon_decoder import ENC


class _Root:
    """ prp_rx_process wie PRPremote: CRC-Prüfung im echten ProtocolHandler-Code """
    def __init__(self):
        self.frames = []
        self.prp_cli_esc = Mock()

    def prp_rx_process(self, frame):
        frame = bytes(frame)
        from fnc.crc_fnc import crc16_ccitt
        if crc16_ccitt(frame[2:-2]) != frame[-2:]:
            raise EncodingWarning
        self.frames.append(frame)
        return b''


def test_phantom_header_with_raw_8d_releases_text_at_once():
    root = _Root()
    rxp = PRP_RX_Processor(root)
    text = b'Preis \x8d\x81\x1a\x30\x75 dann \x8d weiter\r'     # OPT 26, Länge 30000
    out = rxp.process(text)
    assert out == text and rxp.rest_buffer_len == 0


def test_crc_error_resyncs_and_keeps_following_frame_and_text():
    root = _Root()
    rxp = PRP_RX_Processor(root)
    good = ENC.frame(26, True, b'\x08\x01\x01')
    fake = b'\x8d\x81\x1a\x03\x00abc\x00\x00'                    # plausibel, CRC falsch
    out = rxp.process(b'vorher ' + fake + b' mitte ' + good + b'nachher')
    assert root.frames == [good]
    assert out == b'vorher ' + fake + b' mitte nachher'


def test_real_frames_still_pass_escape_check():
    root = _Root()
    rxp = PRP_RX_Processor(root)
    payload = bytes(range(256)) * 3
    frame = ENC.frame(62, True, payload, compress=False)
    assert b'\x8f\x92' in frame
    for k in range(0, len(frame), 50):                            # in Stücken
        rxp.process(frame[k:k + 50])
    assert root.frames == [frame]


def test_protocol_handler_crc_raises_encoding_warning():
    h = PRPProtocolHandler.__new__(PRPProtocolHandler)
    h._prp_root = Mock(uid='U')
    bad = bytearray(ENC.frame(26, True, b'\x08\x01\x01'))
    bad[-1] ^= 1
    try:
        h.decode_and_dispatch(bytes(bad))
    except EncodingWarning:
        return
    raise AssertionError('CRC-Fehler nicht erkannt')


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
