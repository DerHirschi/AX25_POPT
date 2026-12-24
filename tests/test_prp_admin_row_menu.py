"""
PRIO 67 stage 2 (DEV-GUI list PRIO67_STUFE2_LISTEN, DEV-PRP row): right-click entries of the PRP admin tables
(station list, editor list and review, programs, files, monitor). Only open / show / copy (N5): nothing sends,
starts, stops, downloads or deletes. Runs with xvfb-run.
"""
import tkinter as tk

from gui.gui_classes import guiCL_row_menu as rm
from gui.prp.admin import row_menu as prm
from gui.prp.admin import tab_editor, tab_extproc, tab_files, tab_monitor
from tests.test_prp_admin_gui_flow import setup  # noqa: F401  (Fixture)

FORBIDDEN = ('send', 'senden', 'start', 'stop', 'delete', 'löschen', 'download', 'herunter', 'kill', 'restart')


def _tab(s, cls):
    return next(t for t, _k in s.win._tabs if isinstance(t, cls))


def _labels(menu):
    end = menu.index(tk.END)
    return ['-' if menu.type(i) == 'separator' else menu.entrycget(i, 'label')
            for i in range(0 if end is None else end + 1)]


def _keys(row_menu, iid, column=''):
    return [line[1] for line in row_menu.lines(iid, column) if line[0] != 'sep']


def _assert_harmless(row_menu, iid):
    for label in _keys(row_menu, iid):
        assert not any(w in label.lower() for w in FORBIDDEN), label


def test_every_admin_table_has_its_menu(setup):
    s = setup
    trees = [s.win._st_tree, _tab(s, tab_editor.EditorTab)._tree, _tab(s, tab_extproc.ExtProcTab)._tree,
             _tab(s, tab_files.FilesTab)._tree, _tab(s, tab_monitor.MonitorTab)._tree]
    for tree in trees:
        menu = rm.menu_of(tree, create=False)
        assert isinstance(menu, rm.RowMenu) and menu.bound, tree


def test_station_list_open_and_copy_name(setup):
    s = setup
    tree = s.win._st_tree
    tree.insert('', 'end', iid='x1', text='MD5ABC-2')
    menu = rm.menu_of(tree, create=False)
    keys = _keys(menu, 'x1')
    assert keys[:2] == [prm.tr('prpa_rm_open_station'), prm.tr('prpa_rm_copy_name')]
    assert keys[-2:] == [prm.tr('rm_copy_cell'), prm.tr('rm_copy_rows')]
    _assert_harmless(menu, 'x1')
    lines = menu.lines('x1')
    lines[1][3][0](lines[1][3][1])                      # copy name
    assert tree.clipboard_get() == 'MD5ABC-2'
    picked = []
    tree.bind('<<TreeviewSelect>>', lambda e: picked.append(tree.selection()), add='+')
    lines[0][3][0](lines[0][3][1])                      # open = like a left click
    s.root.update()         # Tk events only: a core round (R56: new snapshot) would drop the made-up row x1
    assert tree.selection() == ('x1',) and picked


def test_right_click_does_not_change_selection(setup):
    s = setup
    tree = _tab(s, tab_editor.EditorTab)._tree
    for iid in ('a', 'b'):
        tree.insert('', 'end', iid=iid, text=iid)
    tree.selection_set('a')
    menu = rm.menu_of(tree, create=False)
    menu.build('b')
    assert tree.selection() == ('a',)
    _assert_harmless(menu, 'b')
    assert _keys(menu, 'b')[0] == prm.tr('prpa_rm_open_editor')


def test_files_show_file_and_open_folder_greyed_by_kind(setup):
    s = setup
    tab = _tab(s, tab_files.FilesTab)
    tab._listing = {'entries': [('notes.txt', False, 10, 0), ('logs', True, 0, 0)]}
    tab._tree.insert('', 'end', iid='e:0', text='notes.txt', values=('10 B', ''))
    tab._tree.insert('', 'end', iid='e:1', text='logs/', values=('', ''))
    menu = rm.menu_of(tab._tree, create=False)
    _assert_harmless(menu, 'e:0')
    file_lines = {line[1]: line[2] for line in menu.lines('e:0') if line[0] == 'action'}
    dir_lines = {line[1]: line[2] for line in menu.lines('e:1') if line[0] == 'action'}
    show, folder = prm.tr('prpa_rm_show_file'), prm.tr('prpa_rm_open_folder')
    assert file_lines[show] and not file_lines[folder]
    assert dir_lines[folder] and not dir_lines[show]
    opened = []
    tab.open_folder = opened.append
    tab._open_folder_row('e:1')
    tab._open_folder_row('e:0')                         # a file row never starts anything
    assert opened == ['logs']


def test_monitor_copies_shown_columns(setup):
    s = setup
    tree = _tab(s, tab_monitor.MonitorTab)._tree
    cols = list(tree.cget('columns'))
    values = {c: '' for c in cols}
    values.update({'from': 'MD1ABC', 'to': 'MD2XYZ', 'data': 'hallo'})
    tree.insert('', 'end', iid='m1', values=[values[c] for c in cols])
    menu = rm.menu_of(tree, create=False)
    copies = {line[1]: line[3] for line in menu.lines('m1') if line[0] == 'copy'}
    assert copies[prm.tr('prpa_rm_copy_data')] == 'hallo'
    assert copies[prm.tr('prpa_rm_copy_from')] == 'MD1ABC'
    assert copies[prm.tr('prpa_rm_copy_to')] == 'MD2XYZ'


def test_copy_name_greyed_without_text(setup):
    s = setup
    tree = _tab(s, tab_extproc.ExtProcTab)._tree
    tree.insert('', 'end', iid='p0', text='')
    menu = rm.menu_of(tree, create=False)
    enabled = {line[1]: line[2] for line in menu.lines('p0') if line[0] == 'action'}
    assert enabled[prm.tr('prpa_rm_copy_name')] is False


def test_strings_in_all_languages():
    from cfg.string_tab_prp import STR_TABLE_PRP
    keys = ('prpa_rm_open_station', 'prpa_rm_copy_name', 'prpa_rm_open_editor', 'prpa_rm_copy_field',
            'prpa_rm_show_program', 'prpa_rm_show_file', 'prpa_rm_open_folder', 'prpa_rm_copy_data',
            'prpa_rm_copy_from', 'prpa_rm_copy_to')
    width = len(STR_TABLE_PRP['prpa_stations_empty'])
    for k in keys:
        assert len(STR_TABLE_PRP[k]) == width and all(STR_TABLE_PRP[k]), k


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'setup': setup})
