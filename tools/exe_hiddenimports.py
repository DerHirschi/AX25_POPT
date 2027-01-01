#!/usr/bin/env python3
"""
Build template for a PoPT executable (PyInstaller / auto-py-to-exe): hidden imports and data files.

PyInstaller follows 'import' statements, also inside functions. It does not see modules that PoPT loads by
name at run time (importlib.import_module with a string from a table, pkgutil over a package, statistics
factory paths 'module:function'). Without them in 'hiddenimports' the executable starts, but e.g. the node
CLI, the port settings or the statistics fail later. This script finds those names in the code:

  * every string constant of the program code that names a module of PoPT ('cli.cli_frontends.cliNODE'),
    a module plus attribute ('core.statistics.port_provider:make', 'cfg.foo.normalize_x'),
  * every string constant 'pkg.' that ends with a dot and names a package ('cfg.schema.' + area): then all
    modules of that package.

A name too many costs nothing (PyInstaller packs a module of PoPT anyway); a missing one breaks the exe.
tests/test_exe_hiddenimports.py checks that every dynamic import of the code is covered and that the shipped
template (doc/exe/popt_auto_py_to_exe.json) is up to date.

Usage (in the PoPT folder; no PyInstaller needed to run this script):
    python tools/exe_hiddenimports.py                 hidden imports, one per line
    python tools/exe_hiddenimports.py --datas         data files (source, target folder)
    python tools/exe_hiddenimports.py --pyinstaller   arguments for the pyinstaller command line
    python tools/exe_hiddenimports.py --write         write doc/exe/popt_auto_py_to_exe.json (template)
    python tools/exe_hiddenimports.py --write-local   same with absolute paths of this folder, for
                                                      auto-py-to-exe 'Import Config From JSON File'
    python tools/exe_hiddenimports.py --check         exit code 1 if the template is out of date
Standard library only, Python >= 3.8.
"""
import argparse
import ast
import json
import os
import re
import sys


def _root() -> str:
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


ROOT = _root()
TEMPLATE = os.path.join('doc', 'exe', 'popt_auto_py_to_exe.json')
ENTRY = 'PoPT.py'
NAME = 'PoPT'
ICON = 'favicon.ico'

# folders that are not part of the program
SKIP_DIRS = {'tests', 'tools', 'doc', 'doc-other', 'data', 'venv', '.venv', 'build', 'dist', '__pycache__'}

# read at run time: relative to the working folder (data/, gui/, icons) or to the module file (web/static,
# cfg/sysprofile). With contents_directory '.' (one folder, files next to PoPT.exe) both resolve to the same
# place. (source, target folder) relative to the PoPT folder; missing sources are left out.
DATAS = (
    ('data/help', 'data/help'),
    ('data/image', 'data/image'),
    ('data/sound', 'data/sound'),
    ('web/static', 'web/static'),
    ('cfg/sysprofile', 'cfg/sysprofile'),
    ('gui/popt_logo_128.png', 'gui'),
    ('popt.png', '.'),
    ('favicon.ico', '.'),
    ('LICENSE.txt', '.'),
    ('doc/anleitungen/meshtastic_install.txt', 'doc'),
)

# third-party modules PyInstaller's own hooks may miss (keep the list short and explained)
# paho-mqtt 2.1 (PRIO 107, user release via KOORDINATION): optional at run time, imported only inside the MQTT
# client - bundled into PoPT.exe, so its modules are named here (the build machine needs paho-mqtt 2.1 installed)
PAHO_MODULES = ('paho', 'paho.mqtt', 'paho.mqtt.client', 'paho.mqtt.enums', 'paho.mqtt.matcher',
                'paho.mqtt.packettypes', 'paho.mqtt.properties', 'paho.mqtt.publish', 'paho.mqtt.reasoncodes',
                'paho.mqtt.subscribe', 'paho.mqtt.subscribeoptions')
# PRIO 184 rest e (DEV-Core CORE>GUI-62): the plot export draws with Agg, imported only inside core/plot_export
MPL_AGG_MODULES = ('matplotlib.backends.backend_agg',)
EXTRA_HIDDEN = PAHO_MODULES + MPL_AGG_MODULES

_MOD_RE = re.compile(r'^[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*\Z')


# ------------------------------------------------------------------ modules of PoPT
def program_files(root=ROOT):
    """ relative paths of the .py files of the program (no tests, tools, doc) """
    out = []
    for base, dirs, files in os.walk(root):
        rel_base = os.path.relpath(base, root)
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith('.'))
        for name in sorted(files):
            if name.endswith('.py'):
                out.append(os.path.normpath(os.path.join(rel_base, name)))
    return out


def module_name(rel_path: str) -> str:
    parts = rel_path[:-3].split(os.sep)
    if parts[-1] == '__init__':
        parts = parts[:-1]
    return '.'.join(p for p in parts if p not in ('', '.'))


def program_modules(root=ROOT) -> set:
    """ dotted names of all modules and packages of PoPT (only folders with __init__.py count as packages) """
    mods = set()
    for rel in program_files(root):
        name = module_name(rel)
        if not name:
            continue
        parts = name.split('.')
        # every parent must be a package, or Python can't import it by this name
        if all(os.path.exists(os.path.join(root, *parts[:i], '__init__.py')) for i in range(1, len(parts))):
            mods.add(name)
    return mods


# ------------------------------------------------------------------ names in the code
def string_constants(path: str):
    with open(path, encoding='utf-8') as f:
        tree = ast.parse(f.read(), filename=path)
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            yield node.value


def _candidates(text: str):
    """ module names a string may stand for: 'a.b', 'a.b:fnc' -> a.b, 'a.b.attr' -> a.b """
    text = text.strip()
    if ':' in text:
        text = text.split(':', 1)[0]
    if not _MOD_RE.match(text) or '.' not in text:
        return ()
    return text, text.rpartition('.')[0]


_CACHE = {}


def hidden_imports(root=ROOT) -> list:
    """ sorted module names PoPT may import by name at run time (scanned once per folder and process) """
    if root not in _CACHE:
        _CACHE[root] = _scan(root)
    return list(_CACHE[root])


def _scan(root) -> list:
    mods = program_modules(root)
    found = set()
    for rel in program_files(root):
        for text in string_constants(os.path.join(root, rel)):
            if text.endswith('.') and text[:-1] in mods:            # 'cfg.schema.' + area: the whole package
                prefix = text
                found.update(m for m in mods if m.startswith(prefix))
                continue
            for cand in _candidates(text):
                if cand in mods:
                    found.add(cand)
                    break
    found.discard(module_name(ENTRY))             # the entry script itself
    found.update(EXTRA_HIDDEN)
    return sorted(found)


def datas(root=ROOT) -> list:
    return [(src, dst) for src, dst in DATAS if os.path.exists(os.path.join(root, src))]


# ------------------------------------------------------------------ outputs
def auto_py_to_exe_config(root=ROOT, absolute=False, sep=';') -> dict:
    """ configuration for auto-py-to-exe ('Import Config From JSON File'). Paths relative to the PoPT folder,
    or absolute for this folder. sep: separator of source and target in 'datas' (';' Windows, ':' others) """
    def path(rel):
        return os.path.join(root, rel) if absolute else rel.replace('\\', '/')
    opts = [
        {'optionDest': 'filenames', 'value': path(ENTRY)},
        {'optionDest': 'onefile', 'value': False},              # one folder: data/ next to the exe, LGPL (Qt-free)
        {'optionDest': 'console', 'value': True},               # console: log lines and Ctrl+C/close -> clean stop
        {'optionDest': 'icon_file', 'value': path(ICON)},
        {'optionDest': 'name', 'value': NAME},
        {'optionDest': 'contents_directory', 'value': '.'},    # PyInstaller >= 6: files next to PoPT.exe
        {'optionDest': 'clean_build', 'value': True},
        {'optionDest': 'noconfirm', 'value': True},
    ]
    for src, dst in datas(root):
        opts.append({'optionDest': 'datas', 'value': f'{path(src)}{sep}{dst}'})
    for mod in hidden_imports(root):
        opts.append({'optionDest': 'hiddenimports', 'value': mod})
    return {'version': 'auto-py-to-exe-configuration_v1',
            'pyinstallerOptions': opts,
            'nonPyinstallerOptions': {'increaseRecursionLimit': True, 'manualArguments': ''}}


def pyinstaller_args(root=ROOT) -> list:
    args = [ENTRY, '--name', NAME, '--onedir', '--console', '--icon', ICON, '--contents-directory', '.',
            '--clean', '--noconfirm']
    for src, dst in datas(root):
        args += ['--add-data', f'{src}{os.pathsep}{dst}']
    for mod in hidden_imports(root):
        args += ['--hidden-import', mod]
    return args


def _dump(cfg: dict) -> str:
    return json.dumps(cfg, indent=2, ensure_ascii=True) + '\n'


def template_text(root=ROOT) -> str:
    """ the shipped template: relative paths, Windows separator (the exe is mainly built on Windows) """
    return _dump(auto_py_to_exe_config(root, absolute=False, sep=';'))


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description='hidden imports and data files for a PoPT executable')
    group = ap.add_mutually_exclusive_group()
    group.add_argument('--datas', action='store_true')
    group.add_argument('--pyinstaller', action='store_true')
    group.add_argument('--write', action='store_true')
    group.add_argument('--write-local', action='store_true')
    group.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    target = os.path.join(ROOT, TEMPLATE)
    if args.datas:
        for src, dst in datas():
            print(f'{src} -> {dst}')
    elif args.pyinstaller:
        print(' '.join(a if ' ' not in a else f'"{a}"' for a in pyinstaller_args()))
    elif args.write:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, 'w', encoding='utf-8', newline='\n') as f:
            f.write(template_text())
        print(f'written: {TEMPLATE}')
    elif args.write_local:
        local = os.path.join(ROOT, 'doc', 'exe', 'popt_auto_py_to_exe.local.json')
        os.makedirs(os.path.dirname(local), exist_ok=True)
        with open(local, 'w', encoding='utf-8', newline='\n') as f:
            f.write(_dump(auto_py_to_exe_config(ROOT, absolute=True, sep=os.pathsep)))
        print(f'written: {os.path.relpath(local, ROOT)} (absolute paths of this folder, not for git)')
    elif args.check:
        try:
            with open(target, encoding='utf-8') as f:
                current = f.read()
        except OSError:
            current = ''
        if current != template_text():
            print(f'{TEMPLATE} is out of date: python tools/exe_hiddenimports.py --write')
            return 1
        print(f'{TEMPLATE} is up to date')
    else:
        for mod in hidden_imports():
            print(mod)
    return 0


if __name__ == '__main__':
    sys.exit(main())
