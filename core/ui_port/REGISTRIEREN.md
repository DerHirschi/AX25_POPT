# Abfragen und Befehle eines Bereichs selbst registrieren (S2-Fassade)

Stand: 24.12.2026, DEV-Core. Gilt für die Fachbesitzer, z. B. BBS, Converse, Netz-Inventar, MCast, Pipe, Dire Wolf und Baken/Sched.
DEV-Core prüft eure Commits; Netz-Freigaben entscheidet DEV-Security (S3).

## 1. Ein Modul je Bereich

- Datei im eigenen Paket, z. B. `bbs/bbs_ui_port.py`. Sie darf nur `core.ui_port`, die eigene Fassade und die Standardbibliothek importieren.
  - **Kein Tk.**
  - Kein Import aus `gui/`.
- Den Modulnamen in **`core/ui_port/areas.py`** bei `AREA_MODULES` eintragen, eine Zeile.
  - Der Core importiert das Modul einmal beim Start.
  - Ein Importfehler wird geloggt, der Rest der Fassade läuft weiter.

```python
"""
S2 facade of the BBS (core/ui_port/REGISTRIEREN.md): ...
"""
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot


@snapshot('bbs.attach_files', role='operator', dirty_on=('bbs_attach_changed',), local_only=True)
def _attach_files(core):
    """ the attachment index: [{name, bytes, sender, ...}] """
    return [dict(row) for row in core.get_bbs().attachments()]


@query('bbs.attach_get', role='operator', args={'name': str, 'offset': (int, 0), 'length': (int, 32768)},
       local_only=True)
def _attach_get(core, name, offset, length):
    """ a piece of an attachment of the index (never a free path) """
    ...


@command('bbs.attach_send', role='operator', slow=True, local_only=True,
         args={'to_call': str, 'paths': list, 'zip': (bool, False)})
def _attach_send(core, to_call, paths, zip):
    """ sends files as 7plus mail """
    if len(paths) > 32:
        raise ValueError('at most 32 files')
    ok, text = core.get_bbs().send_7plus(...)
    if not ok:
        raise JobFailed(text)           # the text reaches the window in job_done.error
```

## 2. Regeln

- **Namen:** `<bereich>.<name>`, nur `a-z`, `0-9` und `_`, z. B. `bbs.attach_send`.
  - Bei Abfragen und Momentaufnahmen nehmt ein Hauptwort, bei Befehlen ein Verb.
  - Ein Name darf nur einmal registriert sein; ein doppelter scheitert beim Import.
- **Handler:** `fnc(core, **args)`, dazu ein Docstring (Pflicht, er ist die Beschreibung).
  - `core` ist der PoPTCore.
  - Eure Instanz holt ihr über die vorhandenen Getter, z. B. `core.get_bbs()`, `core.get_aprs_ais()`, `core.get_mh()`, `core.connection_manager` oder `core.port_manager`.
  - Fehlt euch ein Getter, sagt es DEV-Core.
- **Argumente:** `args={'name': typ}` oder `{'name': (typ, vorgabe)}`, mit genau einem Typ (str, int, float, bool, list, dict, object).
  - Die Fassade prüft Typ, Vollständigkeit und Größe.
  - Inhalt und Grenzen prüft ihr selbst, z. B. Länge einer Liste, Bereich einer Zahl, Name aus eurem Index. Bei Verstoß hebt ihr `ValueError`.
- **Rückgabe:** nur plain data, also None, bool, int, float, str und Listen oder Dicts davon. Schlüssel sind str oder int.
  - Kein lebendes Objekt, keine bytes und kein datetime.
  - Bytes gehen als Hex oder base64 in einem str, Zeiten als Epoch-Sekunden (float).
  - Für verschachtelte Werte mit bytes und Zeiten gibt es `core.ui_port.streams.pack/unpack`.
- **Ablauf:**
  - Abfragen (`@query`) laufen als kurzer Job im Core-Tasker. Eine lokale GUI wartet höchstens 0,5 s darauf, also nichts Langsames.
  - Langsame Abfragen (DB, große Tabellen; KOORDINATION>CORE-94): `@query(..., slow=True)`. Sie laufen im Arbeits-Thread; `client.query()` gibt sofort die Job-ID zurück, die Antwort kommt als `job_done.result`, nur an den fragenden Client. Höchstens 192 KiB in der Wire-Form, sonst `ok=False` („result too large“); bei Fehlern `ok=False` ohne `result`. Im Arbeits-Thread keine lebenden Core-Objekte ohne Lock anfassen. Das Token-Muster (`wizard.apply_result`) bleibt gültig.
  - Befehle laufen im Core-Tasker. Alles, was länger als etwa 50 ms dauern kann (Dateien, Netz, viele Datensätze), bekommt `slow=True` und läuft dann im Arbeits-Thread.
  - Befehl mit Ergebnis (KOORDINATION>CORE-96): `@command(..., result=True)`. Was die Funktion zurückgibt, kommt als `job_done.result`, nur an den aufrufenden Client, mit derselben Grenze von 192 KiB wie bei den langsamen Abfragen. Für Schreibvorgänge mit Antwort (z. B. `cfg.import`); eine Abfrage bleibt ohne Nebenwirkung.
  - Erwartete Fehlschläge meldet ihr mit `raise JobFailed('Text für den Sysop')`, der Text kommt in `job_done.error`. Alles andere ist ein Fehler im Log.
- **Momentaufnahmen** (`@snapshot`): Sie werden im Core-Takt gebaut, wenn eines der `dirty_on`-Ereignisse kam, sonst nach `refresh_s` (Vorgabe 1 s).
  - Eine neue Version entsteht nur bei geänderten Werten.
  - Kurze Bauzeit ist Pflicht.
- **Rollen:**
  - `viewer`: lesen, was ohnehin über Funk geht.
  - `operator`: QSO-Inhalte, Rufzeichen, Senden.
  - `admin`: Konfiguration, Passwörter, Adressen.
  - Im Zweifel die höhere Rolle.
- **Vorgaben sind fail-closed (seit R66, SECURITY>CORE-40):**
  - `@command` ohne `role` gilt als `admin`. Jeder Befehl nennt seine Rolle.
  - `local_only` ohne Angabe heißt nur lokal, für `@command`, `@query` und `@snapshot`.
  - Nur ein ausdrückliches `local_only=False` öffnet einen Namen für das Netz. In den Bereichen von `LOCAL_ONLY_PREFIXES` wird das abgelehnt.
- **local_only=True bleibt Pflicht** für alles Neue. Über das Netz gibt DEV-Security frei (S3, `NET_RELEASED` im Vertragstest, Liste `NET_NAMES` in `tests/test_ui_port_failclosed_r66.py`).
  - Pfade auf dem PoPT-Rechner bleiben immer lokal.
- **Ziel im Job-Namen:** Gleichartige Befehle sperren sich nur für dasselbe Ziel.
  - Das Ziel ist automatisch das erste vorhandene Argument aus `ch_id`, `port_id`, `area`, `call`.
  - Ein anderes legt ihr mit `key='name'` fest; `key=''` heißt kein Ziel.
- **Neue Ereignisse** (z. B. `bbs_attach_changed`) trägt DEV-Core ein.
  - Dazu gehören `events.KINDS` mit Feldern, `roles.KIND_ROLE` und ein leerer Handler im Tk-Sammler.
  - Sagt Namen, Felder und Rolle; veröffentlicht wird mit `core.ui_events.publish('bbs_attach_changed', ...)`.
  - Ereignisnamen ohne Punkt, ihre Felder plain.
- **Keine Geheimnisse** unter admin: Schlüssel wie `password`, `token`, `host`, `addr`, `ip`, `axip*` oder `telnet*` und Werte wie IP-Adressen oder Hostnamen schlägt der Leck-Scan an.

## 3. Test (Pflicht)

`tests/test_<bereich>_ui_port.py` mit dem Vertragstest und euren eigenen Fällen:

```python
import unittest
from ui_port_area_check import AreaContract
from test_ui_port_s2_facade import fake_core


class TestBbsUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port'
    AREA = 'bbs'
    SAMPLE_ARGS = {'name': 'TEST.7PL', 'to_call': 'MD2ABC', 'paths': []}

    def make_core(self):
        core = fake_core()
        core.get_bbs = lambda: FakeBbs()        # what the handlers read
        return core
```

- Der Vertragstest prüft Namen, Docstrings, Rollen, local_only und Argumenttypen.
- Er prüft auch, dass jede Abfrage mit den Beispielwerten plain data liefert und unverändert über den JSON-Draht kommt.
- Unter admin darf nichts Geheimes darin sein.
- Eigene Fälle: Grenzen, `JobFailed`-Texte und Rollen. Mit `LocalClient(core)` und `core.ui_jobs.run_fast()` laufen Befehle im Test, Vorbild ist `tests/test_ui_port_s2_order3.py`.
- Wie ein Fern-Client es sieht, zeigt der `RoundTripClient` der Testwache (`tests/ui_port_roundtrip.py`).
- Der Roundtrip-Vertragstest der Testwache nimmt eure `SAMPLE_ARGS` und `make_core()` aus dem AreaContract-Test. Seine Datei (`tests/test_ui_port_roundtrip_contract.py`) ändert ihr nicht; ein Bereichsmodul ohne AreaContract-Test macht ihn rot.

## 4. Ablauf

1. Bereich, Namen und Rollen kurz an DEV-Core (Post). Neue Ereignisse trägt DEV-Core ein.
2. Modul, Eintrag in `areas.py` und Test in einem Commit auf eurem Zweig. Kopf an die Koordination; DEV-Core prüft.
3. Netz-Freigaben später gesammelt bei DEV-Security.
