"""R50: every text of the router parameter reference (core/routing/param_doc.py) exists in all
11 languages (cfg.constant.LANG_IND). DE/EN live in param_doc, NL ... ES in param_doc_tr.TR."""
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
import unittest

from core.routing import param_doc as D
from core.routing.param_doc_tr import TR


def _used_pairs():
    """All (DE, EN) pairs the accessors ask for, collected through param_doc._t."""
    seen = {}
    orig = D._t

    def rec(pair, lang):
        seen.setdefault(pair[1], pair[0])
        return orig(pair, lang)

    D._t = rec
    try:
        for key in D.DOC:
            D.tooltip(key, 2)
            D.cli_help(key, 2, 'x')
        D.render_markdown(2)
        for key in list(D.OTHERS) + list(D.FIXED):
            D.others(key, 2)
        for value in (True, False, '', []):
            D._fmt(value, 2)
    finally:
        D._t = orig
    return {en: de for en, de in seen.items() if en}


class ParamDocTranslationTest(unittest.TestCase):

    def test_every_text_in_all_languages(self):
        missing = []
        for en in _used_pairs():
            row = TR.get(en)
            if row is None or len(row) != 9 or not all(isinstance(x, str) and x.strip() for x in row):
                missing.append(en[:60])
        self.assertEqual(missing, [], f'{len(missing)} texts without all 9 translations')

    def test_no_stale_entries(self):
        self.assertEqual(sorted(set(TR) - set(_used_pairs())), [])

    def test_tooltip_per_language(self):
        key = 'params.min_quality'
        en = D.tooltip(key, 1)
        for lang in range(2, 11):
            tip = D.tooltip(key, lang)
            self.assertTrue(tip)
            self.assertNotEqual(tip.split('\n')[0], en.split('\n')[0], lang)
        self.assertEqual(D.tooltip(key, 99), en)          # unknown index -> English

    def test_fixed_terms_kept(self):
        for en, row in TR.items():
            for term in ('NET/ROM', 'NRR', 'TheNetNode', 'SRTT', 'AXIP'):
                if term in en:
                    for x in row:
                        self.assertIn(term, x, (term, en[:50], x[:50]))

    def test_gui_paths_name_real_tabs(self):
        """'Configuration › X' in every language names the tab as cfg/string_tab_routing has it."""
        from cfg.string_tab_routing import STR_TABLE_ROUTING as T
        area = T['rt_area_config']
        tabs = [T[k] for k in ('rt_cfg_node_links', 'rt_cfg_auto', 'rt_cfg_params', 'rt_cfg_bridge', 'rt_cfg_ip',
                                'rt_cfg_axip_share', 'rt_cfg_audit')]
        seen = 0
        for key, d in D.DOC.items():
            if not d.gui[1].startswith(area[1] + ' › '):
                continue
            for lang in range(2, 11):
                parts = D._t(d.gui, lang).split(' › ')
                seen += 1
                with self.subTest(key=key, lang=lang):
                    self.assertEqual(parts[0], area[lang])
                    self.assertIn(parts[1].lower(), [t[lang].lower() for t in tabs])
                    if len(parts) > 2:      # PRP-135: or the neighbour check behind the button of the links
                        third = {T['rt_cfg_params'][lang].lower(): T['rt_cfg_beacon'][lang].lower(),
                                 T['rt_cfg_node_links'][lang].lower(): T['rt_btn_nbcheck'][lang].lower()}
                        self.assertEqual(parts[2].lower(), third.get(parts[1].lower()))
        self.assertGreater(seen, 400)


if __name__ == '__main__':
    unittest.main()
