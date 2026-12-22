# TX-Bestätigung – wann ein Frame wirklich gesendet ist

| | |
|---|---|
| Status | **Entwurf (R41)**, Abnahme durch DEV-Plan-Protokoll offen. Stufe 1 (Quelle `ptt`): Zuordner gebaut, Einbau in Port und Zustandsmaschine offen (DEV-TNC, DEV-AX25). Stufe 2 (Quelle `queue_calc`): nur beschrieben |
| Version | 2026-12-22, Code `feature/direwolf` (Basis R40 `2ec75c45`) |
| Owner | DEV-Direwolf (Quelle, Zuordnung), DEV-AX25 (Zustandsmaschine), DEV-TNC (Port-Treiber) |
| Code | `core/ext_process/tx_confirm.py` (`TxConfirm`, `key_from_bytes()`, `parse_line()`, `attach()`), `core/ext_process/direwolf.py` (Startargument `-d o`) |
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
   - Zeilen `[k H]` sind Dire Wolfs eigene Digipeats.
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

## 5. Fallback – nie hängen
- Die Bestätigung **verschiebt** T1 nur:
  1. T1 ab dem Einreihen bleibt wie heute als Sicherheitsnetz.
  2. Kommt `t_end`, setzt die Verbindung T1 ab `t_end` neu (Schätzer „Antwortzeit ab Sendeende“, DEV-AX25).
- Zeitlimit je Frame: 5 s + 2 × seine Luftzeit, gezählt ab dem Ende des Zeitlimits des Frames davor. Danach gilt
  `none`.
- Nach 3 Frames ohne Bestätigung in Folge schaltet sich der Zuordner bis zum Neustart des Ports ab (INFO-Zeile).
  `expect()` antwortet dann `False`.
- Höchstens 256 wartende Frames je Port.

## 6. Einstellungen
- `parm_tx_confirm` je Port: `'off'` | `'ptt'` | `'queue_calc'` (Stufe 2). Den Werkswert legt DEV-Plan-Protokoll fest.
  Vorschlag: `'ptt'` bei `parm_ext_instance`, sonst `'off'`; `queue_calc` ab Werk `'off'`, bis der Simulator
  den Nutzen zeigt. Es wird dadurch nichts zusätzlich gesendet.
- PoPT startet seine Dire-Wolf-Instanzen immer mit `-d o`. Das Log zeigt dann zusätzlich die PTT-Zeilen.

## 7. Stufe 2 `queue_calc` (nur beschrieben)
- Der AGWPE-Port fragt nach dem Senden `y` ab, bis die Zahl 0 ist. Grenzen: Intervall 0,1–2 s (Werk 0,2 s);
  nie mehr als eine offene Abfrage; ruhig, solange nichts wartet.
- Fällt die Zahl auf 0, gilt das als Beginn der Aussendung. Ende je Frame = Beginn + TXD + Luftzeit der Frames
  des Bursts bis einschließlich diesem.
- Ein Rückgang um n ohne 0 ordnet nichts zu, denn er zeigt nur, dass Frames aus der Warteschlange genommen wurden.
- Getestet nur gegen Dire Wolf. AGWPE, UZ7HO SoundModem und QtSoundModem folgen nur der AGW-Beschreibung von
  `y` und sind nicht erprobt.

## 8. Plattform
- Gemessen unter Linux x86_64 (Dire Wolf 1.6 und 1.7) und Raspberry Pi aarch64 (1.6).
- Windows und macOS: nicht erprobt. Ob Dire Wolf dort seine Zeilen ohne Pufferverzug ausgibt, ist offen.
