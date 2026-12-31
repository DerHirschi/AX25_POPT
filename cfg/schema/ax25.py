"""
Schema of the AX.25 level 2 port parameters (port_cfgs.<port>.parm_*, cfg/default_config.getNew_port_cfg)
and of the port groups (portGroup_cfg.<primary>.*, ax25/ax25_ports/port_group.default_group_cfg), DEV-AX25.
Limits come from ax25/ax25_ports/port_limits.PORT_LIMITS and port_group.GROUP_LIMITS.
Nothing here is remote except the group name: every other value changes what goes on air or can cut the
remote admin's own link (protect 'access_port'). Not described: port type/device (parm_PortTyp,
parm_PortParm), monitor colours (GUI), parm_telnet (DEV-Telnet), parm_ext_instance (DEV-Direwolf),
multicast (DEV-Multicast) and the dict settings station_tx / dist_km of a group (no schema type yet).
"""
from ax25.ax25_l2.kiss_const import SMACK_MODES
from ax25.ax25_ports.kernel_const import KERNEL_OUTGOING_MODES     # no fcntl: Windows (AX25-49)
from ax25.ax25_l3.eax_config import EAX_LIMITS, EAX_MODES
from ax25.ax25_ports.dama_const import DAMA_MASTER_RANGES, DAMA_SLAVE_MAX_KM_RANGE, DAMA_SLAVE_MODES, DAMA_SLAVE_RANGES
from ax25.ax25_ports.port_group_const import DISTANCE_FALLBACK_MODES, GROUP_LIMITS, PORTGROUP_TX_MODES
from ax25.ax25_ports.port_limits import PORT_LIMITS, RX_WAIT_BYPASS_MODES
from ax25.ax25_ports.serial_const import SERIAL_BYTESIZES, SERIAL_PARITIES, SERIAL_STOPBITS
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
    'ax25.tnc': ('TNC-Erkennung', 'TNC detection'),
    'ax25.eax': ('EAX.25 (Modulo 128)', 'EAX.25 (modulo 128)'),
    'ax25.dama_slave': ('DAMA-Slave', 'DAMA slave'),
    'ax25.dama_master': ('DAMA-Master', 'DAMA master'),
    'ax25.group': ('Portgruppe', 'Port group'),
    'ax25.courtesy': ('RNR-Höflichkeit', 'RNR courtesy'),
}

_OWNER = 'DEV-AX25'
_PORT = 'port_cfgs.*.'
_GROUP = 'portGroup_cfg.*.'

_KERNEL_OUT_NAMES = {
    'monitor': ('nur Monitor', 'monitor only'),
    'ignore': ('ignorieren', 'ignore'),
    'rx': ('als Empfang', 'as reception'),
}

_SMACK_NAMES = {
    'auto': ('auto (TNC beginnt)', 'auto (TNC starts)'),
    'on': ('an (PoPT beginnt)', 'on (PoPT starts)'),
    'off': ('aus', 'off'),
}

_EAX_NAMES = {
    'off': ('nie', 'never'),
    'accept': ('nur wenn Gegenstelle', 'only if the peer starts'),
    'try': ('bevorzugt', 'preferred'),
    'only': ('nur EAX', 'EAX only'),
}
_DAMA_SLAVE_NAMES = {
    'off': ('aus', 'off'),
    'fixed': ('feste Master', 'fixed masters'),
    'auto': ('automatisch', 'automatic'),
}

_TX_MODES = {
    'primary': ('immer Hauptport', 'always the primary port'),
    'fixed': ('fester Port', 'fixed port'),
    'first_rx': ('zuerst gehört', 'heard first'),
    'last_rx': ('zuletzt zuerst gehört', 'last heard first'),
    'best': ('am häufigsten zuerst gehört', 'most often heard first'),
    'distance': ('nach Entfernung', 'by distance'),
}


_RX_WAIT_BYPASS_NAMES = {
    'off': ('aus', 'off'),
    'poll': ('Poll-Antwort', 'poll answer'),
    'ack': ('Poll-Antwort und Quittung', 'poll answer and ack'),
}


def _port_int(key, group, label, help_, unit=''):
    return P(_PORT + key, group, label, help_, 'int', range=PORT_LIMITS[key], unit=unit, restart=True,
             protect='access_port', owner=_OWNER)


def _port_bool(key, group, label, help_):
    return P(_PORT + key, group, label, help_, 'bool', restart=True, protect='access_port', owner=_OWNER)


def _port_num(key, group, label, help_, unit, limits):
    """ int or float entry, limits (low, high) from the driver module (one source) """
    low, high = limits
    typ = 'float' if isinstance(low, float) or isinstance(high, float) else 'int'
    return P(_PORT + key, group, label, help_, typ, range=(low, high), unit=unit, restart=True,
             protect='access_port', owner=_OWNER)


def _eax_limits(key):
    _default, low, high = EAX_LIMITS[key]
    return low, high


def _group_int(key, label, help_, unit):
    return P(_GROUP + key, 'ax25.group', label, help_, 'int', range=GROUP_LIMITS[key], unit=unit, restart=True,
             protect='access_port', owner=_OWNER)


ENTRIES = [
    # == link (L2)
    _port_int('parm_PacLen', 'ax25.l2', ('Paketlänge (N1)', 'Packet length (N1)'),
              ('Höchstzahl Datenbytes je I-Frame.', 'Maximum data bytes per I frame.'), 'B'),
    _port_int('parm_PacLen_auto_max', 'ax25.l2', ('Auto-PacLen bis', 'Auto PacLen up to'),
              ('Höchstwert, auf den eine neue Verbindung ihre PacLen nach der gelernten Gegenstation hebt (Schalter '
               '"PacLen der Gegenstation übernehmen"). 0 = nach Portart: Funk 236, IP 256.',
               'Highest value a new link raises its PacLen to from the learnt peer (switch "Take over the peer\'s '
               'PacLen"). 0 = by port kind: radio 236, IP 256.'), 'B'),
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
    _port_bool('parm_ui_gateway', 'ax25.l2', ('UI-Gateway (ALIAS-n)', 'UI gateway (ALIAS-n)'),
               ('Ab Werk aus. An (an beiden Ports nötig): Ein UI-Frame mit PID F0 über den Routing-Alias mit SSID n '
                '(z. B. die MAIL-Bake einer Box) geht auf Port n erneut raus, wie bei TNN. Nie auf den Empfangsport; '
                'im Pfad steht danach der Alias mit dem Empfangsport als SSID, damit Antworten zurückfinden. Läuft nur '
                'mit Routing. Fremde können damit auf Port n senden.',
                'Off by default. On (needed on both ports): a UI frame with PID F0 via the routing alias with SSID n '
                '(e.g. the MAIL beacon of a BBS) goes out again on port n, as in TNN. Never on the receiving port; the '
                'path then shows the alias with the receiving port as SSID so that answers find the way back. Only '
                'with routing. Others can send on port n with it.')),
    _port_int('parm_frmr_resets_max', 'ax25.l2', ('Resets nach FRMR', 'Resets after FRMR'),
              ('Antwortet die Gegenstation auf einer bestehenden Verbindung mit FRMR, setzt PoPT den Link zurück. '
               'Kommt nach so vielen Resets ohne Fortschritt (kein Frame bestätigt oder angenommen) wieder ein FRMR, '
               'gibt PoPT die Verbindung mit DISC auf. Ab Werk 3.',
               'When the peer answers FRMR on an established link, PoPT resets the link. If FRMR comes again after '
               'this many resets with no progress (no frame acknowledged or taken), PoPT gives the link up with '
               'DISC. Default 3.')),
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
    _port_int('parm_digi_max_links', 'ax25.l2', ('Digi-Verbindungen höchstens', 'Digi links at most'),
              ('Höchstens so viele gleichzeitige Verbindungen über den verwalteten Digi auf diesem Port; ein weiterer '
               'Connect bekommt ein DM. 0 = ohne Grenze (ab Werk).',
               'At most this many links through the managed digi on this port at once; one more connect gets a DM. '
               '0 = no limit (default).')),
    _port_int('parm_T1_min', 'ax25.timer', ('T1 mindestens', 'T1 at least'),
              ('Untergrenze der Wartezeit auf eine Bestätigung (T1), für jede Verbindung des Ports. PoPT rechnet T1 '
               'aus Baudrate, Paketlänge und Digis; ist das kürzer, gilt dieser Wert. Ab Werk 3000 ms (Anfangswert in '
               'AX.25 2.2). Zu klein: PoPT fragt nach, bevor die Gegenstelle nach ihrem T2 bestätigt. 500 bis 30000.',
               'Lower limit of the wait for an acknowledgement (T1), for every link of the port. PoPT computes T1 '
               'from baud rate, packet length and digis; if that is shorter, this value counts. Factory 3000 ms (the '
               'initial value of AX.25 2.2). Too small: PoPT polls before the peer acknowledges after its T2. '
               '500 to 30000.'), 'ms'),
    _port_int('parm_T1_max', 'ax25.timer', ('T1 höchstens', 'T1 at most'),
              ('Obergrenze für T1, wenn PoPT wiederholt nachfragen muss (T1 wächst mit jeder Nachfrage). Nie kürzer '
               'als die gemessene Antwortzeit der Verbindung. Bestimmt mit N2, wie schnell eine verschwundene '
               'Gegenstation erkannt wird. Ab Werk 30000 ms. 5000 bis 300000.',
               'Upper limit of T1 when PoPT has to poll again and again (T1 grows with every poll). Never shorter '
               'than the measured answer time of the link. Together with N2 it sets how fast a vanished peer is '
               'found. Factory 30000 ms. 5000 to 300000.'), 'ms'),
    P(_PORT + 'parm_tx_confirm', 'ax25.timer', ('Sendebestätigung', 'TX confirmation'),
      ('Nur KISS-Port mit verwaltetem Dire Wolf im Halbduplex: PoPT startet T1 erst, wenn Dire Wolf das Frame '
       'tatsächlich gesendet hat (PTT-Zeilen im Log; Instanz-Schalter „Sendebestätigung“, -d o), statt beim '
       'Übergeben. Vermeidet Nachfragen, während das Frame noch in der Warteschlange des TNC liegt. Ohne '
       'verwaltete Instanz oder ohne PTT-Zeilen von selbst aus. Neue KISS-Ports ab Werk an (R42), gespeicherte '
       'Ports behalten ihren Wert. „PTT-Leitung am GPIO“ (R79): die PTT-Leitung des Funkgeräts an einem '
       'GPIO-Eingang des Pi, auch mit einem anderen TNC.',
       'Only a KISS port with a managed Dire Wolf in half duplex: PoPT starts T1 when Dire Wolf has really sent '
       'the frame (PTT lines in its log; instance switch "TX confirmation", -d o), not when handing it over. '
       'Avoids polls while the frame still waits in the TNC queue. Off by itself without a managed instance or '
       'without PTT lines. New KISS ports on by default (R42), saved ports keep their value.'
       ' "PTT line on GPIO" (R79): the PTT line of the radio on a GPIO input of the Pi, also with another TNC.'),
      'choice', choices=(('off', ('aus', 'off')), ('ptt', ('PTT von Dire Wolf', 'PTT of Dire Wolf')),
                         ('gpio', ('PTT-Leitung am GPIO', 'PTT line on GPIO'))),
      restart=True, protect='access_port', owner=_OWNER),
    _port_int('parm_T1_jitter', 'ax25.timer', ('T1 Zufallszuschlag', 'T1 random addition'),
              ('Zufälliger Zuschlag auf T1 in Prozent, je Verbindung neu gewürfelt. Zwei Stationen, die sich nicht hören '
               '(versteckt hinter einem Digi), laufen sonst im Gleichschritt: Beide antworten auf dieselbe Wiederholung '
               'des Digis und stoßen dort zusammen. Ab Werk 30 %. 0 = aus. 0 bis 50.',
               'Random addition to T1 in percent, drawn again for each T1 start. Two stations that do not hear each '
               'other (hidden behind a digi) otherwise stay in step: both answer the same repeat of the digi and '
               'collide there. Factory 30 %. 0 = off. 0 to 50.'), '%'),
    _port_int('parm_T1_hold_total', 'ax25.timer', ('T1-Halt gesamt', 'T1 hold in total'),
              ('Nur mit Sendebestätigung „PTT von Dire Wolf“: Liegt das eigene Frame noch beim TNC (z. B. weil ein '
               'Dauerträger den Kanal belegt), hält PoPT T1 an. Hier steht, wie lange das je Verbindung insgesamt '
               'geht, seit die Gegenstation zuletzt zu hören war. Danach läuft T1 wieder, und die Verbindung gibt '
               'nach N2 Versuchen auf. Ab Werk 300 s. 0 = ohne Gesamtgrenze (je T1-Start höchstens 150 s): Bei '
               'Dauerträger gibt die Verbindung dann erst nach bis zu N2 × 150 s auf (N2 20: rund 50 min). '
               '0 bis 3600.',
               'Only with TX confirmation "PTT of Dire Wolf": while our frame still waits at the TNC (e.g. a '
               'permanent carrier blocks the channel), PoPT holds T1. This is how long that goes in total per link '
               'since the peer was heard last. Then T1 runs again and the link gives up after N2 tries. Factory '
               '300 s. 0 = no total limit (at most 150 s per T1 start): with a permanent carrier the link then gives '
               'up only after up to N2 x 150 s (N2 20: about 50 min). 0 to 3600.'), 's'),
    _port_int('parm_carrier_max_s', 'ax25.device', ('Dauerträger-Schutz', 'Carrier protection'),
              ('Sendet der Port länger als so viele Sekunden am Stück, hört PoPT auf zu liefern und lässt das Gerät '
               'die PTT loslassen (eigener Dire Wolf: Neustart, 6PACK: Neusynchronisation). 60 s Pause, nach 3 '
               'Auslösungen in 10 min bleibt der Port gesperrt, bis der Sysop ihn freigibt. Ab Werk 60 s. 0 = aus. '
               '5 bis 600.',
               'If the port transmits longer than this many seconds in one go, PoPT stops delivering and makes the '
               'device let the PTT go (own Dire Wolf: restart, 6PACK: resync). 60 s pause; after 3 trips in 10 min '
               'the port stays locked until the sysop releases it. Factory 60 s. 0 = off. 5 to 600.'), 's'),
    _port_bool('parm_T1_hold_dcd', 'ax25.timer', ('T1 halten bei fremdem Träger', 'Hold T1 on a foreign carrier'),
               ('Meldet die Quelle „Kanal belegt“ (DCD-Zeilen von Dire Wolf mit Sendebestätigung „PTT von Dire Wolf“, '
                'oder ein GPIO-Eingang), dass eine andere Station den Kanal belegt, läuft T1 nicht ab, solange der '
                'Träger da ist – die Gegenstation kann so lange nicht antworten. Keine Nachfrage, kein Zähler, keine Änderung an den Frames. Höchstens 30 s je T1-Start und '
                '120 s, seit die Gegenstation zuletzt zu hören war; danach wie bisher. Ab Werk aus.',
                'While the source "channel busy" (DCD lines of Dire Wolf with TX confirmation "PTT of Dire Wolf", or '
                'a GPIO input) reports another station\'s carrier on the channel, T1 does not run out - the peer '
                'cannot answer through it. No poll, no count, no change to the frames. At most 30 s per T1 start and 120 s since the peer was heard last; then as '
                'before. Factory off.')),
    # P99 B step 2 (DEV-Direwolf, port part DEV-TNC): source of the channel busy answer for rule 7
    P(_PORT + 'parm_dcd_source', 'ax25.kiss', ('Quelle „Kanal belegt“', 'Source "channel busy"'),
      ('Nur KISS-Port. Woher PoPT weiß, dass eine andere Station den Kanal belegt (für „T1 halten bei fremdem '
       'Träger“): die DCD-Zeilen einer verwalteten Dire-Wolf-Instanz (ab Werk), die DCD- oder Squelch-Leitung des '
       'Funkgeräts an einem GPIO-Eingang, oder aus (nie belegt). Anleitung: doc/anleitungen/direwolf_dcd_gpio.md.',
       'KISS port only. Where PoPT learns that another station holds the channel (for "Hold T1 on a foreign '
       'carrier"): the DCD lines of a managed Dire Wolf instance (factory), the DCD or squelch line of the radio '
       'on a GPIO input, or off (never busy). Guide: doc/anleitungen/direwolf_dcd_gpio.md.'),
      'choice', choices=(('dw_lines', ('DCD-Zeilen von Dire Wolf', 'DCD lines of Dire Wolf')),
                         ('gpio', ('GPIO-Eingang', 'GPIO input')), ('off', ('aus', 'off'))),
      restart=True, protect='access_port', owner=_OWNER),
    _port_int('parm_dcd_gpio_pin', 'ax25.kiss', ('GPIO-Pin DCD', 'GPIO pin DCD'),
              ('Nur mit Quelle „GPIO-Eingang“: BCM-Nummer des Eingangs. Nur lesen; PoPT lehnt Bus-Pins, Pins des '
               'GPIO-Werkzeugs, PTT/DCD-Pins von Dire Wolf und Pins anderer Ports ab. -1 = keiner (ab Werk).',
               'Only with source "GPIO input": BCM number of the input. Read only; PoPT refuses bus pins, pins of '
               'the GPIO tool, PTT/DCD pins of Dire Wolf and pins of other ports. -1 = none (factory).')),
    _port_bool('parm_dcd_gpio_active_low', 'ax25.kiss', ('DCD aktiv-tief', 'DCD active low'),
               ('Nur mit Quelle „GPIO-Eingang“: an = belegt bei 0 V (Optokoppler mit Pull-up, ab Werk).',
                'Only with source "GPIO input": on = busy at 0 V (optocoupler with pull-up, factory).')),
    _port_int('parm_dcd_gpio_debounce_ms', 'ax25.kiss', ('DCD entprellen', 'DCD debounce'),
              ('Nur mit Quelle „GPIO-Eingang“: so lange muss ein neuer Pegel stehen, bevor er zählt (die Squelch '
               'flattert). Ab Werk 20 ms. 0 bis 1000.',
               'Only with source "GPIO input": a new level must stand this long before it counts (the squelch '
               'flutters). Factory 20 ms. 0 to 1000.'), 'ms'),
    _port_int('parm_dcd_gpio_hold_ms', 'ax25.kiss', ('DCD nachhalten', 'DCD hold'),
              ('Nur mit Quelle „GPIO-Eingang“: so lange gilt der Kanal nach dem Ende der Leitung noch als belegt. '
               'Ab Werk 100 ms. 0 bis 5000.',
               'Only with source "GPIO input": the channel counts as busy this long after the line went idle. '
               'Factory 100 ms. 0 to 5000.'), 'ms'),
    # R79 S2 (DEV-Direwolf): the radio's PTT line on a GPIO input as the source of the TX confirmation
    _port_int('parm_ptt_gpio_pin', 'ax25.kiss', ('GPIO-Pin PTT', 'GPIO pin PTT'),
              ('Nur mit Sendebestätigung „PTT-Leitung am GPIO“: BCM-Nummer des Eingangs, an dem die PTT-Leitung des '
               'Funkgeräts liegt (über Optokoppler). Nur lesen; PoPT lehnt Bus-Pins, Pins des GPIO-Werkzeugs, '
               'PTT/DCD-Pins von Dire Wolf und Pins anderer Ports ab. Nicht, wenn die verwaltete Dire-Wolf-Instanz '
               'die PTT selbst über GPIO schaltet. -1 = keiner (ab Werk). Anleitung: doc/anleitungen/direwolf_dcd_gpio.md.',
               'Only with TX confirmation "PTT line on GPIO": BCM number of the input that carries the PTT line of '
               'the radio (through an optocoupler). Read only; PoPT refuses bus pins, pins of the GPIO tool, '
               'PTT/DCD pins of Dire Wolf and pins of other ports. Not when the managed Dire Wolf instance keys '
               'the PTT through GPIO itself. -1 = none (factory). Guide: doc/anleitungen/direwolf_dcd_gpio.md.')),
    _port_bool('parm_ptt_gpio_active_low', 'ax25.kiss', ('PTT aktiv-tief', 'PTT active low'),
               ('Nur mit „PTT-Leitung am GPIO“: an = Sender an bei 0 V (Optokoppler mit Pull-up, ab Werk).',
                'Only with "PTT line on GPIO": on = transmitting at 0 V (optocoupler with pull-up, factory).')),
    _port_int('parm_ptt_gpio_debounce_ms', 'ax25.kiss', ('PTT entprellen', 'PTT debounce'),
              ('Nur mit „PTT-Leitung am GPIO“: so lange muss ein neuer Pegel stehen, bevor er zählt. Ab Werk 5 ms. '
               '0 bis 1000.',
               'Only with "PTT line on GPIO": a new level must stand this long before it counts. Factory 5 ms. '
               '0 to 1000.'), 'ms'),
    # P99 (2) step 2: timing proposals applied automatically (core/ext_process/timing_auto.py), factory off
    _port_bool('parm_timing_auto', 'ax25.timer', ('Timing-Vorschlag automatisch', 'Timing proposal automatic'),
               ('Übernimmt die Vorschläge aus den eigenen Dire-Wolf-Messungen für TXD, T1 mindestens und Maxframe '
                'selbst, nur innerhalb der Grenzen darunter (ohne Grenze nie), höchstens eine Änderung je Wert und '
                'Stunde, jede im Log und zurücknehmbar. Ab Werk aus.',
                'Applies the proposals from the own Dire Wolf measurements for TXD, T1 at least and Maxframe by '
                'itself, only inside the limits below (never without a limit), at most one change per value and '
                'hour, each logged and undoable. Factory off.')),
    _port_int('parm_timing_auto_txd_min', 'ax25.timer',
              ('TXD (RTT): kleinster Wert automatisch', 'TXD (RTT): lowest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), 'ms'),
    _port_int('parm_timing_auto_txd_max', 'ax25.timer',
              ('TXD (RTT): größter Wert automatisch', 'TXD (RTT): highest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), 'ms'),
    _port_int('parm_timing_auto_t1_min_min', 'ax25.timer',
              ('T1 mindestens: kleinster Wert automatisch', 'T1 at least: lowest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), 'ms'),
    _port_int('parm_timing_auto_t1_min_max', 'ax25.timer',
              ('T1 mindestens: größter Wert automatisch', 'T1 at least: highest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), 'ms'),
    _port_int('parm_timing_auto_maxframe_min', 'ax25.timer',
              ('Maxframe: kleinster Wert automatisch', 'Maxframe: lowest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), ''),
    _port_int('parm_timing_auto_maxframe_max', 'ax25.timer',
              ('Maxframe: größter Wert automatisch', 'Maxframe: highest automatic value'),
              ('Grenze der Automatik für diesen Wert. -1 = keine Grenze: dann ändert die Automatik ihn nie. '
               'Ab Werk -1.',
               'Limit of the automatic for this value. -1 = no limit: then the automatic never changes it. '
               'Factory -1.'), ''),
    # RNR channel courtesy (R43, doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 5.7): port values = defaults of its links
    _port_bool('parm_rnr_courtesy', 'ax25.courtesy', ('RNR-Höflichkeit', 'RNR courtesy'),
               ('Hört PoPT fremden Verkehr auf dem Kanal, bittet es die Gegenstation mit RNR, eine Weile nicht zu '
                'senden; danach RR. Eigenes Senden bleibt unberührt. Nicht bei DAMA, AXIP oder Vollduplex. Ab Werk '
                'aus. Mit TNN, TheNet, BPQ oder einem alten TNC als Gegenstation nicht getestet: bricht die '
                'Verbindung ab, die Obergrenze senken.',
                'When PoPT hears foreign traffic on the channel, it asks the peer with RNR not to send for a while; '
                'then RR. Our own sending is untouched. Not with DAMA, AXIP or full duplex. Off by default. Not '
                'tested with TNN, TheNet, BPQ or an old TNC as peer: if links drop, lower the upper limit.')),
    _port_int('parm_rnr_courtesy_hold_s', 'ax25.courtesy', ('Haltezeit', 'Hold time'),
              ('So lange nach dem letzten fremden Frame bleibt die Gegenstation angehalten. 2 bis 120 s.',
               'The peer stays held this long after the last foreign frame. 2 to 120 s.'), 's'),
    _port_int('parm_rnr_courtesy_max_s', 'ax25.courtesy', ('Obergrenze', 'Upper limit'),
              ('Höchstens so lange am Stück RNR, auch wenn fremder Verkehr weitergeht. 0 = Höflichkeit aus. '
               '0 bis 600 s.',
               'At most this long RNR in a row, also while foreign traffic goes on. 0 = courtesy off. 0 to 600 s.'),
              's'),
    _port_int('parm_rnr_courtesy_rr_min_s', 'ax25.courtesy', ('RR-Pause', 'RR pause'),
              ('Nach der Obergrenze so lange keine Höflichkeit, damit die Gegenstation nicht auflegt. 5 bis 120 s.',
               'After the upper limit no courtesy for this long, so the peer does not drop the link. 5 to 120 s.'),
              's'),
    _port_int('parm_rnr_courtesy_active_s', 'ax25.courtesy', ('Gegenstation aktiv', 'Peer active'),
              ('Nur wenn die Gegenstation in dieser Zeit ein I-Frame gesendet hat. 5 bis 300 s.',
               'Only when the peer sent an I frame within this time. 5 to 300 s.'), 's'),
    _port_bool('parm_rnr_courtesy_ui', 'ax25.courtesy', ('UI-Frames zählen', 'UI frames count'),
               ('Baken, APRS und andere UI-Frames gelten als fremder Verkehr. Ab Werk aus: Messungen zeigten, dass die '
                'Höflichkeit dann mehr Sendezeit kostet, als sie spart.',
                'Beacons, APRS and other UI frames count as foreign traffic. Off by default: measurements showed that '
                'the courtesy then costs more air time than it saves.')),
    _port_bool('parm_rnr_courtesy_own', 'ax25.courtesy', ('Eigene Verbindungen zählen', 'Own links count'),
               ('Frames anderer eigener Verbindungen gelten als fremder Verkehr. Ab Werk aus: zwei höfliche '
                'Verbindungen bremsen sich sonst abwechselnd.',
                'Frames of our own other links count as foreign traffic. Off by default: two courteous links '
                'would pause each other in turn.')),
    _port_int('parm_T2', 'ax25.timer', ('T2 (Antwortverzögerung)', 'T2 (response delay)'), (), 'ms'),
    _port_bool('parm_T2_auto', 'ax25.timer', ('T2 automatisch', 'T2 automatic'),
               ('T2 aus Baudrate, PacLen, TXD, Tail und Slot berechnen (Funk: Luftzeit eines vollen Frames plus Reserve '
                'für die Tastung der Gegenstelle; steigt je Verbindung, wenn ein Frame desselben Bursts zu spät kommt).',
                'Compute T2 from baud rate, PacLen, TXD, tail and slot (radio: air time of one full frame plus a reserve '
                'for the keying of the peer; rises per link when a frame of the same burst comes late).')),
    _port_bool('parm_T2_learn', 'ax25.timer', ('T2 lernen', 'Learn T2'),
               ('Ab Werk aus. An: Wiederholt die Gegenstelle ein I-Frame, bevor unser T2 abgelaufen ist (ihr T1 ist '
                'kürzer als unser T2), senkt PoPT T2 dieser Verbindung auf den halben Wiederholabstand (mindestens '
                '10 ms). Ändert nur die eigene Antwortzeit. Gegenstellen mit langem T1 merken nichts.',
                'Off by default. On: if the peer repeats an I frame before our T2 ran out (its T1 is shorter than our '
                'T2), PoPT lowers T2 of that link to half the repeat interval (at least 10 ms). Only our own answer '
                'time changes. Peers with a long T1 notice nothing.')),
    P(_PORT + 'parm_rx_wait_bypass', 'ax25.timer', ('Antwort vor Ende der Wartezeit', 'Answer before the wait ends'),
      ('Nach jedem Empfang wartet PoPT TXD, bevor es sendet (eigener Kanalschutz). aus (ab Werk): alles wartet. '
       'Poll: die Antwort auf einen Poll der Gegenstelle (RR/RNR/REJ mit F) geht sofort. Quittung: dazu jede fällige '
       'Quittung (RR/RNR nach T2). I-Frames, UI, Digi und RX-Echo warten immer. Nicht mit DAMA. Auf Simplex-Funk '
       'wird ein dritter Sender, der gerade sendet, nicht geschützt: für Kabel, Pty, AXIP und schnelle Strecken.',
       'After each reception PoPT waits TXD before it sends (own channel guard). off (default): everything waits. '
       'poll: the answer to a poll of the peer (RR/RNR/REJ with F) goes at once. ack: also every due ack (RR/RNR '
       'after T2). I frames, UI, digi and RX echo always wait. Not with DAMA. On a simplex radio channel a third '
       'station that is sending is not guarded: for cable, pty, AXIP and fast links.'),
      'choice', choices=tuple((mode, _RX_WAIT_BYPASS_NAMES[mode]) for mode in RX_WAIT_BYPASS_MODES),
      restart=True, protect='access_port', owner=_OWNER),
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
    # B25 (R82, P39 G2): line format and flow control; factory 8 N 1 without RTS/CTS as before
    P(_PORT + 'parm_serial_bytesize', 'ax25.serial', ('Datenbits', 'Data bits'),
      ('Ab Werk 8. Nur ändern, wenn der TNC ein anderes Format verlangt.',
       'Default 8. Change only if the TNC needs another format.'),
      'choice', choices=tuple((n, (str(n), str(n))) for n in SERIAL_BYTESIZES), restart=True,
      protect='access_port', owner=_OWNER),
    P(_PORT + 'parm_serial_parity', 'ax25.serial', ('Parität', 'Parity'),
      ('Ab Werk N (keine).', 'Default N (none).'),
      'choice', choices=tuple((p, (p, p)) for p in SERIAL_PARITIES), restart=True, protect='access_port',
      owner=_OWNER),
    P(_PORT + 'parm_serial_stopbits', 'ax25.serial', ('Stoppbits', 'Stop bits'),
      ('Ab Werk 1.', 'Default 1.'),
      'choice', choices=tuple((b, (b, b)) for b in SERIAL_STOPBITS), restart=True, protect='access_port',
      owner=_OWNER),
    _port_bool('parm_serial_rtscts', 'ax25.serial', ('RTS/CTS', 'RTS/CTS'),
               ('Hardware-Flusskontrolle. Ab Werk aus (wie bisher).',
                'Hardware flow control. Off by default (as before).')),
    _port_int('parm_serial_write_timeout', 'ax25.serial', ('Schreib-Timeout', 'Write timeout'),
              ('So lange darf ein Schreiben zum TNC hängen, dann gilt das Gerät als weg. 0 (ab Werk): aus der '
               'Baudrate berechnet, mindestens 3 s.',
               'How long a write to the TNC may block before the device counts as lost. 0 (default): computed '
               'from the baud rate, at least 3 s.'), 's'),
    # == AXIP
    # parm_axip_fail gone (R43 gap audit, KOORDINATION>AX25-60): no code ever read it; reachability is parm_axip_watch
    _port_bool('parm_axip_watch', 'ax25.axip', ('AXIP-Erreichbarkeit prüfen', 'Check AXIP reachability'),
               ('Ab Werk an. Warnt (gedrosselt, je Gegenstelle einmal pro Stunde), wenn der UDP-Port einer '
                'Gegenstelle zu ist (ICMP), ihr Quellport ständig wechselt (NAT) oder sie nur kurz nach eigenem Senden '
                'erreichbar ist (Firewall). Fehlende Frames allein lösen nichts aus.',
                'On by default. Warns (throttled, once per peer and hour) when the UDP port of a peer is closed '
                '(ICMP), its source port keeps changing (NAT) or it is only reachable shortly after its own '
                'transmission (firewall). Missing frames alone trigger nothing.')),
    _port_bool('parm_axip_watch_block', 'ax25.axip',
               ('AXIP-Sperre bei nur selbst sendender Gegenstelle', 'AXIP block for a peer that only sends itself'),
               ('Ab Werk aus. Ist eine Gegenstelle so lange nur kurz nach ihrer eigenen Sendung erreichbar (Firewall/NAT '
                'zu, siehe AXIP-Erreichbarkeit prüfen), sendet der Port an sie nur noch kurz nach einem Frame von ihr; '
                'Connect-Versuche, Baken und Rundsprüche ins Leere werden verworfen und gezählt. Eingehendes wird nie '
                'gesperrt, ICMP allein sperrt nie.',
                'Off by default. If a peer stays reachable only shortly after its own transmission for that long '
                '(firewall/NAT closed, see Check AXIP reachability), the port sends to it only shortly after a frame '
                'from it; connect attempts, beacons and broadcasts into the void are dropped and counted. Incoming '
                'frames are never blocked, ICMP alone never blocks.')),
    _port_int('parm_axip_block_after', 'ax25.axip', ('AXIP-Sperre nach', 'AXIP block after'),
              ('So lange muss der Befund ohne Unterbrechung bestehen, bevor gesperrt wird (ab Werk 30 min).',
               'The finding must last this long without a break before the block (default 30 min).'), unit='min'),
    _port_int('parm_axip_block_for', 'ax25.axip', ('AXIP-Sperre Dauer', 'AXIP block duration'),
              ('So lange dauert eine Sperre höchstens (ab Werk 60 min); sie endet früher, wenn die Gegenstelle '
               'wieder auf unseren Ruf antwortet.',
               'A block lasts at most this long (default 60 min); it ends earlier when the peer answers our call '
               'again.'), unit='min'),
    _port_int('parm_axip_block_answer_s', 'ax25.axip', ('AXIP-Sperre Antwortfenster', 'AXIP block answer window'),
              ('Während einer Sperre gehen Frames an die Gegenstelle so lange nach einem Frame von ihr noch raus '
               '(ab Werk 30 s), damit Antworten durch ihr NAT-Fenster kommen.',
               'During a block frames to the peer still go out this long after a frame from it (default 30 s), so '
               'answers get through its NAT window.'), unit='s'),
    _port_int('parm_axip_i_dupe_s', 'ax25.axip', ('AXIP I-Frame-Duplikate', 'AXIP I-frame duplicates'),
              ('Eine Kopie eines I-Frames oder SABM, die von derselben Adresse binnen dieser Zeit noch einmal kommt, '
               'wird verworfen (verspätete IP-Duplikate würden nach dem Umlauf der Folgenummern als neue Daten '
               'genommen). 0 = aus (ab Werk), sinnvoll 10 s.',
               'A copy of an I frame or SABM that comes again from the same address within this time is dropped (late '
               'IP copies would be taken as new data once the sequence numbers have wrapped). 0 = off (default), '
               'useful 10 s.'),
              's'),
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
               'Wert kürzt sie (5 = höchstens 5 s). Ab Werk 30.',
               'Longest wait between two attempts. The pauses grow 1, 2, 5, 10, 30 s; a smaller value cuts them '
               '(5 = at most 5 s). Default 30.'), 's'),
    _port_int('parm_tcp_connect_timeout', 'ax25.device', ('Verbindungsaufbau', 'Connect timeout'),
              ('Nur KISS-TCP, AGWPE-TCP und Dire Wolf: so lange wartet PoPT, bis die TCP-Verbindung zum Server '
               'steht. Ab Werk 3 s (bis R78 fest 0,2 s). Mehr bei einem langsamen Server oder einer VPN-Strecke. '
               'Gilt ab dem nächsten Öffnen des Ports.',
               'KISS TCP, AGWPE TCP and Dire Wolf only: how long PoPT waits for the TCP connection to the server. '
               'Default 3 s (fixed 0.2 s up to R78). More for a slow server or a VPN link. Takes effect when the '
               'port opens next.'), 's'),
    _port_int('parm_tcp_send_timeout', 'ax25.device', ('Sende-Timeout', 'Send timeout'),
              ('Nur KISS-TCP: so lange darf ein Senden zum Server hängen, dann gilt die Verbindung als weg. '
               'Ab Werk 200 ms (wie bisher).',
               'KISS TCP only: how long a send to the server may block before the link counts as lost. '
               'Default 200 ms (as before).'), 'ms'),
    _port_int('parm_kiss_banner_wait', 'ax25.device', ('Warten auf TNC-Meldung', 'Wait for the TNC banner'),
              ('Nur KISS seriell: so lange wartet PoPT nach dem Öffnen auf die Meldung des TNC. Ab Werk 1000 ms.',
               'KISS serial only: how long PoPT waits for the TNC banner after the open. Default 1000 ms.'), 'ms'),
    _port_int('parm_kiss_close_wait', 'ax25.device', ('Warten beim Schließen', 'Wait at close'),
              ('Nur KISS seriell: Wartezeit um den KISS-Endebefehl beim Schließen (halb davor, halb danach). '
               'Ab Werk 2000 ms.',
               'KISS serial only: wait around the KISS end command at close (half before, half after). '
               'Default 2000 ms.'), 'ms'),
    # == AX.25 kernel port (G5, ax25/ax25_ports/ax25Port_AX25Kernel.py)
    P(_PORT + 'parm_kernel_outgoing', 'ax25.device', ('Fremde Sendungen (Kernel)', 'Foreign frames (kernel)'),
      ('Nur AX.25-Kernel-Port: was andere Programme auf dem Interface senden (z. B. beacon). Monitor (ab Werk): '
       'nur im Monitor zeigen. Ignorieren: gar nicht zeigen. Empfang: wie bis R37 als Empfang behandeln.',
       'AX.25 kernel port only: what other programs send on the interface (e.g. beacon). Monitor (default): '
       'show it in the monitor only. Ignore: do not show it. Reception: treat it as received, as up to R37.'),
      'choice', choices=tuple((mode, _KERNEL_OUT_NAMES[mode]) for mode in KERNEL_OUTGOING_MODES), restart=True,
      protect='access_port', owner=_OWNER),
    # == TNC probe at open (PRIO 45a, KISS serial, ax25/ax25_ports/tnc_probe.py)
    _port_bool('parm_tnc_probe', 'ax25.tnc', ('TNC beim Öffnen prüfen', 'Probe the TNC when opening'),
               ('Ab Werk aus. An: PoPT fragt beim Öffnen, in welchem Modus der TNC steht und welche Firmware er hat '
                '(TheFirmware, TAPR-artig), und zeigt das Ergebnis. Die Probe sendet erst ^C ^C ^C mit Pausen '
                '(Kommandomodus), nie eine leere Zeile; der TNC sendet dabei nichts auf Funk. Für TNCs mit '
                'Werkseinstellungen. Nicht erkannt: ein TNC im WA8DED-Hostmode. Das Öffnen dauert etwa 4 s länger.',
                'Off by default. On: when the port opens PoPT asks which mode the TNC is in and which firmware it '
                'has (TheFirmware, TAPR-like) and shows the result. The probe first sends ^C ^C ^C with pauses '
                '(command mode), never an empty line; the TNC sends nothing on the air. For TNCs with factory '
                'settings. Not recognised: a TNC in WA8DED host mode. Opening takes about 4 s longer.')),
    _port_bool('parm_tnc_probe_kiss_exit', 'ax25.tnc', ('Version auch im KISS-Modus', 'Version also in KISS mode'),
               ('Ab Werk aus. Nur mit der Prüfung: antwortet der TNC nicht (KISS), holt PoPT ihn mit C0 FF C0 kurz '
                'aus KISS, liest die Version und schaltet ihn auf dem Weg der Firmware zurück (TF: ESC @K, '
                'TAPR-artig: RESTART). Klappt das nicht, steht eine Warnung im Log. Reine KISS-Geräte bleiben '
                'unberührt. PoPT speichert dabei nichts im TNC.',
                'Off by default. Only with the probe: if the TNC does not answer (KISS), PoPT takes it out of KISS '
                'with C0 FF C0 for a moment, reads the version and switches it back the firmware\'s way (TF: ESC '
                '@K, TAPR-like: RESTART). If that fails, a warning is logged. KISS-only devices are not touched. '
                'PoPT stores nothing in the TNC.')),
    _port_bool('parm_tnc_auto_kiss', 'ax25.tnc', ('TNC automatisch in KISS', 'Switch the TNC to KISS'),
               ('Ab Werk aus. Nur mit der Prüfung: steht der TNC im Kommando- oder Terminalmodus, schaltet PoPT ihn '
                'in KISS und prüft das. TheFirmware: ESC @K (der TNC merkt sich das nicht). TAPR-artig: KISS ON und '
                'RESTART, das merkt sich der TNC auch nach dem Ausschalten: nur mit der Zustimmung unten.',
                'Off by default. Only with the probe: if the TNC is in command or terminal mode, PoPT switches it to '
                'KISS and checks it. TheFirmware: ESC @K (not kept by the TNC). TAPR-like: KISS ON and RESTART, '
                'which the TNC keeps after a power-off: only with the consent below.')),
    _port_bool('parm_tnc_store_ok', 'ax25.tnc', ('Dauerhafte TNC-Befehle erlaubt', 'Stored TNC commands allowed'),
               ('Ab Werk aus. Zustimmung für diesen Port: PoPT darf Befehle senden, die der TNC dauerhaft speichert '
                '(KISS ON). Danach startet der TNC auch ohne PoPT in KISS; zurück mit KISS OFF im Terminal. '
                'Ausschalten nimmt die Zustimmung zurück.',
                'Off by default. Consent for this port: PoPT may send commands the TNC stores (KISS ON). Then the '
                'TNC also starts in KISS without PoPT; back with KISS OFF in a terminal. Switching it off takes the '
                'consent back.')),
    # == EAX.25 (ax25/ax25_l3/eax_config.py, PLAN_PROTOKOLL P3)
    P(_PORT + 'parm_eax_mode', 'ax25.eax', ('EAX.25', 'EAX.25'),
      ('Modulo 128 (SABME). nie: SABME wird mit DM abgelehnt. nur wenn Gegenstelle (ab Werk): SABME wird '
       'angenommen, PoPT ruft selbst mit SABM. bevorzugt: PoPT ruft mit SABME und fällt auf SABM zurück. nur EAX: '
       'PoPT ruft nur mit SABME. Ein ankommendes SABM wird immer angenommen. Auf einem DAMA-Master-Port gilt '
       'immer „nie“.',
       'Modulo 128 (SABME). never: SABME is refused with DM. only if the peer starts (default): SABME is '
       'accepted, PoPT calls with SABM. preferred: PoPT calls with SABME and falls back to SABM. EAX only: '
       'PoPT calls with SABME only. An incoming SABM is always accepted. On a DAMA master port "never" '
       'applies.'),
      'choice', choices=tuple((mode, _EAX_NAMES[mode]) for mode in EAX_MODES), restart=True,
      protect='access_port', owner=_OWNER),
    _port_num('parm_eax_maxframe', 'ax25.eax', ('MaxFrame EAX (k)', 'MaxFrame EAX (k)'),
              ('Unbestätigte I-Frames je Verbindung bei Modulo 128. Ab Werk 32.',
               'Unacknowledged I frames per link at modulo 128. Default 32.'), '', _eax_limits('parm_eax_maxframe')),
    _port_num('parm_eax_fallback_tries', 'ax25.eax', ('SABME-Versuche', 'SABME tries'),
              ('Bei „bevorzugt“: so viele SABME (je T1), bevor PoPT mit SABM ruft. Ab Werk 2.',
               'With "preferred": this many SABME (one T1 each) before PoPT calls with SABM. Default 2.'), '',
              _eax_limits('parm_eax_fallback_tries')),
    _port_bool('parm_eax_dm_fallback', 'ax25.eax', ('Bei DM sofort SABM', 'SABM at once on DM'),
               ('Bei „bevorzugt“: Antwortet die Gegenstelle auf SABME mit DM, ruft PoPT sofort mit SABM. Ab Werk an.',
                'With "preferred": if the peer answers SABME with DM, PoPT calls with SABM at once. On by '
                'default.')),
    _port_num('parm_eax_burst_max_s', 'ax25.eax', ('Längster I-Frame-Block', 'Longest I frame block'),
              ('Längste Sendezeit eines Blocks von I-Frames am Stück. Ab Werk 10 s.',
               'Longest air time of one block of I frames. Default 10 s.'), 's', _eax_limits('parm_eax_burst_max_s')),
    _port_num('parm_eax_xid_answer_s', 'ax25.eax', ('XID-Antwort je Station', 'XID answer per station'),
              ('Fragt eine Station vor dem Verbindungsaufbau per XID nach unseren Werten, antwortet PoPT ihr '
               'höchstens einmal in dieser Zeit. Weitere XID bleiben bis dahin unbeantwortet, die Station ruft dann '
               'mit SABM. 0 = jedes XID beantworten. Ab Werk 60 s.',
               'If a station asks for our values with XID before the link, PoPT answers it at most once in this '
               'time. Further XID stay unanswered until then and the station calls with SABM. 0 = answer every '
               'XID. Default 60 s.'), 's', _eax_limits('parm_eax_xid_answer_s')),
    _port_bool('parm_eax_xid', 'ax25.eax', ('XID senden', 'Send XID'),
               ('Vor dem eigenen SABME die eigenen Werte per XID melden (Reihenfolge nach AX.25 2.2), nie auf einem '
                'bestehenden Link. Ab Werk aus: TNN und andere AX.25-2.0-Knoten antworten nicht (dann bis zu drei '
                'Versuche, so lange wartet der Verbindungsaufbau) oder lehnen mit DM/FRMR ab. PoPT ruft dann ohne XID '
                'und schickt dieser Station kein XID mehr.',
                'Report our values with XID before our SABME (AX.25 2.2 order), never on an established link. Off by '
                'default: TNN and other AX.25 2.0 nodes do not answer (then up to three tries, the connect waits that '
                'long) or refuse with DM/FRMR. PoPT then calls without XID and sends that station no XID again.')),
    # == DAMA slave (ax25/ax25_ports/dama_slave.py, PLAN_PROTOKOLL P7)
    P(_PORT + 'parm_dama_slave_mode', 'ax25.dama_slave', ('DAMA-Slave', 'DAMA slave'),
      ('aus (ab Werk): normales CSMA. feste Master: nur die eingetragenen Master gelten. automatisch: ein Master '
       'gilt, wenn er genug DAMA-Frames sendet und uns geantwortet hat. Mit Master sendet PoPT nur, wenn er '
       'pollt.',
       'off (default): normal CSMA. fixed masters: only the listed masters count. automatic: a master counts '
       'when it sends enough DAMA frames and has answered us. With a master PoPT sends only when polled.'),
      'choice', choices=tuple((mode, _DAMA_SLAVE_NAMES[mode]) for mode in DAMA_SLAVE_MODES),
      restart=True, protect='access_port', owner=_OWNER),
    P(_PORT + 'parm_dama_masters', 'ax25.dama_slave', ('DAMA-Master', 'DAMA masters'),
      ('Rufzeichen mit SSID, der erste ist der bevorzugte.', 'Calls with SSID, the first is preferred.'),
      'list', item_type='call', restart=True, protect='access_port', owner=_OWNER),
    _port_num('parm_dama_min_frames', 'ax25.dama_slave', ('Mindestzahl Frames', 'Minimum frames'),
              ('So viele DAMA-Frames muss ein Master im Zeitfenster senden. Ab Werk 3.',
               'A master must send this many DAMA frames within the window. Default 3.'), '',
              DAMA_SLAVE_RANGES['dama_min_frames']),
    _port_num('parm_dama_window_s', 'ax25.dama_slave', ('Zeitfenster', 'Window'),
              ('Zeitfenster für die Mindestzahl Frames. Ab Werk 60 s.', 'Window for the minimum frames. Default 60 s.'),
              's', DAMA_SLAVE_RANGES['dama_window_s']),
    _port_num('parm_dama_lost_s', 'ax25.dama_slave', ('Master verloren nach', 'Master lost after'),
              ('So lange kein Frame vom Master: zurück zu CSMA oder zum nächsten Master. Ab Werk 120 s.',
               'No frame from the master for this long: back to CSMA or to the next master. Default 120 s.'),
              's', DAMA_SLAVE_RANGES['dama_lost_s']),
    _port_num('parm_dama_back_s', 'ax25.dama_slave', ('Zurück zum bevorzugten nach', 'Back to preferred after'),
              ('Nach dieser Zeit wechselt PoPT zurück zu einem weiter vorn eingetragenen Master. Ab Werk 300 s.',
               'After this time PoPT goes back to a master listed further up. Default 300 s.'),
              's', DAMA_SLAVE_RANGES['dama_back_s']),
    _port_num('parm_dama_max_km', 'ax25.dama_slave', ('Master höchstens entfernt', 'Master at most away'),
              ('Ein Master gilt nur bis zu dieser Entfernung (eigener Locator zum Locator des Masters aus der '
               'Benutzerdatenbank). 0 = keine Grenze (ab Werk).',
               'A master counts only up to this distance (own locator to the master\'s locator from the user '
               'database). 0 = no limit (default).'),
              'km', DAMA_SLAVE_MAX_KM_RANGE),
    _port_bool('parm_dama_unknown_ok', 'ax25.dama_slave', ('Master ohne Locator', 'Master without locator'),
               ('An (ab Werk): ein Master ohne bekannte Entfernung gilt. Aus: nur mit Locator und innerhalb der '
                'Entfernung.',
                'On (default): a master with an unknown distance counts. Off: only with a locator and within the '
                'distance.')),
    # == DAMA master (ax25/ax25_ports/dama_master.py, PLAN_PROTOKOLL P11)
    _port_bool('parm_dama_master', 'ax25.dama_master', ('DAMA-Master', 'DAMA master'),
               ('Ab Werk aus. An: PoPT steuert als Master, wann die Stationen auf diesem Kanal senden dürfen. Nur '
                'mit Einverständnis der Nutzer des Kanals. Ein eingeschalteter DAMA-Slave hat Vorrang. EAX.25 ist '
                'auf dem Port dann aus.',
                'Off by default. On: PoPT as master decides when the stations on this channel may send. Only with '
                'the consent of the users of the channel. A DAMA slave mode that is on wins. EAX.25 is off on the '
                'port then.')),
    _port_num('parm_dama_tout_s', 'ax25.dama_master', ('Pause nach Poll', 'Pause after poll'),
              ('Stille nach einem Poll, bevor der nächste Nutzer dran ist. Ab Werk 1 s.',
               'Silence after a poll before the next user. Default 1 s.'), 's', DAMA_MASTER_RANGES['dama_tout_s']),
    _port_num('parm_dama_max_prio', 'ax25.dama_master', ('Längster Poll-Abstand', 'Longest poll interval'),
              ('Längster Abstand zwischen zwei Polls eines Nutzers ohne Daten. Ab Werk 15 s.',
               'Longest interval between two polls of a user without data. Default 15 s.'), 's',
              DAMA_MASTER_RANGES['dama_max_prio']),
    _port_num('parm_dama_idle_after_s', 'ax25.dama_master', ('Ruhend nach', 'Idle after'),
              ('So lange keine Daten in beide Richtungen: der Nutzer gilt als ruhend. Ab Werk 600 s.',
               'No data both ways for this long: the user counts as idle. Default 600 s.'), 's',
              DAMA_MASTER_RANGES['dama_idle_after_s']),
    _port_num('parm_dama_idle_poll_s', 'ax25.dama_master', ('Poll-Abstand ruhend', 'Poll interval idle'),
              ('Ruhende Nutzer werden nur so oft gepollt. Ab Werk 60 s.', 'Idle users are polled only this often. '
               'Default 60 s.'), 's', DAMA_MASTER_RANGES['dama_idle_poll_s']),
    _port_num('parm_dama_pause_every_s', 'ax25.dama_master', ('Connect-Pause alle', 'Connect pause every'),
              ('So oft eine stille Pause für neue Verbindungen. 0 = keine. Ab Werk 30 s.',
               'This often a silent pause for new connects. 0 = none. Default 30 s.'), 's',
              DAMA_MASTER_RANGES['dama_pause_every_s']),
    _port_num('parm_dama_n2', 'ax25.dama_master', ('Polls ohne Antwort', 'Polls without answer'),
              ('So viele Polls ohne Antwort, dann wird die Verbindung getrennt. Ab Werk 10.',
               'This many polls without an answer, then the link is dropped. Default 10.'), '',
              DAMA_MASTER_RANGES['dama_n2']),
    _port_num('parm_dama_max_poll_violations', 'ax25.dama_master', ('Eigenmächtiges Senden', 'Unpolled sending'),
              ('Nutzer, die ohne Poll senden: nach so vielen Verstößen trennen. 0 = nur zählen (ab Werk).',
               'Users sending without a poll: drop after this many. 0 = only count (default).'), '',
              DAMA_MASTER_RANGES['dama_max_poll_violations']),
    _port_bool('parm_dama_mc_rotation', 'ax25.dama_master', ('Eine Verbindung je Station und Runde',
                                                             'One link per station and round'),
               ('Hat eine Station mehrere Verbindungen, kommt je Runde nur eine dran. Ab Werk an.',
                'If a station has several links, only one gets a turn per round. On by default.')),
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
