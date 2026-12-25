"""
R62 (KOORDINATION>PRP-64): prp.mon_text - the remote monitor frames of a PRP link with their monitor text, rendered
in the core (ax25monitor.monitor_frame_inp is core runtime: User-DB, config), so gui/prp/admin/tab_monitor.py
needs no core import. Conditions of the release:

- admin and local only; the limits of prp.mon_lines (MON_LINES_MAX, MON_LAST_MAX); the text of a frame bounded
- mon_cfg: known keys with their type only
- no AXIP address, no password or clear text of PRP login (23/24) or admin (27) frames - checked for prp.mon_lines
  as well (the same _safe_frame); a frame whose PRP content cannot be read is masked (fail closed)
- rendered in the tasker round like prp.mon_lines (a query that is not slow)

Calls MD<n>xxx, RFC 5737 addresses.
"""
import datetime
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import prp.prp_ui_port_admin as A
from core.ui_port import QUERIES
from core.ui_port.jobs import JobFailed
from core.ui_port.plain import thaw
from core.ui_port.streams import unpack
from prp.prp_const import PRP_FLAG, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP, PRP_OPT_PRP_ADMIN, PRP_OPT_ESC_CLI
from prp.prp_dec_fnc import pack_6bit_int_and_bool
from tests.test_prp_ui_port_chan import _Chan

SECRET = b'pw=Geheim-MD1-4711'          # a test "password" that must never come out of the core


def _prp_bytes(opt, data, tx=True):
    """ one PRP frame: flag, opt byte, length (LE), data, CRC (not checked by the monitor's metadata parser) """
    return PRP_FLAG + pack_6bit_int_and_bool(opt, tx) + len(data).to_bytes(2, 'little') + data + b'\x00\x00'


def _frame(n, payload=b'', items=(), **extra):
    payload = payload or b'hello %d' % n
    return dict({'from_call_str': 'MD3ABC', 'to_call_str': 'MD4XYZ', 'payload': payload, 'payload_len': len(payload),
                 'rx_time': datetime.datetime(2026, 12, 25, 0, 0, n % 60), 'port': 1, 'tx': False,
                 'ctl_flag': 'I', 'ctl_cmd': True, 'ctl_hex': '00', 'ctl_mon_str': 'I00', 'pid_hex': 'F0',
                 'pid_flag': 'Text', 'axip_add': ('192.0.2.7', 10093),
                 'prp_mon': {'dup': False, 'items': [dict(i) for i in items], 'rest': b'' if items else payload},
                 'n': n}, **extra)


def _login_item(opt=PRP_OPT_LOGIN_RESP):
    return {'k': 'frame', 'opt': opt, 'tx': True, 'got': 20, 'total': 20, 'z': False, 'len': 20, 'parts': 1,
            'info': {'detail': 'response', 'lines': [SECRET.decode()]}, 'data': SECRET, 'text': SECRET.decode()}


class _MonText(_Chan):
    def text(self, seq=0, last=0, mon_cfg=None):
        return thaw(A._mon_text(self.core, 1, self.uid, seq, last, mon_cfg))

    def assertNoSecret(self, *answers):
        """ frames unpacked (packed bytes would hide it) and texts: no test password, no AXIP address """
        for answer in answers:
            blob = repr([unpack(f) for f in answer['frames']]) + repr(answer.get('texts')) + repr(answer)
            for needle in (SECRET.decode(), SECRET.hex(), repr(SECRET)[2:-1], 'Geheim', '192.0.2.7'):
                self.assertNotIn(needle, blob)

class TestMonText(_MonText):
    def test_frames_and_texts_after_seq_in_parts(self):
        ring = self.a.prp.mon_ring
        for n in range(A.MON_LINES_MAX + 7):
            ring.append(_frame(n))
        first = self.text()
        self.assertTrue(first['more'])
        self.assertEqual(len(first['frames']), A.MON_LINES_MAX)
        self.assertEqual(len(first['texts']), A.MON_LINES_MAX)
        self.assertIn('MD3ABC to MD4XYZ', first['texts'][0])
        self.assertIn('hello 0', first['texts'][0])
        self.assertTrue(first['texts'][0].startswith('P:1 '))
        rest = self.text(first['seq'])
        self.assertFalse(rest['more'])
        self.assertEqual([unpack(f)['n'] for f in rest['frames']], list(range(A.MON_LINES_MAX, A.MON_LINES_MAX + 7)))
        last = self.text(last=3)
        self.assertEqual(len(last['texts']), 3)
        self.assertEqual(last['seq'], rest['seq'])
        # the same frames and sequence numbers as prp.mon_lines
        lines = thaw(A._mon_lines(self.core, 1, self.uid, 0, 0))
        self.assertEqual(first['frames'], lines['frames'])
        self.assertEqual(first['seq'], lines['seq'])

    def test_settings_reach_the_renderer(self):
        self.a.prp.mon_ring.append(_frame(1))
        auto = self.text(mon_cfg={'decoding': 'Auto'})['texts'][0]
        cp437 = self.text(mon_cfg={'decoding': 'CP437'})['texts'][0]
        self.assertIn('Auto', auto)
        self.assertNotEqual(auto, cp437)

    def test_text_bounded(self):
        big = b'x' * (A.MON_TEXT_MAX * 3)
        self.a.prp.mon_ring.append(_frame(1, payload=big))
        text = self.text()['texts'][0]
        self.assertLessEqual(len(text), A.MON_TEXT_MAX)

    def test_broken_frame_gives_empty_text_others_go_on(self):
        self.a.prp.mon_ring.append(_frame(1, pid_hex='zz'))         # int('zz', 16) fails in the renderer
        self.a.prp.mon_ring.append(_frame(2))
        with self.assertLogs(level='WARNING'):
            texts = self.text()['texts']
        self.assertEqual(texts[0], '')
        self.assertIn('hello 2', texts[1])

    def test_mon_cfg_known_keys_with_type_only(self):
        self.a.prp.mon_ring.append(_frame(1))
        for cfg in ({'nope': True}, {'hex_out': 'yes'}, {'decoding': 5}, {'decoding': 'x' * 21},
                    {'prp_dec': 'loud'}, {'port_name': 'P:9'}):
            with self.subTest(cfg=cfg):
                with self.assertRaises(ValueError):
                    self.text(mon_cfg=cfg)
        self.text(mon_cfg={'aprs_dec': True, 'nr_dec': False, 'hex_out': False, 'distance': False,
                           'decoding': 'Auto', 'prp_dec': 'full'})

    def test_refused_and_registered(self):
        with self.assertRaises(ValueError):
            self.text(last=A.MON_LAST_MAX + 1)
        with self.assertRaises(JobFailed):
            A._mon_text(self.core, 1, 'MD9XXX-other', 0, 0, None)
        q = QUERIES['prp.mon_text']
        self.assertEqual((q.role, q.local_only, q.slow), ('admin', True, False))     # tasker round, like mon_lines
        self.assertEqual((QUERIES['prp.mon_lines'].slow,), (False,))

    def test_no_axip_address(self):
        self.a.prp.mon_ring.append(_frame(1))
        answer = self.text()
        self.assertNotIn('axip_add', unpack(answer['frames'][0]))
        self.assertNoSecret(answer)


class TestPrpSecretsMasked(_MonText):
    """ login (23/24) and admin (27) frames: neither mon_text nor mon_lines carries their payload or lines """
    CASES = (('login_req payload', dict(payload=_prp_bytes(PRP_OPT_LOGIN_REQ, SECRET))),
             ('login_resp payload', dict(payload=_prp_bytes(PRP_OPT_LOGIN_RESP, SECRET))),
             ('admin payload', dict(payload=_prp_bytes(PRP_OPT_PRP_ADMIN, b'\x01\x02' + SECRET))),
             ('login item (continuation)', dict(payload=b'..' + SECRET, items=(_login_item(),))),
             ('admin item', dict(payload=SECRET, items=(_login_item(PRP_OPT_PRP_ADMIN),))))

    def test_masked_in_text_and_lines(self):
        for name, extra in self.CASES:
            with self.subTest(name):
                self.a.prp.mon_ring.append(_frame(1, **extra))
                text = self.text(last=1, mon_cfg={'prp_dec': 'full', 'hex_out': True})
                lines = thaw(A._mon_lines(self.core, 1, self.uid, 0, 1))
                self.assertNoSecret(text, lines)
                if extra.get('items'):
                    self.assertIn('[PRP', text['texts'][0])     # rendered: the header line stays
                for answer in (text, lines):
                    frame = unpack(answer['frames'][0])
                    self.assertEqual(frame['payload'], b'')
                    self.assertTrue(frame['prp_masked'])

    def test_other_prp_frames_unchanged(self):
        """ counter-check: a CLI-ESC frame (readable by design, as in the main monitor) keeps its payload """
        payload = _prp_bytes(PRP_OPT_ESC_CLI, b'hello cli')
        self.a.prp.mon_ring.append(_frame(1, payload=payload))
        frame = unpack(thaw(A._mon_lines(self.core, 1, self.uid, 0, 1))['frames'][0])
        self.assertEqual(frame['payload'], payload)
        self.assertNotIn('prp_masked', frame)

    def test_unreadable_prp_content_masked(self):
        self.a.prp.mon_ring.append(_frame(1, payload=PRP_FLAG + SECRET))
        with mock.patch.object(A, 'decode_prp_metadata', side_effect=ValueError('broken')), \
                self.assertLogs(level='WARNING'):
            answer = self.text(last=1)
        self.assertNoSecret(answer)
        self.assertTrue(unpack(answer['frames'][0])['prp_masked'])

    def test_ring_keeps_the_original(self):
        """ the masking works on a copy: the core's own monitor data stays as it was """
        conf = _frame(1, payload=_prp_bytes(PRP_OPT_LOGIN_RESP, SECRET), items=(_login_item(),))
        self.a.prp.mon_ring.append(conf)
        self.text(last=1)
        self.assertIn(SECRET, conf['payload'])
        self.assertEqual(conf['prp_mon']['items'][0]['data'], SECRET)


if __name__ == '__main__':
    unittest.main()
