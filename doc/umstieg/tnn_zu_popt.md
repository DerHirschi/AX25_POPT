# Umstieg: TNN-Knoten → PoPT-Knoten (Entwurf)

Ein TheNetNode-Knoten (TNN) wird durch PoPT ersetzt. Ausführliche Einzelschritte (Dire Wolf,
TNB-Import, Texte, Converse) stehen in `doc/umstieg/umstieg_tnn_bbs_popt.md`; diese Anleitung ist der kurze,
allgemeine Weg ohne zusätzliche Mailbox.

| Beispiel | Bedeutung |
|---|---|
| MD1NOD, Alias NOD | der Knoten (bisher TNN, künftig PoPT) |
| MD1NOD-10 | Converse-Station (bei TNN: ConvSSID 10) |
| MD2ABC, MD3DEF | Nachbarknoten über AXIP |
| MD4GHI | Nachbar über Funk |
| 192.0.2.10 | der Rechner mit PoPT |
| 198.51.100.20, 203.0.113.30 | Nachbarn im Internet |
| 10093 | KISS-TCP-Port von Dire Wolf |
| 10094 | AXIP-Port (UDP) |
| 10095 | Telnet-Port |

Grundsatz: Alles vorbereiten und prüfen, solange TNN noch läuft. TNN wird erst abgeschaltet, wenn der
PoPT-Knoten eingerichtet ist, und bleibt für den Rückweg unverändert liegen.

---

## 1. Sicherung

- Das ganze TNN-Verzeichnis (mindestens `tnn.ini`, die Startdatei `tnn179.tnb` o. ä., `ctext.*`,
  `textcmd/`, `msg/`, `profil.tab`, eigene Skripte).
- Die Startumgebung: Startskript (tmux/systemd), Kernel-AX.25 (`axports`, kissattach-Aufrufe), Crontab.
- Alles an einem zweiten Ort ablegen.

Passwörter werden nicht übertragen, sondern in PoPT neu gesetzt.

## 2. PoPT einrichten

Ohne Bildschirm, PoPT gestoppt (jeder Aufruf erledigt ein Werkzeug und endet):
```
python3 PoPT.py --setup --call MD1NOD --cli NODE --name ... --locator ... --qth ... --lang de \
                --add-port AXIP,0.0.0.0,10094                     # Port 0
python3 PoPT.py --set-password MD1NOD --for prp --password-stdin    # PRP-Login (nur als Hash)
python3 PoPT.py --set-password MD1NOD --for sys --password-stdin    # SYS-Login (getrennt, N169)
python3 PoPT.py --add-port KISSTCP,127.0.0.1,10093                  # Port 1: Funk über Dire Wolf
```
Mit GUI: Menüleiste › Assistenten › Einrichtung & Assistenten … (Port-Assistent u. a.). Als Dienst:
`doc/Scripts/popt.service` (Kopf der Datei: Installation nach `/opt/popt`, eigener Benutzer).

## 3. Ports

- **Funk über Dire Wolf (KISS-TCP):** Dire Wolf nur auf `127.0.0.1` und mit `KISSPORT 0` vor dem
  eigenen KISS-Port, kein Digipeater/Bake/IGate in Dire Wolf. Oder Porttyp DIREWOLF: PoPT startet und
  überwacht Dire Wolf selbst. Einzelheiten: `doc/umstieg/umstieg_tnn_bbs_popt.md`, Abschnitt 3.
- **AXIP:** UDP 10094; die Adressen der Nachbarn (z. B. MD2ABC → 198.51.100.20 Port 10094) kommen aus
  dem TNB-Import (Abschnitt 4) oder werden aus empfangenen Frames gelernt.
- **Firewall:** nach außen nur AXIP (UDP 10094), Telnet (TCP 10095) falls gewünscht und bewusst
  angebotene Dienste. Der KISS-Port 10093 nie.
- Bei TNN auf Kernel-AX.25: PoPT kann auch den Porttyp AX25-Kernel nutzen (Rechte siehe
  `doc/Scripts/popt.service`).

## 4. TNB-Import

```
python3 -m core.routing.tnb_import /pfad/zur/kopie/tnn179.tnb 0=1 5=0
```
(TNN-Port 0 = PoPT-Port 1, TNN-Port 5 = PoPT-Port 0). Der Import speichert **nichts**: Er zeigt je Zeile
`+` (wird abgebildet), `!` (von Hand übernehmen), `-` (ohne Wirkung), `E` (Fehler) und am Ende die Liste
„Bitte von Hand übernehmen“, geordnet nach Fenster und Feld. Die Liste abarbeiten, danach die
Routing-Prüfung ansehen.

Vorher klären, ob Funktionen gebraucht werden, die PoPT nicht hat (IPCONV, TOP, PACSAT, GRAPH, TRACE,
DXCLUSTER als Befehl, TNN-`C!`); Liste und Ersatz: `doc/umstieg/umstieg_tnn_bbs_popt.md`, Abschnitt 4.

## 5. Texte und Converse

- C-Text je Port: Einstellungen › Station › MD1NOD › Reiter „Textvarianten“ (je `ctext.N` eine Variante,
  je Port wählen; „anhängen“ wie bei TNN).
- INFO: Info-/Langinfo-Text der Station.
- Converse: eigene Station MD1NOD-10 mit CLI-Typ CONV; Host-Links unter Einstellungen › Converse
  (Hostname aus der TNB, zuletzt „Host-Links einschalten“). Spitznamen aus `profil.tab` setzen die Nutzer
  mit `/nick` neu.

## 6. Umschalten

1. Nachbarn informieren (Zeitpunkt, ab wann die neue Adresse 192.0.2.10 gilt, falls sie sich ändert).
2. TNN beenden; Funkgerät/Soundkarte freigeben.
3. PoPT starten (Dienst: `sudo systemctl start popt`).
4. Prüfliste (Abschnitt 7) durchgehen. Nachbarn mit fester Route auf die neue Adresse umstellen lassen.

## 7. Prüfliste

**Ports**
- [ ] Alle Ports laufen; Funkport: eigene Aussendung im Monitor, Gegenstation hört sie.
- [ ] AXIP: Frames der Nachbarn in der MH-Liste.
- [ ] Telnet: Login von außen klappt.
- [ ] Von außen ist nur offen, was offen sein soll (KISS-Port 10093 nicht).

**Links**
- [ ] Routing-Fenster: MD2ABC, MD3DEF, MD4GHI mit Qualität und Laufzeit.
- [ ] Routing-Prüfung ohne Warnung (Node-Station an jedem Port mit Links).
- [ ] Connect an MD1NOD und an den Alias NOD von einem Nachbarn aus.

**Texte, Converse, Baken**
- [ ] C-Text je Port wie bei TNN.
- [ ] Connect an MD1NOD-10 führt ins Converse; `/cstat` zeigt die Host-Links.
- [ ] Text- und Status-Bake auf den gewünschten Ports, keine doppelten (Dire Wolf bakt nicht).

## 8. Rückweg

Vorher festlegen und einmal üben:
1. PoPT beenden (`sudo systemctl stop popt`, Autostart aus: `sudo systemctl disable popt`).
2. Dire Wolf beenden, wenn TNN das Funkgerät selbst braucht.
3. TNN mit unveränderter Startdatei und Startumgebung aus der Sicherung (Abschnitt 1) starten.
4. Nachbarn informieren, dass der alte Weg wieder gilt.

PoPT kann eingerichtet liegen bleiben; ein zweiter Versuch beginnt bei Abschnitt 6. TNN-Autostart erst
dauerhaft abschalten, wenn PoPT einige Tage stabil läuft; die Sicherungen behalten.
