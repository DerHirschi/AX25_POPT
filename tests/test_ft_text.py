"""
ft_text (F5.3 step 2): text lines of the FT status for the CLI command FT - width, ASCII symbols, peer text
cleaned, numbering, empty lists. No display, no PoPT start.
"""
import unittest

from ax25.ax25_ft import ft_text
from cfg.string_tab_ft import STR_TABLE_FT


def getter(lang=0):
    return lambda key: STR_TABLE_FT[key][lang] if key in STR_TABLE_FT else key


DE, EN = getter(0), getter(1)


def row(**kw):
    base = dict(key=1, ch=2, dir='RX', call='MD2XYZ', direct=True, target='logbuch_1.adi', name='logbuch.adi',
                proto='YappC', pct=24.9, done=12000, size=48211, spent=312, left=None, baud=940,
                bar='x', rest='', state='ft_st_pause', ask=None, wait=0)
    base.update(kw)
    return base


class TestClean(unittest.TestCase):
    def test_symbols_and_controls(self):
        self.assertEqual(ft_text.clean('✓ fertig'), 'ok fertig')
        self.assertEqual(ft_text.clean('‖ Pause'), '|| Pause')
        self.assertEqual(ft_text.clean('↓ Empfang'), 'Empfang')
        self.assertEqual(ft_text.clean('a\x1b[31mb\rc'), 'a?[31mb?c')
        self.assertEqual(ft_text.clean('Grüße 😀 ☢'), 'Grüße ? ?')
        self.assertEqual(ft_text.clean(None), '')

    def test_other_scripts_stay(self):
        """ F5.2: translated texts (Cyrillic, Czech, Polish) stay; wide characters, emoji, marks do not """
        self.assertEqual(ft_text.clean('Передача ↓ zpráva łódź'), 'Передача  zpráva łódź')
        self.assertEqual(ft_text.clean('文件 ☺ e\u0301 \u202ex'), '?? ? e? ?x')

    def test_cut(self):
        self.assertEqual(ft_text.clean('abcdefgh', 5), 'abcd~')
        self.assertEqual(ft_text.clean('abcde', 5), 'abcde')

    def test_bar(self):
        self.assertEqual(ft_text.ascii_bar(80.8), '########..  80%')
        self.assertEqual(ft_text.ascii_bar('x'), '..........   0%')
        self.assertEqual(ft_text.ascii_bar(500), '########## 100%')


class TestLines(unittest.TestCase):
    def assert_plain(self, lines):
        for line in lines:
            self.assertLessEqual(len(line), ft_text.WIDTH, line)
            self.assertTrue(all(c.isprintable() and ord(c) <= 0xFF for c in line), line)

    def test_list(self):
        rows = [row(dir='TX', call='MD1ABC', name='karte_jn58.png', proto='DIDADIT', pct=80.8, state='ft_st_run'),
                row(), row(name='x' * 200, call='MD3QRS', bar='', state='ft_st_ask')]
        for get in (DE, EN):
            lines = ft_text.list_lines(rows, get)
            self.assertEqual(len(lines), 4)
            self.assert_plain(lines)
            self.assertTrue(lines[1].startswith('1  2  TX MD1ABC    karte_jn58.~ DIDADIT ######..  80% '), lines[1])
            self.assertTrue(lines[2].startswith('2  2  RX '))
            self.assertIn('|| ', lines[2])
            self.assertIn('xxxxxxxxxxx~ ', lines[3])           # long name cut
            self.assertNotIn('#', lines[3])                    # no bar while asking
        self.assertTrue(ft_text.list_lines(rows, DE)[0].startswith('Nr Ch    Call      Datei        Proto   Fortschritt'))
        self.assertTrue(ft_text.list_lines(rows, DE)[3].endswith('? wartet auf Ihre Antwort'))
        self.assertEqual(ft_text.list_lines([], DE), [])

    def test_hostile_peer_text(self):
        lines = ft_text.list_lines([row(call='MD1\x07AB', name='a\x1b]0;x\x07.txt\n2')], EN)
        self.assert_plain(lines)
        self.assertNotIn('\x1b', ''.join(lines))

    def test_details(self):
        lines = ft_text.detail_lines(2, row(), DE)
        self.assert_plain(lines)
        self.assertTrue(lines[0].startswith('#2  RX  logbuch.adi'))
        self.assertIn('12000 / 48211 B', lines[2])
        self.assertIn('--:--', lines[2])
        self.assertIn('-> logbuch_1.adi', lines[-1])
        tx = ft_text.detail_lines(1, row(dir='TX', target='', wait=30), EN)
        self.assertTrue(tx[-1].strip().endswith('30 s'))

    def test_asks(self):
        asks = [dict(ask_id=7, ch_index=3, call='MD3QRS', name='afu_tools.zip', size=9123456, remaining=41)]
        lines = ft_text.ask_lines(asks, DE)
        self.assert_plain(lines)
        self.assertTrue(lines[1].startswith('1  3  MD3QRS    afu_tools.zip'))
        self.assertIn('8.70 MiB', lines[1])
        self.assertTrue(lines[1].endswith('41 s'))
        self.assertEqual(ft_text.ask_lines([], DE), [])

    def test_history(self):
        rows = [dict(time='21.12. 03:34', dir='RX', call='MD3QRS', name='setup.exe', result='ft_st_REFUSED',
                     reason='File too large'),
                dict(time='21.12. 02:34', dir='TX', call='MD2XYZ', name='karte.png', result='ft_st_DONE', reason='')]
        lines = ft_text.history_lines(rows, DE)
        self.assert_plain(lines)
        self.assertTrue(lines[1].endswith('x abgelehnt: Datei zu groß'), lines[1])
        self.assertTrue(lines[2].endswith('ok fertig'))
        self.assertEqual(len(ft_text.history_lines(rows, EN, n=1)), 2)
        self.assertEqual(ft_text.history_lines([], EN), [])


if __name__ == '__main__':
    unittest.main()
