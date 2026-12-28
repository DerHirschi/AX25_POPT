"""
R78 (KOORDINATION>GUI-2-99): the connect timeout row of the port dialog (DEV-Core dd0b3cbe7) speaks all 11
languages - before only de/en, the 9 others showed the English text.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest


class TestTcpConnectTexts(unittest.TestCase):
    def test_every_language_its_own_text(self):
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU as tab
        for key in ('t2e_tcp_connect', 't2e_tcp_connect_tip'):
            with self.subTest(key=key):
                texts = tab[key]
                self.assertEqual(len(texts), 11)
                self.assertTrue(all(texts))
                self.assertEqual(len(set(texts)), 11, 'a language still shows another one')

    def test_limits_in_the_tip_match_the_port_limits(self):
        from ax25.ax25_ports.port_limits import PORT_LIMITS
        from cfg.string_tab_tnc2emu import STR_TABLE_TNC2EMU as tab
        low, high = PORT_LIMITS['parm_tcp_connect_timeout']
        for text in tab['t2e_tcp_connect_tip']:
            with self.subTest(text=text[:30]):
                self.assertIn(str(low), text)
                self.assertIn(str(high), text)


if __name__ == '__main__':
    unittest.main()
