"""Parameter reference (core/routing/param_doc.py, PRIO 40): every config key has exactly one
description in DE and EN, ranges and defaults come from the routing modules."""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import unittest

from core.routing import param_doc as P
from core.routing.config import getNew_link_cfg, getNew_routing_cfg, normalize_routing_cfg
from core.routing.constants import PARAM_LIMITS

TABLES = {'links': 'links.*', 'local': 'local.*', 'ip.routes': 'ip.routes.*', 'ip.arp': 'ip.arp.*'}
PER_PORT = ('auto.ports', 'reach.ports', 'auto.ctext_hold', 'ip.ports', 'ip.servers')


def _leaves(value, prefix=''):
    if isinstance(value, dict) and value:
        for key, sub in value.items():
            yield from _leaves(sub, f'{prefix}.{key}' if prefix else str(key))
    else:
        yield prefix


def config_keys() -> set:
    cfg = normalize_routing_cfg(getNew_routing_cfg())
    keys = {k for k in _leaves(cfg) if k not in P.INTERNAL and k not in TABLES and k not in PER_PORT}
    keys |= {f'links.*.{f}' for f in getNew_link_cfg()}
    keys |= {f'local.*.{f}' for f in ('call', 'alias', 'typ', 'hidden', 'enabled')}
    keys |= {f'ip.routes.*.{f}' for f in ('dest', 'bits', 'iface', 'gateway', 'metric', 'dynamic')}
    keys |= {f'ip.arp.*.{f}' for f in ('ip', 'iface', 'call', 'digis', 'mode', 'publish')}
    keys |= {'auto.ports.*', 'reach.ports.*', 'auto.ctext_hold.*', 'ip.ports.*.ip', 'ip.ports.*.arp', 'ip.servers.*.on', 'ip.servers.*.port'}
    return keys


class TestCoverage(unittest.TestCase):
    def test_every_config_key_has_an_entry(self):
        self.assertEqual(config_keys() - set(P.DOC), set())

    def test_no_entry_without_config_key(self):
        self.assertEqual(set(P.DOC) - config_keys(), set())

    def test_table_fields_match_normalize(self):
        """The table field lists of this test follow normalize_*: a new field shows up here."""
        cfg = normalize_routing_cfg(dict(getNew_routing_cfg(), local=[dict(call='MD1ABC')], ip=dict(
            my_ip='192.0.2.1', routes=[dict(dest='198.51.100.0', bits=24)],
            arp=[dict(ip='198.51.100.7', call='MD2ABC')])))
        self.assertEqual(set(cfg['local'][0]), {k.split('.')[-1] for k in P.keys('local') if k.startswith('local.')})
        self.assertEqual(set(cfg['ip']['routes'][0]), {k.split('.')[-1] for k in P.DOC if k.startswith('ip.routes.')})
        self.assertEqual(set(cfg['ip']['arp'][0]), {k.split('.')[-1] for k in P.DOC if k.startswith('ip.arp.')})


class TestTexts(unittest.TestCase):
    def test_de_en_complete(self):
        for key, d in P.DOC.items():
            with self.subTest(key=key):
                self.assertIn(d.group, P.GROUPS)
                for field in (d.name, d.short, d.text):
                    self.assertEqual(len(field), 2)
                    self.assertTrue(all(s.strip() for s in field))
                for field in (d.effect, d.advice, d.gui):
                    self.assertEqual(bool(field[0]), bool(field[1]))    # both languages or none
                self.assertLessEqual(max(len(s) for s in d.short), 150)
                self.assertTrue(d.origin)

    def test_fixed_values(self):
        from core.routing import constants as C
        for name, (value, _unit, origin, de, en) in P.FIXED.items():
            self.assertEqual(str(getattr(C, name)), value, name)
            self.assertTrue(origin and de and en)


class TestGuiPaths(unittest.TestCase):
    def test_config_paths_name_real_tabs(self):
        """DOKU>NETROM-21 (Testwache H8): 'Konfiguration › X' must name a tab of the routing config notebook,
        a third part the status beacon frame inside 'Parameter' (no tab 'Node', 'Status-Bake' or 'Export')."""
        from cfg.string_tab_routing import STR_TABLE_ROUTING as T
        area = T['rt_area_config']
        tabs = [T[k] for k in ('rt_cfg_node_links', 'rt_cfg_auto', 'rt_cfg_params', 'rt_cfg_bridge', 'rt_cfg_ip',
                                'rt_cfg_axip_share', 'rt_cfg_audit')]
        seen = 0
        for key, d in P.DOC.items():
            for lang in (0, 1):
                parts = d.gui[lang].split(' › ')
                if parts[0] != area[lang]:
                    continue
                seen += 1
                with self.subTest(key=key, lang=lang):
                    self.assertIn(parts[1].lower(), [t[lang].lower() for t in tabs])
                    if len(parts) > 2:      # PRP-135: or the neighbour check behind the button of the links
                        third = {T['rt_cfg_params'][lang].lower(): T['rt_cfg_beacon'][lang].lower(),
                                 T['rt_cfg_node_links'][lang].lower(): T['rt_btn_nbcheck'][lang].lower()}
                        self.assertEqual(parts[2].lower(), third.get(parts[1].lower()))
        self.assertGreater(seen, 50)


class TestFacts(unittest.TestCase):
    def test_ranges_from_modules(self):
        for key, rng in PARAM_LIMITS.items():
            self.assertEqual(P.value_range(f'params.{key}'), tuple(rng))
        self.assertIsNone(P.value_range('alias'))

    def test_defaults(self):
        self.assertEqual(P.default('params.min_quality'), 40)
        self.assertIs(P.default('links.*.enabled'), True)
        self.assertEqual(P.default('auto.ports.*'), 0)
        self.assertIs(P.default('ip.ports.*.arp'), True)
        self.assertEqual(P.default('ip.arp.*.mode'), 0)

    def test_tooltip(self):
        tip = P.tooltip('params.min_quality', 0)
        self.assertIn('Bereich 0–255', tip)
        self.assertIn('Standard 40', tip)
        self.assertIn('Range 0–255', P.tooltip('params.min_quality', 1))
        self.assertNotEqual(P.tooltip('params.min_quality', 5), P.tooltip('params.min_quality', 1))  # R50: PL
        self.assertEqual(P.tooltip('params.min_quality', 99), P.tooltip('params.min_quality', 1))  # unknown: EN
        self.assertEqual(P.tooltip('nope'), '')
        self.assertIn('Standard aus', P.tooltip('enabled', 0))

    def test_markdown(self):
        for lang in (0, 1):
            md = P.render_markdown(lang)
            for key in P.DOC:
                self.assertEqual(md.count(f'`routing.{key}`'), 1, key)
            self.assertIn('L4_MAX_CIRCUITS', md)



class TestOthers(unittest.TestCase):
    """BPQ/XRouter column: only known keys and programs with a source, '–' where there is none."""
    def test_keys_and_programs(self):
        self.assertEqual(set(P.OTHER_SOURCES), {'BPQ', 'XRouter'})
        for key, progs in P.OTHERS.items():
            self.assertTrue(key in P.DOC or key in P.FIXED, key)
            self.assertTrue(progs, key)
            for prog, (name, de, en) in progs.items():
                self.assertIn(prog, P.OTHER_SOURCES, key)
                self.assertRegex(name, r'^[A-Z][A-Z0-9]+$', key)
                self.assertEqual(bool(de), bool(en), key)

    def test_text(self):
        self.assertEqual(P.others('params.min_quality', 1),
                         'BPQ MINQUAL (also per port) · XRouter MINQUAL (also per port)')
        self.assertEqual(P.others('L4_ACKDEL', 0), 'BPQ L4DELAY · XRouter –')
        self.assertEqual(P.others('params.l4_retrans'), '–')
        self.assertEqual(P.others('nope'), '–')

    def test_markdown_column(self):
        for lang in (0, 1):
            md = P.render_markdown(lang)
            self.assertIn('| BPQ/XRouter |', md)
            self.assertIn('BPQ/XRouter: BPQ MINQUAL', md)
            self.assertIn('G8BPQ', md)
            self.assertIn('XROUTER.CFG', md)


class TestCliHelp(unittest.TestCase):
    def test_every_cli_parameter_has_help(self):
        from core.routing.admin import L4PARMS_TAB, PARMS_TAB
        for _num, _label, key in PARMS_TAB + L4PARMS_TAB:
            self.assertIn('params.' + key, P.DOC, key)

    def test_width_and_languages(self):
        for key in P.DOC:
            for lang in (0, 1):
                lines = P.cli_help(key, lang, head='Parms 17 Min-Quality = 40')
                self.assertTrue(lines, key)
                self.assertLessEqual(max(len(x) for x in lines), P.CLI_WIDTH, key)
        de, en = P.cli_help('params.min_quality', 0), P.cli_help('params.min_quality', 1)
        self.assertTrue(de[0].startswith(P.DOC['params.min_quality'].name[0]))
        self.assertTrue(en[0].startswith(P.DOC['params.min_quality'].name[1]))
        self.assertIn(P.tooltip('params.min_quality', 1).split('\n')[1].replace('–', '-').replace('·', '|'),
                      ' '.join(en))                                                     # same facts
        for key in P.DOC:                       # nothing the CLI encodings (CP437, Latin-1) would lose
            for lang in (0, 1):
                text = '\n'.join(P.cli_help(key, lang)) + P.cli_short(key, lang)
                self.assertEqual(text.encode('cp437', 'replace').decode('cp437'), text, key)
                text.encode('latin-1')
        self.assertEqual(P.cli_help('nope'), [])
        self.assertEqual(P.cli_short('nope'), '')


if __name__ == '__main__':
    unittest.main()
