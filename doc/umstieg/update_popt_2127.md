# Umstieg: PoPT 2.127.x → aktueller Stand (Entwurf)

Für eine laufende PoPT-Installation (mit oder ohne GUI), die auf den aktuellen Stand gebracht werden
soll. Beispielwerte: Station MD1ABC, Installation in `/opt/popt` (Dienst `popt`) oder im eigenen
Home-Ordner (Desktop).

Grundsatz: Ein Update ändert die Konfiguration. Ältere Versionen kennen neue Einstellungsbereiche nicht
und löschen sie beim Speichern. Ein Rückweg geht deshalb **nur** mit der Sicherung aus der Zeit der
alten Version.

---

## 1. Vorher

- [ ] Changelog (`doc/changelog.txt`) ab der eigenen Version lesen, besonders Einträge mit **ACHTUNG**.
- [ ] Eigene Version notieren (Fenstertitel bzw. Log-Kopf, z. B. `2.127.40`) und den git-Stand:
      `git -C /opt/popt rev-parse --short HEAD`.
- [ ] Zeitpunkt wählen, zu dem kein Forward läuft; Forward-Partner und Nutzer kurz informieren.

## 2. Sicherung

1. PoPT beenden (GUI: Menü › Beenden; Dienst: `sudo systemctl stop popt`). Erst wenn PoPT ganz beendet
   ist, sind Konfiguration und Datenbank vollständig gespeichert.
2. Den ganzen Ordner `data/` an einen zweiten Ort kopieren. Darin liegen Konfiguration
   (`popt_cfg.popt`, `port<N>.popt`), Stationen und Texte (`userdata/`), die Datenbank (`popt_db`) und
   die Mailbox (`bbs/`).
3. Mit MySQL/MariaDB zusätzlich die Datenbank sichern:
   ```
   python3 -I tools/popt_dbtool.py --mysql-db popt_db export --apply
   ```
   Das Passwort kommt aus `--mysql-password-file` oder wird abgefragt, nie auf der Befehlszeile.
4. Für einen schnellen Rückweg die **ganze alte Installation** unverändert aufheben (Ordner kopieren
   oder den git-Stand aus Schritt 1 notiert lassen).

`update_popt.sh` legt die Sicherung von `data/` selbst an (`backups/popt_data_<Zeit>.tgz`, die letzten 5
bleiben). Eine eigene Kopie an einem zweiten Ort ersetzt sie nicht.

## 3. Update

**Mit dem Update-Skript** (Installation per `install_popt.sh` oder nach `doc/Scripts/popt.service`):
```
sudo systemctl stop popt                       # nur beim Dienst
sudo -u popt /opt/popt/update_popt.sh master   # Desktop: ./update_popt.sh master
sudo systemctl start popt
```
Das Skript prüft zuerst (PoPT läuft nicht, keine lokalen Änderungen an versionierten Dateien), sichert
`data/`, holt den neuen Stand per git und aktualisiert die Python-Pakete. Scheitert git, ändert es nichts.

**Meshtastic-Zusatz:** Das Skript nimmt `requirements-meshtastic.txt` mit, wenn in `.popt_install` die
Zeile `POPT_MESHTASTIC=1` steht oder das bisherige venv das Paket `meshtastic` schon hat (eine ältere
Installation, auch beim Neubau des venv). Die Ausgabe zeigt dann z. B.
`📦 Pakete: requirements-core.txt (core) + Meshtastic`. Fehlt die Datei im neuen Stand, gibt es einen
Hinweis, das Update läuft weiter.

**Windows/macOS mit PoPT.exe:** PoPT beenden, `data/` sichern (Schritt 2), die neue exe in einen neuen
Ordner entpacken und das gesicherte `data/` hineinkopieren. Den alten Ordner aufheben.

## 4. Erster Start

1. Starten und das Log ansehen (`data/logs/`, beim Dienst auch `journalctl -u popt`). Ohne GUI schreibt
   PoPT alle 15 Minuten eine Statuszeile („Headless: running …, ports 2/2 …“).
2. Meldet PoPT beim Start einen Fehler in der Konfiguration, **nicht** weiterarbeiten und nicht speichern,
   sondern beenden und den Rückweg (Abschnitt 6) nehmen oder den Fehler melden.
3. Neue Einstellungen und Hinweise aus dem Changelog nachsehen (neue Bereiche starten mit
   Werkseinstellung).

## 5. Prüfliste nach dem Update

**Ports**
- [ ] Alle Ports laufen (Port-Einstellungen: Zustand; kein dauerhaftes „verbindet …“).
- [ ] Funkport: eigene Aussendung im Monitor, Gegenstation hört sie.
- [ ] AXIP/Telnet: Frames bzw. Logins von außen kommen an.

**Stationen und Dienste**
- [ ] Connect an die eigenen Stationen (Node, Box, Converse) von einer anderen Station aus.
- [ ] Routing-Fenster: Nachbarn mit Qualität und Laufzeit, Routing-Prüfung ohne Warnung.
- [ ] Mailbox: `FWDINFO STATUS ALL` zeigt alle Partner, ein Forward in beide Richtungen ist gelaufen.
- [ ] Baken auf den gewünschten Ports, keine doppelten.
- [ ] Fernwartung (PRP), Web und Benachrichtigungen, soweit genutzt.

**Danach**
- [ ] Datenbank: `python3 -I tools/popt_dbtool.py check` ohne Fehler.
- [ ] Sicherung der alten Version aufheben, bis der neue Stand einige Tage stabil läuft.

## 6. Rückweg auf die alte Version

1. PoPT beenden.
2. Die alte Installation wiederherstellen: den aufgehobenen Ordner zurückkopieren oder per git auf den
   notierten Stand gehen (`git -C /opt/popt switch --detach <alter Stand>`; danach die Python-Pakete
   wie vor dem Update).
3. Das gesicherte `data/` **aus der Zeit der alten Version** zurückspielen, nicht das des neuen Stands.
   Die alte Version würde sonst die ihr unbekannten Bereiche löschen (z. B. 2.127.11: Routing,
   Schutzschicht, Rechte, Dateiübertragung; nur Ports und Stationen bleiben).
4. Mit MySQL/MariaDB die alte Datenbank zurückspielen (in eine neue, leere Datenbank, siehe
   `doc/anleitungen/mysql_setup.txt`, und unter Einstellungen › System › Datenbank darauf stellen).
5. Starten und die Prüfliste (Abschnitt 5) durchgehen.

Was seit dem Update neu hinzukam (Mails, MH, Statistik), fehlt nach dem Rückweg. Mails lassen sich von
den Forward-Partnern erneut anbieten.

Später wieder aktualisieren: erst das gesicherte `data/` des neueren Stands zurückspielen, dann
aktualisieren.
