"""
PRIO 100 W2-2 (berichte/PLAN_P100_W2W3_R83.md): the command area of System-Web (web/static/sys/sys.js) and the
result of a command in its job_done (web/sys_bridge.py, sys_views.areas.RESULT_VIEW).

- the page: no beat (no setInterval, the commands load only on open, never on a poll), a command only after the
  question, a secret only as '***' in the question and cleared after the send, X-Act on /api/ui/call, data only as
  text (no innerHTML);
- job_done of a command with result=True: rows of text (a redacted '***' stays a cell), never the raw result; a
  command without a result and cfg.patch: no view.
Gegenprobe: with the old bridge the job_done carries no view (test_result_comes_as_rows_of_text red).
Calls MD<n>xxx, addresses loopback and RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import json
import time
import unittest

from core.ui_port import commands
from test_web_sys_cmds_w21 import CatEnv

RESCMD = 'zzcat.res'


def js() -> str:
    with open('web/static/sys/sys.js', encoding='utf-8') as f:
        return f.read()


def part(text, start, end) -> str:
    return text[text.index(start):text.index(end, text.index(start))]


class TestPage(unittest.TestCase):
    def test_no_beat_and_only_on_open(self):
        text = js()
        self.assertNotIn('setInterval', text)
        load = part(text, 'function loadUi(poll)', 'if (uiBusy)')
        self.assertIn("if (view.cmds) { if (poll !== true) { loadCmds(view); } return; }", load)

    def test_question_before_the_send_and_secrets(self):
        send = part(js(), 'function cmdSend', 'function cmdAnswer')
        ask, rest = send.index('window.confirm(ask)'), send.index("api('POST', '/api/ui/call'")
        self.assertLess(ask, rest)
        self.assertIn("a.secret ? '***'", send)
        self.assertIn("if (p[0].secret) { p[1].value = ''; }", send)
        inp = part(js(), 'function cmdInput', 'function cmdValue')
        self.assertIn("a.secret ? 'password'", inp)
        self.assertIn("if (!a.secret && a.default", inp)          # a secret default is never put in the field

    def test_x_act_and_text_only(self):
        text = js()
        self.assertIn("'/api/ui/call'", part(text, 'const ACT_WAYS', ';'))
        self.assertNotIn('innerHTML', text)
        self.assertNotIn('insertAdjacentHTML', text)

    def test_step_up_only_when_the_core_asks(self):
        answer = part(js(), 'function cmdAnswer', 'function cmdDone')
        self.assertIn("a.error === 'StepUpRequired'", answer)
        self.assertNotIn('/api/ui/step_up', part(js(), 'function cmdSend', 'function cmdAnswer'))


class TestResult(CatEnv):
    def setUp(self):
        super().setUp()

        def run(core, call=''):
            return [{'call': call, 'n': 1, 'note': '***'}, {'call': 'MD2ABC', 'n': 2, 'note': 'x'}]
        commands.command(RESCMD, role='operator', local_only=False, result=True, args={'call': str})(run)
        self.addCleanup(commands.COMMANDS.pop, RESCMD, None)

    def done_of(self, sess, job):
        for _ in range(200):
            got = [e for e in self.events(sess) if e['kind'] == 'job_done' and e['f'].get('id') == job]
            if got:
                return got[0]['f']
            time.sleep(0.01)
        self.fail('no job_done')

    def test_result_comes_as_rows_of_text(self):
        sess = self.operator()
        resp = self.call(sess, {'name': RESCMD, 'args': {'call': 'MD1ABC'}})
        self.assertEqual(resp.status, 200, resp.body)
        f = self.done_of(sess, self.body(resp)['job_id'])
        self.assertNotIn('result', f)
        self.assertEqual((f['ok'], f['call'], f['name']), (True, True, RESCMD))
        view = f['view']
        self.assertEqual(view['cols'], ['call', 'n', 'note'])
        self.assertEqual(view['rows'][0], ['MD1ABC', '1', '***'])
        self.assertTrue(all(isinstance(c, str) for r in view['rows'] for c in r))

    def test_no_result_no_view(self):
        sess = self.operator()
        resp = self.call(sess, {'name': 'zzcat.set', 'args': {'call': 'MD1ABC'}})
        f = self.done_of(sess, self.body(resp)['job_id'])
        self.assertNotIn('view', f)
        self.assertNotIn('result', f)

    def test_result_view_never_raises(self):
        from web.sys_views import render_with
        from web.sys_views.areas import RESULT_VIEW
        for value in (None, '*', 3, [1, 2], {'a': {'b': 1}}, [{'a': object()}], {'x': [1, {'y': 2}]}):
            with self.subTest(value=repr(value)):
                view = render_with(RESULT_VIEW, value)
                json.dumps(view)
                self.assertTrue(all(isinstance(c, str) for r in view['rows'] for c in r))


if __name__ == '__main__':
    unittest.main()
