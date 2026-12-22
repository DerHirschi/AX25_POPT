"""
CLI command COMP: online compression of the own connection (SP //COMP, TOP #HUF#; ax25/ax25_comp, comp.md).

    COMP                state of the connection
    COMP ON [SP|TOP]    switch on (without a name: ft_cfg comp_family)
    COMP OFF            switch off

Whoever types COMP ON runs COMP itself, so SP is switched on also without an offer in the SID (force). The control
line goes out before this answer (ConnComp queues it in front of the user data). Only the own connection;
the right is the CLI right 'COMP' (levels basic and extended, entered by DEV-CLI).
"""
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from ax25.ax25_comp.comp_link import FAMILIES
from ax25.ax25_ft import ft_text


class CliCmdComp(CliModulBase):
    CLI_CMDS = (
        CliCmd('COMP', 4, 'cmd_comp', short='Text compression of this connection [ON [SP|TOP]|OFF]',
               area='general', deny=('MCAST', 'CONV')),
    )

    def _msg(self, key: str, *values) -> str:
        text = self._getTabStr_CLI(key)
        return '\r' + ft_text.clean(text.format(*values) if values else text, ft_text.WIDTH) + '\r'

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).split()
        return [w.upper() for w in words[:3]]

    def _state(self, comp) -> str:
        snap = comp.snapshot()
        family = str(snap.get('family', '')).upper()
        state = snap.get('state')
        if state == 'on':
            return self._msg('ft_cli_comp_on', family, int(snap.get('saved_pct', 0)))
        if state == 'ask':
            return self._msg('ft_cli_comp_ask', family)
        if state in ('tx', 'rx'):
            return self._msg('ft_cli_comp_dir', family, state.upper())
        if state == 'err':
            return self._msg('ft_cli_comp_err', snap.get('error', ''))
        return self._msg('ft_cli_comp_off')

    def cmd_comp(self):
        comp = getattr(self._connection, 'comp', None)
        if comp is None:
            return self._msg('ft_cli_comp_none')
        args = self._args()
        if not args:
            return self._state(comp)
        if args[0] == 'ON' and len(args) <= 2:
            family = args[1].lower() if len(args) == 2 else ''
            if family and family not in FAMILIES:
                return self._msg('ft_cli_comp_usage')
            reason = comp.start(family, force=True)
            return self._msg('ft_cli_comp_err', reason) if reason else self._state(comp)
        if args == ['OFF']:
            reason = comp.stop()
            return self._msg('ft_cli_comp_err', reason) if reason else self._state(comp)
        return self._msg('ft_cli_comp_usage')
