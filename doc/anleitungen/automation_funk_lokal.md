# Automation – was geht über Funk, was nur lokal

Stand R42. Gilt für die eigenen Regeln (Planer, Reiter „Regeln“) und für die eingebauten GPIO-Alarmregeln.

## Kurz

Regeln anlegen, ändern, löschen und einschalten geht nur am PoPT-Rechner. Von außen kann der Sysop nach SYS
nur Regeln mit dem Auslöser CLI auslösen (RULE FIRE). Das System-Web zeigt die Regeln nur an. Die Fernwartung
(PRP-Admin) und das BBS-Web erreichen die Regeln gar nicht.

## Über Funk (CLI, Connect)

| Was | Bedingung |
|---|---|
| `RULE` – Liste der Regeln mit Auslöser CLI | nur nach SYS; die Liste zeigt Befehl, Name und ob die Regel sendet, keine Texte |
| `RULE FIRE <Befehl>` – Regel auslösen | nur nach SYS; nur eigene, eingeschaltete, nicht importierte Regeln; Funk-Aktionen bleiben hinter der Sendebremse; jedes Auslösen steht im Security-Audit |
| Fernsperre an | weder RULE noch RULE FIRE, auch nicht mit SYS |

Über Funk lässt sich keine Regel anlegen, ändern, ein- oder ausschalten. SYS ist eine Anmeldung, keine
Verschlüsselung: Wer mithört, liest den Befehl mit, kann ihn ohne eigenes SYS aber nicht wiederholen.

## Im Netz

- **System-Web** (Stufe A, nur 127.0.0.1): Bereich „Regeln“ zum Ansehen – Name, an/aus, importiert,
  eingebaut, sendet, Kurztext, abgelehnte Regeln mit Grund. Keine Aktionstexte, Ziele oder Bakenschlüssel.
  Der Kurztext nennt den Auslöser, also auch den Befehl einer CLI-Regel.
- **MQTT**: Eine Regel mit Auslöser MQTT darf nur senden, wenn sie das ausdrücklich erlaubt („MQTT darf
  funken“); sonst lehnt PoPT sie ab. Im Regel-Editor gibt es dafür in R42 kein Feld, eine sendende MQTT-Regel
  kommt also nur über eine Konfigurationsdatei – und damit als „importiert“ und ausgeschaltet.
- **Fernwartung (PRP-Admin)**: Die Regeln sind „nur lokal“; ein Fern-SET darauf wird abgelehnt.
  Hinweis: Baken selbst (Text, Port, Ziel) darf die Fernwartung ändern. Eine Regel, die eine Bake sendet,
  sendet dann den geänderten Text – nicht öfter, denn die Sendebremse gilt weiter.

## Import (fremde Konfiguration, altes Backup)

- Jede Regel kommt ausgeschaltet und als „importiert“ markiert. Regeln mit GPIO-Aktion werden nie übernommen,
  eine Bake auf einem unbekannten Port lehnt die Regel ab.
- Eine importierte Regel läuft nie – auch nicht über RULE FIRE –, bis der Sysop sie im Reiter „Regeln“ mit
  „Einschalten“ einschaltet. Vorher zeigt PoPT, was sie tut (Auslöser, Ports, Ziele, Texte, Sendebremse).
- Ändern hebt die Markierung nicht auf.

## Nur lokal (Planer › Reiter „Regeln“)

- Regeln anlegen, bearbeiten, löschen, ein- und ausschalten; importierte Regeln einschalten.
- Sendebremse einer Regel (Mindestabstand ab 10 s, 1 bis 60 je Stunde; Regeln von außen ab 60 s) und die
  Haltezeit für Sysop-Meldungen.
- GPIO-Aktionen und die eingebauten GPIO-Alarmregeln (aus den GPIO-Einstellungen, im Planer nur ansehen).

## Was sendet auf Funk

Nur Bake, APRS-Bake und AutoMail (die Mail geht mit dem Forward hinaus). Für sie gilt immer die Sendebremse: je Aktion höchstens alle 600 s, je Regel
6-mal, alle Regeln zusammen 20-mal pro Stunde, auch über einen Neustart. Abschalten lässt sie sich nicht.
Ist der Port ausgefallen – bei einer Bake auch, wenn er den Frame nicht annimmt –, wird nichts gesendet,
nichts nachgeholt und nichts gezählt. Alle anderen Aktionen (GPIO, Variable, Sysop-Meldung, Textvariante, DX-Modus) wirken nur lokal.

---

# Automation – what works over the air, what only locally

As of R42. Applies to own rules (planner, tab "Rules") and to the built-in GPIO alarm rules.

## In short

Creating, changing, deleting and switching on rules works only at the PoPT computer. From outside, the sysop
can only fire rules with the trigger CLI, after SYS (RULE FIRE). The System-Web only shows the rules. Remote
maintenance (PRP admin) and the BBS-Web cannot reach them at all.

## Over the air (CLI, connect)

| What | Condition |
|---|---|
| `RULE` – list of rules with trigger CLI | only after SYS; shows command, name and whether the rule sends, no texts |
| `RULE FIRE <command>` – fire a rule | only after SYS; only own, switched-on rules that are not imported; radio actions stay behind the send brake; each firing is in the security audit |
| Remote lock on | neither RULE nor RULE FIRE, not even with SYS |

No rule can be created, changed, switched on or off over the air. SYS is a login, not encryption: a listener
reads the command, but cannot repeat it without a SYS of their own.

## On the network

- **System-Web** (stage A, 127.0.0.1 only): area "Rules", view only – name, on/off, imported, built in,
  sends, short text, refused rules with the reason. No action texts, targets or beacon keys. The short text
  names the trigger, so also the command of a CLI rule.
- **MQTT**: a rule with trigger MQTT may only send when it allows it explicitly ("MQTT may transmit"); else
  PoPT refuses it. The rule editor has no field for it in R42, so a sending MQTT rule only comes from a config
  file – and so in as "imported" and switched off.
- **Remote maintenance (PRP admin)**: rules are "local only"; a remote SET on them is refused.
  Note: the beacons themselves (text, port, destination) may be changed remotely. A rule that sends a beacon
  then sends the changed text – not more often, the send brake still applies.

## Import (foreign configuration, old backup)

- Every rule comes in switched off and marked "imported". Rules with a GPIO action are never taken; a beacon on
  an unknown port refuses the rule.
- An imported rule never runs – not by RULE FIRE either – until the sysop switches it on in the tab "Rules"
  with "Switch on". Before that, PoPT shows what it does (trigger, ports, targets, texts, send brake).
- Changing it does not remove the mark.

## Only locally (planner › tab "Rules")

- Create, edit, delete, switch rules on and off; switch on imported rules.
- The send brake of a rule (minimum gap from 10 s, 1 to 60 per hour; rules from outside from 60 s) and the
  hold of sysop messages.
- GPIO actions and the built-in GPIO alarm rules (from the GPIO settings, view only in the planner).

## What transmits on the air

Only beacon, APRS beacon and AutoMail (the mail goes out with the forward). The send brake always applies to them: per action at most every 600 s,
6 times per rule, 20 times for all rules per hour, also over a restart. It cannot be switched off. If the port
is down – for a beacon also when it does not take the frame –, nothing is sent, nothing is sent later and
nothing is counted. All other
actions (GPIO, variable, sysop message, text variant, DX mode) act only locally.
