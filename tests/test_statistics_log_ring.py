"""Log ring for the statistics events area (PRIO 71 A2, core/statistics/log_ring.py, log_provider.py).
All secrets, calls and addresses here are invented (calls MD<n>xxx, RFC 3849/5737 addresses, port 10093+).
The main rule: the cleaner works BEFORE storing - the ring never holds plain text."""
import logging
import time
import unittest
from datetime import datetime
from unittest import mock

from core.statistics import audit, log_ring
from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
from core.statistics.log_provider import LogProvider
from core.statistics.log_ring import LogRing, scrub
from core.statistics.types import Query

NOW = datetime(2026, 12, 21, 12, 30).timestamp()
SECRETS = ('Geheim123', 's3cr et', 'Geheim42', 'abcDEF123456', 'xyzKEY987', 'tok3nV4lue', 'Geh31m', 'Geheim7',
           'topsecret', 'pinCODE55', 'md1aaa@example.org', 'Hu7zzQ')


def fake_mask(host):
    return 'host-' + format(sum(host.encode()) % 0xffffff, '06x')


def clean(text):
    return scrub(text, fake_mask)


class TestScrubSecrets(unittest.TestCase):
    def assertGone(self, text, *secrets):
        out = clean(text)
        for secret in secrets:
            self.assertNotIn(secret, out, (text, out))
        return out

    def test_key_value_forms(self):
        self.assertGone('login MD1AAA pw=Geheim123 ok', 'Geheim123')
        self.assertGone('password: "s3cr et" given', 's3cr et')
        self.assertGone("PASSWORD='Geheim123'", 'Geheim123')
        self.assertGone('token=abcDEF123456; api_key: xyzKEY987', 'abcDEF123456', 'xyzKEY987')
        self.assertGone('session=tok3nV4lue,secret=Geheim42', 'tok3nV4lue', 'Geheim42')
        self.assertGone('PIN=pinCODE55', 'pinCODE55')

    def test_password_word_with_blank(self):
        out = self.assertGone('Passwort Geheim42 falsch', 'Geheim42')
        self.assertIn('falsch', out)
        self.assertGone('wrong PW Geheim123 for MD1AAA', 'Geheim123')

    def test_auth_header(self):
        self.assertGone('Authorization: Bearer abcDEF123456xyz', 'abcDEF123456xyz')
        self.assertGone('header Basic bWQxYWFhOkdlaGVpbQ==', 'bWQxYWFhOkdlaGVpbQ==')

    def test_url_with_user_and_password(self):
        out = self.assertGone('connect telnet://md1aaa:Geh31m@192.0.2.10:10093/node failed',
                              'Geh31m', 'md1aaa', '192.0.2.10')
        self.assertIn('telnet://***@', out)
        self.assertGone('GET https://MD2BBB@example.org/x', 'MD2BBB')
        self.assertGone('amqp://u:Hu7zzQ@example.org', 'Hu7zzQ')

    def test_call_password(self):
        self.assertGone('login MD1AAA:Geheim7 rejected', 'Geheim7')
        out = self.assertGone('MD2BBB-7:topsecret', 'topsecret')
        self.assertTrue(out.startswith('MD2BBB-7:'))

    def test_ipv4_and_ipv6(self):
        cases = ('198.51.100.7:10093', '2001:db8::1', '[2001:db8:0:0:0:0:0:2]:10094', 'fe80::1%eth0',
                 '2001:0db8:85a3:0000:0000:8a2e:0370:7334', '::ffff:192.0.2.5', '::1')
        for addr in cases:
            out = clean(f'AXIP from {addr} dropped')
            host = addr.strip('[').split(']')[0].split('%')[0]
            self.assertNotIn(host, out, (addr, out))
            self.assertIn('host-', out, (addr, out))
        self.assertNotIn('2001:db8', clean('peers 2001:db8::5 and 2001:db8::6'))

    def test_email_hex_b64(self):
        self.assertGone('mail from md1aaa@example.org', 'md1aaa@example.org')
        self.assertGone('hmac 0123456789abcdef0123456789abcdef', '0123456789abcdef0123456789abcdef')
        self.assertGone('blob Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA==', 'Zm9vYmFyYmF6cXV4MTIzNDU2Nzg5MA==')

    def test_harmless_text_stays(self):
        for text in ('MD1AAA: connected at 12:30:45', 'key error in table', 'Port 10093 up',
                     'MAC aa:bb:cc:dd:ee:ff', 'link MD1AAA down after 3 tries', 'KISS1 timeout',
                     'pass through to digi'):
            self.assertEqual(clean(text), text)

    def test_control_chars_and_length(self):
        out = clean('a\x1b[31mb\nc' + 'x' * 5000)
        self.assertNotIn('\x1b', out)
        self.assertNotIn('\n', out)
        self.assertLessEqual(len(out), log_ring.TEXT_MAX)
        self.assertEqual(clean(None), '')

    def test_mask_failure_never_leaks(self):
        def broken(_host):
            raise RuntimeError('no key')
        out = scrub('from 192.0.2.9 and 2001:db8::9', broken)
        self.assertNotIn('192.0.2.9', out)
        self.assertNotIn('2001:db8::9', out)


def _record(name, level, msg, args=(), ts=NOW, exc_info=None):
    rec = logging.LogRecord(name, level, __file__, 1, msg, args, exc_info)
    rec.created = ts
    return rec


class TestRing(unittest.TestCase):
    def ring(self, **kw):
        return LogRing(clock=lambda: NOW + 1, mask_host=fake_mask, **kw)

    def raw(self, ring):
        return [list(e) for e in ring._ring]            # what is really stored

    def test_cleaned_before_storing(self):
        ring = self.ring()
        ring.handle(_record('PoPT', logging.WARNING, 'login %s pw=%s from %s', ('MD1AAA', 'Geheim123', '192.0.2.4')))
        ring.handle(_record('PoPT.x', logging.ERROR, 'url telnet://md1aaa:Geh31m@[2001:db8::7]:10093'))
        stored = repr(self.raw(ring)) + repr(ring.hourly.hours())
        for secret in ('Geheim123', '192.0.2.4', 'Geh31m', '2001:db8::7', 'md1aaa:'):
            self.assertNotIn(secret, stored)
        self.assertEqual([e[2] for e in self.raw(ring)], ['PoPT', 'PoPT'])

    def test_below_warning_ignored_through_logger(self):
        ring = self.ring()
        log = logging.getLogger('mdtest.ring.level')
        log.propagate = False
        log.setLevel(logging.DEBUG)
        log.addHandler(ring)
        try:
            log.info('info line')
            log.warning('warn line')
        finally:
            log.removeHandler(ring)
        self.assertEqual([e[3] for e in self.raw(ring)], ['warn line'])

    def test_content_loggers_keep_no_text(self):
        ring = self.ring()
        for name in log_ring.NO_TEXT:
            ring.handle(_record(name, logging.WARNING, f'{name} content MD1AAA de MD2BBB hello'))
        self.assertEqual({e[3] for e in self.raw(ring)}, {''})

    def test_repeat_counts_instead_of_new_entry(self):
        ring = self.ring()
        for i in range(5):
            ring.handle(_record('PoPT', logging.WARNING, 'same', ts=NOW + i))
        ring.handle(_record('PoPT', logging.WARNING, 'same', ts=NOW + 500))
        self.assertEqual([(e[3], e[4]) for e in self.raw(ring)], [('same', 5), ('same', 1)])
        self.assertEqual(ring.hourly.total('warn'), 6)

    def test_fixed_size_for_days(self):
        ring = self.ring(ring_max=50)
        for i in range(500):
            ring.handle(_record(f'mdsrc{i}', logging.ERROR, f'line {i}', ts=NOW + i))
        self.assertEqual(len(ring), 50)
        self.assertEqual(self.raw(ring)[0][3], 'line 450')
        sources = {k for _h, c in ring.hourly.hours() for k in c if k.startswith('src:')}
        self.assertLessEqual(len(sources), log_ring.SOURCES_MAX + 1)
        self.assertIn('src:other', sources)
        self.assertEqual(ring.oldest(), NOW + 450)
        self.assertEqual(self.ring().oldest(), NOW + 1)          # not full: complete since start

    def test_exception_type_only_and_bad_args(self):
        ring = self.ring()
        try:
            raise ValueError('secret pw=Geheim123 inside')
        except ValueError:
            import sys
            ring.handle(_record('PoPT', logging.ERROR, 'failed', exc_info=sys.exc_info()))
        ring.handle(_record('PoPT', logging.WARNING, 'count %d', ('x',)))     # wrong format args
        texts = [e[3] for e in self.raw(ring)]
        self.assertEqual(texts[0], 'failed [ValueError]')
        self.assertEqual(texts[1], 'count %d')
        self.assertEqual(ring.dropped, 0)

    def test_never_raises_and_no_recursion(self):
        def logging_mask(host):
            logging.getLogger('mdtest.ring.inner').error('mask for %s', host)   # would come back to emit
            return 'host-000000'
        ring = LogRing(clock=lambda: NOW, mask_host=logging_mask)
        log = logging.getLogger('mdtest.ring.outer')
        log.propagate = False
        log.addHandler(ring)
        inner = logging.getLogger('mdtest.ring.inner')
        inner.propagate = False
        inner.addHandler(ring)
        try:
            log.error('from 192.0.2.1')
        finally:
            log.removeHandler(ring)
            inner.removeHandler(ring)
        self.assertEqual([e[3] for e in self.raw(ring)], ['from host-000000'])

    def test_entries_range_and_copies(self):
        ring = self.ring()
        ring.handle(_record('PoPT', logging.WARNING, 'old', ts=NOW - 7200))
        ring.handle(_record('PoPT', logging.WARNING, 'new', ts=NOW - 60))
        got = ring.entries(NOW - 3600, NOW)
        self.assertEqual([e[3] for e in got], ['new'])
        self.assertIsInstance(got[0], tuple)

    def test_install_once(self):
        target = logging.getLogger('mdtest.ring.install')
        with mock.patch.object(log_ring, '_RING', None):
            first = log_ring.install(target)
            second = log_ring.install(target)
            self.assertIs(first, second)
            self.assertIs(log_ring.get_ring(), first)
            self.assertEqual(target.handlers.count(first), 1)
        target.removeHandler(first)


class TestProvider(unittest.TestCase):
    def setUp(self):
        self.ring = LogRing(clock=lambda: NOW, mask_host=fake_mask)
        self.ring.started = NOW - 3 * 3600
        self.ring.handle(_record('PoPT', logging.WARNING, 'w1 pw=Geheim123', ts=NOW - 2 * 3600))
        self.ring.handle(_record('BBS', logging.ERROR, 'forward MD1AAA failed', ts=NOW - 600))
        self.ring.handle(_record('BBS', logging.ERROR, 'forward MD1AAA failed', ts=NOW - 590))
        self.prov = LogProvider(lambda: self.ring, clock=lambda: NOW)

    def test_available(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertEqual(LogProvider(lambda: None).available(), (False, 'stat_logs_no_ring'))
        self.assertEqual(LogProvider(lambda: None).events(0, NOW), [])

    def test_events(self):
        evs = self.prov.events(NOW - 86400, NOW)
        self.assertEqual([(e.kind, e.severity, e.entity_id) for e in evs],
                         [('log_warn', 'warn', 'PoPT'), ('log_error', 'alarm', 'BBS')])
        self.assertEqual(evs[1].args['n'], ' (×2)')
        self.assertNotIn('Geheim123', repr(evs))
        self.assertEqual([e.kind for e in self.prov.events(NOW - 86400, NOW, ['log_error'])], ['log_error'])

    def test_series_kpis_table_coverage(self):
        q = Query(['warn', 'alarm'], NOW - 4 * 3600, NOW, 'hour')
        got = {s.metric_id: sum(s.values) for s in self.prov.series(q).series}
        self.assertEqual(got, {'warn': 1, 'alarm': 2})
        kpis = {k.id: k.value for k in self.prov.kpis(NOW - 86400, NOW)}
        self.assertEqual(kpis, {'warn': 1.0, 'alarm': 2.0})
        table = self.prov.table('sources', NOW - 86400, NOW)
        self.assertEqual(table.rows, [['BBS', 0, 2], ['PoPT', 1, 0]])
        self.assertIsNone(table.total)          # WEB-76: the KPIs warn / alarm show the sums
        self.assertEqual(self.prov.coverage()['hour'], NOW - 3 * 3600)

    def test_registered_and_since_hint(self):
        self.assertIn('core.statistics.log_provider:make', DEFAULT_PROVIDERS)
        hub = StatisticsHub(None, factories=())
        hub.register(self.prov)
        got = audit.collect(hub, NOW - 86400, NOW)
        self.assertEqual(got['since'], {'logs': NOW - 3 * 3600})
        self.assertEqual(audit.collect(hub, NOW - 3600, NOW)['since'], {})

    def test_texts_all_languages(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        for key in ('stat_area_logs', 'stat_v_logs', 'stat_logs_no_ring', 'stat_m_logs_warn',
                    'stat_m_logs_error', 'stat_t_logs_sources', 'stat_c_logs_source', 'stat_e_log',
                    'stat_audit_since'):
            self.assertEqual(len(STR_TABLE_STAT[key]), 11, key)
        for text in STR_TABLE_STAT['stat_e_log']:
            text.format(src='PoPT', level='ERROR', text='x {y}', n='')
        for text in STR_TABLE_STAT['stat_audit_since']:
            self.assertEqual(text.count('{}'), 1)


if __name__ == '__main__':
    unittest.main()
