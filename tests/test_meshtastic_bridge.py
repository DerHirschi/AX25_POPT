"""DEV-Meshtastic M5: text bridge mesh <-> console / converse (fake send, real Tk-free converse engine)."""
import unittest
from unittest import mock
from unittest.mock import MagicMock

from ax25.ax25_ports.mesh.config import normalize_mesh_cfg, PORTNUM_TEXT
from ax25.ax25_ports.mesh.link import MeshPacket
from ax25.ax25_ports.mesh.text_bridge import (
    TextBridge, RateLimiter, MeshChatLog, looks_like_call, clean_text, CHUNK, SERVICE,
)
from converse.engine import ConverseEngine
from core.security.calls import CallBlockList
from meshtastic_fake import lib_packet, wait_for, MY_ID, PEER_ID
from test_meshtastic_port import PortCase

PHONE = '!0000c003'
CALL = 'MD2ABC'


class FakeConverse:
    """ LocalConverse bridge API (bridge_login/input/logout) over a real ConverseEngine; 'blocked' calls are
    refused like LocalConverse.bridge_login does with the block list (feature/converse 0eccb4c4). """

    def __init__(self, engine):
        self.engine = engine
        self.blocked = set()
        self.bridges = {}

    def bridge_login(self, handle, call, sink, channel=0, encoding='UTF-8', bridge='bridge', lang=1):
        if call in self.blocked or not self.engine.login(handle, call, sink, encoding=encoding, channel=channel):
            return False
        self.bridges[handle] = bridge
        return True

    def bridge_input(self, handle, line):
        if handle not in self.bridges:
            return False
        if not self.engine.on_line(handle, bytes(line)):
            self.bridges.pop(handle, None)
            return False
        return True

    def bridge_logout(self, handle, reason='/quit'):
        self.bridges.pop(handle, None)
        self.engine.logout(handle, reason)


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeUserDB:
    def __init__(self, calls):
        self.calls = set(calls)

    def get_entry(self, call, add_new=True):
        assert add_new is False
        return object() if call in self.calls or call.split('-')[0] in self.calls else None


def text_pkt(text, node=PHONE, direct=False):
    return MeshPacket(PORTNUM_TEXT, text.encode('utf-8'), node, MY_ID if direct else '^all', broadcast=not direct)


class TestHelpers(unittest.TestCase):
    def test_looks_like_call(self):
        for call in ('MD1ABC', 'md2xy-7', 'MD1AAA', 'MD1AB', 'MD3XYZ-15'):
            self.assertTrue(looks_like_call(call), call)
        for text in ('Hallo', 'Node 1', '', 'MD1ABC-16', '12345', 'ABCDEF'):
            self.assertFalse(looks_like_call(text), text)

    def test_clean_text(self):
        self.assertEqual(clean_text(b'  Hallo\x00\x07Welt\r\n'), 'Hallo  Welt')
        self.assertEqual(clean_text(b'\xff\xfeok'), 'ok')
        self.assertEqual(len(clean_text(b'a' * 2000).encode()), 500)

    def test_rate_limiter(self):
        clock = Clock()
        rl = RateLimiter(per_key=2, total=3, window=60, clock=clock)
        self.assertEqual([rl.allow('a'), rl.allow('a'), rl.allow('a')], ['', '', 'sender'])
        self.assertEqual([rl.allow('b'), rl.allow('c')], ['', 'total'])
        clock.now += 61
        self.assertEqual(rl.allow('a'), '')

    def test_chat_log_bounded_listeners(self):
        log = MeshChatLog(maxlen=3)
        seen = []
        log.add_listener(seen.append)
        log.add_listener(lambda e: 1 / 0)          # a broken listener does not stop the others
        with self.assertLogs('PoPT', level='ERROR'):
            for i in range(5):
                log.add(1, 'rx', PHONE, CALL, f't{i}', False)
        self.assertEqual([e['text'] for e in log.lines()], ['t2', 't3', 't4'])
        self.assertEqual(len(seen), 5)
        log.remove_listener(seen.append)
        log.add(2, 'rx', PHONE, CALL, 'x', False)
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(log.lines(port_id=2)), 1)


class BridgeCase(unittest.TestCase):
    def make(self, **cfg_kw):
        cfg = normalize_mesh_cfg(dict(dict(bridge_console=True, bridge_converse=True,
                                           bridge_nodes={PHONE: CALL}), **cfg_kw))
        self.clock = Clock()
        self.sent = []
        self.security = MagicMock()
        self.blocked = {}                   # call block list of port 5, read through sec.call_match (R41 S6)
        self.own_calls = ['MD1MSH', 'MD3XYZ']
        self.block_list = CallBlockList(lambda: {5: self.blocked}, lambda new: None, port_ids=lambda: [5],
                                        clock=lambda: self.clock.now, own_calls=lambda: list(self.own_calls))
        self.security.call_match.side_effect = self.block_list.match
        self.engine = ConverseEngine(hostname='MD1MSH', clock=lambda: self.clock.now)
        self.converse = FakeConverse(self.engine)
        self.log = MeshChatLog()
        self.bridge = TextBridge(
            5, cfg, lambda payload, dest: self.sent.append((bytes(payload), dest)) or True,
            user_db=FakeUserDB([CALL, 'MD3XYZ', 'MD4LRN']), converse_getter=lambda: self.converse,
            security_getter=lambda: self.security, block_getter=lambda: self.blocked,
            chat_log=self.log, clock=self.clock)
        return self.bridge

    def local_user(self, call='MD5LOC', channel=0):
        out = bytearray()
        handle = object()
        self.assertTrue(self.engine.login(handle, call, out.extend, channel=channel))
        out.clear()
        return handle, out

    def reports(self, kind):
        return [c for c in self.security.report.call_args_list if c.args[:3] == (SERVICE, '', kind)]


class TestIdentityAndRights(BridgeCase):
    def test_manual_table_and_console(self):
        bridge = self.make()
        bridge.on_text(text_pkt('Hallo Mesh'))
        lines = self.log.lines()
        self.assertEqual([(e['call'], e['text'], e['direct'], e['dir']) for e in lines],
                         [(CALL, 'Hallo Mesh', False, 'rx')])

    def test_unknown_sender_refused_and_reported(self):
        bridge = self.make(bridge_nodes={})
        bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(len(self.reports('not_allowed')), 1)
        self.assertEqual(bridge.stats['rx_refused'], 1)

    def test_call_not_in_userdb(self):
        bridge = self.make(bridge_nodes={PHONE: 'MD9NOT'})
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])

    def test_blocked_call(self):
        bridge = self.make()
        self.blocked[CALL] = 1
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])
        self.security.call_match.assert_not_called()          # exact entry: POPT_CFG first, like AX25
        (event,) = self.reports('call_blocked')
        self.assertEqual(event.kwargs, dict(port_id=5, call=CALL, action='ignore'))     # exact: no pattern
        self.assertEqual(self.reports('not_allowed'), [])       # not_allowed stays for bridge_nodes

    def test_names_and_learned_calls_give_no_rights(self):
        """ L21 / R18 S5: only the sysop's table bridge_nodes gives a callsign; free-text names and calls seen
        in AX.25 frames do not (console and converse). """
        bridge = self.make(bridge_nodes={})
        bridge.on_text(text_pkt('a', node='!0000e005'))
        bridge.on_text(text_pkt('b', node='!0000f006', direct=True))
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(self.engine.user_count(), 0)
        self.assertEqual(bridge.stats['rx_refused'], 2)
        self.assertEqual(bridge.resolve_call('!0000f006'), '')

    def test_blocked_in_user_db_or_global_list(self):
        """ L21: the bridge uses PoPT's block check (global block list, 'blocked' on base or SSID entry). """
        from ax25.ax25_ports.mesh.text_bridge import call_blocked

        class Entry:
            def __init__(self, blocked=False):
                self.blocked = blocked

        class DB:
            def __init__(self, table):
                self.table = table

            def get_entry(self, call, add_new=True):
                return self.table.get(call)

        with mock.patch('UserDB.rights_manager.blocked_reason', create=True, new=None):
            self.assertFalse(call_blocked('MD1ABC-7', DB({'MD1ABC': Entry()}), {'block_list': []}))
            self.assertTrue(call_blocked('MD1ABC-7', DB({'MD1ABC': Entry(True)}), {'block_list': []}))
            self.assertTrue(call_blocked('MD1ABC-7', DB({'MD1ABC-7': Entry(True)}), {'block_list': []}))
            self.assertTrue(call_blocked('MD1ABC-7', DB({'MD1ABC': Entry()}), {'block_list': ['md1abc']}))
            self.assertTrue(call_blocked('MD1ABC', None, {'block_list': []}))      # error: fail closed
            # R19 S-M1: the global switch remote_access_allowed works on the bridge too
            self.assertTrue(call_blocked('MD1ABC', DB({'MD1ABC': Entry()}),
                                         {'block_list': [], 'remote_access_allowed': False}))
        with mock.patch('UserDB.rights_manager.blocked_reason', create=True, new=lambda call, **kw: ''):
            self.assertTrue(call_blocked('MD1ABC', DB({}), {'remote_access_allowed': False}))
            self.assertFalse(call_blocked('MD1ABC', DB({}), {'remote_access_allowed': True}))
        bridge = self.make()
        bridge._blocked_fn = lambda call, user_db: call == CALL
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(bridge.stats['rx_refused'], 1)

    def test_not_allowed_reported_once_per_window(self):
        """ R18 S7: a chatty stranger on a public channel gives one event per window, not one per line. """
        bridge = self.make(bridge_nodes={}, bridge_rate_window=60)
        for _ in range(5):
            bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(len(self.reports('not_allowed')), 1)
        self.clock.now += 61
        bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(len(self.reports('not_allowed')), 2)

    def test_security_byte_counter(self):
        bridge = self.make()
        bridge.on_text(text_pkt('Hallo'))
        bridge.send_text('73')
        calls = [c.kwargs for c in self.security.count.call_args_list]
        self.assertEqual(calls, [dict(rx=5, tx=0, port_id=5), dict(rx=0, tx=2, port_id=5)])

    def test_rate_limit_per_sender(self):
        bridge = self.make(bridge_rate_lines=2, bridge_rate_window=60)
        for i in range(4):
            bridge.on_text(text_pkt(f'l{i}'))
        self.assertEqual(len(self.log.lines()), 2)
        self.assertEqual(len(self.reports('rate_limit')), 2)
        self.clock.now += 61
        bridge.on_text(text_pkt('again'))
        self.assertEqual(len(self.log.lines()), 3)

    def test_console_off(self):
        bridge = self.make(bridge_console=False)
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])


class TestCallBlockPatterns(BridgeCase):
    """ R41 S6 (DEV-Security SECURITY>MESHTASTIC-4/5): the port block list via sec.call_match, with patterns. """

    def test_pattern_blocks_a_call_with_ssid(self):
        bridge = self.make(bridge_nodes={PHONE: 'MD2ABC-3'})
        self.blocked['MD2*'] = 2
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(bridge.stats['rx_refused'], 1)
        (event,) = self.reports('call_blocked')
        self.assertEqual(event.kwargs, dict(port_id=5, call='MD2ABC-3', action='reject', pattern='MD2*'))

    def test_pattern_never_hits_an_own_call(self):
        bridge = self.make(bridge_nodes={PHONE: 'MD3XYZ'})
        self.blocked['MD*'] = 2
        bridge.on_text(text_pkt('hallo'))
        self.assertEqual(len(self.log.lines()), 1)              # own call: through
        self.assertEqual(self.reports('call_blocked'), [])
        self.own_calls = []                                     # counter check: the protection is real
        self.block_list.generation += 1
        bridge.on_text(text_pkt('noch mal'))
        self.assertEqual(len(self.log.lines()), 1)
        self.assertEqual(len(self.reports('call_blocked')), 1)

    def test_exact_entry_blocks_without_security_system(self):
        """ DEV-Security SOLL (SECURITY>MESHTASTIC-6): NullSecurity gives (0, ''), exact entries still work. """
        bridge = self.make(bridge_nodes={PHONE: 'MD2ABC-3'})
        self.security.call_match.side_effect = None
        self.security.call_match.return_value = (0, '')
        self.blocked['MD2ABC'] = 2                              # base call entry
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])
        (event,) = self.reports('call_blocked')
        self.assertEqual(event.kwargs, dict(port_id=5, call='MD2ABC-3', action='reject'))
        self.blocked.clear()
        self.blocked['MD2*'] = 2                                # patterns need the security system
        self.clock.now += 61
        bridge.on_text(text_pkt('y'))
        self.assertEqual(len(self.log.lines()), 1)

    def test_without_patterns_nothing_changes(self):
        bridge = self.make()
        self.blocked['MD9OTH'] = 2
        bridge.on_text(text_pkt('hallo'))
        self.assertEqual(len(self.log.lines()), 1)
        self.assertEqual(self.reports('call_blocked'), [])

    def test_one_report_per_call_and_minute(self):
        bridge = self.make()
        self.blocked['MD2*'] = 1
        for _ in range(5):
            bridge.on_text(text_pkt('x'))
        self.assertEqual(len(self.reports('call_blocked')), 1)
        self.assertEqual(bridge.stats['rx_refused'], 5)
        self.clock.now += 61
        bridge.on_text(text_pkt('x'))
        self.assertEqual(len(self.reports('call_blocked')), 2)

    def test_unreadable_block_list_counts_as_not_blocked_but_global_check_stays(self):
        bridge = self.make()
        self.security.call_match.side_effect = RuntimeError('broken')
        with self.assertLogs('PoPT', level='ERROR'):
            bridge.on_text(text_pkt('hallo'))
        self.assertEqual(len(self.log.lines()), 1)
        bridge._blocked_fn = lambda call, user_db: True         # the global check (fail-closed) still refuses
        bridge.on_text(text_pkt('noch mal'))
        self.assertEqual(len(self.log.lines()), 1)


class TestConverse(BridgeCase):
    def test_direct_message_joins_and_reaches_channel(self):
        bridge = self.make()
        _local, out = self.local_user()
        bridge.on_text(text_pkt('Hallo Converse', direct=True))
        self.assertEqual(bridge.converse_users(), [dict(call=CALL, node=PHONE)])
        self.assertIn('Hallo Converse', out.decode())
        self.assertIn(CALL.lower(), out.decode().lower())

    def test_refused_by_converse_bridge_api(self):
        """ CONVERSE>MESHTASTIC-2: bridge_login refuses blocked calls; no converse, no reason to the sender """
        bridge = self.make()
        _local, out = self.local_user()
        self.converse.blocked.add(CALL)
        bridge.on_text(text_pkt('Hallo Converse', direct=True))
        self.assertEqual(bridge.converse_users(), [])
        self.assertNotIn('Hallo Converse', out.decode())
        self.assertEqual(self.sent, [])
        self.assertEqual(len(self.log.lines()), 1)          # the console still shows it (own checks passed)
        self.assertEqual(self.converse.bridges, {})

    def test_uses_bridge_api_with_name_mesh(self):
        bridge = self.make()
        bridge.on_text(text_pkt('hi', direct=True))
        self.assertEqual(list(self.converse.bridges.values()), ['mesh'])
        bridge.shutdown()
        self.assertEqual(self.converse.bridges, {})
        self.assertEqual(self.engine.user_count(), 0)

    def test_broadcast_never_to_converse(self):
        bridge = self.make()
        _local, out = self.local_user()
        bridge.on_text(text_pkt('nur Konsole'))
        self.assertEqual(bridge.converse_users(), [])
        self.assertNotIn('nur Konsole', out.decode())

    def test_converse_lines_go_back_as_direct_message(self):
        bridge = self.make()
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        self.engine.on_line(local, 'Antwort aus Converse'.encode())
        self.assertTrue(self.sent)
        self.assertTrue(all(dest == PHONE for _payload, dest in self.sent))
        self.assertIn('Antwort aus Converse', b' '.join(p for p, _d in self.sent).decode())

    def test_long_converse_line_is_split(self):
        bridge = self.make(bridge_total_lines=100)
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        self.engine.on_line(local, ('wort ' * 70).encode())
        self.assertGreater(len(self.sent), 1)
        self.assertTrue(all(len(payload) <= CHUNK for payload, _dest in self.sent))

    def test_wrapped_converse_text_needs_few_packets(self):
        """ Fehlerjagd R42 F3: Converse wraps a long line at 80 columns; the mesh gets it in as few packets
        as the chunk size allows, not one packet per screen line. Umlauts stay whole. """
        bridge = self.make(bridge_total_lines=100)
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        message = ' '.join(['Grüße', 'aus', 'Köln', 'über', 'Funk'] * 12)       # 300 characters
        self.engine.on_line(local, message.encode('utf-8'))
        self.assertLessEqual(len(self.sent), 2)         # 4 screen lines before the fix
        self.assertTrue(all(len(payload) <= CHUNK for payload, _dest in self.sent))
        text = '\n'.join(payload.decode('utf-8') for payload, _dest in self.sent)
        self.assertEqual(' '.join(text.split()).split(': ', 1)[1], message)
        self.assertTrue(all(dest == PHONE for _payload, dest in self.sent))

    def test_converse_output_without_control_characters(self):
        bridge = self.make()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        user = bridge._users[PHONE]
        bridge.converse_output(user, b'\x07<*MD5LOC*>: hallo\r\r  zweite Zeile \r')
        self.assertEqual(self.sent, [(b'<*MD5LOC*>: hallo\nzweite Zeile', PHONE)])

    def test_tx_limit(self):
        bridge = self.make(bridge_total_lines=3)
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        for i in range(10):
            self.engine.on_line(local, f'line {i}'.encode())
        self.assertLessEqual(len(self.sent), 3)
        self.assertGreater(bridge.stats['tx_limited'], 0)

    def test_commands_allowlist_and_quit(self):
        bridge = self.make()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        bridge.on_text(text_pkt('/topic secret', direct=True))
        self.assertIn(b'not available', self.sent[-1][0])
        bridge.on_text(text_pkt('/quit', direct=True))
        self.assertEqual(bridge.converse_users(), [])
        self.assertFalse(self.engine.is_logged_in(object()))
        self.assertEqual(self.engine.user_count(), 0)

    def test_idle_logout_and_shutdown(self):
        bridge = self.make(bridge_idle_logout=60)
        bridge.on_text(text_pkt('hi', direct=True))
        self.bridge.cfg['bridge_nodes']['!0000f006'] = 'MD3XYZ'
        bridge.on_text(text_pkt('ho', node='!0000f006', direct=True))
        self.assertEqual(self.engine.user_count(), 2)
        self.clock.now += 30
        bridge.on_text(text_pkt('still here', direct=True))
        self.clock.now += 40
        bridge.tick()
        self.assertEqual([u['call'] for u in bridge.converse_users()], [CALL])
        bridge.shutdown()
        self.assertEqual(self.engine.user_count(), 0)

    def test_converse_off(self):
        bridge = self.make(bridge_converse=False)
        bridge.on_text(text_pkt('hi', direct=True))
        self.assertEqual(self.engine.user_count(), 0)
        self.assertEqual(len(self.log.lines()), 1)

    def test_long_text_stops_at_the_first_refused_chunk(self):
        """ Fehlerjagd R42 F4: a full TX queue in the middle of a long text must not leave a gap: the text
        ends at the refused chunk, nothing after it is sent. """
        bridge = self.make(bridge_total_lines=100)
        accepted = []
        answers = iter([True, False] + [True] * 10)
        bridge._send = lambda payload, dest: next(answers) and (accepted.append(bytes(payload)) or True)
        text = ' '.join(['Grüße'] * 150)                 # 6 chunks of up to 200 bytes
        self.assertFalse(bridge.send_text(text))
        self.assertEqual(len(accepted), 1)
        self.assertEqual((bridge.stats['tx'], bridge.stats['tx_failed']), (1, 1))
        self.assertEqual(self.log.lines(), [])

    def test_sysop_send_text(self):
        bridge = self.make()
        self.assertTrue(bridge.send_text('CQ vom Sysop'))
        self.assertEqual(self.sent, [(b'CQ vom Sysop', '^all')])
        self.assertEqual(self.log.lines()[-1]['dir'], 'tx')
        self.assertFalse(bridge.send_text('   '))


class TestPortWithBridge(PortCase):
    def test_port_console_and_send(self):
        from ax25.ax25_ports.mesh.text_bridge import get_chat_log
        port = self.connected_port(dict(bridge_console=True, bridge_nodes={PEER_ID: CALL}))
        self.handler.userDB = FakeUserDB([CALL])
        port.bridge._user_db = self.handler.userDB
        seen = []
        get_chat_log().add_listener(seen.append)
        self.addCleanup(get_chat_log().remove_listener, seen.append)
        self.driver.inject(lib_packet('Hallo Station'.encode(), portnum='TEXT_MESSAGE_APP', to_id=MY_ID))
        self.run_rx()
        self.assertEqual([(e['port_id'], e['call'], e['text'], e['direct']) for e in seen],
                         [(port.port_id, CALL, 'Hallo Station', True)])
        self.assertTrue(port.mesh_send_text('73'))
        self.assertTrue(wait_for(lambda: self.driver.sent))
        self.assertEqual(self.driver.sent[0][1:4], (b'73', PORTNUM_TEXT, '^all'))
        self.assertEqual(port.mesh_status()['bridge_to_console'], 1)

    def test_bridge_off_by_default(self):
        port = self.connected_port()
        self.assertIsNone(port.bridge)
        self.assertFalse(port.mesh_send_text('x'))

    def test_text_without_table_entry_refused(self):
        """ L21: a node outside bridge_nodes gets no callsign, whatever its name on the device. """
        port = self.connected_port(dict(bridge_console=True))
        port.bridge._user_db = FakeUserDB(['MD3XYZ'])
        seen = []
        port.bridge.chat_log = MeshChatLog()
        port.bridge.chat_log.add_listener(seen.append)
        self.driver.inject(lib_packet('moin'.encode(), portnum='TEXT_MESSAGE_APP'))
        self.run_rx()
        self.assertEqual(seen, [])
        self.assertEqual(port.bridge.stats['rx_refused'], 1)

    def test_close_logs_out_converse_users(self):
        port = self.connected_port(dict(bridge_converse=True, bridge_nodes={PEER_ID: CALL}))
        engine = ConverseEngine(hostname='MD1MSH')
        port.bridge._user_db = FakeUserDB([CALL])
        port.bridge._converse_getter = lambda: FakeConverse(engine)
        self.driver.inject(lib_packet('hi'.encode(), portnum='TEXT_MESSAGE_APP', to_id=MY_ID))
        self.run_rx()
        self.assertEqual(engine.user_count(), 1)
        port.close_device()
        self.assertEqual(engine.user_count(), 0)


if __name__ == '__main__':
    unittest.main()
