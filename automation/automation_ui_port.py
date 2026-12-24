"""
S2 facade of the automation (core/ui_port/REGISTRIEREN.md; CONFIG>KOORDINATION-140 G16, KOORDINATION>CORE G16):
after the config import of the section automation the window has the rules loaded again.

    automation.reload   command, operator: AutomationManager.reload_rules() - the stored rules are loaded in
                        the next automation tick (only a flag here: no slow job needed)

local_only (S3: DEV-Security). The logic stays in automation/manager.py. Tk-free, Python >= 3.8.
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed


@command('automation.reload', role='operator', local_only=True, args={})
def _reload(core):
    """ the automation rules are loaded again from the config (in the next automation tick) """
    get = getattr(core, 'get_automation', None)
    auto = get() if callable(get) else None
    if auto is None or not callable(getattr(auto, 'reload_rules', None)):
        raise JobFailed('no automation')
    auto.reload_rules()
