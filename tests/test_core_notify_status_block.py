import cli  # noqa: F401  (import order: avoids circular imports)
"""Machine readable block POPT-STATUS/1 of the monthly report (PRIO 54, C2): build, parse, forward damage.
Calls MD..., no addresses."""
import unittest

from core.notify import status_block as sb
from core.notify import status_report as sr
from test_core_notify_status_report import sample

NOW = 1796180460.0      # 2026-12-01 (fixed, gen in UTC)


def block():
    return sb.build_block(sample(), NOW)


class TestBuild(unittest.TestCase):
    def test_round_trip(self):
        status, values = sb.parse_block('Text\n\n' + block() + '\n')
        self.assertEqual(status, 'ok')
        self.assertEqual(values['fmt'], 'POPT-STATUS/1')
        self.assertEqual(values['call'], 'MD1ABC')
        self.assertEqual(values['period'], '2026-11')
        self.assertEqual(values['port.1'], 'KISSSER,1200,12345,7.2')    # port number as key, not a counter
        self.assertEqual(values['nr.rt.1'], 'MD4NOD,NODE4,MD2NOD,210')
        self.assertEqual(values['bbs.fwd.1'], 'MD2BBS,210,150,900,40,3')
        self.assertEqual(values['up_down_s'], str(5 * 3600 + 46 * 60))
        self.assertEqual(values['state'], '2/3,1,1')
        self.assertTrue(values['gen'].endswith('Z'))

    def test_line_rules(self):
        lines = block().split('\n')
        self.assertEqual((lines[0], lines[-1]), (sb.BEGIN, sb.END))
        self.assertTrue(lines[1].startswith('fmt='))
        self.assertTrue(lines[-3].startswith('lines=') and lines[-2].startswith('crc='))
        for ln in lines[1:-1]:
            self.assertLessEqual(len(ln), sb.LINE_MAX)
            self.assertNotIn(' ', ln)

    def test_missing_sections_and_limits(self):
        data = sample(uptime=None, state=None, conn=None, bbs=None, netrom=None, routes=None, forward=None, ports=[])
        status, values = sb.parse_block(sb.build_block(data, NOW))
        self.assertEqual(status, 'ok')
        self.assertNotIn('up_pct', values)
        many = sample(routes=[(f'MD{i % 10}R{i:03d}', 'A', 'MD2NOD', i) for i in range(100)],
                      forward=[(f'MD{i % 10}B{i:03d}', 1, 2, 3, 4, 5) for i in range(100)])
        status, values = sb.parse_block(sb.build_block(many, NOW))
        self.assertEqual(status, 'ok')
        self.assertEqual(len([k for k in values if k.startswith('nr.rt.')]), sb.MAX_RT)
        self.assertEqual(len([k for k in values if k.startswith('bbs.fwd.')]), sb.MAX_FWD)

    def test_values_cleaned(self):
        data = sample(routes=[('MD4NOD', 'A B=C,D', 'MD2NOD', 1)])
        status, values = sb.parse_block(sb.build_block(data, NOW))
        self.assertEqual(status, 'ok')
        self.assertEqual(values['nr.rt.1'], 'MD4NOD,ABCD,MD2NOD,1')

    def test_in_the_report(self):
        _subject, text = sr.render(sample(), 'EN', now=NOW)
        self.assertTrue(text.rstrip().endswith(sb.END))
        self.assertEqual(sb.parse_block(text)[0], 'ok')
        _subject, text = sr.render(sample(), 'EN', block=False)
        self.assertEqual(sb.parse_block(text)[0], 'none')

    def test_big_report_still_fits(self):
        ports = [{'port': i, 'type': 'KISSTCP', 'baud': 9600, 'frames': 10 ** 9, 'load': 99.9} for i in range(100)]
        routes = [(f'MD{i % 10}R{i:03d}', 'ALIAS', 'MD2NOD', 999) for i in range(500)]
        _subject, text = sr.render(sample(ports=ports, routes=routes), 'EN', now=NOW)
        self.assertLessEqual(len(text), sr.SIZE_MAX)
        self.assertEqual(sb.parse_block(text)[0], 'ok')


class TestForwardDamage(unittest.TestCase):
    def test_survives_forward(self):
        text = 'R:261201/0341Z @:MD2BBS.#XX.MD.EU\nR:261201/0340Z @:MD1ABC.#XX.MD.EU\n\nBericht\n' + block()
        variants = {
            'crlf': text.replace('\n', '\r\n'),
            'cr': text.replace('\n', '\r'),
            'trailing blanks': '\n'.join(ln + '   ' for ln in text.split('\n')),
            'leading blanks': '\n'.join('  ' + ln for ln in text.split('\n')),
            'blank lines': text.replace('\n', '\n\n'),
            'tabs': '\n'.join(ln + '\t' for ln in text.split('\n')),
        }
        for name, var in variants.items():
            with self.subTest(name):
                self.assertEqual(sb.parse_block(var)[0], 'ok')

    def test_detects_damage(self):
        good = block()
        lines = good.split('\n')
        cases = {
            'missing line': '\n'.join(lines[:5] + lines[6:]),
            'changed value': good.replace('MD2NOD,192', 'MD2NOD,193'),
            'cut off': good[:len(good) // 2],
            'two blocks': good + '\n' + good,
            'no crc': '\n'.join(lines[:-2] + [lines[-1]]),
            'value with blank': good.replace('call=MD1ABC', 'call=MD1 ABC'),
            'duplicate key': '\n'.join(lines[:3] + [lines[2]] + lines[3:]),
        }
        for name, text in cases.items():
            with self.subTest(name):
                self.assertIn(sb.parse_block(text)[0], ('damaged',), name)

    def test_limits_and_garbage(self):
        self.assertEqual(sb.parse_block('x' * (1024 * 1024)), ('none', None))
        self.assertEqual(sb.parse_block(None), ('none', None))
        self.assertEqual(sb.parse_block('no block here'), ('none', None))
        big = sb.BEGIN + '\n' + '\n'.join(f'k{i}=1' for i in range(200)) + '\n' + sb.END
        self.assertEqual(sb.parse_block(big)[0], 'damaged')
        self.assertEqual(sb.parse_block(sb.BEGIN + '\n' + '\x00' * 5000 + '\n' + sb.END)[0], 'damaged')

    def test_other_major_version(self):
        lines = [ln for ln in block().split('\n')[1:-3]]
        lines[0] = 'fmt=POPT-STATUS/2'
        lines.append(f'lines={len(lines)}')
        lines.append(f'crc={sb.checksum(lines)}')
        text = '\n'.join([sb.BEGIN] + lines + [sb.END])
        self.assertEqual(sb.parse_block(text), ('unsupported', 'POPT-STATUS/2'))
        lines[0] = 'fmt=POPT-STATUS/1.3'        # newer minor version: still read
        lines[-1] = f'crc={sb.checksum(lines[:-1])}'
        self.assertEqual(sb.parse_block('\n'.join([sb.BEGIN] + lines + [sb.END]))[0], 'ok')


if __name__ == '__main__':
    unittest.main()
