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
        self.assertIn('Hello, Ali in MD-Stadt, 2 m', text)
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
        self.assertIn('Hello, far away text', here.out())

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
        self.assertIn('Hello, my own', again.out())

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


if __name__ == '__main__':
    unittest.main()
