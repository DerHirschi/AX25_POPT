# CLI side stop (paging, OP) – when PoPT stops output and when never

| | |
|---|---|
| Status | Reviewed by DEV-Core 28.12. (CORE>PLAN-AUTOMATION-20: default 20, O2-O4 confirmed). **draft** 2026-12-28 (R75, PRIO 139 b), written from the code, for review by DEV-Core (owner of `cli/cli_main`) and DEV-BBS (`cliBOX`) |
| Code base | `integration/2026-12-28-r75` (PRIO 115 185f08cbd, PRIO 116 847743170, FWDNEG 3a9e03cf4) |
| Code | `cli/cli_main/cliMain.py` (`script_session`, `known_station_why`, `DefaultCLI.no_sidestop`, `_known_station_off`, `ctext_unpaged`, `_send_out_sidestop`, `_s7`, `cli_sidestop`, `set_cli_sidestop`), `cli/cli_frontends/cliBOX.py` (`BoxCLI.send_output`, `can_sidestop` switches), `cli/cli_main/cliMain_StateManager.py` (C-text through `ctext_unpaged`) |
| Help | `data/help/<lang>/op.txt` (command OP) |
| Tests | `tests/test_local_link_sidestop_p115.py`, `tests/test_cli_sidestop_known_p116.py`, `tests/test_local_connect_pair_p115.py` (pair rule of the local link) |

## Kurzfassung (Deutsch)

Ein Nutzer kann mit `OP <zeilen>` einstellen, dass lange Ausgaben nach so vielen Zeilen anhalten. Dann wartet
PoPT auf Return (nächste Seite), `O` (Rest ohne Stopp) oder `A` (Abbruch); in Mail-Listen auf Return, `R <nr>`
oder `A`. `OP` ohne Zahl schaltet den Stopp aus. Der Wert steht im User-DB-Eintrag des Rufzeichens; ein neuer
Eintrag hat 20 Zeilen, ohne Eintrag gilt 0 (aus). Genau dieser Wert 20 war die Ursache von P115.

Wo kein Mensch liest, darf es nie einen Stopp geben. Sonst bleibt ein Programm in der Seitenabfrage hängen, und
seine nächste Zeile wird verschluckt. Live 2.127.91: Der Forward der Box über den eigenen Node schickte
`C <partner>` in den Stopp des Node-C-Texts. Deshalb ist der Stopp immer aus:

- beim C-Text eines Connects;
- in einer Sitzung, die niemand liest: Connect-/Forward-Skript, laufender BBS-Forward, Node-Seite des
  Forward-Links der eigenen Box;
- für bekannte Stationen: eigene Stationen, der Node, Forward-Partner und Stationen mit TYP BBS in der User-DB;
- in der FWDNEG-Verhandlung, im Login-Dialog der Box und bei der Erstanmeldung.

Der gespeicherte OP-Wert bleibt dabei unverändert.

## 1. Setting

- `cli_sidestop`: lines per page, an int in the user DB entry of the call (`0` = off). A new user DB entry
  gets `20` (`UserDB/UserDBmain.py`); `0` applies only without an entry (`cliMain.cli_sidestop`). That default 20
  was the cause of P115 (a node C text longer than 20 lines). The command
  `OP <n>` sets it, `OP` without a number sets 0.
- The session's own value: while the call is not proven (claimed call, U3) or there is no entry, `OP` sets
  `_session_sidestop` for this session only, never the entry of the claimed call.
- The CLI types with a side stop: NODE, BOX and MCAST (`can_sidestop = True`). CONV, NONE and SYSOP have none;
  there the command `OP` does not exist (removed from the command set).

## 2. Paging

- Output longer than `cli_sidestop` lines: the first page goes out, the rest waits in the TX buffer, and the
  prompt `op_prompt_0` follows (`op_prompt_1` in mail lists, `_ss_state` 1). The CLI goes to state 7 (`_s7`).
- In state 7:

| Input | `_ss_state` 0 (normal output) | `_ss_state` 1 (mail list) |
|---|---|---|
| Return (empty line) | next page | next page |
| several Returns in one frame, nothing else (GCV-43) | one page per Return; spare Returns after the last page do nothing | same |
| `A` | buffer dropped, prompt, state 1 | same |
| `O` | rest without a stop, state 1 | – |
| `R …` | – | buffer dropped, the line runs as a command (read) |
| an abort command (`_check_abort_cmd`) | state 1 | state 1 |
| anything else (NB12.01) | the stop ends, the rest of the output is dropped, the line runs as a command (also Returns with a command in the same frame) | same |

- NODE and MCAST page only in state 1 (the command state). BOX pages in every state (`BoxCLI.send_output`), which is
  why the states without a person switch `can_sidestop` off themselves (section 3, rule 4).

## 3. Never a side stop (whatever `cli_sidestop` says)

The stored value stays; only the output of this session is not paged. Checked in this order (`no_sidestop()`):

1. **C-text** (PRIO 115). While the C-text state (`_s0`, also BOX re-greetings) sends, `ctext_unpaged()` sets
   `_ctext_sending`. A long C-text is never stopped.
2. **Script session** (PRIO 115, `script_session(conn)`). No person reads it:
   - `cli_type` starts with `Task:` (AutoConnTask: forward or connect script);
   - `bbs_connection` is set (a running BBS forward);
   - a local link whose other end is the box's forward over the own node (`is_local_link()` and
     `_wire.onward_detect`).
3. **Known station** (PRIO 116, `known_station_why(call, entries, node_call)`), base call, any SSID:
   - `own station`: one of the station configs or the node call (also over a local link);
   - `forward partner`: an entry in the BBS forward config (full call or base call);
   - `BBS in the user DB`: TYP `BBS` in the session's entry or in that of the base call.
   - A reason, once found, holds for the session. "None" is looked up again on the next output, because the
     user DB may learn TYP BBS from the station ID during the session.
   - One INFO line per session: `<call>: side stop off: <reason>`.
4. **BOX dialogue states without a person**: FWDNEG negotiation (`_fwdneg_start`, TESTBBS>BBS-65 N1), the user
   login dialogue of the box (`_USER_LOGIN_STATE`) and the new-user registration (state 9) set
   `can_sidestop = False` for the session. The first contact menu no longer switches it on again before FWDNEG.
5. **Fail-safe direction.** An error while checking (half-built connection, config or user DB not readable) gives
   "no special case": the side stop stays as set. This is deliberate: a stop too many hinders a person; a missing
   stop never breaks a session that a person reads.

## 4. Related: pair rule of the local link (PRIO 115)

`core/routing/local_link._pair_running` refuses a second local connect of the same pair ("busy, already linked").
Forward uplinks box > node (`connect_outgoing` without a destination, `onward_detect`) do not count for it, so the
sysop's local connect from the box's call to the node works while a forward runs or hangs. A second local connect
of the same pair is still refused.

## 5. Open points (for the review)

- **O1, dropped input in state 7** (table in 2, "anything else"): a line that is neither Return, `A`, `O` nor
  `R` is dropped, and the stop stays. For a person that is a lost command; for a program that 3 did not catch it
  is the PRIO 115 failure again. Proposal: end the stop (drop the buffer) and run the line as a command, as `R`
  already does in mail lists. DEV-Coordination decides (open for the TNN comparison), DEV-Core is for it; needs a test with a foreign station.
- **O2, "known" by the user DB:** TYP BBS is a claim of the user DB (from the station ID or entered by hand).
  It switches only the paging off, no right and no trust; so no security question. Security may confirm.
- **O3, MCAST:** has a side stop, but no session type of its own is excluded; probably correct (people read it).
- **O4, OP help** (`op.txt`) exists in de and en only; the other languages fall back to en.

## 6. Tests (for DEV-Testwache)

Exists:
- C-text over the real local link with a 40-line C-text: empty script, script partner, three tasks, GUI way;
  counter-check with a foreign station (`test_local_link_sidestop_p115.py`).
- BBS TYP, forward partner without TYP, own station, foreign station keeps the stop
  (`test_cli_sidestop_known_p116.py`).

Missing:
- a test for every row of the table in 2, above all "anything else" (O1);
- NODE paging only in state 1 versus BOX in every state;
- FWDNEG and the BOX login with `cli_sidestop` set (regression of TESTBBS>BBS-65).
