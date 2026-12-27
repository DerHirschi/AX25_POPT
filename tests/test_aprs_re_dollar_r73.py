"""R73 RE-DOLLAR (Testwache, RE_MATCH_DOLLAR_R72): the seven match/search patterns of ax25aprs/ that ended in '$'
end in \\Z now - '$' also matches before a final '\\n', so 'MD1ABC\\n' passed as a call, 'WIDE1-1\\n' as an alias.

Per pattern the counter check with a final '\\n'. Where the input may legitimately end with '\\r\\n' (the message
text of an APRS-IS or TNC line: _MSG_NO, _REPLY_ACK_RAW) the pattern's own \\s* takes it - unchanged, tested too.
Path elements and calls never carry one (_path_list strips each element). Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest

from ax25aprs import aprs_bln_users, aprs_msg_route, aprs_msg_store, aprs_tracer_model

NL = ('\n', '\r\n')


class TestCalls(unittest.TestCase):
    def test_bln_user_call(self):
        self.assertTrue(aprs_bln_users.valid_user_call('MD1ABC'))
        for nl in NL:
            with self.subTest(nl=nl):
                self.assertIsNone(aprs_bln_users._CALL_RE.match('MD1ABC' + nl))
                self.assertFalse(aprs_bln_users.valid_user_call('MD1ABC' + nl))


class TestPathPatterns(unittest.TestCase):
    def test_alias(self):
        self.assertTrue(aprs_msg_route.is_alias('WIDE1-1'))
        self.assertTrue(aprs_msg_route.is_alias('WIDE2-2*'))
        for nl in NL:
            with self.subTest(nl=nl):
                self.assertIsNone(aprs_msg_route._ALIAS.match('WIDE1-1' + nl))
                self.assertFalse(aprs_msg_route.is_alias('WIDE1-1' + nl))

    def test_q_construct(self):
        for mod in (aprs_msg_route, aprs_tracer_model):
            with self.subTest(mod=mod.__name__):
                self.assertTrue(mod._Q_CONSTRUCT.match('qAR'))
                for nl in NL:
                    self.assertIsNone(mod._Q_CONSTRUCT.match('qAR' + nl))

    def test_fillin(self):
        self.assertTrue(aprs_tracer_model._FILLIN.match('WIDE1-1'))
        for nl in NL:
            with self.subTest(nl=nl):
                self.assertIsNone(aprs_tracer_model._FILLIN.match('WIDE1-1' + nl))

    def test_path_still_parsed(self):
        """ a path as it comes (elements stripped): the roles as before """
        digis = aprs_tracer_model.path_digis(['MD2DIG*', 'WIDE1*', 'WIDE2-1', 'qAR', 'MD3IGT'])
        self.assertEqual([(d['call'], d['role']) for d in digis], [('MD2DIG', 'fillin')])
        self.assertEqual(aprs_msg_route._path_list('MD2DIG*,qAr,MD3IGT\n'), ['MD2DIG*', 'qAr', 'MD3IGT'])


class TestMessageNumber(unittest.TestCase):
    """ the message text may end with the line's '\\r\\n': still a number (\\s*), nothing breaks """
    def test_msg_no(self):
        for tail in ('', ' ') + NL:
            with self.subTest(tail=tail):
                self.assertEqual(aprs_msg_store.split_msg_no('hi{12}AB' + tail), ('hi', '12', 'AB'))
                self.assertEqual(aprs_msg_store.split_msg_no('hi{12' + tail), ('hi', '12', None))
        self.assertEqual(aprs_msg_store.split_msg_no('hi{12}AB\nx'), ('hi{12}AB\nx', None, None))   # not at the end

    def test_reply_ack_field(self):
        for tail in ('',) + NL:
            with self.subTest(tail=tail):
                self.assertEqual(aprs_msg_store.reply_ack_field('MD1AAA>APRS::MD9OWN   :hi{12}AB' + tail), '12}AB')
        self.assertIsNone(aprs_msg_store._REPLY_ACK_RAW.search('hi{12}AB\nx'))
        for pat in (aprs_msg_store._MSG_NO, aprs_msg_store._REPLY_ACK_RAW):
            self.assertTrue(pat.pattern.endswith(r'\s*\Z'))


if __name__ == '__main__':
    unittest.main()
