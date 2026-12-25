# PoPT APRS: sending bulletins and announcements (spec, not built yet)

| | |
|---|---|
| Status | spec only, decided (N162 (3) and N163, user decisions 25.12. via coordination; DEV-APRS). Nothing of it is built; building it is a later order |
| Version | – (standard APRS, no PoPT-own format on the wire) |
| Owner | DEV-APRS |
| Code (today, receive side) | `ax25aprs/aprs_sms.py` (`_bulletin_rx`), `ax25aprs/aprs_msg_store.py` (`BULLETIN_FORMATS`, `bulletin_id`, `bln_groups`, `bulletin_wanted`, `upsert_bulletin`, `clean_tx_path`, `msg_default_path`) |
| Layer | AX.25 UI frames, PID 0xF0, APRS message format (RF); APRS-IS line (optional) |
| Reference | APRS Protocol Reference 1.0.1, chapter 14 (messages, bulletins and announcements) |

## Kurzfassung (Deutsch)

PoPT empfängt Bulletins und Ankündigungen schon (Anschlagbrett im Nachrichtenfenster). Künftig soll der Sysop auch
eigene senden können: allgemeine Bulletins (`BLN0`–`BLN9`), Ankündigungen (`BLNA`–`BLNZ`) und Gruppen-Bulletins
(`BLN<n><Gruppe>`). Ab Werk ist das aus. Gesendet wird nur, was der Sysop selbst angelegt und eingeschaltet hat,
nur mit eigenem Rufzeichen, nur auf den gewählten Ports, in festen, gebremsten Abständen und nur für eine begrenzte
Zeit. Ohne Bestätigung (kein Ack, keine Nachrichtennummer), wie es APRS vorsieht. Nichts wird verschlüsselt.

## 1. Purpose and scope

- Own bulletins and announcements for a local net or club (for example net times, a meeting, a digi outage).
- In scope: a list of own bulletin lines, their schedule, sending over RF and/or APRS-IS, a settings page.
- Out of scope: relaying or re-sending bulletins of other stations (the digi and IGate rules stay as they are);
  automatic bulletins from other PoPT parts (BBS, WX, alarms) – each would need its own user decision.

## 2. Frame format (standard, APRS 1.0.1 ch. 14)

```
MD1XYZ-1>APZPOP,WIDE1-1::BLN1     :Net tonight 20:00 on 438.000
MD1XYZ-1>APZPOP,WIDE1-1::BLNA     :Meeting 2027-01-10 at the club
MD1XYZ-1>APZPOP,WIDE1-1::BLN2CLUB :Digi MD2ABC off until Friday
```

- Addressee field exactly 9 characters, padded with spaces: `BLN` + id + (group) .
  - general bulletin: id `0`–`9`; announcement: id `A`–`Z`; group bulletin: id `0`–`9` plus a group name of
    1–5 letters/digits (same rule as the receive side, `BLN_GROUP_MAX`).
- Text: printable ASCII except `|`, `~` and `{`, at most 67 characters. No message number (`{nn}`), so no ack and no
  retry. Line breaks in the text become spaces (as in N162 (5) for beacon texts); longer text is refused in the
  settings, never cut silently.
- Source: an own station call (`ais_call` or a call of the own station list); `NOCALL` or an invalid call sends
  nothing. Tocall `APZPOP` like all own APRS packets.
- Path: per port the message path (`msg_default_path`, cleaned with `clean_tx_path`); APRS-IS: no path,
  `TCPIP*` as today for own APRS-IS packets.
- A new text with the same id replaces the old one at the receivers; PoPT sends the current text only.

## 3. Schedule (sending behaviour)

| | general / group bulletin | announcement |
|---|---|---|
| interval, factory | every 30 min | every 60 min |
| interval, limits | 10 – 240 min | 30 – 1440 min |
| send for, factory | 4 h after "start" | 2 days after "start" |
| send for, limits | 1 h – 24 h | 1 h – 4 days |

- APRS 1.0.1 asks for bulletins "a few times an hour for a few hours" and announcements less often "for a few
  days"; the values above follow that (decided, section 7).
- At most 10 own lines active at a time. Between two own bulletin frames on one port at least 10 s (no burst after
  a start or a restart). After the "send for" time a line stops by itself and stays in the list (inactive).
- The first frame goes out right after "start" (sysop action), then by interval. A restart of PoPT continues an
  active line with its next due time (stored in the runtime store), it does not send everything at once.
- The global beacon switch (N162 (1)) and the APRS send lock stop bulletin sending like beacons.

## 4. Settings and core interface

- Config area `aprs_ais`, new keys (factory values): `aprs_bln_tx_active = False` (master switch),
  `aprs_bln_tx = []` with lines `{'id': '1', 'group': '', 'text': '', 'ports': [], 'inet': False,
  'interval_min': 30, 'duration_min': 240, 'active': False}`. Runtime (`aprs_runtime`): `started`, `last_tx`
  per line.
- Core interface (S2): query `aprs.bln_tx_list`; commands `aprs.bln_tx_set` (whole list, checked in the core:
  id, group, text, limits, ports), `aprs.bln_tx_start` / `aprs.bln_tx_stop` (one line). Role `operator`,
  `local_only`.
- GUI: a page "Bulletins (senden)" in the APRS settings (DEV-Config/DEV-GUI decide the place; no scroll bar, no
  sub-tab without asking). Shows per line: id, group, text with a 67-character counter, ports, interval, time left.
- Own sent bulletins go into the bulletin board as "own" (not as new/unread, no sound).

## 5. Safety

- Default off on two levels (master switch and per line). Nothing is sent from text that came over the air or
  APRS-IS.
- No retry, no ack, no message number: one bulletin line costs at most `duration / interval + 1` frames per port.
- APRS-IS only when the APRS-IS login is verified (passcode set) and `inet` is set for the line.
- Tests only with fakes and the test net, never against the real APRS-IS or over the air.

## 6. Tests (when built)

- Frame builder: addressee padding, ids, group names, text check (67 characters, forbidden characters, line
  breaks to spaces), refused input.
- Scheduler with a fake clock: first frame at start, interval, stop after the duration, 10 s gap per port, restart
  continues, global beacon switch and send lock stop it.
- Facade: `aprs.bln_tx_set` checks in the core; `aprs.bln_tx_list` round trip; role/local_only.
- Counter-check: master switch off or `NOCALL` → no frame.

## 7. Decided (user, N163, 25.12. via coordination)

All three proposals hold:

1. Factory intervals and durations as in section 3 (bulletin every 30 min for 4 h, announcement every 60 min
   for 2 days; limits as in the table).
2. APRS-IS is allowed per line, factory off (`inet = False`).
3. Group names are free (1–5 letters/digits), not limited to the groups the station receives.

Building it is a later, separate order.
