import cli  # noqa: F401  (import order: avoids circular imports)
"""
C5 (DEV-Security berichte/C5_CONFIG.md): a config import goes into the audit of the security center (numbers
only, no paths), an import that weakens security rules leaves a notice (one per distinct weakening, counted),
and a failing audit/notice never stops the import and is never silent.
"""
import os
import tempfile
import unittest
from unittest import mock

from cfg import cfg_transfer as T
from cfg import log_helpers
from cfg.popt_config import Main_CFG
from cfg_tmpdir import TmpDataDirMixin


class _Sec:
    def __init__(self, fail=False):
        self.audits, self.notices, self.fail = [], {}, fail

    def audit(self, service, action, call='', ip='', **detail):
        if self.fail:
            raise RuntimeError('audit down')
        self.audits.append(dict(service=service, action=action, call=call, **detail))

    def notice(self, area, kind, text='', text_key='', args=None, severity='warn', ref='', key=''):
        if self.fail:
            raise RuntimeError('notice down')
        entry = self.notices.setdefault(key, dict(area=area, kind=kind, text_key=text_key, args=args,
                                                  severity=severity, ref=ref, count=0))
        entry['count'] += 1
        return 1


class ImportSecurityTest(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        # the 'not taken' warning of automation/rules_store is throttled per rule id and process: each test sees its
        # own (the tests passed only by the old first start WARNING of Main_CFG, now INFO, LOGS>CONFIG-11)
        log_helpers._THROTTLE.reset()

    def _doc(self, sections, change=None):
        src = Main_CFG()
        if change:
            change(src)
        return T.loads_export(T.dumps_export(T.build_export(src, sections=sections)))

    def _import(self, doc, sections, sec, who='GUI', local=None):
        with tempfile.TemporaryDirectory() as tmp:
            here = os.getcwd()
            os.chdir(tmp)
            try:
                os.makedirs(os.path.join('data', 'userdata'))
                dst = Main_CFG()
                if local:
                    local(dst)
                with mock.patch('core.security.get_security', return_value=sec):
                    return T.apply_import(dst, doc, modes={s: T.MODE_MERGE for s in sections}, sections=sections,
                                          backup=True, who=who), dst
            finally:
                os.chdir(here)

    def test_audit_entry(self):
        sec = _Sec()
        result, _dst = self._import(self._doc(['general']), ['general'], sec, who='CONSOLE masto')
        self.assertEqual(len(sec.audits), 1)
        entry = sec.audits[0]
        self.assertEqual((entry['service'], entry['action'], entry['call']), ('console', 'cfg_import', 'masto'))
        self.assertEqual((entry['sections'], entry['restart'], entry['weaker']), ('general', False, 0))
        self.assertIs(entry['backup'], True)
        self.assertEqual(entry['kept_local'], len(result['kept_local']))
        self.assertEqual(entry['refused'], 0)
        for value in entry.values():                                # numbers and names only, no paths
            self.assertNotIn(os.sep, str(value))
        self.assertEqual(sec.notices, {})                            # nothing weakened

    @staticmethod
    def _rule(mode):
        def change(cfg):
            cfg._config['security'].setdefault('rules', {}).setdefault('flood', {})['mode'] = mode
        return change

    def test_weaker_notice_counted(self):
        sec = _Sec()
        doc = self._doc(['security'], self._rule('warn'))
        for _ in range(2):
            result, _dst = self._import(doc, ['security'], sec, local=self._rule('ban'))
            self.assertIn('security.rules.flood.mode: ban -> warn', result['weaker'])
        self.assertEqual(len(sec.notices), 1)                       # the same import twice: one notice, count 2
        (key, notice), = sec.notices.items()
        self.assertTrue(key.startswith('config|import_weaker|'))
        self.assertEqual((notice['area'], notice['kind'], notice['text_key'], notice['severity'], notice['ref'],
                          notice['count']),
                         ('config', 'import_weaker', 'sec_ntc_cfg_import_weaker', 'warn', 'rule:security', 2))
        self.assertEqual(notice['args']['n'], len(result['weaker']))
        self.assertEqual(sec.audits[-1]['weaker'], len(result['weaker']))

    def test_failing_security_never_stops_the_import(self):
        doc = self._doc(['security'], self._rule('warn'))
        with self.assertLogs('PoPT', level='WARNING') as logs:
            result, dst = self._import(doc, ['security'], _Sec(fail=True), local=self._rule('ban'))
        self.assertEqual(result['sections'], ['security'])
        self.assertEqual(dst.get_CFG_by_key('security')['rules']['flood']['mode'], 'warn')   # written
        text = '\n'.join(logs.output)
        self.assertIn('audit entry failed', text)
        self.assertIn('security notice failed', text)

    def test_nothing_written_no_audit(self):
        sec = _Sec()
        doc = self._doc(['general'])
        self._import(doc, [], sec)
        self.assertEqual(sec.audits, [])

    # R41 follow-up of PLAN-AUTOMATION 7958e80b: every taken rule gets a 'rule_import' entry (id and action
    # types only), the refused rules are counted in the cfg_import entry

    @staticmethod
    def _rules(cfg):
        rule = {'name': 'Geheimer Text', 'enabled': True, 'trigger': {'type': 'time', 'at': '22:00'}}
        cfg.set_automation_rules_cfg({'version': 1, 'rules': [
            dict(rule, id='neu', actions=[{'type': 'var', 'name': 'v'}]),
            dict(rule, id='pin', actions=[{'type': 'gpio_pulse', 'pin': 24}])]})

    def test_rule_audit(self):
        sec = _Sec()
        with self.assertLogs(level='WARNING'):
            result, _dst = self._import(self._doc(['automation'], self._rules), ['automation'], sec,
                                        who='CONSOLE masto')
        self.assertEqual([r['id'] for r in result['automation_taken']], ['neu'])
        self.assertEqual(len(result['refused']), 1)
        by_action = {}
        for entry in sec.audits:
            by_action.setdefault(entry['action'], []).append(entry)
        self.assertEqual(by_action['cfg_import'][0]['refused'], 1)
        rule_entries = by_action['rule_import']
        self.assertEqual([(e['service'], e['call'], e['rule'], e['actions']) for e in rule_entries],
                         [('automation', 'masto', 'neu', 'var')])
        self.assertNotIn('Geheim', repr(sec.audits))                 # never rule texts

    def test_gui_origin_without_user(self):
        sec = _Sec()
        with self.assertLogs(level='WARNING'):
            self._import(self._doc(['automation'], self._rules), ['automation'], sec, who='GUI')
        self.assertEqual([e['call'] for e in sec.audits if e['action'] == 'rule_import'], ['gui'])


if __name__ == '__main__':
    unittest.main()
