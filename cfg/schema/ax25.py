"""
Schema of the AX.25 level 2 port parameters (port_cfgs.<port>.parm_*, cfg/default_config.getNew_port_cfg)
and of the port groups (portGroup_cfg.<primary>.*, ax25/ax25_ports/port_group.default_group_cfg), DEV-AX25.
Limits come from ax25/ax25_ports/port_limits.PORT_LIMITS and port_group.GROUP_LIMITS.
Nothing here is remote except the group name: every other value changes what goes on air or can cut the
remote admin's own link (protect 'access_port'). Not described: port type/device (parm_PortTyp,
parm_PortParm), monitor colours (GUI), parm_telnet (DEV-Telnet), parm_ext_instance (DEV-Direwolf),
multicast (DEV-Multicast) and the dict settings station_tx / dist_km of a group (no schema type yet).
"""
from ax25.ax25_l2.ax25Kiss import SMACK_MODES
from ax25.ax25_ports.port_group import DISTANCE_FALLBACK_MODES, GROUP_LIMITS, PORTGROUP_TX_MODES
from ax25.ax25_ports.port_limits import PORT_LIMITS
from cfg.constant import MAX_PORTS
from cfg.schema import P

GROUPS = {
    'ax25.l2': ('AX.25 Verbindung', 'AX.25 link'),
    'ax25.timer': ('AX.25 Timer', 'AX.25 timers'),
    'ax25.kiss': ('KISS / TNC', 'KISS / TNC'),
    'ax25.serial': ('Serielle Schnittstelle', 'Serial line'),
    'ax25.axip': ('AXIP', 'AXIP'),
    'ax25.agwpe': ('AGWPE', 'AGWPE'),
    'ax25.device': ('Gerät', 'Device'),
    'ax25.group': ('Portgruppe', 'Port group'),
}

_OWNER = 'DEV-AX25'
_PORT = 'port_cfgs.*.'
_GROUP = 'portGroup_cfg.*.'

_SMACK_NAMES = {
    'auto': ('auto (TNC beginnt)', 'auto (TNC starts)'),
    'on': ('an (PoPT beginnt)', 'on (PoPT starts)'),
    'off': ('aus', 'off'),
}

_TX_MODES = {
    'primary': ('immer Hauptport', 'always the primary port'),
    'fixed': ('fester Port', 'fixed port'),
    'first_rx': ('zuerst gehört', 'heard first'),
    'last_rx': ('zuletzt zuerst gehört', 'last heard first'),
    'best': ('am häufigsten zuerst gehört', 'most often heard first'),
    'distance': ('nach Entfernung', 'by distance'),
}


def _port_int(key, group, label, help_, unit=''):
    return P(_PORT + key, group, label, help_, 'int', range=PORT_LIMITS[key], unit=unit, restart=True,
             protect='access_port', owner=_OWNER)


def _port_bool(key, group, label, help_):
    return P(_PORT + key, group, label, help_, 'bool', restart=True, protect='access_port', owner=_OWNER)


def _group_int(key, label, help_, unit):
    return P(_GROUP + key, 'ax25.group', label, help_, 'int', range=GROUP_LIMITS[key], unit=unit, restart=True,
             protect='access_port', owner=_OWNER)


ENTRIES = [
    # == link (L2)
    _port_int('parm_PacLen', 'ax25.l2', ('Paketlänge (N1)', 'Packet length (N1)'),
              ('Höchstzahl Datenbytes je I-Frame.', 'Maximum data bytes per I frame.'), 'B'),
    _port_int('parm_MaxFrame', 'ax25.l2', ('MaxFrame (k)', 'MaxFrame (k)'),
              ('Unbestätigte I-Frames je Verbindung. Über 7 nur mit EAX.25 (Modulo 128) wirksam.',
               'Unacknowledged I frames per link. Above 7 only with EAX.25 (modulo 128).'), ''),
    _port_bool('parm_MaxFrameAuto', 'ax25.l2', ('MaxFrame automatisch', 'MaxFrame automatic'),
               ('MaxFrame nach der Verbindungsqualität anpassen.', 'Adapt MaxFrame to the link quality.')),
    _port_int('parm_N2', 'ax25.l2', ('Wiederholungen (N2)', 'Retries (N2)'),
              ('Versuche ohne Antwort, bevor die Verbindung aufgegeben wird.',
               'Tries without an answer before the link is given up.'), ''),
    _port_int('parm_baud', 'ax25.l2', ('Baudrate (Timer)', 'Baud rate (timers)'),
              ('Übertragungsrate für die Berechnung von T1/T2, nicht die Rate des seriellen Geräts.',
               'Rate used to compute T1/T2, not the rate of the serial device.'), 'Bd'),
    _port_bool('parm_full_duplex', 'ax25.l2', ('Vollduplex (AXIP)', 'Full duplex (AXIP)'),
               ('Senden ohne auf das Ende des Empfangs zu warten. Nur für AXIP.',
                'Send without waiting for reception to end. AXIP only.')),
    # == timers
    _port_int('parm_TXD', 'ax25.timer', ('Sendeverzögerung (TXD)', 'TX delay (TXD)'),
              ('Eigene Sendeverzögerung für die Schätzung von RTT und T1.',
               'Own TX delay for the RTT and T1 estimate.'), 'ms'),
    _port_int('parm_digi_TXD_factor', 'ax25.timer', ('Digi-Wartezeit (× TXD)', 'Digi wait (× TXD)'),
              ('Nach jedem Empfang wartet der Digipeater so viele TXD, bevor er wiederholt. 0 = sofort.',
               'After each reception the digipeater waits this many TXD before repeating. 0 = at once.'), '× TXD'),
    _port_int('parm_T2', 'ax25.timer', ('T2 (Antwortverzögerung)', 'T2 (response delay)'), (), 'ms'),
    _port_bool('parm_T2_auto', 'ax25.timer', ('T2 automatisch', 'T2 automatic'),
               ('T2 aus der Baudrate berechnen.', 'Compute T2 from the baud rate.')),
    _port_int('parm_T3', 'ax25.timer', ('T3 (Leerlauf-Prüfung)', 'T3 (inactive link check)'), (), 's'),
    # == KISS
    _port_bool('parm_set_kiss_param', 'ax25.kiss', ('KISS-Parameter setzen', 'Set KISS parameters'),
               ('TXD, Persistenz, Slot, Tail und Duplex beim Start an den TNC senden.',
                'Send TXD, persistence, slot, tail and duplex to the TNC at start.')),
    _port_bool('parm_kiss_send_init', 'ax25.kiss', ('KISS-Init senden', 'Send KISS init'), ()),
    _port_bool('parm_kiss_send_close', 'ax25.kiss', ('KISS-Ende senden', 'Send KISS end'), ()),
    _port_int('parm_kiss_TXD', 'ax25.kiss', ('TNC TXD', 'TNC TXD'),
              ('Sendeverzögerung im TNC, in 10 ms.', 'TX delay in the TNC, in 10 ms.'), '10 ms'),
    _port_int('parm_kiss_Pers', 'ax25.kiss', ('Persistenz', 'Persistence'),
              ('p-persistent CSMA: p = (Wert + 1) / 256.', 'p-persistent CSMA: p = (value + 1) / 256.'), ''),
    _port_int('parm_kiss_Slot', 'ax25.kiss', ('Slotzeit', 'Slot time'), (), '10 ms'),
    _port_int('parm_kiss_Tail', 'ax25.kiss', ('TX-Tail', 'TX tail'), (), '10 ms'),
    _port_int('parm_kiss_F_Duplex', 'ax25.kiss', ('TNC Vollduplex', 'TNC full duplex'),
              ('0 = Halbduplex, 1 = Vollduplex.', '0 = half duplex, 1 = full duplex.'), ''),
    _port_int('parm_kiss_channel', 'ax25.kiss', ('KISS-Kanal', 'KISS channel'),
              ('Kanal eines Mehrkanal-TNC.', 'Channel of a multi channel TNC.'), ''),
    P(_PORT + 'parm_kiss_smack', 'ax25.kiss', ('SMACK', 'SMACK'),
      ('SMACK = KISS mit Prüfsumme (CRC). auto (ab Werk): PoPT sendet mit CRC, sobald der TNC so sendet. '
       'an: PoPT beginnt sofort mit CRC, nur für TNCs, die SMACK können. aus: nie mit CRC senden.',
       'SMACK = KISS with checksum (CRC). auto (default): PoPT sends with CRC as soon as the TNC does. '
       'on: PoPT starts with CRC at once, only for TNCs that know SMACK. off: never send with CRC.'),
      'choice', choices=tuple((mode, _SMACK_NAMES[mode]) for mode in SMACK_MODES), restart=True,
      protect='access_port', owner=_OWNER),
    # == serial line
    _port_bool('parm_serial_rts', 'ax25.serial', ('RTS', 'RTS'), ()),
    _port_bool('parm_serial_dtr', 'ax25.serial', ('DTR', 'DTR'), ()),
    _port_bool('parm_serial_xonxoff', 'ax25.serial', ('XON/XOFF', 'XON/XOFF'), ()),
    _port_bool('parm_serial_apply_lines', 'ax25.serial', ('Leitungen setzen', 'Apply line settings'),
               ('Ab Werk aus: unter Linux und Windows setzt PoPT DTR, RTS und XON/XOFF nicht, es gilt die '
                'Vorgabe des Treibers (wie bisher). An: die Werte von DTR, RTS und XON/XOFF werden beim Öffnen '
                'gesetzt. Unter macOS werden sie immer gesetzt.',
                'Off by default: on Linux and Windows PoPT does not set DTR, RTS and XON/XOFF, the driver '
                'default applies (as before). On: the DTR, RTS and XON/XOFF values are set when the port opens. '
                'On macOS they are always set.')),
    # == AXIP
    _port_int('parm_axip_fail', 'ax25.axip', ('AXIP Fehlversuche', 'AXIP failures'),
              ('Fehlversuche bis eine AXIP-Gegenstelle als nicht erreichbar gilt.',
               'Failures until an AXIP peer counts as unreachable.'), ''),
    # == AGWPE (PRIO 39 G4/G6, driver DEV-TNC)
    _port_int('parm_agw_port', 'ax25.agwpe', ('AGW-Port', 'AGW port'),
              ('-1: senden auf AGW-Port 0, Frames aller AGW-Ports annehmen (wie bisher). Ab 0: senden auf diesem '
               'AGW-Port und nur dessen Frames annehmen (ein PoPT-Port je Funkkanal des Soundmodems).',
               '-1: send on AGW port 0, take the frames of every AGW port (as before). From 0: send on this AGW '
               'port and take only its frames (one PoPT port per radio channel of the soundmodem).'), ''),
    _port_bool('parm_agw_flow', 'ax25.agwpe', ('AGWPE-Flusskontrolle', 'AGWPE flow control'),
               ('Ab Werk aus. Keine Frames an den Server, solange dort so viele wie „Höchstens offene Frames“ '
                'auf den Funk warten (Abfrage „y“). Bei Stau läuft T1 weiter. Mit DAMA-Master auf dem Port '
                'pausiert auch der Master; verzögerte Antworten der Slaves können dann als „keine Antwort“ '
                'zählen. Antwortet der Server 5 s nicht auf „y“, schaltet PoPT die Flusskontrolle für diese '
                'Verbindung ab (Warnung im Log).',
                'Off by default. No frames to the server while as many as "Max. outstanding frames" wait for '
                "the air there ('y' query). T1 keeps running while held. With a DAMA master on the port the "
                'master pauses too; delayed slave answers may then count as "no answer". If the server does '
                "not answer 'y' for 5 s, PoPT switches the flow control off for this connection (warning in "
                'the log).')),
    _port_int('parm_agw_outstanding', 'ax25.agwpe', ('Höchstens offene Frames', 'Max. outstanding frames'),
              ('Grenze für die AGWPE-Flusskontrolle. Wirkt nur mit AGWPE-Flusskontrolle an. Ab Werk 8.',
               'Limit of the AGWPE flow control. Only with AGWPE flow control on. Default 8.'), ''),
    # == device restart (X3b, drivers KISS TCP/serial, AGWPE, AX.25 kernel)
    _port_bool('parm_dev_reconnect', 'ax25.device', ('Gerät neu öffnen', 'Reopen device'),
               ('Ab Werk an: Bricht die Verbindung zum Gerät ab (TNC, Soundmodem, Kernel-Interface), öffnet '
                'PoPT es wieder, mit wachsender Pause bis „Längste Pause“. Aus: der Port bleibt zu. '
                'Mehrkanal-Slaves folgen ihrem Master.',
                'On by default: if the link to the device breaks (TNC, soundmodem, kernel interface), PoPT '
                'opens it again, with a growing pause up to "Longest pause". Off: the port stays closed. '
                'Multi channel slaves follow their master.')),
    _port_int('parm_dev_backoff_max', 'ax25.device', ('Längste Pause', 'Longest pause'),
              ('Längste Wartezeit zwischen zwei Versuchen. Die Pausen wachsen 1, 2, 5, 10, 30 s; ein kleinerer '
               'Wert kürzt sie (5 = höchstens 5 s), Werte über 30 ändern nichts. Ab Werk 30.',
               'Longest wait between two attempts. The pauses grow 1, 2, 5, 10, 30 s; a smaller value cuts them '
               '(5 = at most 5 s), values above 30 change nothing. Default 30.'), 's'),
    # == port group
    P(_GROUP + 'name', 'ax25.group', ('Name', 'Name'), (), 'str', max_len=32, remote=True, owner=_OWNER),
    P(_GROUP + 'primary', 'ax25.group', ('Hauptport', 'Primary port'),
      ('Hält die Verbindungen der Gruppe und sendet Baken.', 'Holds the links of the group and sends beacons.'),
      'port_id', range=(-1, MAX_PORTS - 1), restart=True, protect='access_port', owner=_OWNER),
    P(_GROUP + 'members', 'ax25.group', ('Mitglieder', 'Members'), (), 'list', item_type='port_id',
      restart=True, protect='access_port', owner=_OWNER),
    P(_GROUP + 'rx_only', 'ax25.group', ('Nur Empfang', 'Receive only'),
      ('Mitglieder, die nie senden (z. B. SDR).', 'Members that never send (e.g. SDR).'),
      'list', item_type='port_id', restart=True, protect='access_port', owner=_OWNER),
    P(_GROUP + 'tx_mode', 'ax25.group', ('Sendeport', 'TX port'),
      ('Welches Mitglied zu einer Station sendet.', 'Which member sends to a station.'),
      'choice', choices=tuple((mode, _TX_MODES[mode]) for mode in PORTGROUP_TX_MODES), restart=True,
      protect='access_port', owner=_OWNER),
    P(_GROUP + 'tx_fixed', 'ax25.group', ('Fester Sendeport', 'Fixed TX port'), ('-1 = keiner.', '-1 = none.'),
      'port_id', range=(-1, MAX_PORTS - 1), restart=True, protect='access_port', owner=_OWNER),
    P(_GROUP + 'distance_fallback', 'ax25.group', ('Ohne Entfernung', 'Without distance'),
      ('Sendeport, wenn der Locator fehlt oder kein Band passt.', 'TX port if the locator is missing or no band fits.'),
      'choice', choices=tuple((mode, _TX_MODES[mode]) for mode in DISTANCE_FALLBACK_MODES), restart=True,
      protect='access_port', owner=_OWNER),
    _group_int('dedup_ms', ('Doppel-Fenster', 'Copy window'),
               ('Derselbe Frame auf einem anderen Mitglied in dieser Zeit ist eine Kopie.',
                'The same frame on another member within this time is a copy.'), 'ms'),
    _group_int('echo_ms', ('Echo-Fenster', 'Echo window'),
               ('Eigene Frames, die ein anderes Mitglied in dieser Zeit hört, sind Echos.',
                'Own frames another member hears within this time are echoes.'), 'ms'),
    _group_int('hold_idle_s', ('Sendeport halten', 'Keep TX port'),
               ('So lange nach dem letzten Senden bleibt eine Station auf ihrem Mitglied.',
                'This long after the last TX a station stays on its member.'), 's'),
    _group_int('tx_guard_ms', ('Sendepause', 'TX guard'),
               ('Pause nach dem geschätzten Sendeende, bevor ein anderes Mitglied senden darf.',
                'Pause after the estimated end of a TX before another member may send.'), 'ms'),
    _group_int('best_window_min', ('Zeitfenster „best“', 'Window “best”'), (), 'min'),
]
