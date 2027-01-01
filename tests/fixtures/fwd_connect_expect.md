# fwd_connect_expect.json: Erwartungen für Weiter-Connect und Reconnect

Auftrag 209 A2-E (DEV-Testwache, 2026-12-31, Basis `integration/2026-12-30-r83`). Die Datei ist die unabhängige
Erwartungstabelle für den Matrix-Test, den DEV-Core baut. Sie stammt aus Handbüchern, Spezifikationen und
Bestandstests, **nicht** aus `ax25/ax25_l3/fwd_connect.py`. Den Code hat die Testwache erst am Ende gelesen, um
die vorläufigen Abweichungen (`abweichungen_vorlaeufig`, A2E-n) zu notieren. Ob es echte Fehler sind, zeigt erst
der Test.

Nutzerauftrag, wörtlich: "Die Weiterconnects und Reconnects müssen auch korrekt erkannt und gehandelt werden, auch
die von den Stationen, die nicht das Standard '*** connected to' kennen."

## Aufbau der JSON

| Schlüssel | Inhalt |
|---|---|
| `quellen` | Kürzel → Quelle. `Q-*` erste Hand (Handbuch/Spec), `BT-*` Bestandstest (zweite Hand), `VORSCHLAG` ohne Quelle |
| `kontexte`, `kontexte_zusatz` | Zustand des Links vor der Zeile (`nach_C`, `nach_hop`, `nach_hop2`, `laufend`, `kurzbefehl`, `eingehend`, `skript_schritt`, `lesefenster`, `bestaetigung`) |
| `klassen` | `progress`, `answer`, `fail`, `back`, `end`, `none` mit erwarteter Wirkung |
| `typen.<Typ>[]` | je Eintrag `id`, `text`, `quelle`, `erwartet`, `kontext`, optional `getippt`, `ziel`, `alias`, `port`, `wirkung`, `hinweis`, `vorschlag`, `ersetzt`, ab 31.12. auch `schritt` (Skriptschritt), `frames` (Frames in Reihenfolge), `folgezeile` (Prompt/C-Text danach), `route` (bestaetigt / nicht eindeutig), `code_vorläufig_abweichend` (Code-Fundstelle) |
| `typen.FWD_Skript`, `Reconnect_Strom`, `Routen_Bestaetigung`, `Prompt_Lernen` | Fälle zur Nutzerentscheidung 31.12. (SK, RS, RT, PR); keine Knotentypen, sondern Kontexte |
| `varianten[]` | Formvarianten, die nicht vom Typ abhängen (V-nn) |
| `fehltreffer[]` | Zeilen, die nie als Statuswechsel zählen dürfen, mit Begründung (F-nn) |
| `mehrstufig[]` | Stapel 2–3 tief: welcher Hop bei back/end abgenommen wird (M-nn), optional `folgezeile` |
| `end_regel` | Regel für die Klasse `end` (Nutzerentscheidung 31.12., `entscheidung`) |
| `abweichungen_vorlaeufig[]` | A2E-n: Erwartung ↔ Code, mit Datei:Zeile |

`text` ist die Zeile ohne Zeilenende. Der Test hängt `\r` an, außer die Variante (V-04, V-05, V-09) sagt etwas
anderes. Ein Eintrag mit `vorschlag` ist eine Erwartung der Testwache ohne Quelle oder gegen die Spec. Sie gilt erst,
wenn Koordination oder Nutzer sie bestätigen. Der Test sollte sie bis dahin als `expectedFailure` bzw. `skipUnless`
führen (Regel "Tests zu zurückgehaltenen Fixes"). Ein bestätigter Vorschlag trägt statt `vorschlag` den Schlüssel
`entschieden` (Koordination 31.12., CORE-FWDCONN-R83: TNN-22, M-12, V-18) und gilt wie jede andere Erwartung.
PR-02 folgt seit demselben Tag dem gebauten Stand: Ein variabler Prompt wird als Muster gelernt.

Standardkontext: PoPT (MD1ABC) baut den Link zu MD2NOA. Der Knoten meldet sich als `NOA:MD2NOA`, der gespeicherte
Alias des Start-Hops ist leer (wie in `test_ax25_weiter_connect_spec8`). Ziel ist MD4USR. Bei `nach_hop2` sitzt
dazwischen ein zweiter Knoten MD2NOB mit Alias XRA.

## Klassen

- **progress**: Fortschritt (Link/Interlink/Downlink setup, Trying, Connecting, wait, LOOP-Warnung). Er beendet
  weder die Erwartung noch das 30-s-Fenster des Kurzbefehls.
- **answer**: connected. Das Ziel wird nur übernommen, wenn es passt (WEITER_CONNECT 3.2). Der alte Ruf kommt auf
  den Stapel, der neue gilt als unbestätigt.
- **fail**: Der Connect kam nicht zustande. Die Erwartung endet ohne Wechsel.
- **back**: Rückkehr zu einem früheren Hop des Stapels. Ruf und Alias kommen **aus dem Stapel**, die Hops darüber
  fallen weg.
- **end**: Die Zielstation ist weg, der Knoten darunter steht noch. Die Spec kennt diese Klasse nicht, siehe unten.

Für answer und back gilt seit der Nutzerentscheidung 31.12. zusätzlich: Die Route (NETZ_LAGEBILD 3.3) zählt erst,
wenn der Prompt oder der C-Text des erwarteten Knotens sie bestätigt. Sonst ist sie "nicht eindeutig" (`uncertain`,
keine Kante). Der Kanal wechselt den Ruf wie bisher sofort.

## Nutzerentscheidung 31.12. (TESTWACHE-211/Koordination)

1. Ein blankes "Connected to <Call>" (ohne `***`, ohne Knotenpräfix) ist answer, aber nur, solange ein eigener
   C-Befehl auf Antwort wartet. Eine Skript-Erwartung (`expect_onward_connect`) gilt als eigener C. Die Regel darf
   die Schritte eines FWD-Connect-Skripts weder überholen noch verdoppeln noch vorzeitig beenden (SK-01 bis SK-07,
   BL-01 bis BL-07).
2. "Reconnected to" bzw. "*** connected to" zählt am Zeilenanfang im zusammengesetzten Strom, auch mitten im Frame
   und über Frames (RS, V-15 bis V-19). Es zählt nicht, wenn es mit `>` zitiert ist, und nicht im Lesefenster (nach
   eigenem R, L o. ä. bis zum Prompt). Die Route zählt erst nach Bestätigung (RT). Prompts werden je Verbindung
   gelernt, variable Prompts und ASCII-Art nicht (PR).
3. end nimmt den Hop zurück, wenn die Zeile das aktuelle Ziel nennt. Zweiter Check: Rufzeichen im folgenden Prompt
   bzw. C-Text gegen den erwarteten Knoten, sonst "nicht eindeutig" (M-13 bis M-18).

Fälle, bei denen der heutige Code vermutlich abweicht, tragen `code_vorläufig_abweichend` (A2E-1, -5, -6, -11 bis -13).
- **none**: kein Statuswechsel.

## Quellenlage

- TNN 1.79 hat ein Handbuch: CONNECT, QUIT, CQ, Monitor. Es liegt in der Projektablage
  `AGENTS/spezifikationen/tnn179_handbuch/` (außerhalb des Repos, aber in WEITER_CONNECT.md zitiert). Daraus kommen
  die Texte der Klassen progress und fail und die Antwort mit `>`.
- Für TheNet/NET/ROM, BPQ, Xnet und FlexNet steht in WEITER_CONNECT.md nur "Mitschnitte", die Texte selbst liegen
  nicht im Repo. Gegengelesen wurde mit den Bestandstests (N132/R68: Nutzer, anonymisiert).
- XRouter ist nur durch die Bestandstests belegt (`test_ax25_fwd_connect_xrouter_r66`, Nutzer 26.12.).
- Den PoPT-Knoten belegen WEITER_CONNECT 2.2 (Runde 50), das PoPT-Handbuch, `data/help/*/alias.txt` und die
  Ausgabetexte im Code außerhalb der Erkennung (`core/connection_manager.py`, `l4_session.py`, `cli_cmd_routing.py`).
- **Für Linux-Kernel-NET/ROM gibt es im Repo keine Quelle**: alle LNX-Einträge sind Vorschläge.
- Die Replay-Fixtures (`tests/replay_*.gz`, `tests/fixtures/netgraph`) enthalten keine Connect-Texte, auch nicht
  dekodiert.

## Klasse end (`end_regel`, Nutzerentscheidung 31.12.)

Stand der Spec: Endantworten (2.2) gelten nur, solange eine Erwartung offen ist. Auf einem laufenden Hop ist
"Disconnected fm X" oder "Link to X lost" normaler Text. Der Bestandstest XRouter lässt den Hop stehen.

Entscheidung:
1. Die end-Zeile nennt X, und X ist der **aktuelle** Ruf: Der Hop X wird sofort abgenommen, der Kanal geht auf den
   Hop direkt darunter (den meldenden Knoten). Der Ruf gilt als unbestätigt.
2. Zweiter Check: Das Rufzeichen im folgenden Prompt bzw. C-Text muss der erwartete Knoten sein. Passt es nicht oder
   fehlt es, gilt "nicht eindeutig" (keine Route).
3. X liegt nur tiefer auf dem Stapel, fehlt ("*** DISCONNECTED") oder ist fremd: none.
4. Während einer offenen Erwartung bleibt die Zeile fail (XR-10).
5. Eine back-Zeile zum selben Hop danach baut nichts doppelt ab.

Der frühere Vorschlag (30 s warten, auch tiefere Hops abbauen) entfällt.

## Mehrstufig (Kurzform)

| Fall | Stapel vorher / aktuell | Zeile | danach |
|---|---|---|---|
| M-02 | [MD2NOA, MD3NOB] / MD4USR | `MD3NOB:NOB} Reconnected to MD3NOB` | MD3NOB, abgenommen MD4USR |
| M-03 | [MD2NOA, MD3NOB] / MD4USR | `*** reconnected to NOA:MD2NOA` | MD2NOA, abgenommen MD4USR und MD3NOB |
| M-04 | 3 tief, [.., MD5NOC] / MD4USR | `*** reconnected to MD5NOC` | MD5NOC, abgenommen nur MD4USR |
| M-07 | [MD2NOA, MD3NOB] / MD4USR | `MD3NOB:NOB} Link to MD4USR lost` | sofort MD3NOB, Check im Folgetext |
| M-08 | [MD2NOA, MD3NOB] / MD4USR | `NOA:MD2NOA} Link to MD3NOB lost` | none (nicht das aktuelle Ziel) |
| M-12 | [MD2NOA] / MD4USR, C MD5USR offen | `*** reconnected to MD2NOA` | MD2NOA, Vorschlag: die Erwartung endet |
| M-13 | [MD2NOA] / MD4USR | `NOA:MD2NOA} Link to MD4USR lost`, Prompt `NOA:MD2NOA} ` | MD2NOA, Route bestätigt |
| M-14/15 | wie M-13 | end, dann fremder bzw. kein Prompt | Hop ab, nicht eindeutig |
| M-16 | [MD2NOA] / MD4USR | end, dann `Reconnected to NOA:MD2NOA` | MD2NOA, kein doppelter Abbau |

## Offene Entscheidungen (Vorschläge)

Entschieden am 31.12. (siehe oben): die früheren Punkte 1 (UNK-01/LNX-02), 2 (F-08/F-09) und 3 (Klasse end).
Weiter offen, wie vorgeschlagen:

4. **TNN-22, XR-10**: "Node / User unknown! ..." und "Link to X lost" während einer offenen Erwartung als fail.
5. **M-12**: back beendet eine offene Erwartung.
6. **F-13**: Folgt nach dem Rufzeichen weiterer Text, ist die Zeile keine Statuszeile.
7. **F-07**: Den PoPT-Monitorkopf `X to Y cmd ...` als Monitorzeile erkennen.

Neue Lesarten der Testwache (mit `vorschlag`): PR-01 (Prompt gilt nach zweimal gleicher Schlusszeile als gelernt),
V-18 (Status hinter einer Fortschrittszeile ohne CR), M-18 (Lesefenster auch für end).

## Pseudonyme

Alle Rufzeichen sind MD<n>xxx. Echte Rufzeichen aus dem TNN-Handbuch und Rufzeichen mit "SAW" aus den
Bestandstests sind ersetzt, die Zuordnung steht je Eintrag unter `ersetzt`. Das Handbuch-Beispiel Handbuchruf-1 wurde zu
MD2NOA, Handbuchruf-2 zu MD3NOB, Handbuchruf-3 zu MD4USR, Handbuchruf-4 zu MD5USR und Handbuchruf-5 zu MD6NOC. Die Knoten- und Zielrufe mit "SAW" aus
den Bestandstests wurden zu MD1GW:MD1GWY bzw. MD4USR.
