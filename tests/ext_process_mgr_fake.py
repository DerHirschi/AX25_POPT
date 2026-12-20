"""
Fake ExtProcessManager for tests of the remote front ends (PRP admin ops,
CLI command) - DEV-Direwolf S5. No processes, no threads, no sockets.

    mgr = FakeExtManager({'dw1': 'running', 'dw2': 'stopped'})
    rem = ExtProcessRemote(mgr, spawn=run_inline)   # actions run at once
    rem.stop('dw1')                                  # -> 'started'
    mgr.calls                                        # [('stop', 'dw1')]
    mgr.snapshot()                                   # dw1 now 'stopped'

The snapshot carries the same keys as the real one; 'note' / 'last_error'
can be set with set_text() to test the path filter.
"""
from typing import Dict, List, Optional


def run_inline(target, _name=None):
    """ spawn function for ExtProcessRemote: runs the action at once (no thread) """
    target()
    return None


class FakeExtManager:
    def __init__(self, states: Optional[Dict[str, str]] = None, fail: Optional[set] = None):
        self._states = dict(states or {})
        self._text = {}                     # name -> (note, last_error)
        self.fail = set(fail or ())         # names whose actions raise
        self.calls = []                     # [(action, name)]

    # == as ExtProcessManager
    def get_names(self) -> List[str]:
        return sorted(self._states)

    def snapshot(self) -> List[dict]:
        out = []
        for name in self.get_names():
            st = self._states[name]
            note, err = self._text.get(name, ('', ''))
            running = st in ('starting', 'running')
            out.append(dict(
                name=name, profile='direwolf', state=st, own=running, ready=st == 'running',
                pid=4242 if running else None, leftover_pid=None,
                uptime=12.5 if running else 0.0, last_rc=None,
                last_error=err, restarts=0, restarts_window=0, next_restart_in=None,
                ready_port=10093, autostart=False, note=note, restart_max=5, restart_window=600.0,
            ))
        return out

    def get_log(self, name: str, last=None) -> List[str]:
        return []

    def _do(self, action: str, name: str, state: str) -> Optional[str]:
        self.calls.append((action, name))
        if name in self.fail:
            raise RuntimeError(f'fake {action} failed')
        if name not in self._states:
            return None
        self._states[name] = state
        return state

    def start(self, name: str, timeout=None) -> Optional[str]:
        return self._do('start', name, 'running')

    def stop(self, name: str, timeout=None) -> Optional[str]:
        return self._do('stop', name, 'stopped')

    def restart(self, name: str, timeout=None) -> Optional[str]:
        return self._do('restart', name, 'running')

    # == test helpers
    def set_state(self, name: str, state: str):
        self._states[name] = state

    def set_text(self, name: str, note: str = '', last_error: str = ''):
        self._text[name] = (note, last_error)
