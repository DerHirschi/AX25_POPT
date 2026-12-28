"""
R73 user bug (2.127.91): converse nickname and personal text were not stored. /pers kept the text in memory only
("saved" though nothing reached the disk), /nick not at all, and what the host network told of its users was lost.
Now converse/pers_store keeps both over a restart: per login name what the user set here, per name@host what a
host link told (with its time), as TNN. Restart = a new engine on the same file. Engines joined in memory
(tests/test_converse_hosts); hosts and calls invented (MD<n>xxx).
"""
import json
import os
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from converse import pers_store as ps
from converse.engine import ConverseEngine
from log_assert import assert_no_logs
from test_converse_hosts import Clock, Net, User


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, ps.FILE_NAME)
        self.clock = Clock()
        # every test sees the store's log lines (log_throttled keeps its keys per process)
        p = mock.patch.object(ps, 'log_throttled', lambda lg, level, key, msg, *a, **k: lg.log(level, msg))
        p.start()
        self.addCleanup(p.stop)

    def engine(self, host='md1nod'):
        eng = ConverseEngine(hostname=host, clock=self.clock)
        eng.set_pers_path(self.path)
        return eng

    def restart(self, eng, host='md1nod'):
        eng.shutdown()                  # the stop writes what is left
        return self.engine(host)

    def file(self) -> dict:
        with open(self.path, encoding='utf-8') as fh:
            return json.load(fh)


class TestLocalUser(Base):
    def test_nick_and_text_after_a_restart(self):
        eng = self.engine()
        u = User(eng, 'MD2ABC-3')
        u.say('/nick Ali')
        u.say('/pers Ali in MD-Stadt, 2 m')
        self.assertIn('saved', (u.say('/pers') and u.out()))
        eng = self.restart(eng)
        u = User(eng, 'MD2ABC')
        text = u.out()
        self.assertIn('set.\rAli in MD-Stadt, 2 m\r***\r', text)        # TNN form (R75 interop F4)
        self.assertEqual(eng.find_login('md2abc').nick, 'Ali')
        self.assertEqual(self.file()['local']['md2abc']['pers'], 'Ali in MD-Stadt, 2 m')

    def test_nonick_and_pers_at_delete_for_good(self):
        eng = self.engine()
        u = User(eng, 'MD2ABC')
        u.say('/nick Ali')
        u.say('/pers hello')
        eng = self.restart(eng)
        u = User(eng, 'MD2ABC')
        u.say('/nonick')
        u.say('/pers @')
        eng = self.restart(eng)
        u = User(eng, 'MD2ABC')
        self.assertIn('Please set your personal text', u.out())
        self.assertEqual(eng.find_login('md2abc').nick, '')
        self.assertEqual(self.file()['local'], {})

    def test_nick_taken_meanwhile_not_restored(self):
        eng = self.engine()
        u = User(eng, 'MD2ABC')
        u.say('/nick Ali')
        eng = self.restart(eng)
        other = User(eng, 'MD3DEF')
        other.say('/nick Ali')
        User(eng, 'MD2ABC')
        self.assertEqual(eng.find_login('md2abc').nick, '')
        self.assertEqual(eng.find_login('md3def').nick, 'Ali')

    def test_control_characters_and_lengths(self):
        eng = self.engine()
        u = User(eng, 'MD2ABC')
        u.say('/pers a\x1b[31mred\x07 ' + 'x' * 400)
        user = eng.find_login('md2abc')
        self.assertNotIn('\x1b', user.pers)
        self.assertNotIn('\x07', user.pers)
        self.assertLessEqual(len(user.pers), 256)
        u.say('/nick Ab\x1bcdefghijklmn')
        self.assertEqual(user.nick, 'Abcdefghi')
        self.assertEqual(eng.pers_store.local('md2abc'), (user.nick, user.pers))


class TestFromTheNet(Base):
    def setUp(self):
        super().setUp()
        self.a = self.engine('md1aaa')
        self.b = ConverseEngine(hostname='md2bbb', clock=self.clock)      # the other host: memory only
        self.net = Net()
        self.net.link(self.a, self.b)

    def test_learned_text_and_nick_kept_and_given_at_a_local_login(self):
        far = User(self.b, 'MD5XYZ')
        far.say('/pers far away text')
        far.say('/nick Zed')
        self.net.pump()
        self.assertEqual(self.a.pers_store.net('md5xyz', 'md2bbb'), ('Zed', 'far away text'))
        t0 = self.file_after_stop()['net']['md5xyz@md2bbb']['t']
        a = self.engine('md1aaa')                                           # restart of md1aaa
        self.assertEqual(a.pers_store.net('md5xyz', 'md2bbb'), ('Zed', 'far away text'))
        self.assertEqual(t0, self.clock.t)
        here = User(a, 'MD5XYZ')                                            # the user comes here later
        self.assertIn('set.\rfar away text\r***\r', here.out())

    def test_update_and_delete_from_the_net(self):
        far = User(self.b, 'MD5XYZ')
        far.say('/pers first')
        self.net.pump()
        self.clock.t += 100
        far.say('/pers second')
        self.net.pump()
        self.assertEqual(self.a.pers_store.net('md5xyz', 'md2bbb')[1], 'second')
        far.say('/pers @')
        self.net.pump()
        self.assertEqual(self.a.pers_store.net('md5xyz', 'md2bbb'), ('', ''))

    def file_after_stop(self) -> dict:
        self.a.shutdown()
        return self.file()

    def test_a_local_entry_wins(self):
        mine = User(self.a, 'MD5XYZ')
        mine.say('/pers my own')
        self.a.logout(mine)
        far = User(self.b, 'MD5XYZ')
        far.say('/pers far text')
        self.net.pump()
        self.b.logout(far)                                                  # one login per name in the net
        self.net.pump()
        again = User(self.a, 'MD5XYZ')
        self.assertIn('set.\rmy own\r***\r', again.out())

    def test_net_flood_never_pushes_a_local_entry_out(self):
        store = ps.PersStore(clock=self.clock, local_max=2, net_max=3)
        store.set_local('md2abc', pers='mine')
        for i in range(10):
            self.clock.t += 1
            store.learn(f'md5x{i}', 'md2bbb', pers=f'text {i}')
        self.assertEqual(store.local('md2abc'), ('', 'mine'))
        self.assertEqual(len(store), 4)
        self.assertEqual(store.net('md5x0', 'md2bbb'), ('', ''))           # the oldest went
        self.assertEqual(store.net('md5x9', 'md2bbb'), ('', 'text 9'))


class TestSecurityReview(Base):
    """ SECURITY>CORE-116 """
    def test_full_net_book_never_stops_a_local_entry_from_being_stored(self):
        store = ps.PersStore(self.path, clock=self.clock)
        for i in range(ps.NET_MAX):
            self.clock.t += 1
            store.learn(f'm{i:03d}a', f'host{i % 7}', nick='nick', pers='\U0001F600' * 255)
        store.set_local('md2abc', pers='mine')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            store.flush()
        self.assertIn('oldest net entries not written', ''.join(logs.output))
        self.assertLessEqual(os.path.getsize(self.path), ps.FILE_MAX)
        again = ps.PersStore(self.path, clock=self.clock)
        self.assertEqual(again.local('md2abc'), ('', 'mine'))
        self.assertEqual(again.net(f'm{ps.NET_MAX - 1:03d}a', f'host{(ps.NET_MAX - 1) % 7}')[1], '\U0001F600' * 255)
        self.assertEqual(again.net('m000a', 'host0'), ('', ''))                # the oldest left out

    def test_full_local_book_of_emoji_always_written(self):
        """ SECURITY>CORE-117: 500 local entries of 256 emoji (4 bytes each in UTF-8) plus a full net book """
        store = ps.PersStore(self.path, clock=self.clock)
        for i in range(ps.LOCAL_MAX):
            self.clock.t += 1
            store.set_local(f'l{i:03d}a', nick='n' * 9, pers='\U0001F600' * 256)
        for i in range(ps.NET_MAX):
            self.clock.t += 1
            store.learn(f'm{i:03d}a', 'md2bbb', pers='\U0001F600' * 255)
        with self.assertLogs('PoPT', 'WARNING'):
            store.flush()
        again = ps.PersStore(self.path, clock=self.clock)
        self.assertEqual(again.rows('local', limit=ps.LOCAL_MAX)[1], ps.LOCAL_MAX)
        self.assertEqual(again.local('l000a'), ('n' * 9, '\U0001F600' * 256))
        self.assertGreater(again.rows('net')[1], 0)

    def test_only_call_like_names_learned_from_the_net(self):
        store = ps.PersStore(clock=self.clock)
        for name in ('fantasy', 'md2abcdef', 'md-2', 'ab cd', 'm\u00e4x', 'a.b'):
            store.learn(name, 'md2bbb', pers='flood')
        self.assertEqual(len(store), 0)
        for name in ('MD2ABC', 'frnod', '12'):          # CB calls without a digit and plain numbers are calls
            store.learn(name, 'md2bbb', pers='ok')
        self.assertEqual([store.net(n, 'md2bbb') for n in ('md2abc', 'frnod', '12')], [('', 'ok')] * 3)

    def test_zero_width_and_bidi_controls_removed(self):
        text = 'a\u200bb\u202ec\u2066d\u200fe'
        self.assertEqual(ps.clean(text, 50), 'abcde')
        eng = self.engine()
        u = User(eng, 'MD2ABC')
        u.say('/pers ' + text)
        self.assertEqual(eng.find_login('md2abc').pers, 'abcde')


class TestFile(Base):
    def test_written_in_a_thread_at_most_every_save_s(self):
        store = ps.PersStore(self.path, clock=self.clock)
        store.set_local('md2abc', pers='one')
        threads = []
        real = threading.Thread

        def spy(*a, **k):
            t = real(*a, **k)
            threads.append(t)
            return t
        with mock.patch.object(ps.threading, 'Thread', spy):
            self.clock.t += ps.SAVE_S
            store.tick()
            threads[0].join(5)
            self.assertEqual(threads[0].name, 'converse-pers')
            store.set_local('md2abc', pers='two')
            store.tick()                                                    # too soon: nothing
            self.assertEqual(len(threads), 1)
            self.clock.t += ps.SAVE_S
            store.tick()
            threads[-1].join(5)
            store.tick()                                                    # nothing changed: nothing
        self.assertEqual(len(threads), 2)
        self.assertEqual(self.file()['local']['md2abc']['pers'], 'two')

    def test_damaged_or_too_big_file_starts_empty(self):
        for content in (b'{no json', json.dumps({'v': 99}).encode(), b' ' * (ps.FILE_MAX + 1)):
            with open(self.path, 'wb') as fh:
                fh.write(content)
            with self.assertLogs('PoPT', 'WARNING'):
                store = ps.PersStore(self.path, clock=self.clock)
            self.assertEqual(len(store), 0)

    def test_file_values_cleaned_when_read(self):
        data = {'v': ps.VERSION, 'local': {'MD2ABC': {'nick': 'A\x1bB', 'pers': 'p\r\nq', 't': 'x'}, 'bad': 3},
                'net': {'noat': {'pers': 'x'}, 'md5xyz@md2bbb': {'pers': 'far', 't': 5}}}
        with open(self.path, 'w', encoding='utf-8') as fh:
            json.dump(data, fh)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            store = ps.PersStore(self.path, clock=self.clock)
        self.assertEqual(store.local('md2abc'), ('AB', 'pq'))
        self.assertEqual(store.net_pers('md5xyz'), 'far')
        self.assertEqual(len(store), 2)

    def test_without_path_memory_only(self):
        eng = ConverseEngine(hostname='md1nod', clock=self.clock)
        u = User(eng, 'MD2ABC')
        u.say('/pers kept in memory')
        self.clock.t += ps.SAVE_S
        eng.tick()
        eng.shutdown()
        self.assertEqual(os.listdir(self.dir.name), [])



class TestSysopFacade(Base):
    """ KOORDINATION>CORE-152: converse.user_store / user_store_set / user_store_del (admin, local only) """
    def setUp(self):
        super().setUp()
        import cli  # noqa: F401  (import order)
        import converse.converse_ui_port  # noqa: F401  (registers the facade)
        from cli.LocalConverse import LocalConverse
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        self.COMMANDS, self.QUERIES = COMMANDS, QUERIES
        self.lc = LocalConverse(None, hostname='md1aaa', clock=self.clock)
        self.lc.engine.set_pers_path(self.path)
        from core.ui_port.clients import ClientRegistry
        self.core = SimpleNamespace(get_loConverse=lambda: self.lc, ui_clients=ClientRegistry())
        self.client = self.core.ui_clients.register('local', 'admin').id      # R78 F1: with_client
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)
        self.far = ConverseEngine(hostname='md2bbb', clock=self.clock)
        self.net = Net()
        self.net.link(self.lc.engine, self.far)

    def cmd(self, what, /, **args):
        if what.startswith('converse.user_store_'):
            return self.COMMANDS[what].fnc(self.core, self.client, **args)
        return self.COMMANDS[what].fnc(self.core, **args)

    def rows(self, **args):
        full = dict({'kind': 'local', 'offset': 0, 'limit': 100, 'match': ''}, **args)
        return self.QUERIES['converse.user_store'].fnc(self.core, **full)

    def test_registered_admin_local_only(self):
        from core.ui_port.commands import CommandRefused, check
        for name in ('converse.user_store', 'converse.user_store_set', 'converse.user_store_del'):
            entry = self.QUERIES.get(name) or self.COMMANDS.get(name)
            self.assertEqual((entry.role, entry.local_only), ('admin', False), name)     # SECURITY>CORE-116
        check('net', 'admin', 'converse.user_store_del', {'name': 'md2abc'})       # the remote admin may (N172)
        with self.assertRaises(CommandRefused):
            check('net', 'operator', 'converse.user_store_del', {'name': 'md2abc'})
        with self.assertRaises(CommandRefused):
            check('local', 'operator', 'converse.user_store_del', {'name': 'md2abc'})

    def test_list_change_and_delete_a_logged_in_user(self):
        u = User(self.lc.engine, 'MD2ABC')
        u.say('/pers old text')
        u.out()
        self.assertEqual([(r['name'], r['pers']) for r in self.rows()['rows']], [('md2abc', 'old text')])
        res = self.cmd('converse.user_store_set', name='MD2ABC', host='', nick='Ali', pers='new\x1b text')
        self.assertEqual(res, {'ok': True, 'text': 'stored'})
        self.net.pump()
        user = self.lc.engine.find_login('md2abc')
        self.assertEqual((user.nick, user.pers), ('Ali', 'new text'))         # at once, cleaned
        self.assertIn('Nickname set up: Ali', u.out())
        ru = [r for r in self.far._remote.values() if r.name == 'md2abc']
        self.assertEqual((ru[0].nick, ru[0].pers), ('Ali', 'new text'))         # the net heard it as from him
        self.assertEqual(self.cmd('converse.user_store_del', name='md2abc', host='', all_net=False)['ok'], True)
        self.assertEqual((user.nick, user.pers), ('', ''))
        self.assertEqual(self.rows()['total'], 0)
        audits = self.sec.audit.call_args_list
        self.assertEqual([c.args[1] for c in audits], ['user_store_set', 'user_store_del'])
        self.assertEqual({k: audits[0].kwargs[k] for k in ('target', 'book', 'nick', 'pers', 'result')},
                         {'target': 'md2abc', 'book': 'local', 'nick': 'Ali', 'pers': 'new text', 'result': 'ok'})
        self.cmd('converse.user_store_set', name='md2abc', host='', nick=None, pers='y' * 200)
        self.assertEqual(self.sec.audit.call_args.kwargs['pers'], 'y' * 80)    # cut (SECURITY>CORE-116)

    def test_net_entry_changes_only_the_store(self):
        far = User(self.far, 'MD5XYZ')
        far.say('/pers far text')
        self.net.pump()
        self.net.wire.clear()
        rows = self.rows(kind='net')['rows']
        self.assertEqual([(r['name'], r['host'], r['pers']) for r in rows], [('md5xyz', 'md2bbb', 'far text')])
        self.assertTrue(self.cmd('converse.user_store_set', name='md5xyz', host='md2bbb', nick=None,
                                 pers='changed')['ok'])
        self.assertEqual(self.rows(kind='net')['rows'][0]['pers'], 'changed')
        self.assertTrue(self.cmd('converse.user_store_del', name='md5xyz', host='md2bbb', all_net=False)['ok'])
        self.net.pump()
        self.assertEqual(self.net.wire, [])                                     # nothing into the net
        self.assertEqual(self.rows(kind='net')['total'], 0)

    def test_delete_all_from_the_net_keeps_the_local_ones(self):
        User(self.lc.engine, 'MD2ABC').say('/pers mine')
        for call in ('MD5XYZ', 'MD6XYZ'):
            far = User(self.far, call)
            far.say('/pers far text')
            self.net.pump()
            self.far.logout(far)
        rows = self.rows(kind='net')['rows']
        self.assertEqual(({r['source'] for r in rows}, len(rows)), ({'net'}, 2))
        self.assertEqual(self.rows()['rows'][0]['source'], 'local')
        from core.ui_port.jobs import JobFailed
        with self.assertRaises(JobFailed):
            self.cmd('converse.user_store_del', name='md5xyz', host='', all_net=True)
        self.assertEqual(self.cmd('converse.user_store_del', name='', host='', all_net=True),
                         {'ok': True, 'text': '2 deleted'})
        self.assertEqual((self.rows(kind='net')['total'], self.rows()['total']), (0, 1))
        self.assertEqual(self.sec.audit.call_args.kwargs['count'], 2)

    def test_refusals_and_limits(self):
        from core.ui_port.jobs import JobFailed
        User(self.lc.engine, 'MD3DEF').say('/nick Ali')
        # R78 F6: a refusal of the store is JobFailed with its text (before: ok False in the result)
        with self.assertRaisesRegex(JobFailed, '^nickname Ali is in use$'):
            self.cmd('converse.user_store_set', name='md2abc', host='', nick='Ali', pers=None)
        with self.assertRaisesRegex(JobFailed, '^no such entry$'):
            self.cmd('converse.user_store_del', name='md9zzz', host='', all_net=False)
        with self.assertRaises(JobFailed):
            self.cmd('converse.user_store_set', name='md2abc', host='', nick=None, pers='x' * 257)
        for bad in ('md2\rabc', 'md2 abc', 'md2abc@x', 'a' * 16, ''):
            with self.assertRaises(JobFailed, msg=bad):
                self.cmd('converse.user_store_set', name=bad, host='', nick=None, pers='x')
        with self.assertRaises(JobFailed):
            self.cmd('converse.user_store_del', name='md2abc', host='bad host', all_net=False)
        with self.assertRaises(ValueError):
            self.rows(match='a b')
        with self.assertRaises(ValueError):
            self.rows(kind='all')
        with self.assertRaises(ValueError):
            self.rows(limit=201)
        for i in range(5):
            self.clock.t += 1
            self.cmd('converse.user_store_set', name=f'md2a{i}', host='', nick=None, pers=f'p{i}')
        page = self.rows(offset=1, limit=2)
        self.assertEqual(([r['name'] for r in page['rows']], page['total']), (['md2a3', 'md2a2'], 6))


if __name__ == '__main__':
    unittest.main()
