"""
System-Web W2-1 (PRIO 100, berichte/PLAN_P100_W2W3_R83.md; KOORDINATION release 30.12.): the command catalog of a
login, taken from the facade - System-Web has no table of rights of its own.

- The names: those the facade offered at the bridge's login (core/ui_port/net/api._command_names, that is
  commands.names_for('net', role)), each one also in the core's table (commands.COMMANDS), minus EXCLUDED. The
  facade decides again at each call (role, local_only, net_admin CORE_ONLY / REMOTE_SYSTEM without its switch,
  step-up, its audit); the ActionGate checks 1-7 come before (web/sys_bridge.call).
- EXCLUDED (KOORDINATION 30.12. question 3): the interactive streams that have windows of their own in the GUI -
  a terminal, a console, the text of a QSO - are not a form of single clicks, and the settings commands cfg.*
  go through the forms of the settings (web/sys_forms, W2-4) only, never as a free call. The manual says so.
- describe(): what the page needs to build a form, from the command's own argument check: name, type, required,
  default, choices, secret (a password field, the value never shown or kept). The texts are the core's doc lines,
  short; never a value of the station.
Tk-free, standard library only (Python >= 3.8).
"""
import json

from core.ui_port import commands, net_admin

# interactive streams with their own windows, and the settings (forms only) - by prefix and by whole name
EXCLUDED_PREFIXES = (
    'tncterm.',             # the TNC terminal: a stream of lines in both directions
    'prp.shell_client',     # the PRP console of another station (lines both ways)
    'prp.gpio_client',      # its GPIO console
    'cfg.',                 # settings: only through the forms of W2-4 (schema, secrets, base_version)
)
EXCLUDED = frozenset({
    'chan.send',            # the text of a QSO: the channel window
    'converse.console',     # one host command line after another: the console window
})
EXCLUDED_WHY = {
    'tncterm.': 'stream', 'prp.shell_client': 'stream', 'prp.gpio_client': 'stream', 'cfg.': 'form',
    'chan.send': 'stream', 'converse.console': 'stream',
}

DOC_MAX = 240               # characters of a command's doc line in the catalog
SECRET_PARTS = ('password', 'passwd', '_pw', 'pw_', 'secret', 'token', 'key_text', 'passphrase')
TYPES = {str: 'text', int: 'int', float: 'float', bool: 'bool', list: 'json', dict: 'json', tuple: 'json',
         object: 'json'}


def excluded(name: str) -> str:
    """ '' if a command of the facade may be in the catalog, else why not ('stream' or 'form') """
    if name in EXCLUDED:
        return EXCLUDED_WHY[name]
    for prefix in EXCLUDED_PREFIXES:
        if name.startswith(prefix):
            return EXCLUDED_WHY[prefix]
    return ''


def catalog(offered) -> list:
    """ the sorted names of the catalog of a login: offered by its facade login, known to the core, not excluded;
    [] if the facade sent no list (a core before PRIO 137: fail closed, no free calls) """
    if not isinstance(offered, (list, tuple)):
        return []
    table = commands.COMMANDS
    return sorted({n for n in offered if isinstance(n, str) and n in table and not excluded(n)})


def area_of(name: str) -> str:
    return name.split('.', 1)[0]


def _is_secret(arg: str) -> bool:
    low = arg.lower()
    return low in ('pw', 'key') or any(part in low for part in SECRET_PARTS)


def _plain_default(value):
    """ a default the page may show: plain JSON data, else None (shown empty) """
    try:
        json.dumps(value)
    except (TypeError, ValueError):
        return None
    return value


def describe(name: str):
    """ the form of one command of the catalog, None if the core does not know it """
    rec = commands.COMMANDS.get(name)
    if rec is None:
        return None
    args = []
    for arg, spec in rec.args.items():
        required = not isinstance(spec, tuple)
        kind = spec if required else spec[0]
        item = {'name': arg, 'type': TYPES.get(kind, 'json'), 'required': required,
                'default': None if required else _plain_default(spec[1]), 'secret': _is_secret(arg)}
        if arg in rec.choices:
            item['choices'] = [_plain_default(v) for v in rec.choices[arg]]
        args.append(item)
    doc = ' '.join(str(rec.doc or '').split())
    return {'name': name, 'area': area_of(name), 'role': rec.role, 'doc': doc[:DOC_MAX], 'args': args,
            'slow': rec.slow, 'result': rec.result, 'remote_system': name in net_admin.REMOTE_SYSTEM}


def areas(names) -> list:
    """ the areas of a catalog with their number of commands: [[area, n], ...] sorted """
    count = {}
    for name in names:
        count[area_of(name)] = count.get(area_of(name), 0) + 1
    return [[area, count[area]] for area in sorted(count)]
