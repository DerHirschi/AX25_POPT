# Skizze PRIO 134: Sprachpakete

> **Abgelöst** durch `doc/specs/sprachpakete.md` (28.12., Nutzerantworten Q1/Q3: Pakete als Daten unter
> `data/lang/<code>/`, Erkennung beim Start, englische Dummy-Vorlage). Diese Skizze bleibt als Begründung stehen.

Stand 28.12.2026, R75, DEV-Plan-Automation. Basis aa54c7a6c. Das ist eine Skizze für die Entscheidung des
Nutzers, kein Bauplan mit Code. Bauen sollen laut PRIO-Liste DEV-Cleanup/GUI und die Testwache.

## 1. Heute (gemessen auf aa54c7a6c)

- **Texte:** 9437 Schlüssel. Jeder Wert ist ein Tupel aus 11 Texten, die Sprache ergibt sich aus der Position
  (0 DE … 10 ESP). Insgesamt gibt es 103 807 Texte, keiner davon ist leer.
- **Dateien:** 39 Module `cfg/string_tab*.py` mit rund 76 500 Zeilen.
  - `cfg/string_tab.py` enthält die Grundtabelle mit etwa 530 Schlüsseln. Es hängt Spanisch aus
    `string_tab_SP.py` als Index 10 an und mischt danach 33 Fachtabellen per `update()` dazu.
- **Sonderfälle:**
  - `string_tab_SP.py` ist die Spanisch-Tabelle (Schlüssel → Text). `string_tab_DUMMY.py` ist eine englische
    Vorlage für eine neue Sprache.
  - `string_tab_ft_tr.py` hat 9 Sprachen getrennt von DE/EN. `string_tab_wizard_check.py` hängt mit
    `add_languages()` 8 Sprachen an. `string_tab_bbs_spn.py` liefert die Sysop-PN-Texte.
  - 68 `mod_*`-Schlüssel stehen dreimal: in `string_tab_modules.py` und zweimal in `string_tab_wizard.py`.
    Es gilt der zuletzt gemischte Eintrag.
  - Zeilen der Grundtabelle, die ein späteres `update()` überschreibt, sind heute toter Text.
- **Zugriff:** `fnc/str_fnc.get_strTab(key, lang_index)` gibt den Text oder den Schlüssel zurück. Bei leerem
  Text fällt es auf EN zurück und warnt dabei einmal je Schlüssel und Sprache. Es gibt 309 Aufrufer.
  - 73 Testdateien lesen `STR_TABLE[key][i]` direkt, 198 lesen eine Fachtabelle `STR_TABLE_X`.
- **Sprachnummer:** `cfg/constant.LANG_IND` ordnet `{'DE': 0, … 'ESP': 10}` zu. Die Nummer wird gespeichert:
  in der Konfiguration (`gui_lang`), in der User-DB (`Language`) und je CLI-Nutzer. Hilfetexte liegen unter
  `data/help/<code klein>/`.
- **Änderungsdruck:** Seit dem 20.12. haben 1148 Commits die Texttabellen geändert. Die Umstellung trifft also
  fast jeden laufenden Zweig. Das ist die eigentliche Schwierigkeit.

## 2. Ziel-Aufbau

```
cfg/lang/__init__.py        zentrale Sprachliste + Laden + Rückfall (die einzige Stelle mit Sprachwissen)
cfg/lang/de/__init__.py     TEXTS = Zusammenbau der Bereiche dieser Sprache
cfg/lang/de/base.py         TEXTS = {'default_ctext': '…', …}       (heute string_tab.py)
cfg/lang/de/bbs.py          TEXTS = {…}                              (heute string_tab_bbs.py + bbs_spn)
cfg/lang/de/…               ein Bereich je heutiges Fachmodul, gleicher Name ohne 'string_tab_'
cfg/lang/en/…  nl/ fr/ cz/ pl/ pt/ it/ ru/ ua/ esp/
cfg/lang/_template/         (kein Sprachpaket) nur die Liste der Bereiche für den Generator
```

**Vorschlag: ein Paket je Sprache mit Bereichsmodulen, nicht ein einzelnes Modul je Sprache.**
- Eine Datei je Sprache hätte rund 9400 Einträge, bei RU/UA etwa 0,6 MB. Jede Textänderung irgendeines
  Agenten träfe dieselbe Datei; das gäbe ständig Konflikte.
- Mit Bereichen bleiben die heutigen Zuständigkeiten (BBS, Routing, Wizard …) erhalten. Zwei Agenten
  berühren selten dieselbe Datei.
- Die Codes sind die `LANG_IND`-Schlüssel in Kleinschrift, so wie bei `data/help/`.

**Regeln:**
1. **Ein Schlüssel gehört genau einem Bereich**, in allen Sprachen demselben. Ein Test prüft das. Die
   doppelten `mod_*` kommen nach `wizard`.
2. **Zentrale Sprachliste** in `cfg/lang/__init__.py`:
   `LANGUAGES = (('de', 0, 'Deutsch'), ('en', 1, 'English'), … ('esp', 10, 'Español'))`.
   - `cfg/constant.LANG_IND` wird daraus erzeugt und bleibt als Name erhalten. Die 15 Nutzer im Code
     ändern sich nicht.
   - **Die Nummern bleiben fest**, weil Konfiguration und User-DB sie speichern. Eine neue Sprache bekommt
     die nächste freie Nummer. Eine Nummer wird nie neu vergeben.
3. **Laden:** DE und EN werden beim Start geladen, weil sie der Rückfall sind. Jede weitere Sprache wird
   beim ersten Zugriff per `importlib` geladen und gemerkt, mit Lock, weil CLI-Nutzer verschiedener Sprachen
   parallel laufen.
   - Die Modulnamen stehen als Zeichenketten in der Sprachliste. So findet `tools/exe_hiddenimports.py`
     sie ohne Sonderfall, und die exe-Vorlage wird neu geschrieben.
4. **Rückfall:** gewählte Sprache → EN → DE → Schlüssel. Ein fehlender oder leerer Text zählt als nicht
   vorhanden.
   - Die heutige Warnung „einmal je Schlüssel und Sprache“ (`_str_warn_once`) bleibt.
   - Ein Schlüssel, den es nirgends gibt, warnt wie heute.
5. **Die API bleibt:** `get_strTab(key, lang_index, …)` behält Signatur und Verhalten. Intern liest es aus
   `cfg.lang` statt aus dem Tupel.
6. **Altform für den Übergang:** `cfg/string_tab.py` bleibt als dünne Hülle und baut `STR_TABLE` als
   `{key: (de, en, …, esp)}` aus den Paketen.
   - Damit laufen die 73 Tests, die `STR_TABLE[key][i]` lesen, ohne Änderung.
   - Die Fachtabellen `STR_TABLE_X` liefert die Hülle als Sicht auf ihren Bereich, für die 198 Tests.
   - Diese Hülle lädt alle Sprachen. Nur Code, der sie benutzt, zahlt dafür. Neuer Code soll sie nicht
     mehr benutzen; ein Test zählt die Nutzer und erlaubt nur weniger.
7. **Fachbegriffe bleiben englisch** (PRIO 140), zum Beispiel Link up/down, Port, Digi, Node, BID.
   - Eine kurze Liste `cfg/lang/GLOSSAR.md` sagt, was nicht übersetzt wird.
   - Bei der Umstellung prüft ein Werkzeug die deutschen Texte auf bekannte Eindeutschungen („Link ab/auf“,
     „Verbindung oben“ …). Es erzeugt eine Liste für DEV-GUI, ändert aber nichts selbst, weil die Umstellung
     verlustfrei bleiben muss.

## 3. Generator und Prüfungen (`tools/lang_gen.py`, nur stdlib, Py 3.8)

- **`split`** (einmalig): Liest das wirksame `STR_TABLE`, also nach allen `update()`, und die Herkunft jedes
  Schlüssels, das heißt welche Tabelle ihn zuletzt geliefert hat. Daraus schreibt er
  `cfg/lang/<code>/<bereich>.py`.
  - Die Reihenfolge der Schlüssel bleibt wie im Quellmodul. Die Texte werden mit `repr` geschrieben, also
    verlustfrei, auch `\r`, `\n` und Unicode.
  - Ein Kopfkommentar je Datei übernimmt die Übersetzer-Danksagungen und den Hinweis „AI-generated
    translation“, wo er heute steht.
  - Toter Text (überschriebene Zeilen) wird nicht übernommen; der Generator listet ihn in seinem Bericht.
- **`new <code> <Nummer> <Name>`:** Legt `cfg/lang/<code>/` mit allen Bereichen an, alle Werte `None`
  (→ Rückfall EN). Dazu kommt die Zeile in `LANGUAGES`.
  - Danach braucht es noch die Hilfe-Ordner `data/help/<code>/` (Kopie von `en`) und die exe-Vorlage.
  - Damit ist „neue Sprache = neues Paket + eine Zeile in der Liste“ erfüllt. Übersetzer füllen die `None`
    nach und nach.
- **`add <bereich> <key> --de … --en …`:** Neuer Schlüssel in allen Sprachen. DE und EN sind Pflicht, die
  anderen bekommen `None` oder einen übergebenen Text. So muss niemand 11 Dateien von Hand anfassen.
- **`port <altes_modul.py>`:** Wandelt eine Tupel-Tabelle in die Pakete um. Das ist für Zweige gedacht, die
  nach der Umstellung noch neue Tupel-Zeilen mitbringen (siehe 4, S2).
- **`check`:** Bericht je Sprache: fehlende und `None`-Texte, Platzhalter, die nicht zu EN passen (`{}`,
  `{name}`, `$var`), Bereichsfehler. Das ersetzt den heute fehlenden `stchk`.

**Tests, neu oder angepasst:**
- **Gleichheitstest alt = neu:** Vor der Umstellung schreibt der Generator eine Referenzdatei
  `tests/data/lang_snapshot.json.gz` mit allen 9437 × 11 Texten des wirksamen `STR_TABLE`. Der Test vergleicht
  sie mit `get_strTab` für jeden Schlüssel und jede Sprache.
  - Gegenprobe: Ein einziger veränderter Text macht den Test rot.
  - Die Referenzdatei wird nach S1 nicht mehr nachgeführt. Der Test wird dann zum Platzhaltertest
    umgebaut, damit neue Texte ihn nicht rot machen.
- **Schlüsselgleichheit:** Jede Sprache hat genau die Schlüssel von EN. `None` ist erlaubt, ein fehlender
  oder zusätzlicher Schlüssel ist rot.
- **Bereichstreue:** Ein Schlüssel steht in jeder Sprache im selben Bereich.
- **DE und EN vollständig:** Kein `None` und kein leerer Text in DE und EN. Das löst `test_string_tab_no_empty_r44`
  ab, das mit `ast` auf `string_tab.py` schaut.
- **Platzhalter:** Gleiche `{}`/`{name}`/`$var` wie EN. Heute macht das jede Fachtabelle für sich; das wird
  zusammengeführt.
- **Rückfall:** `None` → EN, EN fehlt → DE, nichts → Schlüssel; jede Warnung nur einmal.
- **exe:** `test_exe_hiddenimports` muss alle `cfg.lang.*`-Module sehen. Das sollte über die Zeichenketten der
  Sprachliste von selbst gehen; sonst braucht der Scanner einen kleinen Zusatz.
- **Besondere Pflichten:** Latin-1-Betreffe der Sysop-PN (`bbs_spn`), Zeilenlänge der Hilfe und die
  Fit-Tests der GUI (`test_gui_fit_r42_langs`) bleiben und lesen über `get_strTab`.

## 4. Migrationsplan (konfliktarm)

| Stufe | Inhalt | Konflikte | Wann |
|---|---|---|---|
| S0 | `cfg/lang/__init__.py` mit Sprachliste, Lader und Rückfallkette. `LANG_IND` wird daraus erzeugt. `get_strTab` bekommt die neue Rückfallkette EN → DE, liest aber noch das Tupel. Generator `split`/`check` und Referenzdatei sind fertig, laufen aber noch nicht im Baum. Tests: Rückfall und Gleichheit (gegen `STR_TABLE` selbst). | sehr klein (str_fnc, constant) | jede Runde, sofort |
| S1 | **Textstopp-Runde:** Eine Runde vorher kündigt die Koordination den Stopp an und nimmt alle offenen Text-Zweige auf. Dann erzeugt ein Commit allein `cfg/lang/*` aus dem Integrationskopf. Ein zweiter Commit ersetzt `string_tab*.py` durch die Hülle (Punkt 2.6) und schreibt die exe-Vorlage neu. Der Gleichheitstest gegen die Referenzdatei muss grün sein, dazu der volle Testlauf. | ein großer Diff, aber nur generierte Dateien plus Hülle; niemand sonst ändert in der Runde Texte | eine ruhige Runde, allein |
| S2 | **Nachzügler:** Zweige mit Tupel-Zeilen werden per `lang_gen.py port` umgesetzt. Danach `add` für neue Texte und `check` je Runde. Kurze Anleitung „neuer Text / neue Sprache“ unter `doc/specs/`; für das Handbuch eine Notiz an DEV-Doku. | klein, je Zweig | die zwei Runden nach S1 |
| S3 | Tests von `STR_TABLE[key][i]` auf einen Helfer `lang_text(key, code)` umstellen, Bereich für Bereich durch die Besitzer. Die Hülle bleibt, bis keiner sie mehr nutzt; ein Zähltest sorgt dafür, dass es nur weniger werden. | klein, verteilt | nach dem Release möglich |

**Warum es so konfliktarm ist:**
- In S1 ist nichts von Hand geschrieben. Ein Konflikt wird gelöst, indem man den Generator auf dem neuen
  Kopf noch einmal laufen lässt; man mischt nicht von Hand.
- Die Hülle hält alle heutigen Leser am Laufen.
- Was nach S1 kommt, wird mit `port` umgesetzt statt von Hand übertragen.

## 5. Risiken und Prüfpunkte

- **Startzeit:** Heute werden alle 11 Sprachen beim Start geladen, künftig nur DE, EN und die gewählte.
  Startzeit und Speicher werden vor und nach S1 gemessen (Prüfpunkt im Volllauf).
- **Code-Leser von Tupeln außerhalb der Tests:** Laut Suche gibt es nur `fnc/str_fnc.py`. Vor S1 wird das
  erneut geprüft, zum Beispiel ob irgendwo `[lang]` auf einem Tupel steht.
- **Fachtabellen mit eigener Logik:** `ft_tr`, `wizard_check.add_languages` und `bbs_spn` verschwinden in S1
  in den Paketen. `bbs/bbs_sysop_text.py` muss danach über `get_strTab` lesen, falls es `SPN` direkt liest
  (DEV-BBS prüfen lassen).
- **Größe des Diffs in S1:** rund 76 000 Zeilen weg, ähnlich viele neu, aber alles generiert. Reviewt
  werden nur der Generator, die Hülle und der Gleichheitstest, nicht die Textdateien.
- **Python 3.8:** keine `dict |`, kein `match`, `importlib.import_module` ist ausreichend. pycompat läuft
  über Generator und Hülle.

## 6. Fragen an den Nutzer

1. **Aufbau:** Paket je Sprache mit Bereichsmodulen (Vorschlag) oder wirklich nur ein Modul je Sprache?
2. **Rückfall:** Reihenfolge gewählte Sprache → EN → DE (Vorschlag, wie heute EN zuerst) oder DE vor EN?
3. **Neue Sprache:** Darf sie mit `None`-Werten (das heißt englischem Text) ausgeliefert werden, solange sie
   unvollständig ist? Oder erscheint sie erst in der Sprachauswahl, wenn `check` sie als vollständig meldet?
4. **Textstopp-Runde (S1):** Wann? Vorschlag: direkt nach den 🔥-Punkten, vor den großen GUI-Punkten 142/144.
