# Dire Wolf: zweiter Funkkanal mit eigener direwolf.conf

Stand R42. Wenn PoPT die direwolf.conf selbst schreibt, richtet es genau einen Funkkanal ein, den Kanal 0.
Für ein zweites Funkgerät an derselben Stereo-Soundkarte brauchst du eine eigene direwolf.conf. Der Bau in PoPT
ist für eine spätere Version geplant.

## Was Dire Wolf dafür braucht

In der Beispiel-direwolf.conf, die mit Dire Wolf ausgeliefert wird, steht:

- `ACHANNELS 2` schaltet die Soundkarte auf Stereo; die erste Soundkarte hat dann die Funkkanäle 0 und 1.
- Nach `CHANNEL 1` folgen MYCALL, MODEM, PTT usw. für den zweiten Kanal, genau wie nach `CHANNEL 0` für den
  ersten.

Jeder Kanal hat also sein eigenes Rufzeichen, sein eigenes Modem und seine eigene PTT-Leitung.

## Beispiel

Die Werte sind Beispiele: Soundkarte, Rufzeichen, Geräte und den TCP-Port setzt du auf deine eigenen.

```
ADEVICE plughw:1,0
ACHANNELS 2

CHANNEL 0
MYCALL MD1ABC
MODEM 1200
PTT /dev/ttyUSB0 RTS

CHANNEL 1
MYCALL MD1ABC-1
MODEM 9600
PTT /dev/ttyUSB1 RTS

KISSPORT 10094
AGWPORT 0
```

Kein `PBEACON`, `DIGIPEAT` oder `IGSERVER`: Baken, Digipeater und IGate macht PoPT. Stehen diese Zeilen trotzdem
in der Datei, warnen die Port-Einstellungen davor.

## In PoPT einrichten

1. **Port für Kanal 0**: Port-Typ Direwolf, „eigene direwolf.conf“ wählen und die Datei angeben. Der TCP-Port des
   Ports ist der KISSPORT der Datei (im Beispiel 10094), der KISS-Kanal bleibt 0. Diesen Port startet und stoppt
   Dire Wolf mit (Autostart, Neustart nach Absturz wie gewohnt).
2. **Port für Kanal 1**: ein zweiter Port vom Typ KISS-TCP auf 127.0.0.1 und denselben TCP-Port (10094). In
   seinen KISS-Einstellungen den KISS-Kanal auf 1 stellen. Dieser Port startet kein eigenes Dire Wolf; er
   verbindet sich mit dem Dire Wolf des ersten Ports. Läuft Dire Wolf noch nicht, versucht er es wie jeder
   KISS-TCP-Port nach einer Wartezeit erneut (Werkseinstellung „Gerät neu öffnen“ an).

Der KISS-Kanal eines Ports wählt den Funkkanal in Dire Wolf. Hat die direwolf.conf mehr als einen Funkkanal,
nennen die Port-Einstellungen sie („direwolf.conf hat die Funkkanäle 0, 1 …“). Steht ein Port auf einem
KISS-Kanal, den die Datei nicht hat, schreibt PoPT beim Start des Ports eine Warnung ins Log: Dire Wolf würde
seine Frames nie senden.

## Grenzen

- PoPT ändert eine eigene direwolf.conf nie. Rufzeichen, Modem und PTT des zweiten Kanals stellst du in der Datei
  ein, nicht in PoPT.
- Mehr als zwei Kanäle (zweite Soundkarte, `ADEVICE1`) gehen genauso: Funkkanal 2 und 3 gehören zur zweiten
  Soundkarte. Für jeden Kanal brauchst du einen eigenen Port mit dem passenden KISS-Kanal.
