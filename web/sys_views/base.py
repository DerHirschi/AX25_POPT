"""
System-Web W1 views of the base facade (core/ui_port: core_state, ports, connections). Area views follow in their
own modules (web/sys_views/<area>.py), imported by web/sys_views/__init__.py.
"""
from web.sys_views import add, fmt, pairs, table

add('ui_overview', 'Übersicht (Fassade)', 'Betrieb', ('core_state', 'ports'))
add('ui_ports', 'Ports', 'Betrieb', ('ports',))
add('ui_conns', 'Verbindungen', 'Betrieb', ('connections',))


@fmt('core_state')
def _core_state(value, offset=0):
    return pairs(value, (('ending', 'PoPT endet', 'bool'), ('can_restart', 'Neustart möglich', 'bool'),
                         ('rx_echo', 'RX-Echo', 'bool'), ('glb_port_blocking', 'Connect-Sperre (0 aus)', 'int'),
                         ('dx_alarm', 'DX-Alarm', 'bool')))


@fmt('ports')
def _ports(value, offset=0):
    return table(value, (('port_id', 'Port', 'int'), ('name', 'Name', 'text'), ('type', 'Typ', 'text'),
                         ('running', 'Läuft', 'bool'), ('device_state', 'Gerät', 'text'),
                         ('connections', 'Verb.', 'int'), ('baud', 'Baud', 'int'), ('calls', 'Rufzeichen', 'list')),
                 offset)


@fmt('connections')
def _connections(value, offset=0):
    return table(value, (('key', 'Kanal', 'text'), ('my_call', 'Eigenes', 'text'), ('to_call', 'Gegenstation', 'text'),
                         ('port_id', 'Port', 'int'), ('typ', 'Typ', 'text'), ('conn_start', 'Seit', 'time')), offset)
