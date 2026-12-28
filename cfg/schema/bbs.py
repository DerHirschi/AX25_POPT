"""
Schema of the BBS settings (config key 'bbs_main', cfg/default_config.getNew_BBS_cfg; forward partners
bbs_main.fwd_bbs_cfg.<call>, getNew_BBS_FWD_cfg), DEV-BBS. So far only the MAIL beacon (PRIO 9, B-0293,
bbs/bbs_mail_beacon.py, read by bbs/bbs_main.py); the other BBS keys follow with DEV-BBS (SC2).
Only keys the defaults have get an entry, so the file fits branches with and without the MAIL beacon
(like cfg/schema/ft.py). Nothing is remote: the beacon sends on air, a partner beacon starts a forward.
An import never switches a port's beacon or fwd_on_beacon on (cfg/cfg_transfer.IMPORT_NEVER_SWITCHED_ON).
Read by the BBS cron at every run: no restart.
"""
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from cfg.schema import P

try:
    from bbs import bbs_mail_beacon as _mail_beacon
except ImportError:                     # pragma: no cover - branch without the MAIL beacon
    _mail_beacon = None

# Limits of the MAIL beacon tab (gui/bbs_gui/bbs_settings/guiBBS_MailBeacon_Settings.collect); DEV-BBS may
# publishes them as bbs_mail_beacon.RANGES (BBS>CONFIG-1, same values), those win.
_RANGES_FALLBACK = {
    'mail_beacon_calls': (1, 50),
    'mail_beacon_days': (1, 60),
    'mail_beacon_fwd_delay': (0, 3600),
}
RANGES = dict(_RANGES_FALLBACK, **(getattr(_mail_beacon, 'RANGES', None) or {}))
# BEACONx.SYS text; FBB has no limit, the beacon is cut into PacLen frames (BBS>CONFIG-1)
BEACON_TEXT_MAX = getattr(_mail_beacon, 'TEXT_MAX', None) or 2000

GROUPS = {
    'bbs.mail_beacon': ('BBS: MAIL-Bake', 'BBS: MAIL beacon'),
    'bbs.passive_fwd': ('BBS: Passiver Forward', 'BBS: Passive forward'),
    'bbs.web': ('BBS: Web', 'BBS: Web'),
    'bbs.guest': ('BBS: Gäste', 'BBS: Guests'),
    'bbs.balance': ('BBS: PN-Verteilung', 'BBS: Mail balancing'),
    'bbs.fwd': ('BBS: Forward', 'BBS: Forward'),
    'bbs.fwdneg': ('BBS: Forward-Aushandlung', 'BBS: Forward negotiation'),
}

_OWNER = 'DEV-BBS'
_G = 'bbs.mail_beacon'
_BBS_KEYS = frozenset(getNew_BBS_cfg())
_FWD_KEYS = frozenset(getNew_BBS_FWD_cfg())

_ALL = [
    P('bbs_main.mail_beacon.*.enabled', _G, ('MAIL-Bake senden', 'Send MAIL beacon'),
      ('Je Port: die BBS sendet die MAIL-Bake (Format FBB BEACONx.SYS). Ab Werk aus.',
       'Per port: the BBS sends the MAIL beacon (format FBB BEACONx.SYS). Off by default.'),
      'bool', owner=_OWNER),
    P('bbs_main.mail_beacon.*.send_if_empty', _G, ('Auch ohne neue Mail senden', 'Send also without new mail'),
      ('Je Port: die Bake geht auch raus, wenn keine ungelesene Mail wartet.',
       'Per port: the beacon also goes out when no unread mail is waiting.'),
      'bool', owner=_OWNER),
    P('bbs_main.mail_beacon.*.text', _G, ('Baken-Text', 'Beacon text'),
      ('Je Port, Format FBB BEACONx.SYS: %<n> Abstand in Minuten (mindestens 10), !<Ziel> [V <Digis>] Weg, '
       '$-Variablen wie $Q (Rufzeichen mit neuer Mail). Leer = Beispiel aus dem FBB-Handbuch.',
       'Per port, format FBB BEACONx.SYS: %<n> interval in minutes (at least 10), !<dest> [V <digis>] path, '
       '$ variables like $Q (calls with new mail). Empty = example of the FBB manual.'),
      'text', max_len=BEACON_TEXT_MAX, owner=_OWNER),
    P('bbs_main.mail_beacon_calls', _G, ('Höchstens Rufzeichen je Bake', 'At most calls per beacon'),
      ('So viele Rufzeichen nennt $Q in einer Bake; die nächste Bake macht danach weiter.',
       '$Q names this many calls in one beacon; the next beacon goes on after them.'),
      'int', range=RANGES['mail_beacon_calls'], owner=_OWNER),
    P('bbs_main.mail_beacon_days', _G, ('Mail höchstens so alt', 'Mail at most this old'),
      ('Nur ungelesene private Mail, die jünger ist, kommt in die Bake.',
       'Only unread private mail younger than this is listed in the beacon.'),
      'int', range=RANGES['mail_beacon_days'], unit='d', owner=_OWNER),
    P('bbs_main.mail_beacon_rx', _G, ('Baken anderer Boxen auswerten', 'Read beacons of other boxes'),
      ('Meldung „neue Mail für <eigenes Rufzeichen> bei <BBS>“ aus den MAIL-Baken anderer Boxen.',
       'Note "new mail for <own call> at <BBS>" from the MAIL beacons of other boxes.'),
      'bool', owner=_OWNER),
    P('bbs_main.mail_beacon_rx_known_only', _G, ('Nur bekannte Boxen', 'Known boxes only'),
      ('Nur Baken der Forward-Partner und der weiteren Boxen zählen.',
       'Only beacons of the forward partners and of the further boxes count.'),
      'bool', owner=_OWNER),
    P('bbs_main.mail_beacon_rx_calls', _G, ('Weitere Boxen', 'Further boxes'),
      ('Rufzeichen, deren Baken neben den Forward-Partnern zählen.',
       'Calls whose beacons count besides the forward partners.'),
      'list', item_type='call', owner=_OWNER),
    P('bbs_main.mail_beacon_fwd_delay', _G, ('Forward-Verzögerung (von, bis)', 'Forward delay (from, to)'),
      ('Zufällige Wartezeit, bevor ein Forward startet, den die Bake eines Partners auslöst.',
       'Random wait before a forward that a partner beacon starts.'),
      'list', item_type='int', max_len=2, range=RANGES['mail_beacon_fwd_delay'], unit='s', owner=_OWNER),
    P('bbs_main.fwd_bbs_cfg.*.fwd_on_beacon', _G, ('Forward auf Bake', 'Forward on beacon'),
      ('Je Partner: Forward starten, wenn seine MAIL-Bake uns nennt. Ab Werk aus. FBB nennt in der Bake nur Post '
       'für eigene Nutzer, nie Post, die zu uns weitergeleitet werden soll: Der Anstoß hilft also nur, wenn eines '
       'unserer Rufzeichen dort als Empfänger lokal ist. Es gelten dieselben Grenzen wie beim normalen Forward.',
       'Per partner: start a forward when its MAIL beacon lists us. Off by default. FBB lists only mail for its own '
       'users, never mail to be forwarded to us: so it helps only when one of our calls is a local recipient '
       'there. The limits of the normal forward apply.'),
      'bool', owner=_OWNER),
    # passive forward (PRIO 57, bbs/bbs_passive_fwd.py); an import never switches it on
    P('bbs_main.passive_fwd', 'bbs.passive_fwd', ('Passiven Forward mithören', 'Listen to passive forward'),
      ('FBB-Forward zwischen zwei eingetragenen Stationen mithören und vollständige Mails für diese BBS '
       'übernehmen. Es wird nie gesendet. Ab Werk aus.',
       'Listen to the FBB forward between two listed stations and take complete mails for this BBS. '
       'Nothing is ever sent. Off by default.'),
      'bool', owner=_OWNER),
    P('bbs_main.passive_fwd_calls', 'bbs.passive_fwd', ('Stationen', 'Stations'),
      ('Beide Enden einer Forward-Sitzung müssen hier stehen (Rufzeichen ohne SSID).',
       'Both ends of a forward session must be listed here (calls without SSID).'),
      'list', item_type='call', owner=_OWNER),
    P('bbs_main.passive_fwd_hold_p', 'bbs.passive_fwd', ('Private Mails halten', 'Hold private mail'),
      ('Mitgehörte private Mails bleiben gehalten, bis der Sysop sie freigibt (Absender sind fälschbar).',
       'Private mail taken by listening is held until the sysop releases it (senders can be faked).'),
      'bool', owner=_OWNER),
    # webmail (DEV-Security M2): bulletins from the web only into these distributors; empty = none.
    # Local only: never taken from an import (cfg_transfer) nor set remotely (PRP)
    P('bbs_main.web_bl_dist', 'bbs.web', ('Bulletin-Verteiler fürs Web', 'Bulletin distributors for the web'),
      ('Verteiler, in die Nutzer über das Web Bulletins schreiben dürfen (z. B. DEU, EU). Ab Werk leer: keine '
       'Bulletins aus dem Web. Groß- und Kleinschreibung zählt nicht.',
       'Distributors web users may write bulletins to (e.g. DEU, EU). Empty by default: no bulletins from the '
       'web. Case does not matter.'),
      'list', owner=_OWNER),
    # Telnet guest without login (MUSS, DEV-Security, decision DEV-Koordination 22.12.): no mail at all, the only
    # exception is this switch. Off by default, never switched on by an import, never set remotely (PRP).
    P('bbs_main.guest_sp_sysop', 'bbs.guest', ('Gäste dürfen dem Sysop schreiben', 'Guests may write to the sysop'),
      ('Ein Telnet-Gast ohne Login darf eine persönliche Nachricht an den Sysop dieser Box schreiben, nur lokal, '
       "mit '[unverified]' vor dem Betreff. Sonst kann ein Gast nichts senden. Ab Werk aus.",
       'A Telnet guest without login may write a personal message to the sysop of this box, local only, with '
       "'[unverified]' before the subject. Otherwise a guest cannot send anything. Off by default."),
      'bool', owner=_OWNER),
    P('bbs_main.udb_get_enabled', 'bbs.guest', ('UDB GET erlauben', 'Allow UDB GET'),
      ('Stationen mit dem Recht udb_get holen mit UDB GET die öffentlichen Einträge der User-DB als Datei, einmal '
       'am Tag, nur über Telnet oder AXIP. Einträge mit UDB PRIVAT und Sysop-Daten sind nie dabei. Ab Werk aus. '
       'Einstellbar im User-DB-Sync-Fenster.',
       'Stations with the right udb_get fetch the public entries of the user DB as a file with UDB GET, once a '
       'day, only over Telnet or AXIP. Entries with UDB PRIVAT and sysop data are never in it. Off by default. '
       'Set in the user DB sync window.'),
      'bool', owner=_OWNER),
    # Block A A-F2: main switch for automatic calls (bbs_main.outgoing_calls_on); the windows per partner
    # (conn_window / pn_window / bl_window, bbs/bbs_fwd_window.py) are nested values like scheduler_cfg: not here
    P('bbs_main.auto_conn', 'bbs.fwd', ('Ausgehende Forward-Verbindungen', 'Outgoing forward connections'),
      ('Hauptschalter für automatische Anrufe bei Forward-Partnern (Warteschlange, Zeitplan, MAIL-Bake). Aus: '
       'Partner, die anrufen, werden weiter bedient, „FWD jetzt“ geht weiter. Ab Werk an.',
       'Main switch for automatic calls to forward partners (queue, schedule, MAIL beacon). Off: partners that '
       "call are still served, 'FWD now' still works. On by default."),
      'bool', owner=_OWNER),
    # quick switch 'FWD active' (bbs_main.set_fwd_enabled, user decision 22.12.): not the PMS mode (enable_fwd);
    # off by default, local only (never taken from an import, DEV-Config)
    P('bbs_main.fwd_paused', 'bbs.fwd', ('Forward pausiert', 'Forward paused'),
      ('Schnellschalter FWD aktiv: Es startet kein neuer ausgehender Forward, laufende Sitzungen enden sauber. '
       'Partner, die anrufen, werden weiter bedient. Nicht der PMS-Betrieb. Ab Werk aus.',
       'Quick switch FWD active: no new outgoing forward starts, running sessions end cleanly. Partners that '
       'call are still served. Not the PMS mode. Off by default.'),
      'bool', owner=_OWNER),
    # PN balancing (PRIO 58d stage 2, bbs_main._get_fwd_bbs_pn): off by default, never switched on by an import
    P('bbs_main.fwd_bbs_cfg.*.fwd_balance_pn', 'bbs.balance',
      ('An der PN-Verteilung teilnehmen', 'Take part in mail balancing'),
      ('Je Partner: Passen mehrere teilnehmende Partner für eine persönliche Nachricht, geht sie an den schnellsten, '
       'der nicht ausgefallen ist. Ab Werk aus. Wird beim Import nicht eingeschaltet.',
       'Per partner: if several taking part partners fit a personal message, it goes to the fastest one that is '
       'not down. Off by default. Not switched on by an import.'),
      'bool', owner=_OWNER),
    P('bbs_main.fwd_balance_fail_h', 'bbs.balance', ('Ausfallzeit bis zum Wechsel', 'Outage before switching'),
      ('So lange ohne erfolgreiche Forward-Sitzung gilt ein teilnehmender Partner als ausgefallen; danach nimmt die '
       'PN-Verteilung einen anderen. Ab Werk 6 h.',
       'After this long without a clean forward session a taking part partner counts as down; the mail '
       'balancing then takes another one. Default 6 h.'),
      'int', range=(1, 168), unit='h', owner=_OWNER),
    # bulletin partner groups (PRIO 58d, bbs/bbs_bl_group.py): only groups the sysop confirmed take effect;
    # both kept local on import (cfg_transfer), never written by the remote admin
    P('bbs_main.fwd_bbs_cfg.*.fwd_bl_group', 'bbs.balance', ('Bulletin-Gruppe', 'Bulletin group'),
      ('Je Partner: Name einer Bulletin-Gruppe (A–Z, 0–9, _ und -, bis 16 Zeichen), leer = keine. Ein Bulletin geht '
       'nur an das schnellste Mitglied der Gruppe; steht ein Mitglied schon im Pfad, bekommt es keins. Wirkt erst, '
       'wenn die Gruppe bestätigt ist und mindestens zwei Partner hat.',
       'Per partner: name of a bulletin group (A-Z, 0-9, _ and -, up to 16 characters), empty = none. A bulletin '
       'goes only to the fastest member of the group; if a member is already in the path, none gets it. Takes '
       'effect only when the group is confirmed and has at least two partners.'),
      'str', max_len=16, owner=_OWNER),
    P('bbs_main.fwd_bl_groups_ok', 'bbs.balance', ('Bestätigte Bulletin-Gruppen', 'Confirmed bulletin groups'),
      ('Nur diese Bulletin-Gruppen wirken. Ab Werk keine. Der Import übernimmt sie nicht.',
       'Only these bulletin groups take effect. None by default. Not taken over by an import.'),
      'list', item_type='str', max_len=16, owner=_OWNER),
    # FWDNEG (PRIO 58e, doc/protokolle/bbs_fwdneg.md; audit Z16, KOORDINATION>CONFIG-48). Accepting is a decision
    # of this sysop: an import never switches it on (IMPORT_NEVER_SWITCHED_ON), the block list stays local
    P('bbs_main.fwdneg_accept', 'bbs.fwdneg', ('Aushandlung annehmen', 'Accept the negotiation'),
      ('Diese BBS beantwortet eine Forward-Aushandlung (FWDNEG) einer anderen PoPT-BBS: annehmen, ein '
       'Gegenangebot oder ablehnen, nach den eigenen Einstellungen. Gespeichert wird erst mit dem Klick des '
       'Sysops. Ab Werk aus.',
       'This BBS answers a forward negotiation (FWDNEG) of another PoPT BBS: accept, one counter offer or '
       "refuse, by its own settings. Nothing is saved before the sysop's click. Off by default."),
      'bool', owner=_OWNER),
    P('bbs_main.fwdneg_send_path', 'bbs.fwdneg', ('Weg im Angebot senden', 'Send the path in the offer'),
      ('Das Angebot nennt den Weg (PATH), wie die Gegenseite uns erreicht; nur Rufzeichen, keine Adressen. '
       'Ab Werk an.',
       'The offer gives the path (PATH) the other side reaches us on; calls only, no addresses. On by default.'),
      'bool', owner=_OWNER),
    P('bbs_main.fwdneg_block', 'bbs.fwdneg', ('Gesperrte Rufzeichen', 'Blocked calls'),
      ('Von diesen Stationen nimmt die BBS keine Aushandlung an. Der Import übernimmt die Liste nicht.',
       'The BBS accepts no negotiation from these stations. Not taken over by an import.'),
      'list', item_type='call', owner=_OWNER),
]


def _known(entry) -> bool:
    parts = entry['path'].split('.')
    if parts[1] == 'fwd_bbs_cfg':
        return parts[-1] in _FWD_KEYS
    return parts[1] in _BBS_KEYS


ENTRIES = [entry for entry in _ALL if _known(entry)]
