import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import ast
import os
import re
import unittest

import cfg

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(cfg.__file__)))   # repository root
# names that hold host/IP addresses; INFO lines must not show them (log guide rule 7)
ADDR_NAME = re.compile(r'(_port_param|address|_addr|axip_add|_ip$|^ip$|host)', re.I)
SAFE_CALLS = {'fmt_addr', 'mask_host', '_fmt_add', 'len', 'bool'}
# security events may name the address (rule 7); IP routing entries are not user addresses
SKIP_DIRS = ('tests', 'core/security', 'gui', 'prp/prp_TestAPP', 'setup_wizard')
SKIP_FILES = ('cli/cli_commands/cli_cmd_ip.py', 'core/routing/ip/ip_kernel.py')


def _names_in(node):
    """ Address-like names used in the f-string, not inside a masking call """
    found = []

    def walk(n, masked=False):
        if isinstance(n, ast.Call):
            fname = getattr(n.func, 'id', getattr(n.func, 'attr', ''))
            masked = masked or fname in SAFE_CALLS
        if isinstance(n, ast.Subscript):
            idx = n.slice.value if hasattr(n.slice, 'value') and not isinstance(n.slice, ast.Constant) else n.slice
            if isinstance(idx, ast.Constant) and idx.value == 1:
                return          # (host, port)[1]: only the port number
        if not masked:
            if isinstance(n, ast.Name) and ADDR_NAME.search(n.id):
                found.append(n.id)
            elif isinstance(n, ast.Attribute) and ADDR_NAME.search(n.attr):
                found.append(n.attr)
        for child in ast.iter_child_nodes(n):
            walk(child, masked)
    walk(node)
    return found


def scan():
    hits = []
    for base, dirs, files in os.walk(ROOT):
        rel_base = os.path.relpath(base, ROOT).replace(os.sep, '/')
        dirs[:] = [d for d in dirs if not d.startswith('.') and d not in ('data', '__pycache__')]
        if rel_base.startswith(SKIP_DIRS):
            continue
        for fname in files:
            if not fname.endswith('.py'):
                continue
            rel = f'{rel_base}/{fname}'.lstrip('./')
            if rel in SKIP_FILES:
                continue
            with open(os.path.join(base, fname), encoding='utf-8', errors='replace') as f:
                try:
                    tree = ast.parse(f.read())
                except SyntaxError:
                    continue
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == 'info' and getattr(node.func.value, 'id', '') == 'logger'):
                    continue
                for arg in node.args[:1]:
                    names = _names_in(arg)
                    if names:
                        hits.append(f'{rel}:{node.lineno} {sorted(set(names))}')
    return hits


class TestNoAddressOnInfo(unittest.TestCase):
    def test_no_host_or_ip_on_info(self):
        hits = scan()
        self.assertEqual(hits, [], 'INFO lines with addresses (use fmt_addr/mask_host or DEBUG):\n' + '\n'.join(hits))


if __name__ == '__main__':
    for hit in scan():
        print(hit)
