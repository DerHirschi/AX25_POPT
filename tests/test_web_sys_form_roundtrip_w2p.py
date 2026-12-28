"""
PRIO 100 W2 on CORE-158 (KOORDINATION: W2 form switched over and on; SECURITY>WEB-80/87 condition 3): the settings
form of System-Web through the REAL facade - cfg.get (redacted for the net), cfg.patch, net_admin's own rules and
the step-up of the core - with a stand-in of DEV-Config's config only.

- the form reads the area redacted; a save sends only the changed paths; the core writes only those: every other
  value - the real address behind a '***' of the form too - stays as stored, and no '***' is ever stored;
- an area changed meanwhile: 409 'changed' before the facade, nothing written;
- the core asks for the step-up (StepUpRequired): nothing written; after /api/ui/step_up the same save goes through
  with the same base_version.
Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import copy
import json
import time
import unittest
from unittest import mock

from cfg.web_cfg import getNew_web_cfg
from core.ui_port import cfg_port, net_admin, secret_gate  # noqa: F401  cfg_port: the real cfg.get / cfg.patch
from core.ui_port.queries import QUERIES
from core.ui_port.commands import COMMANDS
from test_cfg_patch_web_core158 import _Cfg
from test_gui_net_api_r66 import PW
from test_web_sys_bridge_w2 import W2Env
from web import sys_bridge, sys_forms

HOST = '192.0.2.44'


def _has_mark(value):
    return '***' in json.dumps(value)


class RoundTrip(W2Env):
    def setUp(self):
        super().setUp()
        from cfg import log_helpers
        self.addCleanup(log_helpers._THROTTLE.reset)
        web = getNew_web_cfg()
        web['sys'].update(enabled=True, host=HOST, allowed_hosts=['sys.example'])
        web['bbs'].update(enabled=False, host=HOST)
        self.web = web
        self.cfg = _Cfg({'web': web})
        for p in (mock.patch.object(cfg_port, '_cfg', lambda: self.cfg),
                  mock.patch.object(net_admin, '_stored',
                                    lambda area: copy.deepcopy(self.cfg.areas.get(area, [0, {}])[1])),
                  mock.patch.object(secret_gate, 'step_up_on', lambda: True)):     # gui.step_up on: the strict case
            p.start()
            self.addCleanup(p.stop)

    def stored(self):
        return self.cfg.areas['web']

    def form(self, sess):
        resp = self.bridge.form(self.req(sess, query='form=web'))
        self.assertEqual(resp.status, 200, resp.body)
        return self.body(resp)

    def save(self, sess, changes, version):
        return self.bridge.form_save(self.call_req(sess, {'form': 'web', 'version': version, 'changes': changes}))

    def wait_written(self, version):
        for _ in range(200):
            if self.stored()[0] >= version:
                return True
            time.sleep(0.01)
        return False

    def test_the_real_facade_is_the_way(self):
        self.assertIs(QUERIES[sys_forms.READ].secret_result, 'redact')
        self.assertEqual(COMMANDS[sys_bridge.FORM_COMMAND].role, sys_bridge.CALLS[sys_bridge.FORM_COMMAND])

    def test_only_the_changed_path_is_written_never_a_mark(self):
        sess = self.admin()
        data = self.form(sess)
        fields = {f['path']: f for f in data['fields']}
        self.assertTrue(data['writable'])
        self.assertEqual(fields['web.sys.host']['value'], '***')        # the net sees no address
        self.assertEqual(fields['web.sys.host']['rule'], 'fixed')
        before = copy.deepcopy(self.stored()[1])
        resp = self.save(sess, {'web.sys.max_conn': before['sys']['max_conn'] - 1, 'web.bbs.send': False},
                         data['version'])
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_written(2), self.stored())
        version, after = self.stored()
        want = copy.deepcopy(before)
        want['sys']['max_conn'] -= 1
        want['bbs']['send'] = False
        self.assertEqual(after, want)                                   # nothing else, the real host stays
        self.assertEqual(after['sys']['host'], HOST)
        self.assertFalse(_has_mark(after))
        line = self.audits()[-1]
        self.assertEqual((line[3]['act'], line[3]['result']), ('ui:cfg.patch', 'sent'))
        self.assertNotIn(HOST, json.dumps(self.sys_api.listener.security.lines))

    def test_changed_meanwhile_writes_nothing(self):
        sess = self.admin()
        data = self.form(sess)
        self.cfg.areas['web'][0] = 5                                    # someone else wrote the area
        resp = self.save(sess, {'web.sys.max_conn': 2}, data['version'])
        self.assertEqual((resp.status, self.body(resp)['key']), (409, 'changed'))
        self.assertEqual(self.stored(), [5, self.web])

    def test_step_up_then_the_same_save(self):
        sess = self.admin()
        data = self.form(sess)
        with mock.patch.object(net_admin, 'step_up_need', lambda entry, args=None, rec=None: 'switch'):
            resp = self.save(sess, {'web.sys.max_conn': 3}, data['version'])
            self.assertEqual((resp.status, self.body(resp).get('error')), (403, secret_gate.STEP_UP_REQUIRED))
            self.assertEqual(self.stored(), [1, self.web])              # nothing written before the step-up
            up = self.bridge.step_up(self.call_req(sess, {'password': PW}))
            self.assertEqual(up.status, 200, up.body)
            resp = self.save(sess, {'web.sys.max_conn': 3}, data['version'])     # the page sends the same again
            self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_written(2), self.stored())
        self.assertEqual(self.stored()[1]['sys']['max_conn'], 3)
        self.assertFalse(_has_mark(self.stored()[1]))


if __name__ == '__main__':
    unittest.main()
