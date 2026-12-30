"""
N20 (LUECKEN_AUDIT_GESAMT): --add-port without a name took the type word as the port's short name (MESHTASTIC,
AX25KERNEL: 10 characters), the port dialog says "short name (max. 4)". Now the defaults are at most 4 characters;
a name given on purpose stays. Values invented (RFC 5737, ports 10093+n).
"""
import unittest

from core import console_port as cp


class ShortName(unittest.TestCase):
    def test_defaults_at_most_four(self):
        for spec in ('AXIP,192.0.2.1,10093', 'KISSTCP,127.0.0.1,10094', 'KISSSER,/dev/ttyUSB0,9600',
                     '6PACK,/dev/ttyUSB0,9600', 'TELNET', 'MESHTASTIC,192.0.2.9,10095',
                     'MESHCORE,192.0.2.9,10096', 'AX25KERNEL,ax0'):
            with self.subTest(spec):
                name = cp.parse_spec(spec)[3]
                self.assertTrue(0 < len(name) <= cp.SHORT_NAME_MAX, name)
        self.assertEqual(cp.parse_spec('MESHTASTIC,192.0.2.9,10095')[3], 'MESH')
        self.assertEqual(cp.parse_spec('AX25KERNEL,ax12345')[3], 'ax12')
        self.assertEqual(cp.short_name('TNC2-EMU'), 'TNC2')

    def test_given_name_stays(self):
        self.assertEqual(cp.parse_spec('AXIP,192.0.2.1,10093,LinkNord')[3], 'LinkNord')

    def test_console_questions(self):
        answers = iter(['MESHTASTIC', '', '', ''])
        spec = cp.ask_spec(input_fnc=lambda _p: next(answers), out=lambda *_a: None)
        self.assertTrue(spec.endswith(',MESH'), spec)


if __name__ == '__main__':
    unittest.main()
