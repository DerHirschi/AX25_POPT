# PoPT network exchange between BBS (NETX) – PRIO 127, 129, 122

| | |
|---|---|
| Status | **draft, nothing built; read by DEV-Security (SECURITY>PLAN-PROTOKOLL-1: 2 MUSS, 7 SOLL, 3 KANN, all taken in; facade released under conditions, 6.4; SECURITY>PLAN-PROTOKOLL-2: ready to build); reading of DEV-Testwache (`DEV-Testwache/berichte/BBS_NETX_10_LESUNG.md`, on e80e2b78f) taken in: A1/A2 were already in, B1–B7 and C added (R75, 2026-12-28).** All three PRIOs are built **before the release** (user). Decisions are marked **[N1]** … **[N12]** (section 11): N2–N5, N7, N9–N12 decided by the coordination, N1, N6, N8 by the user (all 2026-12-28). Build in the order of N12, starting with 127 a: DEV-BBS (NETX, FWDNEG, WP, report intake), DEV-UserDB (UDS1 by mail, fields `G`/`A`), DEV-Core (route audit, network picture), DEV-GUI (BBS window PRIO 120), DEV-Security (review before the build), DEV-Testwache (section 10) |
| Version | NETX format version 1 (`fmt=POPT-NETX/1`); additions to POPT-STATUS/1 (minor, old readers ignore them), UDS1 (two field codes appended), FWDNEG version 1 (one optional keyword) |
| Owner | DEV-BBS (NETX, transport, FWDNEG, report intake); DEV-UserDB (UDS1 part, rank rule); DEV-Core (route audit, `core/netgraph`) |
| Code (planned) | `bbs/bbs_service_mail.py` (intake of mail to the service addresses `NETX`, `WP`), `bbs/bbs_netx.py` (block build/parse, no Tk, no network), `bbs/bbs_netx_job.py` (intervals, cursors), `core/netrep/` (store of reports, `netrep.*` facade), `UserDB/sync/mail.py` (UDS1 by mail), `bbs/bbs_wp_out.py` (FBB WP updates); changes in `core/notify/status_report.py`, `status_block.py`, `bbs/bbs_fwdneg*.py`, `ax25/ax25_ft/ft_udb.py`, `core/route_audit/rules.py` |
| Layer | BBS mail (PN), carried by the normal forward (FBB B1/B2 compression on every hop). No own PID, no own port, no own connection. Exception: FWDNEG (own connection, `bbs_fwdneg.md`) and `UDB GET` (existing connection, `userdb_sync.md` 3.3) |
| Tests | planned, section 10; large tables with inflated pseudo data (PRIO 147) |

Example calls: MD1BBS (own box), MD2BBS and MD3BBS (PoPT partners), MD4FBB (FBB partner), MD5NOD (node without home BBS), MD6USR (user). Addresses from RFC 5737 only (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24), host names under `example.net`.

## Kurzfassung (Deutsch)

- **Stand:** Entwurf, nichts gebaut. Alle drei PRIOs kommen **vor dem Release**. Die Koordination hat N2–N5, N7 und N9–N12 entschieden. Der Nutzer hat am 28.12. entschieden:
  - **N1:** nur per PN-Mail `NETX@`, keine direkte Verbindung, kein PRP-Weg.
  - **N6:** Automodus Stufe 2 kommt vor dem Release, ab Werk 0, mit Rückfrage beim Umschalten.
  - **N8:** `G` nur für Infrastruktur: Nodes, BBS, Digis, APRS-IGates und APRS-Digis; keine Sysop-Stationen, keine Nutzer.
- **Ein Weg für drei Wünsche:** PoPT-Boxen tauschen Netzdaten **per PN-Mail** über den normalen Forward aus, nicht über eine eigene Verbindung. Das spart AX.25: Die Mail reist komprimiert (B1/B2) mit dem übrigen Forward, ohne eigenen Connect.
- **NETX-Block** (wie der Block des Monatsberichts, `key=value`, 64 Zeichen, CRC): Arten `routes` (FWD-Wege nach Box/Region), `links` (eigene Nachbarn: BBS, Node, Digi) und `ask` (einmalige Anfrage). Absender `NETX@<eigene Box>`, Empfänger `NETX@<Partner>`, nur an Boxen, die sich zuletzt mit der PoPT-SID gemeldet haben.
- **PRIO 127:** (a) FWDNEG wird durchgängig: Auslösen im BBS-Fenster, Status je Lauf, Protokoll der Zeilen ohne Geheimnisse, Entwürfe überleben einen Neustart, B nennt nach `NEG ACCEPT` seine H-Adresse (`NEG BADDR`, alte A ignorieren es). (b) Regelmäßiger Austausch `routes`/`links` (und auf Wunsch User-DB) mit PoPT-Partnern, wöchentlich oder monatlich, ab Werk aus.
- **PRIO 129:** (a) Empfangene POPTST-Berichte werden mit `parse_block` gelesen und gespeichert (je Station und Zeitraum, mit Grenzen), nur als „gemeldet von …“, nie über eigene Beobachtungen. (b) Neue Schlüssel `fr.<i>` (FWD-Wege) im Bericht, Positivliste geändert (Security). (e) Wahlweise wöchentlich, BID `PW<JJWW><Call>` (12 Zeichen). (c) Lagebild und neue Vorschlagsregel B11. (d) Automodus in Stufen, ab Werk aus, mit harten Grenzen, Rücknahme und Audit.
- **WP (S1/T1, R79, Nutzer 28.12.):** Dienst-Mails an `NETX@`/`WP@` der eigenen Box nur aus der Forward-Sitzung eines Partners, in einem verborgenen Dienstordner (Dateien, 7 Tage). WP rein mit neuem Parser: PN von Partnern Rang `W`, WP-Bulletins Rang `B`, nie beantwortet. Heimat-BBS per WP erst nach zwei Ursprüngen. WP raus je Partner Aus/Ein/Auto, ab Werk Aus, 100 Zeilen, 1x am Tag (3.9). Alte Einstellungen bleiben gültig (K1, `bbs_forward.md` 3.23).
- **PRIO 122:** `UDB GET` nur noch über Telnet und AXIP (Telnet über IP über AX.25 ist Telnet). Per Mail: FBB-Partner bekommen Standard-WP-Zeilen (`/U`) an `WP@<Box>`, PoPT-Partner ein UDS1-Delta im NETX-Umschlag mit Locator, Typ, zuletzt gehört (`G`) und, nur mit Freigabe der Station selbst, ihrer AXIP-Adresse (`A`). Private Einträge nie.
- **Lesung Security (SECURITY>PLAN-PROTOKOLL-1) eingearbeitet:**
  - Herkunft: unterste R:-Zeile und From-H-Adresse; nur per Forward von einem Partner, nie lokal eingeliefert.
  - `seq` und Rate zählen nur angenommene Läufe; Fälschungen von unsignierten Absendern sperren nichts.
  - Infrastruktur nur aus eigener Quelle.
  - `A` als genau eine Ausnahme von `mask_ips`, unter `ADDR_KEY` gespeichert.
  - HMAC mit dem Präfix `POPT-NETX/1`.
  - Dienstordner für Nutzer unsichtbar.
  - PN bei `NO auth` einmal am Tag.
  - `NEG BADDR` geprüft.
  - Fassade auch für die Fern-GUI freigegeben.
- **Sicherheit:** nur Rufzeichen, keine IP außer `A` mit Opt-in; nichts wird ausgeführt; HMAC mit dem UDS1-Schlüssel des Partners, wenn gesetzt; ohne Schlüssel nur „von der Station angegeben“. Alles ab Werk aus, nichts ohne Klick, außer dem Automodus, den der Sysop ausdrücklich einschaltet.

## 1. Purpose

1. **PRIO 127 (a): make FWDNEG usable end to end.** Today (R74) the button sits in a dialog of the partner tab; after "connecting" the sysop sees nothing until a draft appears; a failure is only in the BBS log; drafts are lost at a restart; after `NEG ACCEPT` side A does not learn the H address of B. Section 3.1 closes these gaps without a new protocol version.
2. **PRIO 127 (b): regular exchange** of forward routes and links (and, if wanted, user DB data, PRIO 122) between PoPT BBS, weekly or monthly (daily since R83, KOORDINATION>BBS-302). Control and monitoring in the BBS window (PRIO 120 e).
3. **PRIO 129: read the reports of other PoPT stations.** `core/notify/status_block.parse_block()` exists but is never called. Received POPTST reports and NETX blocks become one store of *reported* network data. From it come the network picture (section 3.5), better route suggestions (rule B11) and, as the last stage, an automatic mode with hard limits.
4. **PRIO 122: user DB sync that spares AX.25.** `UDB GET` (the whole public user DB as a file, up to 64 KiB) is no longer offered on pure AX.25. By mail, FBB partners get standard WP lines; PoPT partners get a UDS1 delta.

Not the purpose: a new routing protocol, remote control of another box, any automatic change of a partner without the switches of section 3.6, any IP address in the network except the opt-in field `A`.

## 2. Format

### 2.1 Transport: service mail

- A NETX message is one **private mail (PN)**: from `NETX@<own H address>` to `NETX@<H address of the partner>`, subject `NETX <kind> <seq36>`, BID `N<seq:4><part:1><base call:6>` (12 characters at most, like the BID of the monthly report): `seq` upper case and left-padded with `0` to 4 characters, `part` the digit 1–8 (1 for a run of one part), so every part has its own BID and the forward dupe check never drops parts 2–8 (TESTWACHE B4). Example: run `1k2`, part 2 of MD2BBS → `N01K22MD2BBS`. It travels with the normal forward of both boxes, so every hop may compress it (B1/B2).
- **Only to PoPT boxes:** a NETX mail goes only to a partner whose last forward session (either direction) showed the PoPT SID `[PoPTBOX-…$]` (`bbs_forward.md` 2.1), and only when its software and version are in the list `NETX_SOFTWARE` (2.1.1). A FBB box would store `NETX@` as mail for an unknown user; therefore never to a box of unknown kind. **[N1]**
- **Intake** (`bbs/bbs_service_mail.py`): a PN addressed to the own box with the user `NETX` is not put into a mailbox. It is handed to the reader (2.3) and then kept 7 days in a hidden service folder (for diagnosis in the BBS window), then deleted. **Only mails that came in by forward from a configured partner** count (SECURITY>PLAN-PROTOKOLL-1 MUSS 1 a); a mail to `NETX` or `WP` handed in locally (BOX `S`, SMTP, webmail, NNTP `POST`, PMS) never reaches the reader and is refused at hand-in with the answer of an unknown user. The origin box is never the own box. The service folder is invisible to users: not in `L`/`R`/`LM`, POP3, NNTP, webmail, search or the bulletin list (SOLL 5, test). The same intake handles `WP` (FBB WP updates in, PRIO 120 d/f, today `extract_wp_data` is never called) and stays open for later service users. A PN to `NETX` of a box that has NETX off is dropped with one log line a day per sender, no answer. The exact rules of the intake (where it hooks, what is kept, the PoPT mark per partner) are in 3.9.1 (S1, R79).
- A mail through a foreign box (FBB between two PoPT boxes) is fine: the body is plain 7-bit ASCII, lines ≤ 64 characters.

### 2.1.1 Other software (KOORDINATION>BBS-265)

Which software speaks NETX is one fixed list in the code, `bbs/bbs_netx_software.py`:

    NETX_SOFTWARE = {'POPTBOX': {'netx': (2, 127, 99),    # software name of the SID -> per feature the first
                                 'wp': (2, 127, 101)}}    # version with its reader (wp: the joined mail, 3.2.3)

- The software name and the version come from the partner's SID of its last forward session (`bbs_forward.md`
  2.1): `[<software>-<version>-<flags>$]`, for example `[POPTBOX-2.127.99-AB1FHMRX$]` gives `POPTBOX` and
  2.127.99. The name is compared in upper case; the version part by part as numbers (a part that is no number
  counts 0).
- Features: `netx` (the block reader of 2.3) and `wp` (the WP lines before the block, 3.2.3). A software without
  `wp` gets WP and NETX in two mails; a bare version tuple in the list means `netx` only.
- Every sender asks only `netx_capable(software, version[, feature])` (or `partner_capable(sid, call[, feature])`):
  the NETX sender
  (`_netx_partners`) and the state view (`netx_state`: `capable`, `sid_known`). No other place keeps a version.
- A partner not in the list, under its version, or without a SID yet gets no NETX part, whatever `netx` says;
  WP out (FBB `/U` lines) does not depend on it (2.1, BBS-265 1). The GUI lets a sysop switch `netx` on before the
  first contact, with the note that it works only once the partner speaks NETX.
- **Adding a software:** one line in `NETX_SOFTWARE`, its SID name and the first version whose reader takes
  `POPT-NETX/1` as in 2.2, 2.3 and 3.2.1 (block, seq, parts, signature); `wp` only when its reader takes 3.2.3. Add a test in
  `tests/test_bbs_netx_software_r82.py`. The SID is the partner's own word: a hint for what to send, never a right
  (SECURITY>BBS-94 SOLL 2).

### 2.2 The NETX block

Same rules as POPT-STATUS/1 (`doc/specs/popt_status_block.txt` 1 and 3): one `key=value` per line, keys `[a-z0-9._]` 1–24 characters, values `A-Z a-z 0-9 . # / , : + -` only, lines ≤ 64 characters, `lines` and `crc` (CRC-32 over the normalized lines) at the end. A reader of the status block can read NETX with a second BEGIN/END pair.

```
-----BEGIN POPT-NETX-----
fmt=POPT-NETX/1
call=MD2BBS
bbs=MD2BBS.#AB.DEU.EU
sw=PoPT/2.127.90
kind=routes
seq=1k2
gen=2026-12-28T03:10Z
part=1/2
r.1=MD3BBS,B,MD3BBS,1,0,42
r.2=#CD.DEU.EU,R,MD3BBS,3,2,17
r.3=MD4FBB,B,MD7NOD,2,5,3
lines=11
sig=Xq3mJw0aZ1k
crc=0B1C7E2A
-----END POPT-NETX-----
```

| Key | Value |
|---|---|
| `fmt` | `POPT-NETX/1` (first line) |
| `call` | base call of the sending box; must match the sender of the mail (2.3) |
| `bbs` | H address of the sending box |
| `sw` | `PoPT/<version>` |
| `kind` | `routes`, `links`, `udb`, `ask` |
| `seq` | number of this run: base 36, lower case digits `0-9a-z` only (upper case: damaged), 1–4 characters, so at most `zzzz` = 1 679 615; rising per sender (one counter for all kinds, so the BID stays unique); all parts of a run carry the same `seq`. A sender that reaches `zzzz` stops sending and tells the sysop (never wraps; at one run a week that is far beyond any lifetime) |
| `gen` | time of building, `YYYY-MM-DDTHH:MMZ` |
| `part` | `<i>/<n>`, missing for one part; at most 8 parts per run |
| `trunc` | `1` when rows were left out because of the limits (5.1) – a reader shows "shortened" |
| `delta` | only `routes`/`links`: the `seq` of the whole run this change update builds on (3.2.1); then the block may carry gone rows `rx.<i>=<target>` / `lx.<i>=<call>` (never without `delta`, never in another kind: `damaged`) |
| `lines` | number of lines from `fmt` up to the line before `lines` (as POPT-STATUS) |
| `sig` | optional HMAC (6.2), right after `lines`; over `fmt` … `lines` |
| `crc` | last line: CRC-32 over the normalized lines from `fmt` to the line before `crc` (so `sig`, when there, is inside the CRC). Order at the end of a block: `lines`, [`sig`], `crc` (TESTWACHE B1) |

**Kind `routes`** (127 b, also the source of `fr.<i>` in the report, 2.4) – how the sender forwards, summarized per BBS or region:

`r.<i>=<target>,<tkind>,<via>,<hops>,<age_d>,<n30>`

| Field | Meaning |
|---|---|
| `target` | BBS call or H region (`#AB.DEU.EU`, `DEU.EU`; A-Z 0-9 `#` `.`, up to 30 characters). A BBS target only when it is shown to be a BBS (forward partner or hop of an R: line, rule I); other BBS are counted under the row of their region |
| `tkind` | `B` BBS, `R` region |
| `via` | the sender's forward partner for this target (a call) |
| `hops` | BBS hops seen in the R: lines (median of 30 days) |
| `age_d` | days since the newest stored path on this way (`lastUpdate` in `fwdPaths`) |
| `n30` | stored paths on this way (`fwdPaths`, one row per path) seen in the last 30 days – **not mails**: the BBS keeps no mail count per way (built so in A3, 7a83bf315, SCHEDULER>PLAN-PROTOKOLL-1). A row needs `n30` ≥ 2 |

**Kind `links`** (127 b) – the sender's own neighbours in the infrastructure, never users:

`l.<i>=<call>,<ltype>,<medium>,<state>,<ok_pct>,<age_d>`

| Field | Meaning |
|---|---|
| `call` | BBS, node or digi call, **known as infrastructure from an own source only** (2.5 rule I); any other call is never sent |
| `ltype` | `F` forward partner, `N` NET/ROM neighbour, `D` digi in own paths |
| `medium` | `R` radio, `I` IP link, empty = not said; `I` only with the switch `netx_tell_ip_links` (default off) **[N7]** |
| `state` | `1` up / works, `0` down, empty unknown |
| `ok_pct` | forward success or link quality in percent (forward: sessions ok / runs, 30 days; NET/ROM: quality × 100 / 255) |
| `age_d` | days since last contact |

**Kind `udb`** (122): the block has no rows; after `-----END POPT-NETX-----` follows one UDS1 message `UDS1 DATA <from> <ts36> r=<to> [p=…] [s=…]` uncompressed (no `z=`, because the mail forward compresses), body as `userdb_sync.md` 2.2. The NETX block only names the run (`seq`, `part`), the UDS1 message carries its own signature with the same partner key (`userdb_sync.md` 6).

**Kind `ask`** – a one-time query: `want=routes,links,udb` (list), `since=<seq36>` optional. The answer is a normal run of the kinds asked for, at most once per sender, kind and UTC day (6.3). An `ask` is only sent on a sysop click.

### 2.3 Reading (every reader)

- Mails over 64 KiB are not looked at; a NETX block has at most 6 KiB and 200 lines, a part with UDS1 at most 6 KiB in all.
- Exactly one NETX block per mail. **Order of the checks** (SECURITY MUSS 2): patterns and field types (each field by its type: call, H address or region, number, letter – not only the general value pattern, so no host name gets into a call field), then `lines`, then `crc` (transmission damage), then the origin (next point), then `sig` (if a key is set, 6.2), and only then `seq`/`gen` (replay, stale, 6.3) and the rate. Only a run with the result `ok` stores `seq` and counts towards the rate; `damaged`, `foreign`, `signature` never do.
- **Normalizing** (for `lines`, `crc` and `sig`, exactly as POPT-STATUS 3): split at CR and/or LF, strip blanks and tabs at both ends of each line, drop empty lines, join with LF. So CR, CRLF or LF and trailing blanks added by a forward change nothing (TESTWACHE B6).
- `mask_ips` (`core/notify/targets.py`) masks IP literals only; an H address such as `MD2BBS.#AB.DEU.EU` is no hit (checked on R74). The host-name check is the typed field check above, not `mask_ips` (TESTWACHE B5).
- **Origin:** `call` must equal (1) the first label of the H address of the From (the From user is `NETX`), (2) the BBS of the **lowest** R: line (the origin; the top R: line is the last hop, which may be a foreign box) and (3) must not be the own box. The mail must have come by forward from a configured partner (2.1). Otherwise: dropped as `foreign` (log line, throttled).
- Unknown keys and unknown kinds are ignored (later minor versions). `POPT-NETX/2` needs a new reader.
- Nothing is executed or used as a path, pattern or format string.
- **Reported data never overwrite own observations** (routes, neighbours, forward paths, user DB fields above rank `W`). They are stored apart (3.4) and shown as "reported by MD2BBS (2026-12-28)".

### 2.4 Additions to POPT-STATUS/1 (PRIO 129 b, e)

- New key **`fr.<i>=<target>,<tkind>,<via>,<hops>,<n30>`** (forward routes of the station, as `r.<i>` without `age_d`; same source and rules, `n30` = stored paths, not mails), at most 16. Built in A3 (7a83bf315) and described in `popt_status_block.txt` 2. Changes the positive list of `popt_status_block.txt` 5: forward routes are calls only. **Security reads this before the build.**
- **Size:** the block must stay within the reader limits of version 1 (4 KB, 120 lines), or old readers call it damaged. Today the worst case is 100 lines; `fr` takes the rest. The builder drops `fr` rows first, then `nr.rt`, until the block fits; it never writes a block over the limits. Measured on R74 (aa54c7a6c) with all tables full and long values: 3071 bytes, 102 lines; 16 `fr` rows add about 700 bytes, close to 4 KB. Today's builder does not check the 4 KB, so the check comes with `fr` (test in section 10).
- **Weekly report** (129 e): `period=YYYY-Www` (ISO week, e.g. `2026-W52`; the value pattern allows it, old readers just show it). Interval `monthly` (default) or `weekly` **[N4]**. The weekly report covers Monday to Sunday and is built on Monday from 03:00 local time. BID `PW<YY><WW><base call>` (12 characters); the monthly BID stays `PS<YYMM><call>`. The PRIO text proposed `PSW<YYWW><call>` = 13 characters, over the BID limit of 12 of FBB **[N4]**.
- Size on 1200 Bd: a report stays ≤ 6 KiB (about 50 s). Weekly on 1200 Bd: the text part is shortened to the top 5 rows per table (`TOP_STEPS`), the block stays whole.
- **Doc/behaviour mismatch (to fix with the build):** the footer says "Local bulletin, not forwarded." and the module text says "no distribution, no forward", but with a distributor set (`status_report.dist`) the bulletin goes into the forward (live: `POPTST@DEU`). The footer must name the distributor when one is set; the handbook and `notify.md` say the same. **[N5]**

### 2.5 UDS1 additions (PRIO 122)

| K | Field | Rule |
|---|---|---|
| `G` | last heard (day), `YYMMDD` | becomes final (user, N8): only infrastructure calls – nodes, BBS, digis, APRS IGates, APRS digis – by rule I below, and only heard by the sender itself on radio. **Never** sysop stations (type `SYSOP`, the own calls) and never users (privacy as the status block, no MH of users) **[N8]** |
| `A` | AXIP address or domain name with port, `host:port` | **opt-in of the station itself:** only in the record of the sending station (origin = sender, hops 0), only with the switch `udb_publish_axip` of that station (default off). A receiver stores it as "reported", never passes it on (not in its own offers, not in `UDB GET`), and never uses it for a connect by itself (the rule of `bbs_fwdneg.md` 2.1 stays: AXIP only from the partner config). Host names only, no IPv6 literal in v1; an address that is not a public unicast address or a name is refused **[N7]**. Sender: only after the opt-in, no private, loopback, link-local, CGNAT (100.64/10) or multicast address, port 1–65535, checked before sending. Receiver (binding): takes `A` only when the record call equals the sender and hops is 0, else the field is dropped. Stored under a key that `core/ui_port/leaks.ADDR_KEY` matches (e.g. `axip_add`), so the facade blackens it below admin; never in user outputs (UDB info/list, Telnet, web, NNTP, WP out, `UDB GET`) – each one a test |

**Rule I – infrastructure** (SECURITY SOLL 1): a call counts as infrastructure only from the own configuration or own observation (coordination and user, 2026-12-28):

| Kind | Source (any one) |
|---|---|
| BBS | a configured forward partner (partner settings); a station type `BBS`/`SYS-BBS` the sysop set (source `M`) |
| node | the NET/ROM neighbour table of the own node; a type `NODE` the sysop set |
| digi (AX.25) | the digis of the own configured paths (partner, connect and beacon paths); a type `DIGI` the sysop set |
| APRS IGate | **own observation:** a packet the station heard itself on RF also came in over its own APRS-IS link with a q construct `qAR`/`qAr`/`qAO`/`qAo` naming that call as the gate (same source and info within 30 s, as `ax25aprs/aprs_msg_route.py` finds the gate), for at least 3 different source stations on at least 2 UTC days; or the sysop marked it |
| APRS digi | **own observation:** the call is the **last** repeated digi (H bit, up to the last `*`, aliases `WIDE`/`TRACE`/`RELAY`/… excluded, `aprs_mon_stats._used_digis`) of RF packets of at least 3 different source stations on at least 2 UTC days, as kept in the E3 paths of the APRS node table; or the sysop marked it |

Never: the type `T` from UDS1 or any reported value; a type taken over from a SID (`cliMain` sets `BBS` for any `[XYZ-1.0-$]`); a type PoPT guessed from a connection; **the APRS IGate status table** (`aprs_IGate_tab`, filled from the `<IGATE,…>` status frames the station sends about itself – self-report); APRS symbols, PHG or comments; the type `SYSOP`. Without an APRS-IS link no IGate counts (except one the sysop marked). The thresholds (3 sources, 2 days) keep a single forged path or q construct from making a call infrastructure; what remains is a station that really repeats or gates for others – which is public on the air anyway.

**Implementation (S3a, `UserDB/sync/infra.py`):**
- Configured forward partners and NET/ROM neighbours never count as user logins, compared by the base call. They connect for forward and links, not as users.
- The `via_calls` of a forward partner entry count as the digis of the own paths (kind DIGI).

**`G` of the observed APRS kinds** (SECURITY>PLAN-PROTOKOLL-3 SOLL 1): for an APRS IGate or APRS digi known only by own observation, `G` is the last UTC day the call was seen **in that role** (as the repeating H-bit digi, or as the gate in the q construct) – never the day of a packet it sent itself as source. A forger who writes a real user's call as digi or gate therefore reveals only the day of the forgery, which is public on the air anyway, never the user's own MH. The thresholds are a noise filter against chance hits, no barrier against a forger (a passcode for APRS-IS can be computed, invented source calls cost nothing on RF). For BBS, node and AX.25 digi from the own configuration or a sysop type, `G` stays the last day heard on radio.

**Excluded users** (SECURITY KANN 1): a call that logged in at the own box or node as a user (own login or connect history with the user CLI) never counts as an observed APRS IGate or digi, unless the sysop set a type.

`T` (station type) already covers nodes without a home BBS (`NODE`). `SYSOP` stays local. Entries with `udb_private` and every field of source `M` that the sysop marked private are never sent (as today).

## 3. Procedures

### 3.1 FWDNEG end to end (PRIO 127 a)

Gaps found in R74 (`bbs/bbs_main.py` 1184–1335, `gui/bbs_gui/bbs_settings/guiBBS_Fwdneg.py`):

| # | Gap | Change |
|---|---|---|
| F1 | Start only in a dialog of the partner tab | Start also in the BBS window (PRIO 120 e), tab "Coordination": list of PoPT partners and known PoPT boxes, button "Negotiate", right-click on a partner. Facade `bbs.fwdneg_start` stays |
| F2 | No status after "connecting" | New `bbs.fwdneg_status` (query, admin): per running negotiation call, side, state (section 4 of `bbs_fwdneg.md`), seconds in the state; per call the last result (`done`, `NO <reason>`, `timeout`, `foreign`, `no connection`) with time. Kept: last 50 results, in memory and in the file of F4 |
| F3 | Failure only in the BBS log | Result line in the window and a monitor line; a PN to the sysop only for a draft (as today) and for `NO auth` at side B (someone tried a wrong secret), **at most one a day per peer call**; further cases are only counted (window, audit) (SECURITY SOLL 6) |
| F4 | Drafts only in memory, lost at a restart | Drafts and results in `data/bbs_fwdneg.json`, mode 0600, written atomically, at most 20 drafts, a draft expires after 14 days. Never a secret, never a code in the file |
| F5 | After `NEG ACCEPT` A does not know the H address of B | B sends `NEG BADDR <haddr>` after `NEG ACCEPT` and before its summary. A of R74 ignores unknown keywords outside a block (`NegA._feed`: `key not in _KNOWN`), so it is compatible without `FWDNEG 2`. A new A checks the value as an H address (pattern as `bbs_submit`, ≤ 64 characters, first label = call of B) and puts it only into the draft, never into the partner config without the click (SECURITY SOLL 7) |
| F6 | Transcript | The lines of the last 10 negotiations (without `NEG AUTH`/`NEG CODE` values and the challenge) in the window, for diagnosis |
| F7 | Taking over | Unchanged: "Take" pre-fills the partner editor, storing needs the click; the window shows "draft taken, not saved yet" until the partner tab is saved |
| F8 | Renegotiate | When a NETX `links` run of a partner shows changed capabilities (another `via`, a new region) the coordination tab shows "renegotiate?" – a suggestion only, no connection by itself |

State R78: until the BBS window of PRIO 120 e exists, F1/F6/F7 live in the window "Negotiate partner …" of the partner tab
(`guiBBS_Fwdneg.py`, rows in `fwdneg_model.py`): "Runs and results" from `bbs.fwdneg_status` (own request every 3 s,
never in the Tk thread, never locking the buttons), a row fills the call for "Negotiate", the masked transcript of
the chosen row below; "Take" keeps the window open and marks the draft "taken, not saved yet" until the partner tab
was saved. F8 waits for the NETX `links` run (A6).

### 3.2 Regular exchange (PRIO 127 b)

```
MD1BBS (sender)                                          MD2BBS (PoPT partner)
job: due (weekly, Mon 03:30 local, + random 0-30 min)
build routes + links (+ udb delta)  -> PN NETX@MD2BBS.#AB.DEU.EU   ... forward ...
                                                         intake -> read -> store "reported by MD1BBS"
                                                         BBS window: "routes of MD1BBS, 2026-12-28"
```

- Per partner: switch `netx` (default off), kinds (`routes`, `links`, `udb`), interval `weekly`/`monthly` **[N2]**. Default for all kinds: off; the BBS window offers "on for all PoPT partners" with one question.
- Only to configured forward partners that are PoPT (2.1) **[N3]**. Other PoPT boxes in the network learn the routes from the status report (2.4), not by NETX.
- Delta: `routes`/`links` are whole in the interval run (they are small, 5.1), only the change update (3.2.1) sends a delta; `udb` only since the cursor `netx_udb` of this partner (in `data/UserDB_sync.json`, next to `offered`).
- A run that is not due is never sent, except the change update of 3.2.1; "send now" in the BBS window sends one run (not more than one per kind and partner a day).
- Spread: the start time of each partner gets a random 0–30 minutes, so not all boxes forward at the same minute.
- Monitoring (BBS window): per partner last sent, last received, size, parts, state of the last read (`ok`, `damaged`, `foreign`, `signature`, `stale`, `replay`, `rate`).
- **Sender built (R82, KOORDINATION>BBS-255):** `bbs/bbs_netx_send.py`, BBS cron step `netx_send` (every 5 min).
  - Partners: configured, `netx` and the kind on (K1 keys, 3.2.1 reader), last SID PoPT of at least
    a software of `NETX_SOFTWARE` (2.1.1; PoPT from 2.127.99, the first version with the reader). Kinds `routes` and
    `links`; `udb` since R83 A6 (see the bullet **Kind udb** below).
  - Slot: every day (daily, R83 KOORDINATION>BBS-302), Monday (weekly, factory) or the first Monday of the month
    (monthly) 03:30 local time plus 0–30 min per partner (random once, kept; daily: the same offset every day).
    **Daily has no change update:** the next interval run is always within 24 h, so the rule below ("a whole
    interval run due within 24 h makes the change update wait") holds every change for it - on purpose.
    Receiver side checked (BBS-596): at most 2 runs a UTC day per kind (interval + 'send now') against
    `RUNS_A_DAY` = 3 of the SeqStore; the report store keeps 4 runs per kind, so with daily only 4 days of history,
    and the route audit (B11 "last 2 runs") reacts within 2 days. More SQLite writes at the receiver (SD card). A kind switched on waits for its next slot; `BBS.netx_send_now(call)` sends whole runs
    at once, at most one a UTC day per kind.
  - Rows: `routes_rows` from `fwdPaths`; `links_rows` from the forward partners (F, age from the last forward
    session), the NET/ROM neighbours (N, state from the link, medium `I` for an AXIP/Telnet port only with
    `netx_tell_ip_links`) and the digis of the own forward paths (D), each filtered by rule I. A time the source
    does not have gives `age_d` 0; `ok_pct` stays empty.
  - Each run takes a new own seq before the mail is built. Parts of at most 6 KiB / 200 lines, at most 8, then
    `trunc=1` in every part. `mask_ips` over every part: a hit drops the run (WARNING).
  - Mail: PN `NETX@<own H address>` to `NETX@<partner H address>`, subject `NETX <kind> <seq36>`, BID of 2.1,
    into the queue of that partner only. A part not queued leaves the run due.
  - State per partner in `netx_send.json` (0600, atomic; a broken file: fresh state, the next runs are whole).
  - Box keys (K1): `netx_change_update` (on), `netx_change_quiet_min` (10–240, 30), `netx_tell_ip_links` (off).
  - **Kind udb (R83 A6, 3.7).** Only to a partner with `netx` and `netx_udb` on whose SID names a software that reads
    udb (`NETX_SOFTWARE` feature `udb`, PoPT from 2.127.102) and that is a registered, enabled sync partner of the
    user DB. In the interval slot of the partner (a switch waits for its next slot, as the other kinds; no change
    update, no WP part): the user DB gives its UDS1 parts since the cursor (`UserDB.sync.mail.build_parts`, at most
    8, each ≤ 4 KiB raw, signed with the partner's key when there is one); each part is one NETX block of kind
    `udb` without rows, the part Base64 in lines of 64 after `END` (the tail), parts `i/n` of one seq. Nothing new
    (one empty part): no mail. The cursor (`netx_send.json` per partner `udb` = `{ts, rev, seq}`; not in
    `UserDB_sync.json`: the BBS keeps what the BBS sends) moves to `rev_to` once every part is queued; a part not
    queued leaves the run due. `mask_ips` checks the head of each part (the tail is Base64; the field `A` rule is
    the user DB's, 2.5). "Send now" sends it too, once a UTC day.
  - **WP and udb:** a partner with `netx_udb` on and a software that reads udb gets no WP lines (3.7, never both);
    below that version, or without SID, WP out goes on as configured.

#### 3.2.1 Change update [Nutzer 29.12.] (KOORDINATION>BBS-245)

Changed own routes reach the partner (1) in the set interval (above, a whole run) **and** (2) soon after a change
of the own data, throttled, as a delta. FWDNEG itself stays one-time (3.1). At the partner the delta is a suggestion
or is applied by the step of the automatic mode, within the limits of 3.6, exactly like a whole run.

- **Kinds:** `routes` and `links` only. `udb` keeps its cursor delta in the interval (3.7); `ask` is never sent by
  this rule.
- **What counts as a change.** It is measured against the rows last sent to this partner, kept per partner and kind
  as a snapshot next to the cursors:
  - `routes`: a target row new or gone; `via` changed; `hops` changed (the median, an integer); `tkind` changed.
  - `links`: a link new or gone; `state` changed (`1`/`0`/empty); `medium` changed; `ltype` changed.
  - **Not a change:** `age_d`, `n30` and `ok_pct`, which drift every day. A row that crosses the limits of a row
    (e.g. `n30` drops below 2, so the row goes) is a change, because the row goes.
- **Throttle:**
  - A change waits a quiet time of 30 min (`netx_change_quiet_min`, 10–240) without a further change, so one
    reconfiguration gives one update.
  - Then at most **one change update per partner and UTC day** (`netx_change_per_day`, fixed at 1). It holds one
    run per changed kind, so at most 2 mails.
  - A change after that waits for the next UTC day or the next interval run, whichever comes first.
  - Before sending, the rows are compared again: a change that went back (a link down and up again) sends nothing.
  - A whole interval run due within 24 h makes the change update wait for it; nothing is sent twice.
- **Only the delta** (sparing 1200 Bd):
  - The head gets `delta=<seq36>`: the `seq` of the last whole run of this kind sent to this partner.
  - Rows are only the new and changed rows (`r.<i>` / `l.<i>`, form as above). Gone rows are `rx.<i>=<target>`
    (routes) and `lx.<i>=<call>` (links).
  - Limits, `trunc`, parts, signature and CRC as for a whole run.
  - A delta bigger than half of a whole run is sent as a whole run instead, without `delta`.
- **Reader:**
  - A delta is applied only on top of the stored whole run with that `seq` from this sender and kind.
  - Without that base the delta is not applied. It is shown as `delta_no_base`, and the next whole run repairs it;
    no `ask` is sent by itself.
  - A delta counts for the rate of 5.1 (3 runs a day per kind) like a whole run.
  - `rx`/`lx` for a row the base does not have is ignored without an error.
- **Switches:** It only runs with the partner's `netx` on and the kind on (3.2); there is no extra switch per partner.
  The global switch `netx_change_update` defaults to on (user decision) and is off in the SD mode of P164 only if
  the coordination says so (open).
- **States (4):** the sender side gets `change_wait` (quiet time or daily cap running). Monitoring shows the last
  change update per partner.
- **Building blocks (R82, KOORDINATION>BBS-252)**, pure and tested, without night job, sending or GUI:
  - `bbs/bbs_netx.py` knows `delta=` and the gone rows (`build`/`parse`, `block['gone']`);
  - `bbs/bbs_netx_change.py` has these parts:
    - `routes_rows`: from the `fwdPaths` rows. The via must be a configured forward partner. One row per target
      takes the way with the most `n30`. A BBS whose best way has `n30` < 2 goes under its region `destR1–6`.
    - `links_rows`: from candidate links, filtered by rule I (the caller passes `infra.infra_kind`). There is one
      row per call (F before N before D), `I` only with `netx_tell_ip_links`.
    - `snapshot`/`diff`/`plan` decide between delta and whole.
    - `ChangeThrottle` holds the quiet time 10–240 min, 1 a UTC day and the interval run within 24 h. A change
      that went back counts for nothing, and the state is plain data.
  - Sending (with clock, spread and the partner switches) and the reader with the store "reported by" follow in
    R82 (DEV-BBS, KOORDINATION>BBS-255; the reader is built, see below).
- **Reader built (R82, KOORDINATION>BBS-255, SECURITY>KOORDINATION-839 SOLL 1/2 as a must):**
  `bbs/bbs_netx_reader.py`, registered as the `NETX` reader of the service intake (3.9.1), so it runs in the BBS
  cron.
  - Partner switches (K1 keys of `bbs/bbs_cfg_compat.py`, kept and new partners off): `netx`, `netx_routes`,
    `netx_links`, `netx_udb`, `netx_interval` (`daily`/`weekly`/`monthly`; an older core reads `daily` as not
    allowed and falls back to `weekly`). The sender must be a configured partner with
    `netx` and the kind on, else `off`: nothing stored, no seq, no rate.
  - Order: `parse`, the row types, origin and signature (`check`; the key from `SyncPartners`, a broken key store
    counts as key expected), `SeqStore.take`, the store.
  - Row types: each field typed (target `TARGET_RE`, BBS target and via as calls, numbers with a top, letters of
    their set). A bad row or the same id twice is `damaged`; the own call is left out (5.2).
  - SOLL 2: `rx` with `TARGET_RE`, `lx` with the call pattern and at most 9 characters; the same id in `r` and `rx`
    (`l` and `lx`) of one block is `damaged`.
  - Stored as kind `netx_routes`/`netx_links`, period = the seq (4 digits, zero padded), the last 4 runs.
    Parts with the same `gen` are merged; a row in two parts is `damaged`; `complete` when all parts are there.
  - SOLL 1: a delta is applied only when complete, on top of exactly the stored complete run `delta=` of the
    same sender and kind, after the signature check as for a whole run. It only changes or deletes rows of that
    run. A signed base is never changed by an unsigned delta. Without that base: `delta_no_base`, nothing
    applied, never a part. The result is stored as a whole run of its own seq with `base` named.
  - The counts of every result are in `netrep.list` (`netx`).
- **Tests:**
  - every change trigger red/green, each drift field never triggering;
  - quiet time, daily cap, change went back, interval run in 24 h;
  - a delta with and without its base;
  - `rx`/`lx` unknown;
  - delta over half → whole run;
  - rate with deltas.

#### 3.2.2 Route ask after a no-route report [Nutzer 29.12.] (KOORDINATION>BBS-247, `bbs_forward.md` 3.8.3)

- When another box reports "no route" for a PN of ours, the box asks its PoPT partners with NETX on whether they
  know a route to that target.
- Form: kind `ask` with `want=routes` and the new head field `target=<BBS call or H region>` (the `target` value
  pattern of `routes`).
- At most one ask per target and UTC day in all, and at most 3 asks per partner and day.
- The answer is a `routes` run with only the rows for that target and its regions, without `delta`. It is subject to
  the rate of 5.1 like every run; without a row, the run has no rows.
- An answer becomes a suggestion "T via P (reported)" in the route audit (rule B11, without the "2 reports in a row"
  rule for this one case), never a reroute by itself.
- An ask is sent automatically only by this rule. The sysop click of 2.2 stays as it is.
- Tests: one ask per target and day; the answer filtered to the target; the suggestion only; an unknown target → an
  empty run.

#### 3.2.3 WP lines in the NETX mail [Nutzer 29.12.] (KOORDINATION>BBS-266, built R82)

Goal: a partner that speaks NETX gets its WP `/U` lines and its NETX parts in **one** mail instead of two. Every
other partner keeps the plain FBB WP mail of 3.8, and only when there is something to update (3.8 'Only what
changed').

- **Who:** a partner whose last SID passes `netx_capable` for the feature `wp` (2.1.1: PoPT from **2.127.101**),
  with `netx` and at least one kind (`routes`, `links`) on, WP out on (`wp_out` `on` or `auto`) and never the kind
  `udb` (3.7: never both). A partner below that version, with a version that cannot be read, without a SID, or NETX
  off gets WP as today (3.8, at once) and NETX as today (2.1). **2.127.99 / 2.127.100 do not read the WP part**
  (their reader takes only the block, 2.3; text before it is ignored without a message), so they never get it.
- **Where the WP part sits:** part 1 of a NETX run (interval run, change update of 3.2.1 or 'send now') carries
  the due WP lines **before** `-----BEGIN POPT-NETX-----`, as plain FBB lines exactly as 3.8 builds them
  (`On <yymmdd> <CALL>/U @ <H> zip ...`), at most `LINES_MAX`, one per line, then one empty line. Parts 2-8 never
  carry WP lines. The block, its `lines=`, `sig=` and `crc=` cover the block only (2.2): the WP part is unsigned,
  exactly as a WP mail is. The 6 KiB of a part count the block only.
- **`MAIL_MAX`:** the mail never goes over `MAIL_MAX`. The WP lines fill only the room beside the block; the rest
  stays behind the WP cursor and goes next time. When not one line fits, WP goes alone (the wait ends at once).
- **When (variant A):** WP lines that are due for such a partner wait for its next NETX run. The wait begins when
  WP is due and has lines (`wait` per partner in `bbs_wp_out.json`, kept over a restart) and lasts at most one
  `wp_out_interval` (`auto`: a day); then the lines go alone as a WP mail of 3.8. A NETX run that is dropped (6.1,
  not queued) takes nothing: WP goes alone at the latest at the end of the wait. Without a line nothing waits.
- **Only one side has something:** only WP -> a plain WP mail of 3.8 (`WP@`) at the end of the wait; only NETX ->
  a NETX mail as today, part 1 bit for bit as before. **Never an empty mail**, never a NETX mail made only to carry
  WP lines.
- **Cursor and seq:** the WP cursor (3.8) moves only once part 1 is in the queue (`add_local_msg_to_fwd_by_id`
  true), to the user DB's cursor after the last line sent. Part 1 not queued: the cursor stays, the lines go again
  next time; the NETX run is handled as today (dropped, a new seq next time).
- **Limits and safety:** `mask_ips` (6.1) checks the block as today: an IP drops the run. A WP line with an IP is
  left out of the WP part and the cursor goes past it, so it is never sent and never tried again (one WARNING a
  run with the number of lines, never their text); the other lines go. The WP part carries only what WP out may
  carry (3.8: source U/M, public fields, own users).
- **Reader:** the NETX intake hands the lines before `BEGIN` to WP in (`WpIn.read_netx_part`, rank W under the PN
  day limit, counted `netx_part`) and the mail to the NETX reader (unchanged). WP lines are read only from a
  configured partner's forward session, the box writing as `NETX`, and only from part 1 (no `part=` or `part=1/n`);
  a damaged block does not stop them (they never depended on the block, the block counts `damaged`). Lines before
  `BEGIN` that are no WP line are skipped (3.9 WP in). The partner counts for WP out `auto` (3.9.4).
- **Counts:** the NETX sender counts `wp_joined` (part 1 with WP lines queued) and `wp_alone` (not one line fit).
- **Built:** `bbs/bbs_netx_send.py` (`Sender.wp_part`, `join_wp`), `bbs/bbs_wp_out.py` (`wait`, `joined_lines`,
  `interval_s`), `bbs/bbs_main.py` (`_wp_joinable`, `_netx_wp_part`, `_wp_waits`, `_read_netx_wp`),
  `bbs/bbs_wp_in.py` (`read_netx_part`), `bbs/bbs_netx_software.py` (feature `wp`).
- **Tests:** `tests/test_bbs_netx_wp_joined_r82.py` (one mail with both parts, two mails below 2.127.101 / other
  software / no kind, nothing changed, `wp_out` off, `udb`, `auto`, part 1 not queued, IP in a WP line,
  `MAIL_MAX` cut and WP alone, `LINES_MAX`, the wait and its end, a restart, the reader with its counter tests,
  parts 2-8 ignored, a damaged block, the 2.127.99 reader as counter test of the version switch);
  `tests/test_bbs_netx_software_r82.py` (feature `wp`). Further tests: DEV-Testwache (review TESTWACHE-179).

### 3.3 Reading the status reports (PRIO 129 a)

- The intake looks at **every bulletin** whose topic is the report topic (`POPTST` by default, `cfg/notify_cfg.REPORT_TOPIC_DEFAULT`) and whose text holds `-----BEGIN POPT-STATUS-----`, in a worker, never in the forward or Tk thread.
- `parse_block` as today (its limits stay); `call` must match the sender (2.3), else `foreign`.
- Stored in the report store (3.4) under `(call, period)`; a second report of the same period replaces the first only when its `gen` is younger.
- The own report is not read back.
- **Built (S2, R79):** `bbs/bbs_status_reader.py`. The forward session hands a stored, not held bulletin of a
  configured partner over (`BBS.note_status_bulletin`); topic and BEGIN line are checked there, the text (at most
  16 KiB, as `parse_block`) goes into a queue of at most 50 (more: counted `queue_full`, one throttled WARNING).
  The BBS cron step `status_reader` reads 3 per step (core tasker, not the forward or Tk thread). Origin: the box
  of the block (first label of `bbs`) must equal the base call of the sender's BBS **and** the BBS of the lowest
  R: line, and must not be the own box (`own`); else `foreign` (one throttled INFO). Stored under that box, kind
  `status_m` (period `YYYY-MM`) or `status_w` (`YYYY-Www`). Results are counted (`stored`, `replaced`,
  `older`, `none`, `damaged`, `unsupported`, `foreign`, `own`, `refused`, `queue_full`) and shown in
  `netrep.list` (`reader`). Reports are always unsigned (`signed` 0) until S3.

### 3.4 Report store (`core/netrep/`)

- One store for status reports and NETX runs; Tk-free, in the core; SQLite table in the statistics DB or its own file `data/netrep.db` (choice DEV-Core).
- Limits: 500 stations; per station 13 monthly and 26 weekly reports, the last 4 runs per NETX kind; rows per run as in 5.1. Oldest first out. A limit reached is shown (`truncated`), never hidden.
- Every row keeps: reporter, kind, period or seq, received, signed yes/no.
- Facade `netrep.list` (stations with last report), `netrep.get(call, kind)` (one run), both queries for admin, also over the remote GUI (released by SECURITY>PLAN-PROTOKOLL-1 under the conditions of 6.4). Answers ≤ 256 KiB (`fern_gui.md` limit), paged.
- **Built (S2, R79):** `core/netrep/store.py`, own file `data/netrep.db` (0600, SQLite, one short connection per
  call under one lock). Row: `(call, kind, period)` with `gen` (a second report of the period replaces the first
  only with a younger `gen`, else `older`), `received`, `via` (the partner it came over), `signed`, the values as
  JSON (at most 16 KiB). Kept: `status_m` 13, `status_w` 26 per station (oldest period out), 500 stations (the
  station heard of longest ago out), one partner (`via`) at most 250 stations (over that its own oldest
  station's rows go, rows other partners brought stay; SECURITY>BBS-108 SOLL 2); every dropped row or station
  is counted in `truncated` (`rows`, `stations`, `via`), shown by `netrep.list`. Bad call, kind, period or gen,
  and a `gen` more than 2 days ahead of the clock (as in NETX; else a '2099' report would hold its period for
  ever, SECURITY>BBS-108 SOLL 1): `refused`. Facade `core/netrep/ui_port.py`:
  `netrep.list(offset, limit)` (at most 100 stations a page, newest first, `next`), `netrep.get(call, kind,
  period)` (the newest period without `period`), role admin, not local_only, worker thread. NETX kinds
  `netx_routes`/`netx_links` since R82 (3.2.1 reader; period = seq, 4 runs kept, JSON up to 64/32 KiB).

### 3.5 Network picture and suggestions (PRIO 129 c)

- `core/netgraph` gets the source `rep` (certainty `reported`, `NETZ_LAGEBILD.md` 3.4): NET/ROM neighbours and routes of reports into the layer `netrom`; forward ways (`r.<i>`, `fr.<i>`) into a new layer `fwd` (BBS forward graph), off by default like `netrom`.
- Route audit (`core/route_audit/rules.py`) gets rule **B11 "shorter reported way"**: partner P reports target T with `hops_P`; the own way to T goes via Q with `hops_Q > hops_P + 1`, and P is a configured, working partner → suggestion "T via P", reasons: the report (who, when), own numbers. At least 2 reports of P in a row, not older than 30 days.
- Rule **B12 "dead way"**: a partner's report shows no stored path to a target in 30 days (no row, or `age_d` > 30) and `state=0` on its link to it, while we send that target via the partner → suggestion to check.
- Suggestions go into `suggestions` of `fwd_route_data` as today (kind `reported`), with the reporter named.

#### 3.5.1 Reported data in the whole network picture [Nutzer 29.12.] (KOORDINATION>BBS-246)

Received NETX data (`routes`, `links`) and the data of POPTST status reports go into the **whole** network picture:
the network graph (explicitly), the route audit, the NET/ROM window and the BBS window. They complete the picture of
the network; they never replace an own observation.

- **Marked:**
  - Every reported node and edge carries "reported by `<box>`, as of `<date>`" (the `gen` of the run or the
    `period` of the report).
  - It has its own style/colour in the graph and is switchable (`netgraph` layer `rep`, default off).
  - It shows "signed" or "unsigned (stated by the station)" (6.2).
- **Never mixed:**
  - A reported edge is a separate fact next to the own one (certainty `reported`, `NETZ_LAGEBILD.md` 3.4). It never
    raises the certainty of an own edge, and it never goes into the own NET/ROM or forward tables (only into the
    suggestions of 3.5 and the steps of 3.6).
  - Where an own observation of the same edge exists, it wins in the display (the reported one only in the
    tooltip).
- **Expiry:**
  - Reported nodes and edges drop out of the picture after `netrep_show_days` (1–365, default 45; the store limits
    of 3.4 stay).
  - A newer run of the same sender and kind replaces the older one; a delta (3.2.1) updates its base.
- **Limits as in parse_block:**
  - Calls, H addresses and regions only, in the value pattern of 2.2.
  - Never an IP address or host name: the medium `I` is shown as "IP link" without an address.
  - Rows over the limits of 5.1 never reach the picture.
- **Jump:** from a route audit row (way, suggestion B11/B12) to the network graph with the edge selected (audit
  96/F5). The graph owner builds it; the facade gives the edge key.
- **Split:**
  - DEV-BBS gives the data: the store of reported network data (`core/netrep/`, 3.4) and a read facade.
  - DEV-Core, as owner of the network graph, builds the display in graph, route audit and NET/ROM window. DEV-GUI
    builds the BBS window.
  - The facade is agreed with DEV-Core before the build.
- **Facade (agreed with DEV-Core, CORE>BBS-27; read by DEV-Security before the build):** query `netrep.graph`
  (admin, as `netrep.list`).
  - Arguments: `since` (epoch seconds, optional) and `page`.
  - It answers `run`, `nodes`, `edges` and `next_page`, each answer below 256 KiB.
  - `run`: a cheap counter of the last stored run. If it has not changed, the graph does not ask again; there is
    no push, an event is optional.
  - `nodes`: each with `call`, `kind` (`B`/`N`/`D`/`R` region), `by`, `asof`, `signed`.
  - `edges`: each with these fields:
    - `a`, `b`;
    - `kind` (`fwd`/`netrom`);
    - `hops` (int or None);
    - `state` (`ok`/`bad`/`unknown`);
    - `medium` (`R`/`I`/'');
    - `ok_pct` (0..100 or None);
    - `by`, `asof`, `signed`;
    - `key` (a short stable text per edge, for the jump from the route audit).
  - `asof` is in epoch seconds (int).
  - For a network client, address-like values of other stations are `***` (as `netrep.*`).
  - Expiry (`netrep_show_days`) is applied here; the graph does not filter again.
  - It only reads; nothing writes reported data except the NETX intake and the report reader.
- **Graph side (DEV-Core):**
  - Its own layer `rep` (`model.LAYERS`, default off, switchable): cert `reported`, source `rep`, with `fwd` and
    `netrom` as `kind` inside it.
  - The own layer wins in the display for the same endpoints.
  - DEV-Core builds its internal key (a, b, layer, kind) itself and keeps `key` on the edge.
- **Tests:**
  - a reported edge never changes an own edge or table;
  - own beats reported in the display data;
  - expiry;
  - signed/unsigned flag;
  - IP never in the answer;
  - paging under 256 KiB;
  - the jump key is stable for the same edge.

### 3.6 Automatic mode (PRIO 129 d)

Stages, switch `route_auto` in the BBS window, default **0** **[N6]**. All three stages are part of the release (user, N6); switching to a higher stage asks first (stage 2 with a warning, no step-up, 3.6.2):

| Stage | Does |
|---|---|
| 0 off | no suggestions from reports |
| 1 suggest | B11/B12 in the window and a weekly sysop PN |
| 2 apply with limits | applies B11 to existing partners (v1: only B11, `direct` and `second` stay suggestions, 3.6.2); everything else stays a suggestion |

Hard limits of stage 2 (not configurable in v1):

- Only forward routes of **existing, enabled** partners; never a new partner, never deleting a partner, never passwords, ports, AXIP, never the FWDNEG switches.
- At most 1 change in 24 h and 3 in 7 days; at least 7 days seen at stage 2; only from signed runs that the partner itself delivered (3.6.2).
- Each change: audit line, sysop PN, one-click undo in the window (`bbs.route_auto_undo`).
- **Self check:** a mail to the target held over 24 h → undo at once; 7 days after a change the failed share of the partner's tried hours is compared with the 7 days before; worse by half and 5 points → automatic undo and the target pauses 30 days (3.6.2).
- Stage 2 is never taken over by a config import (`IMPORT_NEVER_SWITCHED_ON`).

#### 3.6.1 Stages 0 and 1 as built (R83 A6)

- **Switch:** box key `route_auto` (K1, `bbs_cfg_compat.NEW_KEYS`), int, kept and new `0`. Values today `0` off and
  `1` suggest (`2` comes with stage 2; a stored value the version does not know counts as `0`). `True` is no `1`.
  In the BBS settings, dialog "Exchange / reroute ...", group NETX, as a list (off / suggest). The remote GUI sets
  it over the same dialog (`bbs.cfg_apply`).
- **Stage 0:** `fwd_route_data` gives `reported: []` and reads no report; no B11/B12, no PN.
- **Stage 1:** `fwd_route_data.reported` = for every configured forward partner what it reported
  (`bbs/bbs_netx_auto.reported`): its newest complete whole runs of kind `routes` (at most 2) and `links` (at most
  1), each with `gen` (epoch) and `signed`, none older than 30 days. A run still in parts or a delta waiting for its
  base ends the list there ("in a row" never jumps over it). The store gives the periods newest first
  (`NetRepStore.periods`).
- **B11** (route audit, kind `bbs`, risk medium; logic in `bbs_netx_auto.b11`): partner P is configured, not blocked
  and had a good session; P names the BBS target T (`tkind B`; regions are not matched in v1) in both of its last 2
  runs, never via the own box; `hops_P` is the larger of the two. The own way to T is the newest own pair as in
  rule B2 (configured partner, no loop). B11 when that way goes via Q != P and `hops_Q > hops_P + 1`. More than one
  such P: the fewest hops, then the call. One suggestion per T; its draft is the route rule "T via P" (the sysop
  saves it himself). The reason names the reporter, the date of its newest run and "signed" or "unsigned (stated
  by the station)".
- **B12** (risk low, a hint without draft; `bbs_netx_auto.b12`): the own way to T goes via P; P's newest links run
  has T with `state` `0`, and P's newest routes run has no row for T or one with `age_d` > 30.
- **Weekly PN:** the BBS task `netx_auto` (hourly) sends at stage 1 once in 7 days a sysop PN "NETX suggestions"
  with the open B11/B12 (at most 40 lines; "Nothing was changed"). Without a suggestion no PN; the week counts from
  the check. The time is in `data/bbs/netx_auto.json` (0600).
- Tests: `test_bbs_netx_auto_r83` (each point with its counter test: stage values, B11 and B12 and every condition,
  the store runs in a row, stage 0 reads nothing, the PN once a week, the dialog model).

#### 3.6.2 Stage 2 as built (R83 A6, user decision before the release, KOORDINATION>BBS-294/587)

Stage 2 applies **only B11** in v1 (KOORDINATION>BBS-587 F1): the suggestion kinds `direct` (it would need a new
partner) and `second` (it has no target of its own) stay suggestions, as everything else. Factory and kept value
`route_auto` stay `0`; `2` is the third choice of the list ("apply with limits"). Choosing it asks first (a warning
in the dialog, the remote GUI the same, the CLI prints it; no step-up, user 29.12.: no new step-up rules) and is
audited as every box key. Code `bbs/bbs_netx_auto.py` (pure parts), `bbs/bbs_netx_auto_run.py` (the check and
the undo with config, audit, log, PN; one lock per box), `BBS._netx_auto_task`, state in `data/bbs/netx_auto.json`. Reviewed before the build by an own reviewer (KOORDINATION>BBS-587 F4); Security reads
it in R84.

- **What a change is:** T into `pn_fwd_bbs_out` of P - and nothing else. v1 **only adds**: T must stand in no
  `pn_fwd_bbs_out` of any partner before (a rule the sysop set is never taken away, and a target with a stored
  automatic change is not changed again), so a change never moves T away from another partner and its undo only
  takes T out of P's list again. Nothing else is ever written: no new or deleted partner, no password, port, AXIP,
  window, block, no FWDNEG or NETX switch, no H rule, no call rule.
- **Saved** under `BBS._APPLY_LOCK` on the config as it is at that moment (read, add, check, save in one step: no
  lost update of a sysop save in between), over `apply_cfg(way='bbs.route_auto')` with every check of
  `bbs_cfg_check`. Before it is saved, the route choice is asked for a PN `@T` on the new config
  (`route_why`, `route_why_box` on a shallow copy of the box that reads the new config): only when it picks P is
  the change saved - else (P has `pn_fwd_alter_path`, `pn_fwd` off, a block of P matches T, a rule of an earlier
  pass wins) it stays a suggestion. A refused save (the route check, a config error, T meanwhile in a rule) is no
  change, does not count for the limits, is logged at most once a day, and after 3 refusals in a row T pauses 30
  days. `BBS.apply_cfg_change(change, way)` is the save path: `change(cfg)` runs under the lock.
- **When (all must hold, checked hourly by the task `netx_auto`):**
  - `route_auto == 2` (exactly the int; anything else is not stage 2);
  - T looks like a box call (`bbs_cfg_check` call rule, with a digit; no distribution, region or `*`), is no own
    call and no configured partner;
  - **P's own reports, delivered by P:** both runs of the B11 basis are stored with `call == P` and `via == P` (the
    forward partner of the session that brought them, not a header field) and are **signed** (UDS1, both runs);
    an unsigned run, a run of P brought by another box, or a run of another box never counts. There is no "own
    observation" alternative (an R: line can be forged by any box whose mail passes us);
  - the two runs were **received** (our clock, not P's `gen`) at least **7 days apart** (`RUNS_APART_DAYS`), and
    the newer within the last 30 days;
  - the own way: `hops_Q` is the **smallest** hop count of the own paths to T over **any configured partner but
    P** in the last 30 days (not the newest pair; one forged R: path cannot raise it), and B11's condition
    `hops_Q > hops_P + 1` holds with it;
  - the suggestion (T, P) was found in every check since stage 2 is on for at least **7 days** (`SEEN_DAYS`; first
    seen time per (T, P) in the state file; the days never start on stage 0/1; dropped at the first check without
    it or with its data unreadable; a gap of more than 2 h without a check - also a restart - starts them anew);
  - P is configured, connects (`noConnect` off), is not blocked, had a good session (`partner_alive`);
  - T is not paused (30 days after an undo of T, `PAUSE_DAYS`) and has no stored change in state active or kept;
  - limits over **rolling** windows: at most **1 change in 24 h** and **3 in 7 days** (`MAX_DAY`, `MAX_WEEK`; all
    changes made, undone ones too), at most **10 changes active + kept** (`MAX_ACTIVE`) and at most **3 per
    partner P** (`MAX_PER_PARTNER`). One change per check; the B11 order picks: fewest reported hops, then the
    target call, then the partner call. A reported hop count below 1 never counts.
  - **Clock:** a stored time in the future (clock moved back) counts as now for the limits (fail closed) and
    resets a first seen time; the 7 days are measured on the wall clock and a jump forward of more than 2 h counts
    as a gap.
- **Each change:** one audit line `bbs_route_auto_set` (change id, target, partner - calls only), one log line, one
  sysop PN "NETX: route changed" (target, partner, the reason as in B11, the way to undo: BBS settings >
  Housekeeping > Exchange / reroute > Automatic changes ...). Stored: `{id, ts, target, partner, state, base}`;
  at most 50 stored, the oldest finished (undone / by_hand) ones go first.
- **Still there:** every hour each active / kept change is checked against the config: T no longer in P's list,
  or T now in the list of another partner -> `state 'by_hand'` (the sysop changed it; that change is never touched
  again, and T pauses for 30 days like after an undo - it is not proposed and set again a week later).
- **Self-check** (KOORDINATION>BBS-587 F2, constants, in the handbook):
  - `base` at the change: the failed share of P's tried hours in the 7 days before (`bbs_fwd_reach`, every way;
    a connect P makes to us counts as reached - the check sees whether P is reached, not what P does with a mail).
  - **Undo at once** when a mail to T (open flag, PN or bulletin, `@T` of the queue entry, first part of the
    hierarchy) waits in P's queue for more than **24 h** (`STUCK_H`), counted only while P's call window is open.
  - **After 7 days** (`CHECK_DAYS`) the failed share of P's tried hours since the change is compared: at least 6
    tried hours, and `after > base * 1.5 + 0.05` (`WORSE_FACTOR`, `WORSE_MIN`) -> undo; otherwise the change
    is kept (`state 'kept'`; undoable by hand, taken back when stage 2 is switched off). Fewer than 6 tried
    hours: the check waits up to 14 days, then keeps.
  - An undo by the self-check pauses T for 30 days and sends one sysop PN with the reason. Mails to T already in
    P's queue stay there; the PN names them and the way to reroute them (message center, 3.8).
- **Undo** (`bbs.route_auto_undo(id)`, admin, open to a network admin, C:admin:net, KOORDINATION>BBS-587 F3): takes
  T out of P's list again, under the same lock on the config as it is - only when the rule is still as the change
  left it (T in P's list, in no other partner's list); else `state 'by_hand'`, the answer says so, nothing
  written. Audit `bbs_route_auto_undo` (id, target, by: sysop / self_check / switch_off). The list of the changes
  comes with `bbs.netx_state` (`auto_changes`, newest first: id, ts, target, partner, state active / kept / undone
  / by_hand, reason (`b11`, `stuck`, `worse`, `switch_off`, `sysop`, `by_hand`), undo_ts, by). An undo pauses T
  for 30 days (every way). Answer `{ok, state, error}`, error `unknown` / `not_open` / `by_hand` / `failed`.
- **Switching off:** when `route_auto` leaves 2 (to 0 or 1, by the GUI, the remote GUI, the CLI or an import), the
  next check (at once after a settings save, else within the hour) takes back every active and kept change,
  newest first, as above (by `switch_off`), one sysop PN with the list. The stage is read from the saved config
  (not the copy of the box, which follows at the next reinit), and the change itself checks again under the lock
  that the saved value is 2: a switch-off between the check and the save sets nothing. An undo the config refuses
  (the whole BBS config does not pass its check) is tried again every hour, with one sysop PN a day "NETX: routes
  not taken back" naming them. A stored value the version does not know
  (a downgrade reads 2 as 0) takes nothing back: the handbook says so.
- **Restart:** the state file keeps the changes, the first seen times, the pauses and the counters. A missing file
  while stage 2 is on, or a broken one (set aside as `.bad`), starts stage 2 empty and sends one sysop PN: the list
  of automatic changes is lost, the rules of the partners show them (the audit lines `bbs_route_auto_set` name
  them). Atomic write (a temp file of its own, fsync, replace; one writer at a time), 0600. The state is saved
  before a change is made: a box that cannot write it changes no route (one sysop PN a day "NETX: state not
  saved"); whatever fails after a config write, the state of that moment is still saved (no change unknown to the
  list). Change ids start at 1 again after a lost file; the audit lines carry their time.
- **Import:** an imported config never switches stage 2 on: a file with `route_auto 2` gives `1` unless the local
  value is 2 already; values 0 and 1 of the file are taken (it may lower it). Own rule in `cfg/cfg_transfer.py`
  for this int key (the bool rule of `IMPORT_NEVER_SWITCHED_ON` would turn 2 into `False`), with its warning.
- **A run built from a delta** (3.2.1) counts as signed only when its base and the delta are signed and came
  over the same partner; a signed delta on an unsigned base, or on a base of another way, is stored unsigned.
- **What a peer can do:** only a configured, enabled forward partner P with a valid UDS1 signature can make the box
  route T over P itself - never over a third box, never a new partner, never away from a rule the sysop set. It
  needs two signed runs of its own, received 7 days apart, and 7 more days of the suggestion, and the box's own
  smallest way to T must be 2 hops longer. Its worst case is to draw mail to a box nobody routes by rule over
  itself - which the sysop allowed by making P a partner and turning stage 2 on; mail P takes and then drops is
  not seen by the self-check (the reach store sees P reached), only mail held over 24 h is. The limits bound
  it: 1 a day, 3 a week, 3 per partner, 10 in all.
- **GUI:** BBS settings > Housekeeping > dialog "Exchange / reroute ...", group NETX: the list `route_auto` gets the
  third value "apply (limits)" (asks when it is picked and the stored value is not 2 already; No goes back), and
  a button "Automatic changes ..." opens a small window (`gui/bbs_gui/bbs_settings/guiBBS_AutoChanges.py`): a list
  (time, target, partner, state), the button "Undo" (asks first; only active / kept), "Close"; 8 rows, only the
  list scrolls. Texts `cfg/string_tab_netx_auto.py`. Full fit (in `test_bbs_gui_keys_fit_r82`), P176 register
  `bbs:auto_changes`.
- Tests: `test_bbs_netx_auto_s2_r83` - every condition with its counter test, and: forged R: lines (a pair via P,
  inflated hops via Q), a run of P brought by another box (`via != P`), an unsigned run, runs received less than 7
  days apart, `gen` old or in the future, the clock moved back, a jump forward, rolling 24 h, MAX_ACTIVE with kept,
  per partner, alter_path / pn_fwd off / a block at P (route_why does not pick P), T in a hand rule, a sysop save
  between (no lost update), changed by hand, the self-check both ways, undo and its audit, switching off (newest
  first), restart, a missing and a broken state file, import 0/1/2 with the local value, a refused save in a row,
  a forward session running (the save waits, `pending`).

### 3.7 User DB by mail and UDB GET (PRIO 122)

- **`UDB GET` only on Telnet and AXIP** (user decision 28.12.): the CLI refuses it on every other port type with "UDB GET: only over Telnet or AXIP". Telnet that runs over IP over AX.25 arrives as a Telnet port and is allowed. A NET/ROM circuit counts as AX.25 even when its neighbour link is AXIP **[N9]**. An AXIP connection with via calls (a digi at the AXIP partner) is refused too: it may go on over radio (N9 strict, KOORDINATION>USERDB-98). A local link (user → node → box) counts by the port type of the first connection of the chain; unknown means refused (SECURITY KANN 2). The switch `udb_get_enabled` moves from the frame "Web" of the BBS settings to the user DB / sync part (PRIO 122 a).
- **WP out to partners:** standard WP update lines (3.8), switch per partner `wp_out` **Off / On / Auto** (user 28.12., KOORDINATION>BBS-196, replaces the first N10): details and limits in 3.9.4.
- **PoPT partners:** a NETX run of kind `udb` (2.2) instead of WP lines, never both to one partner.
- **Reader (R83 A6):** a NETX block of kind `udb` passes the checks of 2.3 as `routes`/`links` (From user `NETX`,
  origin, signature of the block, seq / rate of kind `udb`); it may carry no rows and must have a tail. Only then
  the tail goes to the user DB (`UserDB.sync.mail.take_part(hub, call, tail, signed, seq, meta)`): the sync partner,
  the UDS1 signature and its own replay check, the review. `signed` of the block only lowers the rank, never raises
  it. Nothing of udb goes into the netrep store. Result: a review id → `stored`; `uds_signature` → `signature`,
  `uds_mail_replay` → `replay`, any other error → `refused` (counted in the reader, `netx_state`).
- Tests: `test_bbs_netx_udb_r83` (end to end with two user DBs: signed run to the review, cursor, nothing new,
  not queued, replay, send now, the slot rule, no sync partner; reader error keys and the checks before the user
  DB; the BBS switch needs a reader at the partner, `NEG NETX`).
- Rank on receipt: a signed UDS1 part gets the partner's rank cap (`userdb_sync.md` 3.2a, `W` by default); unsigned gets `C` (as the file of case b). Preview and apply stay as in UDS1 case (a) offer: nothing is written without the sysop, unless the sysop set "apply mail data without preview" for that partner (default off) **[N11]**.

### 3.8 FBB WP lines out (2.6)

`On <yymmdd> <CALL>/U @ <home H address> zip <zip|?> <name|?> <qth|?>` (FBB documentation `docwp.htm`: `/U` = given by the user). PoPT sends `/U` only for fields of source `U` (the user) or `M` (the sysop) of users whose home BBS is the own box; never `/G` or `/I` (FBB makes those itself from R: lines). Name ≤ 12, QTH ≤ 30 characters (cut), 7-bit ASCII. No locator (FBB WP has no field for it).

**Only what changed** (user 29.12., KOORDINATION>BBS-264; FBB sends an update only when there is one):
- No mail without a line: when every row of a run is dropped (cut, not 7-bit, not own), nothing is sent; only the
  cursor moves.
- A row only for a real change: the user DB marks a WP change (`wp_rev`) when a `U`/`M` value of a WP field
  changes. The sysop setting the value the user gave already (`M` over `U`, same value) is none; a learned value
  (`W`, `I`, `G`) the sysop takes over is (it was not in WP before).
- The interval is the highest rate, not a send rate (the dialog says so).

### 3.9 Service intake and WP in/out (S1 + T1, R79; PRIO 153, user 28.12. BBS-196/197)

Stage plan: S1 (intake) and T1 (WP in with a new parser, ranks, WP out Off/On/Auto) of the sketch
`SKIZZE_P153_P154_FWD_ROUTING.md` 4.3. Settings follow K1 (`bbs_forward.md` 3.23): a key a kept config lacks
means "as before".

#### 3.9.1 Intake (S1)

- **One check** (SECURITY>BBS-94 SOLL 1): `bbs_service_mail.is_service_address(user, bbs, own)` alone decides
  what a service address is: the user without SSID, any case, is `NETX` or `WP`, and the BBS is empty or its base
  call (H address up to the first dot, without SSID) is the own BBS call (`netx@`, `NETX-1@`, `WP@<own>.#XX`).
  The hook, `check_address`, the local store and the passive forward call this one function.
- **Hook:** the regular forward session (`BBSConnection`), after a mail is complete and before it is stored. A
  **private** mail to a service address never goes into `pms_in_msg`: it goes to the intake
  (`bbs/bbs_service_mail.py`).
  Its BID is entered in the BID table like any received mail (status `S`), so a second offer gets `-`.
- **Only from a partner session:** the forward session exists only with a configured partner (an unknown box
  gets `*** No forward partner here`), so every mail of the hook came by forward from a partner. The partner
  of the session (`fromBBS` of the session, never an R: line) is kept with it.
- **Never from elsewhere** (SECURITY>PLAN-PROTOKOLL-1 MUSS 1 a):
  - local hand-in (BOX `S`, SMTP, NNTP `POST`, webmail, message center, PMS, import): `BBS.check_address` answers
    a service user at the own box like an unknown user (text `bbs_err_unknown_user`); nothing is stored. Behind
    it the local store (`add_local_msg_to_fwd_by_id`, `add_cli_msg_to_fwd_by_id`, system PNs) refuses such a PN
    too (one WARNING line), so no local way can put it into `pms_in_msg`;
  - passive forward (3.6 of `bbs_forward.md`): a heard PN to a service user of the own box is not stored at all
    (counted as drop `service` with one INFO line, like every drop); the passive forward never feeds the intake;
  - a mail to a service user at **another** box is a normal PN (it passes through).
- **Service folder:** the mail is kept as a file `data/bbs_service/<kind>/<name>.msg` (header, R: lines, text, the
  BID, the partner and the time; mode 0600, written atomically) for 7 days, then deleted (BBS cron, once an hour).
  `<kind>` only from the fixed list (`NETX`, `WP`); `<name>` is the BID only when it matches `[A-Za-z0-9_-]{1,12}`,
  else `h` + the first 16 hex digits of its SHA-256: no `../`, `/` or `\` ever reaches a path (SECURITY>BBS-94
  MUSS 3, tests with `../x` and `a/b`). An empty BID is refused. The text is cut to 64 KiB and 1000 lines when it
  is kept, before any reader (SOLL 4). At most 2000 files and 32 MiB in all, the waiting (unread) files included:
  above it the oldest go first (one INFO line). It is never in the mail tables,
  so it is not in `L`/`R`/`LM`, POP3, NNTP, webmail, the search, the bulletin list or the message center
  (test per way). The BBS window shows it later (S6).
- **Readers:** `NETX` → the NETX reader (S3/S4; until then the mail is only kept, one INFO line);
  `WP` → the WP reader (3.9.2). A reader runs in the BBS worker, never in the forward session or Tk thread.
  A reader error never loses the mail (it stays in the folder, one ERROR line).
- **NETX off** (the switch comes with S2): a NETX mail is kept and not read; one INFO line a day per sender.
- **PoPT mark per partner** (for 2.1 and `NETX_SOFTWARE`, 2.1.1): each forward session stores the SID of the partner
  (`software`, `version`, time) in `data/bbs_partner_sid.json` (mode 0600, atomic, only configured partners,
  at most 500). Both values come from the partner: only printable characters are kept, `software` cut to 16 and
  `version` to 24; the version is read leniently (a part that is no number counts 0). `is_popt(partner)` is true
  when the last SID was `PoPTBOX`; `popt_version(partner)` gives the version. **Only a hint** for NETX and WP out,
  never for rights or anything else (SECURITY>BBS-94 SOLL 2).

#### 3.9.2 WP in (T1)

- **Parser** (`bbs/bbs_wp.py`, replaces the unused `extract_wp_data`): one line per entry,
  `On <yymmdd> <CALL>/<U|G|I> @ <haddr> zip <zip> <name> <qth>` (FBB `docwp.htm`), a missing `/X` is read as `/G`.
  Fields: call (call pattern, SSID dropped), `haddr` (H address pattern, ≤ 64), `zip` (`[A-Za-z0-9-]{1,10}` or
  `?`), name (first word, ≤ 12), qth (rest, ≤ 30); `?` = unknown, an unknown field is never stored. Printable
  Latin-1 only (no C0, DEL, C1); a line over 120 characters or with any other shape is skipped (counted).
  - **Call pattern** (KOORDINATION>BBS-290, live: nearly every line of the CB net was skipped): 2-6 signs `A-Z0-9`,
    as everywhere in the BBS (`bbs_submit.CALL_RE`, AX.25, the user DB's `valid_call`): CB calls with three or more
    letters before the digit, without a digit or of digits only are calls. The H address starts with such a call.
    One pattern for WP in, WP out (3.8) and the WP server (3.11): `bbs_wp.CALL`.
  - **Name and QTH are free text**: a sign outside ASCII no longer drops the line. A UTF-8 text (read as Latin-1:
    `MÃ¼nchen`) is mended, then the field is spelled out in 7 bit (`München` → `Muenchen`, other signs go), as the
    WP line and the user DB keep it. Call, H address and zip stay strict ASCII: a sign outside it skips the line.
  - Tests: `test_bbs_wp_cb_calls_r82` (the live shapes, CB calls, UTF-8/Latin-1 names, out and server). Query lines (`… ?`)
  are recognised and counted, answered only by the WP server (T4, R80). At most 64 KiB and 1000 lines per mail.
  The date may not be more than 1 day ahead (else skipped); it is the time of the fields.
- **Sources and ranks** (`userdb_sync.md` 5.2, applied by DEV-UserDB's merge, never written by the BBS itself):
  - WP PN of a partner (3.9.1): rank `W`, **only when its sender (without SSID) is `WP`** - the WP update of a
    box (SECURITY>BBS-96 MUSS 1: any user can write `SP WP@<our box>`). A PN to WP from anyone else stays in the
    service folder and is read like a WP bulletin (KOORDINATION>BBS-203): rank `B` (never `PRmail`, never an
    origin), under the bulletin day limits with its sender BBS as the box; it never counts for WP out `auto`;
  - **WP bulletin** (a bulletin to `WP`, user 28.12.: sent by mistake as a bulletin): read at rank `B`, **never
    answered**, the bulletin stays a normal visible bulletin. Read only when it came by forward from a partner
    (not passive, not local). Rank `B` may fill fields of low rank but **never sets `PRmail`** (not even an empty
    one) and never counts as an origin of the home BBS rule; at most a hint (SECURITY>BBS-94 MUSS 2: anybody in
    the net can write a bulletin);
  - never over `U` or `M`, never over an own observation; the own calls are never changed (5.2 rule 0).
- **Home BBS** (`PRmail`, used by the PN lookup, SECURITY 4.1/1 of the sketch): only rank `W` touches it. A WP PN
  fills an empty `PRmail`. A different home BBS replaces a kept `W` value only when **two different configured
  partners** (the partner of the forward session, 3.9.1, never an R: line: the sender writes those himself) state
  the same new home within 30 days; otherwise it is a hint (UDB window) and not used. With only one partner a
  change is therefore always only a hint (fail safe). Never over `U`/`M` (SECURITY>BBS-94 MUSS 1).
- **Hint table** (open "new home BBS" candidates, 30 days): at most 4 per call and 5000 in all, the oldest go
  first (SOLL 3).
- Per mail one INFO line: partner, lines read / skipped / queries, fields taken.

#### 3.9.3 Rate

- WP PNs read: at most 20 a day per partner, more are kept and not read (one INFO line a day).
- WP bulletins read: at most 50 a day in all and 10 a day per origin box (lowest R: line; KANN 2), so one source
  cannot use up the day.
- The limits count **before** the parser runs (SOLL 4).

#### 3.9.4 WP out (T1)

- Per forward partner `wp_out` = `off` | `on` | `auto`, interval `wp_out_interval` = `daily` | `weekly` (for `on`).
  Default `off`; a new partner gets `off` written (K1). `auto`: sends (daily at most) while this partner sent a
  WP PN to us in the last 30 days (3.9.1); never an answer per WP mail.
- Content: `/U` lines (3.8) of the users whose home BBS is the own box, fields of source `U` or `M`, changed since
  the cursor `wp_sent` of that partner (`data/bbs_wp_out.json`, mode 0600, atomic); never a private entry
  (`udb_private`), never the field `A`, never a locator. Order: oldest change first. At most 100 lines a mail,
  at most one mail a day per partner; the rest goes the next day. The data function comes from DEV-UserDB.
- Mail: PN from `WP@<own H address>` to `WP@<partner H address>`, subject `WP Update`, own BID, into the
  forward queue of that partner only (never routed elsewhere). The cursor moves when the mail is queued. A machine
  mail: no mail footer; like every own PN it shows in the sent folder of the message center. Checked once an hour
  (BBS cron step `wp_out`); a partner without an H address (`regio`) gets no mail (one WARNING).
- A PoPT partner with the NETX kind `udb` on gets no WP lines (never both, 3.7).
- No line to send: no mail.
- The help text at the switch says that name, QTH and zip of the own users go public into the net (entries marked
  `udb_private` never; SECURITY>BBS-94 KANN 1).
- **GUI** (KOORDINATION>BBS-201): window "NETX exchange" of the chosen partner, button in the partner tab (no new
  tab, no scrolling); so far the WP part (off / on / auto, interval only for on, the help text above); the NETX
  kinds follow with S2/S6. OK writes into the settings window's config (saved with it) and writes a key only when
  its value changed, so an untouched older partner keeps it missing (K1). Help: `HELP BBS_SETTINGS`.

#### 3.9.5 Tests (S1/T1)

Intake per way (forward partner → folder; BOX `S`/SMTP/NNTP/webmail/message center → unknown user; passive →
nothing; mail to `NETX` of another box → normal PN); the folder never in `L`/`R`/`LM`, POP3, NNTP, webmail,
search; second offer `-`; 7 days, 2000 files, 32 MiB; reader error keeps the mail; PoPT mark; one check with
`netx@`, `NETX-1@`, `WP@<own>.#XX`; file names for BIDs `../x` and `a/b`; SID values cut. Parser: `/U`,
`/G`, `/I`, no suffix, `?` fields, zip without `D-`, too long, control characters, future date, query lines,
mixed mail, 64 KiB/1000 lines. Ranks: `W` never over `U`/`M`, `B` never over `W`, own calls unchanged, home BBS
needs two partners (two R: lines of one partner: hint only), `B` never sets `PRmail`, hint table bounded;
limits before the parser, per origin box for `B`. WP out: off/on/auto, interval, 100 lines, 1 a day, cursor,
private never, PoPT partner with `udb` none. K1 fixture (old config
without the keys: no WP out, no change of the forward).

### 3.10 NETX block module (S3, R79)

Status: **built for R79**; Security read SECURITY>BBS-104 (free; F1–F3 answered, 2 SOLL taken in)
(KOORDINATION>BBS-199 plan step 6). The block itself is
2.2, reading 2.3, signature 6.2, replay and rate 6.3; this section fixes how one pure module builds and checks it,
so S4 (routes/links), S5 (job) and S7 (udb) only fill and use rows.

#### 3.10.1 Module `bbs/bbs_netx.py`

Pure: no Tk, no network, no database, no core; clock injectable; standard library only (`hmac`, `hashlib`,
`base64`, `zlib`). The only file is the seq store (3.10.4). Nothing of a block is executed or used as a path,
pattern or format string.

- `build(head, rows, key=None)` → the text of one part: `fmt` first, then the head keys in the order of 2.2
  (`call`, `bbs`, `sw`, `kind`, `seq`, `gen`, [`part`], [`trunc`]), then the rows, then `lines`, [`sig`], `crc`.
  Every value goes through the field check of 3.10.2 before it is written; a value that fails is an error of the
  caller (exception, nothing sent), never cut silently. A part over the limits of 5.1 (6 KiB, 200 lines) is an
  error as well: the splitting into parts with `trunc` is the job of the caller (S4/S5), which gets the limits as
  constants.
- `parse(text)` → `(result, block)`: `none` (no NETX block), `damaged` (+ reason), `unsupported` (`POPT-NETX/2`
  or later) or `ok` with the head values and the rows in order. Order of the checks (2.3, SECURITY MUSS 2): mail
  ≤ 64 KiB, exactly one BEGIN/END pair, block ≤ 6 KiB and ≤ 200 lines after normalizing (2.3: as POPT-STATUS 3);
  every line `key=value` with the key pattern, ≤ 64 characters, no key twice; `fmt` first; the end order `lines`,
  [`sig`], `crc` (and `fmt`, `lines`, `sig`, `crc` nowhere else, SECURITY>BBS-105); every head field by its type (3.10.2) and every row key belonging to the kind; then `lines`, then
  `crc`. The text after END is handed on unread as `tail` **only for kind `udb`** (UDS1, ≤ 6 KiB for the part in all,
  2.3); with any other kind text after END is `damaged` (SECURITY>BBS-104 SOLL 2). The tail is checked by the UDS1
  reader with its own signature only: `signed` of the NETX block never covers it.
- `check(block, sender_bbs, lowest_r, own_call, key, key_expected)` → `ok`, `foreign` or `signature`: the origin
  rule of 2.3 (`call` = first label of the From H address = BBS of the lowest R: line, not the own box), then the
  signature (3.10.3). Only after `ok` the seq store judges the run (3.10.4).
- `seq36(n)` / `seq_value(text)`: base 36, lower case `0-9a-z`, 1–4 characters, no leading `0` except `0` itself
  (one value, one text: a forged `01k2` is not `1k2` again); upper case is `damaged`.
- `bid(seq, part, call)` → `N<SEQ:4><part><call:6>` as 2.1 (upper case, `0` padded, at most 12 characters).

#### 3.10.2 Field types

The general value pattern of 2.2 holds for every line. On top, each head field has its own type, so a host name
or an address never gets into a call or number field (2.3):

| Key | Type |
|---|---|
| `fmt` | exactly `POPT-NETX/1` (`POPT-NETX/1.<n>` read as 1, later minor versions; `/2`: `unsupported`) |
| `call` | base call: 3–6 characters `A-Z 0-9`, at least one digit and one letter, no SSID |
| `bbs` | H address: labels `A-Z 0-9 #` separated by `.`, up to 40 characters, first label = `call` |
| `sw` | `PoPT/` and a version of digits and dots, up to 16 characters |
| `kind` | `routes`, `links`, `udb`, `ask`; another kind: the block is `ok` but ignored by the reader (2.3) |
| `seq` | as 3.10.1 |
| `gen` | `YYYY-MM-DDTHH:MMZ`, a real date and time |
| `part` | `<i>/<n>`, 1 ≤ i ≤ n ≤ 8; missing = `1/1` |
| `trunc` | `1` |
| `lines` | decimal, no leading `0`, equal to the count of 2.2 |
| `sig` | base64url, exactly 11 characters `A-Z a-z 0-9 - _`: the only field where `_` is allowed (F1) |
| `crc` | 8 characters `0-9 A-F` |
| `want` (`ask`) | list of known kinds, each once |
| `since` (`ask`) | as `seq` |

Rows (`r.<i>`, `l.<i>`): `<i>` decimal 1 to the row limit of the kind (5.1), each index once; in S3 only the key
is checked against the kind (an `r.` row in a `links` block: `damaged`), the fields of a row are typed by S4. An
unknown key that is not a row of the kind is ignored (later minor versions, 2.3).

#### 3.10.3 Signature

As 6.2: `sig` = HMAC-SHA256 with the partner key over `POPT-NETX/1` + LF + the normalized lines from `fmt` to
`lines` joined with LF, the first 8 bytes, base64url without padding (11 characters); compared with
`hmac.compare_digest`. The key is the UDS1 key of the sender (`UserDB/sync/keys.py` `SyncPartners.key_bytes`);
`bbs_netx` gets it as bytes and never reads the key file itself.

| Receiver has | Block has `sig` | Result |
|---|---|---|
| a key for the sender | right | `ok`, run marked **signed** |
| a key for the sender | wrong or missing | `signature`, dropped |
| no key, but one expected (`key_expected`, e.g. after a broken key file, userdb_sync 6) | any | `signature` ("an error never means allowed") |
| no key | missing | `ok`, unsigned ("stated by the station", 6.2) |
| no key | present | `ok`, **unsigned** (F3): same rank and mark as without `sig`, shown as "unsigned (signature not checkable, no key)", never as signed or checked; counts as unsigned in the seq store |

A wrong `sig` is never logged with its value; the log line names sender, kind and `seq` only.

#### 3.10.4 Seq store and rate

One file `data/bbs/netx_seq.json`, mode 0600, written atomically (temp file + replace), at most once a minute and
at the stop; a file that does not load is set aside as `.bad` and the store starts empty (log WARNING). Per
sender and kind: `seq` of the newest run, its parts seen, its part count `n`, the `crc` of each part seen, whether
the run was signed, the UTC day and the accepted runs of that day. At most 500 senders (the one heard of longest
ago goes, **only among unsigned senders**: a sender whose last run was signed, or for whom the caller says a
key is there, is never pushed out in favour of unsigned ones, SECURITY>BBS-104 SOLL 1); per sender at most the 4
kinds. Plus the own send counter (one for all kinds, 2.2).

Judging a part that passed `check` (6.3), first hit wins:

1. `gen` older than 14 days or more than 2 days ahead → `stale`; a part of the stored run (same `seq`) with
   another part count `n` → `damaged` (SECURITY>BBS-105);
2. **signed run:** `seq` lower than the stored one, or equal with that `part` already seen → `replay`;
3. **unsigned run:** equal `seq` and `part` already seen with the same `crc` → `duplicate`, dropped; otherwise
   a lower `seq` or a part seen with another `crc` is `ok` with the mark `replay` (shown, not dropped: SECURITY
   MUSS 2); a `seq` more than 1000 above the stored one is `ok` with the mark `suspicious`;
4. a new run (higher `seq`) when 3 runs of this kind were accepted on this UTC day → `rate`, dropped;
5. otherwise `ok`: the part is noted, a new run counts once towards the rate, the store is marked dirty.

Only `ok` changes the store (`damaged`, `foreign`, `signature`, `stale`, `replay` (signed), `duplicate`, `rate`
never do: forgeries do not use up the rate). A run with a lower `seq` that is taken (unsigned, mark `replay`) does
not lower the stored `seq`. A broken or lost file only forgets the past: `gen` (14 days) still bounds a replay.

Sending: `next_seq()` gives the next own `seq` and stores it before the mail is built (a crash never sends one
`seq` twice); at `zzzz` it gives nothing and the caller tells the sysop once (2.2).

#### 3.10.5 Results

`none`, `damaged`, `unsupported`, `foreign`, `signature`, `stale`, `replay`, `duplicate`, `rate`, `ok` (marks
`signed`, `replay`, `suspicious`). Counted per result in the reader state (as S2); log lines throttled per sender
and result, never with text of the mail.

#### 3.10.6 Tests (S3)

Round trip build → parse for every kind and 1/8 parts; each check of 2.3 once red in its order (a block with two
faults gives the earlier one); every field type with good and bad values (host name in `call`, `seq` upper case
and with leading `0`, `part` 9/8 and 3/2, `gen` 2026-02-30); normalizing (CRLF, trailing blanks, blank lines:
same `crc` and `sig`); signature table 3.10.3 row by row, the prefix (a UDS1 signature over the same lines does
not fit); seq store rules 1–5 for signed and unsigned senders, rate only from accepted runs, over a restart, 500
senders, broken file `.bad`, 0600; `next_seq` stored before use and the end at `zzzz`; BID of 2.1. Mutants of the
check order go to DEV-Testwache (10) after the code.

#### 3.10.7 Security read (SECURITY>BBS-104)

- F1: `sig` has its own type (3.10.2); no mapping of `_`, the same text as UDS1 `s=`.
- F2: key expected but missing is `signature`, dropped.
- F3: `sig` without a key here is unsigned, never shown as signed (MUSS for the display).
- SOLL 1: eviction in the seq store only among unsigned senders (3.10.4); test: 500 unsigned senders fill it, the
  signed one stays and a replay of its old run is `replay`.
- SOLL 2: `tail` only for kind `udb` (3.10.1).
- KANN (open, later with S5): a hint "seq jump of the sender, maybe forged" when a sysop sees `replay` marks often.

### 3.11 WP query and WP server (PRIO 153 T4, R80, sketch P153/P154 2.1-2.3, SPEC FIRST)

Status: spec for the Security reading (WP server: sketch 4.1 item 2) and the tests of DEV-Testwache; no code yet.
User decisions N-153-1 to N-153-5 (sketch 5). Security read SECURITY>BBS-117 (OK, 3 SOLL taken in).

**FBB answer form (capture of the FBB test box, LinFBB 7.0.15, KOORDINATION>BBS-235):** one PN per request PN,
from the box (not from `WP`), to the sender of the request, subject `WP Reply`, BID `<nr>_<box>`. One line per hit
`On <yymmdd> <CALL> @ <home BBS[.H route]> zip <zip> <name> <qth>` (no `/U`/`/G`/`/I` after the call, unknown
fields `?`, single blanks), not sorted, at the end `[ From WP @ <box> ]`. No hit: `***  <call> not found.`. `?` alone
was answered as a call: `***  not found.` (no full query in this FBB). No line limit was seen (26 of 26). Names
and QTH come through unfiltered (a line had a prompt as name): the reader checks every field (3.9 rules, 7-bit,
lengths) and drops a line that fails.

**3.11.1 Request form (FBB, docwp "WP server requests").** A PN to `WP@<box>`, any title. One request a line:
`<CALL> ?`, `<PATTERN> ?` (a prefix of 1 to 3 characters, then `*`: `E* ?`, `EA* ?`, `EA3* ?`) or `?` alone (all).
`* ?`, `*A ?`, `E*A ?` are no request. Update lines (`On <yymmdd> <CALL>/<U|G|I> @ <H> ...`) in the same mail are
taken as WP updates (3.9); every other line is skipped without an error.

**3.11.2 PoPT asks (button and automatic).**

- Only a **configured** partner; never a new partner (E10).
- FBB partner (SID not PoPT): a PN to `WP@<partner>`: the sysop's calls/patterns, the need list (PN recipients
  without a known home BBS, queue `no_way`), or "all". At most 100 request lines a mail. **"All" at an FBB
  partner** (coordination decision 29.12., N-153-1 holds in its sense): FBB (7.0.15) does not know `?` alone - it
  answers `***  not found.` - so the run in parts starts there with the patterns `A* ?` ... `9* ?` at once; `?`
  alone goes only to a PoPT partner. PoPT as WP server answers `?` as before.
- PoPT partner (PoPT SID): NETX `ask want=udb` (2.2), and `routes,links` by choice; the WP form works as well.
- Automatic after the first contact (`wp_ask_auto` per partner, default **off**, N-153-2; a "for all partners"
  button): once a `?` when a configured partner first connects with an FBB SID; later only the need list, at most
  once a week. PoPT SID: once `ask want=routes,links` (+ `udb` when the partner exchanges UDB), one exception to
  "ask only on the sysop's click", locked once per partner (stored).
- **Switch `wp_ask`** (box key, R83 P120 F5, KOORDINATION>BBS-591): WP queries at all - the button (Start,
  Restart) and the automatic query. Kept and new **off**; the core reads it fail closed (only `True` asks):
  `bbs.wp_ask_start` / `bbs.wp_ask_restart` are refused (`WP queries are switched off (box key wp_ask)`), the cron
  starts no automatic run and sends no request PN - running runs wait and go on when it is switched on again;
  "End the run" stays allowed (it only stops). An answer that comes while it is off is read as before. An import
  never switches it on (`cfg_transfer.IMPORT_NEVER_SWITCHED_ON`). GUI: a line in "Exchange / reroute ...";
  while off, Start and Restart are grey with a hint (BBS window Coordination > WP, the dialog "WP query ..."), and
  in the partner's NETX dialog the automatic query, "for all partners" and the gap are grey with the same hint.
  `bbs.netx_state` `box.wp_ask` is the value as the core applies it.
- **One open request per partner** at a time; at most **2 partners** with an open request at once (radio load).
  Outside a run in parts: at most 1 request mail a day per partner.
- **Run in parts** (2.2a of the sketch): an answer of exactly 100 lines is cut. Then the patterns `A* ?` ... `Z* ?`,
  `0* ?` ... `9* ?` go into the list; a full answer to a pattern refines it by one character (at most 3 before `*`;
  a full 3-character answer stays "cut" and is shown). Gap after an answer `wp_ask_gap_h` per partner (1-168 h,
  default 6); no answer in 7 days: "no answer", the next pattern. At most 200 requests a run; a new run at the same
  partner 30 days after the last one ends at the earliest (the button may start one before). Buttons "Cancel"
  (open patterns dropped, a late answer reads as an update) and "Restart" (again from `?`); a deleted or switched
  off partner ends the run. The need list waits for the open request.
- **State** `data/bbs_wp_ask.json` (mode 0600, written atomically, read at most 512 KiB, survives a restart): per
  partner run id, start, open patterns, done patterns with their line count, cut patterns, the open request (pattern,
  sent) and the next time.
- **Answers:** a PN that came **in a forward session of the asked partner** (the session's call; From or R: lines
  naming that partner are not enough, SECURITY>BBS-117 SOLL 2), to `WP@<own box>`, to the sysop or to the user who
  asked, at most 7 days after the request, while a request to that partner is open: it belongs to the open
  request. Both line forms count: `On <date> <CALL>/<U|G|I> @ ...` (update) and `On <date> <CALL> @ ...` (FBB
  answer); the trailer `[ From WP @ <box> ]` and `***  ... not found.` lines are skipped. Its lines go through the WP
  intake (3.9) with rank **W**: an answer is WP data like a WP PN, so it gets the same rank (coordination 29.12.,
  BBS>KOORDINATION-523; `C` stays free for later); never over the fields of source `U`/`M`, never over an own
  observation. Any other WP mail is an
  ordinary update with the lowest rank. WP bulletins: lowest rank, never asked, never answered.

**3.11.3 PoPT answers (WP server).**

- Switch `wp_server` (global): **on** for a new installation, **off** for a taken-over config (3.23 of
  bbs_forward.md, KOORDINATION>PLAN-PROTOKOLL-69). After the update one sysop note (a PN to SYSOP and one log line):
  "WP server available, BBS -> BBS settings -> Housekeeping -> Exchange / reroute -> Answer WP requests". The switch
  is in the dialog "Exchange / reroute ..." of the Housekeeping tab (KOORDINATION>BBS-262 b); the PN names this path
  in the GUI language, built from the GUI texts (a test keeps them equal).
- Answered: a PN to `WP@<own box>` from **any sender** (N-153-3), from the forward or delivered locally. Never a
  bulletin, never a mail of the passive forward, never a mail of PoPT itself.
- **Answer:** one PN to the sender, at most **100 lines**, also for `?`. Way: over the partner of the session that
  brought the request (the back route of bbs_forward.md 3.26; if the first R: line names another box, the session
  counts and a log line is written); a locally delivered request is delivered to the sender. Never to an address
  the mail names (Reply-To, text): no amplifier.
- Lines in the FBB answer form `On <yymmdd> <CALL> @ <H> zip <zip> <name> <qth>`, subject `WP Reply`, the trailer
  `[ From WP @ <own box> ]`; no hit: `***  <call> not found.`. An answer that would hold only the trailer
  (nothing new since the sender's last `?`, a pattern without a hit) is not sent (audit reason `nothing_new`,
  KOORDINATION>BBS-264). The rules of WP out (3.8): only source
  `U`/`M`, only public fields, never private entries, never field `A`, never the locator.
- Which 100 lines (N-153-4): the most recently changed first; a second request of the same sender within 30 days
  gets only what changed since its last one; a pattern: its hits, most recently changed first.
- **Limits:** per **session partner** (the call of the forward session that brought the request; a locally
  delivered request: the local login call; never the sender or a BBS from the head or the R: lines, those are
  forgeable, SECURITY>BBS-117 SOLL 1) at most **6 answers a day** with at least **1 hour** between; in all at most
  **20 answers a day**; at most 20 request lines a mail (the rest skipped); a request mail over 4 KiB is not answered.
  A request over a limit stays without answer (one log line a day per reason).
- **Audit** `bbs_wp_server`: sender BBS, kind (`all` / `pattern` / `call`), number of lines, answered yes/no and the
  reason - never the contents.

**3.11.4 FWDNEG keys (PoPT to PoPT, bbs_fwdneg.md 2.4):** `NEG LOC <locator>` (the box's 6-character locator,
public as in the status report) and `NEG NETX <kinds>` (the NETX kinds this box reads). An old station skips them
(unknown keyword, no new version). A user's locator never goes over FWDNEG.
- `LOC` (SECURITY>BBS-117 SOLL 3): only Maidenhead, 6 characters `[A-R]{2}[0-9]{2}[A-X]{2}` (case ignored, stored
  upper/lower as the config does), else dropped with one log line. Only from the configured partner of the session.
  It goes into the partner config field `loc` with source "FWDNEG" and **never** over a value the sysop set (source
  not FWDNEG). A config import takes the field over; a partner sets nothing else with it.
- `NETX` is information only: it never switches a NETX kind on here; this box sends no more than configured.
- PoPT names only kinds it has a reader for (audit A6): `status` (R79), `routes` and `links` (R82, 3.2), `udb`
  (R83 A6, 3.7): `NEG NETX status,routes,links,udb`.

Tests (DEV-Testwache, sketch 4.2): parser `/U/G/I` and `... ?`, mixed mail, rank, 100 lines, the rates per sender
and in all, the wildcard rule (1-character prefix at least), the run in parts (refine, gap, never parallel, restart
survives, cancel, 200 requests, 30-day pause), only a PN in the asked partner's session counts (a forged From
does not), forged changing senders over one partner reach 6 answers at most, the way back over the session,
defaults new/taken over, the FBB answer form (built from the capture, no raw file), FWDNEG `LOC` strict (bad form,
sysop value kept, other partner) and `NETX` old<->new.

## 4. States

| Object | States |
|---|---|
| NETX partner (sender side) | `off`, `due`, `queued` (mail in the forward queue), `sent` (left with the forward), `stale` (not sent for 2 intervals: shown) |
| NETX run (receiver side) | `ok`, `damaged`, `unsupported`, `foreign`, `signature`, `stale`, `replay`, `duplicate`, `rate`, `shortened` (3.10.5) |
| Automatic change | `suggested`, `applied`, `checked`, `undone (sysop)`, `undone (self check)` |
| FWDNEG | as `bbs_fwdneg.md` 4, plus the result kept (3.1 F2) |

## 5. Limits and edge cases

### 5.1 Limits

| Limit | Value |
|---|---|
| NETX part | ≤ 6 KiB, ≤ 200 lines (about 50 s on 1200 Bd before compression) |
| parts per run | 8; then `trunc=1` |
| rows | `routes` ≤ 400, `links` ≤ 200 per run; `fr` ≤ 16 in the report |
| `udb` per run | ≤ 8 parts, newest first, rest with `m=1` at the next run |
| mails a reader looks at | ≤ 64 KiB |
| runs read per sender | ≤ 3 a day per kind (more: `rate`, dropped) |
| report store | 500 stations, 13 months + 26 weeks each |
| WP out | ≤ 100 lines a mail, 1 mail a day per partner |
| change update (3.2.1) | 1 a day per partner (one run per changed kind), quiet time 30 min |

### 5.2 Edge cases

- Part missing: the parts of a run wait 3 days, then the run is shown as incomplete; complete parts are kept, nothing is merged from a broken part.
- Partner becomes non-PoPT (another SID): NETX stops for it with one PN to the sysop.
- Mail comes back as undeliverable: the job marks the partner `stale`, no resend before the next interval.
- Own call in reported rows: ignored (we know our own links better).
- Clock: `gen` more than 2 days in the future: `stale`.

## 6. Security

### 6.1 Positive list

Only calls, numbers and H addresses as in POPT-STATUS (§5 of its spec). Never: IP addresses, host names, ports, which IP services run, user calls (MH, logins), mail subjects, rights, passwords, positions finer than a locator. Exactly **two** exceptions: (1) the UDS1 field `A` (2.5), only in the own record (origin = sender, hops 0) and only after the opt-in `udb_publish_axip`; (2) `medium=I` in `links` ("an IP link exists", no address), only with `netx_tell_ip_links`, default off. `mask_ips` runs over everything else of the mail before it leaves (the field `A` of the own record is left out of that check, nothing else); a hit drops the block and logs a WARNING (as the report).

### 6.2 Signature

- If a UDS1 key is set for the partner (`data/UserDB_sync_keys.json`), the NETX block is signed: `sig` = HMAC-SHA256 over the fixed prefix `POPT-NETX/1` + LF followed by the normalized lines from `fmt` to `lines` (domain separation: the same partner key also signs UDS1, a signature never fits the other protocol; SECURITY SOLL 4), 8 bytes, base64url (11 characters), as UDS1 `s=`. A receiver that has a key for the sender requires it (missing or wrong: `signature`, dropped, no answer).
- Without a key: "stated by the station" – shown so, never good enough alone for stage 2 (3.6). That holds for the origin too: every hop on the way can write the lowest R: line; only `sig` proves the sender.
- Status reports (bulletins to many) stay unsigned in v1 (no shared key with the whole network).

### 6.3 Rate and replay

- `seq` must rise per sender and kind. It is stored per sender and kind in a file (mode 0600, atomic) and survives a restart.
- **Parts:** the parts of one run share `seq`; a part with a new index of a run not complete yet is fine, the same `(seq, part)` again is `replay` (signed) or a duplicate (unsigned) (TESTWACHE B3).
- **Signed sender:** a `seq` of a complete earlier run, or a lower one, is `replay`, dropped.
- **Unsigned sender** (SECURITY MUSS 2): a forged mail with a huge `seq` must not shut out the real runs. Therefore `replay` is only a mark there (shown, not dropped); a run with the same `seq` and the same `crc` as a stored one is a duplicate and dropped; a `seq` jump of more than +1000 is shown as suspicious.
- `gen` older than 14 days or more than 2 days in the future: `stale`.
- 3 runs a day per sender and kind (5.1), counting **accepted** runs only, so forgeries do not use up the rate; `ask` answered once a day per sender and kind. Every "day" in this document is a UTC day (TESTWACHE B7).

### 6.4 Rights and defaults

- All switches off by default: `netx` per partner, `wp_out` per partner, `route_auto` = 0, `udb_publish_axip`, `netx_tell_ip_links`. A config import never switches them on.
- Facade, all admin (released by SECURITY>PLAN-PROTOKOLL-1):
  - queries `bbs.fwdneg_status`, `bbs.netx_state`, `netrep.list`, `netrep.get`: also over the remote GUI (not `local_only`), when `A` and every address field fall under `leaks.ADDR_KEY` and the answers are paged below 256 KiB; each name is registered local only first and opened for the network after the release of the name by DEV-Security (`core/ui_port/REGISTRIEREN.md` 2); `netrep.*` released by SECURITY>BBS-105 with a value check: address-like values of other stations are `***` for a network client (`core/netrep/ui_port.py`);
  - commands `bbs.netx_set`, `bbs.netx_send_now`, `bbs.route_auto_set`, `bbs.route_auto_undo`: also remotely (N172), each with an audit line; `route_auto_set` to stage 2 like the remote switches with a warning, step-up when switching on.
  - Built in R82 (SECURITY>BBS-133, `bbs/bbs_ui_port_settings.py`), all `local_only` for now:
    - `bbs.netx_state` is Q admin. It holds the box switches and, per partner, the NETX keys, PoPT/version, sendable, the last whole run per kind (seq, time) and the throttle. R83 P120 (f): per partner also `wp` = `{out: off|on|auto, interval: daily|weekly, last: time the last WP mail was queued (0 = never), rx: time a WP PN of it came (0), ask_auto: bool}` (never a cursor, a call of a user or an address), and `box.wp_ask` (3.11.2). It also has the reader and sender counts (`ip_dropped`, `not_queued`, `no_seq` …). No address. The opening above is not in R82.
    - `bbs.netx_set(call, name, value)` is C admin. It sets one key of K1 in its exact form: `1` is no `True`, and `netx_change_quiet_min` must be an int 10..240. A partner key needs a call; a box key needs call `''`. The value is saved over `apply_cfg`, the same value writes nothing, and each change is audited (`bbs_netx_set`). No step-up (user decision 29.12., KOORDINATION>BBS-263/266). `netx_udb` is allowed since R83 A6 (before: refused, the kind was not built).
    - **Sharing switches, one list and one audit** (SECURITY>BBS-136): `bbs/bbs_share_audit.py` `SHARING` = `netx`,
      `netx_routes`, `netx_links`, `netx_udb` (per partner), `netx_tell_ip_links`, `wp_server` (box). Every change of
      one, on or off, writes one security audit line `bbs sharing_set` with `key`, `partner` (`''` for a box key),
      `old` and `new` (`on`, `off`, `-` for a partner not in the config: a new or renamed partner with `netx` on
      counts), `by` (the account as `core/ui_port/actor` gives it, `system` outside a command) and `way`:
      `bbs.cfg_apply` (`BBS.apply_cfg`: settings window and its dialogs, wizard, the command), `bbs.netx_set`,
      `cfg.set`, `cfg.patch`, `cfg.set_many`, `cfg.import`. Local and from the net alike. The values are read as the
      box reads them (K1 `new_key`: `1` is no `True`). The masks show a warning next to these switches.
    - `bbs.netx_send_now(call)` is C admin, `SELF_CHECKED` (see 3.2).
- Rest risk: on the forward path anyone can read a NETX mail (no encryption over radio). An unsigned block can be forged; it only ever becomes a "reported" fact and a suggestion.
- Rest risk of unsigned partners (SECURITY>PLAN-PROTOKOLL-2): a forgery that arrives through a real partner forward can pass the origin check and use up the daily rate of that sender. Accepted, because unsigned data are only "stated" and never feed stage 2. The BBS window recommends setting the UDS1 key for every NETX partner without one (one hint line per partner).

## 7. Versions and compatibility

- `POPT-NETX/1` new; unknown keys ignored, `/2` needs a new reader.
- POPT-STATUS stays `/1`: `fr.<i>` and `period=YYYY-Www` are minor additions; old readers ignore `fr` and show the period text.
- FWDNEG stays version 1: `NEG BADDR` is an unknown keyword for R74 (ignored).
- UDS1: `G` becomes final, `A` is appended; old receivers ignore unknown codes (`userdb_sync.md` 2.3).
- The minimum versions in `NETX_SOFTWARE` (2.1.1): set by the coordination with the merge (like `PRP_VER_USERDB_SYNC`).

## 8. Compatibility with FBB, TNN, BPQ

- NETX goes only to PoPT boxes (2.1). A FBB box on the way only forwards a PN.
- WP lines out follow the FBB WP documentation (`/U` only); FBB boxes take them as updates.
- TNN/BPQ: nothing changes.

## 9. Examples

A signed run in two parts: see 2.2 (`lines`, `sig`, `crc` at the end).

`links` run of MD2BBS (one part, unsigned):

```
-----BEGIN POPT-NETX-----
fmt=POPT-NETX/1
call=MD2BBS
bbs=MD2BBS.#AB.DEU.EU
sw=PoPT/2.127.90
kind=links
seq=7
gen=2026-12-28T03:12Z
l.1=MD1BBS,F,R,1,98,0
l.2=MD5NOD,N,R,1,75,0
l.3=MD3BBS,F,,1,100,1
lines=10
crc=5D2A90C1
-----END POPT-NETX-----
```

WP line out of MD1BBS to MD4FBB: `On 261227 MD6USR/U @ MD1BBS.#AB.DEU.EU zip ? Paul Hamburg`

FWDNEG with `NEG BADDR`:

```
B: NEG ACCEPT
B: NEG BADDR MD2BBS.#AB.DEU.EU
B: NEG SUMMARY A<B …
```

(CRC values in the examples are not real.)

## 10. Test order to DEV-Testwache (before the build)

- **Inflated pseudo data (PRIO 147):** the generators of DEV-Testwache, `tests/tw_bloat_p147.py` (branch `test/tw-r75-p147`, bc61a6290), factors ×1 / ×10 / ×20 / ×50 (`FACTORS`); ×1 = the counts of the anonymized live form in `BASE` (e.g. `userdb` 207, `fwd_paths` 147, `fwd_nodes` 96, `fwd_queue` 7070), the over-the-line tests at `NET_FACTOR` 20. NETX needs from it: forward ways (`fwd_paths`, `fwd_nodes`), user DB records (`userdb`), and a links generator (new, from `fwd_nodes` and the NET/ROM neighbours). Check: parts ≤ 8 and `trunc`/`m=1` at the limits, every part ≤ 6 KiB, parse ≤ 50 ms per mail, store bounded, BBS window and remote GUI tables fill without a Tk hang, no answer over 256 KiB.
- **x1 per table** (live counts of the coordination, 28.12., TESTWACHE C): forward ways 147, forward nodes 96, user DB 207, forward queue 7070, net links 1607; ×10, ×20 (the user's 10–20 fold) and ×50. Parse limit 50 ms per mail measured on ws; on a Pi 1 a looser limit of 500 ms.
- Store: at the 501st reporter the station with the oldest last report goes out, the list says `truncated`.
- Every new query (`netrep.*`, `bbs.netx_state`, `bbs.fwdneg_status`) is paged from the start and is tested at ×20 over the real line (no answer over 256 KiB; the general split of DEV-Core, `fix/core-r75-wire-size`, is not relied on).
- Status block worst case: 16/16/16/16/20 rows of 64 characters plus `fr` ≤ 16 → never over 4 KB / 120 lines (2.4).
- Reader: damaged, foreign (call ≠ sender), replay, stale, rate, signature (with and without key), unknown keys; two NETX blocks in one mail; mail over 64 KiB not looked at; block over 6 KiB or 200 lines; `gen` more than 2 days ahead → `stale`; own call in reported rows ignored; `ask` twice a day; mail from a box without PoPT SID; intake with NETX off: one log line a day per sender, no answer.
- Origin: mail over 1 and over 3 foreign boxes is `ok`; lowest R: ≠ `call` → `foreign`; top R: ≠ `call` with a right lowest one → `ok`; a locally handed-in mail to `NETX` never reaches the reader.
- Order (mutation tests): a forged mail with a high `seq` (wrong origin or wrong `sig`), then a real one with a lower `seq` → `ok`; 3 forged mails, then a real one → not `rate`; the mutant "seq stored before sig" must turn the test red.
- Parts and BID: 3 parts out of order, one part twice, one part after 3 days; highest `seq` `zzzz`, upper case `seq` → damaged; every part has its own BID.
- Normalizing: the same block with CR, CRLF and LF and with trailing blanks has the same `crc` and `sig`; a block with an H address `…#AB.DEU.EU` goes out, a block with an IP literal or a host name in a value is dropped.
- Reported never overwrites own: a reported route that differs from the own observation – the own one stays, the reported one is shown apart.
- FWDNEG: `NEG BADDR` against R74 A (ignored) and new A (in the draft); drafts survive a restart; no secret in `data/bbs_fwdneg.json`.
- `UDB GET`: Telnet and AXIP (without via) allowed; KISS, NET/ROM, NET/ROM over an AXIP neighbour and AXIP with via refused with "UDB GET: only over Telnet or AXIP"; a local link by its first connection, unknown refused.
- `A` field: only own record, only with opt-in, never relayed, never used for a connect; private entries never sent.
- Automatic mode: limits per day/week, undo, self check, never a new partner, import never switches it on.
- WP out: line format against FBB examples, `/U` only, 100 lines, cursor.
- Weekly report: ISO week at the turn of the year (2026-W53, 2027-W01), BID 12 characters.

## 11. Decisions (Nutzerentscheide)

| # | Question | Decision |
|---|---|---|
| N1 | Transport PoPT↔PoPT | **decided (user):** only PN mail `NETX@<box>` with the normal forward; no direct connection, no PRP way (the existing UDS1 over PRP OPT 29 of `userdb_sync.md` stays as it is, it is not part of NETX) |
| N2 | Interval and default | **decided (coordination):** weekly or monthly per partner; default off |
| N3 | Receivers of NETX | **decided:** only configured PoPT forward partners; the network learns via the status report |
| N4 | Weekly report and BID | **decided:** weekly as an option; BID `PW<YYWW><call>` (12 characters) |
| N5 | Report into the forward | **decided:** the distributor option stays; the footer and the docs say it |
| N6 | Automatic mode | **decided (user):** stages 0/1/2 all before the release; default 0; limits of 3.6 fixed; stage 2 selectable in the window, with a question when switching |
| N7 | IP information | **decided:** `A` only for the own station with its opt-in ("AXIP address / domain when known"), never relayed; `medium=I` only with a switch (default off) |
| N8 | `G` last heard | **decided (user):** infrastructure only – nodes, BBS, digis, APRS IGates, APRS digis; no sysop stations, no users; the type only by rule I (2.5), APRS kinds from own observation, never from self-report |
| N9 | `UDB GET` via NET/ROM over an AXIP neighbour | **decided:** refused (counts as AX.25) |
| N10 | WP out to FBB | **decided:** per partner, daily or weekly, `/U` only, default off; **changed (user 28.12., BBS-196):** per forward partner Off / On / Auto (Auto = send once this partner sends WP PNs to us), default Off; WP bulletins are read at a low rank, never answered (3.9) |
| N11 | UDS1 by mail without preview | **decided:** possible per partner, default off |
| N12 | Order of the build | **decided:** 127 a (FWDNEG) → 129 a/b/e (report) → 122 (UDB GET, WP out, UDS1 mail) → 127 b (NETX) → 129 c → 129 d |

## 12. References

`bbs_fwdneg.md`, `bbs_forward.md`, `userdb_sync.md`, `NETZ_LAGEBILD.md`, `notify.md`, `fern_gui.md`, `doc/specs/popt_status_block.txt`, FBB WP documentation (f6fbb.org, `docwp.htm`); sketch `DEV-Plan-Protokoll/berichte/SKIZZE_R75_127_129_122.md` (planning, not in the repository).
