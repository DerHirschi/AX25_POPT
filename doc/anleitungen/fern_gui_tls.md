# TLS für die Fern-GUI: Zertifikat und Schlüssel selbst erzeugen

Mit TLS sind Passwort und Inhalt zwischen Fern-GUI und Station verschlüsselt. PoPT braucht dafür zwei Dateien
auf dem Rechner der **Station**:

- `cert.pem` – das Zertifikat (öffentlich, darf jeder sehen)
- `key.pem` – der private Schlüssel (geheim, nur für dich lesbar, nie weitergeben)

Eine Zertifizierungsstelle (Let's Encrypt o.ä.) ist **nicht** nötig. Die Fern-GUI prüft das Zertifikat über
seinen **Fingerabdruck** (SHA-256): Beim ersten Verbinden zeigt sie ihn an, du vergleichst ihn mit dem, den das
Skript unten ausgibt, und bestätigst. Danach merkt sich die Fern-GUI ihn je Station. Ändert er sich später
unerwartet, warnt sie und verbindet nicht.

Dasselbe Paar kannst du auch für BBS-Web, System-Web und den Mailserver (STARTTLS/STLS) nehmen (Abschnitt
„System-Web“ unten).

Ohne TLS geht es auch, am besten nur, wenn der Weg schon geschützt ist (SSH-Tunnel, VPN). Am sichersten bleibt der
Zugang dafür auf `127.0.0.1`, erreicht über einen SSH-Tunnel (`ssh -L 10083:127.0.0.1:10083 <Station>`, dann mit
`127.0.0.1` verbinden). Eine andere Adresse ohne TLS nimmt PoPT mit einer Klartext-Warnung an: Passwort und Inhalte
gehen dann unverschlüsselt durchs Netz, auch von und zu öffentlichen Adressen. Passwörter und Adressen bleiben in der
Fern-GUI als `***` maskiert, solange der Schalter „Geheimnisse ohne TLS“ (Einstellungen › Fern-GUI) aus ist; jede Anmeldung von einer
öffentlichen Adresse steht im Audit, und die Fern-GUI fragt nach, bevor sie ohne TLS zu einer öffentlichen Adresse
verbindet. Empfohlen bleiben TLS, VPN oder ein SSH-Tunnel.

Englische Fassung: `doc/anleitungen/remote_gui_tls_en.md`.

## 1. Zertifikat erzeugen

Die Skripte liegen in `doc/Scripts/tls/`. Sie überschreiben nie ein vorhandenes Paar.

### Linux (auch Raspberry Pi) und macOS

```bash
sh doc/Scripts/tls/tls_schluessel.sh
```

Legt `~/popt_tls/cert.pem` und `~/popt_tls/key.pem` an (Ordner 0700, Schlüssel 0600) und gibt den
Fingerabdruck aus. Ein anderer Ordner: `sh doc/Scripts/tls/tls_schluessel.sh /pfad/zum/ordner`.
Braucht nur `openssl` (Linux: Paket `openssl`, meist schon da; macOS: immer dabei).

Fingerabdruck später noch einmal anzeigen:

```bash
sh doc/Scripts/tls/tls_schluessel.sh --zeigen
```

### Windows

In PowerShell 7 (`pwsh`):

```powershell
pwsh -File doc\Scripts\tls\tls_schluessel.ps1
```

Legt `%USERPROFILE%\popt_tls\cert.pem` und `key.pem` an, sperrt den Schlüssel für andere Benutzer und gibt den
Fingerabdruck aus. Ein anderer Ordner: `-Ordner D:\tls`, nur anzeigen: `-Zeigen`.
Das Skript nimmt `openssl`, wenn es da ist (z.B. mit „Git for Windows“), sonst die Bordmittel von PowerShell 7.
Das alte Windows PowerShell 5.1 reicht allein nicht: dann `winget install Microsoft.PowerShell` und das Skript
mit `pwsh` starten.

### Von Hand (ein Befehl, wenn openssl da ist)

```bash
openssl req -x509 -newkey rsa:3072 -sha256 -nodes -days 3650 -subj "/CN=PoPT" -keyout key.pem -out cert.pem
chmod 600 key.pem
openssl x509 -in cert.pem -noout -fingerprint -sha256
```

## 2. In PoPT eintragen (Station)

**Mit GUI:** Einstellungen › **Fern-GUI**

- „Fern-GUI-Zugang einschalten“ an
- Adresse: `0.0.0.0` (alle Netzkarten) oder die Adresse einer Netzkarte; `127.0.0.1` = nur dieser Rechner
- Port: frei wählbar (im Router weiterleiten, wenn die Fern-GUI von außen kommt)
- TLS-Zertifikat: voller Pfad zu `cert.pem`
- TLS-Schlüssel: voller Pfad zu `key.pem`
- Speichern

Zertifikat und Schlüssel gehören zusammen – beide oder keins. Ohne beide startet der Zugang auf einer anderen Adresse
als `127.0.0.1` nur mit der Klartext-Warnung (siehe oben).

**Ohne GUI (Pi, Server):**

```bash
python3 PoPT.py --web gui on --web-host 0.0.0.0 --web-tls "$HOME/popt_tls/cert.pem,$HOME/popt_tls/key.pem"
```

PoPT startet den Zugang nicht, wenn der Schlüssel für andere Benutzer lesbar ist (Linux/macOS: `chmod 600`).

## 3. Verbinden (Fern-GUI)

1. Im PoPT auf dem anderen Rechner das Menü „Mit entferntem PoPT verbinden …“ (oder `python3 PoPT.py --remote`):
   Rechner, Port, Haken bei **TLS (verschlüsselt)**, Rufzeichen, Passwort.
2. Beim ersten Mal erscheint „Zertifikat der Station“ mit dem Fingerabdruck in zwei Zeilen.
3. Mit der Ausgabe des Skripts auf der Station vergleichen. Nur wenn **alle** Zeichen gleich sind: übernehmen.
4. Ab dann verbindet die Fern-GUI ohne Rückfrage.

## System-Web

Das System-Web (Sysop im Browser) läuft ab Werk nur auf diesem Rechner. Aus dem Netz erreichbar wird es erst mit
„Aus dem Netz“ (Einstellungen › Web › System-Web, nur am Programm): „Heimnetz (private Adressen)“ oder „Auch
öffentliche Adressen“.

- **Mit TLS:** im System-Web-Reiter Zertifikat und Schlüssel eintragen oder „Dateien der Fern-GUI übernehmen“ –
  dann gilt dasselbe Paar wie oben. Der Browser kennt das selbst erzeugte Zertifikat nicht und warnt beim ersten
  Aufruf; vergleiche den Fingerabdruck, den er anzeigt, mit der Ausgabe des Skripts, bevor du ihn annimmst. Mit TLS
  sieht ein admin Hostnamen und Adressen im Klartext.
- **Ohne TLS:** Passwort und Inhalte gehen im Klartext durchs Netz. PoPT warnt rot in den Einstellungen und auf der
  Anmeldeseite und zeigt nie Geheimnisse. Bei „Auch öffentliche Adressen“ steht jede Anmeldung von einer
  öffentlichen Adresse im Audit. Besser: SSH-Tunnel (`ssh -L 10082:127.0.0.1:10082 <Station>`) und „Aus dem
  Netz“ auf „Aus“ lassen.
- **Hinter einem Reverse-Proxy:** „Hinter Reverse-Proxy“ einschalten und den Proxy in der Sicherheit unter
  vertrauten Proxys für `web_sys` eintragen. Der Proxy muss TLS haben und `X-Forwarded-Proto: https` senden;
  sonst antwortet PoPT mit 403. Nur der eingetragene Proxy darf verbinden.
- **Erlaubte Hostnamen:** die Namen, unter denen du die Station im Browser aufrufst (sonst 400).

## Erneuern

Das Zertifikat gilt 3650 Tage. Zum Erneuern auf der Station `cert.pem` und `key.pem` löschen, das Skript neu
starten und PoPT bzw. den Fern-GUI-Zugang neu starten. Jede Fern-GUI zeigt beim nächsten Verbinden
„ACHTUNG: Das Zertifikat der Station … hat sich geändert“ mit dem alten und dem neuen Fingerabdruck: den neuen
mit der Ausgabe des Skripts vergleichen und nur dann übernehmen.

Eine Warnung „Zertifikat geändert“, **ohne** dass du erneuert hast, heißt: nicht verbinden – jemand könnte
dazwischen sitzen.

## Häufige Fehler

| Meldung | Ursache |
|---|---|
| „Zertifikat und Schlüssel nur zusammen“ | Nur eine der beiden Dateien eingetragen |
| Zugang startet nicht, Log nennt den Schlüssel | `key.pem` ist für andere lesbar: `chmod 600 key.pem` |
| „Zertifikat noch nicht bestätigt“ | Fingerabdruck beim ersten Verbinden nicht übernommen |
| „Zertifikat geändert – nicht verbunden“ | Station hat ein neues Zertifikat (siehe Erneuern) oder jemand sitzt dazwischen |
