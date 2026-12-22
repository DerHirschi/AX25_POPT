"""
Schema of the port switch 'is radio' (PRIO 43, DEV-Config, cfg/port_kind.py): port_cfgs.<port>.parm_port_kind.
Statistics only (radio and IP sums of the monthly report, core/statistics/port_provider.py): nothing on air
changes. Kept apart from cfg/schema/ax25.py (DEV-AX25: values that change what goes on air). Not remote,
like every other port value.
"""
from cfg.port_kind import PORT_KINDS
from cfg.schema import P

GROUPS = {
    'port.stat': ('Port: Statistik', 'Port: statistics'),
}

_PORT_KIND_NAMES = {
    'auto': ('automatisch (nach Porttyp)', 'automatic (by port type)'),
    'radio': ('Funk', 'radio'),
    'ip': ('IP', 'IP'),
}

ENTRIES = [
    P('port_cfgs.*.parm_port_kind', 'port.stat', ('Port zählt als', 'Port counts as'),
      ('Für die Statistik (Funk- und IP-Summen im Monatsbericht) und das BBS-Sendelimit ab Werk: IP hat kein '
       'Sendelimit und 2 Verbindungen, solange für den Port nichts in den BBS-Ports gespeichert ist. Automatisch: KISS, seriell, Direwolf, '
       'Kernel, AGWPE und Mesh zählen als Funk, AXIP, Telnet und alles andere als IP. Für einen KISS-TCP- oder '
       'Kernel-Port, der in Wirklichkeit eine IP-Verbindung ist, hier IP wählen.',
       'For the statistics (radio and IP sums of the monthly report) and the factory BBS send limit: IP has no '
      'send limit and 2 connects as long as nothing is stored for the port in the BBS ports. Automatic: KISS, serial, Direwolf, kernel, '
       'AGWPE and mesh count as radio, AXIP, Telnet and everything else as IP. For a KISS TCP or kernel port '
       'that is in fact an IP link, choose IP here.'),
      'choice', choices=tuple((kind, _PORT_KIND_NAMES[kind]) for kind in PORT_KINDS), owner='DEV-Config'),
]
