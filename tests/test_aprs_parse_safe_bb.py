"""
BB-01 / BB-02 (R82, test watch fuzz tests/bb_tools): an exception of aprslib other than UnknownFormat /
ParseError on a foreign packet - IndexError for a body of only '{P', NameError 'parse_thirdparty' for a nested
third-party packet (seed 83, cases 47750 and 92192) - stopped RF receive, the monitor line and APRS-IS parse.
ax25aprs.aprs_parse_safe.parse is the one aprslib.parse(): such an exception becomes aprslib.ParseError
('not readable'), counted and logged throttled. Needs aprslib (skipped without). Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

try:
    import aprslib
except ImportError:     # pragma: no cover - test hosts have it (suite.sh)
    aprslib = None

from aprs_fakes import CfgStore, FakeHandler, FakeIS, aprs_cfg_patch, ais_cfg, ax25_conf, digi_cfg, \
    igate_cfg, make_aprs_main

BB01 = b'{P'
BB02 = (b'}MD3CCC>MD2BBB,TCPIP,MD1ABC*:}|y\xaf\x9b\x8d:MD4D-',        # seed 83, case 47750
        b'}MD3CCC>MD2BBB,TCPIP,MD1ABC*:}MD3CCC>MD2BBB,TCPIP,MD1ABC*:')  # seed 83, case 92192
ALL = (BB01,) + BB02
APRS_ERRORS = () if aprslib is None else (aprslib.ParseError, aprslib.UnknownFormat)


def line(payload: bytes) -> str:
    return 'MD1ABC>APRS,MD2DIG*:' + payload.decode('latin-1')


def conf(payload: bytes) -> dict:
    return dict(ax25_conf('MD1ABC', 'APRS', ['MD2DIG*'], ''), payload=payload)


@unittest.skipIf(aprslib is None, 'aprslib missing')
class OnePlace(unittest.TestCase):
    def setUp(self):
        # the warning is throttled per exception type: the test looks at the call, not at the log output
        p = mock.patch('ax25aprs.aprs_parse_safe.log_throttled')
        self.log = p.start()
        self.addCleanup(p.stop)

    def test_bb01_repro_is_a_parse_error(self):
        from ax25aprs import aprs_dec, aprs_parse_safe
        before = aprs_parse_safe.unreadable()
        with self.assertRaises(aprslib.ParseError):
            aprs_dec.parse_aprs_with_fallback('MD1ABC>APRS:{P')
        self.assertGreaterEqual(aprs_parse_safe.unreadable(), before)     # aprslib 0.7.2: IndexError, counted

    def test_foreign_exception_counted_and_logged(self):
        """ independent of the aprslib version: any exception of aprslib.parse() other than its own """
        from ax25aprs import aprs_parse_safe
        for error in (IndexError('x'), NameError('parse_thirdparty'), KeyError('k'), ValueError('v')):
            before = aprs_parse_safe.unreadable()
            self.log.reset_mock()
            with self.subTest(error=type(error).__name__), mock.patch('aprslib.parse', side_effect=error):
                with self.assertRaises(aprslib.ParseError) as ctx:
                    aprs_parse_safe.parse('MD1ABC>APRS:!x')
                self.assertEqual(aprs_parse_safe.unreadable(), before + 1)
                self.assertIs(ctx.exception.__cause__, error)
                self.assertEqual(self.log.call_count, 1)
                self.assertEqual(self.log.call_args[0][2], ('aprs_parse_crash', type(error).__name__))
                self.assertIn(type(error).__name__, self.log.call_args[0][3])

    def test_aprslib_errors_pass_unchanged(self):
        from ax25aprs import aprs_parse_safe
        for error in (aprslib.UnknownFormat('u', 'p'), aprslib.ParseError('e', 'p')):
            with self.subTest(error=type(error).__name__), mock.patch('aprslib.parse', side_effect=error):
                before = aprs_parse_safe.unreadable()
                with self.assertRaises(type(error)) as ctx:
                    aprs_parse_safe.parse('MD1ABC>APRS:!x')
                self.assertIs(ctx.exception, error)
                self.assertEqual(aprs_parse_safe.unreadable(), before)
                self.log.assert_not_called()

    def test_every_entry_survives_the_repros(self):
        """ RF parse, monitor text, APRS-IS parse, the dialog helper and the APRS server: no exception out """
        from ax25aprs import aprs_checks, aprs_dec, aprs_is_override
        from ax25aprs.aprs_server import APRSServer
        for payload in ALL:
            with self.subTest(payload=payload):
                errors = []
                self.assertEqual(aprs_dec.parse_aprs_fm_ax25frame(conf(payload), on_error=lambda *a: errors.append(a)),
                                 {})
                self.assertTrue(errors)
                self.assertIsInstance(aprs_dec.format_aprs_f_monitor(ax25frame_conf=conf(payload),
                                                                     own_locator='JO52AA'), str)
                try:
                    aprs_is_override.parse(line(payload))
                except APRS_ERRORS:
                    pass
                self.assertEqual(aprs_checks.parse_aprs_fm_aprsframe(line(payload)), {})
                self.assertIsNone(APRSServer._parse(line(payload)))

    def test_foreign_exception_in_every_entry(self):
        """ the same with aprslib.parse() patched to raise (a later aprslib may have other bugs) """
        from ax25aprs import aprs_checks, aprs_dec, aprs_is_override
        with mock.patch('aprslib.parse', side_effect=IndexError('string index out of range')):
            self.assertEqual(aprs_dec.parse_aprs_fm_ax25frame(conf(b'!x')), {})
            self.assertIsInstance(aprs_dec.format_aprs_f_monitor(ax25frame_conf=conf(b'!x'), own_locator=''), str)
            with self.assertRaises(APRS_ERRORS):
                aprs_is_override.parse(line(b'!x'))
            self.assertEqual(aprs_checks.parse_aprs_fm_aprsframe(line(b'!x')), {})
        self.assertTrue(self.log.called)


@unittest.skipIf(aprslib is None, 'aprslib missing')
class StationRx(unittest.TestCase):
    """ the real APRSmain: the RF receive of the port does not see the exception (it would count as a port loop
    error, and the digi part of rx_handler was skipped for the frame) """

    def setUp(self):
        self.store = CfgStore(ais=ais_cfg(ais_call='MD9OWN'), digi=digi_cfg(digi_ports=[]),
                              igate=igate_cfg(igate_ports=[]))
        p = aprs_cfg_patch(self.store)
        p.__enter__()
        self.addCleanup(p.__exit__, None, None, None)
        self.main, _ = make_aprs_main(FakeHandler())
        self.main._ais = FakeIS()
        p = mock.patch('ax25aprs.aprs_parse_safe.log_throttled')
        self.log = p.start()
        self.addCleanup(p.stop)

    def test_rf_rx_of_the_repros(self):
        for payload in ALL:
            with self.subTest(payload=payload):
                self.main.aprs_ax25frame_rx(0, conf(payload))
        self.log.reset_mock()
        with mock.patch('aprslib.parse', side_effect=NameError('parse_thirdparty')):
            self.main.aprs_ax25frame_rx(0, conf(b'!x'))
        self.assertTrue(self.log.called)
        self.main.aprs_ax25frame_rx(0, conf(b'>still here'))         # next frame read as before


if __name__ == '__main__':
    unittest.main()
