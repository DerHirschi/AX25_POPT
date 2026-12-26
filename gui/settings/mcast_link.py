"""
R56 (KOORDINATION>CONFIG-76): the MCast server as the MCast settings window sees it - over the facade, never the live
server (ax25/ax25_ports/mcast_ui_port.py; gui/settings/core_link.py).

    link = McastLink(win)                   win: the settings window (its main window's client carries mcast.*)
    link.available()                        a server answered with its config (else the tab is not offered)
    link.get_mcast_cfgs() ...               the reads of the window, from one mcast.state per refresh()
    link.change('mcast.del_member', done, member_call='MD2ABC')     a change on the running server; done(ok, error)
                                                                    in the Tk thread, the reads are fresh then
    link.reinit_mcast_cfgs()                the server takes the stored config (mcast.reload)

Tk-free.
"""
import copy

from gui.settings import core_link


class McastLink:
    def __init__(self, win):
        self._win = win
        self._state = None

    def refresh(self):
        """ the next read asks the core again (after a change: the kept mcast.state is forgotten, core_link.KEPT) """
        self._state = None
        core_link.fresh(self._win, 'mcast.state')

    def _st(self) -> dict:
        if self._state is None:
            state = core_link.query(self._win, 'mcast.state', member_call='')
            self._state = state if isinstance(state, dict) else {}
        return self._state

    def available(self) -> bool:
        return bool(self._st().get('cfgs'))

    def get_mcast_cfgs(self) -> dict:
        """ the server's config state as get_mcast_cfgs() gives it: member addresses as (host, port) tuples again
        (the facade answers with lists) """
        cfgs = copy.deepcopy(self._st().get('cfgs') or {})
        axip = cfgs.get('mcast_axip_list')
        if isinstance(axip, dict):
            cfgs['mcast_axip_list'] = {k: tuple(v) if isinstance(v, list) else v for k, v in axip.items()}
        return cfgs

    def get_mcast_port_id(self):
        return self._st().get('port_id')

    def get_default_channel(self) -> int:
        return (self._st().get('cfgs') or {}).get('mcast_default_ch', 0)

    def get_mcast_timeout_list(self) -> dict:
        return dict(self._st().get('timeouts') or {})

    def is_fixed(self, member_call: str) -> bool:
        return str(member_call) in (self._st().get('fixed') or ())

    def get_member_channel(self, member_call: str):
        state = core_link.query(self._win, 'mcast.state', member_call=str(member_call or ''))
        return state.get('member_channel') if isinstance(state, dict) else None

    def reinit_mcast_cfgs(self):
        core_link.call(self._win, 'mcast.reload')
        self.refresh()

    def change(self, name: str, done=None, /, **args) -> int:
        """ a change on the running server (mcast.del_channel, del_member, move_member, release_fixed, add_member);
        done(ok, error) once the core answered, with fresh reads. The job id, 0 if not sent (done is not called) """
        def answered(ok, error):
            self.refresh()
            if done is not None:
                done(ok, error)
        return core_link.call_then(self._win, name, answered, **args)
