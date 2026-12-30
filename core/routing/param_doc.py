"""
Parameter reference of the router (PRIO 40): ONE source for the manual chapter, the GUI tooltips
and the config schema texts (cfg/schema/routing.py). Tk-free, no gui.* import.

DOC: key -> Doc. A key is the path below the config key 'routing' ('params.min_quality',
'links.*.typ', 'bridge.netrom.inp'); '*' stands for one entry of a table (link, port, route).
Texts are (DE, EN). Range and default are NOT stored here: range() reads the limit tables of
the routing modules, default() the factory config (getNew_* / normalize_*), so nothing is kept
twice. origin: the TheNetNode name with its source, else 'PoPT'. OTHERS: the matching name in
BPQ and XRouter, assigned in own words from their public documentation (OTHER_SOURCES), only
where it clearly is the same thing; '–' where there is none (KOORDINATION, PRIO 40 F2).

Manual:  python3 -m core.routing.param_doc --md de     (prints Markdown, writes nothing)
CLI:     cli_help() for 'PARMS ? <nr|name>', same texts as tooltip(), at most CLI_WIDTH columns.
"""
from __future__ import annotations

import textwrap

from core.routing.bridge import CLASSES
from core.routing.config import (AUTO_LIMITS, REACH_LIMITS, AXIP_SHARE_LIMITS, CTEXT_HOLD_MAX, FLAP_DAMP_LIMITS, STABILITY_LIMITS, BEACON_LIMITS, CHECK_LIMITS, getNew_link_cfg, getNew_routing_cfg,
                                 normalize_routing_cfg)
from core.routing.constants import PARAM_LIMITS
from core.routing.debug_const import CATEGORIES, DEBUG_LIMITS
from core.routing.ip.ip_config import LIMITS_RANGE
from core.routing.param_doc_tr import TR

DE, EN = 0, 1
POPT = 'PoPT'


class Doc:
    __slots__ = ('group', 'name', 'short', 'text', 'effect', 'advice', 'unit', 'origin', 'cli', 'gui', 'rng')

    def __init__(self, group, name, short, text, effect=('', ''), advice=('', ''), unit='', origin=POPT,
                 cli='', gui=('', ''), rng=None):
        self.group, self.name, self.short, self.text = group, tuple(name), tuple(short), tuple(text)
        self.effect, self.advice, self.unit, self.origin = tuple(effect), tuple(advice), unit, origin
        self.cli, self.gui, self.rng = cli, tuple(gui), rng


# group -> (title DE, title EN, intro DE, intro EN); order = order in the manual
GROUPS = {
    'node': ('Node', 'Node',
             'Rufzeichen und Alias, unter denen PoPT als Netzknoten auftritt, und der Hauptschalter.',
             'Call and alias PoPT uses as a network node, and the main switch.'),
    'l3': ('Ebene 3: Ziele und Rundsprüche', 'Layer 3: destinations and broadcasts',
           'Wie PoPT Ziele aus den Meldungen der Nachbarn übernimmt und wie oft es selbst meldet. Diese Werte '
           'bestimmen den größten Teil der Routing-Last auf dem Funkkanal.',
           'How PoPT takes destinations from the reports of its neighbours and how often it reports itself. '
           'These values cause most of the routing load on the radio channel.'),
    'l4': ('Ebene 4: Verbindungen über das Netz (Circuits)', 'Layer 4: connections through the network (circuits)',
           'Ende-zu-Ende-Verbindungen von Benutzern über NET/ROM. Die Timer rechnet PoPT wie TheNetNode aus der '
           'gemessenen Laufzeit (SRTT) mal einem Faktor.',
           'End-to-end connections of users over NET/ROM. PoPT computes the timers like TheNetNode: measured '
           'round trip time (SRTT) times a factor.'),
    'links': ('Links (Nachbarn)', 'Links (neighbours)',
              'Je Eintrag ein Nachbar, mit dem PoPT Routing-Informationen austauscht. Der Typ legt das Protokoll fest.',
              'One entry per neighbour PoPT exchanges routing information with. The type selects the protocol.'),
    'local': ('Lokale Stationen', 'Local stations',
              'Stationen ohne Routing-Protokoll (z. B. eine BBS oder eigene PoPT-Stationen), die als Ziel im Netz '
              'erscheinen sollen.',
              'Stations without a routing protocol (e.g. a BBS or own PoPT stations) that shall appear as a '
              'destination in the network.'),
    'bridge': ('Export zwischen Netzarten', 'Export between network types',
               'Ob Ziele, die über eine Netzart gelernt wurden, an Nachbarn einer anderen Netzart gemeldet werden.',
               'Whether destinations learned over one network type are reported to neighbours of another type.'),
    'auto': ('Autorouting', 'Autorouting',
             'Unbekannte Nachbarn werden zur Laufzeit als Link aufgenommen, wie TheNetNode PORT L4AUTO. Auto-Links '
             'stehen nicht in der Konfiguration. PoPT baut zu ihnen nie selbst eine dauerhafte Verbindung auf.',
             'Unknown neighbours are added as links at runtime, like TheNetNode PORT L4AUTO. Auto links are not '
             'stored in the config. PoPT never sets up a permanent connection to them on its own.'),
    'check': ('Wege-Prüfung', 'Route check',
              'PoPT beobachtet je Ziel und Nachbar, ob der Weg trägt, und kann tote Wege sperren. Aktive Prüfungen '
              'senden NRR-Frames und sind deshalb begrenzt; ab Werk ist nur das Beobachten an.',
              'PoPT watches per destination and neighbour whether the way works and can lock dead ways. Active '
              'checks send NRR frames and are therefore limited; out of the box only watching is on.'),
    'ip': ('IP über NET/ROM und AX.25', 'IP over NET/ROM and AX.25',
           'Eigene IP-Adresse, Routen und ARP wie bei TheNetNode, dazu optional ein TUN-Gerät zum Rechner. '
           'TNN 1.79 setzt zerlegte IP-Pakete nicht wieder zusammen. Auf Wegen zu TNN-Knoten deshalb eine MTU von '
           'höchstens 236 Byte einstellen (am TUN-Gerät des Rechners: ip link set popt0 mtu 236), damit kein Paket '
           'zerlegt werden muss.',
           'Own IP address, routes and ARP like TheNetNode, optionally a TUN device to the host. TNN 1.79 does not '
           'put fragmented IP packets back together. On paths to TNN nodes therefore set an MTU of at most 236 bytes '
           '(on the TUN device of the host: ip link set popt0 mtu 236), so that no packet has to be fragmented.'),
    'beacon': ('Status-Bake', 'Status beacon',
               'Die STATUS-Bake wie bei TheNetNode: Zahl der Verbindungen, Converse-Nutzer und Ziele, Laufzeit '
               'und die Nachbarn mit ihrer Laufzeit, als UI-Frame an „STATUS“.',
               'The STATUS beacon like TheNetNode: number of connections, converse users and destinations, '
               'uptime and the neighbours with their transport time, as a UI frame to "STATUS".'),
    'axip_share': ('Mehrere Knoten hinter einer AXIP-Adresse', 'Several nodes behind one AXIP address',
                   'Zwei Node-Programme, die sich dieselbe IP und denselben UDP-Port teilen, bekommen die Frames '
                   'abwechselnd und brechen ihre Links. PoPT erkennt das an den Rundsendungen, warnt und sperrt die '
                   'betroffenen Auto-Links mit Nachprüfung. Eine PoPT-Instanz mit Node und Box auf einer Adresse '
                   'zählt nicht: nur Nachbarn, die selbst Rundsendungen schicken.',
                   'Two node programs sharing one IP and one UDP port get the frames in turn and break their links. '
                   'PoPT detects it by the broadcasts, warns and locks the auto links concerned, with rechecks. A PoPT '
                   'instance with node and box on one address does not count: only neighbours that send broadcasts.'),
    'flap_damp': ('Wackelnde Links dämpfen', 'Damp wobbly links',
                  'Ein Link, der in kurzer Zeit immer wieder abbricht und wiederkommt, zählt danach eine Zeit lang '
                  'schlechter, damit Wege über stabilere Links gewählt werden. PoPT-Erweiterung, TNN kennt das '
                  'nicht; ab Werk aus.',
                  'A link that breaks and comes back again and again in a short time counts worse for a while '
                  'afterwards, so ways over steadier links are chosen. PoPT extension, TNN has none; off by default.'),
    'reach': ('Gegenrichtung (Nachweis)', 'Other direction (proof)',
              'Ein N-Link oder Auto-Link zählt erst, wenn er nachweist, dass er uns hört: seine NODES nennen uns '
              'mit uns als bestem Nachbarn, oder ein L2-Rahmen von ihm antwortet uns. Gegen Überreichweite '
              '(Tropo, Es, KW). Gemessene Links (I, T, F, L+) nie. PoPT-Erweiterung; ab Werk nur beobachten.',
              'An N- link or auto link counts only once it proves that it hears us: its NODES name us with us as '
              'best neighbour, or an L2 frame of it answers us. Against over-reach (tropo, Es, HF). Measured links '
              '(I, T, F, L+) never. PoPT extension; by default observe only.'),
    'stability': ('Netz-Stabilität', 'Network stability',
                  'Zählt verdächtige Werte je Nachbar (64-Bit-Spur, fast unmögliche Laufzeiten, große Sprünge) und '
                  'prüft jeden eigenen Eintrag vor dem Senden. Ein Nachbar kann die Zieltabelle nicht fluten. Ein '
                  'Verlust wirkt immer sofort. PoPT-Erweiterung, TNN kennt das nicht.',
                  'Counts suspect values per neighbour (64-bit trace, nearly impossible transport times, big jumps) '
                  'and checks every own entry before it is sent. One neighbour cannot flood the destination table. A '
                  'loss always acts at once. PoPT extension, TNN has none.'),
    'debug': ('Diagnose', 'Diagnostics',
              'Das Routing-Log data/logs/routing.log und das Debug-Paket für die Fehlersuche. Ändert nichts am Funk.',
              'The routing log data/logs/routing.log and the debug bundle for troubleshooting. No effect on the radio.'),
}

_P = ('Konfiguration › Parameter', 'Configuration › parameters')
_LINKDLG = ('Links › Link-Dialog', 'Links › link dialog')
_CHECK = ('Prüfung', 'Check')
_AUTO = ('Konfiguration › Autorouting', 'Configuration › autorouting')
_IP = ('IP', 'IP')
_DBG = ('Debug', 'Debug')
_NODE = ('Konfiguration › Node und Links', 'Configuration › node and links')
_BEACON = ('Konfiguration › Parameter › Status-Bake', 'Configuration › parameters › status beacon')
_SHARE = ('Konfiguration › AXIP-Adresse', 'Configuration › AXIP address')
_STAB_VAL = ('Konfiguration › Routen-Audit', 'Configuration › Route audit')     # R78 audit A8
_NBC = ('Konfiguration › Node und Links › Nachbar-Prüfung …', 'Configuration › node and links › neighbour check …')

DOC = {
    # ---------------------------------------------------------------- node
    'enabled': Doc(
        'node', ('Routing ein', 'Routing on'),
        ('Hauptschalter: PoPT arbeitet als NET/ROM-Knoten und sendet Rundsprüche.',
         'Main switch: PoPT works as a NET/ROM node and sends broadcasts.'),
        ('Eingeschaltet tauscht PoPT mit den Links Routing-Informationen aus, nimmt L4-Verbindungen an und meldet '
         'seine Ziele. Ohne gültiges Node-Rufzeichen bleibt das Routing trotzdem aus.',
         'When on, PoPT exchanges routing information with its links, accepts L4 connections and reports its '
         'destinations. Without a valid node call routing stays off anyway.'),
        ('Ein: NODES-Rundsprüche und Messframes auf allen Link-Ports.', 'On: NODES broadcasts and measuring frames '
         'on all link ports.'),
        ('Erst einschalten, wenn Links und Parameter stimmen.', 'Switch on only when links and parameters are right.'),
        cli='ROUTING ON|OFF', gui=_NODE),
    'node_call': Doc(
        'node', ('Node-Rufzeichen', 'Node call'),
        ('Rufzeichen des Knotens; muss eine PoPT-Station mit CLI-Typ NODE sein.',
         'Call of the node; must be a PoPT station with CLI type NODE.'),
        ('Unter diesem Rufzeichen ist PoPT im Netz bekannt. Leer bedeutet: die einzige Station mit CLI-Typ NODE; '
         'gibt es mehrere, muss eins gewählt werden.',
         'PoPT is known in the network under this call. Empty means: the only station with CLI type NODE; with '
         'several of them one must be chosen.'),
        origin='TheNetNode: Rufzeichen des Knotens / node call', gui=_NODE),
    'alias': Doc(
        'node', ('Node-Alias', 'Node alias'),
        ('Kurzname des Knotens im Netz, höchstens 6 Zeichen.', 'Short name of the node in the network, at most '
         '6 characters.'),
        ('Der Alias steht in jedem NODES-Rundspruch und in den Ziellisten der anderen Knoten. Leer = die ersten '
         '6 Zeichen des Rufzeichens ohne SSID. Ein Alias mit # am Anfang gilt in NET/ROM als versteckt.',
         'The alias is part of every NODES broadcast and of the destination lists of the other nodes. Empty = '
         'the first 6 characters of the call without SSID. An alias starting with # counts as hidden in NET/ROM.'),
        origin='TheNetNode ALIAS', cli='ROUTING ALIAS', gui=_NODE),

    # ---------------------------------------------------------------- layer 3
    'params.min_quality': Doc(
        'l3', ('Mindestqualität', 'Minimum quality'),
        ('Ziele mit dieser oder schlechterer Qualität werden weder übernommen noch gemeldet; 0 = NET/ROM-Rundsprüche aus.',
         'Destinations with this or a worse quality are neither taken over nor reported; 0 = NET/ROM broadcasts off.'),
        ('Gilt für NET/ROM-Rundsprüche (UI-NODES und TheNetNode-Meldungen): Einträge mit einer Qualität bis zu '
         'diesem Wert werden verworfen, und eigene Meldungen lassen solche Ziele weg. Bei 0 wertet PoPT empfangene '
         'UI-NODES gar nicht aus. Ein N--Nachbar ohne eigene Qualität bekommt diesen Wert.',
         'Applies to NET/ROM broadcasts (UI NODES and TheNetNode reports): entries with a quality up to this value '
         'are dropped, and own reports leave such destinations out. With 0 PoPT ignores received UI NODES '
         'completely. An N- neighbour without its own quality gets this value.'),
        ('Höher: weniger, aber bessere Ziele und kürzere Rundsprüche.', 'Higher: fewer but better destinations and '
         'shorter broadcasts.'),
        advice=(
            'Vorgabe 40 beibehalten; nur anheben, wenn die Zielliste über Funk zu lang wird.',
            'Keep the default 40; raise it only when the destination list over radio gets too long.'),
        unit='', origin='TheNetNode PARMS 17 Min-Quality (worqua)', cli='PARMS Min-Quality', gui=_P),
    'params.l3_max_lt': Doc(
        'l3', ('Höchste Hop-Zahl', 'Maximum hop count'),
        ('Ziele, die mehr Hops entfernt sind, werden abgemeldet bzw. nicht übernommen.',
         'Destinations more hops away are withdrawn or not taken over.'),
        ('Jede Route trägt einen Hop-Zähler (Laufzeit-Stufe). Ist er größer als dieser Wert, setzt PoPT die Route '
         'jede Minute auf Qualität 0; INP-Meldungen mit mehr Hops werden ungültig. Das begrenzt, wie weit sich '
         'Ziele durchs Netz verbreiten.',
         'Every route carries a hop counter. When it is greater than this value, PoPT sets the route to quality 0 '
         'every minute; INP reports with more hops become invalid. This limits how far destinations spread '
         'through the network.'),
        ('Kleiner: kleinere Ziellisten, entfernte Knoten fehlen.', 'Smaller: smaller destination lists, distant '
         'nodes are missing.'),
        ('Nicht als Last-Regler benutzen; die Vorgabe passt für die meisten Netze.', 'Do not use it to control load; '
         'the default suits most networks.'),
        origin='TheNetNode PARMS 18 L3-MaxLT (max_lt)', cli='PARMS L3-MaxLT', gui=_P),
    'params.infocast': Doc(
        'l3', ('Infocast-Intervall', 'Infocast interval'),
        ('Abstand der vollständigen Zielmeldungen an TheNetNode-Nachbarn (N+), in Schritten zu 10 s.',
         'Interval of the full destination reports to TheNetNode neighbours (N+), in steps of 10 s.'),
        ('Änderungen meldet PoPT sofort; zusätzlich geht nach Ablauf dieses Intervalls die ganze Zielliste an '
         'jeden N+-Nachbarn. Der Wert zählt in 10-Sekunden-Schritten: 60 sind 10 Minuten.',
         'Changes are reported at once; in addition the whole destination list goes to every N+ neighbour when '
         'this interval runs out. The value counts in steps of 10 seconds: 60 are 10 minutes.'),
        ('Kleiner: mehr Last auf den Links, Ziele schneller vollständig.', 'Smaller: more load on the links, '
         'destinations complete faster.'),
        advice=(
            'Vorgabe 60 (10 Minuten) beibehalten: Änderungen gehen ohnehin sofort hinaus.',
            'Keep the default 60 (10 minutes): changes go out at once anyway.'),
        unit='×10 s', origin='TheNetNode PARMS 19 Infocast (broint_i)', cli='PARMS Infocast', gui=_P),
    'params.broadcast': Doc(
        'l3', ('Broadcast-Intervall', 'Broadcast interval'),
        ('Abstand der NODES-Rundsprüche: bei N--Nachbarn in Minuten, bei N-Nachbarn in Schritten zu 10 s.',
         'Interval of the NODES broadcasts: minutes for N- neighbours, steps of 10 s for N neighbours.'),
        ('Für N--Nachbarn (TheNet) sendet PoPT alle so viele Minuten je Port einen UI-NODES-Rundspruch. '
         'Für Nachbarn vom Typ N zählt derselbe Wert in 10-Sekunden-Schritten bis zur nächsten vollen Meldung. '
         'INP- und N+-Nachbarn nutzen ihn nicht.',
         'For N- neighbours (TheNet) PoPT sends a UI NODES broadcast per port every that many minutes. For '
         'neighbours of type N the same value counts in steps of 10 seconds until the next full report. INP and '
         'N+ neighbours do not use it.'),
        ('UI-Rundsprüche belegen den Funkkanal für alle; kleiner Wert = mehr Last.', 'UI broadcasts take up the '
         'radio channel for everybody; small value = more load.'),
        advice=(
            'Auf Funkports mit N--Nachbarn lieber größer als kleiner (Vorgabe 30 Minuten).',
            'On radio ports with N- neighbours rather larger than smaller (default 30 minutes).'),
        unit='min / ×10 s', origin='TheNetNode PARMS 20 Broadcast (broint_ui), THENETMOD L4PARMS 4',
        cli='PARMS Broadcast, L4PARMS Broadcast', gui=_P),
    'params.lifetime': Doc(
        'l3', ('Lebensdauer eigener Frames', 'Lifetime of own frames'),
        ('Startwert des TTL-Zählers in eigenen L3-Frames.', 'Start value of the TTL counter in own L3 frames.'),
        ('Jeder Knoten zieht 1 ab und verwirft den Frame bei 0. Das beendet Schleifen im Netz. Gilt auch für '
         'NRR-Anfragen (Routenverfolgung).',
         'Every node subtracts 1 and drops the frame at 0. This ends loops in the network. Also used for NRR '
         'requests (route trace).'),
        effect=(
            'Größer: Frames kommen weiter, kreisen bei einer Schleife aber auch länger.',
            'Larger: frames get further, but also circle longer in a loop.'),
        advice=('Vorgabe 30 beibehalten.', 'Keep the default 30.'),
        unit='Hops', origin='TheNetNode PARMS 21 Lifetime (timliv)', cli='PARMS Lifetime', gui=_P),
    'params.max_nodes': Doc(
        'l3', ('Höchstzahl der Ziele', 'Maximum number of destinations'),
        ('Größe der Zielliste; weitere Ziele werden nicht aufgenommen.', 'Size of the destination list; further '
         'destinations are not added.'),
        ('Schützt Speicher und Rechenzeit in großen Netzen. Ist die Liste voll, werden neue Ziele verworfen, bis '
         'alte verschwinden.',
         'Protects memory and CPU time in large networks. When the list is full, new destinations are dropped '
         'until old ones disappear.'),
        effect=(
            'Kleiner: weniger Speicher und kürzere eigene Meldungen, aber Ziele fehlen.',
            'Smaller: less memory and shorter own reports, but destinations are missing.'),
        advice=(
            'Größer wählen als die Zahl der Ziele im Netz (Kopfzeile von NODES).',
            'Choose it larger than the number of destinations in the network (header line of NODES).'),
        gui=_P),
    'params.l3_max_time': Doc(
        'l3', ('Höchste Laufzeit (MaxTime)', 'Maximum transport time (MaxTime)'),
        ('Größte Laufzeit, die INP-Nachbarn uns noch melden sollen, in 10 ms; 0 = keine Vorgabe.',
         'Longest transport time INP neighbours shall still report to us, in 10 ms; 0 = no limit.'),
        ('PoPT teilt den Wert INP-Nachbarn in der Link-Messung mit ($M). Der Nachbar meldet dann keine Ziele mit '
         'längerer Laufzeit, neue Ziele nur bis zur halben Laufzeit.',
         'PoPT tells the value to INP neighbours in the link measurement ($M). The neighbour then reports no '
         'destinations with a longer transport time, new ones only up to half of it.'),
        ('Kleiner: weniger, aber schnellere Ziele über INP.', 'Smaller: fewer but faster destinations over INP.'),
        advice=(
            '0 lassen, außer langsame Wege sollen gezielt wegbleiben.',
            'Leave it at 0 unless slow ways shall be left out on purpose.'),
        unit='×10 ms', origin='TheNetNode PARMS 2 L3-MaxTime (mymaxtime)', cli='PARMS L3-MaxTime', gui=_P),
    'params.autoipr': Doc(
        'ip', ('Automatische IP-Routen (AutoIPR)', 'Automatic IP routes (AutoIPR)'),
        ('IP-Routen aus INP-Meldungen: 0 aus, 1 ein, 2 mit Host-Prüfung, 3 zusätzlich nur gleiches /8.',
         'IP routes from INP reports: 0 off, 1 on, 2 with host check, 3 additionally same /8 only.'),
        ('INP-Nachbarn können zu einem Ziel dessen IP-Adresse melden. PoPT legt daraus Routen an; die Stufen 2 '
         'und 3 lassen nur plausible Adressen zu.',
         'INP neighbours can report the IP address of a destination. PoPT adds routes from it; levels 2 and 3 '
         'accept only plausible addresses.'),
        effect=(
            'Nur für IP über NET/ROM von Bedeutung; kein zusätzlicher Funkverkehr.',
            'Matters only for IP over NET/ROM; no additional radio traffic.'),
        advice=(
            'Vorgabe 3 (strengste Prüfung) beibehalten; 0, wenn kein IP über NET/ROM genutzt wird.',
            'Keep the default 3 (strictest check); 0 when IP over NET/ROM is not used.'),
        origin='TheNetNode PARMS 12 AutoIPR', cli='PARMS AutoIPR', gui=_P),

    # ---------------------------------------------------------------- layer 4
    'params.t_window': Doc(
        'l4', ('L4-Fenster', 'L4 window'),
        ('Wie viele L4-Frames unquittiert unterwegs sein dürfen.', 'How many L4 frames may be on their way '
         'unacknowledged.'),
        ('PoPT bietet diesen Wert beim Verbindungsaufbau an; es gilt der kleinere Wert beider Seiten.',
         'PoPT offers this value when the circuit is set up; the smaller value of both sides applies.'),
        ('Größer: schneller auf guten Wegen, mehr Wiederholungen auf schlechten.', 'Larger: faster on good ways, '
         'more retries on bad ones.'),
        advice=(
            'Auf langsamen oder gestörten Funkwegen kleiner wählen; über AXIP kann die Vorgabe 10 bleiben.',
            'Choose it smaller on slow or disturbed radio ways; over AXIP the default 10 can stay.'),
        unit='Frames', origin='TheNetNode PARMS 22 T-Window (trawir)', cli='PARMS T-Window', gui=_P),
    'params.l4_retrans': Doc(
        'l4', ('Faktor Wiederhol-Timer (T1)', 'Retransmit timer factor (T1)'),
        ('T1 = gemessene Laufzeit (SRTT) × Faktor; danach wird ein L4-Frame wiederholt.',
         'T1 = measured round trip time (SRTT) × factor; after it an L4 frame is sent again.'),
        ('Kein Zähler: Die Anzahl der Versuche ist fest (3). Ab dem zweiten Versuch verdoppelt PoPT die Zeit.',
         'Not a counter: the number of tries is fixed (3). From the second try on PoPT doubles the time.'),
        ('Kleiner: schnellere Wiederholung, auf langsamen Wegen unnötige Doppel.', 'Smaller: faster retries, '
         'needless duplicates on slow ways.'),
        advice=('Vorgabe 3 beibehalten.', 'Keep the default 3.'),
        unit='× SRTT', origin='TheNetNode PARMS 24 L4-Retrans (l4_beta1)', cli='PARMS L4-Retrans', gui=_P),
    'params.l4_l2_queue': Doc(
        'l4', ('L4: höchstens so viele Rahmen in der L2-Warteschlange', 'L4: at most this many frames in the L2 queue'),
        ('Kein neuer L4-Rahmen an einen Link, dessen L2-Warteschlange schon so viele Rahmen hält. 0 = aus.',
         'No new L4 frame to a link whose L2 queue already holds this many frames. 0 = off.'),
        ('0 = aus wie TheNetNode: das ganze L4-Fenster geht auf einmal an den Link. Auf langsamen Links (1200 Bd) '
         'stand es dann ganz in der Warteschlange. Unabhängig davon läuft der T1 eines Rahmens erst, wenn er die '
         'Warteschlange verlassen hat; vorher wiederholt PoPT ihn nie.',
         '0 = off as TheNetNode: the whole L4 window goes to the link at once. On slow links (1200 Bd) it then sat '
         'in the queue. Independent of this, the T1 of a frame runs only once it has left the queue; before that '
         'PoPT never repeats it.'),
        advice=('Vorgabe 4.', 'Default 4.'), unit='Rahmen / frames', origin='PoPT (NR-F1)', gui=_P),
    'params.l4_irtt': Doc(
        'l4', ('L4: Start-SRTT', 'L4: start SRTT'),
        ('Laufzeit, mit der ein neuer Circuit rechnet, bis er die erste echte Messung hat (Einheit 10 ms).',
         'Round trip time a new circuit assumes until its first real measurement (unit 10 ms).'),
        ('T1 = (SRTT/100 + 1) × L4-Retrans, mindestens 30 s. Mit 1000 sind das 33 s.',
         'T1 = (SRTT/100 + 1) × L4-Retrans, at least 30 s. With 1000 that is 33 s.'),
        advice=('Vorgabe 1000 wie TheNetNode. Größer nur, wenn Circuits über langsame Wege gleich am Anfang '
                'wiederholen.', 'Default 1000 as TheNetNode. Larger only if circuits over slow ways repeat right '
                'at the start.'), unit='× 10 ms', origin='PoPT (NR-F1), TheNetNode L4_IRTT fest / fixed',
        gui=_P),
    'params.l4_l2_wait': Doc(
        'l4', ('L4: höchste Wartezeit in der L2-Warteschlange', 'L4: longest wait in the L2 queue'),
        ('So lange darf ein L4-Rahmen in der L2-Warteschlange und im L2-Fenster eines Links warten, bevor sein T1 '
         'doch läuft.',
         'How long an L4 frame may wait in the L2 queue and the L2 window of a link before its T1 runs anyway.'),
        ('Gegen Links, die oben bleiben, aber nicht abfließen (Gegenstelle meldet dauernd busy, DAMA-Master '
         'fragt nicht ab): danach wiederholt der Circuit wie TheNetNode und scheitert nach seinen Versuchen, statt '
         'bis zum Inaktivitäts-Timeout zu hängen. Mindestens L4-Versuche × T1.',
         'Against links that stay up but do not drain (partner always busy, DAMA master does not poll): then the '
         'circuit repeats as TheNetNode and fails after its tries instead of hanging until the no-activity '
         'timeout. At least L4 tries × T1.'),
        advice=('Vorgabe 600. Kleiner nur auf schnellen Links; bei 1200 Bd mit vielen Wiederholungen nicht unter '
                '300.', 'Default 600. Smaller only on fast links; at 1200 Bd with many repeats not below 300.'),
        unit='s', origin='PoPT (NR-F1)', gui=_P),
    'params.l4_node_gone': Doc(
        'l4', ('L4: Frist für verlorene Knoten', 'L4: term for a node that is gone'),
        ('Fällt der Zielknoten eines Circuits aus der Knotenliste, endet der Circuit nach dieser Zeit; 0 = aus.',
         'When the node of a circuit leaves the node list, the circuit ends after this time; 0 = off.'),
        ('Jede Ursache zählt: Linkabbruch, negative INP-Meldung, Veralterung, Löschen durch den Sysop. Kommt der '
         'Knoten innerhalb der Frist über irgendeinen Nachbarn zurück, läuft der Circuit weiter. Sonst bekommt der '
         'Nutzer „Failure … node unreachable“; gesendet wird nichts, es gibt keine Route. Ein Circuit beim '
         'Abbau (DiscReq) endet sofort. Erlaubt sind 0 und 10 bis 3600 s.',
         'Every cause counts: link loss, negative INP update, obsolescence, deleted by the sysop. If the node '
         'comes back over any neighbour within the term, the circuit goes on. Otherwise the user gets '
         '"Failure … node unreachable"; nothing is sent, there is no route. A circuit being cleared (DiscReq) '
         'ends at once. Allowed: 0 and 10 to 3600 s.'),
        effect=('Wie schnell ein Nutzer erfährt, dass sein Ziel weg ist, statt nach den L4-Wiederholungen.',
                'How fast a user learns that the destination is gone, instead of after the L4 repeats.'),
        advice=('Vorgabe 60 s: deckt einen kurzen Abbruch des eigenen Nachbarlinks mit Wiederaufbau ab. Auf '
                'Funklinks mit langsamen Rundsprüchen höher. 0 = wie früher (nur Veralterung beendet sofort).',
                'Default 60 s: covers a short loss of the own neighbour link and its set-up. Higher on radio '
                'links with slow broadcasts. 0 = as before (only obsolescence ends at once).'),
        unit='s', origin='PoPT (R42); TheNetNode beendet sofort / ends at once', gui=_P),
    'params.l4_acktim': Doc(
        'l4', ('Faktor Quittungs-Timer (T2)', 'Ack timer factor (T2)'),
        ('T2 = SRTT × Faktor: so lange wartet PoPT, bevor es empfangene Frames quittiert.',
         'T2 = SRTT × factor: PoPT waits this long before it acknowledges received frames.'),
        ('Wartet PoPT etwas, kann eine Quittung mehrere Frames abdecken oder mit Daten mitfahren.',
         'When PoPT waits a little, one acknowledgement can cover several frames or ride along with data.'),
        effect=(
            'Größer: weniger Quittungen, aber die Gegenseite erfährt später vom Empfang.',
            'Larger: fewer acknowledgements, but the other side learns later about the reception.'),
        advice=(
            'Kleiner halten als L4-Retrans der Gegenseite, sonst wiederholt sie, bevor die Quittung kommt. '
             'Vorgabe 1.',
            'Keep it smaller than the L4-Retrans of the other side, else it repeats before the acknowledgement '
             'arrives. Default 1.'),
        unit='× SRTT', origin='TheNetNode PARMS 25 L4-Acktim (l4_beta2)', cli='PARMS L4-Acktim', gui=_P),
    'params.l4_bsytim': Doc(
        'l4', ('Faktor Busy-Timer (T3)', 'Busy timer factor (T3)'),
        ('T3 = SRTT × Faktor (mindestens 30 s): Wartezeit auf Aufbau, Abbau und das Ende eines „busy“.',
         'T3 = SRTT × factor (at least 30 s): time to wait for set-up, disconnect and the end of a "busy".'),
        ('Läuft T3 ab, gilt der Aufbau oder Abbau als gescheitert bzw. PoPT fragt beim Nachbarn nach.',
         'When T3 runs out, the set-up or disconnect counts as failed, or PoPT asks the other side again.'),
        effect=(
            'Kleiner: Fehlschläge werden früher erkannt, auf langsamen Wegen aber auch fälschlich.',
            'Smaller: failures are found earlier, but on slow ways also wrongly.'),
        advice=('Vorgabe 20 beibehalten.', 'Keep the default 20.'),
        unit='× SRTT', origin='TheNetNode PARMS 23 L4-Bsytim (l4_beta3), THENETMOD L4PARMS 5',
        cli='PARMS L4-Bsytim, L4PARMS L4-Busytim', gui=_P),
    'params.timeout': Doc(
        'l4', ('Leerlauf-Timeout', 'Idle timeout'),
        ('Eine L4-Verbindung ohne Verkehr wird nach dieser Zeit getrennt.', 'An L4 connection without traffic is '
         'closed after this time.'),
        ('Der Zähler beginnt bei jedem Frame neu. Er räumt vergessene Verbindungen ab, die sonst einen Circuit '
         'belegen.',
         'The counter restarts with every frame. It removes forgotten connections that would otherwise occupy a '
         'circuit.'),
        effect=(
            'Kleiner: vergessene Verbindungen verschwinden früher, ruhige Nutzer werden aber auch getrennt.',
            'Smaller: forgotten connections go away sooner, but quiet users are disconnected too.'),
        advice=('Vorgabe 3600 s (1 Stunde) beibehalten.', 'Keep the default 3600 s (1 hour).'),
        unit='s', origin='TheNetNode PARMS 13 Timeout (ininat)', cli='PARMS Timeout', gui=_P),
    'params.l4_timeout': Doc(
        'l4', ('Abbau N--Link bei Bedarf', 'Drop of an N- link on demand'),
        ('Ein N--Link, der nur bei Bedarf besteht, wird nach dieser Zeit ohne L3-Verkehr getrennt.',
         'An N- link that exists only on demand is disconnected after this time without L3 traffic.'),
        ('Betrifft nur Links vom Typ N- mit „nur bei Bedarf verbinden“. Danach baut PoPT die Verbindung erst '
         'wieder auf, wenn Verkehr ansteht.',
         'Only for links of type N- with "connect only on demand". Afterwards PoPT sets the connection up again '
         'only when traffic is waiting.'),
        effect=(
            'Kleiner: der Funkkanal ist früher frei, der Link muss aber öfter neu aufgebaut werden.',
            'Smaller: the radio channel is free sooner, but the link has to be set up again more often.'),
        advice=(
            'Vorgabe 900 s (15 Minuten); auf stark belegten Funkkanälen eher kleiner.',
            'Default 900 s (15 minutes); on busy radio channels rather smaller.'),
        unit='s', origin='THENETMOD L4PARMS 6 L4-Timeout (L4Timeout)', cli='L4PARMS L4-Timeout', gui=_P),
    'params.cir_hang': Doc(
        'l4', ('Hänger-Schwelle', 'Hang threshold'),
        ('Ein Circuit im Aufbau oder Abbau gilt nach dieser Zeit in der Anzeige als hängend.',
         'A circuit in set-up or disconnect counts as hanging in the display after this time.'),
        ('Nur Überwachung: Die Übersicht hebt solche Circuits hervor. Am Protokoll ändert sich nichts.',
         'Monitoring only: the overview highlights such circuits. Nothing changes in the protocol.'),
        advice=(
            'Vorgabe 90 s; nur ändern, wenn die Anzeige zu oft oder zu selten warnt.',
            'Default 90 s; change it only when the display warns too often or too rarely.'),
        unit='s', gui=_P),
    'params.link_sabm': Doc(
        'l3', ('SABM je Linkversuch', 'SABM per link try'),
        ('Höchstens so viele SABM, wenn PoPT einen Routing-Link aufbaut; 0 = N2 des Ports.',
         'At most this many SABM when PoPT sets up a routing link; 0 = N2 of the port.'),
        ('Gilt nur für Routing-Links, die PoPT selbst anruft. Antwortet der Nachbar nicht, endet der Versuch '
         'nach diesen SABM statt nach N2 (bis 20). Der nächste Versuch kommt nach der Pause.',
         'Only for routing links PoPT calls itself. When the neighbour does not answer, the try ends after '
         'this many SABM instead of N2 (up to 20). The next try follows after the pause.'),
        effect=('Weniger Funkbelegung durch einen toten Nachbarn.', 'Less channel load from a dead neighbour.'),
        advice=('Vorgabe 3 wie TheNetNode (bis R42: 5; gespeicherte 5 wurden einmalig zu 3). Auf sehr gestörten '
                'Funkstrecken etwas höher.',
                'Default 3 like TheNetNode (up to R42: 5; a saved 5 became 3 once). A little higher on very disturbed '
                'radio paths.'), origin='PoPT (B1)', gui=_P),
    'params.link_tries_fast': Doc(
        'l3', ('Linkversuche mit kurzer Pause', 'Link tries with short pause'),
        ('So viele Fehlversuche in Folge mit 30 s Pause, die sich bis 600 s verdoppelt.',
         'This many failed tries in a row with a 30 s pause that doubles up to 600 s.'),
        ('Danach verdoppelt sich die Pause weiter bis zur längsten Pause. Jedes Frame des Nachbarn (Rundspruch, '
         'Verbindungsaufbau) und ein Verbinden durch den Sysop setzen die Zählung zurück.',
         'After that the pause keeps doubling up to the longest pause. Every frame of the neighbour (broadcast, '
         'connect) and a connect by the sysop start the count again.'),
        advice=('Vorgabe 6.', 'Default 6.'), origin='PoPT (B1)', gui=_P),
    'params.link_pause_max': Doc(
        'l3', ('Längste Pause bei totem Link', 'Longest pause dead link'),
        ('Längste Pause zwischen zwei Versuchen zu einem Nachbarn, der nicht antwortet; 0 = je nach Port: '
         'AXIP und TNC-Emulator über TCP 300 s, Funk 900 s.',
         'Longest pause between two tries to a neighbour that does not answer; 0 = by the port: AXIP and TNC '
         'emulator over TCP 300 s, radio 900 s.'),
        ('Nach den Versuchen mit kurzer Pause verdoppelt sich die Pause von 600 s bis zu diesem Wert; ist er '
         'kleiner, ist die Pause schon vorher nie länger. Kommen beide Seiten nach einem Ausfall des Weges '
         'wieder, merkt PoPT das spätestens nach dieser Zeit. Erlaubt sind 0 und 120 bis 7200 s.',
         'After the tries with short pause the pause doubles from 600 s up to this value; when it is smaller, '
         'the pause is never longer before that either. When both sides come back after the way between them '
         'was gone, PoPT notices it after this time at the latest. Allowed: 0 and 120 to 7200 s.'),
        effect=('Wie schnell ein Link nach einem Ausfall wiederkommt, gegen Kanalbelegung durch einen toten '
                'Nachbarn.',
                'How fast a link comes back after an outage, against channel load from a dead neighbour.'),
        advice=('Vorgabe 0. TheNetNode ruft einen toten Nachbarn etwa alle 2 min an (3 SABM). Bis R42 war die '
                'Vorgabe 1800 s; gespeicherte 1800 s wurden einmalig zu 0.',
                'Default 0. TheNetNode calls a dead neighbour about every 2 min (3 SABM). Up to R42 the default '
                'was 1800 s; a saved 1800 s became 0 once.'), unit='s',
        origin='PoPT (B1)', gui=_P),
    'params.link_fault': Doc(
        'l3', ('Gestörte Links umgehen', 'Avoid disturbed links'),
        ('1 = ein Link, der keine Frames mehr durchbringt, zählt sofort als unerreichbar.',
         '1 = a link that no longer gets frames through counts as unreachable at once.'),
        ('Gestört heißt: das Gerät des Ports ist weg, T1 lief 3-mal in Folge ab, oder der älteste '
         'unquittierte Frame steht seit 60 s. Dann zählen alle Wege über diesen Nachbarn als Qualität 0. '
         'PoPT nimmt einen anderen Weg und meldet das mit den nächsten Rundsprüchen auch den Nachbarn. Der '
         'Link wird nicht getrennt. Erst 60 s ohne Störung zählt er wieder. Ohne den Schalter merkt PoPT '
         'die Störung erst, wenn die L3RTT-Messung nach 180 s ausbleibt oder die L2-Wiederholungen enden.',
         'Disturbed means: the device of the port is gone, T1 ran out 3 times in a row, or the oldest '
         'unacknowledged frame has been waiting for 60 s. Then all ways over this neighbour count as quality 0. '
         'PoPT takes another way and tells the neighbours with the next reports. The link is not disconnected. '
         'It counts again only after 60 s without a disturbance. Without the switch PoPT notices the '
         'disturbance only when the L3RTT measurement fails after 180 s or the L2 retries end.'),
        effect=(
            'Ein: laufende Verbindungen wechseln schneller auf einen Ersatzweg, das Netz sieht aber öfter '
            'Wegwechsel.',
            'On: running connections move to another way sooner, but the network sees more route changes.'),
        advice=(
            'Vorgabe 0 (aus). Nur einschalten, wenn es Ersatzwege gibt und der Link oft still ausfällt '
            '(AXIP über Internet). PoPT-eigen, TheNetNode kennt das nicht.',
            'Default 0 (off). Switch it on only when there are other ways and the link often fails silently '
            '(AXIP over the internet). PoPT-own, TheNetNode has no such thing.'),
        gui=_P),

    # ---------------------------------------------------------------- local stations
    'params.test_ssid': Doc(
        'local', ('SSID der Messverbindung', 'SSID of the test connect'),
        ('SSID, mit der PoPT L+-Stationen testweise connectet, um ihre Erreichbarkeit zu messen.',
         'SSID PoPT uses for the test connect to L+ stations to measure whether they are reachable.'),
        ('Alle 180 s baut PoPT zu jeder L+-Station eine kurze Verbindung mit Node-Rufzeichen und dieser SSID auf. '
         'Die Antwortzeit wird zur Qualität des Ziels.',
         'Every 180 s PoPT sets up a short connection to every L+ station with the node call and this SSID. The '
         'answer time becomes the quality of the destination.'),
        effect=(
            'Kostet je L+-Station alle 180 s einen kurzen Connect auf dem Port der Station.',
            'Costs one short connect per L+ station every 180 s on the port of the station.'),
        advice=(
            'Eine SSID wählen, die sonst niemand am Node nutzt; Vorgabe 15.',
            'Choose an SSID nobody else at the node uses; default 15.'),
        origin='TheNetNode PARMS 10 TestSSID (testid)', cli='PARMS TestSSID', gui=_P),
    'local.*.call': Doc('local', ('Rufzeichen', 'Call'), ('Rufzeichen der lokalen Station.', 'Call of the local station.'),
                        ('Meist eine eigene PoPT-Station oder eine BBS am selben Standort.',
                         'Usually an own PoPT station or a BBS at the same site.'),
                        origin='TheNetNode LINKS (Typ L/L+)'),
    'local.*.alias': Doc('local', ('Alias', 'Alias'), ('Alias, unter dem das Ziel gemeldet wird.',
                                                        'Alias the destination is reported with.'),
                         ('Höchstens 6 Zeichen. Leer = kein Alias.', 'At most 6 characters. Empty = no alias.')),
    'local.*.typ': Doc('local', ('Typ', 'Type'), ('L = ohne Messung, L+ = Erreichbarkeit wird gemessen.',
                                                  'L = without measurement, L+ = reachability is measured.'),
                       ('L meldet das Ziel immer. L+ meldet es nur, solange der Test-Connect gelingt '
                        '(siehe SSID der Messverbindung).',
                        'L always reports the destination. L+ reports it only while the test connect works (see '
                        'SSID of the test connect).'),
                       origin='TheNetNode LINKS L / L+'),
    'local.*.hidden': Doc('local', ('Geheim', 'Hidden'), ('Das Ziel wird nicht an andere Knoten gemeldet.',
                                                          'The destination is not reported to other nodes.'),
                          ('Nur von diesem Knoten aus erreichbar.', 'Reachable from this node only.')),
    'local.*.enabled': Doc('local', ('Aktiv', 'Enabled'), ('Aus = der Eintrag bleibt gespeichert, wirkt aber nicht.',
                                                           'Off = the entry is kept but has no effect.'),
                           ('Zum vorübergehenden Abschalten ohne Löschen.', 'To switch off for a while without '
                            'deleting.')),

    # ---------------------------------------------------------------- links
    'links.*.call': Doc(
        'links', ('Rufzeichen', 'Call'), ('Rufzeichen des Nachbarn (mit SSID).', 'Call of the neighbour (with SSID).'),
        ('Zusammen mit dem Port bestimmt es den Link; dasselbe Rufzeichen kann auf zwei Ports je ein Link sein.',
         'Together with the port it identifies the link; the same call can be one link each on two ports.'),
        origin='TheNetNode LINKS', cli='LINKS +', gui=_LINKDLG),
    'links.*.alias': Doc(
        'links', ('Alias', 'Alias'), ('Alias des Nachbarn, nur zur Anzeige und für Typ L.',
                                      'Alias of the neighbour, for display and for type L.'),
        ('Bei NET/ROM-Nachbarn überschreibt der Alias aus deren Rundsprüchen diesen Wert.',
         'For NET/ROM neighbours the alias from their broadcasts overrides this value.'),
        origin='TheNetNode LINKS', gui=_LINKDLG),
    'links.*.typ': Doc(
        'links', ('Link-Typ', 'Link type'),
        ('Protokoll des Nachbarn: L, L+, N-, N, N+, I (INP) oder F (FlexNet).',
         'Protocol of the neighbour: L, L+, N-, N, N+, I (INP) or F (FlexNet).'),
        ('N- ist altes NET/ROM mit UI-Rundsprüchen ohne Messung. N wird automatisch zu N+, wenn der Nachbar '
         'misst. N+ ist TheNetNode mit Laufzeitmessung, I ist INP, F ist FlexNet. L und L+ sind Stationen ohne '
         'Routing-Protokoll.',
         'N- is old NET/ROM with UI broadcasts and no measurement. N becomes N+ automatically when the neighbour '
         'measures. N+ is TheNetNode with round trip measurement, I is INP, F is FlexNet. L and L+ are stations '
         'without a routing protocol.'),
        ('Falscher Typ: kein oder einseitiger Routing-Austausch.', 'Wrong type: no or one-sided routing exchange.'),
        ('Den Typ nehmen, den die Gegenstelle für uns eingetragen hat.', 'Use the type the other side has '
         'entered for us.'),
        origin='TheNetNode LINKS (L, L+, N-, N, N+, I, F)', gui=_LINKDLG),
    'links.*.port_id': Doc(
        'links', ('Port', 'Port'), ('Port, über den der Nachbar erreicht wird.', 'Port the neighbour is reached on.'),
        ('Telnet-Ports sind für Links nicht erlaubt.', 'Telnet ports are not allowed for links.'),
        origin='TheNetNode LINKS', gui=_LINKDLG),
    'links.*.digis': Doc(
        'links', ('Digipeater', 'Digipeaters'), ('Höchstens zwei Digipeater auf dem Weg zum Nachbarn.',
                                                 'At most two digipeaters on the way to the neighbour.'),
        ('Jeder Digipeater verlängert die Laufzeit und belegt den Kanal doppelt.', 'Every digipeater makes the '
         'round trip longer and uses the channel twice.'),
        advice=(
            'Möglichst direkt oder über AXIP verbinden; Digipeater nur, wenn es keinen direkten Weg gibt.',
            'Connect directly or over AXIP where possible; digipeaters only when there is no direct way.'),
        origin='TheNetNode LINKS', gui=_LINKDLG),
    'links.*.hidden': Doc(
        'links', ('Geheim', 'Hidden'), ('Der Nachbar selbst wird nicht als Ziel weitergemeldet.',
                                        'The neighbour itself is not reported on as a destination.'),
        ('Andere Knoten erreichen ihn dann nur über eigene Links.', 'Other nodes then reach it only over their '
         'own links.'),
        advice=(
            'Nur einschalten, wenn der Nachbar ausdrücklich nicht weitergemeldet werden soll.',
            'Switch it on only when the neighbour shall explicitly not be reported on.'),
        gui=_LINKDLG),
    'links.*.enabled': Doc(
        'links', ('Aktiv', 'Enabled'), ('Aus = der Link bleibt gespeichert, PoPT nutzt ihn aber nicht.',
                                        'Off = the link is kept but PoPT does not use it.'),
        ('Ein abgeschalteter Link wird auch nicht als Auto-Link übernommen.', 'A disabled link is not taken over '
         'as an auto link either.'),
        advice=(
            'Zum vorübergehenden Abschalten verwenden statt zu löschen; die Einstellungen bleiben erhalten.',
            'Use it to switch a link off for a while instead of deleting it; the settings are kept.'),
        cli='ROUTING ENABLE|DISABLE', gui=_LINKDLG),
    'links.*.axip_ip': Doc(
        'links', ('AXIP-Adresse', 'AXIP address'), ('Rechner des Nachbarn bei AX.25 über IP (AXIP-Port).',
                                                     'Host of the neighbour for AX.25 over IP (AXIP port).'),
        ('Nur auf AXIP-Ports nötig. Leer = PoPT sucht die Adresse in MH und UserDB. Logs zeigen sie maskiert, das '
         'Debug-Paket nur mit „Adressen unkenntlich“.',
         'Needed on AXIP ports only. Empty = PoPT looks the address up in MH and user DB. Logs show it masked, '
         'the debug bundle only with "hide addresses".'), gui=_LINKDLG),
    'links.*.axip_port': Doc(
        'links', ('AXIP-UDP-Port', 'AXIP UDP port'), ('UDP-Port des Nachbarn bei AXIP.',
                                                      'UDP port of the neighbour for AXIP.'),
        ('Gehört zur AXIP-Adresse.', 'Belongs to the AXIP address.'), gui=_LINKDLG),
    'links.*.info': Doc(
        'links', ('Info', 'Info'), ('Freier Text zum Link, höchstens 80 Zeichen.', 'Free text about the link, at '
                                    'most 80 characters.'),
        ('Nur für den Sysop, wird nicht gesendet.', 'For the sysop only, never sent.'), gui=_LINKDLG),
    'links.*.constatus': Doc(
        'links', ('Nur bei Bedarf verbinden', 'Connect only on demand'),
        ('Nur N-: Die L2-Verbindung besteht nur, solange L3-Verkehr sie braucht.',
         'N- only: the L2 connection exists only while L3 traffic needs it.'),
        ('Ohne Verkehr trennt PoPT nach dem L4-Timeout. Aus = die Verbindung wird gehalten.',
         'Without traffic PoPT disconnects after the L4 timeout. Off = the connection is kept.'),
        effect=(
            'Ein: Der Funkkanal ist nur bei Verkehr belegt, neuer Verkehr wartet aber auf den Linkaufbau.',
            'On: the radio channel is busy only with traffic, but new traffic waits for the link set-up.'),
        advice=(
            'Für N--Nachbarn über Funk, mit denen selten Verkehr ist.',
            'For N- neighbours over radio with rare traffic.'),
        origin='THENETMOD ConStatus (constatus)', gui=_LINKDLG),
    'links.*.rx_gate': Doc(
        'links', ('Messung erst nach Empfang', 'Measure only after reception'),
        ('Nur L+ / L-: Die nächste Linkmessung kommt erst, wenn von der Gegenstation etwas gehört wurde.',
         'L+ / L- only: the next link measurement comes only after something of the peer was heard.'),
        ('„ui“: eine Bake (UI-Rahmen), „any“: jeder Rahmen. Es zählt das Grundrufzeichen der Gegenstation mit '
         'jeder SSID, auf dem Port des Links, direkt gehört oder genau über die Digis des Links. Höchstens eine '
         'Messung je MESSTIME, wie ohne die Option.',
         '"ui": a beacon (UI frame), "any": every frame. The base call of the peer with any SSID counts, on the '
         'link\'s port, heard directly or over exactly the link\'s digis. At most one measurement per MESSTIME, as '
         'without the option.'),
        effect=(
            'Kein Test-Connect ins Leere, solange die Gegenstation still ist; die Qualität bleibt bis zur Frist '
            'stehen.',
            'No test connect into the void while the peer is silent; the quality stays until the time-out.'),
        advice=('Ab Werk aus. Für Stationen, die selten senden, aber regelmäßig baken.',
                'Off by default. For stations that seldom send but beacon regularly.'),
        origin='PoPT (PRIO 112, linkprobe_lmin.md 3.5)', gui=_LINKDLG),
    'links.*.rx_timeout_min': Doc(
        'links', ('Frist ohne Empfang', 'Time-out without reception'),
        ('Minuten ohne passenden Rahmen, bis die Qualität des Links auf 0 fällt (10 bis 1440, ab Werk 60).',
         'Minutes without a frame that counts until the link quality falls to 0 (10 to 1440, default 60).'),
        ('Gilt nur mit „Messung erst nach Empfang“. Der nächste gehörte Rahmen bringt die nächste Messung.',
         'Only with "Measure only after reception". The next heard frame brings the next measurement.'),
        origin='PoPT (PRIO 112, linkprobe_lmin.md 3.5)', gui=_LINKDLG),
    'route_quality': Doc(
        'links', ('Qualität von N--Links', 'Quality of N- links'),
        ('Feste Qualität 10–255 je N--Nachbar (Rufzeichen → Qualität), statt Min-Quality.',
         'Fixed quality 10-255 per N- neighbour (call -> quality), instead of Min-Quality.'),
        ('Gesetzt mit ROUTES <call> QUAL=n oder im Routing-Fenster (Links, Qualität) und gespeichert wie in '
         'der TNN-Startdatei. Wirkt nur bei Linktyp N- (TheNet). Gilt ab dem Linkaufbau; die Route zum '
         'Nachbarn selbst bleibt auch ohne Rundsprüche (z. B. Linux-Kernel-NET/ROM ohne netromd).',
         'Set with ROUTES <call> QUAL=n or in the routing window (links, quality) and stored like in the TNN '
         'start file. Only for link type N- (TheNet). Holds from the link up; the route to the neighbour itself '
         'stays without broadcasts too (e.g. Linux kernel NET/ROM without netromd).'),
        origin='TheNetNode ROUTES <call> QUAL= (RoutesL4Para)', cli='ROUTES <call> QUAL=n'),
    'links.*.no_export_via': Doc(
        'links', ('Export-Sperre', 'Export lock'),
        ('An DIESEN Link nicht melden, was über die genannten Links läuft.',
         'Do not report to THIS link what runs over the links named here.'),
        ('Ein Ziel, dessen bester Weg über einen der genannten Links geht, fehlt in den Meldungen an diesen Link. '
         'So bleibt z. B. ein Testnetz aus dem Live-Netz heraus. In den Sperren-Kurzzeichen heißt das E<.',
         'A destination whose best way runs over one of the named links is left out of the reports to this link. '
         'This keeps e.g. a test network out of the live network. In the lock marks this is E<.'),
        ('Wirkt nur auf Meldungen, nicht auf Verkehr.', 'Affects reports only, not traffic.'),
        ('Am Link eintragen, der etwas NICHT bekommen soll.', 'Enter it on the link that shall NOT get something.'),
        gui=_LINKDLG),
    'links.*.no_transit_with': Doc(
        'links', ('Transit-Sperre', 'Transit lock'),
        ('Kein L3-, NRR- oder IP-Verkehr zwischen diesem Link und den genannten Links, in beide Richtungen.',
         'No L3, NRR or IP traffic between this link and the links named here, in both directions.'),
        ('Frames von diesem Link gehen nicht an die genannten Links weiter und umgekehrt. Eigener Verkehr des '
         'Knotens ist nicht betroffen. In den Sperren-Kurzzeichen heißt das T.',
         'Frames from this link are not forwarded to the named links and vice versa. Traffic of the node itself '
         'is not affected. In the lock marks this is T.'),
        ('Sperrt auch den Verkehr an den Nachbarn selbst: Mit diesem Link gesperrt ist der Nachbar von den '
         'genannten Links aus nicht erreichbar. Soll nur das Netz HINTER einem Nachbarn draußen bleiben: '
         '„Nur den Nachbarn selbst melden“ am Link dieses Nachbarn.',
         'Also blocks traffic to the neighbour itself: locked with this link, the neighbour cannot be reached '
         'from the named links. To keep only the network BEHIND a neighbour out: "Report only the neighbour '
         'itself" on the link of that neighbour.'),
        gui=_LINKDLG),
    'links.*.export_self_only': Doc(
        'links', ('Nur den Nachbarn selbst melden', 'Report only the neighbour itself'),
        ('Von allem, was über DIESEN Link gelernt wurde, meldet PoPT an andere Links nur den Nachbarn selbst.',
         'Of everything learned over THIS link, PoPT reports only the neighbour itself to other links.'),
        ('Für ein Testnetz am Live-Netz: Der Testknoten bleibt von draußen erreichbar, Antworten finden zurück, '
         'aber alles dahinter bleibt lokal. Schon gemeldete Ziele zieht PoPT einmal zurück (INP/N+); in '
         'UI-NODES fehlen sie (N-). PoPT selbst kennt und nutzt weiter alle Ziele. In den Sperren-Kurzzeichen '
         'heißt das E>.',
         'For a test network at the live network: the test node stays reachable from outside, answers find '
         'their way back, but everything behind it stays local. Destinations already reported are withdrawn '
         'once (INP/N+); in UI NODES they are left out (N-). PoPT itself still knows and uses all '
         'destinations. In the lock marks this is E>.'),
        ('Wirkt nur auf Meldungen, nicht auf Verkehr, und nur in eine Richtung: Was PoPT DIESEM Nachbarn meldet '
         '(auch das Live-Netz), bleibt ungefiltert; das sperrt nur die Export-Sperre (no_export_via). Ab Werk aus.',
         'Affects reports only, not traffic, and only in one direction: what PoPT reports TO this neighbour '
         '(the live network too) is not filtered; only the export lock (no_export_via) does that. Off by '
         'default.'),
        ('Am Link des Testnachbarn einschalten, nicht am Live-Link.',
         'Switch it on at the link of the test neighbour, not at the live link.'),
        gui=_LINKDLG),
    'links.*.transit_self_only': Doc(
        'links', ('Durchgang nur für den Nachbarn selbst', 'Transit only for the neighbour itself'),
        ('Zwischen DIESEM Link und anderen Links leitet PoPT nur Verkehr an den Nachbarn und von ihm weiter.',
         'Between THIS link and other links PoPT forwards only traffic to and from the neighbour itself.'),
        ('Für ein Testnetz am Live-Netz: Frames anderer Links gehen nur an den Nachbarn selbst (L3-Ziel), Frames '
         'von diesem Link nur, wenn der Nachbar sie selbst schickt (L3-Absender). Was hinter dem Nachbarn liegt, '
         'erreicht kein anderes Netz und umgekehrt. Gilt für L3, NRR und IP über NET/ROM; eigene Verbindungen '
         'von PoPT und eigene PoPT-Stationen sind nicht betroffen. In den Sperren-Kurzzeichen heißt das T.',
         'For a test network at the live network: frames of other links go only to the neighbour itself (L3 '
         'destination), frames from this link only when the neighbour sends them itself (L3 origin). What lies '
         'behind the neighbour reaches no other network and vice versa. Applies to L3, NRR and IP over NET/ROM; '
         'connections of PoPT itself and own PoPT stations are not affected. In the lock marks this is T.'),
        ('Wirkt auf Verkehr, nicht auf Meldungen; zusammen mit „Nur den Nachbarn selbst melden“ verwenden. '
         'Ab Werk aus.',
         'Affects traffic, not reports; use it together with "Report only the neighbour itself". Off by default.'),
        ('Am Link des Testnachbarn einschalten, nicht am Live-Link.',
         'Switch it on at the link of the test neighbour, not at the live link.'),
        gui=_LINKDLG),

    'links.*.bcast_nodes': Doc(
        'links', ('Rundspruch an NODES', 'Broadcast to NODES'),
        ('Nur N- und N: NODES-Rundsprüche an diesen Nachbarn gehen an NODES statt an sein Rufzeichen.',
         'N- and N only: NODES broadcasts to this neighbour go to NODES instead of its call.'),
        ('Für Nachbarn, die nur Rundsprüche an NODES auswerten (Linux netromd). Auf einem KISS-Port geht dann '
         'ein Rundspruch je Port an NODES. Ab Werk aus.',
         'For neighbours that only evaluate broadcasts to NODES (Linux netromd). On a KISS port one broadcast '
         'per port then goes to NODES. Off by default.'),
        effect=('Ein: Der Nachbar lernt PoPT aus den Rundsprüchen.',
                'On: the neighbour learns PoPT from the broadcasts.'),
        advice=('Einschalten, wenn der Nachbar PoPT nicht in seiner Knotenliste führt. Auf einem KISS-Port lernen '
                'dann alle NET/ROM-Stationen auf der Frequenz aus den Rundsprüchen, nicht nur dieser Nachbar.',
                'Switch it on when the neighbour does not list PoPT among its nodes. On a KISS port every NET/ROM '
                'station on the frequency then learns from the broadcasts, not only this neighbour.'),
        gui=_LINKDLG),

    # ---------------------------------------------------------------- autorouting
    'auto.ports.*': Doc(
        'auto', ('Modus je Port', 'Mode per port'),
        ('0 aus, 1 THENET (N-), 2 INP, 3 FlexNet, 4 alle (Typ wird erkannt).',
         '0 off, 1 THENET (N-), 2 INP, 3 FlexNet, 4 all (type is detected).'),
        ('Ein Frame einer unbekannten Station mit passender Protokollkennung (NET/ROM oder FlexNet) macht sie zum '
         'Auto-Link. Telnet-Ports bekommen nie Autorouting.',
         'A frame of an unknown station with a matching protocol id (NET/ROM or FlexNet) makes it an auto link. '
         'Telnet ports never get autorouting.'),
        ('Neue Nachbarn ohne Zutun des Sysops.', 'New neighbours without the sysop doing anything.'),
        ('Im Live-Netz nur mit Höchstabstand und Höchstzahl.', 'In the live network only with distance and number '
         'limits.'), origin='TheNetNode PORT L4AUTO=0..4', gui=_AUTO),
    'auto.max_km': Doc(
        'auto', ('Höchstabstand', 'Maximum distance'), ('Nur Stationen bis zu dieser Entfernung; 0 = ohne Grenze.',
                                                        'Only stations up to this distance; 0 = no limit.'),
        ('Die Entfernung kommt aus dem eigenen Locator und dem Locator der Station in der UserDB.',
         'The distance comes from the own locator and the locator of the station in the user DB.'),
        effect=(
            'Kleiner: weniger Auto-Links und damit weniger Meldungen und Messungen auf dem Port.',
            'Smaller: fewer auto links and so fewer reports and measurements on the port.'),
        advice=(
            'Auf Funkports etwa die eigene Reichweite.',
            'On radio ports about the own range.'),
        unit='km', gui=_AUTO),
    'auto.max_links': Doc(
        'auto', ('Höchstzahl Auto-Links', 'Maximum auto links'), ('Mehr Auto-Links nimmt PoPT nicht auf.',
                                                                  'PoPT adds no more auto links than this.'),
        ('Konfigurierte Links zählen nicht mit.', 'Configured links do not count.'),
        effect=(
            'Jeder Auto-Link kostet Meldungen und, je nach Typ, Laufzeitmessungen.',
            'Every auto link costs reports and, depending on its type, round trip measurements.'),
        advice=(
            'Klein anfangen und nur erhöhen, wenn Nachbarn fehlen.',
            'Start small and raise it only when neighbours are missing.'),
        gui=_AUTO),
    'auto.idle_min': Doc(
        'auto', ('Entfernen nach', 'Remove after'), ('Ein Auto-Link ohne Verbindung wird nach dieser Zeit entfernt.',
                                                     'An auto link without connection is removed after this time.'),
        ('Rundsprüche eines N--Nachbarn halten ihn am Leben.', 'Broadcasts of an N- neighbour keep it alive.'),
        advice=(
            'Länger wählen als das Broadcast-Intervall der N--Nachbarn, sonst fallen sie zwischen zwei '
             'Rundsprüchen heraus.',
            'Choose it longer than the broadcast interval of the N- neighbours, else they drop out between two '
             'broadcasts.'),
        unit='min', gui=_AUTO),
    'auto.ctext_hold.*': Doc(
        'auto', ('C-Text zurückhalten', 'Hold C-Text back'),
        ('Auto-Routing-Port: C-Text und Prompt erst, wenn ein Mensch anruft, oder nach dieser Zeit (je Port).',
         'Auto routing port: C-Text and prompt only when a person calls, or after this time (per port).'),
        ('Ruft ein Knoten an (NET/ROM, FlexNet), geht kein Text hinaus, wie bei TheNetNode. 0 = sofort senden. '
         'Ports ohne Auto-Routing senden immer sofort.',
         'When a node calls (NET/ROM, FlexNet), no text goes out, like TheNetNode. 0 = send at once. '
         'Ports without auto routing always send at once.'),
        advice=(
            'Leer lassen: Der Port bestimmt die Zeit (IP 3 s, Funk bis 1200 Bd 15 s, schneller 6 s). Länger nur, '
            'wenn langsame Nachbarknoten trotzdem Text bekommen.',
            'Leave empty: the port decides (IP 3 s, radio up to 1200 Bd 15 s, faster 6 s). Longer only when slow '
            'neighbour nodes still get text.'),
        unit='s', gui=_AUTO),
    'auto.enabled': Doc(
        'auto', ('AutoRoute (Hauptschalter)', 'AutoRoute (main switch)'),
        ('Aus: keine Auto-Links auf allen Ports; die Port-Modi bleiben gespeichert.',
         'Off: no auto links on any port; the port modes stay stored.'),
        ('Schaltet das Autorouting für alle Ports zugleich ab, ohne die Modi je Port zu verlieren. '
         'Wieder eingeschaltet gelten die gespeicherten Port-Modi sofort.',
         'Switches autorouting off for all ports at once without losing the modes per port. Switched on '
         'again, the stored port modes apply at once.'),
        ('Aus: bestehende Auto-Links werden entfernt (wie Port-Modus 0), neue Stationen abgewiesen. Ein: noch '
         'verbundene abgewiesene Stationen werden neu geprüft.',
         'Off: existing auto links are removed (like port mode 0), new stations are refused. On: refused '
         'stations that are still connected are checked again.'),
        ('Aus, wenn auf einen Schlag keine fremden Knoten mehr aufgenommen werden sollen.',
         'Off when no further nodes shall be added at all, at once.'),
        cli='ROUTING AUTO ON|OFF',
        gui=_AUTO),
    'auto.unknown': Doc(
        'auto', ('Unbekannte Entfernung zulassen', 'Allow unknown distance'),
        ('Stationen ohne bekannte Entfernung werden trotzdem aufgenommen.',
         'Stations without a known distance are added anyway.'),
        ('Ohne eigenen Locator ist jede Entfernung unbekannt.', 'Without an own locator every distance is unknown.'),
        advice=(
            'Aus, wenn nur nahe Stationen aufgenommen werden sollen.',
            'Off when only near stations shall be added.'),
        gui=_AUTO),
    'auto.lock_export': Doc(
        'auto', ('Neue Auto-Links: Export sperren', 'New auto links: lock export'),
        ('Ein Auto-Link bekommt keine Ziele anderer Links, und seine Ziele gehen an keinen anderen Link.',
         'An auto link gets no destinations of other links, and its destinations go to no other link.'),
        ('Eigene PoPT-Stationen sind ausgenommen. Gilt auch für schon bestehende Auto-Links.',
         'Own PoPT stations are excepted. Also applies to existing auto links.'),
        advice=(
            'Ein, solange unklar ist, wer sich automatisch verbindet: Dann gelangt nichts Fremdes ins übrige '
             'Netz.',
            'On as long as it is unclear who connects automatically: then nothing foreign gets into the rest of '
             'the network.'),
        gui=_AUTO),
    'auto.lock_transit': Doc(
        'auto', ('Neue Auto-Links: Transit sperren', 'New auto links: lock transit'),
        ('Kein Durchgangsverkehr zwischen einem Auto-Link und anderen Links.',
         'No transit traffic between an auto link and other links.'),
        ('Eigene PoPT-Stationen sind ausgenommen. Gilt auch für schon bestehende Auto-Links.',
         'Own PoPT stations are excepted. Also applies to existing auto links.'),
        advice=(
            'Zusammen mit der Export-Sperre einschalten.',
            'Switch it on together with the export lock.'),
        gui=_AUTO),

    # ---------------------------------------------------------------- several nodes behind one AXIP address
    'axip_share.enabled': Doc(
        'axip_share', ('Erkennen und warnen', 'Detect and warn'),
        ('Meldet, wenn zwei Node-Programme dieselbe IP und denselben UDP-Port nutzen.',
         'Reports when two node programs use the same IP and the same UDP port.'),
        ('Zählt nur Nachbarn, die selbst NODES- oder INP-Rundsendungen schicken. Verschiedene Basisrufzeichen an '
         'einer Adresse ergeben eine Warnung im Log und im Routing-Fenster: beim Sysop um getrennte UDP-Ports bitten.',
         'Counts only neighbours that send NODES or INP broadcasts themselves. Different base calls at one address '
         'give a warning in the log and the routing window: ask the sysop for separate UDP ports.'),
        advice=('Eingeschaltet lassen (Vorgabe).', 'Leave it on (default).'), gui=_SHARE),
    'axip_share.lock': Doc(
        'axip_share', ('Auto-Links sperren', 'Lock auto links'),
        ('Sperrt die betroffenen Auto-Links, wenn genug Auffälligkeiten zusammenkommen.',
         'Locks the auto links concerned once enough anomalies come together.'),
        ('Gesperrt: kein Link, eingehende Verbindungen werden mit Grund getrennt. Nachprüfung in steigenden '
         'Abständen; frei, sobald nur noch ein Rufzeichen dort sendet. Freigabe von Hand: ROUTING UNLOCK '
         '<call>|<ip:port>. Getrennt werden nur Links mit eigenen Auffälligkeiten; die anderen Rufzeichen der Adresse '
         'behalten einen laufenden Link, bekommen aber keinen neuen.',
         'Locked: no link, incoming connections are ended with a reason. Rechecks at growing intervals; free once '
         'only one call sends there. Manual release: ROUTING UNLOCK <call>|<ip:port>. Only links with anomalies of '
         'their own are ended; the other calls of the address keep a running link but get no new one.'),
        gui=_SHARE),
    'axip_share.lock_fixed': Doc(
        'axip_share', ('Auch feste Links sperren', 'Lock configured links too'),
        ('Sperrt auch Links, die in der Konfiguration eingetragen sind.',
         'Also locks links entered in the configuration.'),
        ('Aus (Vorgabe): Für eingetragene Links gibt es nur die Warnung.',
         'Off (default): configured links only get the warning.'), gui=_SHARE),
    'axip_share.anomalies': Doc(
        'axip_share', ('Auffälligkeiten bis zur Sperre', 'Anomalies before the lock'),
        ('So viele Auffälligkeiten im Zeitfenster führen zur Sperre.',
         'This many anomalies within the window lead to the lock.'),
        ('Zählen ab der Warnung: L3RTT-Timeout, Abbrüche beider Links binnen 60 s, L3-Frames des anderen '
         'Rufzeichens auf dem Link. Gesperrt wird nur, wenn eine kreuzende Auffälligkeit (Abbrüche oder Frames) '
         'dabei ist; L3RTT-Timeouts allein geben nur die Warnung. Ein einzelnes down (failed) zählt nicht.',
         'Counted from the warning on: L3RTT timeout, downs of both links within 60 s, L3 frames of the other '
         'call on the link. A lock needs one crossing anomaly (downs or frames); L3RTT timeouts alone only give '
         'the warning. A single down (failed) does not count.'), gui=_SHARE),
    'axip_share.allow': Doc(
        'axip_share', ('Erlaubte Adressen (Brücken)', 'Allowed addresses (bridges)'),
        ('IP:Port-Adressen, hinter denen mehrere Knoten erlaubt sind, z. B. eine transparente AXUDP-Funkbrücke.',
         'IP:port addresses with several nodes allowed behind them, e.g. a transparent AXUDP radio bridge.'),
        ('Dort gibt es weder Warnung noch Sperre. CLI: ROUTING SHARE ALLOW|DENY <ip:port>.',
         'No warning and no lock there. CLI: ROUTING SHARE ALLOW|DENY <ip:port>.'), gui=_SHARE),
    'axip_share.window': Doc(
        'axip_share', ('Zeitfenster', 'Window'),
        ('Rundsendungen und Auffälligkeiten zählen so lange.', 'Broadcasts and anomalies count this long.'),
        ('Älteres fällt heraus.', 'Older ones drop out.'), unit='min', gui=_SHARE),
    'axip_share.recheck_1': Doc(
        'axip_share', ('1. Nachprüfung', '1st recheck'),
        ('Nach so vielen Minuten Sperre wird zum ersten Mal geprüft.', 'The first check after this many minutes '
         'of lock.'),
        ('Geprüft wird ohne Funkverkehr: Hat in der Zeit nur noch ein Rufzeichen dort gesendet, ist die Sperre weg.',
         'The check sends nothing: if only one call sent there meanwhile, the lock ends.'), unit='min', gui=_SHARE),
    'axip_share.recheck_2': Doc(
        'axip_share', ('2. Nachprüfung', '2nd recheck'),
        ('Abstand zur zweiten Prüfung.', 'Interval to the second check.'),
        ('Wie die erste Nachprüfung.', 'Like the first recheck.'), unit='min', gui=_SHARE),
    'axip_share.recheck_3': Doc(
        'axip_share', ('Weitere Nachprüfungen', 'Further rechecks'),
        ('Abstand zur dritten und jeder weiteren Prüfung.', 'Interval to the third and every further check.'),
        ('Wie die erste Nachprüfung.', 'Like the first recheck.'), unit='min', gui=_SHARE),

    # ---------------------------------------------------------------- stability (PRIO 96, ROUTING_STABILITAET.md)
    'stability.mode': Doc(
        'stability', ('Betriebsart', 'Mode'),
        ('off, observe (Vorgabe) oder active.', 'off, observe (default) or active.'),
        ('observe: zählt (Stufe A), prüft die eigenen Einträge vor dem Senden und begrenzt neue Ziele je Nachbar (Stufe B); an der Wegwahl ändert sich nichts. off: nichts davon. active: dazu Hysterese, Echo-Sperre, Glättung (Stufe C) und Abwertung auffälliger Nachbarn (Stufe D).',
         'observe: counts (stage A), checks our own entries before sending and limits new destinations per neighbour (stage B); the choice of the way is unchanged. off: none of it. active: also hysteresis, echo hold-down, smoothing (stage C) and demotion of suspect neighbours (stage D).'),
        advice=('observe lassen.', 'Keep observe.'), gui=_CHECK),
    'stability.new_dest_max': Doc(
        'stability', ('Neue Ziele je Nachbar und Stunde', 'New destinations per neighbour and hour'),
        ('Mehr neue Ziele nimmt PoPT von einem Nachbarn in einer Stunde nicht an.',
         'PoPT takes no more new destinations from one neighbour within an hour.'),
        ('Updates bekannter Wege und Verlustmeldungen gelten immer. Eine WARNING je Nachbar und Stunde.',
         'Updates of known ways and loss reports always pass. One WARNING per neighbour and hour.'), gui=_STAB_VAL),
    'stability.min_hop_tt': Doc(
        'stability', ('Kleinste Laufzeit je Hop', 'Lowest time per hop'),
        ('Darunter zählt eine INP-Laufzeit als fast unmöglich (nur Zähler).',
         'Below this an INP transport time counts as nearly impossible (counter only).'),
        ('In 10 ms. Hop 10 und 11 (unbekannt) zählen nie.', 'In 10 ms. Hops 10 and 11 (unknown) never count.'),
        unit='10 ms', gui=_STAB_VAL),
    'stability.jump_factor': Doc(
        'stability', ('Sprungfaktor', 'Jump factor'),
        ('So viel besser als die letzte Meldung über denselben Nachbarn zählt als Sprung (nur Zähler).',
         'This many times better than the last report over the same neighbour counts as a jump (counter only).'),
        ('Die erste Meldung und die erste nach "unerreichbar" zählen nie.',
         'The first report and the first after "unreachable" never count.'), gui=_STAB_VAL),
    'stability.hyst_pct': Doc(
        'stability', ('Hysterese in %', 'Hysteresis in %'),
        ('Ein anderer Weg löst den aktuellen erst ab, wenn er so viel Prozent besser ist (nur active).',
         'Another way replaces the current one only when it is this many percent better (active only).'),
        ('Und zugleich um hyst_min besser. Ein Verlust schaltet immer sofort um.',
         'And at the same time better by hyst_min. A loss always switches at once.'), unit='%', gui=_STAB_VAL),
    'stability.hyst_min': Doc(
        'stability', ('Hysterese mindestens', 'Hysteresis at least'),
        ('Ein anderer Weg muss auch mindestens so viel besser sein (nur active).',
         'Another way must also be at least this much better (active only).'),
        ('In 10 ms. 0 = nur die Prozent-Regel.',
         'In 10 ms. 0 = the percent rule only.'), unit='10 ms', gui=_STAB_VAL),
    'stability.echo_hold_s': Doc(
        'stability', ('Echo-Sperre', 'Echo hold-down'),
        ('Nach dem Verlust des besten Wegs so lange nur Wege, die schon vorher bestanden (gegen Zählen bis unendlich).',
         'After the loss of the best way only ways that existed before, for this long (against count to infinity).'),
        ('In s, 0 = aus. Direkte Nachbarn und ein neuer Link, der das Ziel direkt meldet, sind ausgenommen. In observe nur gezählt.',
         'In s, 0 = off. Direct neighbours and a new link that reports the destination directly are exempt. In observe only counted.'),
        unit='s', gui=_STAB_VAL),
    'stability.report_min_s': Doc(
        'stability', ('Verbesserung höchstens alle', 'Improvement at most every'),
        ('Eine Verbesserung je Nachbar und Ziel übernimmt PoPT höchstens so oft (nur active).',
         'PoPT takes an improvement per neighbour and destination at most this often (active only).'),
        ('In s, 0 = aus. Verschlechterung, Verlust und die erste Meldung gelten sofort.',
         'In s, 0 = off. A worsening, a loss and the first report are taken at once.'), unit='s', gui=_STAB_VAL),
    'stability.demote_factor': Doc(
        'stability', ('Abwertung (Faktor)', 'Demotion (factor)'),
        ('Wege über einen auffälligen Nachbarn zählen so viel mal schlechter, wo es einen anderen Weg gibt (nur active).',
         'Ways over a suspect neighbour count this many times worse where another way exists (active only).'),
        ('1 = aus. Der Nachbar bleibt nutzbar; ein einziger Weg bleibt unverändert.',
         '1 = off. The neighbour stays usable; an only way stays unchanged.'), gui=_STAB_VAL),
    'stability.demote_hits': Doc(
        'stability', ('Abwertung ab Treffern', 'Demotion from hits'),
        ('So viele Verdachtsmeldungen eines Nachbarn in einer Stunde werten ihn ab.',
         'This many suspect reports of a neighbour in one hour demote it.'),
        ('Summe der Zähler tnn64, p3, p4 und p5. trusted, L, L+ und interne Links nie.',
         'Sum of the counters tnn64, p3, p4 and p5. Never trusted, L, L+ or internal links.'), gui=_STAB_VAL),
    'stability.release_quiet': Doc(
        'stability', ('Freigabe nach ruhigen Minuten', 'Release after quiet minutes'),
        ('Ein abgewerteter Nachbar wird frei, wenn er so lange unter der Schwelle bleibt.',
         'A demoted neighbour is released when it stays below the threshold this long.'),
        ('Einmal je Minute geprüft. Eine WARNING bei der Abwertung, eine INFO bei der Freigabe.',
         'Checked once a minute. One WARNING at the demotion, one INFO at the release.'), unit='min', gui=_STAB_VAL),
    'stability.trusted': Doc(
        'stability', ('Vertraute Nachbarn', 'Trusted neighbours'),
        ('Diese Nachbarn werden nie abgewertet.',
         'These neighbours are never demoted.'),
        ('Rufzeichen, höchstens 100.',
         'Calls, at most 100.'), gui=_CHECK),
    'stability.quarantine': Doc(
        'stability', ('Quarantäne automatisch', 'Quarantine automatically'),
        ('Ein sehr auffälliger Nachbar kommt in Quarantäne (nur active).',
         'A very suspect neighbour goes into quarantine (active only).'),
        ('Seine Wege zählen nur, wenn es keinen anderen Weg gibt, und werden nie weitergemeldet; schon gemeldete '
         'werden einmal abgemeldet. Der Link und seine Messung bleiben. Ab Werk aus: ein Teilnetz hinter dem '
         'Nachbarn kann so Wege über uns verlieren.',
         'Its ways count only without another way and are never reported on; ways already reported are withdrawn '
         'once. The link and its measurement stay. Off by default: a part of the net behind the neighbour can '
         'lose its ways over us.'), gui=_NBC),
    'stability.quarantine_hits': Doc(
        'stability', ('Quarantäne ab Treffern', 'Quarantine from hits'),
        ('So viele Verdachtsmeldungen eines Nachbarn in einer Stunde bringen ihn in Quarantäne.',
         'This many suspect reports of a neighbour in one hour put it into quarantine.'),
        ('Nur mit Quarantäne automatisch. Freigabe nach den ruhigen Minuten wie bei der Abwertung. trusted, L, '
         'L+ und interne Links nie.',
         'Only with quarantine automatically. Released after the quiet minutes as for the demotion. Never '
         'trusted, L, L+ or internal links.'), gui=_NBC),
    'stability.sysop_pn': Doc(
        'stability', ('PN an den eigenen Sysop', 'PN to the own sysop'),
        ('Eine PN an den Sysop der eigenen BBS, wenn ein Nachbar automatisch abgewertet wird oder in Quarantäne geht.',
         'A PN to the sysop of the own BBS when a neighbour is demoted or goes into quarantine automatically.'),
        ('Höchstens eine je Nachbar und Tag, nur lokal, nie geforwardet. Ohne BBS oder Sysop-Call geht nichts.',
         'At most one per neighbour and day, local only, never forwarded. Without a BBS or sysop call nothing goes.'),
        gui=_NBC),
    'stability.quarantine_calls': Doc(
        'stability', ('Quarantäne von Hand', 'Quarantine by hand'),
        ('Diese Nachbarn sind in Quarantäne, solange die Betriebsart nicht aus ist.',
         'These neighbours are in quarantine while the mode is not off.'),
        ('Rufzeichen, höchstens 100. Wirkt auch ohne Quarantäne automatisch; nie auf interne Links.',
         'Calls, at most 100. Acts also without quarantine automatically; never on internal links.'),
        gui=_NBC),

    # ---------------------------------------------------------------- reach proof (PRIO 181, ROUTING_GEGENRICHTUNG.md)
    'reach.mode': Doc(
        'reach', ('Betriebsart N-Links', 'Mode for N- links'),
        ('off, observe (Vorgabe), soft oder strict.', 'off, observe (default), soft or strict.'),
        ('observe: zeigt und protokolliert nur. soft: ohne Nachweis nur ohne anderen Weg genutzt und nie '
         'weitergemeldet. strict: ohne Nachweis unerreichbar.',
         'observe: shows and logs only. soft: without proof used only without another way and never reported '
         'on. strict: without proof unreachable.'),
        advice=('observe lassen.', 'Keep observe.'), gui=_NBC),
    'reach.auto_mode': Doc(
        'reach', ('Betriebsart Auto-Links', 'Mode for auto links'),
        ('observe (Vorgabe), soft oder strict.', 'observe (default), soft or strict.'),
        ('strict: eine fremde Station wird erst Auto-Link, wenn sie uns nennt oder uns auf L2 antwortet.',
         'strict: a stranger becomes an auto link only once it names us or answers us on L2.'), gui=_NBC),
    'reach.lost_min': Doc(
        'reach', ('Nachweis gilt', 'Proof lasts'),
        ('So lange nach dem letzten Nachweis zählt ein Link als hörend.',
         'A link counts as hearing for this long after its last proof.'),
        ('Ein Nachweis wirkt sofort, der Verlust erst nach dieser Zeit.',
         'A proof counts at once, its loss only after this time.'), unit='min', gui=_NBC),
    'reach.probe': Doc(
        'reach', ('Probe', 'Probe'),
        ('Ein unbewiesener N-Link bekommt höchstens einmal je Nachweisdauer einen Verbindungsaufbau; das UA ist '
         'der Nachweis.',
         'An unproven N- link gets at most one link setup per proof time; the UA is the proof.'),
        ('Nie für Auto-Links.', 'Never for auto links.'), gui=_NBC),
    'reach.exempt': Doc(
        'reach', ('Ausgenommene Nachbarn', 'Exempt neighbours'),
        ('Diese Nachbarn werden nie geprüft.', 'These neighbours are never checked.'),
        ('Rufzeichen, höchstens 100.', 'Calls, at most 100.'), gui=_NBC),
    'reach.ports.*': Doc(
        'reach', ('Prüfung je Port', 'Check per port'),
        ('false: auf diesem Port keine Prüfung. Fehlt der Port, wird geprüft.',
         'false: no check on this port. A port not listed is checked.'),
        ('Funk, AXIP und TCP gleich.', 'Radio, AXIP and TCP alike.'), gui=_NBC),

    # ---------------------------------------------------------------- flap damping (NETROM-110, R49)
    'flap_damp.on': Doc(
        'flap_damp', ('Wackelnde Links dämpfen', 'Damp wobbly links'),
        ('Ein Link mit vielen Abbrüchen in kurzer Zeit zählt nach dem Wiederkommen eine Zeit lang schlechter.',
         'A link with many breaks in a short time counts worse for a while after it is back.'),
        ('Wirkt auf die Wegwahl und auf die eigenen Rundsendungen, nie auf die Messung des Links. Ist der Link für '
         'ein Ziel der einzige Weg, zählt er dafür unverändert. Lokale Links (L/L+) und Links mit fest '
         'eingestellter Qualität werden nie gedämpft. Ausschalten beendet jede Dämpfung sofort. CLI: ROUTING FLAP.',
         'Acts on the choice of the way and on our own broadcasts, never on the link measurement. If the link is '
         'the only way to a destination, it counts unchanged for it. Local links (L/L+) and links with a fixed '
         'quality are never damped. Switching it off ends every damping at once. CLI: ROUTING FLAP.'),
        advice=('Aus (Vorgabe); einschalten, wenn ein wackelnder Link den Verkehr immer wieder umlenkt.',
                'Off (default); switch it on when a wobbly link keeps diverting the traffic.'), gui=_CHECK),
    'flap_damp.flaps': Doc(
        'flap_damp', ('Flaps bis zur Dämpfung', 'Flaps before damping'),
        ('So viele Flaps im Zeitfenster starten die Dämpfung.', 'This many flaps within the window start the damping.'),
        ('Ein Flap: Der Link kommt binnen 10 min nach einem Abbruch wieder.',
         'A flap: the link comes back within 10 min after a break.'), gui=_CHECK),
    'flap_damp.window': Doc(
        'flap_damp', ('Zeitfenster', 'Window'),
        ('Flaps zählen so lange.', 'Flaps count this long.'), ('Ältere fallen heraus.', 'Older ones drop out.'),
        unit='min', gui=_CHECK),
    'flap_damp.factor': Doc(
        'flap_damp', ('Startfaktor', 'Start factor'),
        ('Um so viel schlechter zählen die Wege über den Link zu Beginn.',
         'Ways over the link count this many times worse at the start.'),
        ('Faktor auf die Laufzeit; halbiert sich schrittweise bis 1.', 'Factor on the transport time; halves step '
         'by step down to 1.'), gui=_CHECK),
    'flap_damp.factor_max': Doc(
        'flap_damp', ('Höchster Faktor', 'Highest factor'),
        ('Jeder weitere Flap verdoppelt den Faktor bis hierhin.', 'Every further flap doubles the factor up to this.'),
        ('Mindestens so groß wie der Startfaktor.', 'At least as high as the start factor.'), gui=_CHECK),
    'flap_damp.step': Doc(
        'flap_damp', ('Schritt', 'Step'),
        ('Nach so vielen Minuten ohne Flap halbiert sich der Faktor.',
         'After this many minutes without a flap the factor halves.'),
        ('Bei Faktor 1 endet die Dämpfung.', 'At factor 1 the damping ends.'), unit='min', gui=_CHECK),

    # ---------------------------------------------------------------- route check
    'check.passive': Doc(
        'check', ('Beobachten', 'Watch'), ('Gelingende und scheiternde L4-Verbindungen zählen als Prüfung, ohne Funkverkehr.',
                                           'Working and failing L4 connections count as checks, without radio traffic.'),
        ('Ein L4-Fehlschlag macht den Weg verdächtig (nur Beobachtung, kein Funkverkehr). Gesperrt wird nie allein '
         'durch L4: Dafür braucht es mindestens eine automatische NRR-Prüfung. Ohne neuen Fehler im Fehler-Zeitfenster '
         'verfällt der Verdacht wieder.',
         'An L4 failure makes the way suspect (watching only, no radio traffic). L4 alone never locks: that needs at '
         'least one automatic NRR check. Without a new failure within the failure window the suspicion expires.'),
        advice=(
            'Eingeschaltet lassen (Vorgabe): kostet keinen Funkverkehr.',
            'Leave it on (default): it costs no radio traffic.'),
        effect=(
            'Kein Funkverkehr; aus: Verbindungserfolge und -fehler zählen nicht mehr, nur noch NRR-Prüfungen.',
            'No radio traffic; off: connection successes and failures no longer count, only NRR checks.'),
        gui=_CHECK),
    'check.on_demand': Doc(
        'check', ('Bei Verdacht prüfen', 'Check on suspicion'), ('Ein verdächtiger Weg wird mit NRR nachgeprüft.',
                                                                 'A suspect way is checked again with NRR.'),
        ('Sendet NRR-Frames über den Weg; begrenzt durch Mindestabstand und Byte-Budget.',
         'Sends NRR frames over the way; limited by the minimum gap and the byte budget.'),
        effect=(
            'Jede Prüfung sendet NRR-Frames über alle Hops des Wegs.',
            'Every check sends NRR frames over all hops of the way.'),
        advice=(
            'Ab Werk aus. Einschalten, wenn tote Wege gesperrt werden sollen; dann zusammen mit „Tote Wege '
             'sperren“.',
            'Off by default. Switch it on when dead ways shall be locked; then together with "lock dead ways".'),
        gui=_CHECK),
    'check.cyclic': Doc(
        'check', ('Zyklisch prüfen', 'Cyclic check'), ('Auch unverdächtige Ziele werden regelmäßig mit NRR geprüft.',
                                                       'Unsuspicious destinations are also checked regularly with NRR.'),
        ('Je Ziel höchstens alle „Abstand je Ziel“ Stunden.', 'Per destination at most every "interval per '
         'destination" hours.'), ('Belastet den Kanal dauerhaft; im Live-Netz zurückhaltend.', 'Loads the channel '
                                  'permanently; use with care in the live network.'),
        advice=(
            'Ab Werk aus. Nur auf schnellen Links (AXIP, Internet) einschalten, mit „Geprüfte Links“ eingegrenzt.',
            'Off by default. Switch it on only on fast links (AXIP, internet), limited with "checked links".'),
        gui=_CHECK),
    'check.alternatives': Doc(
        'check', ('Ersatzwege mitprüfen', 'Check alternatives too'),
        ('Bei Verdacht werden auch die anderen Wege zum Ziel geprüft.', 'On suspicion the other ways to the '
         'destination are checked too.'), ('Hilft zu entscheiden, welcher Weg übernimmt.', 'Helps to decide which '
                                           'way takes over.'),
        effect=(
            'Mehr NRR-Frames je Verdacht, im Rahmen von Byte-Budget und Mindestabstand.',
            'More NRR frames per suspicion, within the byte budget and the minimum gap.'),
        advice=(
            'Eingeschaltet lassen (Vorgabe).',
            'Leave it on (default).'),
        gui=_CHECK),
    'check.effect': Doc(
        'check', ('Tote Wege sperren', 'Lock dead ways'),
        ('Ein toter Weg bekommt Qualität 0, Meldungen des Nachbarn für dieses Ziel werden ignoriert.',
         'A dead way gets quality 0, reports of the neighbour for that destination are ignored.'),
        ('Ohne Haken wird nur angezeigt („tot, ignoriert“). Manuelle Sperren wirken immer.',
         'Without it the state is only shown ("dead, ignored"). Manual locks always act.'),
        effect=(
            'Ein: Der Verkehr zum Ziel geht über den nächstbesten Weg, auch für laufende Verbindungen.',
            'On: traffic to the destination goes over the next best way, running connections too.'),
        advice=(
            'Ab Werk aus. Erst einschalten, wenn die Anzeige („tot, ignoriert“) eine Weile plausibel war.',
            'Off by default. Switch it on only after the display ("dead, ignored") was plausible for a while.'),
        gui=_CHECK),
    'check.history': Doc(
        'check', ('Verlauf speichern', 'Keep history'), ('Ereignisse der Prüfung in data/routing speichern.',
                                                         'Store the check events in data/routing.'),
        ('Monatsdateien; ältere als „Verlauf aufbewahren“ werden gelöscht.', 'Monthly files; files older than '
         '"keep history" are deleted.'),
        effect=(
            'Kein Funkverkehr; nur Plattenplatz in data/routing.',
            'No radio traffic; only disk space in data/routing.'),
        advice=(
            'Eingeschaltet lassen (Vorgabe): Ohne Verlauf lässt sich eine Sperre später nicht nachvollziehen.',
            'Leave it on (default): without history a lock cannot be traced later.'),
        gui=_CHECK),
    'check.verify': Doc(
        'check', ('Nachprüfung', 'Verification'),
        ('Ein manuelles „no route“/„loop“ sperrt nicht sofort, sondern nach einer automatischen Nachprüfung.',
         'A manual "no route"/"loop" does not lock at once but after one automatic check.'),
        ('Kurz vor dem Ende einer Sperre geht außerdem eine NRR über den gesperrten Nachbarn.',
         'Shortly before a lock ends one NRR also goes over the locked neighbour.'),
        effect=(
            'Ein: je manueller Meldung und vor einem Sperrende eine NRR-Prüfung, auch wenn „Bei Verdacht prüfen“ '
             'aus ist. Aus: ein manuelles „no route“/„loop“ macht den Weg sofort tot.',
            'On: one NRR check per manual report and before a lock ends, even with "check on suspicion" off. '
             'Off: a manual "no route"/"loop" makes the way dead at once.'),
        advice=(
            'Eingeschaltet lassen (Vorgabe): Eine einzelne Fehlmessung sperrt so keinen guten Weg.',
            'Leave it on (default): a single wrong measurement then locks no good way.'),
        gui=_CHECK),
    'check.backoff': Doc(
        'check', ('Sperre verdoppeln', 'Double the lock'),
        ('Jede neue Sperre desselben Wegs nach gescheiterter Bewährung dauert doppelt so lang.',
         'Every new lock of the same way after a failed probation lasts twice as long.'),
        ('Bis zur längsten Sperre; eine bestandene Bewährung setzt zurück.', 'Up to the longest lock; a passed '
         'probation resets it.'),
        effect=(
            'Ein: Ein immer wieder scheiternder Weg wird seltener geprüft und bleibt länger gesperrt. Aus: jede '
             'Sperre dauert gleich lang.',
            'On: a way that keeps failing is checked less often and stays locked longer. Off: every lock lasts the '
             'same time.'),
        advice=(
            'Eingeschaltet lassen (Vorgabe): spart Prüfverkehr auf dauerhaft kaputten Wegen.',
            'Leave it on (default): saves check traffic on ways that stay broken.'),
        gui=_CHECK),
    'check.min_gap': Doc('check', ('Mindestabstand', 'Minimum gap'), ('Zwischen zwei NRR-Prüfungen liegt mindestens so viel Zeit.',
                                                                    'At least this much time lies between two NRR checks.'),
                         ('Gilt für alle Ziele zusammen; es läuft immer nur eine Prüfung. Mit eigenem Abstand der '
                          'zyklischen Prüfung gilt er nur noch für Nachprüfungen, Gegenproben und Prüfungen bei '
                          'Bedarf.', 'Applies to all destinations together; only one check runs at a time. With an '
                          'own gap of the cyclic check it only applies to rechecks, verifications and on-demand '
                          'checks.'),
        advice=(
            'Vorgabe 60 s; auf langsamen Funkwegen eher größer.',
            'Default 60 s; on slow radio ways rather larger.'),
        effect=(
            'Größer: weniger Prüfverkehr, tote Wege werden später erkannt.',
            'Larger: less check traffic, dead ways are found later.'),
        unit='s', gui=_CHECK),
    'check.per_dest': Doc('check', ('Abstand je Ziel', 'Interval per destination'),
                          ('Dasselbe Ziel wird höchstens alle so viele Stunden geprüft.',
                           'The same destination is checked at most every that many hours.'),
                          ('Gilt für zyklische Prüfungen und Ersatzwege, nicht für Nachprüfungen.',
                           'Applies to cyclic checks and alternatives, not to rechecks.'),
        effect=(
            'Kleiner: mehr zyklischer Prüfverkehr je Ziel.',
            'Smaller: more cyclic check traffic per destination.'),
        advice=(
            'Vorgabe 6 h beibehalten; wirkt nur mit „Zyklisch prüfen“ oder „Ersatzwege mitprüfen“.',
            'Keep the default 6 h; it only acts with "cyclic check" or "check alternatives too".'),
        unit='h', gui=_CHECK),
    'check.bytes_hour': Doc('check', ('Byte-Budget je Stunde', 'Byte budget per hour'),
                            ('So viele Bytes dürfen automatische NRR-Prüfungen je Stunde auf allen Hops zusammen kosten.',
                             'Automatic NRR checks may cost this many bytes per hour on all hops together.'),
                            ('PoPT schätzt die Kosten vorher und lässt Prüfungen aus, die das Budget sprengen. '
                             'Routenverfolgungen von Hand zählen nicht hinein; sie stehen getrennt im Reiter Prüfung.',
                             'PoPT estimates the cost beforehand and skips checks that would exceed the budget. Manual '
                             'route traces do not count; they are shown apart in the tab Check.'),
        advice=(
            'Vorgabe 4000 B je Stunde; über Funk nicht erhöhen.',
            'Default 4000 B per hour; do not raise it over radio.'),
        effect=(
            'Harte Obergrenze für den gesamten Prüfverkehr; ist sie erreicht, pausiert die Prüfung („budget“).',
            'Hard upper limit for all check traffic; when it is reached the check pauses ("budget").'),
        unit='B', gui=_CHECK),
    'check.timeout': Doc('check', ('Antwort-Timeout', 'Answer timeout'), ('So lange wartet PoPT auf die NRR-Antwort.',
                                                                          'PoPT waits this long for the NRR answer.'),
                         ('Keine Antwort zählt als Fehlschlag.', 'No answer counts as a failure.'),
        advice=(
            'Vorgabe 120 s; länger, wenn Wege über mehrere langsame Funk-Hops gehen.',
            'Default 120 s; longer when ways run over several slow radio hops.'),
        effect=(
            'Zu kurz: langsame, aber gute Wege gelten als gescheitert.',
            'Too short: slow but good ways count as failed.'),
        unit='s', gui=_CHECK),
    'check.fail_count': Doc('check', ('Fehler bis „tot“', 'Failures until "dead"'),
                            ('So viele Fehlschläge im Zeitfenster machen einen Weg tot.',
                             'This many failures within the window make a way dead.'),
                            ('Mindestens einer davon muss aus einer automatischen NRR-Prüfung stammen. So viele '
                             'automatische Prüfungen in Folge ohne ok dazwischen machen ebenfalls tot, auch über das '
                             'Zeitfenster hinaus. „no route“ in der Antwort macht sofort tot; „loop“ und „nicht '
                             'erreicht“ zählen wie ein Timeout.',
                             'At least one of them must come from an automatic NRR check. As many automatic checks in '
                             'a row without an ok in between make it dead too, also beyond the window. "no route" in '
                             'the answer makes it dead at once; "loop" and "not reached" count like a timeout.'),
        advice=(
            'Vorgabe 3; kleiner sperrt schneller, aber auch bei kurzen Störungen.',
            'Default 3; smaller locks faster, but also on short disturbances.'),
        effect=(
            'Kleiner: Wege werden schneller tot und gesperrt.',
            'Smaller: ways become dead and locked sooner.'),
        gui=_CHECK),
    'check.fail_window': Doc('check', ('Fehler-Zeitfenster', 'Failure window'), ('Zeitfenster für „Fehler bis tot“.',
                                                                                  'Window for "failures until dead".'),
                             ('Ältere Fehlschläge zählen nicht mehr. Ausnahme: Automatische NRR-Prüfungen, die '
                              'nacheinander ohne ok scheitern, zählen ohne Fenster. Ohne neuen Fehler im Fenster '
                              'verfällt ein Verdacht. Passen die Nachprüfungen nicht ins Fenster, zeigt der Reiter '
                              'Prüfung einen Hinweis.',
                              'Older failures no longer count. Exception: automatic NRR checks failing one after the '
                              'other without an ok count without the window. Without a new failure within the window a '
                              'suspicion expires. If the rechecks do not fit into the window, the tab Check shows a '
                              'note.'),
        effect=(
            'Größer: auch verstreute Fehlschläge machen einen Weg tot; bestimmt auch den automatischen '
             'Nachprüf-Abstand.',
            'Larger: scattered failures make a way dead too; it also sets the automatic recheck interval.'),
        advice=(
            'Vorgabe 30 min beibehalten.',
            'Keep the default 30 min.'),
        unit='min', gui=_CHECK),
    'check.ok_count': Doc('check', ('Erfolge bis „ok“', 'Successes until "ok"'),
                          ('So viele erfolgreiche Prüfungen geben einen toten Weg wieder frei.',
                           'This many successful checks release a dead way.'),
                          ('Eine neue Meldung nach einer Abmeldung gibt ebenfalls frei.', 'A new report after a '
                           'withdrawal releases it too.'),
        effect=(
            'Größer: Ein toter Weg bleibt länger aus dem Verkehr.',
            'Larger: a dead way stays out of service longer.'),
        advice=(
            'Vorgabe 2 beibehalten.',
            'Keep the default 2.'),
        gui=_CHECK),
    'check.max_block': Doc('check', ('Sperrdauer', 'Lock time'), ('Jede Sperre endet spätestens nach dieser Zeit.',
                                                                  'Every lock ends after this time at the latest.'),
                           ('Mit Backoff wird sie bei Wiederholung länger.', 'With backoff it grows on repetition.'),
        effect=(
            'Länger: weniger Nachprüfungen, ein wieder heiler Weg bleibt aber länger gesperrt.',
            'Longer: fewer rechecks, but a way that works again stays locked longer.'),
        advice=(
            'Vorgabe 120 min beibehalten.',
            'Keep the default 120 min.'),
        unit='min', gui=_CHECK),
    'check.keep_days': Doc('check', ('Verlauf aufbewahren', 'Keep history'), ('Alter, ab dem Verlaufsdateien gelöscht werden.',
                                                                             'Age from which history files are deleted.'),
                           ('Betrifft data/routing.', 'Concerns data/routing.'),
        effect=(
            'Kein Funkverkehr; nur Plattenplatz.',
            'No radio traffic; only disk space.'),
        advice=(
            'Vorgabe 180 Tage; bei wenig Platz kürzer.',
            'Default 180 days; shorter when space is short.'),
        unit='d', gui=_CHECK),
    'check.probation_factor': Doc('check', ('Bewährung: Startfaktor', 'Probation: start factor'),
                                  ('Ein freigegebener Weg gilt zunächst als so viel mal langsamer.',
                                   'A released way first counts as this many times slower.'),
                                  ('Der Faktor halbiert sich je Stufe bis 1, nur wenn es einen anderen Weg gibt. Ein '
                                   'Fehler in der Bewährung sperrt wieder.',
                                   'The factor halves per step down to 1, only if another way exists. A failure '
                                   'during probation locks again.'),
        effect=(
            'Größer: Ein freigegebener Weg bekommt anfangs weniger Verkehr; das gilt auch für die Meldungen an '
             'andere Knoten.',
            'Larger: a released way gets less traffic at first; this also applies to the reports to other nodes.'),
        advice=(
            'Vorgabe 4 beibehalten.',
            'Keep the default 4.'),
        gui=_CHECK),
    'check.probation_step': Doc('check', ('Bewährung: Stufe', 'Probation: step'), ('Minuten je Halbierung des Faktors.',
                                                                                   'Minutes per halving of the factor.'),
                                ('Nur mit „Tote Wege sperren“.', 'Only with "lock dead ways".'),
        effect=(
            'Länger: Die Bewährung dauert länger, der Weg kommt langsamer zurück.',
            'Longer: the probation lasts longer, the way comes back more slowly.'),
        advice=(
            'Vorgabe 10 min beibehalten.',
            'Keep the default 10 min.'),
        unit='min', gui=_CHECK),
    'check.backoff_max': Doc('check', ('Längste Sperre (Backoff)', 'Longest lock (backoff)'),
                             ('Obergrenze für verdoppelte Sperren.', 'Upper limit for doubled locks.'),
                             ('Nur mit „Sperre verdoppeln“.', 'Only with "double the lock".'),
        effect=(
            'Größer: Ein dauerhaft kaputter Weg wird seltener geprüft.',
            'Larger: a way that stays broken is checked less often.'),
        advice=(
            'Vorgabe 1440 min (1 Tag) beibehalten.',
            'Keep the default 1440 min (1 day).'),
        unit='min', gui=_CHECK),
    'check.recheck_min': Doc('check', ('Nachprüfen alle', 'Recheck every'),
                             ('Abstand zwischen zwei Nachprüfungen eines verdächtigen Wegs; 0 = automatisch.',
                              'Interval between two rechecks of a suspect way; 0 = automatic.'),
                             ('Automatisch = Fehler-Zeitfenster geteilt durch „Fehler bis tot“, nie kürzer als der '
                              'Mindestabstand.',
                              'Automatic = failure window divided by "failures until dead", never shorter than '
                              'the minimum gap.'),
        effect=(
            'Kleiner: Ein verdächtiger Weg wird schneller entschieden, mit mehr Prüfverkehr.',
            'Smaller: a suspect way is decided faster, with more check traffic.'),
        advice=(
            'Auf 0 (automatisch) lassen.',
            'Leave it at 0 (automatic).'),
        unit='min', cli='ROUTING CHECK RECHECK', gui=_CHECK),
    'check.cyclic_gap': Doc('check', ('Abstand zyklische Prüfung', 'Gap of the cyclic check'),
                            ('Abstand zwischen zwei zyklischen Prüfungen; 0 = wie bisher (Mindestabstand).',
                             'Gap between two cyclic checks; 0 = as before (minimum gap).'),
                            ('Eigener Abstand der zyklischen Prüfung, getrennt vom Mindestabstand. So laufen die '
                             'zyklischen Prüfungen seltener, und die Nachprüfungen verdächtiger Wege bleiben schnell. '
                             'Bei 0 wartet eine zyklische Prüfung wie bisher den Mindestabstand nach jeder Prüfung. '
                             'Jedes Ziel wird weiterhin höchstens einmal je Abstand „Jedes Ziel alle“ geprüft.',
                             'Own gap of the cyclic check, separate from the minimum gap. The cyclic checks run less '
                             'often while the rechecks of suspect ways stay fast. At 0 a cyclic check waits the '
                             'minimum gap after every check, as before. Each destination is still checked at most '
                             'once per "each destination every".'),
        effect=(
            'Größer: weniger zyklischer Prüfverkehr; Nachprüfungen bleiben beim Mindestabstand.',
            'Larger: less cyclic check traffic; rechecks keep the minimum gap.'),
        advice=(
            'Auf 0 lassen oder größer als den Mindestabstand wählen, z. B. 600 s.',
            'Leave it at 0 or choose more than the minimum gap, e.g. 600 s.'),
        unit='s', cli='ROUTING CHECK CYCLICGAP', gui=_CHECK),
    'check.links': Doc('check', ('Geprüfte Links', 'Checked links'), ('Nur Wege über diese Links prüfen; leer = alle.',
                                                                      'Check only ways over these links; empty = all.'),
                       ('Schützt langsame Links vor NRR-Verkehr.', 'Keeps NRR traffic off slow links.'),
        advice=(
            'Langsame Funklinks hier weglassen, wenn sie keinen Prüfverkehr tragen sollen.',
            'Leave slow radio links out here when they shall carry no check traffic.'),
        effect=(
            'Wege über nicht aufgeführte Links werden weder bei Verdacht noch zyklisch geprüft; Beobachten und '
             'Nachprüfungen wirken dort weiter.',
            'Ways over links not listed are checked neither on suspicion nor cyclically; watching and '
             'verification still act there.'),
        cli='ROUTING CHECK LINKS', gui=_CHECK),
    'check.blocked': Doc('check', ('Manuelle Sperren', 'Manual locks'), ('Paare aus Ziel und Nachbar, die immer gesperrt sind.',
                                                                         'Pairs of destination and neighbour that are always locked.'),
                         ('Wirken unabhängig von „Tote Wege sperren“. Im Sperren-Kurzzeichen R.',
                          'Act independently of "lock dead ways". Lock mark R.'),
        effect=(
            'Der Verkehr zum Ziel meidet diesen Nachbarn, bis die Sperre entfernt wird.',
            'Traffic to the destination avoids this neighbour until the lock is removed.'),
        advice=(
            'Nur für bekannte Dauerfehler; vorübergehende Probleme regelt die Prüfung selbst.',
            'Only for known permanent faults; temporary problems are handled by the check itself.'),
        cli='ROUTING BLOCK|UNBLOCK', gui=_CHECK),

    # ---------------------------------------------------------------- IP
    'ip.my_ip': Doc('ip', ('Eigene IP-Adresse', 'Own IP address'), ('IP-Adresse des Knotens; leer = IP aus.',
                                                                     'IP address of the node; empty = IP off.'),
                    ('Wird an INP-Nachbarn gemeldet (außer an Links ohne IP-Optionen).', 'Reported to INP neighbours '
                     '(except links without IP options).'), origin='TheNetNode IPA', cli='IPADDR', gui=_IP),
    'ip.my_bits': Doc('ip', ('Eigenes Netz (Bits)', 'Own subnet (bits)'), ('Präfixlänge des eigenen Netzes; 0 ohne Adresse.',
                                                                           'Prefix length of the own subnet; 0 without address.'),
                      ('Bestimmt, welches Netz PoPT als eigenes meldet.', 'Decides which subnet PoPT reports as its own.'),
                      origin='TheNetNode IPA', gui=_IP, rng=(0, 32)),
    'ip.kernel.enabled': Doc('ip', ('TUN zum Rechner', 'TUN to the host'), ('IP-Verkehr über ein TUN-Gerät an das Betriebssystem geben.',
                                                                            'Pass IP traffic to the operating system over a TUN device.'),
                             ('Braucht Rechte zum Anlegen des Geräts.', 'Needs the right to create the device.'),
        advice=(
            'Nur einschalten, wenn der Rechner selbst ins IP-Netz über Funk soll.',
            'Switch it on only when the host itself shall reach the IP network over radio.'),
        cli='KERNELIF', gui=_IP),
    'ip.kernel.dev': Doc('ip', ('TUN-Gerät', 'TUN device'), ('Name des TUN-Geräts, höchstens 15 Zeichen.',
                                                             'Name of the TUN device, at most 15 characters.'),
                         ('Vorgabe popt0.', 'Default popt0.'), gui=_IP),
    'ip.kernel.ip': Doc('ip', ('IP der Rechnerseite', 'IP of the host side'), ('Adresse des Rechners am TUN-Gerät.',
                                                                              'Address of the host at the TUN device.'),
                        ('PoPT legt dafür eine Route zum Rechner an.', 'PoPT adds a route to the host for it.'), gui=_IP),
    'ip.kernel.bits': Doc('ip', ('Netz der Rechnerseite (Bits)', 'Subnet of the host side (bits)'),
                          ('Präfixlänge der Route zum Rechner.', 'Prefix length of the route to the host.'),
                          ('32 = nur der Rechner selbst.', '32 = only the host itself.'), gui=_IP, rng=(1, 32)),
    'ip.no_ip_links': Doc('ip', ('Links ohne IP-Optionen', 'Links without IP options'),
                          ('An diese Links keine IP-Angaben in INP-Meldungen.', 'No IP data in INP reports to these links.'),
                          ('Für Nachbarn, die mit den Optionen nicht umgehen können.', 'For neighbours that cannot '
                           'handle the options.'), gui=_IP),
    'ip.servers.*.on': Doc('ip', ('Server über NET/ROM-IP', 'Server on the NET/ROM IP'), ('Der Server hört zusätzlich auf der Rechnerseite des TUN-Geräts.', 'The server also listens on the host side of the TUN device.'),
                           ('Vorgabe aus. Nur Absender aus den erlaubten Netzen; nie lokal; kein TLS über Funk. Nicht für Fern-GUI und System-Web.', 'Default off. Only senders from the allowed nets; never local; no TLS over radio. Not for the remote GUI and the system web.'), advice=('Passwörter gehen im Klartext über Funk, jeder kann mitlesen: ein eigenes Passwort nehmen. Servernamen: web.bbs, pop3, nntp, smtp, telnet.<Port-Nr>.',
                                   'Passwords go over radio in plain text, readable by anyone: use a password of its own. Server names: web.bbs, pop3, nntp, smtp, telnet.<port id>.'),
                           gui=_IP),
    'ip.servers.*.port': Doc('ip', ('Port über NET/ROM-IP', 'Port on the NET/ROM IP'), ('TCP-Port des Servers auf der Rechnerseite des TUN-Geräts.', 'TCP port of the server on the host side of the TUN device.'),
                             ('Solange ein Server an ist, ist vom Funk aus nur dieser Port des Rechners erreichbar.', 'Only this port of the host is reachable from radio while a server is on.'), gui=_IP, rng=(0, 65535)),
    'ip.allowed_nets': Doc('ip', ('Erlaubte Netze für die Server', 'Allowed nets for the servers'), ('Absender, die ein Server über NET/ROM-IP annimmt (a.b.c.d/bits).', 'Senders a server on the NET/ROM IP takes (a.b.c.d/bits).'),
                           ('Leer = das eigene Netz (eigene IP-Adresse und Bits). Loopback nie.', 'Empty = the own net (own IP address and bits). Loopback never.'), gui=_IP),
    'ip.limits.arp_per_min': Doc('ip', ('ARP-Anfragen je Minute', 'ARP requests per minute'),
                                 ('Höchstens so viele ARP-Anfragen je Ziel und Minute.', 'At most this many ARP requests '
                                  'per destination and minute.'), ('Schützt den Funkkanal.', 'Protects the radio channel.'),
        advice=(
            'Vorgabe 1 beibehalten; über Funk nicht erhöhen.',
            'Keep the default 1; do not raise it over radio.'),
        gui=_IP),
    'ip.limits.icmp_per_sec': Doc('ip', ('ICMP-Antworten je Sekunde', 'ICMP replies per second'),
                                  ('Höchstens so viele ICMP-Fehlermeldungen je Sekunde; 0 = keine.',
                                   'At most this many ICMP error messages per second; 0 = none.'),
                                  ('Schützt vor Last durch fehlerhafte Pakete.', 'Protects against load from bad packets.'),
        advice=(
            'Vorgabe 1 beibehalten.',
            'Keep the default 1.'),
        gui=_IP),
    'ip.limits.netrom_queue': Doc('ip', ('IP-Frames in der Warteschlange', 'IP frames in the queue'),
                                  ('Ist der Sendepuffer des Links voller, wird ein IP-Datagramm verworfen; 0 = ohne Grenze.',
                                   'If the send buffer of the link holds more frames, an IP datagram is dropped; 0 = no limit.'),
                                  ('Weitere werden verworfen statt den Kanal zu verstopfen.', 'Further ones are dropped '
                                   'instead of clogging the channel.'),
        advice=(
            'Vorgabe 16; auf langsamen Funklinks eher kleiner, damit NET/ROM-Verkehr nicht hinter IP wartet.',
            'Default 16; rather smaller on slow radio links so that NET/ROM traffic does not wait behind IP.'),
        gui=_IP),
    'ip.limits.rx_max_info': Doc('ip', ('Längster IP-UI-Frame', 'Longest IP UI frame'),
                                 ('Längere IP-Datagramme in einem UI-Frame werden verworfen; 0 = ohne Grenze. '
                                  'Zusammengesetzte Datagramme auf Interlinks zählen nicht.',
                                  'Longer IP datagrams in one UI frame are dropped; 0 = no limit. Datagrams '
                                  'reassembled on interlinks do not count.'),
                                 ('Wie TNN: nimmt aus Rücksicht auf FlexNet nur 256 Byte an.',
                                  'Like TNN: takes only 256 bytes for FlexNet compatibility.'),
        origin='TheNetNode',
        advice=(
            'Vorgabe 256 beibehalten; nur für Nachbarn mit größeren Frames erhöhen oder 0 setzen.',
            'Keep the default 256; raise it or set 0 only for neighbours that send longer frames.'),
        gui=_IP),
    'ip.limits.ax25_mtu': Doc('ip', ('IP-MTU auf AX.25', 'IP MTU on AX.25'),
                              ('Längere IP-Datagramme werden auf AX.25-Ports in Fragmente dieser Größe geteilt; '
                               '0 = ungeteilt wie früher.',
                               'Longer IP datagrams are fragmented to this size on AX.25 ports; 0 = not fragmented '
                               'as before.'),
                              ('Fragmente nach RFC 791; mit gesetztem DF geht ICMP „fragmentation needed“ zurück. '
                               'Werte unter 68 gelten als 68. Gegenstellen (PoPT, TNN) nehmen ab Werk nur 256 Byte '
                               'je UI-Frame an.',
                               'Fragments as in RFC 791; with DF set, ICMP "fragmentation needed" goes back. Values '
                               'below 68 count as 68. Peers (PoPT, TNN) take only 256 bytes per UI frame by default.'),
        advice=(
            'Vorgabe 256 beibehalten; nur erhöhen, wenn alle Gegenstellen auf dem Port längere Frames annehmen.',
            'Keep the default 256; raise it only if every peer on the port takes longer frames.'),
        gui=_IP),
    'ip.limits.reasm_timeout': Doc('ip', ('Wartezeit IP-Fragmente', 'IP fragment wait'),
                                   ('So lange wartet ein Fragment an die eigene Adresse auf die übrigen Teile.',
                                    'How long a fragment to the own address waits for the other parts.'),
                                   ('PoPT setzt Datagramme an die eigene Adresse zusammen (RFC 791). Fehlt nach '
                                    'dieser Zeit noch ein Teil, wird alles verworfen; war das erste Fragment da, '
                                    'geht ICMP „time exceeded“ (Code 1) zurück. Ein Datagramm hat höchstens '
                                    '65535 Byte, alle Puffer zusammen höchstens 256 KiB. Steht in IPSTAT als '
                                    'ipReasmTimeout.',
                                    'PoPT reassembles datagrams to the own address (RFC 791). If a part is still '
                                    'missing after this time, all is dropped; if the first fragment was there, ICMP '
                                    '"time exceeded" (code 1) goes back. A datagram has 65535 bytes at most, all '
                                    'buffers together 256 KiB at most. Shown in IPSTAT as ipReasmTimeout.'),
        advice=('Vorgabe 30 s beibehalten; auf langsamen Wegen mit vielen Fragmenten länger.',
                'Keep the default 30 s; longer on slow paths with many fragments.'),
        gui=_IP),
    'ip.ports.*.ip': Doc('ip', ('IP auf dem Port', 'IP on the port'), ('IP-Datagramme auf diesem Port zulassen.',
                                                                      'Allow IP datagrams on this port.'),
                         ('Vorgabe an.', 'Default on.'),
        advice=(
            'Auf Ports ohne IP-Nutzer abschalten.',
            'Switch it off on ports without IP users.'),
        origin='TheNetNode IPpar ipMode', gui=_IP),
    'ip.ports.*.arp': Doc('ip', ('ARP auf dem Port', 'ARP on the port'), ('ARP auf diesem Port zulassen.',
                                                                         'Allow ARP on this port.'),
                          ('Vorgabe an.', 'Default on.'),
        advice=(
            'Auf Ports ohne IP-Nutzer abschalten.',
            'Switch it off on ports without IP users.'),
        origin='TheNetNode IPpar ipMode', gui=_IP),
    'ip.routes.*.dest': Doc('ip', ('Ziel', 'Destination'), ('Zielnetz der Route.', 'Destination network of the route.'),
                            ('0.0.0.0 mit 0 Bits = Standardroute.', '0.0.0.0 with 0 bits = default route.'),
                            origin='TheNetNode IPR', cli='IPROUTE', gui=_IP),
    'ip.routes.*.bits': Doc('ip', ('Bits', 'Bits'), ('Präfixlänge des Zielnetzes.', 'Prefix length of the destination.'),
                            ('0–32.', '0–32.'), origin='TheNetNode IPR', gui=_IP, rng=(0, 32)),
    'ip.routes.*.iface': Doc('ip', ('Schnittstelle', 'Interface'), ('NETROM, KERNEL oder eine Port-Nummer.',
                                                                    'NETROM, KERNEL or a port number.'),
                             ('NETROM schickt über das Netz, KERNEL an den Rechner, ein Port direkt per AX.25.',
                              'NETROM sends over the network, KERNEL to the host, a port directly over AX.25.'),
                             origin='TheNetNode IPR', gui=_IP),
    'ip.routes.*.gateway': Doc('ip', ('Gateway', 'Gateway'), ('Nächster Router; leer = Ziel direkt.',
                                                              'Next router; empty = destination directly.'),
                               ('Muss über die Schnittstelle erreichbar sein.', 'Must be reachable over the interface.'),
                               origin='TheNetNode IPR', gui=_IP),
    'ip.routes.*.metric': Doc('ip', ('Metrik', 'Metric'), ('Wird mitgeführt und angezeigt.', 'Kept and shown.'),
                              ('Für die Wegwahl nutzt PoPT die längste passende Präfixlänge.', 'For the choice of '
                               'way PoPT uses the longest matching prefix.'), origin='TheNetNode IPR', gui=_IP),
    'ip.routes.*.dynamic': Doc('ip', ('Dynamisch', 'Dynamic'), ('Kennzeichen D wie bei TheNetNode.',
                                                                'Flag D as in TheNetNode.'),
                               ('Wird mitgeführt und angezeigt.', 'Kept and shown.'), origin='TheNetNode IPR', gui=_IP),
    'ip.arp.*.ip': Doc('ip', ('IP-Adresse', 'IP address'), ('Adresse, zu der der Eintrag das Rufzeichen liefert.',
                                                            'Address the entry gives the call for.'),
                       ('Statische Einträge veralten nie.', 'Static entries never expire.'), origin='TheNetNode ARP',
                       cli='ARP', gui=_IP),
    'ip.arp.*.iface': Doc('ip', ('Schnittstelle', 'Interface'), ('NETROM oder eine Port-Nummer.', 'NETROM or a port number.'),
                          ('Port: direkt per AX.25; NETROM: über das Netz.', 'Port: directly over AX.25; NETROM: over '
                           'the network.'), origin='TheNetNode ARP', gui=_IP),
    'ip.arp.*.call': Doc('ip', ('Rufzeichen', 'Call'), ('AX.25-Rufzeichen zur IP-Adresse.', 'AX.25 call of the IP address.'),
                         ('Bei NETROM der Zielknoten.', 'With NETROM the destination node.'), origin='TheNetNode ARP',
                         gui=_IP),
    'ip.arp.*.digis': Doc('ip', ('Digipeater', 'Digipeaters'), ('Höchstens zwei Digipeater.', 'At most two digipeaters.'),
                          ('Nur bei Port-Schnittstelle.', 'Only with a port interface.'), origin='TheNetNode ARP', gui=_IP),
    'ip.arp.*.mode': Doc('ip', ('Sendeart', 'Send mode'), ('0 nach TOS, 1 Datagramm (UI), 2 Verbindung (VC).',
                                                          '0 by TOS, 1 datagram (UI), 2 connection (VC).'),
                         ('0: „Zuverlässigkeit“ ohne „geringe Verzögerung“ im TOS geht per Verbindung, sonst per UI.',
                          '0: "reliability" without "low delay" in the TOS goes by connection, else by UI.'),
        effect=(
            'UI kostet weniger Kanalzeit, Verbindungen (VC) wiederholen verlorene Frames.',
            'UI takes less channel time, connections (VC) repeat lost frames.'),
        advice=(
            '0 (nach TOS) beibehalten; VC nur für gestörte Funkwege.',
            'Keep 0 (by TOS); VC only for disturbed radio ways.'),
        origin='TheNetNode ARP', gui=_IP),
    'ip.arp.*.publish': Doc('ip', ('Veröffentlichen', 'Publish'), ('PoPT beantwortet ARP-Anfragen für diese Adresse (Proxy-ARP).',
                                                                   'PoPT answers ARP requests for this address (proxy ARP).'),
                            ('Für Stationen, die selbst kein ARP können.', 'For stations that cannot do ARP themselves.'),
                            origin='TheNetNode ARP (P)', gui=_IP),

    # ---------------------------------------------------------------- status beacon
    'beacon.status_interval': Doc(
        'beacon', ('Intervall', 'Interval'),
        ('Abstand der STATUS-Baken in Sekunden.', 'Interval of the STATUS beacons in seconds.'),
        ('Gilt für alle Ports der Liste „Ports“. Die erste Bake geht wie bei TheNetNode gleich nach dem '
         'Einschalten bzw. dem Start hinaus, danach im Takt.',
         'Applies to all ports of the list "ports". As in TheNetNode the first beacon goes out right after '
         'switching it on or the start, then at this interval.'),
        effect=(
            'Kleiner: mehr UI-Frames auf dem Kanal; je Bake ein Frame, bei vielen Nachbarn mehrere.',
            'Smaller: more UI frames on the channel; one frame per beacon, several with many neighbours.'),
        advice=(
            'Vorgabe 300 s wie TheNetNode; auf langsamen Funkports eher 1800 s oder mehr.',
            'Default 300 s like TheNetNode; on slow radio ports rather 1800 s or more.'),
        unit='s', origin='TheNetNode PAR Statusbake (statustim, BEACON_STATUS)', gui=_BEACON),
    'beacon.status_ports': Doc(
        'beacon', ('Ports', 'Ports'),
        ('Funkports, auf denen die STATUS-Bake gesendet wird; leer = keine Bake.',
         'Radio ports that send the STATUS beacon; empty = no beacon.'),
        ('Absender ist das Node-Rufzeichen, Ziel „STATUS“, ohne Digipeater, PID F0, wie TheNetNode als Kommando '
         'mit gesetztem Poll-Bit. Inhalt wie TheNetNode: '
         'Links (AX.25-Verbindungen), Convers (Converse-Nutzer), Dest/Nodes, Buffers, Runtime und die Nachbarn '
         'vom Typ I, N+, N-, N und F als Rufzeichen:Laufzeit („--“ ohne Messung). „Buffers“ zählt in PoPT die '
         'L4-Verbindungen, weil es keinen Pufferspeicher wie in TheNetNode gibt. Über 256 Byte wird geteilt.',
         'Sender is the node call, destination "STATUS", no digipeaters, PID F0, as in TheNetNode a command '
         'with the poll bit set. Contents like TheNetNode: '
         'Links (AX.25 connections), Convers (converse users), Dest/Nodes, Buffers, Runtime and the neighbours '
         'of type I, N+, N-, N and F as call:transport time ("--" without a measurement). "Buffers" counts the '
         'L4 connections in PoPT, as there is no buffer pool like in TheNetNode. Above 256 bytes it is split.'),
        effect=(
            'Je Port und Intervall ein bis wenige UI-Frames; Telnet- und andere Ports ohne Funk werden '
            'übersprungen.',
            'One to a few UI frames per port and interval; Telnet and other ports without radio are skipped.'),
        advice=(
            'Ab Werk leer. Nur die Ports eintragen, auf denen Nachbarn oder Auswerter die Bake erwarten.',
            'Empty by default. Enter only the ports where neighbours or monitoring tools expect the beacon.'),
        origin='TheNetNode BEACON <port> … metric 3', cli='', gui=_BEACON),
    'beacon.metric_ports': Doc(
        'beacon', ('METRIC-Bake', 'METRIC beacon'),
        ('Funkports, auf denen nach jeder Laufzeitmessung (L3RTT) eines Nachbarn die METRIC-Bake gesendet wird; '
         'leer = keine.',
         'Radio ports that send the METRIC beacon after every transport time measurement (L3RTT) of a '
         'neighbour; empty = none.'),
        ('Wie TheNetNode: ein UI-Frame an „METRIC“, Absender, PID und Bits wie die STATUS-Bake. Erste Zeile: '
         'Datum, Uhrzeit, Rufzeichen des Nachbarn und sein Port; zweite Zeile: L3RTT (diese Messung), L3SRTT '
         '(Laufzeit für die Wege, in Klammern unsere und die vom Nachbarn gemeldete), L2SRTT (AX.25) in ms und '
         'SUM. SUM nennt in PoPT die Bytes der L3-Frames über den Link (TheNetNode: Info-Bytes des L2-Links). '
         'Für Auswerteskripte anderer Stationen.',
         'As in TheNetNode: one UI frame to "METRIC", sender, PID and bits as the STATUS beacon. First line: '
         'date, time, call of the neighbour and its port; second line: L3RTT (this measurement), L3SRTT '
         '(transport time for the routes, in brackets ours and the one the neighbour told), L2SRTT (AX.25) in '
         'ms and SUM. In PoPT SUM gives the bytes of the L3 frames over the link (TheNetNode: info bytes of the '
         'L2 link). For monitoring scripts of other stations.'),
        effect=(
            'Je Nachbar und Messung ein UI-Frame je Port: alle 180 s, in den ersten Minuten eines neuen Links '
            'alle 10 s.',
            'One UI frame per neighbour, measurement and port: every 180 s, in the first minutes of a new link '
            'every 10 s.'),
        advice=(
            'Ab Werk leer. Nur einschalten, wenn jemand die Werte auswertet.',
            'Empty by default. Switch it on only if someone evaluates the values.'),
        origin='TheNetNode BEACON <port> … metric 2', cli='', gui=_BEACON),

    # ---------------------------------------------------------------- diagnostics
    'debug.categories': Doc('debug', ('Ausführlich für', 'Detailed for'),
                            ('Bereiche, die mit DEBUG ins routing.log schreiben.', 'Areas that write to routing.log at '
                             'DEBUG level.'),
                            ('link, l3, l4, nrr, check, ip, cfg, worker. Ohne Auswahl nur INFO und höher.',
                             'link, l3, l4, nrr, check, ip, cfg, worker. Without a choice only INFO and above.'),
                            cli='ROUTING DEBUG', gui=_DBG),
    'debug.frames': Doc('debug', ('Frames protokollieren', 'Log frames'), ('Alle Interlink-Frames ins routing.log.',
                                                                          'All interlink frames to routing.log.'),
                        ('Erzeugt schnell große Logs; mit „Frames nur von“ eingrenzen.', 'Produces large logs '
                         'quickly; narrow it with "frames only of".'), cli='ROUTING DEBUG', gui=_DBG),
    'debug.frame_calls': Doc('debug', ('Frames nur von', 'Frames only of'), ('Nur Frames dieser Links protokollieren; leer = alle.',
                                                                             'Log frames of these links only; empty = all.'),
                             ('Rufzeichen mit SSID wie im Link.', 'Calls with SSID as in the link.'), gui=_DBG),
    'debug.log_mb': Doc('debug', ('Größe je Datei', 'Size per file'), ('Größe, ab der routing.log rotiert wird.',
                                                                       'Size at which routing.log is rotated.'),
                        ('Platzbedarf höchstens Größe × Anzahl.', 'Disk use at most size × number.'), unit='MB',
                        cli='ROUTING DEBUG SIZE', gui=_DBG),
    'debug.log_files': Doc('debug', ('Anzahl Dateien', 'Number of files'), ('So viele alte routing.log-Dateien bleiben.',
                                                                            'This many old routing.log files are kept.'),
                           ('Platzbedarf höchstens Größe × Anzahl.', 'Disk use at most size × number.'),
                           cli='ROUTING DEBUG SIZE', gui=_DBG),
    'debug.status_min': Doc('debug', ('Statusblock alle', 'Status block every'), ('Abstand des Statusblocks im routing.log; 0 = aus.',
                                                                                  'Interval of the status block in routing.log; 0 = off.'),
                            ('Der Block zeigt alle Links, Zähler, Warteschlange, Prüfung und Autorouting.', 'The block shows all '
                             'links, counters, queue, check and autorouting.'), unit='min', gui=_DBG),
    'debug.anonymize': Doc('debug', ('Adressen unkenntlich', 'Hide addresses'),
                           ('AXIP-Adressen der Links im Debug-Paket unkenntlich machen.',
                            'Hide the AXIP addresses of the links in the debug bundle.'),
                           ('Vor dem Weitergeben eines Debug-Pakets an lassen.', 'Keep it on before passing a debug '
                            'bundle on.'), gui=_DBG),
}

# ---- export between network types: one entry per (from, to), texts generated -----------------
_CLASS_NAMES = {'local': ('lokalen Stationen', 'local stations'), 'netrom': ('NET/ROM', 'NET/ROM'),
                'inp': ('INP', 'INP'), 'flexnet': ('FlexNet', 'FlexNet')}
for _src in CLASSES:
    for _dst in CLASSES:
        if _dst == 'local':
            continue
        _s, _d = _CLASS_NAMES[_src], _CLASS_NAMES[_dst]
        DOC[f'bridge.{_src}.{_dst}'] = Doc(
            'bridge', (f'{_s[0]} → {_d[0]}', f'{_s[1]} → {_d[1]}'),
            (f'Ziele, die über {_s[0]} gelernt wurden, an {_d[0]}-Nachbarn melden.',
             f'Report destinations learned over {_s[1]} to {_d[1]} neighbours.'),
            ('Aus = diese Ziele bleiben in dieser Netzart unsichtbar. Vorgabe überall an.',
             'Off = these destinations stay invisible in that network type. Default on everywhere.'),
            gui=('Konfiguration › Bridge', 'Configuration › bridge'))

# Config keys with no entry: internal state, not set by the sysop.
INTERNAL = ('version', 'cli_rights', 'migrated_from', 'params_rev')

# Fixed values (not adjustable), for the appendix of the manual: name -> (value, unit, origin, DE, EN)
FIXED = {
    'HORIZON': ('60000', '×10 ms', 'TheNetNode HORIZONT', 'Laufzeit ab 600 s gilt als unerreichbar.',
                'A transport time from 600 s on counts as unreachable.'),
    'AUTOQUAL': ('10', '', 'TheNetNode', 'Umrechnung NET/ROM-Qualität ↔ Laufzeit.',
                 'Conversion NET/ROM quality ↔ transport time.'),
    'LEARNQUAL': ('2', '', 'TheNetNode', 'Qualität eines schnell gelernten Wegs (Fast-Learn).',
                  'Quality of a fast-learned way.'),
    'DEFAULT_LT': ('10', 'Hops', 'TheNetNode', 'Hop-Zahl für Ziele ohne Angabe.', 'Hop count of destinations '
                   'without one.'),
    'OBC_INI': ('60', 'min', 'THENETMOD obcini (L4PARMS OBS_Init)', 'Lebensdauer einer Route von einem N--Nachbarn.',
                'Lifetime of a route from an N- neighbour.'),
    'OBC_BRO': ('60', 'min', 'THENETMOD obcbro (L4PARMS OBS_Min)',
                'Lebensdauer eines N--Nachbarn nach seinem letzten Rundspruch.',
                'Lifetime of an N- neighbour after its last broadcast.'),
    'L3_RTT_TIME': ('180', 's', 'TheNetNode', 'Abstand der Laufzeitmessungen je Link.',
                    'Interval of the round trip measurements per link.'),
    'L3_RTT_FAST_TIME': ('10', 's', 'PoPT', 'Abstand der ersten Messungen nach Aufbau oder Reset eines Links. '
                         'So wird ein neuer Nachbar schnell eingemessen und bald gemeldet.',
                         'Interval of the first measurements after a link comes up or is reset. A new '
                         'neighbour is measured in quickly and reported soon.'),
    'L3_RTT_FAST_COUNT': ('12', '', 'PoPT', 'So viele schnelle Messungen, danach alle 180 s.',
                          'That many fast measurements, then every 180 s.'),
    'L3_RTT_FAST_MAX': ('3', '', 'PoPT', 'Höchstens so viele schnelle Phasen je Nachbar und Stunde. Ein '
                        'flatternder Link wird danach wieder alle 180 s gemessen.',
                        'At most that many fast phases per neighbour and hour. A flapping link is '
                        'measured every 180 s again after that.'),
    'L3_RTT_FAST_WINDOW': ('3600', 's', 'PoPT', 'Zeitfenster für L3_RTT_FAST_MAX.',
                           'Time window of L3_RTT_FAST_MAX.'),
    'L3_RTT_TIMEOUT': ('180', 's', 'TheNetNode', 'Ohne Messantwort so lange: Link wird zurückgesetzt. PoPT: nur '
                       'wenn L2 in dieser Zeit keinen Fortschritt hatte (keine Quittung, kein neuer I-Frame).',
                       'Without a measuring answer this long: the link is reset. PoPT: only if L2 made no '
                       'progress within this time (no acknowledgement, no new I frame).'),
    'L3_RTT_DEFER_MAX': ('1800', 's', 'PoPT', 'Längster Aufschub des Link-Resets bei ausbleibender Messantwort, '
                         'solange L2 Fortschritt hat. Danach wird der Link zurückgesetzt.',
                         'Longest deferral of the link reset for a missing measuring answer while L2 makes '
                         'progress. Then the link is reset.'),
    'L3_RTT_ECHO_MAX': ('10000', '×10 ms', 'TheNetNode', 'Älter darf eine Messantwort bei TheNetNode nicht sein. '
                        'PoPT nimmt eine ältere Antwort der offenen Messung bis L3_RTT_DEFER_MAX.',
                        'TheNetNode takes no older measuring answer. PoPT takes an older answer of the open '
                        'measurement up to L3_RTT_DEFER_MAX.'),
    'MESSTIME': ('180', 's', 'TheNetNode', 'Abstand der Test-Connects zu L+-Stationen.',
                 'Interval of the test connects to L+ stations.'),
    'L4_RETRY': ('3', '', 'TheNetNode', 'Versuche je L4-Frame.', 'Tries per L4 frame.'),
    'L4_L2_PROGRESS': ('120', 's', 'PoPT', 'Ein L4-Frame im L2-Fenster (gesendet, von L2 noch nicht bestätigt) '
                       'hält seinen T1 an, solange L2 in dieser Zeit Fortschritt hatte. Begrenzt durch '
                       '„L4: höchste Wartezeit in der L2-Warteschlange“.',
                       'An L4 frame in the L2 window (sent, not yet acknowledged by L2) holds its T1 while L2 '
                       'made progress within this time. Limited by "L4: longest wait in the L2 queue".'),
    'L4_ACKDEL': ('2', 's', 'TheNetNode', 'Verzögerung der L4-Quittung.', 'Delay of the L4 acknowledgement.'),
    'L4_BSYDEL': ('180', 's', 'TheNetNode', 'Wartezeit nach einem „busy“ der Gegenseite.',
                  'Wait after a "busy" of the other side.'),
    'L4_MAX_CIRCUITS': ('200', '', 'TheNetNode NUMCIR', 'Höchstzahl gleichzeitiger L4-Circuits.',
                        'Maximum number of simultaneous L4 circuits.'),
    'L4_MAX_TXQUEUE': ('150', 'Frames', 'TheNetNode itocir()', 'Überlastschutz je Circuit.',
                       'Overload protection per circuit.'),
    'DEMAND_QUEUE_MAX': ('50', 'Frames', 'PoPT', 'L3-Frames, die warten, während ein N--Link bei Bedarf aufgebaut '
                         'wird.', 'L3 frames kept while an N- link is set up on demand.'),
}


# ---------------------------------------------------------------------------------------------
def doc(key: str) -> Doc | None:
    return DOC.get(str(key))


def _limits_table(key: str):
    section, _, name = key.partition('.')
    if section == 'params':
        return PARAM_LIMITS.get(name)
    if key == 'auto.ctext_hold.*':
        return 0, CTEXT_HOLD_MAX
    if section == 'auto' and name in AUTO_LIMITS:
        return AUTO_LIMITS[name][1:]
    if section == 'check' and name in CHECK_LIMITS:
        return CHECK_LIMITS[name][1:]
    if section == 'beacon' and name in BEACON_LIMITS:
        return BEACON_LIMITS[name][1:]
    if section == 'axip_share' and name in AXIP_SHARE_LIMITS:
        return AXIP_SHARE_LIMITS[name][1:]
    if section == 'flap_damp' and name in FLAP_DAMP_LIMITS:
        return FLAP_DAMP_LIMITS[name][1:]
    if section == 'reach' and name in REACH_LIMITS:
        return REACH_LIMITS[name][1:]
    if section == 'stability' and name in STABILITY_LIMITS:
        return STABILITY_LIMITS[name][1:]
    if section == 'debug' and name in DEBUG_LIMITS:
        return DEBUG_LIMITS[name][1:]
    if key.startswith('ip.limits.'):
        return LIMITS_RANGE.get(key.rsplit('.', 1)[1])
    return None


def value_range(key: str):
    """(low, high) from the limit tables of the routing modules, else from the entry; None = none"""
    rng = _limits_table(key)
    if rng is None and key in DOC:
        rng = DOC[key].rng
    return tuple(rng) if rng is not None else None


_TABLE_DEFAULTS = {
    'local': dict(alias='', typ='L', hidden=False, enabled=True),
    'auto.ports': 0,
    'auto.ctext_hold': None,        # by the port (ctext_hold_default)
    'ip.ports': dict(ip=True, arp=True),
    'ip.servers': dict(on=False, port=0),
    'ip.routes': dict(bits=32, iface='NETROM', gateway='', metric=0, dynamic=False),
    'ip.arp': dict(iface='NETROM', digis=[], mode=0, publish=False),
}
_NO_DEFAULT = object()


def default(key: str):
    """Factory value (from getNew_*/normalize_*); _NO_DEFAULT for fields that must be filled in."""
    parts = key.split('.')
    if parts[0] == 'links' and len(parts) == 3:
        return getNew_link_cfg().get(parts[2], _NO_DEFAULT)
    if '*' in parts:
        star = parts.index('*')
        table = _TABLE_DEFAULTS.get('.'.join(parts[:star]), _NO_DEFAULT)
        if star == len(parts) - 1 or not isinstance(table, dict):
            return table
        return table.get(parts[star + 1], _NO_DEFAULT)
    value = normalize_routing_cfg(getNew_routing_cfg())
    for part in parts:
        if not isinstance(value, dict) or part not in value:
            return _NO_DEFAULT
        value = value[part]
    return value


# Other node programs: own assignment after their public documentation (no text taken over).
OTHER_SOURCES = {
    'BPQ': ('BPQ32/LinBPQ: Konfigurationsdoku und IP-Gateway von G8BPQ; BPQ 4.09b (DOS) Doku',
            'BPQ32/LinBPQ: config and IP gateway documentation by G8BPQ; BPQ 4.09b (DOS) docs'),
    'XRouter': ('XRouter Reference Manual (OARC-Wiki), Abschnitt XROUTER.CFG',
                'XRouter Reference Manual (OARC wiki), section XROUTER.CFG'),
}
_PROGRAMS = tuple(OTHER_SOURCES)
_MIN = ('in Minuten', 'in minutes')
_INP3 = ('nur INP3-Tabelle', 'INP3 table only')
_OBS = ('Zähler je NODES-Sendung, nicht Minuten', 'count per NODES broadcast, not minutes')
# key (DOC or FIXED) -> {program: (name, note DE, note EN)}
OTHERS = {
    'node_call': {'BPQ': ('NODECALL', '', ''), 'XRouter': ('NODECALL', '', '')},
    'alias': {'BPQ': ('NODEALIAS', '', ''), 'XRouter': ('NODEALIAS', '', '')},
    'params.min_quality': {'BPQ': ('MINQUAL', 'auch je Port', 'also per port'),
                           'XRouter': ('MINQUAL', 'auch je Port', 'also per port')},
    'params.l3_max_lt': {'BPQ': ('MAXHOPS', *_INP3), 'XRouter': ('MAXHOPS', '', '')},
    'params.broadcast': {'BPQ': ('NODESINTERVAL', 'Einheit in der Doku uneinheitlich', 'unit not consistent in the docs'),
                         'XRouter': ('NODESINTERVAL', *_MIN)},
    'params.lifetime': {'BPQ': ('L3TIMETOLIVE', '', ''), 'XRouter': ('L3TTL', '', '')},
    'params.max_nodes': {'BPQ': ('MAXNODES', '', ''), 'XRouter': ('MAXNODES', '', '')},
    'params.l3_max_time': {'BPQ': ('MAXRTT', 'INP3, Einheit nicht angegeben', 'INP3, unit not given'),
                           'XRouter': ('MAXTT', 'in s', 'in s')},
    'params.t_window': {'BPQ': ('L4WINDOW', '', ''), 'XRouter': ('L4WINDOW', '', '')},
    'ip.my_ip': {'BPQ': ('IPADDR', 'IP-Gateway', 'IP gateway'), 'XRouter': ('IPADDRESS', '', '')},
    'OBC_INI': {'BPQ': ('OBSINIT', *_OBS), 'XRouter': ('OBSINIT', *_OBS)},
    'OBC_BRO': {'BPQ': ('OBSMIN', *_OBS), 'XRouter': ('OBSMIN', *_OBS)},
    'L3_RTT_TIME': {'XRouter': ('L3RTTINTERVAL', '', '')},
    'L4_RETRY': {'BPQ': ('L4RETRIES', '', ''), 'XRouter': ('L4RETRIES', '', '')},
    'L4_ACKDEL': {'BPQ': ('L4DELAY', '', '')},
    'L4_MAX_CIRCUITS': {'BPQ': ('MAXCIRCUITS', '', ''), 'XRouter': ('MAXCIRCUITS', '', '')},
}


def others(key: str, lang=EN) -> str:
    """'BPQ MINQUAL (also per port) · XRouter MINQUAL'; '–' when no program has a match."""
    lang = _lang(lang)
    entry = OTHERS.get(str(key))
    if not entry:
        return '–'
    out = []
    for prog in _PROGRAMS:
        name, note_de, note_en = entry.get(prog, ('–', '', ''))
        note = _t((note_de, note_en), lang)
        out.append(f'{prog} {name}' + (f' ({note})' if note else ''))
    return ' · '.join(out)


def _lang(lang) -> int:
    """Language index as in cfg.constant.LANG_IND (0 DE … 10 ES); unknown -> English."""
    try:
        lang = int(lang or 0)
    except (TypeError, ValueError):
        return EN
    return lang if 0 <= lang <= 10 else EN


def _t(pair, lang) -> str:
    """Text of a (DE, EN) pair in the language; NL … ES from param_doc_tr.TR (key: the English text),
    English when a translation is missing."""
    lang = _lang(lang)
    if lang <= EN:
        return pair[lang]
    return (TR.get(pair[EN]) or ('',) * 9)[lang - 2] or pair[EN]


def _fmt(value, lang: int) -> str:
    if value is _NO_DEFAULT:
        return '–'
    if isinstance(value, bool):
        return _t(('an', 'on'), lang) if value else _t(('aus', 'off'), lang)
    if isinstance(value, (list, tuple)):
        return ', '.join(str(v) for v in value) or _t(('leer', 'empty'), lang)
    if value == '':
        return _t(('leer', 'empty'), lang)
    return str(value)


def facts(key: str, lang=EN) -> str:
    """'Range 0–255 · default 40 · unit' in the language"""
    lang, entry = _lang(lang), DOC[key]
    out = []
    rng = value_range(key)
    if rng is not None:
        out.append(f"{_t(('Bereich', 'Range'), lang)} {rng[0]}–{rng[1]}")
    out.append(f"{_t(('Standard', 'Default'), lang)} {_fmt(default(key), lang)}")
    if entry.unit:
        out.append(f"{_t(('Einheit', 'Unit'), lang)} {entry.unit}")
    return ' · '.join(out)


def title(key: str, lang=EN) -> str:
    """Name of a parameter in the language (GUI labels, R78 audit A8); '' for an unknown key."""
    entry = DOC.get(str(key))
    return _t(entry.name, lang) if entry is not None else ''


def tooltip(key: str, lang=EN) -> str:
    """Tooltip text for the GUI: short text and facts; '' for an unknown key."""
    entry = DOC.get(str(key))
    if entry is None:
        return ''
    lang = _lang(lang)
    return f'{_t(entry.short, lang)}\n{facts(key, lang)}'


CLI_WIDTH = 79
# The CLI encodes per user (CP437, Latin-1 ...): typographic signs that would get lost become ASCII.
_CLI_PLAIN = str.maketrans({'–': '-', '—': '-', '·': '|', '×': 'x', '„': '"', '“': '"', '”': '"', '…': '...',
                            '↔': '<->', '→': '->', '≤': '<=', '≥': '>='})


def _plain(text: str) -> str:
    return str(text).translate(_CLI_PLAIN)


def cli_help(key: str, lang=EN, head: str = '', width: int = CLI_WIDTH) -> list:
    """Help of one parameter for the node CLI as lines of at most width characters (same source as
    tooltip()); [] for an unknown key. head: first line given by the caller (number, name, value)."""
    entry = DOC.get(str(key))
    if entry is None:
        return []
    lang = _lang(lang)
    labels = (('Wirkung', 'Effect'), ('Empfehlung', 'Advice'), ('Herkunft', 'Origin'))
    wrap = (lambda text, indent='': textwrap.wrap(_plain(text), width, subsequent_indent=indent))
    out = []
    if head:
        out += wrap(head) or ['']
    out += wrap(f'{_t(entry.name, lang)}: {_t(entry.short, lang)}', '  ')
    out += wrap(facts(key, lang), '  ')
    if _t(entry.text, lang):
        out += wrap(_t(entry.text, lang))
    for label, texts in zip(labels, (entry.effect, entry.advice)):
        if _t(texts, lang):
            out += wrap(f'{_t(label, lang)}: {_t(texts, lang)}', '  ')
    out += wrap(f'{_t(labels[2], lang)}: {entry.origin}', '  ')
    if key in OTHERS:
        out += wrap(f'BPQ/XRouter: {others(key, lang)}', '  ')
    return out


def cli_short(key: str, lang=EN) -> str:
    """Short text of one parameter, '' for an unknown key."""
    entry = DOC.get(str(key))
    return _plain(entry.short[_lang(lang)]) if entry is not None else ''


def keys(group: str = '') -> list:
    return [k for k, d in DOC.items() if not group or d.group == group]


def render_markdown(lang=DE) -> str:
    """Manual chapter as Markdown (one language)."""
    lang = _lang(lang)
    t = (('Parameter-Referenz Router/NET/ROM', 'Parameter reference router/NET/ROM'),
         ('Schlüssel', 'Key'), ('Herkunft', 'Origin'), ('Wirkung', 'Effect'), ('Empfehlung', 'Advice'),
         ('Übersicht', 'Overview'), ('Feste Werte (nicht einstellbar)', 'Fixed values (not adjustable)'),
         ('Name', 'Name'), ('Wert', 'Value'), ('Bedeutung', 'Meaning'), ('Ort', 'Place'))
    tr = [_t(x, lang) for x in t]
    out = [f'# {tr[0]}', '',
           _t(('Die Schlüssel stehen unter „routing“ in der Konfiguration; * steht für einen Eintrag einer Tabelle. '
            'Herkunft nennt den Namen bei TheNetNode, PoPT = eigene Erweiterung.',
            'The keys are below "routing" in the config; * stands for one entry of a table. Origin gives the '
            'name in TheNetNode, PoPT = own extension.'), lang), '',
           _t(('BPQ/XRouter nennt den Namen mit derselben Bedeutung in diesen Programmen, eigene Zuordnung nach '
            'deren öffentlicher Doku; – heißt: kein Gegenstück. Quellen: ',
            'BPQ/XRouter gives the name with the same meaning in these programs, own assignment after their '
            'public documentation; – means: no counterpart. Sources: '), lang)
           + '; '.join(f'{prog}: {_t(texts, lang)}' for prog, texts in OTHER_SOURCES.items()) + '.', '']
    for group, (t_de, t_en, i_de, i_en) in GROUPS.items():
        out += [f'## {_t((t_de, t_en), lang)}', '', _t((i_de, i_en), lang), '']
        for key in keys(group):
            d = DOC[key]
            out += [f'### {_t(d.name, lang)}', '']
            line = [f'{tr[1]} `routing.{key}`']
            if d.cli:
                line.append(f'CLI `{d.cli}`')
            if _t(d.gui, lang):
                line.append(f'GUI {_t(d.gui, lang)}')
            origin = f'{facts(key, lang)} · {tr[2]} {d.origin}'
            if key in OTHERS:
                origin += f'  \nBPQ/XRouter: {others(key, lang)}'
            out += [' · '.join(line) + '  ', origin, '']
            out += [_t(d.short, lang) + ' ' + _t(d.text, lang), '']
            if _t(d.effect, lang):
                out += [f'*{tr[3]}:* {_t(d.effect, lang)}', '']
            if _t(d.advice, lang):
                out += [f'*{tr[4]}:* {_t(d.advice, lang)}', '']
    out += [f'## {tr[5]}', '', f'| {tr[7]} | {tr[1]} | {_t(("Bereich", "Range"), lang)} | {_t(("Standard", "Default"), lang)} '
            f'| BPQ/XRouter |', '|---|---|---|---|---|']
    for key, d in DOC.items():
        rng = value_range(key)
        out.append(f"| {_t(d.name, lang)} | `{key}` | {f'{rng[0]}–{rng[1]}' if rng else ''} | "
                   f"{_fmt(default(key), lang)} | {others(key, lang)} |")
    out += ['', f'## {tr[6]}', '', f'| {tr[7]} | {tr[8]} | {tr[9]} | {tr[2]} | BPQ/XRouter |',
            '|---|---|---|---|---|']
    for name, (value, unit, origin, de, en) in FIXED.items():
        out.append(f"| {name} | {value} {unit} | {_t((de, en), lang)} | {origin} | {others(name, lang)} |")
    out.append('')
    return '\n'.join(out)


if __name__ == '__main__':      # pragma: no cover - manual generator
    import sys
    args = sys.argv[1:]
    if args[:1] == ['--md']:
        sys.stdout.write(render_markdown(EN if args[1:2] == ['en'] else DE))
    else:
        sys.stdout.write('usage: python3 -m core.routing.param_doc --md de|en\n')
