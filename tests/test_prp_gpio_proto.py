"""
PRIO 106 step 2: the messages of remote GPIO (prp/prp_gpio/proto.py, PRP_GPIO.md section 3/4/8): round trips,
format errors, ignored extra bytes and mask bits, names that fit, and the byte budget of section 8.
"""
import unittest

from prp.prp_gpio import proto as P

LAYOUT = P.Layout(read_mask=P.mask_of([4, 17, 22, 23, 24, 27]), out_mask=P.mask_of([17, 22, 23, 24]),
                  set_mask=P.mask_of([17, 22, 23, 24]),
                  limits=tuple(P.PinLimit(p, 3600, 5000, 0) for p in (17, 22, 23, 24)),
                  sensors=(P.Sensor(0, 4, 1), P.Sensor(1, 4, 1), P.Sensor(2, 2, 2), P.Sensor(3, 2, 3),
                           P.Sensor(4, 2, 4), P.Sensor(5, P.PIN_NONE, 5)),
                  names=())


def frame_len(data_len: int, answer: bool) -> int:
    """ as the spec counts it: AX.25 UI head 20, PRP frame 7, appendix B body 13 (answer 17), no escaping """
    return 20 + 7 + (17 if answer else 13) + data_len


class RequestTest(unittest.TestCase):
    def test_round_trips(self):
        self.assertEqual(P.decode_request(P.req_list(0x12345678)), (P.T_LIST, {'crc': 0x12345678}))
        self.assertEqual(P.decode_request(P.req_read(7)), (P.T_READ, {'crc': 7}))
        self.assertEqual(P.decode_request(P.req_sens(0)), (P.T_SENS, {'crc': 0}))
        self.assertEqual(P.decode_request(P.req_pulse(17, 1500)), (P.T_PULSE, {'pin': 17, 'ms': 1500}))
        entries = [(17, 1, 600), (22, 0, 0)]
        self.assertEqual(P.decode_request(P.req_set(entries)), (P.T_SET, {'entries': entries}))

    def test_format_errors(self):
        for bad in (b'', b'\x01\x00', b'\x03\x00', b'\x03\x09' + b'\0' * 36, b'\x03\x01\x11\x02\x00\x00',
                    b'\x03\x02\x11\x01\x00\x00', b'\x04\x11\x00\x00', b'\x04\x11'):
            with self.subTest(bad=bad), self.assertRaises(P.FormatError):
                P.decode_request(bad)

    def test_unknown_type(self):
        for typ in (0x00, 0x06, 0x7F, 0x81):
            with self.assertRaises(P.UnknownType):
                P.decode_request(bytes((typ, 0, 0, 0, 0)))

    def test_extra_bytes_ignored(self):
        """ section 8: fields of later versions come after the known ones """
        self.assertEqual(P.decode_request(P.req_read(5) + b'\x99\x98'), (P.T_READ, {'crc': 5}))
        self.assertEqual(P.decode_request(P.req_pulse(3, 1000) + b'\x01'), (P.T_PULSE, {'pin': 3, 'ms': 1000}))

    def test_encode_refuses_bad_values(self):
        for bad in ([], [(1, 1, 0)] * 9):
            with self.assertRaises(P.FormatError):
                P.req_set(bad)
        with self.assertRaises(P.FormatError):
            P.req_set([(1, 2, 0)])
        with self.assertRaises(P.FormatError):
            P.req_pulse(1, 0)


class AnswerTest(unittest.TestCase):
    def test_list_round_trip_and_crc(self):
        body = P.layout_body(LAYOUT)
        crc = P.layout_crc(body)
        ans = P.decode_answer(P.ans_list(P.ST_OK, crc, body), P.T_LIST)
        self.assertEqual((ans.status, ans.fields['svc_ver'], ans.fields['crc']), (P.ST_OK, 1, crc))
        self.assertEqual(ans.fields['layout'], LAYOUT)
        self.assertEqual(ans.fields['body_crc'], crc)
        same = P.decode_answer(P.ans_list(P.ST_UNCHANGED, crc, body), P.T_LIST)
        self.assertEqual((same.status, same.fields['layout']), (P.ST_UNCHANGED, None))
        self.assertEqual(len(P.ans_list(P.ST_UNCHANGED, crc, body)), 7)

    def test_set_mask_changes_crc(self):
        """ T6: SET_MASK is in the CRC, so a new grant changes it """
        no_set = LAYOUT._replace(set_mask=0)
        self.assertNotEqual(P.layout_crc(P.layout_body(LAYOUT)), P.layout_crc(P.layout_body(no_set)))

    def test_read_round_trip(self):
        data = P.ans_read(P.ST_LAYOUT_CHANGED, 9, P.mask_of([17]), P.mask_of([17, 22]), 12, [(17, 590)])
        ans = P.decode_answer(data, P.T_READ)
        self.assertEqual(ans.status, P.ST_LAYOUT_CHANGED)
        self.assertEqual(ans.fields, {'crc': 9, 'level': 1 << 17, 'valid': (1 << 17) | (1 << 22), 'age_s': 12,
                                      'held': [(17, 590)]})

    def test_mask_bits_28_to_31_ignored(self):
        data = bytearray(P.ans_read(P.ST_OK, 0, 0, 0, 0))
        data[6] = 0xF0                                  # bits 28-31 of LEVEL
        self.assertEqual(P.decode_answer(bytes(data), P.T_READ).fields['level'], 0)
        self.assertEqual(P.mask_of([28, 31, -1, 3]), 1 << 3)

    def test_set_and_pulse(self):
        data = P.ans_set(P.ST_OK, [(17, P.R_DONE, 1), (5, P.R_NOT_RELEASED, None)], 1 << 17)
        ans = P.decode_answer(data, P.T_SET, n_set=2)
        self.assertEqual(ans.fields['results'], [(17, 0, 1), (5, 1, P.LEVEL_UNKNOWN)])
        self.assertEqual(ans.fields['level'], 1 << 17)
        with self.assertRaises(P.FormatError):
            P.decode_answer(data[:-1], P.T_SET, n_set=2)
        pulse = P.decode_answer(P.ans_pulse(P.ST_OK, 23, P.R_DONE, True), P.T_PULSE)
        self.assertEqual(pulse.fields, {'pin': 23, 'result': 0, 'level': 1})

    def test_sens_none_and_stale(self):
        data = P.ans_sens(P.ST_OK, 3, 40, [(0, 215, False), (1, None, False), (2, -55, True), (3, 99999, False)])
        ans = P.decode_answer(data, P.T_SENS)
        self.assertEqual(ans.fields['values'], [(0, 215, False), (1, None, False), (2, -55, True),
                                                (3, 0x7FFF, False)])
        self.assertEqual(ans.fields['age_s'], 40)

    def test_error_answer_ends_after_status(self):
        for typ in P.TYPES:
            ans = P.decode_answer(P.ans_error(typ, P.ST_NO_READ_RIGHT), typ)
            self.assertEqual((ans.status, ans.fields), (P.ST_NO_READ_RIGHT, {}))
        unknown = P.decode_answer(bytes((P.T_READ | P.ANSWER, 0x7E)), P.T_READ)
        self.assertEqual(unknown.status, 0x7E)                  # shown as "refused (code n)"

    def test_wrong_answer_type_or_short(self):
        with self.assertRaises(P.FormatError):
            P.decode_answer(P.ans_pulse(0, 1, 0, 0), P.T_READ)
        with self.assertRaises(P.FormatError):
            P.decode_answer(b'\x82', P.T_READ)
        with self.assertRaises(P.FormatError):
            P.decode_answer(P.ans_read(0, 0, 0, 0, 0)[:-2], P.T_READ)

    def test_answer_extra_bytes_ignored(self):
        ans = P.decode_answer(P.ans_pulse(P.ST_OK, 23, P.R_DONE, 0) + b'\x01\x02', P.T_PULSE)
        self.assertEqual(ans.fields['pin'], 23)


class NamesTest(unittest.TestCase):
    def test_names_fit_or_are_left_out(self):
        names = tuple((p, f'Relais{p:02d}') for p in range(P.PIN_COUNT))
        body = P.layout_body(LAYOUT._replace(names=names))
        self.assertLessEqual(7 + len(body), P.DATA_MAX)
        got = P.decode_layout(body).names
        self.assertTrue(0 < len(got) < len(names))
        self.assertEqual(got, names[:len(got)])                 # in pin order, the rest left out

    def test_bad_names_never_sent(self):
        """ SOLL 4 at the Pi: only printable names; counter-check: plain names and umlauts go """
        bad = ((17, 'a\x1bb'), (22, 'x‮y'), (23, 'zu-lang-123'), (24, ''), (4, 'r\nx'))
        good = ((2, 'Lüfter'), (3, 'Tür 1'))
        got = dict(P.decode_layout(P.layout_body(LAYOUT._replace(names=bad + good))).names)
        self.assertEqual(got, {2: 'Lüfter', 3: 'Tür 1'})
        self.assertFalse(P.name_ok('ab⁦'))
        self.assertTrue(P.name_ok('Pumpe'))


class BudgetTest(unittest.TestCase):
    """ section 8: the numbers of the table; every message is one frame of DATA <= 200 """

    def test_table(self):
        body = P.layout_body(LAYOUT)
        named = P.layout_body(LAYOUT._replace(names=tuple((p, 'Name%04d' % p) for p in (17, 22, 23, 24))))
        cases = [
            ('request', P.req_read(0), 5, 45, False),
            ('list unchanged', P.ans_list(P.ST_UNCHANGED, 0), 7, 51, True),
            ('list', P.ans_list(P.ST_OK, 0, body), 63, 107, True),
            ('list names', P.ans_list(P.ST_OK, 0, named), 103, 147, True),
            ('read', P.ans_read(0, 0, 0, 0, 0), 17, 61, True),
            ('read 2 timers', P.ans_read(0, 0, 0, 0, 0, [(1, 1), (2, 2)]), 23, 67, True),
            ('sens 6', P.ans_sens(0, 0, 0, [(k, 1, False) for k in range(6)]), 27, 71, True),
            ('set 1', P.req_set([(17, 1, 600)]), 6, 46, False),
            ('set 8', P.req_set([(k, 1, 600) for k in range(8)]), 34, 74, False),
            ('set answer 1', P.ans_set(0, [(17, 0, 1)], 0), 9, 53, True),
            ('set answer 8', P.ans_set(0, [(k, 0, 1) for k in range(8)], 0), 30, 74, True),
            ('pulse', P.req_pulse(17, 1000), 4, 44, False),
            ('pulse answer', P.ans_pulse(0, 17, 0, 1), 5, 49, True),
        ]
        for name, data, n, frame, answer in cases:
            with self.subTest(name):
                self.assertEqual((len(data), frame_len(len(data), answer)), (n, frame))

    def test_largest_list_fits(self):
        big = P.Layout(P.PIN_MASK_USED, P.PIN_MASK_USED, P.PIN_MASK_USED,
                       tuple(P.PinLimit(p, 1, 1, 0) for p in range(P.PIN_COUNT)),
                       tuple(P.Sensor(k, 4, 1) for k in range(20)))
        body = P.layout_body(big)
        self.assertEqual(7 + len(body), 153)                    # 16 pins, 12 sensors, no names
        self.assertLessEqual(len(P.ans_list(P.ST_OK, 0, body)), P.DATA_MAX)


if __name__ == '__main__':
    unittest.main()
