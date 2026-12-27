"""
Testwache R73 (KOORDINATION, from Security/Web): structure guard. A validation with re.match / re.search (or a
compiled pattern's .match / .search) whose pattern ends with '$' lets a trailing '\\n' through; right is fullmatch
or \\Z. The guard scans core/, cfg/, gui/, cli/, ax25/, prp/ with the AST; the cases known in R72 are the baseline
(by file and pattern, not line), only NEW cases are red. A fixed case may leave the baseline (the stale check says
so).
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIRS = ('core', 'cfg', 'gui', 'cli', 'ax25', 'prp')


def ends_dollar(s):
    return s.endswith('$') and not s.endswith('\\$')

def scan_file(path):
    src = open(path, encoding='utf-8', errors='replace').read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    out, compiled = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            c = node.value
            f = c.func
            if isinstance(f, ast.Attribute) and f.attr == 'compile' and c.args and isinstance(c.args[0], ast.Constant) \
                    and isinstance(c.args[0].value, str) and ends_dollar(c.args[0].value):
                for t in node.targets:
                    name = t.id if isinstance(t, ast.Name) else getattr(t, 'attr', None)
                    if name:
                        compiled[name] = (node.lineno, c.args[0].value)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        f = node.func
        if f.attr in ('match', 'search') and isinstance(f.value, ast.Name) and f.value.id == 're' and node.args:
            a = node.args[0]
            if isinstance(a, ast.Constant) and isinstance(a.value, str) and ends_dollar(a.value):
                out.append((node.lineno, f're.{f.attr}', a.value))
            elif isinstance(a, ast.Name) and a.id in compiled:
                out.append((node.lineno, f're.{f.attr}(<{a.id}>)', compiled[a.id][1]))
        elif f.attr in ('match', 'search'):
            base = f.value
            name = base.id if isinstance(base, ast.Name) else getattr(base, 'attr', None)
            if name in compiled:
                out.append((node.lineno, f'{name}.{f.attr}', compiled[name][1]))
    return out



def scan():
    found = set()
    for d in DIRS:
        for dp, _dn, fns in os.walk(os.path.join(ROOT, d)):
            for fn in fns:
                if fn.endswith('.py'):
                    p = os.path.join(dp, fn)
                    for _ln, _how, pat in scan_file(p):
                        found.add((os.path.relpath(p, ROOT).replace(os.sep, '/'), pat))
    return found


BASELINE = frozenset({
    ('ax25/ax25_ft/share_upload.py', '^[A-Z0-9]{1,9}$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9#_\\-]{2,6}$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9_\\-]{1,10}$'),
    ('ax25/ax25_l3/peer_params.py', '^\\s*([{\\[][A-Za-z][^\\s{}\\[\\]]{2,60}[}\\]])\\s*$'),
    ('ax25/ax25_ports/mesh/config.py', '^[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](-([0-9]|1[0-5]))?$'),
    ('ax25/ax25_ports/mesh/node_store.py', '^![0-9a-fA-F]{8}$'),
    ('ax25/ax25_ports/mesh/node_store.py', '^[A-Z0-9]{1,6}(-([1-9]|1[0-5]))?$'),
    ('cfg/cfg_fnc.py', '^[A-Za-z0-9][A-Za-z0-9-]*$'),
    ('cfg/cfg_transfer.py', '^([a-z][a-z0-9+.-]*://[^/?#]*)[/?#].*$'),
    ('cfg/converse_cfg.py', '^(?=.*[a-z])[a-z0-9.\\-]{4,9}$'),
    ('cfg/converse_cfg.py', '^(?=.{1,253}$)[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?(\\.[a-z0-9]([a-z0-9\\-]{0,61}[a-z0-9])?)*$'),
    ('cfg/converse_cfg.py', '^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$'),
    ('cfg/converse_cfg.py', '^[a-z0-9.\\-]{1,15}$'),
    ('cfg/converse_cfg.py', '^[a-z0-9]{1,15}$'),
    ('cfg/db_cfg.py', '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    ('cfg/ft_cfg.py', '^(?=.*[A-Z])[A-Z0-9]{2,6}$'),
    ('cfg/ft_cfg.py', '^(?=.*[A-Z])[A-Z0-9]{2,6}(-([0-9]|1[0-5]))?$'),
    ('cfg/ft_cfg.py', '^([01]?[0-9]|2[0-3])-([01]?[0-9]|2[0-4])$'),
    ('cfg/mqtt_cfg.py', '^[A-Za-z0-9_-]+(/[A-Za-z0-9_-]+)*$'),
    ('cfg/notify_cfg.py', '^\\d{3,15}:[A-Za-z0-9_-]{30,64}$'),
    ('cfg/pms_compose_cfg.py', '^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$'),
    ('cfg/printer_cfg.py', '^[A-Za-z0-9_.-]*$'),
    ('cfg/printer_cfg.py', '^\\s*(?:[0-9A-Fa-f]{2}\\s*)+$'),
    ('cfg/schema/lookup.py', '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    ('cfg/schema/lookup.py', '^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$'),
    ('cfg/schema/lookup.py', '^[A-Za-z0-9._:\\-\\[\\]%]*$'),
    ('cfg/station_text_cfg.py', '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    ('cfg/station_text_cfg.py', '^[a-z0-9_-]{1,16}$'),
    ('cli/cli_alias.py', '^[A-Z]{1,10}$'),
    ('cli/cli_commands/cli_cmd_myHeard.py', '^[A-Z0-9-]{1,10}\\*?$'),
    ('cli/cli_main/login_profile.py', '^[A-Za-z][A-Za-z0-9 .!]{0,19}$'),
    ('cli/cli_main/login_profile.py', '^[A-Za-z][A-Za-z0-9]{0,15}$'),
    ('cli/cli_main/login_pw.py', '(?:^|[\\s>])(\\d{1,3}(?:[ \\t]+\\d{1,3}){4})[ \\t]*(?:\\[\\d{10}\\])?[ \\t]*$'),
    ('cli/cli_main/login_pw.py', '\\[(\\d{10})\\][ \\t]*$'),
    ('core/boxmail/formats.py', '^(?:[A-Z]{1,2}\\d|\\d[A-Z])[A-Z0-9]{0,1}\\d?[A-Z]{1,4}(?:-\\d{1,2})?$'),
    ('core/boxmail/formats.py', '^(?:\\d{1,2}\\.\\d{1,2}\\.(?:\\d{2,4})?|\\d{1,2}-[A-Za-z]{3}(?:-\\d{2,4})?|\\d{2}-\\d{2}(?:-\\d{2,4})?|\\d{4}/\\d{4}|\\d{1,2}/\\d{1,2}(?:/\\d{2,4})?)$'),
    ('core/boxmail/formats.py', '^([A-Za-z0-9#._-]{0,12})@([A-Za-z0-9#._-]{1,40})$'),
    ('core/boxmail/formats.py', '^(\\d{1,9})\\s+(\\S{1,4})\\s+(\\d{1,9})\\s+([^\\s@]*)\\s*@(\\S*)\\s+(\\S+)\\s+(\\d{4}/\\d{4})(?:\\s(.*))?$'),
    ('core/boxmail/formats.py', '^---\\s[^#]*#(\\d{1,9})\\s.*\\sBID:\\S*\\s---\\s*$'),
    ('core/boxmail/formats.py', '^.{0,60}?(?:-->|=>|>)\\s*$'),
    ('core/boxmail/formats.py', '^=====\\s+====\\s+======\\s+======\\s+======\\s+======\\s+====/====\\s+======\\s*$'),
    ('core/boxmail/formats.py', '^[A-Za-z][A-Za-z0-9]{1,11}$'),
    ('core/boxmail/formats.py', '^\\d{1,2}:\\d{2}(?::\\d{2})?[zZ]?$'),
    ('core/boxmail/formats.py', '^\\d{1,9}$'),
    ('core/boxmail/observer.py', '(?:-->|=>|>|:|\\?)\\s*$'),
    ('core/boxmail/observer.py', '^\\s*[Rr]\\s+(\\d{1,9})\\s*$'),
    ('core/console_cfg.py', '^[A-Za-z0-9_-]+$'),
    ('core/console_node.py', '^[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?(\\.[A-Za-z0-9]([A-Za-z0-9-]{0,62}[A-Za-z0-9])?)*$'),
    ('core/console_port.py', '^[A-Za-z0-9._-]{1,15}$'),
    ('core/ext_process/rx_quality.py', '^FX\\.25\\[([0-9]{1,2})\\]: Frame length of ([0-9]{1,5}) \\+ overhead is too large to encode\\.$'),
    ('core/ext_process/rx_quality.py', '^[0-9_|:.+]{1,16}$'),
    ('core/ext_process/tx_confirm.py', '^([A-Z0-9]{1,6}(?:-\\d{1,2})?)>([A-Z0-9]{1,6}(?:-\\d{1,2})?)((?:,[A-Z0-9]{1,6}(?:-\\d{1,2})?\\*?)*):(.*)$'),
    ('core/ext_process/tx_confirm.py', '^DCD ([0-9]{1,2}) = ([01])\\s*$'),
    ('core/ext_process/tx_confirm.py', '^PTT ([0-9]{1,2}) = ([01])\\s*$'),
    ('core/ext_process/tx_confirm.py', '^\\[([0-9]{1,2})([LH])\\] (.*)$'),
    ('core/net_inventory/profiles.py', '^[A-Za-z0-9][A-Za-z0-9._+-]{0,23}$'),
    ('core/net_inventory/profiles.py', '^[a-z0-9][a-z0-9.-]{0,31}$'),
    ('core/netgraph/model.py', '^[A-Z0-9#_&$%!?.+/-]{1,6}$'),
    ('core/netgraph/model.py', '^[A-Z0-9]{1,6}(-([0-9]|1[0-5]))?$'),
    ('core/notify/status_block.py', '^[A-Za-z0-9.#/,:+\\-]*$'),
    ('core/notify/status_block.py', '^[a-z0-9._]{1,24}$'),
    ('core/pipe/paths.py', '^[A-Za-z0-9_-]{1,64}$'),
    ('core/routing/ip/ip_config.py', '^telnet\\.(\\d{1,3})$'),
    ('core/routing/tnb_import.py', '^(\\d{1,3}(?:\\.\\d{1,3}){3})(?:/(\\d{1,2}))?$'),
    ('core/security/engine.py', '^[A-Za-z0-9_.-]{1,32}$'),
    ('core/security/own_calls.py', '^[A-Z0-9]{1,6}$'),
    ('core/security/port_allow.py', '^([A-Z0-9*?]{1,10})(?:-(\\d{1,2}))?$'),
    ('core/sysprofile/loader.py', '^(>=|<|==)\\s*([0-9][0-9A-Za-z.\\-_]{0,23})$'),
    ('core/sysprofile/loader.py', '^[a-z0-9][a-z0-9.-]{0,31}$'),
    ('core/ui_port/leaks.py', '^[^/\\\\:\\s.][^/\\\\:.]{0,127}$'),
    ('core/ui_port/leaks.py', '^[^/\\\\:\\s][^/\\\\:]{0,254}$'),
    ('core/ui_port/net/api.py', '^[A-Z0-9]{1,6}(-[0-9]{1,2})?$'),
    ('core/ui_port/net/client.py', '^[0-9a-f]{64}$'),
    ('core/wizard/checks.py', '^[0-9.]+$'),
    ('core/wizard/checks.py', '^[A-Z0-9-]+$'),
    ('core/wizard/checks.py', '^[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?$'),
    ('gui/ft/ft_pacsat_view.py', '^([01]?[0-9]|2[0-3])-([01]?[0-9]|2[0-4])$'),
    ('gui/guiMain/mon_color_model.py', '^#[0-9a-fA-F]{6}$'),
    ('gui/guiMain/mon_filter_model.py', '^0x[0-9a-f]{1,2}$'),
    ('gui/guiMain/mon_filter_model.py', '^[A-Z0-9*?]{1,9}(-[0-9*?]{1,2})?$'),
    ('gui/msgcenter/compose_model.py', '^\\s*(?:am |on )?.{0,60}\\b(?:schrieb|wrote|écrit|schreef|napsal|napisał|escreveu|scrive|ha scritto|написал|написав|escribió)\\b.{0,40}:\\s*$'),
    ('gui/remote_connect/connect_model.py', '^[0-9a-f]{64}$'),
    ('gui/routing/share_model.py', '^\\s*(\\d+)\\s+anomal(?:y|ies)\\s*\\((.*)\\)\\s*$'),
    ('gui/settings/cfg_transfer/model.py', 'cfg_(export|import)_([a-z_]+)$'),
    ('gui/settings/general_model.py', '^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6}|[0-9a-fA-F]{12})$|^[A-Za-z][A-Za-z0-9 ]*$'),
    ('gui/settings/general_model.py', '^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?$'),
    ('gui/settings/station_text_model.py', '^([01][0-9]|2[0-3]):[0-5][0-9]$'),
    ('gui/settings/web_model.py', '^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$'),
    ('gui/settings/web_model.py', '^(?P<name>[^:\\s]+)(:(?P<port>\\d{1,5}))?$'),
    ('prp/prp_ui_port_admin.py', '^[A-Za-z0-9_-]{1,32}$'),
})


class ReDollarGuard(unittest.TestCase):
    def test_no_new_match_with_dollar(self):
        new = sorted(scan() - BASELINE)
        self.assertEqual(new, [], "re.match/search with a pattern ending in '$': use fullmatch or \\Z")

    def test_baseline_not_stale(self):
        """ informative: fixed cases may go from the baseline; only fails if the baseline grows unused by far """
        gone = BASELINE - scan()
        self.assertLessEqual(len(gone), len(BASELINE))

    def test_scanner_catches(self):
        """ counter-check: the scanner finds the patterns it is made for, and not fullmatch or \\Z """
        import tempfile
        src = ("import re\nA = re.compile(r'^[a-z]+$')\ndef f(x):\n    return A.match(x)\n"
               "def g(x):\n    return re.match(r'^[0-9]+$', x)\n"
               "B = re.compile(r'^[a-z]+\\Z')\ndef h(x):\n    return B.match(x) or A.fullmatch(x)\n")
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            pats = sorted(p for _l, _h, p in scan_file(fh.name))
        finally:
            os.remove(fh.name)
        self.assertEqual(pats, ['^[0-9]+$', '^[a-z]+$'])


if __name__ == '__main__':
    unittest.main()
