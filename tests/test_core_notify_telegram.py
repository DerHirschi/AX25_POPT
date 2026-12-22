"""
Headless S6 (Telegram stage 1): target and /status poller against a fake Bot API on
127.0.0.1 (no access to Telegram in tests). The token is a made-up test value.
"""
import json
import os
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from core.notify import telegram as tg  # noqa: E402
from cfg import log_helpers  # noqa: E402


def setUpModule():
    log_helpers.set_host_key(b'telegram-test-key-' * 2)   # never the key file of an installation


def tearDownModule():
    log_helpers.set_host_key(None)

TOKEN = '123456:' + 'A' * 35        # test value, format only


class FakeBotAPI:
    """ Minimal Bot API: records sendMessage, serves queued getUpdates answers """
    def __init__(self):
        self.sent = []
        self.updates = []
        self.fail_chats = set()
        self.fail_code = 409            # an error the target only counts as one attempt (N1: 429/5xx/403 differ)
        self.fail_desc = 'Conflict'
        self.fail_params = None
        self.paths = []
        api = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_a):
                pass

            def do_POST(self):
                length = int(self.headers.get('Content-Length', 0))
                params = json.loads(self.rfile.read(length) or b'{}')
                api.paths.append(self.path)
                if not self.path.startswith(f'/bot{TOKEN}/'):
                    return self._answer(401, {'ok': False, 'description': 'Unauthorized'})
                method = self.path.rsplit('/', 1)[-1]
                if method == 'sendMessage':
                    if params.get('chat_id') in api.fail_chats:
                        answer = {'ok': False, 'error_code': api.fail_code, 'description': api.fail_desc}
                        if api.fail_params is not None:
                            answer['parameters'] = api.fail_params
                        return self._answer(api.fail_code, answer)
                    api.sent.append((params['chat_id'], params['text']))
                    return self._answer(200, {'ok': True, 'result': {'message_id': len(api.sent)}})
                if method == 'redirect':
                    self.send_response(302)
                    self.send_header('Location', f'{api.base}/bot{TOKEN}/sendMessage')
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return None
                if method == 'truncated':           # announces more bytes than it sends
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', '500')
                    self.end_headers()
                    self.wfile.write(b'{"ok": true, "res')
                    return None
                if method == 'getUpdates':
                    result, api.updates = api.updates, []
                    return self._answer(200, {'ok': True, 'result': result})
                return self._answer(404, {'ok': False, 'description': 'Not Found'})

            def _answer(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.server.server_address[1]}'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class _Case(unittest.TestCase):
    def setUp(self):
        self.fake = FakeBotAPI()
        self.addCleanup(self.fake.close)

    def target(self, **cfg):
        base = {'enabled': True, 'token': TOKEN, 'chat_ids': [1001, 1002], 'api_url': self.fake.base,
                'commands': False}
        base.update(cfg)
        return tg.TelegramTarget('telegram', base)


class TestHelpers(unittest.TestCase):

    def test_token_and_chats(self):
        self.assertTrue(tg.valid_token(TOKEN))
        self.assertFalse(tg.valid_token('123:short'))
        self.assertFalse(tg.valid_token(None))
        self.assertEqual(tg.parse_chat_ids('1001, x, -1002;1001'), [1001, -1002])
        self.assertEqual(tg.parse_chat_ids([5, '6', None]), [5, 6])
        self.assertEqual(tg.parse_chat_ids(None), [])

    def test_api_url(self):
        self.assertTrue(tg.api_url_ok('https://api.telegram.org'))
        self.assertTrue(tg.api_url_ok('https://API.telegram.org/'))
        self.assertTrue(tg.api_url_ok('http://127.0.0.1:10093'))
        self.assertTrue(tg.api_url_ok('https://[::1]:10093'))
        self.assertFalse(tg.api_url_ok('http://192.0.2.10:10093'))
        self.assertFalse(tg.api_url_ok('https://192.0.2.10:10093'))      # https alone is not enough
        self.assertFalse(tg.api_url_ok('https://api.telegram.org.example.net'))
        self.assertFalse(tg.api_url_ok('http://api.telegram.org'))
        self.assertFalse(tg.api_url_ok('ftp://127.0.0.1'))


class TestTarget(_Case):

    def test_problems(self):
        self.assertEqual(self.target(token='').problem(), 'no valid bot token')
        self.assertEqual(self.target(chat_ids=[]).problem(), 'no chat id')
        self.assertEqual(self.target(api_url='http://192.0.2.10:10093').problem(), 'api_url not allowed')
        self.assertEqual(self.target(api_url='https://192.0.2.10').problem(), 'api_url not allowed')
        self.assertEqual(self.target().problem(), '')
        self.assertFalse(self.target(token='').send('x'))

    def test_send_to_all_chats(self):
        self.assertTrue(self.target().send('PoPT MD1ABC started'))
        self.assertEqual(self.fake.sent, [(1001, 'PoPT MD1ABC started'), (1002, 'PoPT MD1ABC started')])

    def test_retry_without_double_send(self):
        target = self.target()
        self.fake.fail_chats = {1002}
        with self.assertLogs('PoPT', 'DEBUG') as logs:
            self.assertFalse(target.send('alarm'))
        self.assertNotIn(TOKEN, '\n'.join(logs.output))
        self.assertIn('HTTP 409', '\n'.join(logs.output))
        self.assertFalse([x for x in logs.output if x.startswith('WARNING')])  # one try: DEBUG only (N2)
        self.fake.fail_chats = set()
        self.assertTrue(target.send('alarm'))
        self.assertEqual(self.fake.sent, [(1001, 'alarm'), (1002, 'alarm')])

    def test_wrong_token_error_has_no_token(self):
        api = tg.TelegramAPI('999999:' + 'B' * 35, self.fake.base)
        with self.assertRaises(RuntimeError) as ctx:
            api.send_message(1001, 'x')
        self.assertIn('401', str(ctx.exception))
        self.assertNotIn('B' * 35, str(ctx.exception))

    def test_no_redirect(self):
        api = tg.TelegramAPI(TOKEN, self.fake.base)
        with self.assertRaises(RuntimeError) as ctx:
            api.call('redirect', {'chat_id': 1001, 'text': 'x'})
        self.assertIn('302', str(ctx.exception))
        self.assertEqual(self.fake.sent, [])

    def test_unreachable(self):
        api = tg.TelegramAPI(TOKEN, 'http://127.0.0.1:9', timeout=2)
        with self.assertRaises(RuntimeError) as ctx:
            api.send_message(1001, 'x')
        self.assertNotIn(TOKEN, str(ctx.exception))

    def test_long_text_cut(self):
        self.target().send('x' * 5000)
        self.assertEqual(len(self.fake.sent[0][1]), tg.MAX_MSG_LEN)


class FlakyAPI:
    """ get_updates answers from a script: an exception instance is raised, anything else returned """
    def __init__(self, script, stop):
        self.script = list(script)
        self.stop = stop
        self.sent = []

    @staticmethod
    def _clean(text):
        return str(text).replace(TOKEN, '<token>')

    def get_updates(self, offset, timeout=0):
        if not self.script:
            self.stop()
            return []
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item

    def send_message(self, chat, text):
        self.sent.append((chat, text))


class TestPollerSurvives(unittest.TestCase):
    """ R22b/R23b: the /status thread must not end on errors; it pauses with a growing backoff """

    @staticmethod
    def upd(uid, chat, text):
        return {'update_id': uid, 'message': {'chat': {'id': chat}, 'text': text}}

    def run_script(self, script, status=lambda: 'ok'):
        holder = {}
        api = FlakyAPI(script, lambda: holder['poller']._stop.set())
        poller = tg.TelegramPoller(api, [1001], status)
        holder['poller'] = poller
        waits = []
        poller._wait = waits.append
        with self.assertLogs('PoPT', 'INFO') as logs:     # INFO: unknown chats are INFO since audit N3
            poller._run()                       # in this thread: ends when the script is used up
        return poller, api, waits, '\n'.join(logs.output)

    def test_errors_backoff_and_recover(self):
        import http.client
        script = [http.client.IncompleteRead(b'x'), RuntimeError('HTTP 502 Bad Gateway'),
                  ValueError('odd'), TypeError('unexpected'), RuntimeError(f'leak {TOKEN}'),
                  KeyError('x'), RuntimeError('7th'), {'not': 'a list'},
                  [self.upd(1, 1001, '/status')], RuntimeError('after success')]
        poller, api, waits, log = self.run_script(script)
        # 8 errors in a row (capped at 300 s), a good poll resets the backoff (5), the last empty poll: 1 s
        self.assertEqual(waits, [5, 15, 30, 60, 120, 300, 300, 300, 5, 1.0])
        self.assertEqual(api.sent, [(1001, 'ok')])
        self.assertEqual(poller.errors, 9)
        self.assertNotIn(TOKEN, log)
        self.assertIn('IncompleteRead', log)

    def test_broken_updates_are_skipped(self):
        script = [['x', None, {'update_id': 'a'}, {'update_id': 1, 'message': 'text'},
                   {'update_id': 2, 'message': {'chat': 'x', 'text': '/status'}},
                   {'update_id': 3, 'message': {'chat': {'id': [1001]}, 'text': '/status'}},
                   {'update_id': 4, 'message': {'chat': {'id': True}, 'text': '/status'}},
                   {'update_id': 5, 'message': {'chat': {'id': 1001}, 'text': 5}},
                   {'update_id': 6, 'message': {'chat': {'id': 1001}, 'text': ['/status']}},
                   {'update_id': 10 ** 30, 'message': None},
                   self.upd(7, 1001, '/status')]]
        poller, api, waits, _log = self.run_script(script)
        self.assertEqual(api.sent, [(1001, 'ok')])
        self.assertEqual(poller._offset, 10 ** 30 + 1)

    def test_status_text_error_does_not_stop(self):
        def status():
            raise ZeroDivisionError('boom')
        script = [[self.upd(1, 1001, '/status'), self.upd(2, 1001, '/help')]]
        poller, api, _waits, log = self.run_script(script, status)
        self.assertEqual(api.sent, [(1001, 'PoPT: /status')])
        self.assertIn('update skipped', log)
        self.assertEqual(poller._offset, 3)


class TestPoller(_Case):

    def test_incomplete_answer_is_runtime_error(self):
        api = tg.TelegramAPI(TOKEN, self.fake.base)
        with self.assertRaises(RuntimeError) as ctx:
            api.call('truncated', {})
        self.assertNotIn(TOKEN, str(ctx.exception))

    def poller(self):
        api = tg.TelegramAPI(TOKEN, self.fake.base)
        return tg.TelegramPoller(api, [1001], lambda: 'Headless: running 00h05m, ports 1/1')

    @staticmethod
    def upd(uid, chat, text):
        return {'update_id': uid, 'message': {'chat': {'id': chat}, 'text': text}}

    def test_status_only_for_known_chat(self):
        poller = self.poller()
        with self.assertLogs('PoPT', 'INFO') as logs:
            poller.handle([self.upd(10, 1001, '/status'), self.upd(11, 6666, '/status'),
                           self.upd(12, 6666, '/status'), self.upd(13, 1001, 'hello'),
                           self.upd(14, 1001, '/status@popt_bot')])
        self.assertEqual(self.fake.sent, [(1001, 'Headless: running 00h05m, ports 1/1')] * 2)
        self.assertEqual(poller.ignored, 2)
        self.assertEqual(len([x for x in logs.output if 'unknown chat' in x]), 1)      # rate limited
        out = '\n'.join(logs.output)
        self.assertNotIn('/status', out)
        self.assertNotIn('6666', out)                           # audit N3: chat id only masked
        self.assertIn(tg.mask_chat(6666), out)
        self.assertFalse([x for x in logs.output if x.startswith('WARNING')])
        self.assertEqual(poller._offset, 15)

    def test_many_unknown_chats_one_line(self):
        now = [100.0]
        api = tg.TelegramAPI(TOKEN, self.fake.base)
        poller = tg.TelegramPoller(api, [1001], lambda: 'ok', clock=lambda: now[0])
        with self.assertLogs('PoPT', 'INFO') as logs:
            poller.handle([self.upd(30 + n, 7000 + n, 'hi') for n in range(50)])
            now[0] += tg.UNKNOWN_LOG_S
            poller.handle([self.upd(90, 8000, 'hi')])
        lines = [x for x in logs.output if 'unknown chat' in x]
        self.assertEqual(len(lines), 2)                         # one per interval, not one per sender
        self.assertIn('+49 more', lines[1])
        self.assertIn('(51 in all)', lines[1])
        self.assertEqual(poller.ignored, 51)

    def test_mask_chat(self):
        self.assertRegex(tg.mask_chat(-100123), r'^tg-[0-9a-f]{6}$')
        self.assertEqual(tg.mask_chat(5), tg.mask_chat(5))
        self.assertNotEqual(tg.mask_chat(5), tg.mask_chat(6))

    def test_thread_polls(self):
        self.fake.updates = [self.upd(20, 1001, '/status')]
        poller = self.poller()
        poller.start()
        try:
            for _ in range(100):
                if self.fake.sent:
                    break
                threading.Event().wait(0.05)
        finally:
            poller.stop()
        self.assertEqual(self.fake.sent[0][0], 1001)

    def test_target_attach_starts_poller(self):
        target = self.target(commands=True)
        hub = mock.Mock()
        hub.status_text.return_value = 'ok'
        with mock.patch.object(tg.TelegramPoller, 'start') as start:
            target.attach(hub)
        start.assert_called_once()
        target.close()
        target = self.target(commands=True, token='')
        target.attach(hub)
        self.assertIsNone(target._poller)


class _Cfg:
    """ POPT_CFG stand-in: notify section only """
    def __init__(self, notify_cfg=None):
        from cfg.notify_cfg import normalize_notify_cfg
        self.notify = normalize_notify_cfg(notify_cfg)
        self.saved = 0

    def get_notify_cfg(self):
        from cfg.notify_cfg import normalize_notify_cfg
        return normalize_notify_cfg(json.loads(json.dumps(self.notify)))

    def set_notify_cfg(self, cfg):
        from cfg.notify_cfg import normalize_notify_cfg
        self.notify = normalize_notify_cfg(cfg)

    def save_MAIN_CFG_to_file(self):
        self.saved += 1


class TestConsole(_Case):

    def setUp(self):
        super().setUp()
        import core.console_notify as cn
        self.cn = cn
        for p in (mock.patch.object(cn, 'check_writable', return_value=''),
                  mock.patch.object(cn, 'FileWatch', return_value=mock.Mock(not_written=mock.Mock(return_value=[])))):
            p.start()
            self.addCleanup(p.stop)
        self.out = []

    def test_setup_telegram(self):
        cfg = _Cfg()
        import io
        rc = self.cn.run_notify_telegram(cfg, '1001,1002', from_stdin=True, stdin=io.StringIO(TOKEN + '\n'),
                                         out=self.out.append)
        self.assertEqual(rc, 0, self.out)
        tcfg = cfg.notify['targets']['telegram']
        self.assertEqual((tcfg['enabled'], tcfg['token'], tcfg['chat_ids'], tcfg['commands']),
                         (True, TOKEN, [1001, 1002], True))
        self.assertTrue(cfg.notify['enabled'])
        self.assertEqual(cfg.saved, 1)
        self.assertNotIn(TOKEN, '\n'.join(self.out))

    def test_setup_rejects(self):
        import io
        cfg = _Cfg()
        self.assertEqual(self.cn.run_notify_telegram(cfg, 'abc', from_stdin=True, stdin=io.StringIO(TOKEN + '\n'),
                                                     out=self.out.append), 2)
        self.assertEqual(self.cn.run_notify_telegram(cfg, '1001', from_stdin=True, stdin=io.StringIO('nope\n'),
                                                     out=self.out.append), 2)
        self.assertEqual(self.cn.run_notify_telegram(cfg, '1001', stdin=io.StringIO(''), out=self.out.append), 2)
        self.assertEqual(cfg.saved, 0)
        self.assertNotIn('telegram', cfg.notify['targets'])

    def test_switch(self):
        cfg = _Cfg()
        self.assertEqual(self.cn.run_notify_switch(cfg, 'on', out=self.out.append), 0)
        self.assertTrue(cfg.notify['enabled'])
        self.assertEqual(self.cn.run_notify_switch(cfg, 'off', out=self.out.append), 0)
        self.assertFalse(cfg.notify['enabled'])
        self.assertEqual(self.cn.run_notify_switch(cfg, 'maybe', out=self.out.append), 2)

    def test_notify_test_against_fake_api(self):
        cfg = _Cfg({'enabled': True, 'targets': {'log': {'enabled': False},
                                                 'telegram': {'enabled': True, 'token': TOKEN, 'chat_ids': [1001],
                                                              'api_url': self.fake.base}}})
        with mock.patch('core.notify.station_call', return_value='MD1ABC'), \
                mock.patch('core.notify.lang', return_value='EN'):
            rc = self.cn.run_notify_test(cfg, out=self.out.append, wait_s=5)
        self.assertEqual(rc, 0, self.out)
        self.assertEqual(self.fake.sent, [(1001, 'Test message from PoPT MD1ABC')])

    def test_notify_test_reports_problem(self):
        cfg = _Cfg({'enabled': True, 'targets': {'log': {'enabled': False},
                                                 'telegram': {'enabled': True, 'token': '', 'chat_ids': [1001]}}})
        rc = self.cn.run_notify_test(cfg, out=self.out.append, wait_s=5)
        self.assertEqual(rc, 2)
        self.assertIn('Target telegram: no valid bot token', self.out)

    def test_args(self):
        from PoPT import parse_args, has_console_tool
        args = parse_args(['--notify-telegram', '1001', '--password-stdin'])
        self.assertTrue(has_console_tool(args))
        self.assertTrue(has_console_tool(parse_args(['--notify', 'off'])))
        self.assertTrue(has_console_tool(parse_args(['--notify-test'])))
        with self.assertRaises(SystemExit), mock.patch('sys.stderr'):
            parse_args(['--notify', 'maybe'])


class TestDroppedMessage(_Case):
    """ spec finding S15: after the hub gave a message up, a later message with the same text reaches every chat """

    def test_dropped_message_forgets_the_chats(self):
        target = self.target()
        self.fake.fail_chats = {1002}
        self.assertFalse(target.send('Port 1 is not running'))      # 1001 has it, 1002 failed
        target.dropped('Port 1 is not running')                     # hub: last attempt failed
        self.fake.fail_chats = set()
        self.assertTrue(target.send('Port 1 is not running'))       # the same event later: a new message
        self.assertEqual(self.fake.sent, [(1001, 'Port 1 is not running'), (1001, 'Port 1 is not running'),
                                          (1002, 'Port 1 is not running')])

    def test_dropped_other_text_keeps_the_retry_state(self):
        target = self.target()
        self.fake.fail_chats = {1002}
        self.assertFalse(target.send('alarm'))
        target.dropped('something else')
        self.fake.fail_chats = set()
        self.assertTrue(target.send('alarm'))                       # retry: 1001 not twice
        self.assertEqual(self.fake.sent, [(1001, 'alarm'), (1002, 'alarm')])


class _RecTarget:
    min_gap_s = 0.0
    local = True
    skip_categories = frozenset()

    def __init__(self, fail=True, broken_hook=False):
        self.fail, self.broken_hook = fail, broken_hook
        self.sent, self.given_up = [], []

    def problem(self):
        return ''

    def send(self, text):
        self.sent.append(text)
        return not self.fail

    def dropped(self, text):
        if self.broken_hook:
            raise RuntimeError('hook failed')
        self.given_up.append(text)


class TestHubTellsTheTarget(unittest.TestCase):

    def _hub(self):
        from core.notify.hub import NotifyHub
        return NotifyHub(lambda: {}, station_call=lambda: 'MD1ABC')

    def test_last_failed_attempt(self):
        from collections import deque
        from core.notify import hub as hub_mod
        hub, target = self._hub(), _RecTarget()
        box = deque([hub_mod._Out('Port 1 is not running')])
        for i in range(hub_mod.MAX_TRIES):
            self.assertEqual(target.given_up, [], i)
            self.assertFalse(hub._send_one('rec', target, box, 1000.0 + i))
        self.assertEqual(target.given_up, ['Port 1 is not running'])
        self.assertEqual(len(box), 0)

    def test_delivered_is_not_dropped(self):
        from collections import deque
        from core.notify import hub as hub_mod
        hub, target = self._hub(), _RecTarget(fail=False)
        self.assertTrue(hub._send_one('rec', target, deque([hub_mod._Out('x')]), 1000.0))
        self.assertEqual(target.given_up, [])

    def test_full_outbox(self):
        from core.notify import hub as hub_mod
        hub, target = self._hub(), _RecTarget()
        hub._targets['rec'] = ({}, target)
        for i in range(hub_mod.OUTBOX_MAX + 1):
            hub._queue_out('rec', f'msg {i}')
        self.assertEqual(target.given_up, ['msg 0'])

    def test_broken_hook_does_not_stop_the_hub(self):
        from collections import deque
        from core.notify import hub as hub_mod
        hub, target = self._hub(), _RecTarget(broken_hook=True)
        out = hub_mod._Out('x')
        out.tries = hub_mod.MAX_TRIES - 1
        box = deque([out])
        self.assertFalse(hub._send_one('rec', target, box, 1000.0))
        self.assertEqual(len(box), 0)
        self.assertEqual(hub.failed, 1)

    def test_base_class_hook_is_a_no_op(self):
        from core.notify.targets import NotifyTarget
        self.assertIsNone(NotifyTarget('x', {}).dropped('text'))


class TestHubWithTelegram(_Case):

    def test_hub_delivers_and_status_text(self):
        from cfg.notify_cfg import getNew_notify_cfg
        from core.notify.hub import NotifyHub
        cfg = getNew_notify_cfg()
        cfg['enabled'] = True
        cfg['targets'] = {'log': {'enabled': False},
                          'telegram': {'enabled': True, 'token': TOKEN, 'chat_ids': [1001], 'commands': False,
                                       'api_url': self.fake.base}}
        hub = NotifyHub(lambda: cfg, station_call=lambda: 'MD1ABC', status_fnc=lambda: 'running 00h01m')
        hub._cfg = hub.cfg()
        hub.publish('sysop_bell', 'Sysop bell on channel 3', detail='MD2XYZ: hi', key='3')
        hub.process()
        self.assertEqual(self.fake.sent, [(1001, 'Sysop bell on channel 3')])
        self.assertEqual(hub.status_text(), 'PoPT MD1ABC running 00h01m')
        hub.stop_targets()


if __name__ == '__main__':
    unittest.main()
