# TX-Bestätigung – wann ein Frame wirklich gesendet ist

| | |
|---|---|
| Status | **Stufe 1 abgenommen mit Auflagen (R41, DEV-Plan-Protokoll)**; Auflagen SOLL 1–3 eingearbeitet. Stufe 1 (Quelle `ptt`): Zuordner gebaut, Einbau in Port und Zustandsmaschine offen (DEV-TNC, DEV-AX25). Stufe 2 (Quelle `queue_calc`): nur beschrieben |
| Version | 2026-12-22, Code `feature/direwolf` (Basis R40 `2ec75c45`) |
| Owner | DEV-Direwolf (Quelle, Zuordnung), DEV-AX25 (Zustandsmaschine), DEV-TNC (Port-Treiber) |
| Code | Port: `ax25/ax25_ports/tx_confirm_port.py` (DEV-TNC); `core/ext_process/tx_confirm.py` (`TxConfirm`, `key_from_bytes()`, `parse_line()`, `attach()`, `has_tx_lines()`), `core/ext_process/direwolf.py` (Instanz-Schalter `tx_confirm` → Startargument `-d o`) |
| Tests | `tests/test_tx_confirm.py` (Zuordnung, Zeitlimit, Abschalten; Zeilen wie Dire Wolf 1.6/1.7 sie schreibt), `tests/test_tx_confirm_direwolf.py` (echter Dire Wolf auf simuliertem Funkkanal, ws/ws2/pi1) |
| Messung | `DEV-Direwolf/berichte/R41_TX_BESTAETIGUNG_SKIZZE.md` |

## 1. Zweck
Heute startet PoPT T1 und die RTT-Messung, wenn ein Frame in den Sendepuffer der Verbindung kommt. In dieser Zeit
stecken auch Anteile, die PoPT nur schätzen kann:
- die Warteschlange im TNC,
- der Kanalzugriff (DCD, Persistenz, Slotzeit),
- TXD,
- die eigene Sendedauer.

Weiß der Port, wann die Aussendung wirklich zu Ende war, laufen T1 und die Antwortzeit der Gegenstation ab dort.
Dann muss PoPT nicht mehr raten.

## 2. Quellen
| Quelle | Was sie meldet | Genauigkeit | Wo |
|---|---|---|---|
| `ptt` | Dire Wolf mit `-d o`: `PTT <k> = 0` ist das Ende der Aussendung, `[<k>L] …` ordnet die Frames der Aussendung zu | gemessen ≤ 25 ms vor dem Empfang bei der Gegenstation (1.6 und 1.7, x86_64 und aarch64) | nur ein Dire Wolf, den PoPT selbst startet (`parm_ext_instance`), denn PoPT liest dessen Ausgabe |
| `queue_calc` (Stufe 2) | AGW `y` bzw. KISS `TXBUF:` fällt auf 0: Der Kanalzugriff ist durch, die Aussendung beginnt. Ende = dieser Zeitpunkt + TXD + gerechnete Luftzeit | begrenzt durch das Abfrageintervall und die Rechnung | jeder AGWPE-Server, der `y` beantwortet; Dire-Wolf-KISS (`TXBUF:`) |
| `none` | keine Bestätigung | – | alle anderen, oder wenn eine Meldung fehlt |

Gemessen ist: AGW `y` und `TXBUF:` fallen bei Dire Wolf zu **Beginn** der Aussendung auf 0, nicht an ihrem Ende.
Eine KISS-Erweiterung, die das Ende meldet, ist in Dire Wolfs Unterlagen nicht belegt.

Das Zeilenformat von `-d o` ist beobachtet, nicht dokumentiert. Die Tests halten es je Version fest. Weicht es ab,
greift der Fallback (Abschnitt 5).

## 3. Zuordnung (Quelle `ptt`)
1. Der Port meldet jeden Frame, den er an Dire Wolf schreibt: `expect(frame_id, ax25_bytes, airtime_s, modulo)`.
   - frame_id ist neu je Schreibvorgang; eine Wiederholung ist ein neuer Frame.
   - Der Schlüssel enthält, was Dire Wolf von einem gesendeten Frame zeigt: Quelle, Ziel, Digi-Pfad, Typ
     (SABM, I, RR, …), cmd/res, N(S), N(R), P/F.
2. Eine Zeile `[k L] …` auf dem Kanal des Ports nimmt den ältesten wartenden Frame mit passendem Schlüssel.
   - Wartende Frames davor sind nicht in Reihenfolge gesendet worden und bekommen `none`.
   - Zeilen ohne passenden Frame gehören anderen KISS-Clients oder Baken und werden nicht gezählt.
   - Zeilen `[k H]` sind Dire Wolfs eigene Digipeats. Dire Wolf sendet sie vorrangig; die Frames von PoPT
     (`L`) bleiben untereinander in ihrer Reihenfolge. Auf dieser Annahme beruht die Regel für wartende Frames
     davor.
   - Modulo 128: Dire Wolf 1.6 zeigt die Folgenummern richtig an (gemessen, auch ohne vorheriges SABME). Es
     erkennt das Modulo aber am Inhalt des Frames. Darum nimmt der Zuordner bei Modulo 128 eine Zeile an, wenn
     sie zur Modulo-128- oder zur Modulo-8-Lesart derselben Bytes passt. Ein Frame mit anderen Nummern passt nie.
3. `PTT k = 0`: Alle Frames, die seit `PTT k = 1` gesendet wurden, bekommen `t_end` = Zeit dieser Zeile
   (`time.monotonic()` beim Lesen) und die Quelle `ptt`.
4. Halbduplex: Das Ende der Aussendung ist für jeden ihrer Frames richtig, weil die Gegenstation erst danach
   antworten kann. Vollduplex (`parm_kiss_F_Duplex=1`): In Stufe 1 gibt es keine Bestätigung, der Port meldet
   dann keine Frames.
5. Es wird nie geraten: Mehrdeutiges oder Verlorenes bekommt `none`.

## 4. Schnittstelle
- Port-Schleife: `tracker.pop_confirms()` liefert `Confirm(frame_id, t_end, source)`. Dazu gehören auch die
  Frames, deren Zeitlimit abgelaufen ist, mit der Quelle `none`.
- Der Port reicht sie an die Verbindung weiter: `conn.on_frame_transmitted(frame_id, t_end, source)` (DEV-AX25).
  Die Zuordnung frame_id → Verbindung führt der Port.
- Zeitbasis: `t_end` ist `time.monotonic()`. Für Zeitgeber, die mit `time.time()` rechnen, rechnet der Port
  einmal um.
- Die Zeilen kommen über den Log-Hörer des Prozessmanagers (`attach(manager, instanz, tracker)`, Lesethread).
  Die Zustandsmaschine wird nur aus der Port-Schleife angefasst.

## 4a. Port (DEV-TNC)
- Datei `ax25/ax25_ports/tx_confirm_port.py` (`TxConfirmPortMixin`), eingebunden in KissTCP und KISSSerial.
- Ein Zuordner entsteht nur, wenn alles zutrifft:
  - `parm_tx_confirm` ist `'ptt'` (Werk `'off'`).
  - Der Port hat eine verwaltete Instanz (`parm_ext_instance`), und diese schreibt die PTT-Zeilen
    (`has_tx_lines`).
  - Halbduplex (`parm_kiss_F_Duplex` aus).
  - Der Port ist kein Mehrkanal-Slave.
  Sonst gibt es keinen Zuordner, und es bleibt beim heutigen Verhalten.
- Bestätigt werden nur Frames auf dem eigenen KISS-Kanal des Ports. Frames, die ein Slave über den Master
  schreibt, bekommen keine ID.
- Eine ID je Schreibvorgang. Eine Wiederholung desselben Frame-Objekts bekommt eine neue ID.
  - Der Port setzt `frame.tx_frame_id` vor dem Schreiben.
  - Ist die ID gesetzt, kommt dafür genau ein Aufruf `on_frame_transmitted`, mit `ptt` oder `none`.
  - Bleibt sie `None` (anderer Kanal, Zuordner lehnt ab, Zuordnung voll), kommt keiner, und es gilt Regel 1.
- Die Zuordnung frame_id → Verbindung kommt aus `frame.tx_conn`. ax25Port setzt es in `_tx_connection_buf` und
  `_tx_bypass_rx_wait`. Höchstens 512 Einträge; Frames ohne Verbindung (UI, Digi, RX-Echo) zählt der Zuordner mit
  (Reihenfolge), gemeldet werden sie niemandem. Das Modulo kommt aus `conn.modulo`.
- Weitergabe einmal je `_rx`-Runde der Port-Schleife, also höchstens `RX_POLL_S` später. `t_end` bleibt absolut.
  Die Zeitbasis wird einmal je Weitergabe umgerechnet: `t_end + (time.time() − time.monotonic())`.
- Neustart des Geräts und Schließen des Ports: Jeder noch wartende Frame einer Verbindung bekommt `none`.
  Beim Schließen meldet sich der Port vom Log-Hörer ab.
- Hat die Verbindung `on_frame_transmitted` nicht, wird nichts aufgerufen, ohne Fehler. Ein Fehler im Aufruf
  wird geloggt und hält den Port nicht an.
- Noch beim TNC (§5 Regel 6): `port.is_frame_pending(frame_id) -> Optional[bool]`.
  - Die Verbindung fragt das nur, wenn T1 abläuft, und nur für ihren T1-Anker mit dessen aktueller
    `tx_frame_id` (Pull).
  - Die Antwort kommt aus `TxConfirm.is_waiting(frame_id)`:
    - True: geschrieben, noch ohne `[kL]`-Zeile, liegt also noch beim TNC.
    - False: auf Sendung, das Ende ist noch nicht bestätigt.
    - None: unbekannt. Das gilt für bestätigt, `none`, nie gemeldet, alte id einer Wiederholung, Zuordner aus,
      kein Zuordner, keine id und Fehler.
  - Nur True hält T1 an; False und None heißen heutiges Verhalten.
  - Die Methode liest nur gespeicherten Zustand, im Port-Thread, und sendet nichts.
  - Ports ohne den Mixin (AXIP, AX.25-Kernel, AGW, …) haben sie nicht; die Verbindung holt sie mit `getattr`,
    und eine fehlende Methode gilt wie None.

## 5. Regeln für die Zustandsmaschine (DEV-AX25)
1. **Ohne Bestätigung** (`none`, Zuordner aus, Schalter aus): alles wie heute, T1 ab dem Einreihen.
2. **Mit Bestätigung:** T1 = `t_end` + Schätzer „Antwortzeit ab Sendeende“. Startwert ist der heutige Schätzer.
   T1 kann dadurch auch früher ablaufen als heute.
3. T1 wird nur neu gesetzt, wenn der bestätigte Frame derjenige ist, der T1 zuletzt gestartet oder neu
   gestartet hat (I-Frame oder Kommando mit P), und T1 noch läuft. Eine bestätigte RR-Antwort oder ein Frame
   mit älterem T1-Start setzt T1 nicht neu, sonst verlängert jede Quittung die Wartezeit auf ein offenes I-Frame.
4. Karn: Eine RTT-Probe ab `t_end` gibt es nur von einem Frame, der nicht wiederholt wurde.
5. T1 nach einer Bestätigung liegt nie unter der Untergrenze des Ports (`_t1_block_s` und die geplante
   T1-Untergrenze aus R41).
6. **T1 anhalten, solange der Anker noch beim TNC liegt** (Entscheidung DEV-Plan-Protokoll 22.12., für R42):
   - Nur für den T1-Anker: das I-Frame oder Kommando mit P, das T1 zuletzt gestartet hat. Ohne Anker oder ohne
     `tx_frame_id` gilt das heutige Verhalten.
   - Gefragt wird erst beim Ablauf von T1 (Pull), nicht laufend: `port.is_frame_pending(frame_id)`.
     - True: Der Frame liegt nachweislich noch beim TNC (Zuordner an, Frame wartet, keine `[kL]`-Zeile).
       T1 wird um eine kurze Frist neu gesetzt (etwa 1 s). Das ist kein RC + 1, keine Abfrage und kein
       Zustandswechsel.
     - False oder None, oder der Port hat die Methode nicht: heutiges Verhalten.
   - Das Anhalten endet bei:
     - `ptt`: T1 nach Regel 2, ab Sendeende.
     - `none`, Zuordner aus oder Neustart des Ports: heutiges Verhalten mit der Restzeit von T1.
     - Trennen oder Zurücksetzen der Verbindung: Danach wird nicht mehr gefragt.
   - Obergrenze: Das Zeitlimit des Zuordners (§5a, samt höchstens 120 s Fremdträger) liefert sicher `none`.
     Als Sicherung hält die Verbindung T1 zusätzlich höchstens `TX_HOLD_MAX_S` = 150 s je T1-Start an.
   - n2, RTT und Karn bleiben beim Anhalten unverändert.
   - Kein eigener Schalter: Es gilt nur bei `parm_tx_confirm = 'ptt'`, ab Werk also aus.

## 5a. Fallback – nie hängen
- Zeitlimit je Frame: 5 s + 2 × seine Luftzeit, gezählt ab dem Ende des Zeitlimits des Frames davor. Danach gilt
  `none`.
- Fremdträger: Solange Dire Wolf `DCD k = 1` meldet (eine andere Station sendet), steht das Zeitlimit der noch
  wartenden Frames still, denn vorher kann keiner hinaus. Das gilt je Frame höchstens 120 s lang, damit ein
  hängendes DCD nichts festhält. Grundlage ist die Messung von DEV-AX25 (14 s Fremdverkehr): Vorher bekamen
  die Frames nach 5 s + 2 × Luftzeit `none`, obwohl sie danach gesendet wurden.
- Belegter Kanal: Kam in dieser Zeit keine Aussendung auf dem Kanal, wartet der Frame nur auf den Kanal. Er bekommt
  `none`, zählt aber nicht als Fehlschlag (`stats['busy']`). Wird er später doch gesendet, zählt er als „spät“
  (`stats['late']`), nicht als fremd, und setzt den Fehlerzähler zurück.
- Ein Fehlschlag ist ein Frame, an dem eine Aussendung vorbeiging (begonnen nach seinem Schreiben, ohne ihn), ein
  in der Reihenfolge übersprungener Frame oder ein Burst ohne `PTT k = 0`.
- Nach 3 Fehlschlägen in Folge schaltet sich der Zuordner bis zum Neustart des Ports ab (INFO-Zeile).
  `expect()` antwortet dann `False`.
- Höchstens 256 wartende Frames je Port.

## 6. Einstellungen
- `parm_tx_confirm` je Port: `'off'` | `'ptt'` | `'queue_calc'` (Stufe 2).
  - Bis R41 war der Werkswert `'off'`.
  - Ab R42 bekommt ein NEU angelegter Port `'ptt'` (Entscheidung Koordination 22.12., Empfehlung
    DEV-Plan-Protokoll). Die Bedingungen dafür sind erfüllt: DEV-AX25 hat `on_frame_transmitted` eingebaut, und
    der Vergleichslauf funk_cb_2212 zeigt mit Bestätigung nicht mehr Doppelsendungen und T1-Abläufe als ohne.
  - Umsetzung DEV-AX25 (294445e7): Neue KISS-Ports (KISSTCP, KISSSER) bekommen `'ptt'` über
    `PORT_TYPE_DEFAULTS`. `getNew_port_cfg` hat `'off'`. Damit bekommt eine alte Konfiguration ohne den Schlüssel
    `'off'`, und ein gespeicherter Wert bleibt, auch ein gespeichertes `'off'`.
  - Ohne verwaltete Instanz, die PTT-Zeilen schreibt, startet der Port keinen Zuordner. `'ptt'` an einem
    seriellen TNC ändert also nichts.
  - Schema: `port_cfgs.*.parm_tx_confirm`, Auswahl `off` / `ptt` (`queue_calc` wird nicht angeboten).
  - Das ändert das Funkverhalten und steht im Changelog unter „ACHTUNG“. `queue_calc` bleibt ab Werk `'off'`.
    Es wird nie etwas zusätzlich gesendet.
- Instanz-Schalter `tx_confirm`: Nur damit startet PoPT Dire Wolf mit `-d o`. Das Log zeigt dann zusätzlich die
  PTT- und `[kL]`-Zeilen. Der Port prüft mit `has_tx_lines(argv)`, ob die Instanz die Zeilen schreibt. Ein `-d o`
  in den Zusatz-Argumenten zählt auch.
  - Ab R42 ist er für eine NEU angelegte Instanz an (`new_instance_cfg`, `DW_TX_CONFIRM_NEW`).
  - Eine gespeicherte Instanz behält ihren Wert. Fehlt der Schlüssel (Instanz von vor R41), gilt aus
    (`EXT_PROCESS_KEYS`).
  - Speichern über die Port-Einstellungen ändert ihn nicht. Das Formular trägt den gespeicherten Wert mit, und
    fehlt er dort, nimmt `save_instance` den gespeicherten.
  - `-d o` schreibt nur Log-Zeilen; Dire Wolf sendet dadurch nichts anderes.
- GUI (R42, DEV-GUI-2): Einstellungen › Port, Reiter des Dire-Wolf-Programms, eine Zeile „TX-Bestätigung“:
  - Auswahl `parm_tx_confirm`: Aus / PTT-Ende von Dire Wolf. Ein gespeichertes `queue_calc` bleibt wählbar. Ein
    fehlender Schlüssel wird als `'off'` gezeigt und beim Speichern nur geschrieben, wenn der Wert davon abweicht.
  - Häkchen „Dire Wolf meldet PTT (-d o)“ = Instanz-Schalter `tx_confirm`.
  - Hinweis (`direwolf_model.txc_hints`), wenn `'ptt'` gewählt ist, die Instanz aber keine PTT-Zeilen schreibt
    (`has_tx_lines` über die argv der Instanz, auch `-d o` in den Zusatz-Argumenten) oder der Port KISS-Vollduplex
    fährt.
- Vollduplex: In Stufe 1 gibt es keine Bestätigung. Eine Rechnung „PTT an + TXD + Luftzeit“ wäre später eine
  eigene Quelle `calc`, nie `ptt`.

## 7. Stufe 2 `queue_calc` (nur beschrieben)
- Der AGWPE-Port fragt nach dem Senden `y` ab, bis die Zahl 0 ist. Grenzen: Intervall 0,1–2 s (Werk 0,2 s);
  nie mehr als eine offene Abfrage; ruhig, solange nichts wartet.
- Fällt die Zahl auf 0, gilt das als Beginn der Aussendung. Ende je Frame = Beginn + TXD + Luftzeit der Frames
  des Bursts bis einschließlich diesem.
- Ein Rückgang um n ohne 0 ordnet nichts zu, denn er zeigt nur, dass Frames aus der Warteschlange genommen wurden.
- Getestet nur gegen Dire Wolf. AGWPE, UZ7HO SoundModem und QtSoundModem folgen nur der AGW-Beschreibung von
  `y` und sind nicht erprobt.

## 7a. „Frame liegt noch beim TNC“ – Herleitung
- Gemessen von DEV-AX25 (DireWolfNet, 1200 Bd): Auf freiem Kanal ändert `ptt` nichts. Auf belegtem Kanal
  (14 s Fremdverkehr) lief T1 ab dem Einreihen ab, bevor eine Bestätigung kommen konnte, und eine Abfrage ging
  hinaus.
- Gemessen von DEV-Direwolf (ws, Dire Wolf 1.6):
  - `DCD 0 = 1` steht über die ganze fremde Aussendung.
  - Die eigenen Frames haben bis zum Start der eigenen Aussendung keine `[0L]`-Zeile. TXBUF und AGW `y` bleiben
    bis dahin > 0.
  - Die Frames lagen 8,5 s beim TNC.
- Daraus folgen Regel 6 (§5) und die Port-Methode `is_frame_pending` (§4a). Der Zuordner liefert dafür
  `is_waiting(frame_id)` und `waiting_ids()`.
- Die Quelle `queue` (TXBUF/`y` ohne `-d o`) skizziert DEV-TNC in
  DEV-Direwolf/berichte/R42_TX_BESTAETIGUNG_NOCH_BEIM_TNC_SKIZZE.md §4. Sie ist eine eigene Einstellung, ab Werk
  aus, und noch nicht entschieden.

## 8. Plattform
- Gemessen unter Linux x86_64 (Dire Wolf 1.6 und 1.7) und Raspberry Pi aarch64 (1.6).
- Windows und macOS: nicht erprobt. Ob Dire Wolf dort seine Zeilen ohne Pufferverzug ausgibt, ist offen.
