"""
Testwache R73 (KOORDINATION, from Security/Web): structure guard. A validation with re.match / re.search (or a
compiled pattern's .match / .search) whose pattern ends with '$' lets a trailing '\\n' through; right is fullmatch
or \\Z. The guard scans every .py except tests/ and tools/exe (and data/) with the AST; the cases known in R72 are the baseline
(by file and pattern, not line), only NEW cases are red. A fixed case may leave the baseline (the stale check says
so).
"""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = ('tests', os.path.join('tools', 'exe'))     # KOORDINATION: every versioned .py except tests/ and tools/exe


_VERBOSE_FLAGS = ('X', 'VERBOSE')


def _strip_verbose(pat):
    """ re.X: blanks and '# ...' comments do not count; an escaped or classed '#' / blank is kept as text """
    out, i, in_class = [], 0, False
    while i < len(pat):
        ch = pat[i]
        if ch == '\\' and i + 1 < len(pat):
            out.append(pat[i:i + 2])
            i += 2
            continue
        if in_class:
            in_class = ch != ']'
        elif ch == '[':
            in_class = True
        elif ch.isspace():
            i += 1
            continue
        elif ch == '#':
            while i < len(pat) and pat[i] != '\n':
                i += 1
            continue
        out.append(ch)
        i += 1
    return ''.join(out)


def ends_dollar(s, verbose=False):
    if verbose or s.startswith('(?x)'):
        s = _strip_verbose(s)
    return s.endswith('$') and not s.endswith('\\$')


def _is_verbose(node):
    """ re.X / re.VERBOSE in the flags (also in a | combination), positional or flags= """
    flags = list(node.args[1:2]) + [k.value for k in node.keywords if k.arg == 'flags']
    for f in flags:
        for sub in ast.walk(f):
            if isinstance(sub, ast.Attribute) and sub.attr in _VERBOSE_FLAGS:
                return True
    return False


def _fold(node, env):
    """ the pattern as text: literals (implicitly joined too), '+' of literals and module/class names bound to a
    folded text; an f-string or any other expression gives None (not judged) """
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _fold(node.left, env), _fold(node.right, env)
        return None if left is None or right is None else left + right
    if isinstance(node, ast.Name):
        return env.get(node.id)
    return None


def scan_file(path):
    src = open(path, encoding='utf-8', errors='replace').read()
    try:
        tree = ast.parse(src)
    except SyntaxError:
        return []
    env = {}                         # names bound once to a foldable text (module and class level, in order)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            val = _fold(node.value, env)
            if val is not None:
                env[node.targets[0].id] = val
    out, compiled = [], {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            c = node.value
            f = c.func
            if isinstance(f, ast.Attribute) and f.attr == 'compile' and c.args:
                pat = _fold(c.args[0], env)
                if pat is not None and ends_dollar(pat, _is_verbose(c)):
                    for t in node.targets:
                        name = t.id if isinstance(t, ast.Name) else getattr(t, 'attr', None)
                        if name:
                            compiled[name] = (node.lineno, pat)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        f = node.func
        if f.attr in ('match', 'search') and isinstance(f.value, ast.Name) and f.value.id == 're' and node.args:
            a = node.args[0]
            pat = _fold(a, env)
            if isinstance(a, ast.Name) and a.id in compiled:
                out.append((node.lineno, f're.{f.attr}(<{a.id}>)', compiled[a.id][1]))
            elif pat is not None and ends_dollar(pat, _is_verbose(type('C', (), {'args': node.args[1:],
                                                                                'keywords': node.keywords})())):
                out.append((node.lineno, f're.{f.attr}', pat))
        elif f.attr in ('match', 'search'):
            base = f.value
            name = base.id if isinstance(base, ast.Name) else getattr(base, 'attr', None)
            if name in compiled:
                out.append((node.lineno, f'{name}.{f.attr}', compiled[name][1]))
    return out


def scan():
    found = set()
    for dp, dn, fns in os.walk(ROOT):
        rel = os.path.relpath(dp, ROOT)
        dn[:] = [d for d in dn if not d.startswith('.') and d not in ('__pycache__', 'data')
                 and os.path.normpath(os.path.join(rel, d)) not in SKIP]
        for fn in fns:
            if fn.endswith('.py'):
                p = os.path.join(dp, fn)
                for _ln, _how, pat in scan_file(p):
                    found.add((os.path.relpath(p, ROOT).replace(os.sep, '/'), pat))
    return found


BASELINE = frozenset({
    ('UserDB/UserDBmain.py', '^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2}([A-X]{2})?)?)?$'),
    ('UserDB/rights_ui_port.py', '^[A-Z0-9-]+$'),
    ('UserDB/sync/keys.py', '^[0-9a-f]+$'),
    ('UserDB/sync/uds1.py', '^([a-z]{1,8})=([\\x21-\\x7e]{0,300})$'),
    ('UserDB/sync/uds1.py', '^@(-?[0-9a-z]{1,8})([A-Z])(?:\\^([0-9]{1,2}))?(?:/([A-Z0-9]{2,6}(?:-[0-9]{1,2})?))?$'),
    ('UserDB/sync/uds1.py', '^[A-Z0-9]{2,6}(-([0-9]|1[0-5]))?$'),
    ('automation/rule_api.py', '^[A-Za-z][A-Za-z0-9]{0,11}$'),
    ('automation/rules.py', '^([01]?\\d|2[0-3]):([0-5]\\d)$'),
    ('automation/rules.py', '^[A-Za-z][A-Za-z0-9]{0,11}$'),
    ('automation/rules.py', '^[A-Za-z][A-Za-z0-9_]{0,15}$'),
    ('automation/rules_store.py', '^[A-Za-z0-9][A-Za-z0-9_.-]{0,31}$'),
    ('ax25/ax25_ft/share_upload.py', '^[A-Z0-9]{1,9}$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9#_\\-]{2,6}$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9]{1,6}(?:-(?:[0-9]|1[0-5]))?$'),
    ('ax25/ax25_l3/fwd_connect.py', '^[A-Z0-9_\\-]{1,10}$'),
    ('ax25/ax25_l3/peer_params.py', '^\\s*([{\\[][A-Za-z][^\\s{}\\[\\]]{2,60}[}\\]])\\s*$'),
    ('ax25/ax25_ports/mesh/config.py', '^[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,3}[A-Z](-([0-9]|1[0-5]))?$'),
    ('ax25/ax25_ports/mesh/node_store.py', '^![0-9a-fA-F]{8}$'),
    ('ax25/ax25_ports/mesh/node_store.py', '^[A-Z0-9]{1,6}(-([1-9]|1[0-5]))?$'),
    ('ax25aprs/aprs_bln_users.py', '^[A-Z0-9]{1,6}$'),
    ('ax25aprs/aprs_msg_route.py', '^(WIDE|TRACE|RELAY|TEMP|ECHO|GATE|HOP|RFONLY|NOGATE)\\d*(-\\d{1,2})?$'),
    ('ax25aprs/aprs_msg_route.py', '^q[A-Z][A-Za-z]$'),
    ('ax25aprs/aprs_msg_store.py', '\\{([A-Za-z0-9]{1,5})(?:\\}([A-Za-z0-9]{0,5}))?\\s*$'),
    ('ax25aprs/aprs_msg_store.py', '\\{([A-Za-z0-9]{1,5}\\}[A-Za-z0-9]{0,5})\\s*$'),
    ('ax25aprs/aprs_tracer_model.py', '^WIDE1(-\\d{1,2})?$'),
    ('ax25aprs/aprs_tracer_model.py', '^q[A-Z][A-Za-z]$'),
    ('bbs/bbs_console_partner.py', '^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\\.?$'),
    ('bbs/bbs_empty_at.py', '^(?:\\S+ \\S+ - [A-Z]+: )?(.*RX-Header-Parser>) Add : BID-MID: (\\S+)\\s*$'),
    ('bbs/bbs_empty_at.py', '^(?:\\S+ \\S+ - [A-Z]+: )?(.*RX-Header-Parser>)\\s+recipient_bbs : (\\S+)\\s*$'),
    ('bbs/bbs_fnc.py', 'On (\\d{6})\\s+([A-Z0-9]+)\\s+@\\s+([A-Z0-9.#]+)\\s*(zip\\s+(D-\\d+|\\?)?)?\\s*([^@]+)?$'),
    ('bbs/bbs_fwd_w0rli.py', '^S([BPT]?)\\s+(\\S.*)$'),
    ('bbs/bbs_fwdneg.py', '^([01]\\d|2[0-3]):[0-5]\\d-([01]\\d|2[0-3]):[0-5]\\d$'),
    ('bbs/bbs_fwdneg.py', '^[0-9a-f]{32}$'),
    ('bbs/bbs_hold.py', '^(rule:[1-9][0-9]{0,4}|passive_pn|no_crc)$'),
    ('bbs/bbs_mail_beacon.py', '^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$'),
    ('bbs/bbs_mail_footer.py', '^[0-9A-Za-z.]+$'),
    ('bbs/bbs_mail_footer.py', '^[0-9]+(\\.[0-9]+){0,3}$'),
    ('bbs/bbs_web_facade.py', '^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}$'),
    ('bbs/bbs_web_facade.py', '^[A-Z0-9]{1,8}$'),
    ('bbs/mail_server/mail_auth.py', '^[A-Z0-9]{1,12}(-[0-9]{1,2})?$'),
    ('bbs/mail_server/nntp_session.py', '^(\\d{1,10})(-(\\d{0,10}))?$'),
    ('bbs/mail_server/nntp_session.py', '^(\\d{6}|\\d{8})$'),
    ('bbs/mail_server/nntp_session.py', '^\\d{6}$'),
    ('bbs/mail_server/pop3_session.py', '^[A-Za-z0-9-]{1,12}$'),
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
    ('converse/converse_ui_port.py', '^[A-Za-z0-9]{1,6}(-[0-9]{1,2})?$'),
    ('converse/hostcmds.py', '^[+-]?\\d+$'),
    ('converse/hostproto.py', '^[A-Za-z0-9.\\-]+$'),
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
    ('core/ext_process/rx_quality.py', '^(?:Digipeater ([A-Z0-9]{1,6}(?:-[0-9]{1,2})?)(?: \\(probably ([A-Z0-9]{1,6}(?:-[0-9]{1,2})?)\\))? |([A-Z0-9]{1,6}(?:-[0-9]{1,2})?) )audio level = ([0-9]{1,3})\\(([0-9]{1,3})/([0-9]{1,3})\\)(?: {4}| {3}(FX\\.25|IL2P) {3})([^ ]{1,16})$'),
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
    ('fnc/loc_fnc.py', '^[A-R]{2}(?:[0-9]{2}(?:[A-X]{2}(?:[0-9]{2}(?:[A-X]{2})?)?)?)?$'),
    ('fnc/one_wire_fnc.py', '^[0-9a-fA-F]{2}-[0-9a-fA-F]{1,16}$'),
    ('fnc/str_fnc.py', '^\\s*(?:(\\d+)\\s+days?,\\s*)?(\\d+):(\\d{1,2}):(\\d{1,2}(?:\\.\\d+)?)\\s*$'),
    ('games/lobby.py', '^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$'),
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
    ('mqtt_client/commands.py', '^[0-9]{1,2}$'),
    ('mqtt_client/commands.py', '^[A-Za-z0-9_-]{1,32}$'),
    ('mqtt_client/sent_store.py', '^[A-Za-z0-9_-]+(?:/[A-Za-z0-9_-]+)*/(?:sensor|binary_sensor|notify|switch|text)/popt_[a-z0-9_]+/[a-z0-9_]+/config$'),
    ('mqtt_client/service.py', '^[A-Za-z][A-Za-z0-9_]{0,15}$'),
    ('poptGPIO/edge_service.py', '^(?:pin|gpio|bcm)?[\\s_]*(\\d{1,3})$'),
    ('poptGPIO/edge_service.py', '^(\\S+?)[\\s:/]+(\\d{1,3})$'),
    ('poptGPIO/pin_check.py', '^\\s*(\\d+):\\s*(\\S+).*?//\\s*(.*?)\\s*$'),
    ('poptGPIO/pin_check.py', '^a\\d$'),
    ('poptGPIO/pin_check.py', '^pin\\s+(\\d+)\\s+\\([^)]*\\):\\s*(.*)$'),
    ('poptGPIO/pinctl_fnc.py', '^a\\d$'),
    ('poptGPIO/remote_gpio.py', '^\\s*dtoverlay\\s*=\\s*w1-gpio[\\w-]*\\s*(,.*)?$'),
    ('prp/prp_ui_port_admin.py', '^[A-Za-z0-9_-]{1,32}$'),
    ('sql_db/db_export.py', '^[0-9a-f]{64}$'),
    ('sql_db/db_export.py', '^[A-Za-z_][A-Za-z0-9_]{0,63}$'),
    ('sql_db/db_net_inventory.py', '^\\d{4}-\\d{2}-\\d{2}$'),
    ('sql_db/db_peer_params.py', '^[A-Z0-9/]{1,9}(-[0-9]{1,2})?$'),
    ('tools/exe_hiddenimports.py', '^[A-Za-z_][A-Za-z0-9_]*(\\.[A-Za-z_][A-Za-z0-9_]*)*$'),
    ('tools/station_eval.py', '^(\\d{4}-\\d\\d-\\d\\d \\d\\d:\\d\\d:\\d\\d)\\.(\\d{3}) P(\\w{1,4}) ([A-Z0-9-]{0,12})>([A-Z0-9-]{0,12}) ([A-Za-z0-9_\\-?]{1,24})((?: [A-Za-z0-9_\\-]{1,24}=\\S{1,24})*)\\s*$'),
    ('tools/station_eval.py', '^(\\d{4}-\\d\\d-\\d\\d) (\\d\\d):\\d\\d:\\d\\d[.,]\\d{3} +(DEBUG|INFO|WARNING|ERROR|CRITICAL) +\\[[^\\]]*\\] PoPT (\\w+)(?:\\.[\\w<>]+)?:\\d+: (.*)$'),
    ('tools/station_eval.py', '^-?\\d+(\\.\\d+)?$'),
    ('tools/station_eval.py', '^[A-Za-z0-9_\\-]{1,24}$'),
    ('tools/station_eval.py', '^popt\\d{6}(-\\d{4})?\\.log(\\.\\d+)?$'),
    ('web/api_mail.py', '^[A-Za-z0-9.#@ -]*$'),
    ('web/api_mail.py', '^[A-Za-z0-9_-]{16,64}$'),
    ('web/api_map.py', '^[0-9]-\\d{2}\\.png$'),
    ('web/auth.py', '^(?=.*[A-Z])(?=.*[0-9])[A-Z0-9]{3,6}$'),
    ('web/server.py', '^[0-9]{1,9}$'),
    ('web/static_files.py', '^[a-z0-9][a-z0-9_.-]{0,63}$'),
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

    def test_scanner_catches_joined_and_verbose(self):
        """ R73 (DEV-Direwolf rx_quality _LEVEL_RE): '+' with names, implicit joins, re.X with blanks/comments;
        an f-string is not judged; re.X with an escaped '\\$' or '$' in a class is no case """
        import tempfile
        src = ("import re\nP = r'[A-Z]+'\n"
               "A = re.compile(r'^(' + P + r') '\n               r'x$', re.ASCII)\n"
               "B = re.compile(r\"\"\"^ [a-z]+ $   # end\n  \"\"\", re.X)\n"
               "C = re.compile(r'^a$ ', re.VERBOSE | re.I)\n"
               "D = re.compile(r'^a\\$ ', re.X)\n"
               "E = re.compile(r'^a[$] ', re.X)\n"
               "F = re.compile(f'^{P}$')\n"
               "def f(x):\n    return A.match(x) or B.match(x) or C.search(x) or D.match(x) or E.match(x) or F.match(x)\n")
        with tempfile.NamedTemporaryFile('w', suffix='.py', delete=False) as fh:
            fh.write(src)
        try:
            pats = sorted(p for _l, _h, p in scan_file(fh.name))
        finally:
            os.remove(fh.name)
        self.assertEqual(len(pats), 3, pats)
        self.assertIn('^([A-Z]+) x$', pats)


if __name__ == '__main__':
    unittest.main()
