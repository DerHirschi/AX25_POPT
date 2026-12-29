"""
Helpers of tests/test_rights_facade_inventory_r72.py: the class of every S2 facade name for a network client, as
core/ui_port/net_admin decides it. Regenerate the snapshot (tests/rights_facade_inventory.py) only after a post of
DEV-Security or DEV-Rechte that names the new or changed names and their class (its id in the commit message), never
to make a red run green (SECURITY>RECHTE-44 KANN 1). Way 'admin' = local_only with role admin: a remote admin may
(N172); 'local' = local_only below admin: never from the net; 'core_only' = only at the core's computer.
    PYTHONPATH=.:tests python3 tests/rights_facade_inventory_lib.py > tests/rights_facade_inventory.py
"""
from core.ui_port import net_admin as na
from core.ui_port.commands import COMMANDS
from core.ui_port.queries import QUERIES
from core.ui_port.roles import rank


def load_all():
    """ every facade module, as the core at its start """
    import core.ui_port  # noqa: F401
    from core.ui_port import areas
    areas.load()


def classify(entry) -> str:
    """ 'role:way' - way: net (open to the net), local (viewer/operator: never from the net), core_only,
    remote_system (only with the switch), rule (ARG_RULES on the arguments), admin (a remote admin may, N172);
    '+step_up' when net_admin asks for the password (STEP_UP), '+step_up_if' when it asks only for a call that opens
    (STEP_UP_IF, SECURITY>CORE-173) """
    name = entry.name
    if not entry.local_only:
        way = 'net'
    elif rank(entry.role) < rank('admin'):
        way = 'local'
    elif name in na.CORE_ONLY:
        way = 'core_only'
    elif name in na.REMOTE_SYSTEM:
        way = 'remote_system'
    elif name in na.ARG_RULES:
        way = 'rule'
    else:
        way = 'admin'
    if way not in ('net', 'local', 'core_only') and name in na.STEP_UP:
        way += '+step_up'
    elif way not in ('net', 'local', 'core_only') and name in getattr(na, 'STEP_UP_IF', {}):
        way += '+step_up_if'
    return f'{entry.role}:{way}'


def current() -> dict:
    out = {}
    for kind, registry in (('C', COMMANDS), ('Q', QUERIES)):
        for name, entry in registry.items():
            out[name] = f'{kind}:{classify(entry)}'
    return out


def render(inventory: dict) -> str:
    lines = ['"""',
             'Snapshot of the S2 facade for network clients (R72, Fehlersuche Rechte 1): name -> kind:role:way, see',
             'tests/rights_facade_inventory_lib.py. Generated, never edited by hand.',
             'WHO MAY REGENERATE IT: only after a post of DEV-Security or DEV-Rechte that names the changed names',
             'and their class (the finding or review id goes into the commit message). A red run is no reason to',
             'regenerate it - it is the question "may a remote admin reach this name?" (SECURITY>RECHTE-44 KANN 1).',
             '"""', 'INVENTORY = {']
    lines += [f'    {name!r}: {value!r},' for name, value in sorted(inventory.items())]
    lines.append('}')
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    load_all()
    print(render(current()), end='')
