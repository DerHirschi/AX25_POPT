# BBS-Datenbank reparieren (B0.17)

Ältere PoPT-Versionen haben empfangene Mails mit einem fehlerhaften Kopf-Parser zerlegt. Einige Mails stehen
deshalb falsch in der Datenbank. Neue Mails speichert PoPT richtig. Das Werkzeug
[`doc/Scripts/bbs_cleanup_b017.py`](../Scripts/bbs_cleanup_b017.py) sucht die alten Fälle, zählt sie und repariert
sie auf Wunsch. Es ist für einen einzigen Lauf gedacht; ein zweiter Lauf ändert nichts mehr.

## Wann ist es nötig?

Nur wenn deine BBS schon mit einer älteren PoPT-Version Mails empfangen hat (vor dem neuen Empfangsparser,
Dezember 2026). Typische Anzeichen:

- Bulletins im OpenBCM-Format (mit `From:`/`To:` unter den R:-Zeilen) fangen mitten im Text an: der erste Absatz
  fehlt.
- Der Text einer Mail steht im Kopf statt im Text, z. B. WP-Zeilen (`On 261219 MD8XYZ/U @ ...`) direkt unter den
  R:-Zeilen. Die Anzeige mit `R` zeigt ihn schon wieder an, in der Datenbank steht er aber noch im Kopf.
- Bei Mails fehlt die Absender-BBS (`from_bbs` leer), obwohl die R:-Zeilen sie nennen.

Bist du unsicher, mach einfach den Trockenlauf (Schritt 3): Er ändert nichts und zeigt nur Zahlen.

## Was du brauchst

- Python 3.8 oder neuer (unter Windows `py -3` statt `python3`). Das Werkzeug braucht nur die Standardbibliothek
  und importiert nichts aus PoPT. Wer PoPT als `.exe` nutzt, braucht dafür ein eigenes Python.
- Die SQLite-Datenbank `popt_db` im Datenordner von PoPT (normalerweise `data/` im PoPT-Ordner).
  **MySQL wird nicht unterstützt.**

Die Ausgabe zeigt immer nur Zahlen: keine Rufzeichen, Betreffs, Texte oder BIDs.

## Die zwei Modi

| Aufruf | Was passiert |
|---|---|
| ohne `--mode` | nur zählen: der Trockenlauf, die Datenbank wird nur lesend geöffnet |
| `--mode repair` (a) | Text aus dem Kopf in den Text verschieben, leere Absender-BBS aus der untersten R:-Zeile füllen, Mails mit verlorenem ersten Absatz als „Text unvollständig“ markieren |
| `--mode mark` (b) | nur die Mails mit verlorenem ersten Absatz markieren, sonst nichts ändern |

Ohne `--apply` zeigt ein Modus nur, **was** er ändern würde. Erst `--apply` schreibt.

Was nie geändert wird:

- Ein verlorener erster Absatz lässt sich nicht wiederherstellen; die Mail wird nur markiert (Tabelle
  `pms_in_mark`, Markierung `TEXT_INCOMPLETE`). Die Mail selbst bleibt, wie sie ist.
- Mails, bei denen sich der Verlust nicht messen lässt (`F1_SUSPECT`, z. B. binär weitergeleitete Mails), werden
  nur gezählt, nie markiert.
- Text wird nur verschoben, wenn dabei außer Zeilenenden kein Byte verloren geht oder hinzukommt. Sonst bleibt
  die Mail unverändert.
- `BID_MISMATCH` (gespeicherte BID weicht von der BID der R:-Zeilen ab) und `SUBJECT_NUMERIC` (Betreff nur aus
  Ziffern) werden nur gezählt: diese Mails musst du selbst ansehen.

## Schritte

1. **PoPT beenden.** Das Werkzeug darf nicht schreiben, während PoPT läuft. Merkt es, dass die Datenbank in
   Benutzung ist, bricht es ab und schreibt nichts. Verlass dich aber nicht darauf: beende PoPT vorher selbst.

2. **Eigene Sicherung (empfohlen).** Kopiere `popt_db` und, falls vorhanden, `popt_db-wal` und `popt_db-shm` in
   einen anderen Ordner. Das Werkzeug legt zusätzlich selbst eine Sicherung an (Schritt 5).

3. **Trockenlauf:** Er zählt nur, was er findet. Die Befehle gelten im PoPT-Ordner; `<data>` ist dein
   Datenordner, z. B. `data`.

   ```
   python3 -I doc/Scripts/bbs_cleanup_b017.py <data>/popt_db
   ```

   Beispiel einer Ausgabe (erfundene Zahlen):

   ```
   B0.17 dry run - numbers only
   pms_in_msg rows: 4210  B=3980  P=230
   Found:
     F1_LOST              12  B=12
     F1_SUSPECT            3  B=3
     TEXT_IN_HEADER        5  B=4  P=1
     FROM_BBS_EMPTY       40  B=38  P=2
     BID_MISMATCH          1  P=1
     SUBJECT_NUMERIC       0
   ```

   Stehen überall Nullen, ist nichts zu tun.

4. **Modus wählen und ansehen, was er ändern würde:**

   ```
   python3 -I doc/Scripts/bbs_cleanup_b017.py <data>/popt_db --mode repair
   ```

   (oder `--mode mark`). Unter „Would change“ steht, wie viele Mails markiert (`mark`), verschoben (`text`) und
   ergänzt (`from_bbs`) würden.

5. **Ausführen:**

   ```
   python3 -I doc/Scripts/bbs_cleanup_b017.py <data>/popt_db --mode repair --apply
   ```

   - Zuerst prüft das Werkzeug, ob die Datei eine PoPT-BBS-Datenbank in bekannter Form ist und ob sie heil ist
     (`PRAGMA quick_check`). Ist sie beschädigt, bricht es ab: dann zuerst eine Sicherung zurückspielen.
   - Dann sperrt es die Datenbank für andere Schreiber und legt die Sicherung an: `popt_db` (und `-wal`, `-shm`,
     falls vorhanden) in `<data>/b017_backup_<Datum-Zeit>/`. Mit `--backup-dir <Ordner>` wählst du einen anderen,
     noch nicht vorhandenen Ordner.
   - Danach schreibt es alle Änderungen in **einer** Transaktion. Bei einem Fehler wird nichts geändert
     („Error, nothing written“).
   - Am Ende zeigt es unter „Written“ die geschriebenen Zahlen und unter „Backup“ den Pfad der Sicherung.

6. **Ergebnis prüfen.** Ein zweiter Trockenlauf mit `--mode repair` zeigt unter „Would change“ nur noch Nullen.
   Unter „Found“ bleiben `F1_LOST` und `F1_SUSPECT` stehen: der Verlust ist ja nicht behoben, die Mails sind nur
   markiert. Dann PoPT starten und einige der betroffenen Bulletins lesen.

## Zurück zum alten Stand

1. PoPT beenden.
2. `popt_db`, `popt_db-wal` und `popt_db-shm` im Datenordner löschen oder umbenennen.
3. Die Dateien aus dem Sicherungsordner `b017_backup_<Datum-Zeit>/` (oder aus deiner eigenen Sicherung) zurück in
   den Datenordner kopieren. Gibt es in der Sicherung keine `-wal`/`-shm`, ist das in Ordnung.
4. PoPT starten.

Mails, die nach der Reparatur empfangen wurden, sind danach nicht mehr da; spiel die Sicherung also möglichst
bald zurück, wenn du sie brauchst.

## Hinweise

- Die Markierung steht in der Tabelle `pms_in_mark`, die PoPT ohnehin anlegt. `pms_in_msg` behält ihre
  Spalten, ältere PoPT-Versionen stört die Reparatur nicht. Ab R83 gibt die Lese-Fassade des Message-Centers die
  Markierung „Text unvollständig“ mit (`text_incomplete`); die Anzeige im Fenster baut DEV-GUI-2.
- `--json` gibt dieselben Zahlen als JSON aus.
- Rückgabewerte: `0` fertig, `1` Fehler (nichts geschrieben), `2` falscher Aufruf.
