# Kanal belegt: DCD- oder Squelch-Leitung des Funkgeräts an einem GPIO-Eingang

PoPT kann erkennen, dass eine andere Station gerade den Kanal belegt. Solange das so ist, kann die Gegenstation
nicht antworten. Mit dem Port-Schalter „T1 halten bei fremdem Träger“ (`parm_T1_hold_dcd`, ab Werk aus) läuft
T1 dann nicht ab.

PoPT hat dafür zwei Quellen (`parm_dcd_source`):

| Quelle | Woher | Wann sinnvoll |
|---|---|---|
| `dw_lines` (ab Werk) | die Zeilen `DCD n = 0/1` einer von PoPT gestarteten Dire-Wolf-Instanz | Dire Wolf mit Sendebestätigung „PTT von Dire Wolf“ |
| `gpio` | die DCD- oder Squelch-Leitung des Funkgeräts an einem GPIO-Eingang des Pi | fremder TNC, Hardware-KISS, Dire Wolf ohne `-d o` |
| `off` | – | nie belegt |

Diese Anleitung beschreibt die Quelle `gpio`.

Seit R79 kann PoPT auch die **PTT-Leitung** des Funkgeräts an einem GPIO-Eingang lesen, als Quelle der
Sendebestätigung („PTT-Leitung am GPIO“, siehe Abschnitt „PTT-Leitung als Sendebestätigung“ unten und
`doc/protokolle/TX_BESTAETIGUNG.md` §7b).

## Was PoPT dabei tut und was nicht

- Der Pin ist **nur Eingang**. PoPT schreibt ihn nie und schaltet keinen Pull-up oder Pull-down um.
- Nur PoPT wertet die Leitung aus. Weder Dire Wolf noch das Funkgerät bekommen etwas davon mit.
- PoPT nimmt den Pin nicht, wenn er schon belegt ist:
  - durch einen Bus des 40-poligen Steckers (I²C, SPI, UART, HAT-EEPROM)
  - durch die Automation: einen Pin des GPIO-Werkzeugs von PoPT oder einen Pin, den eine Regel nennt
  - durch die PTT- oder DCD-Leitung einer verwalteten Dire-Wolf-Instanz (`PTT GPIO`, `DCD GPIO` in ihrer
    direwolf.conf), denn die treibt Dire Wolf selbst
  - durch einen anderen Port
  - durch ein anderes Programm (der Kernel meldet dann `EBUSY`)
- Der Port arbeitet dann mit den DCD-Zeilen von Dire Wolf weiter (wie `dw_lines`). Das Log bekommt eine
  Warnung, und die Einrichtungsprüfung im Sicherheitszentrum nennt Port, Pin und Grund. Die Einstellung selbst
  bleibt `gpio`. Nach dem Beheben gilt sie beim nächsten Start von PoPT wieder.
- Umgekehrt nimmt die Automation keinen Pin, den ein Port als DCD-Eingang nutzt. Die Pin-Einrichtung im
  GPIO-Werkzeug weist ihn ab und nennt den Port. Steht er trotzdem in den GPIO-Einstellungen (etwa aus einer
  älteren Konfiguration), behält die Automation ihn. Der Port gibt die Leitung dann frei und fällt wie oben auf die
  Dire-Wolf-Zeilen zurück. Keine Seite übernimmt eine Leitung, die der Kernel schon vergeben hat (`EBUSY`).
- Verglichen wird die Leitung, also Chip und Offset. `26`, `GPIO26`, `BCM 26` und `pin_26` meinen Offset 26 des
  SoC-Chips. `gpiochip0/26`, `gpiochip0 26`, `/dev/gpiochip0:26` oder `pinctrl-bcm2711/26` nennen den Chip mit
  Namen, Pfad oder Label und zählen als dieselbe Leitung, wenn es auf diesem Rechner derselbe Chip ist. Das gilt
  auch für `PTT GPIOD` und `DCD GPIOD` in der direwolf.conf. Der DCD-Eingang selbst geht nur am SoC-Chip.
- Ist die Leitung länger als 120 s aktiv, gilt sie als hängend und zählt nicht mehr.
- Zugriff nur über die Gruppe `gpio` auf `/dev/gpiochip*`, ohne sudo. Linux 5.10 oder neuer.

## Schaltung

**Nie eine 5-V- oder 12-V-Leitung direkt an einen Pin des Pi legen.** Die Pins vertragen nur 3,3 V.

Günstig und sicher ist ein Optokoppler, zum Beispiel ein Typ der Bauart PC817:

```
Funkgerät                         Optokoppler              Raspberry Pi
DCD/Squelch ──[ R1 ]──┬──────────► LED +    Kollektor ──┬──── GPIO (z. B. BCM 26)
                      │                                 │
                     (D1)                              [ R2 ] 10 kΩ nach 3,3 V
                      │                                 │
Masse ────────────────┴──────────► LED −    Emitter ────┴──── GND
```

- R1 ist der Vorwiderstand für die LED, je nach Spannung der Leitung: etwa 1 kΩ bei 5 V, 2,2 kΩ bei 12 V.
- D1 ist eine Schutzdiode antiparallel zur LED (z. B. 1N4148). Sie ist nötig, wenn die Leitung auch negativ
  werden kann.
- R2 ist der Pull-up, extern, damit der Ruhepegel ohne PoPT feststeht.
- Ist die Leitung aktiv, leuchtet die LED, der Transistor schaltet durch, und der GPIO liegt auf 0.
  Die Leitung ist also **aktiv-tief**. Das ist der Werkswert (`parm_dcd_gpio_active_low`).
- Liefert dein Funkgerät die Leitung andersherum (aktiv bei 0 V), stellst du einfach auf aktiv-hoch um.

Welcher Anschluss am Funkgerät DCD oder Squelch führt und mit welcher Spannung, steht in dessen Handbuch
(Daten- oder Zubehörbuchse).

## Einstellungen je Port

| Schlüssel | Werkswert | Bedeutung |
|---|---|---|
| `parm_dcd_source` | `dw_lines` | `dw_lines`, `gpio` oder `off` |
| `parm_dcd_gpio_pin` | `-1` | BCM-Nummer des Eingangs, `-1` = keiner |
| `parm_dcd_gpio_active_low` | an | an: aktiv bei 0 V (Optokoppler mit Pull-up) |
| `parm_dcd_gpio_debounce_ms` | `20` | so lange muss ein neuer Pegel stehen, bevor er zählt (die Squelch flattert); 0 bis 1000 |
| `parm_dcd_gpio_hold_ms` | `100` | so lange gilt der Kanal nach dem Ende noch als belegt; 0 bis 5000 |

Einstellen: Einstellungen › Ports › der KISS-Port › Reiter „AX.25“, Zeile „Quelle „Kanal belegt““ unter
„T1 halten bei fremdem Träger“. Pin, „aktiv-tief“, „Entprellen“ und „Nachhalten“ stehen nur mit „GPIO-Eingang“
da. Beim Speichern prüft PoPT den Pin, wenn Quelle oder Pin geändert wurden: kein Bus-Pin, kein Pin der
GPIO-Automation oder ihrer Regeln, kein PTT/DCD-Pin von Dire Wolf (wie PoPT dessen conf schreibt; eine eigene
conf prüft der Kern beim Start), kein Pin eines anderen Ports. Sonst wird nicht gespeichert, die Fehlerzeile nennt
den Grund. Nicht verwechseln mit „DCD-GPIO“ auf dem Reiter Dire Wolf: das ist Dire Wolfs eigener DCD-Ausgang.

Die Quelle wirkt nur zusammen mit „T1 halten bei fremdem Träger“ (`parm_T1_hold_dcd`). Ab Werk ist beides so
eingestellt, dass sich nichts ändert.

## PTT-Leitung als Sendebestätigung

Die PTT-Leitung des Funkgeräts kommt genauso über einen Optokoppler an einen eigenen GPIO-Eingang. Die Schaltung
oben gilt unverändert, nur mit der PTT-Leitung statt DCD. PoPT sieht dann, wann der Sender wirklich an und aus war,
und startet T1 erst mit dem Ende der Aussendung. Das geht auch mit einem anderen TNC als Dire Wolf.

| Schlüssel | Werkswert | Bedeutung |
|---|---|---|
| `parm_ptt_gpio_pin` | `-1` | BCM-Nummer des Eingangs, `-1` = keiner |
| `parm_ptt_gpio_active_low` | an | an: Sender an bei 0 V (Optokoppler mit Pull-up) |
| `parm_ptt_gpio_debounce_ms` | `5` | so lange muss ein neuer Pegel stehen, bevor er zählt; 0 bis 1000 |

Einstellen: Reiter „AX.25“ des KISS-Ports, Feld „PTT-Eingang (GPIO)“ rechts neben T3/Paclen/Maxframe. Ein Pin schaltet die
Sendebestätigung auf „PTT-Leitung am GPIO“, `-1` schaltet sie wieder aus. Es gelten dieselben Pin-Prüfungen wie
für DCD, auch gegen den DCD-Eingang desselben Ports.

- Schaltet die verwaltete Dire-Wolf-Instanz des Ports die PTT selbst über GPIO, ist die Zeile ausgegraut. Dann ist
  „PTT-Ende von Dire Wolf“ die richtige Quelle.
- Flattert die Leitung oder hängt sie offen (mehr als 50 Wechsel je Sekunde, 5 s lang), gibt PoPT den Eingang auf.
  Das gilt auch für einen DCD-Eingang. Das Log bekommt eine Warnung, die Einrichtungsprüfung nennt Port und Pin.
- Wird der Eingang abgelehnt oder aufgegeben, läuft der Port ohne Sendebestätigung wie vorher.

## Prüfen ohne Funkgerät

- Den Pin vorher prüfen: Er darf nicht belegt sein und sollte schon Eingang sein. Das zeigt `gpioinfo`, falls
  installiert, oder die Pin-Prüfung von PoPT.
- Mit einem Taster zwischen GPIO und GND (Pull-up R2 wie oben) lässt sich „belegt“ von Hand auslösen.
- PoPT schreibt beim Start eine INFO-Zeile `edge input: pin N as input (gpio, …)`. Steht dort `gpio_poll`, kann
  der Kernel für diesen Pin keine Flanken melden. PoPT liest ihn dann alle 10 ms.
