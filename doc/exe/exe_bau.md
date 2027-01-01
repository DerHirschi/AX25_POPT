# PoPT als ausführbare Datei bauen (PyInstaller / auto-py-to-exe)

Diese Anleitung beschreibt, wie man aus dem PoPT-Ordner ein Programm baut, das ohne installiertes Python
startet (z. B. `PoPT.exe` unter Windows). Für den normalen Betrieb ist das nicht nötig: `python PoPT.py`
reicht. Der Bau lohnt sich nur zum Weitergeben an Stationen ohne Python.

## Kurz: selbst bauen in fünf Schritten

Die mitgelieferte Konfiguration für auto-py-to-exe liegt in diesem Ordner: `doc/exe/popt_auto_py_to_exe.json`.
Sie enthält relative Pfade und wird mit dem Programmcode gepflegt. Für den Import in auto-py-to-exe erzeugt man
daraus eine Fassung mit den Pfaden des eigenen PoPT-Ordners (Schritt 3).

1. **Python einrichten.** Python 3.8 oder neuer (die offiziellen PoPT-Builds entstehen mit Python 3.8, damit sie
   auch auf älteren Systemen laufen). Tk muss dabei sein:
   - Windows: Installer von python.org, Häkchen bei „tcl/tk and IDLE“ und „Add Python to PATH“.
   - Linux (Debian/Ubuntu/Raspberry Pi OS): `sudo apt install python3 python3-venv python3-tk`.
   - macOS: Installer von python.org (bringt ein passendes Tk mit).
2. **PoPT lauffähig machen.** Im PoPT-Ordner eine virtuelle Umgebung anlegen und die Pakete einrichten:
   `python -m venv venv`, dann `venv/bin/python -m pip install -r requirements.txt`
   (Windows: `venv\Scripts\python -m pip install -r requirements.txt`). Danach muss `python PoPT.py` starten.
   Optionale Pakete (MQTT, Meshtastic, Sprachausgabe, MySQL) kommen nur in die exe, wenn sie hier installiert sind.
3. **Bauwerkzeuge und Konfiguration.** `python -m pip install pyinstaller auto-py-to-exe`, dann im PoPT-Ordner
   `python tools/exe_hiddenimports.py --write-local`. Das schreibt `doc/exe/popt_auto_py_to_exe.local.json`
   mit den vollen Pfaden dieses Ordners (die Datei wird nicht versioniert).
4. **Bauen.** `auto-py-to-exe` starten (öffnet sich im Browser). Unten unter „Settings“ › „Configuration“ die
   Funktion „Import Config From JSON File“ wählen und `doc/exe/popt_auto_py_to_exe.local.json` laden. Unter
   „Settings“ › „Output Directory“ einen Ordner **außerhalb** des PoPT-Ordners wählen, dann
   „CONVERT .PY TO .EXE“. Ohne Browser geht es auch direkt:
   `pyinstaller` + die Ausgabe von `python tools/exe_hiddenimports.py --pyinstaller`.
5. **Prüfen und weitergeben.** Im Ausgabeordner liegt `PoPT/` mit `PoPT.exe` (Windows) bzw. `PoPT` (Linux,
   macOS). Immer den ganzen Ordner weitergeben. Kurztest siehe „Nach dem Bau“.

Gebaut wird auf dem Betriebssystem, für das die Datei sein soll: eine Windows-exe unter Windows, eine
Linux-Datei unter Linux (am besten auf der ältesten Distribution, auf der sie laufen soll), eine macOS-Datei
unter macOS.

## Was das Problem ist

PyInstaller sieht nur Module, die mit `import` geladen werden. PoPT lädt aber manche Teile erst zur Laufzeit
über ihren Namen aus einer Tabelle: die Node-, Sysop-, MCast- und Box-Oberfläche der CLI, die Bereiche der
Einstellungsprüfung (`cfg/schema`), die Statistik-Quellen, die Spiele und einige Nachtjobs. Fehlen diese in der
exe, startet PoPT zwar. Später geht dann aber z. B. die Node-CLI nicht, die Port-Einstellungen melden einen
Fehler, oder es fehlen Statistiken.

Dazu kommen Dateien, die PoPT zur Laufzeit liest: Hilfe, Bilder und Töne (`data/help`, `data/image`,
`data/sound`), die Webseiten der Weboberfläche (`web/static`), die mitgelieferten Systemprofile
(`cfg/sysprofile`) sowie Logo und Icon.

## Die Liste kommt aus dem Code

`tools/exe_hiddenimports.py` sucht im Programmcode alle Textkonstanten, die einen PoPT-Modulnamen nennen, und
gibt sie als Liste der „hidden imports“ aus. Endet ein Text auf einen Punkt (`'cfg.schema.' + Bereich`),
kommt das ganze Paket dazu. Das Skript braucht kein PyInstaller, nur Python ab 3.8.

| Aufruf | Ergebnis |
|---|---|
| `python tools/exe_hiddenimports.py` | Liste der hidden imports, eine Zeile je Modul |
| `python tools/exe_hiddenimports.py --datas` | mitzunehmende Dateien und Ordner |
| `python tools/exe_hiddenimports.py --pyinstaller` | fertige Argumente für den Befehl `pyinstaller` |
| `python tools/exe_hiddenimports.py --write-local` | `doc/exe/popt_auto_py_to_exe.local.json` mit vollen Pfaden dieses Ordners, zum Import in auto-py-to-exe |
| `python tools/exe_hiddenimports.py --write` | die mitgelieferte Vorlage `doc/exe/popt_auto_py_to_exe.json` neu schreiben (Entwickler) |
| `python tools/exe_hiddenimports.py --check` | prüft, ob die Vorlage zum Code passt |

Ein Modul zu viel schadet nicht, eines zu wenig schon. Der Test `tests/test_exe_hiddenimports.py` wacht
darüber: Er schlägt fehl, wenn eine neue Stelle mit `importlib.import_module` o. ä. dazukommt, die noch nicht
geprüft ist, oder wenn die Vorlage nicht mehr zum Code passt.

## Bauen mit auto-py-to-exe (Windows)

1. Python 3.8 oder neuer installieren und im PoPT-Ordner die Pakete aus `requirements.txt` einrichten, so wie
   für den normalen Betrieb. PoPT muss mit `python PoPT.py` laufen, bevor man die exe baut.
   Für MQTT / Home Assistant kommt paho-mqtt mit in die exe: auf dem Baurechner zusätzlich
   `pip install "paho-mqtt>=2.1,<2.2"` (2.1 ist die letzte Version für Python 3.8). Die Vorlage nennt die
   paho-Module; fehlt paho beim Bauen, läuft die exe ohne MQTT (Hinweis in der Einstellungsprüfung).
2. `pyinstaller` und `auto-py-to-exe` mit pip installieren.
3. Im PoPT-Ordner `python tools/exe_hiddenimports.py --write-local` ausführen.
4. auto-py-to-exe starten, unter „Settings“ die Funktion „Import Config From JSON File“ wählen und
   `doc/exe/popt_auto_py_to_exe.local.json` laden.
5. Unter „Settings“ einen Ausgabeordner außerhalb des PoPT-Ordners wählen und „Convert .py to .exe“ drücken.

Die Vorlage stellt Folgendes ein:

- **Ein Ordner statt einer Datei.** PoPT legt seine Daten in `data/` neben dem Programm an. Bei „One File“
  würde alles in einen Temp-Ordner entpackt und beim Beenden wieder gelöscht.
- **Mit Konsolenfenster.** Dort stehen die Logzeilen. Schließt man es oder drückt Strg+C, beendet sich PoPT
  sauber und speichert vorher.
- **Dateien neben der exe** (`contents_directory` `.`). Diese Einstellung gibt es ab PyInstaller 6. Mit einer
  älteren Version das Feld in auto-py-to-exe leeren; dort liegen die Dateien ohnehin neben der exe.
- Icon `favicon.ico`, Name `PoPT`.

## Bauen mit PyInstaller direkt (Windows, Linux, macOS)

Im PoPT-Ordner die Ausgabe von `python tools/exe_hiddenimports.py --pyinstaller` hinter `pyinstaller`
ausführen. Das Ergebnis liegt in `dist/PoPT/`. Die Ordner `build/` und `dist/` sowie `PoPT.spec` stehen in
`.gitignore`.

## Nach dem Bau

- Den ganzen Ordner `dist/PoPT/` weitergeben, nicht nur die exe.
- Die exe arbeitet immer in ihrem eigenen Ordner, auch wenn sie über eine Verknüpfung oder aus einem anderen
  Ordner gestartet wird. Dort legt sie `data/` an.
- Der Ordner muss beschreibbar sein. Ist er es nicht (z. B. unter `C:\Program Files`), zeigt PoPT beim Start
  eine Meldung und beendet sich. Dann den Ordner in einen eigenen Benutzerordner kopieren.
- Kurztest: starten, Einrichtung durchlaufen, mit einem Port verbinden, in der Node-CLI `H` eingeben, die
  Statistik öffnen, ein Spiel starten, die Weboberfläche einschalten und ihre Startseite aufrufen. Läuft das,
  sind die dynamisch geladenen Teile und die Dateien drin.
- Fern-GUI (nur Windows, auf der Win-VM): Im laufenden PoPT „Mit entferntem PoPT verbinden …“ wählen. Das
  Fernfenster muss weiterlaufen, wenn das lokale PoPT endet. Dasselbe aus den Quellen in einer Konsole
  (`python PoPT.py`): Das Fernfenster muss Strg+C in dieser Konsole und das Schließen der Konsole überleben
  (eigene Prozessgruppe ohne Konsole, `gui/remote_connect/remote_launch.py`).
- Optionale Pakete (z. B. für Meshtastic, Sprachausgabe oder MySQL) kommen nur in die exe, wenn sie beim Bau
  installiert waren.

## Grenzen

- Gebaut wird je Betriebssystem auf diesem selbst. Eine Windows-exe entsteht nur unter Windows.
