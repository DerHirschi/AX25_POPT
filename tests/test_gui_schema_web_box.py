import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 48: WEB box of the system schema - protection per running area (TLS / Proxy / local only), the areas
that are off get a line while another one runs, converse users over the BBS web page (bridge 'web')."""
import unittest
from unittest import mock

from fnc.str_fnc import get_strTab
from gui.schema import model as m
from gui.schema import sources as src


def area(running=True, sessions=0, problem='', tls=False, loopback=False, proxy=False):
    return {'running': running, 'address': ['192.0.2.10', 10093] if running else None, 'sessions': sessions,
            'problem': problem if not running else '', 'tls': tls, 'loopback': loopback, 'proxy': proxy}


def box(bbs=None, sys=None, conv=None):
    web = {'areas': {'bbs': bbs or area(running=False, problem='off'),
                     'sys': sys or area(running=False, problem='off')}, 'sys_available': True}
    return m.build_view({'ts': 1.0, 'web': web, 'converse': conv}).nodes['web']


class TestWebBox(unittest.TestCase):
    def test_protection_per_area(self):
        for kw, mark in ((dict(tls=True), ' · TLS'), (dict(proxy=True), ' · Proxy'),
                         (dict(loopback=True), ' · sy_web_local'), ({}, '')):
            with self.subTest(kw=kw):
                self.assertEqual(box(bbs=area(**kw)).lines[0], 'BBS ●' + mark)
        self.assertEqual(box(bbs=area(tls=True, proxy=True)).lines[0], 'BBS ● · TLS')   # TLS wins

    def test_both_areas_named(self):
        node = box(bbs=area(tls=True), sys=area(sessions=1, loopback=True))
        self.assertEqual(node.lines, ['BBS ● · TLS', f'SYS ●{m.NBSP}1 · sy_web_local'])
        node = box(sys=area(tls=True))
        self.assertEqual(node.lines, ['SYS ● · TLS', 'BBS ○'])
        self.assertEqual((box().state, box().lines), (m.OFF, ['sy_off']))   # nothing on: as before

    def test_converse_over_the_web(self):
        node = box(bbs=area(tls=True, sessions=2), conv={'state': 'off', 'web': 2})
        self.assertEqual(node.lines[:2], [f'BBS ●{m.NBSP}2 · TLS', '↳ Converse 2'])
        self.assertNotIn('↳ Converse 0', box(bbs=area(tls=True), conv={'state': 'off', 'web': 0}).lines)
        self.assertNotIn('↳ Converse 2', box(conv={'state': 'off', 'web': 2}).lines)   # BBS web off

    def test_source_counts_web_bridges(self):
        lc = mock.Mock()
        lc.host_status.return_value = {'state': 'off'}
        lc.get_participant_count.return_value = 3
        lc.snapshot.return_value = {}
        lc.link_rows.return_value = []
        lc.user_rows.return_value = [{'via': 'web'}, {'via': 'local'}, {'via': 'web'}, None]
        core = mock.Mock()
        core.get_loConverse.return_value = lc
        self.assertEqual(src.SchemaSources(core, start=lambda target: None)._converse()['web'], 2)

    def test_text(self):
        texts = [get_strTab('sy_web_local', lang) for lang in (0, 1, 2)]
        self.assertEqual(len(set(texts)), 3)


if __name__ == '__main__':
    unittest.main()
