"""
Phase 6 (R1): 8D 81 im Klartext darf weder Text verschlucken noch den Block verwerfen.
Escape-Regel erkennt falsche Köpfe sofort, CRC-Fehler führen zum Resync ab dem nächsten Byte.
"""
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_rx_processor import PRP_RX_Processor
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_errors import PrpDecodeError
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
            raise PrpDecodeError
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


def test_protocol_handler_crc_raises_prp_decode_error():
    h = PRPProtocolHandler.__new__(PRPProtocolHandler)
    h._prp_root = Mock(uid='U')
    bad = bytearray(ENC.frame(26, True, b'\x08\x01\x01'))
    bad[-1] ^= 1
    try:
        h.decode_and_dispatch(bytes(bad))
    except PrpDecodeError:
        return
    raise AssertionError('CRC-Fehler nicht erkannt')


def test_crc_resync_works_without_builtin_encodingwarning():
    """ Python 3.8/3.9 have no builtin EncodingWarning: the RX error path must not need it """
    import builtins
    saved = builtins.__dict__.pop('EncodingWarning', None)
    try:
        root = _Root()
        rxp = PRP_RX_Processor(root)
        good = ENC.frame(26, True, b'\x08\x01\x01')
        fake = b'\x8d\x81\x1a\x03\x00abc\x00\x00'
        out = rxp.process(b'a ' + fake + b' b ' + good + b'c')
        assert root.frames == [good]
        assert out == b'a ' + fake + b' b c'
    finally:
        if saved is not None:
            builtins.EncodingWarning = saved


def test_prp_decode_error_is_not_a_value_error():
    """ The RX processor catches ValueError first: a CRC error must still resync, not drop """
    assert issubclass(PrpDecodeError, Exception)
    assert not issubclass(PrpDecodeError, ValueError)


def test_prp_code_uses_no_encodingwarning():
    import os
    import re
    base = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'prp')
    hits = []
    for top, _dirs, files in os.walk(base):
        for name in files:
            if name.endswith('.py') and name != 'prp_errors.py':
                path = os.path.join(top, name)
                with open(path, encoding='utf-8') as f:
                    for no, line in enumerate(f, 1):
                        if re.search(r'\bEncodingWarning\b', line.split('#')[0]):
                            hits.append(f'{path}:{no}')
    assert not hits, hits

class _UnpackRoot(_Root):
    """ prp_rx_process unpacks the frame to CLI text, as CLI-ESC does """
    def __init__(self, text):
        super().__init__()
        self.text = text

    def prp_rx_process(self, frame):
        super().prp_rx_process(frame)
        return self.text


def test_unpacked_text_ending_in_8d_goes_out_at_once():
    """ R72 bug hunt B6: CLI-ESC text whose last byte is 8D (UTF-8 'э' = D1 8D) is not held back as a flag start
    and not parsed again with the next chunk """
    text = 'Привет мэ'.encode('utf-8')
    assert text[-1:] == b'\x8d'
    root = _UnpackRoot(text)
    rxp = PRP_RX_Processor(root)
    frame = ENC.frame(26, True, b'\x08\x01\x01')
    assert rxp.process(frame) == text
    assert rxp.rest_buffer_len == 0
    root.text = b''
    assert rxp.process(b'\x81 next') == b'\x81 next'                 # not joined into a false header


def test_raw_8d_at_the_end_still_waits():
    """ counter-check: a raw 8D as the last input byte may start a flag in the next chunk: it waits """
    root = _Root()
    rxp = PRP_RX_Processor(root)
    frame = ENC.frame(26, True, b'\x08\x01\x01')
    assert rxp.process(b'text ' + frame[:1]) == b'text '
    assert rxp.rest_buffer_len == 1
    assert rxp.process(frame[1:]) == b''
    assert root.frames == [frame]


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())

