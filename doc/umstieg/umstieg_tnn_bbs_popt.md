# Umstieg: TNN-Node + PoPT-BBS → eine PoPT-Instanz

Diese Anleitung beschreibt, wie ein TheNetNode-Knoten (TNN) und eine getrennt laufende PoPT-Mailbox
zu **einer** PoPT-Instanz auf einer Linux-VM zusammengelegt werden. Sie ist allgemein gehalten.
Alle Rufzeichen, Adressen und Ports sind Beispielwerte:

| Beispiel | Bedeutung |
|---|---|
| MD1NOD, Alias NOD | der bisherige TNN-Knoten |
| MD1NOD-10 | Converse-Station (bei TNN: ConvSSID 10) |
| MD1BBS | die bisherige PoPT-Mailbox |
| MD2ABC, MD3DEF | Nachbarknoten über AXIP |
| MD4GHI | Nachbar über Funk |
| MD2BBS | Forward-Partner (Mailbox) über AXIP |
| 192.0.2.10 | die neue Linux-VM |
| 198.51.100.20, 203.0.113.30 | Nachbarn im Internet |
| 10093 | KISS-TCP-Port von Dire Wolf |
| 10094 | AXIP-Port (UDP) |
| 10095 | Telnet-Port |

Grundsatz: Erst alles vorbereiten und prüfen, solange TNN und die alte Box noch laufen. Der eigentliche
Umstieg (Datenbank übernehmen, umschalten) dauert dann nur wenige Minuten.

---

## 1. Sicherung

Vor jedem Schritt eine vollständige Sicherung beider Systeme anlegen und an einem zweiten Ort ablegen.

**TNN:**
- das ganze TNN-Verzeichnis, mindestens: `tnn.ini`, die Startdatei (`tnn179.tnb` o. ä.), `ctext.*`,
  `textcmd/`, `msg/`, `profil.tab`, `mheard.tab`, Statistikdateien, eigene Skripte (Baken, Wetter …);
- die Startumgebung: Startskript (tmux/systemd), Kernel-AX.25-Einstellungen (`axports`, kissattach-Aufrufe),
  Crontab-Einträge.

**PoPT-BBS (alte Instanz):**
- PoPT beenden, dann das ganze Verzeichnis `data/` kopieren. Darin liegen Konfiguration
  (`popt_cfg.popt`, `port<N>.popt`), Stationen und Texte (`userdata/`), die Datenbank (`popt_db`: Mails,
  BIDs, Forward-Warteschlange, Benutzer, MH …) und `bbs/`.
- Diese Sicherung auch vor jedem Update von PoPT anlegen und aufheben. Zurück auf eine ältere PoPT-Version nur
  mit der Sicherung aus deren Zeit: Ältere Versionen löschen beim Speichern Einstellungsbereiche, die sie nicht
  kennen (z. B. Routing, Schutzschicht, Rechte); nur Ports und Stationen bleiben.
- Zusätzlich, auch im laufenden Betrieb möglich, eine Datenbankkopie:
  ```
  python3 -I tools/popt_dbtool.py backup --apply
  ```
  (legt die Kopie unter `data/backup/db/` ab; ohne `--apply` zeigt das Werkzeug nur an, was es tun würde).
- Mit MySQL oder MariaDB sichert und prüft der Nachtlauf die Datenbank ebenso (gleiche Schalter, alle
  Tabellen InnoDB). Von Hand, im laufenden Betrieb:
  ```
  python3 -I tools/popt_dbtool.py --mysql-db popt_db export --apply
  ```
  Das Passwort kommt aus `--mysql-password-file` oder wird abgefragt, nie auf der Befehlszeile.
  Zurückspielen bei gestopptem PoPT in eine neue, leere Datenbank (`CREATE DATABASE popt_db_restore`,
  GRANT wie in `doc/anleitungen/mysql_setup.txt`, Abschnitt 2):
  ```
  python3 -I tools/popt_dbtool.py --mysql-db popt_db_restore import ORDNER --apply
  ```
  Danach unter Einstellungen › System › Datenbank, Reiter „Speicherort“, den Datenbanknamen auf `popt_db_restore` stellen (siehe `doc/anleitungen/mysql_setup.txt`, Abschnitt 3); das gilt nach einem Neustart. Ein Fehler
  macht den Import ganz rückgängig; die alte Datenbank bleibt unberührt, bis du sicher bist. Ein
  `mariadb-dump` geht weiterhin (siehe `doc/anleitungen/mysql_setup.txt`, Abschnitt 5).

Passwörter (Sysop, PRP, Telnet) werden **nicht** übertragen, sondern auf dem neuen System neu gesetzt.

---

## 2. PoPT auf der Linux-VM

1. PoPT in der gewünschten Version auf der VM installieren (eigener Benutzer, kein root).
2. Ohne Bildschirm läuft PoPT mit `--nogui`. Die Ersteinrichtung geht auch ohne GUI:
   ```
   python3 PoPT.py --setup --call MD1NOD --cli NODE --name ... --locator ... --qth ... --lang de \
                   --add-port AXIP,0.0.0.0,10094                     # wird Port 0
   python3 PoPT.py --set-password MD1NOD --for prp --password-stdin    # PRP-Login (nur als Hash)
   python3 PoPT.py --set-password MD1NOD --for sys --password-stdin    # SYS-Login (getrennt, N169)
   ```
3. Grundaufbau der neuen Instanz: **eine** Instanz mit mehreren eigenen Stationen:
   - MD1NOD als Node (Routing), angelegt mit `--setup … --cli NODE`,
   - MD1BBS als Mailbox,
   - MD1NOD-10 als Converse-Station (Abschnitt 6).

   Ohne GUI kommen die weiteren Stationen und Ports so dazu (PoPT gestoppt; jeder Aufruf erledigt ein
   Werkzeug, die Änderungen gelten mit dem nächsten Start):
   ```
   python3 PoPT.py --add-station MD1BBS --cli BOX --port 0 --regio '#HH.DEU.EU' --dry-run   # erst ansehen
   python3 PoPT.py --add-station MD1BBS --cli BOX --port 0 --regio '#HH.DEU.EU'
   python3 PoPT.py --bbs-partner MD2BBS,0,203.0.113.30,10094           # Forward-Partner über AXIP
   ```
   Die Ports zählen ab 0: Der Port aus Schritt 2 ist Port 0, ein weiterer `--add-port` wird Port 1.
   Mit `--cli BOX` wird das Rufzeichen der Station auch das BBS-Rufzeichen (wenn noch keins gesetzt ist), und
   `--regio` setzt die Region der Box (hierarchische Adresse ohne Rufzeichen, z. B. `#HH.DEU.EU`). Ohne Region
   antwortet die Box nur mit „BBS not set up yet“; der Abschluss des Aufrufs sagt das und nennt den Weg. Die Region
   lässt sich auch später setzen: `python3 PoPT.py --setup --call MD1BBS --cli BOX --regio '#HH.DEU.EU'`
   (oder BBS-Einstellungen > Allgemein, auch in der Fern-GUI). Dasselbe gilt für `--setup … --cli BOX`.
   `--setup` mit einem Werkzeug wie `--add-port` richtet nur ein und endet; mit `--nogui` statt eines Werkzeugs
   startet PoPT danach im Vordergrund.
   `--add-port` meldet die Nummer („Port 0 added …“).
   Die Converse-Station (CLI-Typ CONV) legt `--add-station` nicht an (nur NODE, BOX, SYSOP): am PC
   einrichten und per Export/Import übertragen, siehe Punkt 4.
4. Zwei Wege, die Mailbox-Einstellungen mitzunehmen:
   - **Konfiguration exportieren/importieren** (Menü oder `--export-cfg` / `--import-cfg`). Sinnvoll sind
     die Bereiche `stations` (mit Stationstexten), `bbs` (Box-Einstellungen und Forward-Partner) und
     `beacons`. Erst mit `--dry-run` ansehen. Vor jedem Import legt PoPT selbst eine Sicherung unter
     `data/backup/<Zeit>/` an. Geheimnisse gehen nur mit `--with-secrets` mit.
   - Die Datenbank (Mails, BIDs, Warteschlange) steckt **nicht** im Konfigurationsexport. Sie wird erst
     beim Umstieg übernommen (Abschnitt 7).
5. PoPT als Dienst starten (z. B. systemd-Unit mit `--nogui`, Neustart bei Absturz). Hinweis: PoPT ohne
   GUI meldet sich über `--heartbeat` regelmäßig im Log.

---

## 2a. Erster Start der neuen Version (ab 2.127.63)

Beim ersten Start nach dem Update stellt PoPT einiges einmalig um und schreibt das ins Log (`data/logs/`,
beim Dienst auch `journalctl -u popt`). Das ist erwartet, kein Fehler:

- **Konfigurationsschema:** Die Konfiguration bekommt die Schema-Nummer 5 (ältere Dateien haben keine,
  das gilt als 0). Vorher kopiert PoPT alle Konfigurationsdateien nach
  `data/backup/<Datum-Zeit>-schema<alt>-5/` (z. B. `schema0-5`). Jeder Umstellungsschritt läuft nur einmal.
- **Rechte (N54):** Admin-Rechte gibt es nur noch nach dem SYS-Login. Bekannte Stationen behalten ihre
  bisherige Stufe, Unbekannte sind Gast. Vorher werden Konfiguration und UserDB gesichert (`data/backup/`,
  `data/UserDB.json.pre_n54`); die geänderten Rufzeichen stehen im Log und in
  `data/rights_n54_report.txt`. Die Liste danach durchsehen und bei Bedarf anpassen.
- **Verbindungsverlauf:** Er wandert aus `popt_cfg.popt` in die Datenbank (Tabelle `conn_hist`). Vor dem
  ersten Umzug sichert PoPT die Konfigurationsdateien noch einmal; das Log sagt „MH: Conn-History: backup
  before the move into the database“. Ohne Datenbank bleibt der Verlauf wie bisher in der Konfiguration.
- **Log-Archiv:** Logbuch, BBS- und Admin-Log älter als 30 Tage packt PoPT vor dem Aufräumen in
  `data/logs/archiv_<Version>.tar.gz` (nur für den Besitzer lesbar). Lässt sich das Archiv nicht schreiben,
  wird nichts gelöscht.

Die Sicherungen in `data/backup/` sind nur für den Besitzer lesbar. Für einen Rückweg auf die alte Version
gilt trotzdem Abschnitt 8: die eigene Sicherung aus Abschnitt 1 nehmen.

---

## 3. Dire Wolf per KISS-over-TCP

Der Funkport hängt an Dire Wolf auf derselben VM. PoPT verbindet sich per KISS über TCP.

**Weg A – PoPT verwaltet Dire Wolf** (Porttyp DIREWOLF): PoPT startet, überwacht und beendet Dire Wolf
selbst. Unter „Konfiguration“ wahlweise eigene `direwolf.conf` oder „Von PoPT erzeugen“. Die erzeugte
Datei enthält bereits `KISSPORT 0` vor dem KISS-Port von PoPT, sodass nur dieser eine Port offen ist.

Ohne GUI geht Weg A mit einem KISS-TCP-Port und `--extproc` (PoPT gestoppt, direwolf muss installiert sein):
```
python3 PoPT.py --add-port KISSTCP,127.0.0.1,10093                    # nach dem AXIP-Port: Port 1
python3 PoPT.py --extproc 1 --dw-adevice plughw:1,0 --dw-ptt serial,/dev/ttyUSB0,RTS --dw-autostart
```
Ohne `--dw-conf` schreibt PoPT die `direwolf.conf` selbst; ohne `--dw-autostart` startet nichts Dire Wolf
von selbst. Das Werkzeug fragt vor dem Speichern (`--yes` für Skripte).

**Weg B – Dire Wolf als eigener Dienst**, PoPT-Port vom Typ KISS-TCP, Adresse `127.0.0.1`, Port `10093`.
In der eigenen `direwolf.conf`:
```
KISSPORT 0
KISSPORT 10093
AGWPORT 0
```
`KISSPORT 0` zuerst: Dire Wolf 1.7 öffnet sonst zusätzlich seinen Standardport 8001 auf allen
Schnittstellen. In der conf kein Digipeater, keine Baken und kein IGate von Dire Wolf einschalten – das
macht PoPT, sonst gehen Aussendungen doppelt raus.

**Firewall:** Der KISS-Port von Dire Wolf darf von außen nicht erreichbar sein (wer ihn erreicht, kann
senden). Auf der VM nur Folgendes nach außen öffnen:
- UDP 10094 (AXIP) für die Nachbarn,
- TCP 10095 (Telnet), falls Telnet-Zugang gewünscht ist,
- sonst nur, was bewusst angeboten wird (Web, PRP …).

**Startreihenfolge:**
- Ab PoPT 2.127.55 ist sie egal, wenn am Port „Gerät neu öffnen“ eingeschaltet ist (ab Werk an). Ist
  Dire Wolf beim Start von PoPT noch nicht da, wartet der Port und versucht es im Abstand von 1, 2, 5, 10
  und dann 30 s erneut. Solange das Gerät fehlt, wird nichts gesendet; anstehende Baken und Digi-Frames
  werden verworfen, nicht aufgestaut.
- Ältere Versionen: Beim Weg B muss Dire Wolf **vor** PoPT laufen (systemd: `After=` und `Requires=` auf
  den Dire-Wolf-Dienst), sonst bleibt der Port aus. Bricht die Verbindung erst im Betrieb ab, verbindet
  PoPT in allen Versionen von selbst neu.

---

## 4. TNB-Import mit Vorschau und Hand-Liste

PoPT liest die TNN-Startdatei und zeigt, was es davon übernehmen kann. **Es wird nichts gespeichert**;
die Übernahme geschieht von Hand in den genannten Fenstern.

Aufruf im PoPT-Verzeichnis, mit Zuordnung TNN-Port = PoPT-Port:
```
python3 -m core.routing.tnb_import /pfad/zur/kopie/tnn179.tnb 0=1 5=0
```
(hier: TNN-Port 0 = PoPT-Port 1, TNN-Port 5 = PoPT-Port 0; die PoPT-Ports zählen ab 0).
Ohne Zuordnung behält ein TNN-Port seine Nummer und wird in der Ausgabe markiert.

Die Ausgabe zeigt jede Zeile der TNB mit einer Markierung:

| Zeichen | Bedeutung |
|---|---|
| `+` | wird abgebildet (Links, PARMS/L4PARMS, Status-Bake, L4AUTO je Port, eigene IP, ROUTES, feste AXIP-Routen, Converse-Hostname und Host-Links) |
| `!` | von Hand übernehmen |
| `-` | ohne Wirkung in PoPT |
| `E` | Fehler in der Zeile |

Am Ende steht die Liste **„Bitte von Hand übernehmen“**, geordnet nach dem Ort in PoPT (Fenster und Feld)
mit den Werten aus der TNB, bei Ports schon in PoPT-Einheiten umgerechnet. Typisch dabei:
- Ports und Port-Parameter (TXD, PACLEN, MAXFRAME, Zeiten, EAX). TNN-Werte mit „automatisch“ (MAX,
  PERS, SLOT, IRTT …) gibt es in PoPT nicht 1:1; dort einen festen, sinnvollen Wert setzen.
- AXIP-Adressen der Nachbarn, z. B. MD2ABC → 198.51.100.20 Port 10094.
- Text-Baken, Telnet-Port, MAILBOX-Kurzbefehl (in PoPT als CLI-Alias, z. B. `M` → Connect zu MD1BBS).
- Sysop-Passwort: wird nie angezeigt, in PoPT neu setzen.

**Nachbarn ohne feste AXIP-Route:** Bei TNN gelernte Routen haben keine Adresse in der TNB. PoPT lernt
die Adresse aus empfangenen Frames (MH-Liste) und behält sie über einen Neustart. Bis sich der Nachbar
einmal meldet, ist er nicht erreichbar. Wo die Adresse bekannt ist, besser fest eintragen.

Die Liste abarbeiten und danach das Routing-Fenster (Prüfung) ansehen: Es warnt z. B., wenn auf einem
Port Links stehen, die Node-Station dort aber nicht eingetragen ist.

**Bekannte Lücken** (vor dem Umstieg klären, ob sie gebraucht werden):
- IPCONV (Converse über TCP) gibt es in PoPT nicht. Hängt etwas daran (z. B. eine Brücke zu einem
  Chat-Dienst), ist das vor dem Umstieg zu lösen.
- TOP, Digimail MSG/MSY, PACSAT, GRAPH und externe TNN-Programme fehlen. TRACE gibt es nicht;
  CQ gibt es seit r42. TALK (ohne `ALL`) und TIME gibt es seit r41/r42.
- DXCLUSTER gibt es nicht als Befehl. Ersatz: ein CLI-Alias, der zum DX-Cluster connectet, z. B. als
  Sysop `ALIAS + DXC C MD1DXC` (Rufzeichen des Clusters einsetzen). Die Nutzer tippen dann `DXC`.
- `C!` bedeutet in PoPT etwas anderes als in TNN: In TNN ist es ein Connect ohne Reconnect (nach dem
  Trennen geht es nicht zurück in den Knoten). In PoPT ist `C!` ein Connect genau wie angegeben, ohne
  Wegsuche in der MH-Liste und ohne Netz-Routing. Ein Gegenstück zum TNN-`C!` gibt es nicht.
- Der Prompt hat ein festes Format; freie Textbefehle (Datei anzeigen) gibt es nicht. Ersatz:
  Info-/Langinfo-/News-Text.

---

## 5. Stationstexte je Port

Bei TNN gibt es einen C-Text je Port (`ctext.0`, `ctext.5` …). In PoPT:
- Einstellungen › Station › MD1NOD › Reiter **„Textvarianten“**.
- Für jede TNN-Textdatei eine Variante anlegen und den Text einfügen.
- Je Port wählen: normaler C-Text, eine Variante oder **kein** C-Text; dazu „ersetzen“ oder „anhängen“
  (anhängen wie bei TNN).
- Ein Zeitplan kann Varianten nach Uhrzeit wechseln (z. B. „Nachtmodus“ statt Textwechsel von Hand).
- Die Vorschau zeigt, welcher Text bei welchem Port und zu welcher Uhrzeit gilt.
- Gespeichert wird erst mit dem Speichern der Station.

Im Betrieb zeigt der Sysop-Befehl `TEXT` die aktuelle Wahl; `TEXT VAR <Name>` oder `TEXT VAR AUTO` schaltet um.
Das gilt nach SYS oder für Benutzer mit dem Recht „station_text“.

Der TNN-Textbefehl INFO entspricht dem Info-/Langinfo-Text der Station (Befehle INFO bzw. LINFO).

---

## 6. Converse-Station und Host-Links

1. **Converse-Station anlegen:** Einstellungen › Station › neue eigene Station **MD1NOD-10**, CLI-Typ
   **CONV**, an die gewünschten Ports hängen. Ein Connect an MD1NOD-10 führt dann direkt ins Converse,
   wie ConvSSID 10 bei TNN.
2. **Einstellungen › Converse**, Rahmen „Host-Links“:
   - Hostname wie bei TNN (aus `CONV HOSTNAME` der TNB; den Vorschlag zeigt der TNB-Import),
   - „Converse-Station“: MD1NOD-10,
   - zuletzt **„Host-Links einschalten“** – der Import schaltet das nie selbst ein.
3. **Partner** (je TNN-Zeile `CONV C …`) eintragen: Rufzeichen, Art (über AX.25 mit Port und Digis,
   über NET/ROM oder nur annehmen), aktiv. Den Converse-Namen leer lassen; PoPT übernimmt ihn vom Partner.
4. Ist der Partner selbst ein TNN, trägt dessen Sysop dort den neuen Host ein (Converse,
   `/l + <name> <rufzeichen> 254`). Einzelheiten: `doc/specs/converse_hostlinks.txt`, Abschnitt
   „TNN als Partner“.
5. Kontrolle: Converse-Fenster (Netz › Converse) oder `/cstat` im Converse.

Die Profile aus `profil.tab` (Spitznamen) werden nicht übernommen; die Nutzer setzen sie mit `/nick` neu.

---

## 6a. Digipeater und AXIP (ab 2.127.63)

Der Digipeater verhält sich jetzt näher an TNN. Vor dem Umstieg prüfen, ob das zur eigenen Station passt:

- **Fremde SSID still:** Ein Digi für ein Rufzeichen ohne SSID (z. B. MD1NOD) reagiert nur noch auf SSIDs,
  zu denen es einen Port mit derselben Nummer gibt oder die unter Einstellungen › Digipeater › Weiteres im
  Feld „Digi-SSIDs“ stehen (z. B. `1, 7`). Ein Connect über eine andere SSID bekommt kein DM und wird nicht
  digipeatet, wie bei TNN.
- **Nur auf Ports der Station** (ab Werk aus): Der Digi arbeitet dann nur auf Ports, auf denen seine
  Station eingetragen ist.
- **UI-Frames kürzen** (ab Werk aus): UI-Frames behalten ihren Weg. Wer das Kürzen will, schaltet „Auch bei
  UI-Frames kürzen“ ein; gespeicherte Einstellungen bleiben, wie sie sind. Der wirkungslose Schalter
  „Abgearbeitete VIAs kürzen“ ist entfernt.
- **Digi-Verbindungen höchstens** (Port-Einstellung, ab Werk 0 = ohne Grenze): Ist die Grenze erreicht,
  bekommt ein weiterer Connect über den Digi ein DM (nur mit „DM bei Fehlschlag“, sonst keine Antwort).
- **Kollision:** Ist die Weiterverbindung schon belegt (gleicher Anrufer, gleiches Ziel, gleicher Weg),
  bekommt der Anrufer ein DM, wie bei TNN; die bestehende Verbindung bleibt.

**AXIP-Sperre** (Einstellungen › Port › AXIP, ab Werk aus): Ist ein Nachbar nur kurz nach seiner eigenen
Sendung erreichbar (Firewall oder NAT auf seiner Seite), sendet der Port an ihn nur noch kurz nach einem
Frame von ihm. Connect-Versuche, Baken und Rundsprüche ins Leere werden verworfen und gezählt. Die drei
Zeiten („nach“, „Dauer“, „Antwortfenster“) sind einstellbar. Eingehende Frames werden nie gesperrt.

**Sperren im System-Web aufheben:** Im Bereich Sicherheit des System-Webs lässt sich eine **automatische**
Sperre einzeln aufheben (nur admin, mit erneuter Passwortabfrage, steht im Audit; ab Werk aus). Eine von
Hand gesetzte Sperre hebt nur der Sysop am Gerät auf.

---

## 7. BBS-Datenbank kurz vor dem Umstieg übernehmen und abgleichen

Mails, BIDs und Forward-Warteschlange liegen in der Datenbankdatei `data/popt_db`. Eine Funktion
„Mailbox aus einer anderen Instanz zusammenführen“ gibt es nicht. Übernommen wird die **ganze**
Datenbankdatei der alten Box. Sie ersetzt die Datenbank der neuen Instanz vollständig, also auch
Benutzerdaten, MH und Statistik. Deshalb erst ganz am Ende, unmittelbar vor dem Umschalten.

Ablauf:
1. Forward-Partner kurz vorher informieren. Auf der alten Box im Seitenreiter „BBS“ per Rechtsklick
   den ausgehenden Forward sperren und laufende Forwards abwarten (`FWDINFO STATUS ALL` zeigt nur an;
   ein Befehl der Mailbox: an MD1BBS connecten, dann SYS).
2. **Zählstand alt** festhalten:
   ```
   python3 -I tools/popt_dbtool.py info
   ```
   (Zeilen je Tabelle, u. a. eingegangene Mails, ausgehende Mails, BIDs, Forward-Warteschlange).
   Dazu `FWDINFO STATUS ALL` (Warteschlange je Partner) notieren.
3. Alte PoPT-Instanz **beenden**. Danach `popt_dbtool.py check` auf die alte Datei.
4. Neue Instanz auf der VM **beenden**. Die Datei übertragen und einspielen:
   ```
   python3 -I tools/popt_dbtool.py restore /pfad/zur/kopie/popt_db --apply
   ```
   (`restore` geht nur bei gestopptem PoPT und sichert den bisherigen Stand vorher.)
5. **Zählstand neu** prüfen: `popt_dbtool.py check` und `popt_dbtool.py info`. Die Zeilenzahlen der
   Mail-, BID- und Warteschlangen-Tabellen müssen mit Schritt 2 übereinstimmen.
6. Neue Instanz starten. `FWDINFO STATUS ALL` muss dieselbe Warteschlange je Partner zeigen.
   Stichprobe: einige Mails lesen, eine eigene Testmail an die eigene Box schreiben.
7. Die Forward-Partner auf den neuen Weg umstellen lassen (Abschnitt 9), dann den Forward freigeben.

Hinweise:
- Die Box-Einstellungen und Forward-Partner kommen aus dem Konfigurationsexport (Abschnitt 2), nicht
  aus der Datenbank. Beides muss zusammenpassen (gleiches Box-Rufzeichen MD1BBS).
- Neue BIDs bleiben eindeutig; die Box prüft vor jeder Vergabe gegen alle bekannten BIDs.
- Mit MySQL wird die Datenbank mit `popt_dbtool.py export` / `import` übertragen (oder mit den Mitteln
  von MySQL); die neue Instanz zeigt dann über Einstellungen › System › Datenbank auf diese Datenbank. Derselbe Weg zieht von SQLite
  nach MySQL um und zurück (`import ORDNER --mode existing --apply`).

---

## 8. Rückweg

Der Rückweg muss vorher feststehen und geübt sein:
1. Neue Instanz beenden; auf der VM den Funkport freigeben (Dire Wolf beenden, wenn TNN das Funkgerät
   wieder selbst braucht).
2. TNN mit unveränderter Startdatei und Startumgebung wieder starten (Sicherung aus Abschnitt 1).
3. Alte PoPT-Box mit ihrem gesicherten `data/` starten.
4. Mails, die nach dem Umstieg auf der neuen Instanz eingegangen sind, fehlen der alten Box. Wer sie
   mitnehmen will, spielt die Datenbankdatei der neuen Instanz auf die alte Box zurück (`popt_dbtool.py
   restore`) – nur bei gleicher oder kompatibler PoPT-Version. Sonst die Forward-Partner bitten,
   die betroffenen Mails erneut anzubieten.
5. Nachbarn und Forward-Partner informieren, dass der alte Weg wieder gilt.

Ein Rückweg auf eine **ältere** PoPT-Version verliert Einstellungen, die diese Version nicht kennt: Sie
löscht solche Bereiche beim Speichern (z. B. 2.127.11: Routing, Schutzschicht, Rechte, Dateiübertragung;
Ports und Stationen bleiben). Deshalb für den Rückweg die alte Installation unverändert aufheben und
ihr gesichertes `data/` verwenden, nicht das der neuen Instanz.

---

## 9. Checkliste nach dem Start

**Ports**
- [ ] Alle Ports laufen (Port-Einstellungen: Zustand; kein „verbindet …“ dauerhaft).
- [ ] Funkport: Dire Wolf läuft, eigene Aussendung im Monitor sichtbar, Gegenstation hört sie.
- [ ] AXIP-Port: Frames der Nachbarn kommen an (MH-Liste).
- [ ] Telnet: Login von außen klappt, Sperren wirken.
- [ ] Von außen ist nur offen, was offen sein soll (KISS-Port 10093 nicht).

**Links**
- [ ] Routing-Fenster: alle Nachbarn (MD2ABC, MD3DEF, MD4GHI) mit Qualität und Laufzeit.
- [ ] Routing-Prüfung ohne Warnung (Node-Station an jedem Port mit Links).
- [ ] Connect an MD1NOD und an den Alias NOD von einem Nachbarn aus.
- [ ] Nachbarn ohne feste AXIP-Adresse: gemeldet und erreichbar.
- [ ] Connect über den Digi von einem Nachbarn aus; eine fremde SSID bekommt kein DM (Abschnitt 6a).
- [ ] AXIP-Sperre nur an, wenn ein Nachbar hinter NAT ins Leere läuft; dann im Log die Warnung je Sperre.

**Converse**
- [ ] Connect an MD1NOD-10 führt ins Converse.
- [ ] Host-Links verbunden (`/cstat`), andere Hosts sichtbar.

**Forward**
- [ ] `FWDINFO STATUS ALL`: alle Partner, Warteschlange wie vor dem Umstieg.
- [ ] Ein Forward mit jedem Partner in beide Richtungen gelaufen.
- [ ] Testmail lokal und an einen Partner.
- [ ] Kurzbefehl zur Box (z. B. `M`) funktioniert vom Node aus.

**Baken**
- [ ] Text-Bake auf dem Funkport im eingestellten Abstand.
- [ ] Status-Bake (Routing › Konfiguration › Parameter) auf den gewünschten Ports.
- [ ] MAIL-Bake der Box.
- [ ] Keine doppelten Baken (Dire Wolf bakt nicht selbst).

**Danach**
- [ ] Datenbank regelmäßig sichern, z. B. täglich per cron `python3 -I tools/popt_dbtool.py backup --apply`
      (behält mehrere Stände; geht im laufenden Betrieb). Die eingebaute nächtliche Sicherung ist ab Werk aus.
- [ ] TNN-Autostart und alte Box dauerhaft abschalten, sobald der Betrieb stabil ist; Sicherungen behalten.
