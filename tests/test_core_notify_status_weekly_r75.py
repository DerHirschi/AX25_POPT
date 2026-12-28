import cli  # noqa: F401  (import order: avoids circular imports)
"""PRIO 129 b/e (R75 A3): fr.<i> forward routes, size guard of build_block, weekly report (ISO week, BID PW).
Calls MD..., no addresses."""
import re
import unittest
import zlib
from datetime import datetime

from cfg.notify_cfg import normalize_report_cfg
from core.notify import status_block as sb
from core.notify import status_report as sr
from test_core_notify_status_report import sample

NOW = 1796180460.0      # 2026-12-01
DAY = 86400.0


# ---- frozen copy of the R74 reader (aa54c7a6c core/notify/status_block.parse_block): old stations keep it
_R74_KEY = re.compile(r'^[a-z0-9._]{1,24}\Z')
_R74_VALUE = re.compile(r'^[A-Za-z0-9.#/,:+\-]*\Z')


def _r74_norm(lines):
    return [ln.strip() for ln in lines if ln.strip()]


def _r74_parse(text):
    if len(text) > 16 * 1024 or text.count(sb.BEGIN) != 1 or text.count(sb.END) != 1:
        return 'damaged', None
    body = text.split(sb.BEGIN, 1)[1].split(sb.END, 1)[0]
    if len(body) > 4 * 1024:
        return 'damaged', 'too long'
    lines = _r74_norm(body.replace('\r', '\n').split('\n'))
    if len(lines) > 120 or len(lines) < 3:
        return 'damaged', 'line count'
    values = {}
    for ln in lines:
        key, sep, val = ln.partition('=')
        if not sep or not _R74_KEY.match(key) or len(ln) > 64 or not _R74_VALUE.match(val) or key in values:
            return 'damaged', 'bad line'
        values[key] = val
    crc = f'{zlib.crc32(chr(10).join(_r74_norm(lines[:-1])).encode("ascii", "replace")) & 0xFFFFFFFF:08X}'
    if values.get('lines') != str(len(lines) - 2) or values.get('crc') != crc:
        return 'damaged', 'crc'
    return 'ok', values


def worst(**over):
    """ every table full, long values (the measurement of spec 2.4) """
    ports = [{'port': i, 'type': 'KISSTCPX', 'baud': 115200, 'frames': 10 ** 9, 'load': 99.9, 'tx': 88.8}
             for i in range(16)]
    data = sample(
        ports=ports,
        forward=[(f'MD{i % 10}BB{i:02d}'[:6], 99999, 99999, 99999, 99999, 9999) for i in range(16)],
        netrom={'nodes': 9999, 'neighbours': [(f'MD{i % 10}NB{i:02d}'[:6], 255) for i in range(16)]},
        routes=[(f'MD{i % 10}RT{i:02d}'[:6], 'ALIAS6', 'MD2NOD', 99999) for i in range(20)],
        fwd_routes=[(f'MD{i % 10}FR{i:02d}'[:6], 'B', 'MD2BBS', 99, 99999) for i in range(15)]
        + [('#ABCDEF.DEU.EU.WWWW', 'R', 'MD3BBS', 99, 99999)])
    data['station']['bbs'] = 'MD1ABC.#ABCDEF.DEU.EU'
    data.update(over)
    return data


class TestFrAndGuard(unittest.TestCase):
    def test_worst_case_fits_and_parses(self):
        text = sb.build_block(worst(), NOW)
        lines = text.split('\n')
        self.assertLessEqual(len(lines) - 2, sb.BLOCK_LINES_MAX)
        self.assertLessEqual(len(text.split(sb.BEGIN, 1)[1].split(sb.END, 1)[0]), sb.BLOCK_MAX)
        status, values = sb.parse_block(text)
        self.assertEqual(status, 'ok')
        self.assertEqual(sum(k.startswith('nr.rt.') for k in values), 20)
        self.assertEqual(values['fr.16'], '#ABCDEF.DEU.EU.WWWW,R,MD3BBS,99,99999')
        self.assertEqual(values['fr.1'], 'MD0FR0,B,MD2BBS,99,99999')

    def test_r74_reader_accepts_the_new_block(self):
        status, values = _r74_parse('Text\n' + sb.build_block(worst(period=(2026, 53, 'W')), NOW) + '\n')
        self.assertEqual(status, 'ok')
        self.assertEqual(values['period'], '2026-W53')
        self.assertIn('fr.1', values)

    def test_guard_drops_fr_then_rt(self):
        """ over the limits: fr rows go first, then nr.rt rows; never a block over the limits """
        orig = sb.BLOCK_MAX
        try:
            full = sb.build_block(worst(), NOW)
            size = len(full.split(sb.BEGIN, 1)[1].split(sb.END, 1)[0])
            sb.BLOCK_MAX = size - 100       # a few fr rows must go
            text = sb.build_block(worst(), NOW)
            self.assertLessEqual(len(text.split(sb.BEGIN, 1)[1].split(sb.END, 1)[0]), sb.BLOCK_MAX)
            keys = [ln.split('=')[0] for ln in text.split('\n')]
            self.assertIn('fr.1', keys)
            self.assertNotIn('fr.16', keys)
            self.assertIn('nr.rt.20', keys)
            sb.BLOCK_MAX = size - 600       # all fr gone (500 bytes), nr.rt shortened
            text = sb.build_block(worst(), NOW)
            keys = [ln.split('=')[0] for ln in text.split('\n')]
            self.assertFalse(any(k.startswith('fr.') for k in keys))
            self.assertIn('nr.rt.1', keys)
            self.assertNotIn('nr.rt.20', keys)
            self.assertLessEqual(len(text.split(sb.BEGIN, 1)[1].split(sb.END, 1)[0]), sb.BLOCK_MAX)
            sb.BLOCK_MAX = 200              # cannot fit at all: no block
            self.assertEqual(sb.build_block(worst(), NOW), '')
        finally:
            sb.BLOCK_MAX = orig

    def test_report_without_block_when_it_cannot_fit(self):
        orig = sb.BLOCK_MAX
        try:
            sb.BLOCK_MAX = 200
            with self.assertLogs('PoPT', 'WARNING'):
                _subject, text = sr.render(worst(), 'EN', now=NOW)
            self.assertEqual(sb.parse_block(text)[0], 'none')
        finally:
            sb.BLOCK_MAX = orig


def _path(path, dest, region='#XX.DEU.EU', hops=2, age_d=1, loop=False):
    return {'path': path, 'dest': dest, 'region': region, 'hops': hops, 'seen': NOW - age_d * DAY, 'loop': loop}


class TestFwdRoutes(unittest.TestCase):
    PARTNERS = {'MD2BBS': {}, 'MD3BBS-1': {}}

    def test_positive_list(self):
        data = {'partners': self.PARTNERS, 'paths': [
            _path(['MD2BBS', 'MD5BBS'], 'MD5BBS', hops=2),
            _path(['MD2BBS', 'MD6BBS', 'MD5BBS'], 'MD5BBS', hops=3),
            _path(['MD2BBS', 'MD7BBS', 'MD8BBS', 'MD5BBS'], 'MD5BBS', hops=4),
            _path(['MD3BBS', 'MD5BBS'], 'MD5BBS', hops=1),
            _path(['MD9XYZ', 'MD5BBS'], 'MD5BBS'),                  # not a forward partner
            _path(['MD2BBS', 'MD1ABC', 'MD4BBS'], 'MD4BBS', loop=True),
            _path(['MD2BBS', 'MD4BBS'], 'MD4BBS', age_d=31),        # older than 30 days
            _path(['MD2BBS', 'XX'], 'XX'),                          # not a call
            _path(['MD2BBS', 'MD6BBS'], 'MD6BBS', region='10.0.0.1'),
        ]}
        data['paths'] += [_path(['MD3BBS', 'MD5BBS'], 'MD5BBS', hops=1)]
        data['paths'] += [_path(['MD2BBS', 'MD6BBS'], 'MD7ABC', hops=1)] * 2   # dest in no path: only an @, left out
        rows = sr.fwd_routes(data, NOW)
        self.assertEqual(rows, [('MD5BBS', 'B', 'MD2BBS', 3, 3), ('MD5BBS', 'B', 'MD3BBS', 1, 2)])

    def test_single_path_left_out(self):
        """ Security KANN 1: n30 >= 2 """
        data = {'partners': self.PARTNERS, 'paths': [_path(['MD2BBS', 'MD5BBS'], 'MD5BBS')]}
        self.assertEqual(sr.fwd_routes(data, NOW), [])

    def test_overflow_counts_under_the_region(self):
        paths = [_path(['MD2BBS', f'MD{i % 10}B{i:02d}'], f'MD{i % 10}B{i:02d}', region='#AB.DEU.EU')
                 for i in range(20)] * 2
        paths += [_path(['MD2BBS', 'MD0B00'], 'MD0B00', hops=5)] * 3
        rows = sr.fwd_routes({'partners': self.PARTNERS, 'paths': paths}, NOW)
        self.assertEqual(len(rows), 16)
        self.assertEqual(rows[0], ('#AB.DEU.EU', 'R', 'MD2BBS', 2, 8))     # the 4 BBS without a row of their own
        self.assertEqual(rows[1], ('MD0B00', 'B', 'MD2BBS', 5, 5))

    def test_broken_input(self):
        self.assertEqual(sr.fwd_routes(None, NOW), [])
        self.assertEqual(sr.fwd_routes({'partners': self.PARTNERS, 'paths': [None, {'path': 'x'}, {}]}, NOW), [])


class TestWeekly(unittest.TestCase):
    def test_cfg(self):
        self.assertEqual(normalize_report_cfg(None)['interval'], 'monthly')
        self.assertEqual(normalize_report_cfg({'interval': 'weekly'})['interval'], 'weekly')
        self.assertEqual(normalize_report_cfg({'interval': 'daily'})['interval'], 'monthly')

    def test_iso_year_change(self):
        self.assertEqual(sr.prev_week(datetime(2027, 1, 4, 3)), (2026, 53, 'W'))
        self.assertEqual(sr.prev_week(datetime(2027, 1, 11, 3)), (2027, 1, 'W'))
        self.assertEqual(sr.period_text((2026, 53, 'W')), '2026-W53')
        self.assertEqual(sr.period_text((2027, 1, 'W')), '2027-W01')
        start, end = sr.period_range((2026, 53, 'W'))
        self.assertEqual(datetime.fromtimestamp(start), datetime(2026, 12, 28))
        self.assertEqual(datetime.fromtimestamp(end), datetime(2027, 1, 4))
        self.assertEqual(sr.period_range((2027, 1, 'W'))[0], end)

    def test_due_monday_from_3(self):
        self.assertFalse(sr.is_due_time(datetime(2027, 1, 4, 2, 59), weekly=True))
        self.assertTrue(sr.is_due_time(datetime(2027, 1, 4, 3, 0), weekly=True))
        self.assertTrue(sr.is_due_time(datetime(2027, 1, 5, 0, 0), weekly=True))
        self.assertTrue(sr.is_due_time(datetime(2027, 1, 4, 2, 0)))         # monthly: not the 1st

    def test_job_due_weekly(self):
        cfg = {'status_report': {'enabled': True, 'interval': 'weekly'}}
        now = datetime(2027, 1, 4, 3, 5).timestamp()
        job = sr.StatusReportJob(lambda: cfg, None, lambda: None, clock=lambda: now, threaded=False)
        self.assertEqual(job.due(), (2026, 53, 'W'))
        self.assertEqual(job.preview_period(), (2026, 53, 'W'))
        cfg['status_report']['interval'] = 'monthly'
        self.assertEqual(job.due(), (2026, 12))

    def test_bid(self):
        self.assertEqual(sr.bid('MD2BOX-3', (2026, 53, 'W')), 'PW2653MD2BOX')
        self.assertEqual(sr.bid('MD2BOX', (2027, 1, 'W')), 'PW2701MD2BOX')
        self.assertEqual(len(sr.bid('MD2BOXX', (2027, 1, 'W'))), 12)
        self.assertEqual(sr.bid('MD2BOX', (2026, 11)), 'PS2611MD2BOX')     # monthly unchanged

    def test_weekly_text_top5_and_period(self):
        routes = [(f'MD{i % 10}R{i:03d}', 'ALIAS', 'MD2NOD', 100 + i) for i in range(20)]
        subject, text = sr.render(sample(period=(2026, 53, 'W'), routes=routes), 'EN', now=NOW)
        self.assertIn('2026-W53', subject)
        self.assertIn('Week:   2026-W53', text)
        body = text.split(sb.BEGIN)[0]
        self.assertIn('MD4R004', body)
        self.assertNotIn('MD5R005', body)                                   # top 5 in the text
        self.assertEqual(sum(k.startswith('nr.rt.') for k in sb.parse_block(text)[1]), 20)   # block whole


if __name__ == '__main__':
    unittest.main()


class TestPreviewAndTexts(unittest.TestCase):
    def test_preview_period_follows_the_form(self):
        cfg = {'status_report': {'enabled': True, 'interval': 'monthly'}}
        now = datetime(2027, 1, 6, 12).timestamp()
        job = sr.StatusReportJob(lambda: cfg, None, lambda: None, clock=lambda: now, threaded=False)
        self.assertEqual(job.preview_period(), (2026, 12))
        self.assertEqual(job.preview_period('weekly'), (2026, 53, 'W'))
        self.assertEqual(job.preview_period('monthly'), (2026, 12))

    def test_preview_query_interval(self):
        from core.notify import notify_ui_port as nu
        seen = []

        class Job:
            def preview_period(self, interval=None):
                seen.append(interval)
                return (2026, 53, 'W')

            def build(self, period, note=None, dist=None):
                return 'S', 'T'
        orig = sr._current
        try:
            sr.set_current_job(Job())
            self.assertTrue(nu._report_preview(None, '', '', 'weekly')['ok'])
            self.assertTrue(nu._report_preview(None, '', '')['ok'])
            self.assertEqual(seen, ['weekly', None])
            with self.assertRaises(ValueError):
                nu._report_preview(None, '', '', 'daily')
        finally:
            sr.set_current_job(orig)

    def test_interval_texts_in_11_languages(self):
        from gui.settings import notify_model as nm
        path = 'notify.status_report.interval'
        labels = {nm.label(path, lang) for lang in range(11)}
        self.assertEqual(len([nm.help_text(path, lang) for lang in range(11)]), 11)
        self.assertGreaterEqual(len(labels), 5)
        for lang in range(11):
            values = [v for v, _t in nm.choices(path, lang)]
            self.assertEqual(values, ['monthly', 'weekly'])
            self.assertTrue(all(t for _v, t in nm.choices(path, lang)))
        self.assertEqual(nm.choices(path, 7)[1][1], 'settimanale')
        self.assertEqual(nm.label(path, 1), 'Interval')
