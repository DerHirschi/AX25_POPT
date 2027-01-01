import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-87, plan C 3): the text files of an own station over the facade
(core/station_text_ui_port.py) - stat.texts and stat.texts_save, admin, local only - and the station settings
page that reads them at the start and sends what changed after the config of the save.

Counter-checks: path traversal (names with '..', '/', a foreign call, an unknown kind, a link), a foreign call
(no own station, no safe folder name), too long texts, role too low, a network client. Writes only into a
temporary data folder. Calls are inventions."""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import core.station_text_ui_port as ST
from core.ui_port import COMMANDS, CommandRefused, LocalClient, NetSession, QUERIES, QueryRefused
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

CALL = 'MD1ABC'


class _Data(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.folder = os.path.join(self.tmp, 'u', CALL)
        os.makedirs(self.folder)
        for p in (mock.patch('cfg.constant.CFG_data_path', self.tmp + '/'),
                  mock.patch('cfg.constant.CFG_usertxt_path', 'u/'),
                  mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFG_keys', return_value=[CALL, 'MD2ABC'])):
            p.start()
            self.addCleanup(p.stop)

    def put(self, name, text, folder=None):
        with open(os.path.join(folder or self.folder, name), 'w', encoding='utf-8') as f:
            f.write(text)


class TestStationTextUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.station_text_ui_port'
    AREA = 'stat'
    SAMPLE_ARGS = {'call': CALL, 'writes': {}, 'deletes': []}

    def make_core(self):
        return fake_core()


class NamesTest(unittest.TestCase):
    def test_allowed_names(self):
        for name in (f'{CALL}.ctx', f'{CALL}.utx', f'{CALL}.urlaub.btx', f'{CALL}.p_2.litx'):
            with self.subTest(name):
                self.assertTrue(ST.valid_name(CALL, name))

    def test_refused_names(self):
        for name in (f'../{CALL}.ctx', f'{CALL}.ctx/../x', f'{CALL}/../../popt_cfg.popt', 'MD2ABC.ctx',
                     f'{CALL}.ctx.bak', f'{CALL}.exe', f'{CALL}..ctx', f'{CALL}.Urlaub.ctx', f'{CALL}.a/b.ctx',
                     f'{CALL}.x.utx', f'{CALL}', '', None, 7):
            with self.subTest(name=name):
                self.assertFalse(ST.valid_name(CALL, name))


class ReadTest(_Data):
    def test_reads_the_station_files_only(self):
        self.put(f'{CALL}.ctx', 'Hallo')
        self.put(f'{CALL}.urlaub.ctx', 'Weg')
        self.put('stat' + CALL + '.popt', 'config')                 # the station config: never a text
        self.put('notes.txt', 'x')
        os.makedirs(os.path.join(self.folder, f'{CALL}.btx'))      # a folder with a text name
        outside = os.path.join(self.tmp, 'geheim.txt')
        self.put('geheim.txt', 'secret', folder=self.tmp)
        if hasattr(os, 'symlink'):
            try:
                os.symlink(outside, os.path.join(self.folder, f'{CALL}.itx'))
            except OSError:
                pass
        answer = ST.read_texts(CALL)
        self.assertEqual(answer, {'texts': {f'{CALL}.ctx': 'Hallo', f'{CALL}.urlaub.ctx': 'Weg'}, 'skipped': []})

    def test_new_station_and_budget(self):
        shutil.rmtree(self.folder)
        self.assertEqual(ST.read_texts(CALL), {'texts': {}, 'skipped': []})
        self.assertFalse(os.path.exists(self.folder))               # a query creates nothing
        os.makedirs(self.folder)
        self.put(f'{CALL}.ctx', 'x' * (ST.MAX_TEXT_CHARS + 1))
        self.put(f'{CALL}.btx', 'kurz')
        answer = ST.read_texts(CALL)
        self.assertEqual((answer['texts'], answer['skipped']), ({f'{CALL}.btx': 'kurz'}, [f'{CALL}.ctx']))

    def test_foreign_call_refused(self):
        self.put(f'{CALL}.ctx', 'Hallo')
        for call in ('MD9XYZ', '../u', 'md1abc/..', '', f'{CALL}/..'):
            with self.subTest(call=call):
                answer = ST.read_texts(call)
                self.assertEqual((answer['texts'], answer['skipped']), ({}, []))
                self.assertTrue(answer['error'])


class SaveTest(_Data):
    def test_writes_and_deletes(self):
        self.put(f'{CALL}.utx', 'alt')
        self.assertEqual(ST.save_texts(CALL, {f'{CALL}.ctx': 'Neu', f'{CALL}.urlaub.ctx': 'Weg'},
                                       [f'{CALL}.utx', f'{CALL}.alt.btx']), {})
        self.assertEqual(sorted(os.listdir(self.folder)), [f'{CALL}.ctx', f'{CALL}.urlaub.ctx'])
        self.assertEqual(ST.read_texts(CALL)['texts'][f'{CALL}.ctx'], 'Neu')

    def test_new_station_folder(self):
        self.assertEqual(ST.save_texts('MD2ABC', {'MD2ABC.ctx': 'Hallo'}, []), {})
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, 'u', 'MD2ABC', 'MD2ABC.ctx')))

    def test_refused_before_anything_is_touched(self):
        self.put(f'{CALL}.ctx', 'bleibt')
        bad = ({'../geheim.txt': 'x'}, {f'{CALL}.ctx': 'ok', 'MD2ABC.ctx': 'fremd'}, {f'{CALL}.ctx': 7},
               {f'{CALL}.ctx': 'x' * (ST.MAX_TEXT_CHARS + 1)})
        for writes in bad:
            with self.subTest(writes=list(writes)), self.assertRaises(ValueError):
                ST.save_texts(CALL, writes, [f'{CALL}.ctx'])
        with self.assertRaises(ValueError):
            ST.save_texts(CALL, {}, ['../../popt_cfg.popt'])
        with self.assertRaises(ValueError):
            ST.save_texts('MD9XYZ', {'MD9XYZ.ctx': 'x'}, [])         # no own station
        self.assertEqual(os.listdir(self.folder), [f'{CALL}.ctx'])  # counter-check: nothing deleted, nothing new
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'u', 'MD9XYZ')))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, 'geheim.txt')))

    def test_write_error_in_the_middle(self):
        """ SECURITY>CONFIG-39: one file fails - its old text stays whole, the others are written, no tmp rest """
        self.put(f'{CALL}.btx', 'alter Text')
        real_replace = os.replace

        def replace(src, dst):
            if dst.endswith('.btx'):
                raise OSError(28, 'No space left on device')
            return real_replace(src, dst)
        with mock.patch('os.replace', side_effect=replace), self.assertLogs('PoPT', level='ERROR') as logs:
            errors = ST.save_texts(CALL, {f'{CALL}.ctx': 'Neu', f'{CALL}.btx': 'neu', f'{CALL}.itx': 'Info'}, [])
        self.assertEqual(errors, {f'{CALL}.btx': 'write'})
        self.assertIn(f'{CALL}.btx not written', logs.output[0])
        texts = ST.read_texts(CALL)['texts']
        self.assertEqual(texts, {f'{CALL}.ctx': 'Neu', f'{CALL}.btx': 'alter Text', f'{CALL}.itx': 'Info'})
        self.assertEqual(sorted(os.listdir(self.folder)), [f'{CALL}.btx', f'{CALL}.ctx', f'{CALL}.itx'])  # no tmp
        self.assertEqual(ST.save_texts(CALL, {f'{CALL}.btx': 'neu'}, []), {})       # counter-check: then it works
        self.assertEqual(ST.read_texts(CALL)['texts'][f'{CALL}.btx'], 'neu')

    def test_a_link_is_replaced_never_its_target(self):
        if not hasattr(os, 'symlink'):
            self.skipTest('no symlinks')
        outside = os.path.join(self.tmp, 'geheim.txt')
        self.put('geheim.txt', 'secret', folder=self.tmp)
        try:
            os.symlink(outside, os.path.join(self.folder, f'{CALL}.ctx'))
        except OSError:
            self.skipTest('symlink not allowed')
        self.assertEqual(ST.save_texts(CALL, {f'{CALL}.ctx': 'Hallo'}, []), {})
        with open(outside, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'secret')
        self.assertFalse(os.path.islink(os.path.join(self.folder, f'{CALL}.ctx')))

    def test_folder_leading_out_refused(self):
        if not hasattr(os, 'symlink'):
            self.skipTest('no symlinks')
        elsewhere = os.path.join(self.tmp, 'elsewhere')
        os.makedirs(elsewhere)
        self.put('MD2ABC.ctx', 'fremd', folder=elsewhere)
        try:
            os.symlink(elsewhere, os.path.join(self.tmp, 'u', 'MD2ABC'))
        except OSError:
            self.skipTest('symlink not allowed')
        answer = ST.read_texts('MD2ABC')
        self.assertEqual(answer['texts'], {})
        self.assertIn('outside', answer['error'])
        with self.assertRaises(ValueError):
            ST.save_texts('MD2ABC', {'MD2ABC.btx': 'x'}, ['MD2ABC.ctx'])
        self.assertEqual(os.listdir(elsewhere), ['MD2ABC.ctx'])            # nothing deleted, nothing written

    def test_huge_file_not_read(self):
        """ SECURITY>CONFIG-38: the size is checked before the file is read """
        with open(os.path.join(self.folder, f'{CALL}.litx'), 'wb') as f:
            f.write(b'x' * (ST.MAX_TEXT_CHARS * 4 + 1))
        self.put(f'{CALL}.ctx', 'Hallo')
        with mock.patch('fnc.file_fnc.get_str_fm_file', wraps=__import__('fnc.file_fnc').file_fnc.get_str_fm_file) \
                as read:
            answer = ST.read_texts(CALL)
        self.assertEqual((answer['texts'], answer['skipped']), ({f'{CALL}.ctx': 'Hallo'}, [f'{CALL}.litx']))
        self.assertEqual([c.args[0].endswith('.ctx') for c in read.call_args_list], [True])

    def test_admin_local_only(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        self.assertEqual((QUERIES['stat.texts'].role, QUERIES['stat.texts'].local_only), ('admin', True))
        cmd = COMMANDS['stat.texts_save']
        self.assertEqual((cmd.role, cmd.local_only, cmd.result), ('admin', True, True))
        args = {'call': CALL, 'writes': {f'{CALL}.ctx': 'x'}, 'deletes': []}
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('stat.texts', call=CALL)
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('stat.texts', call=CALL)
        with self.assertRaises(CommandRefused):
            LocalClient(core, role='operator').call('stat.texts_save', **args)
        with self.assertRaises(CommandRefused):
            NetSession(core, 'operator').call('stat.texts_save', **args)
        self.assertEqual(os.listdir(self.folder), [])               # nothing written


class PageTest(unittest.TestCase):
    """ the station tab: reads with stat.texts, collects, sends with tx.call after the config """

    def tab(self, stored=True, answer=None):
        import gui.settings.guiStationSettings as gss
        tab = SimpleNamespace(_stat_call=CALL, _writes={}, _deletes=[])
        mirror = SimpleNamespace(get_stat_CFG_keys=lambda: [CALL] if stored else [])
        with mock.patch.object(gss, 'mirror_of', return_value=mirror), \
                mock.patch.object(gss.core_link, 'query', return_value=answer) as query:
            tab._texts = gss.StatSetTab._read_texts(tab)
        return gss, tab, query

    def test_reads_from_the_core(self):
        gss, tab, query = self.tab(answer={'texts': {f'{CALL}.ctx': 'Hallo'}, 'skipped': []})
        query.assert_called_once_with(tab, 'stat.texts', call=CALL)
        self.assertEqual(gss.StatSetTab._load_fm_file(tab, f'{CALL}.ctx'), 'Hallo')
        self.assertIsNone(gss.StatSetTab._load_fm_file(tab, f'{CALL}.btx'))

    def test_new_station_and_no_core(self):
        _gss, tab, query = self.tab(stored=False)
        query.assert_not_called()                                    # a new station has no files yet
        self.assertEqual(tab._texts, {})
        with self.assertLogs('PoPT', level='WARNING'):
            _gss, tab, _query = self.tab(answer=None)                 # counter-check: no core - nothing, logged
        self.assertEqual(tab._texts, {})

    def test_sends_after_the_config(self):
        gss, tab, _query = self.tab(answer={'texts': {f'{CALL}.utx': 'alt'}, 'skipped': []})
        gss.StatSetTab._save_to_file(tab, f'{CALL}.ctx', 'Neu')
        gss.StatSetTab._delete_file(tab, f'{CALL}.utx')
        gss.StatSetTab._save_to_file(tab, f'{CALL}.v.ctx', 'x')
        gss.StatSetTab._delete_file(tab, f'{CALL}.v.ctx')              # deleted after all: not written
        tx = mock.Mock()
        gss.StatSetTab._send_texts(tab, tx, CALL)
        # GCV-14 (KOORDINATION>GUI-323): a delete only for a file the core gave (.utx), never for one it does not have
        tx.call.assert_called_once_with('stat.texts_save', call=CALL, writes={f'{CALL}.ctx': 'Neu'},
                                        deletes=[f'{CALL}.utx'])
        self.assertEqual(tab._texts, {f'{CALL}.ctx': 'Neu'})
        tx.reset_mock()
        gss.StatSetTab._send_texts(tab, tx, CALL)                      # counter-check: nothing new, nothing sent
        tx.call.assert_not_called()


if __name__ == '__main__':
    unittest.main()
