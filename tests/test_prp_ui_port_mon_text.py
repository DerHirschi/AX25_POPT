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
    """ a monitor frame; prp_mon only with items (the decoder sets none without PRP) """
    payload = payload or b'hello %d' % n
    conf = dict({'from_call_str': 'MD3ABC', 'to_call_str': 'MD4XYZ', 'payload': payload, 'payload_len': len(payload),
                 'rx_time': datetime.datetime(2026, 12, 25, 0, 0, n % 60), 'port': 1, 'tx': False,
                 'ctl_flag': 'I', 'ctl_cmd': True, 'ctl_hex': '00', 'ctl_mon_str': 'I00', 'pid_hex': 'F0',
                 'pid_flag': 'Text', 'axip_add': ('192.0.2.7', 10093), 'n': n}, **extra)
    if items:
        conf['prp_mon'] = {'dup': False, 'items': [dict(i) for i in items], 'rest': b''}
    return conf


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
        self.assertFalse(first['cut'])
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
        self.assertEqual(len(self.text(last=A.MON_LINES_MAX)['texts']), A.MON_LINES_MAX)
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
            self.text(last=A.MON_LINES_MAX + 1)            # SECURITY>PRP-54 SOLL 1: rendered in the tasker round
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


class TestBudget(_MonText):
    """ SECURITY>PRP-54 SOLL 1: the answer stays within MON_TEXT_BUDGET; the newest kept, the cut reported """
    def fill(self, n=A.MON_LINES_MAX):
        for i in range(n):
            self.a.prp.mon_ring.append(_frame(i, payload=b'%03d' % i + b'y' * 3000))

    def test_large_last(self):
        self.fill()
        with self.assertRaises(ValueError):
            self.text(last=A.MON_LAST_MAX)
        from core.ui_port import wire
        from core.ui_port.queries import RESULT_MAX_BYTES
        raw = A._mon_text(self.core, 1, self.uid, 0, A.MON_LINES_MAX, {'hex_out': True, 'prp_dec': 'full'})
        self.assertLess(len(wire.dumps(raw).encode('utf-8')), RESULT_MAX_BYTES)     # in the wire form
        self.assertTrue(raw['cut'])

    def test_last_keeps_the_newest(self):
        self.fill()
        answer = self.text(last=A.MON_LINES_MAX, mon_cfg={'hex_out': True})
        self.assertTrue(answer['cut'])
        self.assertLess(len(answer['frames']), A.MON_LINES_MAX)
        self.assertEqual(unpack(answer['frames'][-1])['n'], A.MON_LINES_MAX - 1)
        self.assertLessEqual(sum(len(t) for t in answer['texts']), A.MON_TEXT_BUDGET)

    def test_after_seq_goes_on_where_it_was_cut(self):
        self.fill()
        seen, seq = [], 0
        for _round in range(A.MON_LINES_MAX):
            answer = self.text(seq, mon_cfg={'hex_out': True})
            seen += [unpack(f)['n'] for f in answer['frames']]
            seq = answer['seq']
            if not answer['more']:
                break
        self.assertEqual(seen, list(range(A.MON_LINES_MAX)), 'nothing lost, nothing twice')


class TestFragments(_MonText):
    """ SECURITY>PRP-54 MUSS 1: an admin frame over 3 AX.25 frames: the later two have neither the PRP flag nor
    decoder items - on a connection with PRP they are masked too; other connections stay readable """
    def test_admin_frame_in_three_fragments(self):
        for opt in (PRP_OPT_PRP_ADMIN, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP):
            with self.subTest(opt=opt):
                self.setUp()
                self._three_fragments(opt)

    def _three_fragments(self, opt):
        whole = _prp_bytes(opt, b'\x01\x02' + SECRET * 3)
        third = len(whole) // 3
        ring = self.a.prp.mon_ring
        ring.append(_frame(1, payload=whole[:third]))
        ring.append(_frame(2, payload=whole[third:2 * third]))
        ring.append(_frame(3, payload=whole[2 * third:]))
        ring.append(_frame(4, payload=b'other qso', from_call_str='MD5AAA', to_call_str='MD6BBB'))
        text = self.text(last=4, mon_cfg={'prp_dec': 'full', 'hex_out': True})
        lines = thaw(A._mon_lines(self.core, 1, self.uid, 0, 4))
        for answer in (text, lines):
            frames = [unpack(f) for f in answer['frames']]
            self.assertEqual([f['payload'] for f in frames[:3]], [b'', b'', b''])
            self.assertEqual(frames[3]['payload'], b'other qso')
            for f in frames[:3]:
                for part in (whole[i:i + 8] for i in range(8, len(whole) - 8, 8)):
                    self.assertNotIn(part, repr(f).encode('latin-1', 'replace'))
        self.assertNoSecret(text, lines)
        self.assertIn('other qso', text['texts'][3])

    def test_clean_prp_on_the_connection_stays(self):
        """ counter-check: a whole CLI-ESC frame on a PRP connection is clean PRP and keeps its payload """
        ring = self.a.prp.mon_ring
        ring.append(_frame(1, payload=_prp_bytes(PRP_OPT_LOGIN_RESP, SECRET)))
        cli = _prp_bytes(PRP_OPT_ESC_CLI, b'hello cli')
        ring.append(_frame(2, payload=cli))
        frames = [unpack(f) for f in thaw(A._mon_lines(self.core, 1, self.uid, 0, 2))['frames']]
        self.assertEqual(frames[1]['payload'], cli)

    def test_reverse_direction_same_connection(self):
        ring = self.a.prp.mon_ring
        ring.append(_frame(1, payload=_prp_bytes(PRP_OPT_LOGIN_REQ, SECRET)))
        ring.append(_frame(2, payload=SECRET, from_call_str='MD4XYZ', to_call_str='MD3ABC'))
        self.assertEqual(unpack(self.text(last=2)['frames'][1])['payload'], b'')


class TestConnMarker(unittest.TestCase):
    """ the marker per connection is bounded: at most PRP_CONN_MAX connections, the oldest drops, and a deadline """
    def test_bounded_and_deadline(self):
        from prp import prp_mon_ring as R
        ring = R.MonRing()
        prp = {'prp_mon': {'items': []}, 'payload': b''}
        for i in range(R.PRP_CONN_MAX + 5):
            ring._mark(dict(prp, port=1, from_call_str=f'MD{i}AAA', to_call_str='MD1BBB'), now=0.0)
        self.assertEqual(len(ring._prp_conns), R.PRP_CONN_MAX)
        old = {'port': 1, 'from_call_str': 'MD0AAA', 'to_call_str': 'MD1BBB', 'payload': b'x'}
        ring._mark(old, now=1.0)
        self.assertNotIn('prp_conn', old, 'the oldest dropped')
        late = {'port': 1, 'from_call_str': 'MD9AAA', 'to_call_str': 'MD1BBB', 'payload': b'x'}
        ring._mark(late, now=R.PRP_CONN_TTL + 1.0)
        self.assertNotIn('prp_conn', late, 'forgotten after the deadline')
        near = {'port': 1, 'from_call_str': 'MD10AAA', 'to_call_str': 'MD1BBB', 'payload': b'x'}
        ring._mark(near, now=R.PRP_CONN_TTL - 1.0)
        self.assertTrue(near['prp_conn'])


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


class TestMaskedNoteInTheWindow(_MonText):
    """ R62 KANN (SECURITY>PRP-55): the monitor tab says a masked frame is masked, in the window language """
    def test_masked_frame_marked(self):
        from cfg.string_tab_prp import STR_TABLE_PRP as _L
        from gui.prp.admin import tab_monitor as T
        ring = self.a.prp.mon_ring
        ring.append(_frame(1, payload=_prp_bytes(PRP_OPT_LOGIN_REQ, SECRET)))
        ring.append(_frame(2, payload=b'plain on the prp connection'))
        ring.append(_frame(3, payload=b'other qso', from_call_str='MD5AAA', to_call_str='MD6BBB'))
        frames = [unpack(f) for f in self.text(last=3)['frames']]
        for lang in (0, 1):
            with self.subTest(lang=lang), mock.patch.object(T, 'tr', lambda key, lang=lang: _L[key][lang]):
                notes = [T.masked_note(f) for f in frames]
                self.assertIn(_L['prpa_mon_masked'][lang], notes[0])
                self.assertIn(_L['prpa_mon_masked'][lang], notes[1])
                self.assertEqual(notes[2], '', 'counter-check: a frame not masked gets no note')
        self.assertEqual(_L['prpa_mon_masked'][:2], ('maskiert (PRP-Verbindung)', 'masked (PRP connection)'))
        self.assertEqual(len(_L['prpa_mon_masked']), len(_L['prpa_mon_clear']), 'every language')
        self.assertEqual(T.masked_note(None), '')
        self.assertEqual(T.masked_note({'prp_masked': False}), '')


if __name__ == '__main__':
    unittest.main()
