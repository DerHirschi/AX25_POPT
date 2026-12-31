# Dauerträger-Schutz: ein hängender Sender wird gestoppt

Bleibt die PTT eines Ports hängen, etwa weil ein TNC abstürzt, eine Leitung klemmt oder ein Programm nicht mehr
aufhört, belegt der Sender den Kanal für alle. PoPT erkennt das und stoppt den Port. Der Schutz gilt je Port und ist
ab Werk **an, mit 60 s**.

## Einstellen

Einstellungen › Port, Reiter „AX.25“, Feld **„Träger max.“** neben „T1 max“. Das ist `parm_carrier_max_s` in der
Port-Konfiguration.

- Erlaubt sind 0 und 5 bis 600 Sekunden. 0 schaltet den Schutz für diesen Port aus.
- Alte Konfigurationen ohne den Wert bekommen 60.
- Eine Änderung gilt nach dem Neustart des Ports, wie bei den meisten Port-Werten.

Der Knopf **„Zustand …“** daneben zeigt den Schutz aller laufenden Ports: an, Pause, gesperrt, keine PTT-Quelle oder
aus. Zu jedem Port steht die letzte Auslösung dabei. Bei einem gesperrten Port steht dort der Knopf „Freigeben“.

## Woher PoPT weiß, dass der Port sendet

| Port | Quelle |
|---|---|
| KISS mit Dire Wolf von PoPT | die Zeilen `PTT n = 1` / `PTT n = 0`, die Dire Wolf mit `-d o` schreibt (Schalter „Sendebestätigung“ der Instanz). Das gilt auch, wenn die Sendebestätigung des Ports aus ist. |
| KISS mit PTT-Leitung am GPIO | der PTT-Eingang des Ports (Sendebestätigung „PTT-Leitung am GPIO“, siehe `doc/anleitungen/direwolf_dcd_gpio.md`), nur lesend |
| 6PACK | der Sendezähler des 6PACK-Protokolls: Meldet der TNC so lange kein fertiges Paket, gilt die PTT als hängend |

Hat ein Port keine dieser Quellen, kann PoPT nicht messen. Dann steht beim Start eine WARNING im Log, und im Dialog
steht „keine PTT-Quelle, kein Schutz“.

## Was bei einer Auslösung passiert

1. **PoPT hört auf zu liefern.** Der Port schickt 60 s lang nichts an das Gerät, auch keine Baken und keine
   Digi-Frames. Frames, die schon warten, werden verworfen. Die Zahl steht im Log. Die Verbindungen bleiben stehen
   und wiederholen später über T1. Steuert PoPT die PTT selbst über einen GPIO-Ausgang, wird dieser Ausgang
   losgelassen. Das gibt es in diesem Stand nicht, Dire Wolf steuert seinen PTT-GPIO selbst.
2. **Kommt binnen 2 s kein PTT-aus, muss das Gerät loslassen.**
   - **Dire Wolf von PoPT:** PoPT startet nur diese Instanz neu. Sie bekommt erst SIGTERM, nach 1 s SIGKILL, dann
     startet sie wieder. Der KISS-Port verbindet sich danach von selbst neu. Hängen mehrere Ports an derselben
     Instanz, trifft der Neustart alle, und das Log nennt sie. Eine Dire-Wolf-Instanz, die PoPT nicht selbst
     gestartet hat, beendet PoPT nie.
   - **6PACK:** PoPT schweigt 1 s auf der Leitung, ohne LED-Meldung. Dann synchronisiert PoPT den Ring neu. Der
     Port bleibt offen. Auf echter Hardware ist das noch nicht geprüft.
   - **Anderer KISS-TNC:** KISS kennt kein „Sendung abbrechen“. Es steht ERROR im Log: „PoPT cannot end the carrier
     of this port (KISS has no abort)“.
3. **Kommt auch dann binnen 2 s kein PTT-aus, steht ERROR im Log und im Audit:** „Sender prüfen“.

Nach der Pause liefert der Port wieder. Ein Port-Zustand wie Verbindungen, MH und Kanäle bleibt erhalten.

**Nach 3 Auslösungen in 10 min bleibt der Port gesperrt**, bis der Sysop ihn freigibt. Lokal geht das im Dialog
„Zustand …“ mit „Freigeben“. Fern geht es mit dem Befehl `ext.carrier_release` (admin), lesend mit `ext.carrier`.

## Feste Werte

Diese Werte sind vorerst Konstanten in `ax25/ax25_ports/carrier_guard.py`, nicht einstellbar:

| Wert | Bedeutung |
|---|---|
| 2 s | Gegenprobe: So lange darf es nach einer Stufe dauern, bis PTT-aus kommt. |
| 1 s | Dire Wolf: SIGKILL nach so langer Zeit ohne Ende nach SIGTERM. 6PACK: so lange Schweigen. |
| 60 s | Pause: So lange liefert der Port nach einer Auslösung nichts. |
| 3 in 600 s | So viele Auslösungen sperren den Port bis zur Freigabe. |

## Meldungen

- Log: WARNING bei der Auslösung und beim Ende. ERROR, wenn der Träger nicht endet, PoPT ihn nicht beenden kann
  oder der Port gesperrt wird.
- Audit, auch fern sichtbar:
  - im Statistik-Audit unter „Port“: Dauerträger, beendet, nicht beendet, gesperrt, freigegeben;
  - im Sicherheits-Audit: `port carrier_trip`, `carrier_released`, `carrier_failed`, `carrier_cannot`,
    `carrier_locked`, `carrier_release` mit Port, Dauer, Quelle und Stufe.
- Nichts davon geht auf Funk.

## Was der Schutz nicht tut

- Er schaltet keinen Hardware-Ausgang.
- Er misst nur, was eine der Quellen oben meldet. Ein Sender, der ohne PoPT hängt, etwa durch eine eigene Bake in
  der direwolf.conf, wird nur bemerkt, wenn Dire Wolf dabei `PTT`-Zeilen schreibt.
- Eine Zeile aus empfangenem Text löst nichts aus. Nur Zeilen, die genau `PTT n = 0/1` lauten, zählen.
