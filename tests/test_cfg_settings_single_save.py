import cli  # noqa: F401  (test convention: import cli first)
""" The settings window writes popt_cfg.popt once per save (KOORDINATION>CONFIG-35).

gui/settings/guiSettingsMain.py calls save_config() of every tab, then saves the port and the main
config itself. A tab that writes the files on its own wrote popt_cfg.popt twice per save. Checked on
the source (AST), so no Tk is needed. """
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAIN = os.path.join(ROOT, 'gui', 'settings', 'guiSettingsMain.py')
FILE_SAVES = ('save_MAIN_CFG_to_file', 'save_PORT_CFG_to_file')


def _read(path):
    with open(path, encoding='utf-8') as f:
        return f.read()


def _tab_classes():
    """ (module path, class name) of every class guiSettingsMain imports from gui.settings """
    found = []
    for node in ast.walk(ast.parse(_read(MAIN))):
        if isinstance(node, ast.ImportFrom) and (node.module or '').startswith('gui.settings'):
            path = os.path.join(ROOT, *node.module.split('.'))
            path = path + '.py' if os.path.isfile(path + '.py') else os.path.join(path, '__init__.py')
            found.extend((path, alias.name) for alias in node.names)
    return found


def _save_config_src(path, cls_name):
    src = _read(path)
    for node in ast.walk(ast.parse(src)):
        if isinstance(node, ast.ClassDef) and node.name == cls_name:
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == 'save_config':
                    return ast.get_source_segment(src, item)
    return None


class SingleSaveTest(unittest.TestCase):
    def test_tabs_are_found(self):
        names = {name for _path, name in _tab_classes()}
        self.assertIn('BeaconSettings', names)
        self.assertGreater(len(names), 10)

    def test_no_tab_writes_the_config_files(self):
        for path, cls_name in _tab_classes():
            src = _save_config_src(path, cls_name)
            if src is None:
                continue
            for call in FILE_SAVES:
                with self.subTest(tab=cls_name, call=call):
                    self.assertNotIn(call, src)

    def test_window_saves_once(self):
        """ Fern-GUI S2 Auftrag 4: one config transaction for all tabs (cfg_tx); cfg.set saves in the core, port
        files included (request_save) - the window itself saves nothing """
        src = _read(MAIN)
        self.assertEqual(src.count('with cfg_tx(self) as tx:'), 2)      # the save of all tabs + the page kept
        self.assertEqual(src.count('POPT_CFG.request_save()'), 0)
        self.assertEqual(src.count('POPT_CFG.save_MAIN_CFG_to_file()'), 0)
        self.assertEqual(src.count('POPT_CFG.save_PORT_CFG_to_file()'), 0)


if __name__ == '__main__':
    unittest.main()
