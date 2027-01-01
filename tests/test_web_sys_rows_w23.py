"""
PRIO 100 W2-3 (berichte/PLAN_P100_W2W3_R83.md W2-3): row actions in the views of System-Web - the row is the
target, with its fingerprint (ActionGate check 9 of the bridge).

- a view whose query has row actions (web/sys_views ROW_ACTS) gets per row its key, fingerprint and the actions
  this login may try (calls_for); a redacted row has none;
- POST /api/ui/row: the bridge reads the row again through the facade; a changed row: 409 'changed', a row that
  is not there (foreign key): 403 'target', both before the command; then the command with the arguments taken
  from the row (never from the page) through the ActionGate and the facade, audited;
- the role of the facade's command decides (operator: chan.disconnect yes, an admin command no);
- every row action names a real facade command offered to the net, its arguments are arguments of that command.
Gegenprobe: with the fingerprint check left out (row_target never 409) test_a_changed_row_is_409 is red.
Calls MD<n>xxx, addresses loopback.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import copy
import unittest
from unittest import mock

from core.ui_port import commands, net_admin, queries
from test_gui_net_api_r66 import PW
from test_web_sys_bridge_p100 import OP, IP
from test_web_sys_bridge_w2 import W2Env
from web import sys_views

ROWS = {3: {'ch_id': 3, 'my_call': 'MD1AAA', 'to_call': 'MD2BBB', 'uid': 'u3', 'gen': 7, 'port_name': 'p0'},
        5: {'ch_id': 5, 'my_call': 'MD1AAA', 'to_call': '*', 'uid': 'u5', 'gen': 2, 'port_name': 'p0'}}
BLOCKED = [{'call': 'MD3CCC', 'until': 0}]


class RowEnv(W2Env):
    def setUp(self):
        super().setUp()
        self.rows = copy.deepcopy(ROWS)
        self.blocked = copy.deepcopy(BLOCKED)
        self.sent = []
        for patcher in (mock.patch.dict(queries.QUERIES), mock.patch.dict(commands.COMMANDS),
                        mock.patch.dict(net_admin.ARG_RULES, {'linkprobe.unblock': lambda args, rec: ''})):
            patcher.start()
            self.addCleanup(patcher.stop)
        for name in ('channels', 'linkprobe.blocked'):
            queries.QUERIES.pop(name, None)
        queries.query('channels', role='operator', local_only=False)(lambda core: copy.deepcopy(self.rows))
        queries.query('linkprobe.blocked', role='operator', local_only=False)(lambda core: copy.deepcopy(self.blocked))
        for name in ('chan.disconnect', 'linkprobe.unblock'):
            commands.COMMANDS.pop(name, None)

        def disconnect(core, ch_id, uid='', gen=0):
            self.sent.append(('chan.disconnect', ch_id, uid, gen))

        def unblock(core, call):
            self.sent.append(('linkprobe.unblock', call))
        commands.command('chan.disconnect', role='operator', local_only=False,
                         args={'ch_id': int, 'uid': (str, ''), 'gen': (int, 0)})(disconnect)
        commands.command('linkprobe.unblock', role='admin', local_only=True, args={'call': str})(unblock)

    def operator(self, key='o1'):
        sess = self.sess(key, 'operator')
        sess.user = OP
        sess.csrf = 'x'
        self.assertTrue(self.bridge.open(sess, OP, PW, IP))
        return sess

    def view(self, sess, name='channels'):
        resp = self.bridge.query(self.req(sess, {'name': name}))
        self.assertEqual(resp.status, 200, resp.body)
        return self.body(resp)['view']

    def act(self, sess, body):
        return self.bridge.row(self.call_req(sess, body))

    def wait_sent(self, sess):
        for _ in range(100):
            if self.sent:
                return True
            self.events(sess)
        return False


class TestRowView(RowEnv):
    def test_rows_get_key_fingerprint_and_actions_a_redacted_row_none(self):
        view = self.view(self.admin())
        self.assertEqual([a['id'] for a in view['acts']], ['disconnect'])
        first, second = view['row_acts']
        self.assertEqual((first['key'], first['acts']), ({'ch_id': 3}, ['disconnect']))
        self.assertEqual(first['fp'], sys_views.row_fp(ROWS[3], sys_views.ROW_ACTS['channels'][2]))
        self.assertIsNone(second)                              # to_call '*': redacted, no action
        self.assertEqual(len(view['row_acts']), len(view['rows']))

    def test_no_actions_with_the_switch_off_or_without_the_role(self):
        self.on = False
        self.assertNotIn('acts', self.view(self.admin()))
        self.on = True
        self.assertNotIn('acts', self.view(self.operator(), 'linkprobe.blocked'))    # admin command
        self.assertIn('acts', self.view(self.admin('a2'), 'linkprobe.blocked'))


class TestRowAct(RowEnv):
    def body_for(self, view, i=0, **over):
        ra = view['row_acts'][i]
        return dict({'query': 'channels', 'act': 'disconnect', 'key': ra['key'], 'fp': ra['fp']}, **over)

    def test_the_row_is_the_target_with_its_own_arguments(self):
        sess = self.admin()
        resp = self.act(sess, self.body_for(self.view(sess)))
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_sent(sess))
        self.assertEqual(self.sent, [('chan.disconnect', 3, 'u3', 7)])     # uid and gen from the row read now
        line = self.audits()[-1]
        self.assertEqual((line[3]['act'], line[3]['result']), ('ui:chan.disconnect', 'sent'))

    def test_a_changed_row_is_409(self):
        sess = self.admin()
        body = self.body_for(self.view(sess))
        self.rows[3]['gen'] = 8                                 # a reconnect meanwhile
        resp = self.act(sess, body)
        self.assertEqual((resp.status, self.body(resp)['key']), (409, 'changed'))
        self.assertEqual(self.sent, [])
        self.assertEqual(self.audits()[-1][3]['result'], 'refused')

    def test_a_foreign_or_gone_row_is_refused(self):
        sess = self.admin()
        view = self.view(sess)
        for key in ({'ch_id': 9}, {'ch_id': 5}, {'ch_id': '3'}):           # not there, redacted, wrong type
            with self.subTest(key=key):
                resp = self.act(sess, self.body_for(view, key=key))
                self.assertEqual((resp.status, self.body(resp)['key']), (403, 'target'))
        for key in ({'ch_id': True}, {'ch_id': 3.0}, {'ch_id': 'x' * 65}, {'ch_id': None}):   # review: strict keys
            with self.subTest(key=key):
                resp = self.act(sess, self.body_for(view, key=key))
                self.assertEqual((resp.status, self.body(resp)['key']), (400, 'key'))
        del self.rows[3]
        resp = self.act(sess, self.body_for(view))
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'target'))
        self.assertEqual(self.sent, [])

    def test_a_ticking_column_is_no_change_the_connection_is(self):
        # review B: the fingerprint covers what makes the row this target (fp_cols), not its counters
        sess = self.admin()
        body = self.body_for(self.view(sess))
        self.rows[3]['rnr'] = True
        self.rows[3]['bell'] = True
        resp = self.act(sess, body)
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_sent(sess))
        body = self.body_for(self.view(sess))
        self.rows[3]['to_call'] = 'MD2XYZ'
        self.assertEqual(self.act(sess, body).status, 409)

    def test_without_uid_the_optional_argument_is_left_out(self):
        sess = self.admin()
        del self.rows[3]['uid']
        resp = self.act(sess, self.body_for(self.view(sess)))
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_sent(sess))
        self.assertEqual(self.sent, [('chan.disconnect', 3, '', 7)])

    def test_two_rows_with_the_same_key_are_no_target(self):
        sess = self.admin('a2')
        view = self.view(sess, 'linkprobe.blocked')
        ra = view['row_acts'][0]
        self.blocked.append(dict(self.blocked[0]))
        resp = self.act(sess, {'query': 'linkprobe.blocked', 'act': 'unblock', 'key': ra['key'], 'fp': ra['fp']})
        self.assertEqual((resp.status, self.body(resp)['key']), (403, 'target'))
        self.assertEqual(self.sent, [])

    def test_bad_bodies_and_unknown_actions(self):
        sess = self.admin()
        view = self.view(sess)
        for body, status in ((self.body_for(view, act='kill'), 404), (self.body_for(view, query='ports'), 404),
                             (self.body_for(view, extra=1), 400), (self.body_for(view, key=[3]), 400),
                             (self.body_for(view, fp=3), 400), (self.body_for(view, offset=-1), 400),
                             (self.body_for(view, key={'ch_id': 3, 'uid': 'u3'}), 400), ([], 404)):
            with self.subTest(body=body):
                self.assertEqual(self.act(sess, body).status, status)
        self.assertEqual(self.sent, [])

    def test_the_role_of_the_facade_command_decides(self):
        sess = self.operator()
        view = self.view(self.admin('a2'), 'linkprobe.blocked')
        ra = view['row_acts'][0]
        resp = self.act(sess, {'query': 'linkprobe.blocked', 'act': 'unblock', 'key': ra['key'], 'fp': ra['fp']})
        self.assertEqual(resp.status, 404)                     # an admin command: not offered to an operator
        resp = self.act(sess, self.body_for(self.view(sess)))  # chan.disconnect: operator
        self.assertEqual(resp.status, 200, resp.body)
        self.assertTrue(self.wait_sent(sess))
        self.assertEqual(self.sent[0][0], 'chan.disconnect')

    def test_gate_first(self):
        sess = self.admin()
        body = self.body_for(self.view(sess))
        self.on = False
        self.assertEqual(self.act(sess, body).status, 404)
        self.on = True
        self.assertEqual(self.bridge.row(self.call_req(sess, body, act='')).status, 403)
        self.assertEqual(self.sent, [])


class TestRowActsDefined(unittest.TestCase):
    def test_every_row_action_names_a_real_net_command_and_its_arguments(self):
        from core.ui_port import areas
        areas.load()
        offered = set(commands.names_for('net', 'admin'))
        self.assertGreaterEqual(len(sys_views.ROW_ACTS), 5)
        for query, (key, acts, _fp_cols) in sys_views.ROW_ACTS.items():
            self.assertIn(query, sys_views.RAW_ROWS)
            self.assertIn(query, queries.QUERIES)
            for act in acts:
                with self.subTest(act=act.command):
                    self.assertIn(act.command, offered)
                    from web.sys_cmds import excluded
                    self.assertFalse(excluded(act.command))
                    self.assertTrue(set(act.args) <= set(commands.COMMANDS[act.command].args))

    def test_when_false_no_action_and_refused(self):
        rules = {'rules': [{'id': 'r1', 'enabled': False}, {'id': 'r2', 'enabled': True}]}
        out = sys_views.row_acts('automation.rules_list', rules, 0, {'automation.rules_switch_off'})
        self.assertIsNone(out['row_acts'][0])
        self.assertEqual(out['row_acts'][1]['acts'], ['off'])
        fp = sys_views.row_fp(rules['rules'][0])
        self.assertEqual(sys_views.row_target('automation.rules_list', rules, 0, 'off', {'id': 'r1'}, fp)[2],
                         (403, 'target'))
        good = out['row_acts'][1]
        act, args, err = sys_views.row_target('automation.rules_list', rules, 0, 'off', good['key'], good['fp'])
        self.assertEqual((args, err), ({'rule_id': 'r2'}, None))

    def test_a_row_that_is_no_json_has_no_action(self):
        rows = {1: {'ch_id': 1, 'to_call': 'MD1ABC', 'x': {1: 'a', 'b': 2}}}
        self.assertEqual(sys_views.row_fp(rows[1]), '')
        self.assertEqual(sys_views.row_acts('channels', {1: dict(rows[1], my_call={1: 1, 'a': 2})}, 0,
                                            {'chan.disconnect'})['row_acts'], [None])

    def test_a_redacted_row_is_never_a_target(self):
        self.assertTrue(sys_views.row_redacted({'call': '*'}))
        self.assertTrue(sys_views.row_redacted({'x': ['a', '***']}))
        self.assertTrue(sys_views.row_redacted('row'))
        self.assertFalse(sys_views.row_redacted({'call': 'MD1ABC', 'n': 3}))

    def test_page_sends_only_through_a_confirm(self):
        with open('web/static/sys/sys.js', encoding='utf-8') as f:
            js = f.read()
        part = js[js.index('function rowSend'):js.index('function rowAnswer')]
        self.assertLess(part.index('window.confirm'), part.index("'/api/ui/row'"))
        self.assertEqual(js.count("'/api/ui/row'"), 1)


if __name__ == '__main__':
    unittest.main()
