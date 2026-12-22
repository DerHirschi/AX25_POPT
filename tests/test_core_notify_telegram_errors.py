"""Notify bug hunt N1 (KOORDINATION>PLAN-HEADLESS-19): Telegram answers by kind.
Before, every error was one of four attempts: a chat that blocked the bot held every message 3.5 min and the
outbox for all chats, a rate limit (429) or an outage of a few minutes used up the attempts and lost the message,
a text Telegram refuses was tried four times. Now: 429/outage/refused token wait (TargetBusy, kept), a refusing
chat is left out, a refused text is dropped at once (TargetRejected). Over the fake Bot API (real HTTP)."""
import cli  # noqa: F401  (import order)
import unittest
from collections import deque

from core.notify import hub as hub_mod
from core.notify import telegram as tg
from core.notify.targets import TargetBusy, TargetRejected
from test_core_notify_telegram import TOKEN, FakeBotAPI, setUpModule, tearDownModule  # noqa: F401  (host key)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


class _Case(unittest.TestCase):
    def setUp(self):
        self.fake = FakeBotAPI()
        self.addCleanup(self.fake.close)
        self.clock = Clock()

    def target(self, chat_ids=(1001, 1002)):
        cfg = {'enabled': True, 'token': TOKEN, 'chat_ids': list(chat_ids), 'api_url': self.fake.base,
               'commands': False}
        return tg.TelegramTarget('telegram', cfg, clock=self.clock)

    def fail(self, chats, code, desc, params=None):
        self.fake.fail_chats = set(chats)
        self.fake.fail_code, self.fake.fail_desc, self.fake.fail_params = code, desc, params


class TestApiError(_Case):
    def test_code_and_retry_after(self):
        self.fail({1001}, 429, 'Too Many Requests: retry after 17', {'retry_after': 17})
        api = tg.TelegramAPI(TOKEN, self.fake.base)
        with self.assertRaises(tg.TelegramError) as ctx:
            api.send_message(1001, 'x')
        self.assertEqual((ctx.exception.code, ctx.exception.retry_after), (429, 17))
        self.assertNotIn(TOKEN, str(ctx.exception))
        self.assertIsInstance(ctx.exception, RuntimeError)         # old callers catch RuntimeError

    def test_kinds(self):
        self.assertTrue(tg.TelegramError('', 403, 'Forbidden: bot was blocked by the user').chat_refused())
        self.assertTrue(tg.TelegramError('', 400, 'Bad Request: chat not found').chat_refused())
        self.assertFalse(tg.TelegramError('', 400, 'Bad Request: message is too long').chat_refused())
        self.assertTrue(tg.TelegramError('', 401, 'Unauthorized').token_refused())
        self.assertTrue(tg.TelegramError('no answer').unreachable())
        self.assertTrue(tg.TelegramError('', 502, 'Bad Gateway').unreachable())

    def test_network_error_has_no_code(self):
        api = tg.TelegramAPI(TOKEN, 'http://127.0.0.1:9')          # nothing listens there
        with self.assertRaises(tg.TelegramError) as ctx:
            api.send_message(1001, 'x')
        self.assertIsNone(ctx.exception.code)


class TestTarget(_Case):
    def test_rate_limit_waits_and_keeps_the_chats_done(self):
        target = self.target()
        self.fail({1002}, 429, 'Too Many Requests', {'retry_after': 12})
        with self.assertRaises(TargetBusy) as ctx:
            target.send('alarm')
        self.assertEqual(ctx.exception.wait, 12)
        self.fake.fail_chats = set()
        self.assertTrue(target.send('alarm'))
        self.assertEqual(self.fake.sent, [(1001, 'alarm'), (1002, 'alarm')])       # 1001 not twice

    def test_outage_waits_longer_each_time(self):
        target = self.target()
        self.fail({1001, 1002}, 502, 'Bad Gateway')
        waits = []
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for _ in range(5):
                with self.assertRaises(TargetBusy) as ctx:
                    target.send('alarm')
                waits.append(ctx.exception.wait)
        self.assertEqual(waits, [30, 60, 120, 300, 300])
        self.assertEqual(len([x for x in logs.output if 'not reachable' in x]), 1)     # once, not per try
        self.fake.fail_chats = set()
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertTrue(target.send('alarm'))
        self.assertIn('reachable again', '\n'.join(logs.output))

    def test_blocked_chat_is_left_out(self):
        target = self.target()
        self.fail({1002}, 403, 'Forbidden: bot was blocked by the user')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertTrue(target.send('first'))              # 1001 has it: delivered
        self.assertIn('refuses the bot', '\n'.join(logs.output))
        self.assertNotIn('1002', '\n'.join(logs.output))        # chat id masked
        self.assertTrue(target.send('second'))
        self.assertEqual(self.fake.sent, [(1001, 'first'), (1001, 'second')])
        self.assertEqual(len([p for p in self.fake.paths if p.endswith('sendMessage')]), 3)   # 1002 asked once
        self.assertEqual(target.problem(), '')
        self.clock.t += tg.CHAT_RETRY_S + 1                     # later: asked again
        self.fake.fail_chats = set()
        self.assertTrue(target.send('third'))
        self.assertIn((1002, 'third'), self.fake.sent)

    def test_every_chat_refuses(self):
        target = self.target()
        self.fail({1001, 1002}, 400, 'Bad Request: chat not found')
        with self.assertLogs('PoPT', 'WARNING'), self.assertRaises(TargetBusy):
            target.send('alarm')                                # kept: nobody got it
        self.assertIn('every chat refused', target.problem())
        self.clock.t += tg.CHAT_RETRY_S + 1
        self.assertEqual(target.problem(), '')

    def test_token_refused(self):
        target = self.target()
        self.fail({1001}, 401, 'Unauthorized')
        with self.assertLogs('PoPT', 'WARNING') as logs, self.assertRaises(TargetBusy) as ctx:
            target.send('alarm')
        self.assertEqual(ctx.exception.wait, tg.TOKEN_RETRY_S)
        self.assertNotIn(TOKEN, '\n'.join(logs.output))
        self.assertIn('token refused', target.problem())
        self.assertFalse(target.send('alarm'))                  # no request while refused
        self.clock.t += tg.TOKEN_RETRY_S + 1
        self.fake.fail_chats = set()
        self.assertTrue(target.send('alarm'))

    def test_refused_text(self):
        target = self.target()
        self.fail({1001, 1002}, 400, 'Bad Request: message text is empty')
        with self.assertRaises(TargetRejected) as ctx:
            target.send('x')
        self.assertIn('message text is empty', ctx.exception.reason)

    def test_group_chat_gap(self):
        self.assertEqual(self.target().min_gap_s, 1.0)
        self.assertEqual(self.target(chat_ids=(1001, -100123)).min_gap_s, tg.GROUP_GAP_S)


class _Busy:
    min_gap_s = 1.0
    local = False
    skip_categories = frozenset()

    def __init__(self, exc):
        self.exc = exc
        self.given_up = []

    def problem(self):
        return ''

    def send(self, _text):
        raise self.exc

    def dropped(self, text):
        self.given_up.append(text)


class TestHub(unittest.TestCase):
    def _hub(self):
        return hub_mod.NotifyHub(lambda: {}, station_call=lambda: 'MD1ABC')

    def test_busy_keeps_the_message_without_using_an_attempt(self):
        hub, target = self._hub(), _Busy(TargetBusy('Telegram rate limit', 12))
        box = deque([hub_mod._Out('x')])
        with self.assertLogs('PoPT', 'INFO'):
            for i in range(hub_mod.MAX_TRIES * 3):
                self.assertFalse(hub._send_one('t', target, box, 1000.0 + i))
        self.assertEqual((len(box), box[0].tries, hub.failed), (1, 0, 0))
        self.assertEqual(hub._next_send['t'], 1000.0 + hub_mod.MAX_TRIES * 3 - 1 + 12)

    def test_busy_wait_is_bounded(self):
        hub = self._hub()
        with self.assertLogs('PoPT', 'INFO'):
            for wait, expected in ((0, hub_mod.BUSY_WAIT_S[0]), (10 ** 9, hub_mod.BUSY_WAIT_S[1])):
                hub._send_one('bounded', _Busy(TargetBusy('x', wait)), deque([hub_mod._Out('x')]), 0.0)
                self.assertEqual(hub._next_send['bounded'], expected)

    def test_rejected_is_dropped_at_once(self):
        hub, target = self._hub(), _Busy(TargetRejected('Telegram: message is too long'))
        box = deque([hub_mod._Out('x'), hub_mod._Out('y')])
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertFalse(hub._send_one('t', target, box, 1000.0))
        self.assertEqual([o.text for o in box], ['y'])
        self.assertEqual((hub.failed, target.given_up), (1, ['x']))
        self.assertIn('message refused (Telegram: message is too long)', '\n'.join(logs.output))

    def test_full_outbox_is_logged(self):
        hub = self._hub()
        with self.assertLogs('PoPT', 'WARNING') as logs:
            for i in range(hub_mod.OUTBOX_MAX + 3):
                hub._queue_out('full', f'msg {i}')
        self.assertEqual(hub.dropped, 3)
        self.assertEqual(len([x for x in logs.output if 'oldest dropped' in x]), 1)      # throttled


if __name__ == '__main__':
    unittest.main()
