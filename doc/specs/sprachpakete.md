# Sprachpakete (PRIO 134) – Spec

| | |
|---|---|
| Status | **Entwurf** 28.12.2026 (R75), löst die Skizze `doc/specs/sprachpakete_skizze.md` ab. Nutzerentscheidungen Q1/Q3 und Koordinationsentscheidungen Q2/Q4 sind eingearbeitet. Von DEV-Security geprüft (28.12., SECURITY>PLAN-AUTOMATION-10): S0 hat keinen Codeweg. MUSS 1, SOLL 1–3 und KANN 2 sind in S0 schon eingebaut (Abschnitt 4). |
| Owner | DEV-Plan-Automation (Lader, Werkzeug), Umzug der Tabellen: Textstopp-Runde S1 |
| Code | `cfg/lang_packs.py` (Lader, Erkennung, Rückfall), `tools/lang_gen.py` (check, Dummy-Vorlage, Bericht je Paket) |
| Tests | `tests/test_cfg_lang_packs.py`, `tests/test_tools_lang_gen.py` |
| Anleitung | `doc/anleitungen/sprachpaket_neu.md` („Neue Sprache in 5 Schritten“) |

## 1. Entscheidungen

- **Q1 (Nutzer):** ein Paket je Sprache, mit Bereichsdateien. Neue Pakete sollen leicht und übersichtlich zu
  erstellen sein.
- **Q2 (Koordination):** Rückfall gewählte Sprache → EN → DE → Schlüssel, wie heute.
- **Q3 (Nutzer):** Es gibt eine englische Dummy-Vorlage. Kopieren, umbenennen, übersetzen, fertig. Fehlende
  Texte fallen auf Englisch zurück. Eine Sprache erscheint in der Auswahl, sobald ihr Paket im Ordner liegt,
  auch unvollständig; `check` zeigt nur an, wie viel übersetzt ist.
- **Q4 (Koordination):** Die Textstopp-Runde S1 kommt direkt nach dem R75-Push.

## 2. Aufbau

```
data/lang/                      Wurzel der Pakete (mitgeliefert und eigene)
data/lang/<code>/_info.lang     Kopfdatei: Name, Code, Flagge, Nummer
data/lang/<code>/<bereich>.lang Texte eines Bereichs (base, bbs, routing, wizard …)
```

**Kopfdatei** `_info.lang`:
```
INFO = {'code': 'fi', 'name': 'Suomi', 'flag': 'FI', 'index': 11}
```
- `code`: 2 bis 3 Kleinbuchstaben, gleich dem Ordnernamen.
- `name`: 1 bis 40 Zeichen, so erscheint die Sprache in der Auswahl.
- `flag`: Ländercode aus 2 Großbuchstaben. Die GUI zeigt die Flagge, wenn es dafür ein Bild gibt, sonst nur
  den Namen.
- `index`: die Sprachnummer, 0 bis 999. Konfiguration (`gui_lang`) und User-DB speichern diese Nummer.
  - 0 bis 10 sind die heutigen Sprachen (DE 0, EN 1, … ESP 10) und bleiben fest.
  - Eine neue Sprache nimmt die nächste freie Nummer ab 11; `lang_gen.py dummy` schlägt sie vor.
  - Eine Nummer wird nie neu vergeben.
- Andere Felder sind nicht erlaubt.

**Bereichsdatei** `<bereich>.lang`:
```
TEXTS = {
    'default_btext': '\n73 de $ownCall ...\n',
    'stat_e_routing_link_up': 'Link up',
    'noch_offen': None,
}
```
- Der Bereichsname besteht aus Kleinbuchstaben, Ziffern und `_`; er entspricht dem heutigen Modul ohne
  `string_tab_`.
- `None` oder ein leerer Text heißt: nicht übersetzt, es gilt der Rückfall.
- Die Escapes (`\n`, `\r`, Unicode) sind die von Python. So bleiben Texte mit Steuerzeichen verlustfrei, und
  jeder Editor mit Python-Hervorhebung zeigt Fehler.

Warum `.lang` statt `.py`: Die Dateien sind **Daten**. Die Endung verhindert, dass ein Werkzeug sie für Code
hält, sie importiert oder in eine exe übersetzt. Mitgeliefert werden sie als Daten-Dateien
(`tools/exe_hiddenimports.py --datas`).

## 3. Erkennung, Laden, Rückfall

- **Beim Start** liest `discover(data/lang)` nur die Kopfdateien. Jede gültige Kopfdatei ergibt eine Sprache
  in der Auswahl, sortiert nach Nummer.
- Abgelehnt wird, jeweils mit einer Warnung im Log:
  - eine ungültige Kopfdatei;
  - ein Paket, dessen Code nicht zum Ordnernamen passt;
  - zwei Pakete mit derselben Nummer oder demselben Code. In diesem Fall werden beide abgelehnt, damit eine
    gespeicherte Nummer nie still die Sprache wechselt.
- **Texte** einer Sprache lädt `LangStore` erst beim ersten Zugriff, mit Lock, weil die CLI mehrere Sprachen
  gleichzeitig bedient. Danach liegen sie im Speicher.
- Eine fehlerhafte Bereichsdatei wird übersprungen (eine Warnung im Log), der Rest des Pakets gilt.
- Steht ein Schlüssel in zwei Bereichen, gilt der erste in Namensreihenfolge (Warnung im Log).
- **Rückfall** bei `text(key, index)`: gewählte Sprache → EN → DE → der Schlüssel selbst. Leere Texte zählen
  als fehlend.
- **`get_strTab` bleibt.** In S1 liest es aus dem `LangStore` statt aus den Tupeln, Signatur und Verhalten
  bleiben gleich. Bis S1 ist der Lader nicht eingehängt (Stufe S0).

## 4. Sicherheit: ein Paket führt nie Code aus

Ein Paket kann von außen kommen (Download, Mail, ein anderer Sysop). Deshalb gilt:

1. **Kein Import.** PoPT importiert nie eine Datei aus `data/lang/`. Es gibt kein `importlib`, kein `exec`,
   kein `eval` und kein `ast.literal_eval`.
2. **Nur geprüfte Struktur.**
   - Vorfilter (lineares `tokenize`, vor jedem Baum): Erlaubt sind nur der Name der Zuweisung, `None`,
     `= { } : ,`, einfache Texte (ohne f- bzw. b-Präfix) und Zahlen, dazu eine einzige Klammerebene. Alles andere
     wird abgelehnt, ohne dass ein AST gebaut wird. So kostet ein bösartiges Paket keinen Speicher.
   - Danach zerlegt `parse_data()` die Datei mit `ast.parse` und nimmt nur genau diese Form
   an: eine Zuweisung `TEXTS = {…}` bzw. `INFO = {…}` mit Schlüsseln als Text und Werten als Text oder `None`
   (bei `INFO` zusätzlich die ganze Zahl `index`). Abgelehnt wird alles andere: Aufrufe, Namen, Operatoren,
   f-Strings, Listen, Bytes, `True`/`False`, `**`, mehrere Anweisungen, doppelte Schlüssel. Ausgewertet wird
   nichts; gelesen werden nur die Konstanten-Knoten.
3. **Grenzen:**
   - höchstens 1 MiB je Datei (der größte Bereich hat heute rund 70 KB EN), höchstens 200 Einträge im
     Paketordner, 50 000 Schlüssel je Datei, 20 000 Zeichen je Text;
   - Schlüssel höchstens 80 Zeichen aus Buchstaben (auch Umlaute), Ziffern, `_ . -`;
   - zu tiefe Verschachtelung bricht der Parser ab (`RecursionError`/`SyntaxError` → abgelehnt).
4. **Dateisystem:** Gelesen werden nur reguläre Dateien und Ordner direkt unter `data/lang/<code>/`. Links
   werden nicht verfolgt, weder beim Ordner noch bei der Datei. Geöffnet wird mit `O_NOFOLLOW` (wo vorhanden),
   danach prüft `fstat`, dass es eine reguläre Datei ist. Das schließt das Rennen zwischen Prüfen und Öffnen.
   Dateien ohne `.lang` werden ignoriert.
5. **Steuerzeichen:** Abgelehnt werden C0 außer `\t \n \r`, DEL, C1 (0x80–0x9F) und die Bidi-Steuerzeichen
   U+202A–202E und U+2066–2069. Texte gehen über Funk und Telnet an Terminals und in die GUI; ESC-Sequenzen,
   Bell oder umgedrehter Text sind dort nicht erlaubt. Ein
   solcher Text wird nicht benutzt (es gilt EN), der Rest der Datei bleibt. Der Name in `_info` muss `isprintable()` sein.
6. **Inhalt der Texte:** Ein Text ist nur ein Text. Platzhalter wie `{}`, `{name}` und `$var` füllt PoPT wie
   heute mit `str.format` bzw. `replace_StringVARS`.
   - **Platzhalter fail-closed (Security MUSS 1):** Ein Text, dessen Platzhalter nicht exakt denen von EN
     entsprechen, wird nicht benutzt; es gilt der EN-Text. Verglichen werden `signature()`:
     - die `str.format`-Felder in Reihenfolge mit Name, Konversion und Formatangabe;
     - die `$var`-Namen;
     - die `%`-Angaben.
   - Ohne diese Regel könnte ein Paket zweierlei, obwohl es keinen Code ausführt:
     - mit einer Formatangabe wie `{:>999999999}` riesige Ausgaben erzeugen (Speicher und Last, auch über Funk);
     - mit `{0.__class__}` oder `{0[x]}` Attribute bzw. Inhalte der übergebenen Objekte ausgeben (Datenleck).
   - `check` meldet abweichende Platzhalter gegen EN.
   - **Ein Paket kann jeden Text der Oberfläche ersetzen,** also auch Warnungen und Rückfragen (Step-up,
     „Geheimnisse ohne TLS“, Löschen) irreführend umformulieren. Gegenmittel in S1: Hinweis in der
     Sprachwahl „Pakete nur aus vertrauenswürdiger Quelle“. Optional meldet `check` Texte, die stark von EN
     abweichen.
7. **Fehler:** Jeder Fehler beim Lesen lehnt nur die Datei bzw. das Paket ab, mit einer Warnung im Log. Der
   Start von PoPT läuft weiter. EN und DE sind mitgeliefert und werden genauso geprüft.

## 5. Werkzeug `tools/lang_gen.py`

| Aufruf | Wirkung |
|---|---|
| `check` | heutige Tabellen: Schlüssel-Gleichheit, leere Texte, Platzhalter gegen EN (S0, schon gebaut) |
| `check --pack <ordner>` | ein Paket: Kopfdatei gültig, Anteil übersetzt (Text da und ≠ EN), Platzhalter gegen EN, unbekannte Schlüssel |
| `dummy <ziel> [--code xx --name … --flag XX]` | englische Vorlage mit allen Bereichen und Schlüsseln, Texte = EN; die Nummer ist die nächste freie ab 11 |
| `split` (S1) | die heutigen Tabellen → `data/lang/<code>/` für die 11 Sprachen, verlustfrei; Gleichheitstest |

„Übersetzt“ heißt in `check`: Der Text ist vorhanden und weicht vom englischen ab. Texte, die mit EN gleich
bleiben dürfen (zum Beispiel „Link up“ oder Rufzeichen-Muster), zählen deshalb als nicht übersetzt. Für eine
Anzeige des Fortschritts reicht das.

## 6. Stufen (unverändert aus der Skizze, angepasst)

- **S0 (jetzt):** Lader, Erkennung, Dummy-Generator, Paket-Check, Tests. Nichts ist eingehängt, die
  Stringtabellen bleiben, wie sie sind.
- **S1 (Textstopp-Runde nach dem R75-Push):**
  - `split` erzeugt `data/lang/{de,en,…,esp}`.
  - `get_strTab` liest aus `LangStore`; `cfg/string_tab.py` wird zur Hülle, die `STR_TABLE` und `STR_TABLE_X`
    aus den Paketen baut.
  - `LANG_IND` und die Sprachauswahl kommen aus `discover()`. Die exe-Vorlage bekommt `data/lang` als Daten.
  - Gleichheitstest alt = neu für alle 9437 × 11 Texte.
- **S2:** Nachzügler-Zweige per `port`, dazu die Hilfe-Ordner `data/help/<code>/` für neue Sprachen; sie
  fallen schon heute auf `en` zurück.
- **S3:** Tests von `STR_TABLE[key][i]` auf den Store umstellen.
