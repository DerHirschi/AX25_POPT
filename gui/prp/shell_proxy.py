"""
PRIO 104 K1b: the console settings (gui/settings/prp_shell_section.py) through the S2 facade
(prp/prp_shell/ui_port.py), so that the section needs no store or config of the core. Tk-free.

    proxy = ShellProxy(win)
    proxy.state()                       prp.shell_state (dict) or ShellUnavailable (no core, refused: a remote GUI)
    proxy.send(name, done, **args)      a prp.shell_* command: done(ok, error, result) in the Tk thread

The key of shell_key_new comes back once in the result; the key pasted for shell_key_set goes as 'secret'
(leaks.redact masks it) and no reference is kept here.
"""
from gui.settings import core_link


class ShellUnavailable(Exception):
    """ no answer of prp.shell_state: no client, refused (only at the core's computer) or bad answer """


class ShellProxy:
    def __init__(self, win):
        self._win = win

    def state(self) -> dict:
        answer = core_link.query(self._win, 'prp.shell_state')
        if not isinstance(answer, dict) or not isinstance(answer.get('pairs'), list):
            raise ShellUnavailable(core_link.NO_CORE if answer is None else 'bad answer')
        return answer

    def send(self, name: str, done, **args):
        def answered(ok, error, result=None):
            done(bool(ok), str(error or ''), result if isinstance(result, dict) else {})
        job, reason = core_link.call_result(self._win, name, answered, **args)
        args.clear()        # a pasted key: no reference kept here
        if not job:
            done(False, reason or core_link.NO_CORE, {})
