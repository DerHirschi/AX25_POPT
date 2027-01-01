# TX-Sperre zwischen Dire-Wolf-Ports

Laufen zwei oder mehr Funkgeräte nah beieinander, etwa auf einem Mast oder in einem Gehäuse, stört das Senden des
einen oft den Empfang des anderen. Mit der TX-Sperre sendet ein Port nicht, solange ein anderer Port seiner Regel
sendet oder empfängt. PoPT hält die Frames dieses Ports so lange zurück und gibt sie danach ab. Verbindungen merken
davon nur, dass die Antwort etwas später kommt: T1 läuft nicht ab, solange PoPT einen Frame zurückhält.

**Ab Werk gibt es keine Regel, die Sperre ist aus.** Dann fragt kein Port etwas, und alles läuft wie ohne Sperre.

## Wo man sie einstellt

Einstellungen › Port, ein Port mit Dire Wolf von PoPT, Unterreiter „Zustand und Log“, Knopf **„TX-Sperre …“**. Der Dialog gilt
für alle Dire-Wolf-Ports zusammen, nicht nur für den Port, auf dem man ihn öffnet.

- Links stehen die Regeln. Mit „Neu“ und „Löschen“ fügt man welche hinzu oder entfernt sie (höchstens 16).
- Rechts steht die gewählte Regel:

| Feld | Bedeutung | Ab Werk |
|---|---|---|
| Regel an | Eine ausgeschaltete Regel bleibt gespeichert, wirkt aber nicht. | an |
| Ports | 2 bis 8 Ports, die sich sperren. Angeboten werden nur Ports mit einer Dire-Wolf-Instanz von PoPT. | – |
| Sperrt bei | Senden des anderen (seine PTT), Empfang des anderen (sein DCD) oder beides | Senden |
| Richtung | gegenseitig: jeder sperrt jeden. „Nur einer hat Vorrang“: der Port bei „Vorrang hat“ sperrt die anderen, wird selbst aber nie gesperrt. | gegenseitig |
| Nachlauf | So lange (ms) bleibt die Sperre nach dem Ende des Sendens oder Empfangs stehen, 0 bis 10000. | 300 |
| Höchstdauer | Dauert ein Empfang länger (ms), wird er nicht mehr beachtet, bis er einmal abfällt. So sperrt eine hängende Rauschsperre nie für immer. Ein so langes Senden sperrt weiter, mit einer Warnung im Log, denn zwei Sender gleichzeitig wären schlimmer. 1000 bis 600000. | 60000 |

Unten steht der Zustand als Text, etwa „Sperre an: 1 Regel(n)“, dazu je Port „frei“ oder „gesperrt durch Port …“.
„OK“ prüft die Regeln und setzt sie sofort, ohne Neustart.

## Woher PoPT weiß, dass ein Port sendet oder empfängt

- **Senden:** Die Zeilen „PTT n = 0/1“, die Dire Wolf mit `-d o` schreibt (Haken „Dire Wolf meldet PTT (-d o)“
  der Instanz). Dazu zählt der Moment, in dem PoPT einen Frame an Dire Wolf gibt, auch bevor die PTT-Zeile kommt.
- **Empfang:** Die Zeilen „DCD n = 0/1“ von Dire Wolf oder die DCD-Leitung an einem GPIO-Eingang (siehe
  `doc/anleitungen/direwolf_dcd_gpio.md`).
- Kommt von einem Port nichts mehr, weil seine Instanz gestoppt wurde, sperrt er auch nichts mehr. Ein gestoppter
  Port kann ohnehin nicht senden.

## Fernbedienung

Ein Fern-Admin liest die Regeln mit `ext.txlock` und setzt sie mit `ext.txlock_set` (Rolle admin, ohne
Step-up). Jeder solche Befehl steht im Audit. In der Fern-GUI ist der Dire-Wolf-Bereich der Port-Einstellungen
nicht zu sehen; der Weg ist für Werkzeuge und eine spätere Fern-Ansicht gedacht.

## Was die Sperre nicht tut

- Sie sendet nichts und schaltet keinen Ausgang. Sie hält nur Frames in PoPT zurück.
- Sie unterbricht keine laufende Sendung. Einen hängenden Sender beendet der Dauerträger-Schutz (eigene Anleitung).
- Sie wirkt nur auf Frames, die durch PoPT gehen. Was Dire Wolf selbst sendet (eigene Baken in der direwolf.conf),
  hält sie nicht auf. Dafür gibt es in Dire Wolf den Eingang `TXINH`.

## Einstellungen in der Konfiguration

Schlüssel `txlock_cfg` in der Hauptkonfiguration:

```
txlock_cfg = {'rules': [{'ports': [1, 2], 'events': 'tx', 'direction': 'mutual',
                         'hold_ms': 300, 'max_ms': 60000, 'on': True}]}
```

Die Regeln nennen Port-Nummern dieses Rechners. Darum sind sie bisher nicht Teil von Export und Import der
Einstellungen: Ein Export enthält sie nicht, ein Import behält den lokalen Wert (wie `web.sys.net`). Sie
gelten als Laufzeit-Bereich (`RUNTIME_SECTIONS`): Ein Schreiben der Konfiguration aus der Ferne lehnt sie ab,
aus der Ferne ändert sie nur der Dialog über `ext.txlock_set` (admin, im Audit).

Ändert ein Fern-Admin die Regeln, steht im Audit eine Zeile `ext txlock_set` mit den alten und den neuen Regeln,
etwa `old=none new=1,2 tx mutual 300/60000 on`.
