"""
Settings tab "Export/Import": the commands cfg.export / cfg.import with a result (Fern-GUI S2, R55).

They are slow commands with a result (core/ui_port/commands.command(result=True)): the answer comes as job_done.result,
only to a subscription of the calling client. Since R56 the helper is the settings pages' own
(gui/settings/core_link.call_result); this name stays for the tab:

    job, reason = call_result(owner, 'cfg.import', done, path=..., dry_run=True)
    # later, Tk thread: done(ok, error, result)

Never raises: (0, reason) if there is no client, no collector or the core refused the command at once (done is not
called then). Tk-free.
"""
from gui.settings.core_link import call_result  # noqa: F401  (the tab's name for it)
