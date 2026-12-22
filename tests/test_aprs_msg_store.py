"""APRS messages and bulletins, PRIO 32 M1 (BESTAND_APRS_MSG E1-E5, E8, T1, T2, T4): store helpers and
the receive side of APRSsms. Send behaviour stays as it is (test_aprs_send_lock). Invented calls MD<n>xxx."""
import threading
import unittest
from datetime import datetime, timedelta

import aprslib

from aprs_fakes import CfgStore, FakeHandler, aprs_cfg_patch, ax25_conf, digi_cfg, igate_cfg, make_aprs_main
from ax25aprs.aprs_dec import extract_ack
from ax25aprs.aprs_msg_store import (BLN_KEEP_DAYS_DEFAULT, MSG_KEEP_DAYS_DEFAULT, MSG_MAX_DEFAULT, bulletin_id,
                                     msg_default_path, parse_path, prune, retry_interval, retry_params,
                                     split_msg_no, store_limits, upsert_bulletin)

T0 = datetime(2026, 6, 1, 12, 0, 0)


class TestHelpers(unittest.TestCase):

    def test_split_msg_no(self):
        self.assertEqual(split_msg_no('hi{12'), ('hi', '12', None))
        self.assertEqual(split_msg_no('hi{12}'), ('hi', '12', None))
        self.assertEqual(split_msg_no('hi{12}AB'), ('hi', '12', 'AB'))
        self.assertEqual(split_msg_no('hi{ABCDE'), ('hi', 'ABCDE', None))
        self.assertEqual(split_msg_no('a {x} b'), ('a {x} b', None, None))     # not at the end: text
        self.assertEqual(split_msg_no('hi'), ('hi', None, None))
        self.assertEqual(split_msg_no(None), ('', None, None))

    def test_extract_ack_usual_form(self):
        # E4: before, only '{12}' (with closing bracket) was found
        self.assertEqual(extract_ack('hi{12'), ('hi', '12'))
        self.assertEqual(extract_ack('hi{12}AB'), ('hi', '12'))
        self.assertEqual(extract_ack('{7'), ('', '7'))
        self.assertEqual(extract_ack('hi'), ('hi', None))

    def test_bulletin_ids_from_aprslib(self):
        for raw, bid in ((':BLN1     :x', 'BLN1'), (':BLNA     :x', 'BLNA'), (':BLN3WX   :x', 'BLN3WX')):
            with self.subTest(raw=raw):
                self.assertEqual(bulletin_id(aprslib.parse('MD1AAA>APRS:' + raw)), bid)

    def test_upsert(self):
        a = {'from': 'MD1AAA', 'format': 'bulletin', 'bid': '1', 'message_text': 'x', 'rx_time': T0}
        board, status = upsert_bulletin([], a, now=T0)
        self.assertEqual((board, status), ([a], 'new'))
        same, status = upsert_bulletin(board, dict(a), now=T0 + timedelta(hours=1))
        self.assertEqual(status, 'same')
        self.assertIs(same, board)
        self.assertEqual(board[0]['last_rx'], T0 + timedelta(hours=1))
        b = dict(a, message_text='y')
        changed, status = upsert_bulletin(board, b)
        self.assertEqual((changed, status), ([b], 'changed'))
        self.assertEqual(board, [a])                                    # the list given is not changed
        other, status = upsert_bulletin(changed, dict(a, **{'from': 'MD2BBB'}))
        self.assertEqual((len(other), status), (2, 'new'))

    def test_prune(self):
        old = {'rx_time': T0 - timedelta(days=10)}
        heard = {'rx_time': T0 - timedelta(days=10), 'last_rx': T0}
        new = {'rx_time': T0}
        no_time = {}
        self.assertEqual(prune([old, heard, new, no_time], 7, now=T0), [heard, new, no_time])
        self.assertEqual(prune([old, new], 0, now=T0), [old, new])
        self.assertEqual(prune([old, heard, new], 0, 2, now=T0), [heard, new])

    def test_store_limits(self):
        self.assertEqual(store_limits({}), (MSG_KEEP_DAYS_DEFAULT, MSG_MAX_DEFAULT, BLN_KEEP_DAYS_DEFAULT))
        self.assertEqual(store_limits({'aprs_msg_keep_days': 'x', 'aprs_msg_max': -1, 'aprs_bln_keep_days': 0}),
                         (MSG_KEEP_DAYS_DEFAULT, 0, 0))

    def test_retry_interval(self):
        self.assertEqual([retry_interval(n) for n in range(1, 8)], [30, 60, 120, 240, 480, 480, 480])
        self.assertEqual(retry_interval(10 ** 6), 480)
        self.assertEqual(retry_params({'aprs_msg_retry_first': 0, 'aprs_msg_retry_cap': 5,
                                       'aprs_msg_retry_max': 0}), (1, 5, 1))
        self.assertEqual(retry_params({'aprs_msg_retry_first': 60, 'aprs_msg_retry_cap': 10}), (60, 60, 6))

    def test_default_path(self):
        self.assertEqual(msg_default_path(0, {}), ['WIDE1-1', 'WIDE2-1'])
        self.assertEqual(msg_default_path('I-NET', {}), [])
        cfg = {'aprs_msg_path': 'wide2-2', 'aprs_msg_port_paths': {1: '', '2': 'MD3DIG>WIDE1-1*'}}
        self.assertEqual(msg_default_path(0, cfg), ['WIDE2-2'])
        self.assertEqual(msg_default_path(1, cfg), [])
        self.assertEqual(msg_default_path(2, cfg), ['MD3DIG', 'WIDE1-1'])
        self.assertEqual(parse_path('WIDE1-1 qAR MD7IG,TCPIP*'), ['WIDE1-1'])
        self.assertEqual(len(parse_path(','.join(['WIDE1-1'] * 20))), 8)

    def test_bulletin_parts_and_groups(self):
        from ax25aprs.aprs_msg_store import bln_groups, bulletin_parts, bulletin_wanted
        self.assertEqual(bulletin_parts('BLN3WX'), ('3', 'WX'))
        self.assertEqual(bulletin_parts('BLNA'), ('A', ''))
        self.assertEqual(bulletin_parts('3WX'), ('3', 'WX'))
        self.assertEqual(bulletin_parts(None), ('', ''))
        self.assertEqual(bln_groups({'aprs_bln_groups': ['wx', ' club ', 'TOOLONG', 'a/b', 7]}), {'WX', 'CLUB', '7'})
        self.assertEqual(bln_groups({'aprs_bln_groups': 'wx, club'}), {'WX', 'CLUB'})
        self.assertEqual(bln_groups({'aprs_bln_groups': None}), frozenset())
        self.assertEqual(bln_groups(['no dict']), frozenset())
        self.assertTrue(bulletin_wanted({'bln_id': 'BLN3WX'}, frozenset()))
        self.assertTrue(bulletin_wanted({'bln_id': 'BLN1'}, {'WX'}))
        self.assertFalse(bulletin_wanted({'bln_id': 'BLN4CLUB'}, {'WX'}))

    def test_schema_entries(self):
        """ CONFIG>APRS-11: the four bulletin keys are in the settings schema, not remote """
        from cfg import cfg_schema
        from cfg.default_config import getNew_APRS_ais_cfg
        keys = ('aprs_bln_alarm', 'aprs_bln_realarm_min', 'aprs_bln_alarm_is', 'aprs_bln_groups')
        cfg = getNew_APRS_ais_cfg()
        for key in keys:
            entry = cfg_schema.find(f'aprs_ais.{key}')
            self.assertIsNotNone(entry, key)
            self.assertFalse(entry['remote'])
            self.assertTrue(cfg_schema.validate(f'aprs_ais.{key}', cfg[key])[0], key)
        self.assertFalse(cfg_schema.validate('aprs_ais.aprs_bln_realarm_min', -1)[0])
        self.assertTrue(cfg_schema.validate('aprs_ais.aprs_bln_groups', ['WX', 'CLUB'])[0])
        self.assertFalse(cfg_schema.validate('aprs_ais.aprs_bln_groups', [f'G{n}' for n in range(21)])[0])
        from ax25aprs.aprs_msg_store import BLN_GROUP_MAX
        from cfg.schema import aprs as schema_aprs
        self.assertEqual(schema_aprs.BLN_GROUP_MAX, BLN_GROUP_MAX)

    def test_defaults_in_config(self):
        from ax25aprs.aprs_msg_store import bln_alarm_params, bln_groups
        from cfg.default_config import getNew_APRS_ais_cfg
        cfg = getNew_APRS_ais_cfg()
        self.assertEqual(bln_alarm_params(cfg), (True, 300, False))
        self.assertEqual(bln_groups(cfg), frozenset())
        self.assertEqual(bln_alarm_params({'aprs_bln_alarm': 'x', 'aprs_bln_realarm_min': -2}), (True, 0, False))
        self.assertEqual(store_limits(cfg), (90, 5000, 7))
        self.assertEqual(retry_params(cfg), (30, 480, 6))
        self.assertEqual(msg_default_path(0, cfg), ['WIDE1-1', 'WIDE2-1'])


class _GUI:
    def __init__(self):
        self.packs = []
        self.resounds = 0

    def set_aprsMail_alarm(self):
        self.resounds += 1

    def update_aprs_msg_win(self, pack):
        self.packs.append(pack)


class TestReceive(unittest.TestCase):

    def setUp(self):
        self.store = CfgStore(digi=digi_cfg(digi_ports=[]), igate=igate_cfg(igate_ports=[]))
        self._p = aprs_cfg_patch(self.store)
        self._p.__enter__()
        self.gui = _GUI()
        self.handler = FakeHandler(gui=self.gui, stat_calls={0: ['MD9OWN']})
        self.main, _ = make_aprs_main(self.handler)
        self.sms = self.main.aprs_sms
        self.port = self.handler.ports[0]

    def tearDown(self):
        self._p.__exit__(None, None, None)

    def rx(self, info, from_call='MD1AAA'):
        self.main.aprs_ax25frame_rx(0, ax25_conf(from_call, 'APDR16', ['WIDE1-1'], info))

    def pool(self, typ):
        return self.main.get_aprs_msg_pool()[typ]

    def send_with_ack(self, text='hallo', to_call='MD1AAA'):
        pack = {'from': 'MD9OWN', 'addresse': to_call, 'port_id': 0, 'path': ['WIDE1-1']}
        self.sms.send_pn_msg(pack, text, with_ack=True)
        return pack['msgNo']

    # E1 / E5
    def test_announcement_and_group_bulletin_kept(self):
        self.rx(':BLNA     :Treffen Samstag')
        self.rx(':BLN3WX   :Sturmwarnung')
        self.rx(':BLN1     :Netz heute 20 Uhr')
        self.assertEqual([b['bln_id'] for b in self.pool('bulletin')], ['BLNA', 'BLN3WX', 'BLN1'])
        self.assertEqual([p.get('bln_id') for p in self.gui.packs], ['BLNA', 'BLN3WX', 'BLN1'])   # T4

    def test_bulletin_replaced_by_same_sender_and_id(self):
        self.rx(':BLN1     :alt')
        self.rx(':BLN1     :alt')
        self.rx(':BLN1     :neu')
        self.rx(':BLN1     :anders', from_call='MD2BBB')
        self.assertEqual([(b['from'], b['message_text']) for b in self.pool('bulletin')],
                         [('MD1AAA', 'neu'), ('MD2BBB', 'anders')])
        self.assertEqual(len(self.gui.packs), 3)                        # the repeat is not shown again

    # R42 §5.1 E6/E7: bulletin alarm, re-sound until read, groups
    def mail_alarms(self):
        return [a for a in self.handler.api.alarms if a == ('mail', True)]

    def test_new_and_replaced_line_alarm_repeat_does_not(self):
        self.rx(':BLN1     :Netz heute 20 Uhr')
        self.rx(':BLN1     :Netz heute 20 Uhr')            # the redundant repeat of the spec
        self.assertEqual(len(self.mail_alarms()), 1)
        self.rx(':BLN1     :Netz heute 21 Uhr')            # replacement line
        self.assertEqual(len(self.mail_alarms()), 2)
        self.assertEqual(self.sms.bulletin_unread_count(), 1)

    def test_resound_until_read(self):
        import time as _time
        self.rx(':BLNA     :Treffen Samstag')
        t = _time.time()
        self.sms._bulletin_realarm(t + 60)                  # not yet due (5 min)
        self.assertEqual(self.gui.resounds, 0)
        self.sms._bulletin_realarm(t + 301)
        self.assertEqual(self.gui.resounds, 1)
        self.sms._bulletin_realarm(t + 302)                 # next one 5 min later
        self.assertEqual(self.gui.resounds, 1)
        self.assertEqual(self.main.bulletins_mark_read(), 1)
        self.sms._bulletin_realarm(t + 10 ** 6)
        self.assertEqual(self.gui.resounds, 1)
        self.assertEqual(self.main.bulletin_unread_count(), 0)
        self.assertEqual(len(self.mail_alarms()), 1)        # the re-sound is no new notification

    def test_alarm_switch_and_once(self):
        import time as _time
        self.store.ais['aprs_bln_alarm'] = False
        self.rx(':BLN1     :aus')
        self.assertEqual(self.mail_alarms(), [])
        self.assertEqual(self.sms.bulletin_unread_count(), 1)          # still shown as unread
        self.store.ais.update(aprs_bln_alarm=True, aprs_bln_realarm_min=0)
        self.rx(':BLN2     :einmal')
        self.assertEqual(len(self.mail_alarms()), 1)
        self.sms._bulletin_realarm(_time.time() + 10 ** 6)
        self.assertEqual(self.gui.resounds, 0)

    def test_own_line_never_alarms(self):
        own = self.store.stations[0]
        self.rx(':BLN1     :eigenes Bulletin', from_call=own)
        self.assertEqual(self.mail_alarms(), [])
        self.assertEqual(self.sms.bulletin_unread_count(), 0)

    def test_groups_filter_alarm_but_store_all(self):
        self.store.ais['aprs_bln_groups'] = ['wx', 'TOOLONGX', 'a-b']
        self.rx(':BLN3WX   :Sturm')
        self.rx(':BLN4CLUB :Grillen')
        self.rx(':BLNB     :Ankuendigung')                  # announcements always
        self.assertEqual([b['bln_id'] for b in self.pool('bulletin')], ['BLN3WX', 'BLN4CLUB', 'BLNB'])
        self.assertEqual([b['bln_id'] for b in self.pool('bulletin') if b['unread']], ['BLN3WX', 'BLNB'])
        self.assertEqual(len(self.mail_alarms()), 2)

    def test_is_line_no_alarm_unless_switched_on(self):
        from ax25aprs.aprs_constant import APRS_INET_PORT_ID
        def is_rx(text, call):
            pack = aprslib.parse(f'{call}>APRS,TCPIP*,qAC,MD9SRV:{text}')
            pack['port_id'], pack['rx_time'] = APRS_INET_PORT_ID, datetime.now()
            self.main._aprs_process_rx(pack)
        is_rx(':BLN1     :ueber IS', 'MD5AAA')
        self.assertEqual(self.mail_alarms(), [])
        self.assertEqual(self.sms.bulletin_unread_count(), 1)
        self.store.ais['aprs_bln_alarm_is'] = True
        is_rx(':BLN2     :ueber IS', 'MD5AAA')
        self.assertEqual(len(self.mail_alarms()), 1)

    # E9: replaced and expired lines go to the bulletin log
    def test_bulletin_log_file_owner_only(self):
        """ B-0481: the bulletin log opens owner-only (0600), also after a rollover """
        import logging
        from cfg.log_files import PrivateRotatingFileHandler
        handlers = logging.getLogger('APRSBulletins').handlers
        self.assertTrue(handlers)
        self.assertTrue(all(isinstance(h, PrivateRotatingFileHandler) for h in handlers), handlers)

    def test_replaced_and_expired_lines_logged(self):
        with self.assertLogs('APRSBulletins', 'INFO') as logs:
            self.rx(':BLN1     :alt')
            self.rx(':BLN1     :alt')                       # same line: nothing logged
            self.rx(':BLN1     :neu')
            self.rx(':BLN3WX   :Sturm')
            for b in self.pool('bulletin'):
                if b['bln_id'] == 'BLN3WX':
                    b['rx_time'] = datetime.now() - timedelta(days=30)
            self.sms._prune_pool()
        lines = [r.getMessage() for r in logs.records]
        self.assertEqual(len(lines), 2)
        self.assertTrue(lines[0].startswith('replaced · MD1AAA · BLN1 · port 0 · last '), lines[0])
        self.assertTrue(lines[0].endswith(' · alt'))
        self.assertTrue(lines[1].startswith('expired · MD1AAA · BLN3WX · '), lines[1])
        self.assertEqual([b['message_text'] for b in self.pool('bulletin')], ['neu'])

    def test_bulletin_log_line_is_clean(self):
        from ax25aprs.aprs_msg_store import bulletin_log_line
        line = bulletin_log_line('replaced', {'from': 'MD1AAA\r\n', 'bln_id': 'BLN1', 'port_id': 0,
                                              'message_text': 'x\r\n2026-12-22 14:00:00.000 ERROR    fake' + 'y' * 99})
        self.assertNotIn('\n', line)
        self.assertNotIn('\r', line)
        self.assertLessEqual(len(line.split(' · ')[-1]), 67)
        self.assertIn('MD1AAA??', line)

    # E2
    def test_rej_is_not_ack(self):
        msg_no = self.send_with_ack()
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.rx(f':MD9OWN   :rej{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-1]['ack_state'], 'rej')
        self.assertEqual(self.gui.packs[-1]['ack_state'], 'rej')

    def test_ack(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ack{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-1]['ack_state'], 'ack')

    def test_ack_from_other_station_ignored(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ack{msg_no}', from_call='MD2BBB')
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.assertEqual(self.pool('message')[-1]['ack_state'], 'queued')       # M2: unchanged

    # E3
    def test_reply_ack_acknowledges_our_message(self):
        msg_no = self.send_with_ack()
        self.rx(f':MD9OWN   :ja gerne{{7}}{msg_no}')
        self.assertEqual(self.sms.get_spooler_buffer(), {})
        self.assertEqual(self.pool('message')[-2]['ack_state'], 'ack')
        self.assertEqual(self.pool('message')[-1]['message_text'], 'ja gerne')
        # Q4 (on by default): to a reply-ack station the ack is the exact copy 'ackMM}AA'
        self.assertEqual(self.port.sent[-1]['text'], f':MD1AAA   :ack7}}{msg_no}'.encode())

    def test_reply_ack_capable_without_ack(self):
        msg_no = self.send_with_ack()
        self.rx(':MD9OWN   :ok{8}')
        self.assertIn(msg_no, self.sms.get_spooler_buffer())
        self.assertEqual(self.pool('message')[-1]['msgNo'], '8')

    # E8
    def test_message_count_limit(self):
        self.store.ais['aprs_msg_max'] = 3
        for n in range(5):
            self.rx(f':MD2BBB   :nachricht {n}')
        self.assertEqual([m['message_text'] for m in self.pool('message')],
                         ['nachricht 2', 'nachricht 3', 'nachricht 4'])

    def test_age_limit_on_load(self):
        now = datetime.now()
        pool = {
            'message': [{'from': 'MD1AAA', 'addresse': 'MD2BBB', 'message_text': 'alt', 'format': 'message',
                         'rx_time': now - timedelta(days=91)},
                        {'from': 'MD1AAA', 'addresse': 'MD2BBB', 'message_text': 'neu', 'format': 'message',
                         'rx_time': now}],
            'bulletin': [{'from': 'MD1AAA', 'bid': '1', 'format': 'bulletin', 'message_text': 'b',
                          'rx_time': now - timedelta(days=8)}]}
        with self.store.runtime.locked() as data:
            data['aprs_msg_pool'] = pool
        main, _ = make_aprs_main(FakeHandler())
        pool = main.get_aprs_msg_pool()
        self.assertEqual([m['message_text'] for m in pool['message']], ['neu'])
        self.assertEqual(pool['bulletin'], [])

    # review M1 S1: the runtime copy is taken under the pool lock and holds own dicts
    def test_save_runtime_copies_dicts(self):
        from ax25aprs.aprs_runtime import get_runtime
        self.rx(':BLN1     :Netz')
        self.rx(':MD9OWN   :hallo{3')
        self.sms.save_runtime()
        saved = get_runtime('aprs_msg_pool')
        self.assertEqual(saved['bulletin'][0]['message_text'], 'Netz')
        self.sms.aprs_msg_pool['bulletin'][0]['last_rx'] = 'x'
        self.assertNotIn('last_rx', get_runtime('aprs_msg_pool')['bulletin'][0])

    def test_save_runtime_while_rx_sets_keys(self):
        for n in range(200):
            self.rx(f':BLN{n % 10}     :b{n}', from_call=f'MD{n % 9}AAA')
        errors, stop = [], threading.Event()

        def touch():
            n = 0
            while not stop.is_set():
                for pack in list(self.sms.aprs_msg_pool['bulletin']):
                    with self.sms._pool_lock:
                        pack[f'k{n % 50}'] = n
                n += 1

        worker = threading.Thread(target=touch)
        worker.start()
        try:
            for _ in range(30):
                self.sms.save_runtime()
        except RuntimeError as ex:          # pragma: no cover
            errors.append(ex)
        finally:
            stop.set()
            worker.join(5)
        self.assertEqual(errors, [])

    # review M1 S2
    def test_del_pn_msgs_of(self):
        self.rx(':MD9OWN   :an mich')
        self.rx(':MD2BBB   :andere', from_call='MD3CCC')
        self.rx(':MD1AAA   :zurueck', from_call='MD9OWN')
        self.sms.del_pn_msgs_of('MD1AAA')
        self.assertEqual([m['message_text'] for m in self.pool('message')], ['andere'])

    def test_cli_aclear_uses_core(self):
        from types import SimpleNamespace
        from cli.cli_commands.cli_cmd_aprsChat import CliCmdAprsChat
        calls = []
        ais = SimpleNamespace(aprs_sms=SimpleNamespace(del_pn_msgs_of=calls.append))
        cli = SimpleNamespace(_popt_handler=SimpleNamespace(get_aprs_ais=lambda: ais), _to_call_str='MD1AAA-5',
                              _getTabStr_CLI=lambda key: key, NO_APRS_CALL=CliCmdAprsChat.NO_APRS_CALL,
                              _cliMain=SimpleNamespace(call_unproven=lambda: False))   # proven call (U3)
        cli._own_aprs_call = lambda: CliCmdAprsChat._own_aprs_call(cli)
        self.assertIn('aprs_clear_done', CliCmdAprsChat.cmd_aprs_clear(cli))
        self.assertEqual(calls, ['MD1AAA'])

    # review M1 N2
    def test_bulletin_text_keeps_brace_end(self):
        self.rx(':BLN1     :Treffen {Ort')
        self.assertEqual(self.pool('bulletin')[0]['message_text'], 'Treffen {Ort')

    # T1
    def test_spooler_buffer_is_a_copy(self):
        msg_no = self.send_with_ack()
        buf = self.sms.get_spooler_buffer()
        buf[msg_no]['N'] = 99
        buf.clear()
        self.assertEqual(self.sms.get_spooler_buffer()[msg_no]['N'], 0)

    def test_spooler_threads(self):
        errors = []

        def reader():
            try:
                for _ in range(300):
                    for pack in self.sms.get_spooler_buffer().values():
                        pack['N']
            except Exception as ex:         # pragma: no cover
                errors.append(ex)

        def writer():
            try:
                for n in range(150):
                    self.send_with_ack(f'x{n}', to_call=f'MD{n % 9}XXX')
                    self.sms._reset_address_in_spooler({'addresse': 'MD9OWN', 'from': 'MD1XXX'})
            except Exception as ex:         # pragma: no cover
                errors.append(ex)

        threads = [threading.Thread(target=reader), threading.Thread(target=writer),
                   threading.Thread(target=self.sms.aprs_sms_tasker)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(errors, [])



class TestChatAckMark(unittest.TestCase):
    """ E2: the chat tab shows a rejected message as rejected (before: like an acknowledged one) """

    def test_marks(self):
        from types import SimpleNamespace
        from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
        spool = {'5': {'N': 1}, '6': {'N': 3}}
        frame = SimpleNamespace(_aprs_main=SimpleNamespace(get_spooler_buffer=lambda: spool))
        mark = lambda **m: APRSChatFrame._get_ack(frame, m)       # noqa: E731
        self.assertEqual(mark(msgNo='7', ack_state='rej'), '⛔')
        self.assertEqual(mark(msgNo='7', ack_state='ack'), '✔')
        self.assertEqual(mark(msgNo='5'), '⏳')
        self.assertEqual(mark(msgNo='6'), '⏳')                     # M2: in the spooler = waiting
        self.assertEqual(mark(msgNo='8', ack_state='timeout'), '❌')
        self.assertEqual(mark(), '')
        self.assertEqual(mark(msgNo='9', ack_state='resent'), '↻')        # M2 rest
        self.assertEqual(mark(msgNo='9', ack_state='queued'), '⏳')
        self.assertEqual(mark(msgNo='9'), '✔')                     # stored before M2, no longer spooled


class TestMsgStatus(unittest.TestCase):
    """ PRIO 32 M2 rest: status per message (Tk-free helpers for the windows) """

    def test_status(self):
        from ax25aprs.aprs_msg_store import msg_status
        self.assertEqual(msg_status({}), 'noack')
        self.assertEqual(msg_status(None), 'noack')
        self.assertEqual(msg_status({'msgNo': '3'}), 'old')
        self.assertEqual(msg_status({'msgNo': '3'}, in_spooler=True), 'sent')
        for state in ('queued', 'sent', 'ack', 'rej', 'timeout', 'resent'):
            self.assertEqual(msg_status({'msgNo': '3', 'ack_state': state}), state)
        self.assertEqual(msg_status({'msgNo': '3', 'ack_state': 'bogus'}), 'old')

    def test_text_and_resend(self):
        from ax25aprs.aprs_msg_store import can_resend, msg_status_text
        self.assertEqual(msg_status_text({'msgNo': '3', 'ack_state': 'sent', 'tries': 2}, max_tries=6), '⏳ 2/6')
        self.assertEqual(msg_status_text({'msgNo': '3', 'ack_state': 'timeout', 'tries': 6}), '❌ 6')
        self.assertEqual(msg_status_text({'msgNo': '3', 'ack_state': 'ack', 'tries': 1}), '✔')
        self.assertEqual(msg_status_text({}), '')
        self.assertEqual([can_resend({'msgNo': '3', 'ack_state': s}) for s in ('rej', 'timeout', 'ack', 'sent',
                                                                                'resent')],
                         [True, True, False, False, False])
        self.assertFalse(can_resend({'ack_state': 'timeout'}))
        self.assertFalse(can_resend(None))


class TestPnWindowResend(unittest.TestCase):
    """ M2: PN window - status column and 'Neu senden' on the chosen message (without building the window) """

    def setUp(self):
        from types import SimpleNamespace
        from unittest import mock
        from gui.aprs.guiAPRS_SMS.guiAPRS_pn_msg import APRS_msg_SYS_PN
        self.cls = APRS_msg_SYS_PN
        self._p = mock.patch('gui.aprs.guiAPRS_SMS.guiAPRS_pn_msg.POPT_CFG.get_stat_CFG_keys',
                             return_value=['MD9OWN'])
        self._p.start()
        self.calls = []
        btn_state = []
        self.win = SimpleNamespace(
            _aprs_pn_msg=[{'from': 'MD1AAA', 'addresse': 'MD9OWN', 'msgNo': '4'},
                          {'from': 'MD9OWN', 'addresse': 'MD1AAA', 'msgNo': '7', 'ack_state': 'timeout',
                           'tries': 6}],
            _sel_msg_key=None,
            _aprs_ais=SimpleNamespace(resend_aprs_msg=lambda *a: self.calls.append(a) or True),
            _resend_btn=SimpleNamespace(configure=lambda **kw: btn_state.append(kw['state'])),
            _update_tree=lambda: None, update_spooler_tree=lambda: None)
        self.btn_state = btn_state
        for name in ('_selected_msg', '_update_resend_btn', '_btn_resend_msg'):
            setattr(self.win, name, getattr(self.cls, name).__get__(self.win))

    def tearDown(self):
        self._p.stop()

    def test_state_column_only_own(self):
        own, other = self.win._aprs_pn_msg[1], self.win._aprs_pn_msg[0]
        self.assertEqual(self.cls._state_text(own, {}, 6), '❌ 6/6')
        self.assertEqual(self.cls._state_text(other, {'4': {}}, 6), '')

    def test_resend_chosen_message(self):
        self.win._update_resend_btn()
        self.win._sel_msg_key = ('MD9OWN', 'MD1AAA', '7')
        self.win._update_resend_btn()
        self.assertEqual(self.btn_state, ['disabled', 'normal'])
        self.win._btn_resend_msg()
        self.assertEqual(self.calls, [('MD9OWN', 'MD1AAA', '7')])
        self.win._sel_msg_key = ('MD1AAA', 'MD9OWN', '4')               # received: nothing to resend
        self.win._btn_resend_msg()
        self.win._update_resend_btn()
        self.assertEqual((len(self.calls), self.btn_state[-1]), (1, 'disabled'))


class TestPnWindowPanes(unittest.TestCase):
    """ B-0400 (main frame does not scroll): the spooler pane of the PN window keeps its width """

    def test_rule(self):
        from gui.aprs.guiAPRS_SMS.guiAPRS_pn_msg import keep_right_pane
        self.assertIsNone(keep_right_pane(1200, 560, 870, 330))             # fits already
        self.assertEqual(keep_right_pane(1200, 560, 1100, 330), (560, 870))  # lists give way
        self.assertEqual(keep_right_pane(800, 560, 780, 330, 120), (350, 470))  # then the editor
        self.assertIsNone(keep_right_pane(1, 0, 0, 330))                      # not mapped yet

    def test_window_panes(self):
        import tkinter as tk
        from tkinter import ttk
        from types import SimpleNamespace
        from gui.aprs.guiAPRS_SMS.guiAPRS_pn_msg import APRS_msg_SYS_PN
        try:
            root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(root.destroy)
        root.geometry('1200x300')
        pw = ttk.PanedWindow(root, orient=tk.HORIZONTAL)
        pw.pack(fill=tk.BOTH, expand=True)
        frames = [ttk.Frame(pw) for _ in range(3)]
        tk.Frame(frames[0], width=560, height=10).pack()
        tk.Frame(frames[1], width=900, height=10).pack()                       # wide message list
        right_btn = ttk.Button(frames[2], text='Reset  Delete  ' * 3)
        right_btn.pack()
        for f in frames:
            pw.add(f, weight=1)
        win = SimpleNamespace(_paned_window=pw, _right_frame=frames[2])
        pw.bind('<Configure>', lambda e: APRS_msg_SYS_PN._keep_right_pane(win), add='+')
        for _ in range(5):
            root.update()
        self.assertLessEqual(right_btn.winfo_rootx() + right_btn.winfo_width(),
                             pw.winfo_rootx() + pw.winfo_width())


if __name__ == '__main__':
    unittest.main()
