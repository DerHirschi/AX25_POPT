import cli  # noqa: F401  (import order)
"""
R66 hunt (fuzz of DefaultCLI._cmd_connect): only the first VIA/VI/V was taken off; 'C MD2ABC via MD3DIG via
MD4DIG' sent a digi named VIA (call_ok('VIA') is True) and ended with Busy after N2. The connect grammar
(WEITER_CONNECT.md 2) has one VIA: a second one is refused like a bad digi; 'C VIA ...' has no destination.
Invented calls.
"""
import unittest

from test_cli_dup_digi import TestConnectDuplicateDigi


class TestViaTwice(TestConnectDuplicateDigi):
    def test_second_via_refused(self):
        for words in (('MD2ABC', 'via', 'MD3DIG', 'via', 'MD4DIG'), ('MD2ABC', 'v', 'MD3DIG', 'VI', 'MD4DIG'),
                      ('MD2ABC', 'via', 'MD3DIG,via,MD4DIG'), ('MD2ABC', 'MD3DIG', 'VIA', '0')):
            with self.subTest(words=words):
                out, nc = self.connect(*words)
                nc.assert_not_called()
                self.assertIn('VI', out.upper())
                self.assertNotIn('Busy', out)

    def test_via_as_destination_refused(self):
        for dest in ('VIA', 'vi'):
            with self.subTest(dest=dest):
                out, nc = self.connect(dest, 'MD3DIG')
                nc.assert_not_called()

    def test_one_via_still_works(self):
        out, nc = self.connect('MD2ABC', 'via', 'MD3DIG', 'MD4DIG')
        nc.assert_called_once()
        self.assertEqual(nc.call_args.kwargs['via_calls'], ['MD3DIG', 'MD4DIG'])


del TestConnectDuplicateDigi

if __name__ == '__main__':
    unittest.main()
