# Neue Sprache in 5 Schritten

Für Übersetzer und Sysops. Gilt ab der Umstellung auf Sprachpakete (PRIO 134, Stufe S1). Technische
Einzelheiten: `doc/specs/sprachpakete.md`.

Ein Sprachpaket ist ein Ordner mit Textdateien. Es enthält **keinen Programmcode**: PoPT liest nur Texte
daraus und lehnt alles andere ab.

## 1. Vorlage holen

Im PoPT-Ordner:

    python tools/lang_gen.py dummy data/lang --code fi --name Suomi --flag FI

Das legt `data/lang/fi/` an, eine Kopie aller englischen Texte, aufgeteilt in Bereiche (`base.lang`, `bbs.lang`,
`routing.lang` …). Die Sprachnummer wählt das Werkzeug selbst, die nächste freie ab 11.

Ohne Werkzeug geht es auch: einen vorhandenen Paketordner (zum Beispiel `data/lang/en/`) kopieren und
umbenennen. Dann in Schritt 2 eine freie Nummer selbst eintragen.

## 2. Kopfdatei prüfen

`data/lang/fi/_info.lang`:

    INFO = {'code': 'fi', 'name': 'Suomi', 'flag': 'FI', 'index': 11}

- `code`: wie der Ordnername, 2 bis 3 Kleinbuchstaben.
- `name`: so erscheint die Sprache in der Auswahl.
- `flag`: Ländercode aus 2 Großbuchstaben.
- `index`: eine Nummer, die noch kein anderes Paket hat. Einmal vergeben, nie wieder ändern, denn die
  Einstellungen und die User-DB merken sich diese Nummer.

## 3. Übersetzen

Jede Bereichsdatei sieht so aus:

    TEXTS = {
        'stat_e_routing_link_up': 'Link up',
        'default_btext': '\n73 de $ownCall ...\n',
    }

Darauf achten:
- **Nur den Text** zwischen den Anführungszeichen rechts übersetzen. Die Schlüssel links bleiben, wie sie sind.
- **Platzhalter bleiben stehen:** `{}`, `{name}`, `$ownCall` und Ähnliches. Ihre Zahl und Namen müssen gleich
  bleiben.
- **Steuerzeichen bleiben stehen:** `\n` (neue Zeile) und `\r` (Zeilenende auf Funk).
- **Fachbegriffe bleiben englisch:** Link up/down, Frame, Node, Hops, Digi, Forward, Port, BID und so weiter.
- **Nicht Übersetztes:** Was noch nicht übersetzt ist, darf englisch bleiben oder `None` heißen. PoPT zeigt
  dann den englischen Text.
- **Unicode** ist erlaubt. Die Datei muss als UTF-8 gespeichert sein.

## 4. Prüfen

    python tools/lang_gen.py check --pack data/lang/fi

Das zeigt, wie viel übersetzt ist, und listet Texte mit abweichenden Platzhaltern und unbekannte Schlüssel.
Eine Datei, die PoPT nicht lesen kann (Tippfehler, fehlendes Anführungszeichen), steht als Warnung im Log; der
Rest des Pakets gilt trotzdem.

## 5. Starten und wählen

PoPT neu starten. Die Sprache erscheint in der Sprachauswahl, auch wenn sie noch nicht vollständig ist. Wer ein
Paket weitergeben will, packt den Ordner `data/lang/fi/` ein.

Die Hilfetexte der CLI liegen getrennt unter `data/help/<code>/` und fallen bis zur Übersetzung auf Englisch
zurück.
