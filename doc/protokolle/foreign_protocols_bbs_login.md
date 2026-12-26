# Foreign protocols: BayCom and MD5 passwords (SYS, BBS login, S&F)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, written by DEV-Doku from the code; reviewed by DEV-BBS (BBS>DOKU-6) |
| Version | document 2026-12-21, based on VER 2.127.44 (round 27 in the integration branch of round 28) |
| Owner | DEV-BBS (BBS login, S&F), DEV-CLI (SYS login) |
| Code | `cli/cli_main/login_pw.py` (challenge, check, prompt recognition), `cli/cli_main/BaycomLogin.py` (client: SYS and auto login), `cli/cli_main/BaycomLoginServer.py` (server: SYS on the node), `bbs/bbs_user_login.py` (BBS user login, call lock), `bbs/bbs_fwd_pw.py` (S&F password), `cli/cli_frontends/cliBOX.py` (`ALTER`, login flow) |
| Layer | application layer over any connected path (AX.25, NET/ROM L4, Telnet) |
| Tests | `tests/test_login_pw.py`, `tests/test_bbs_user_login.py`, `tests/test_bbs_fwd_pw.py`, `tests/test_bbs_fwd_pw_flow.py` |

Placeholders: calls `MD1BBS`, `MD2BBS`, `MD3ABC`; passwords are never shown, only their length.

## Kurzfassung (Deutsch)

PoPT kennt die beiden in Packet Radio üblichen Passwort-Verfahren. **BayCom**: Die Gegenstelle nennt 5 Stellen des
Passworts, die Antwort enthält diese 5 Zeichen, gern versteckt zwischen Zufallszeichen. Das schützt nur gegen
Ausprobieren: Wer mithört, sammelt mit der Zeit das Passwort. **MD5**: Die Gegenstelle schickt 10 Zufallsziffern in
eckigen Klammern, die Antwort ist MD5(Ziffern + Passwort) als 32 Hex-Zeichen. Das Passwort geht nie über die Luft.
PoPT nutzt die Verfahren an drei Stellen: **SYS** (Sysop-Login an einem fremden Knoten, auch automatisch),
**BBS-Login** der Nutzer an der PoPT-BBS (pro Nutzer mit `ALTER`, ab Werk aus) und **S&F-Passwort** beim
Weiterleiten zwischen Mailboxen (pro Partner, ab Werk aus). MD2 kennt PoPT nicht. Gegen eine laufende OpenBCM-,
FBB- oder TNN-Station ist das noch **nicht getestet**; für den BPQ-Knoten liegt ein Mitschnitt zugrunde.

## 1. The two procedures

| | BayCom | MD5 |
|---|---|---|
| Challenge | 5 numbers, positions in the password from 1, e.g. `MD2BBS> 9 19 27 12 38` | exactly 10 digits in brackets, e.g. `MD2BBS> [1234567890]` |
| Answer | the 5 characters in that order, anywhere in the line; only the first 80 characters count | MD5 of digits + password, 32 hex digits (RFC 1321); the first 32-hex token of the line counts, case does not matter |
| On the air | each answer gives away 5 characters of the password | the password never goes out |
| Fake answers | usual: the client sends several answers, only one is right | not needed |

Rules PoPT keeps as the server (it makes the challenge):

- BayCom asks for 5 **different** positions and never for a blank. A password with fewer than 5 usable
  characters gets repeated positions instead of a lockout. A password that is only blanks cannot be asked.
- The MD5 challenge comes from the system's secure random source; the answer is compared in constant time.
- One answer per challenge. A second guess needs a new challenge.
- Passwords are encoded as Latin-1 for MD5, as UTF-8 only if Latin-1 cannot hold them.
- User passwords are at most 39 characters (as OpenBCM).

Prompt recognition as the client (it answers): PoPT answers only the **last non-empty line**, and only if it is the
prompt of the station it called and holds nothing but the challenge. Accepted prompt forms:

| Form | Example |
|---|---|
| mailbox (OpenBCM, FBB) | `MD2BBS> 9 19 27 12 38` or `MD2BBS> [1234567890]` |
| node with alias before the call | `ALIAS:MD2BBS> 9 19 27 12 38` |
| node with alias after the call | `MD2BBS-1:ALIAS> 9 19 27 12 38` |
| BPQ node | `ALIAS:MD2BBS} 9 19 27 12 38` |
| FBB, both in one line | `MD2BBS> 12 53 45 28 92 [0852415395]` (PoPT takes the part that fits its procedure) |
| old PoPT node | `Enter password chars> 2 5 1 4 3` (BayCom only, manual SYS only) |

A line from any other station, or with more text than the challenge, gets no answer. MD5 is never answered without
the expected call. This keeps a third station from using PoPT as an oracle.

## 2. SYS: sysop login at a foreign station

Set in the User DB under the entry of the remote station: password, procedure (BAYCOM or MD5), number of answers,
fill length and the login command (default `SYS`). The login runs manually from the connection or automatically
after the connect.

| Point | Behaviour |
|---|---|
| Auto login | only on PoPT's own outgoing connection to that very call, never on an incoming one |
| BayCom answers | as set: one real answer at a random place among fake answers, each padded with random characters up to the fill length |
| MD5 | exactly one answer, no fake answers |
| BPQ node | recognised by the `}` prompt; one answer `PASSWORD <5 characters>`, no fill, no fake answers (BPQ takes the line as it is). Success is `ALIAS:CALL} Ok`; a wrong answer gets no reply |
| after all answers | PoPT stays silent |

SYS on the PoPT node itself (PoPT is the server): BayCom only, prompt `Enter password chars> n n n n n`. The prompt has
no call in front of it, so a client that wants the station prompt (see the table above) may not answer it
automatically. After 5 challenges without success on one connection, SYS is refused until the next connect.
A wrong answer is accepted without any message, as fake answers are normal. Only a series of more than 20 wrong
answers from one call, counted across connections, gives one warning line and one report to the security system.

Silent brake (HAERTE R40 MUSS-1, `cli/cli_main/BaycomLoginServer.py`): per base call, across connections, always
on (also without the security system):

- From the 5th compared wrong answer in a row (`SYS_BRAKE_FREE` 5) the next answers are **not compared** for 30 s
  (`SYS_BRAKE_BASE_S`), doubling with each further compared miss, at most 1 hour (`SYS_BRAKE_MAX_S` 3600 s).
- While braked even the right answer does not get in. The station still gets its challenge and sees no difference:
  no text, no log line, no report. Answers during the brake are not compared, so they do not raise it.
- Only a successful login resets the count. At most 1000 calls are kept (oldest first out).

## 3. BBS login of users at the PoPT BBS

Off by default and set per user, always on the entry of the base call (another SSID does not get around it).

| Command | Effect |
|---|---|
| `A` | shows whether a password is set and the procedure |
| `A PW <text>` | sets the password; a second `A PW` **appends** (a long password over several lines, as OpenBCM), at most 39 characters |
| `A PW OFF` or `A PW` | deletes the password, login without password |
| `A LO MD5`, `A LO BAYCOM`, `A LO OFF` | procedure; `A LO` without a value suggests MD5. MD5 and BAYCOM need a stored password first (else PoPT answers with the hint to use `A PW` first); BAYCOM needs at least 5 characters besides blanks, and PoPT says that BAYCOM does not protect against listening |

The login itself: after the connect the BBS sends the challenge as a prompt line (`MD1BBS> 9 19 27 12 38` or
`MD1BBS> [1234567890]`). A wrong answer ends the connection, as in OpenBCM. Further points:

- Over radio, 5 failed logins of one call within 1 hour lock that call for 1 hour. Over Telnet the waiting time of
  the security system counts instead, so a faked call cannot lock out the real user; the call lock applies over
  Telnet only when the security system is off or fails. The lock is kept in memory only and is lifted by a restart
  of PoPT; lasting locks are set by the sysop in the security locks.
- The waiting times of the security system apply on top. A login that is still open when another session of the
  same call fails counts as failed without being checked.
- If the User DB entry cannot be read, the login is refused and the session ends with "Login not possible right
  now" (fail closed).
- If the security system fails, the login is not refused; the call lock (5 failures in 1 hour) applies instead,
  also over Telnet.
- Configured forward partners get no user login; for them the S&F password of section 4 applies.
- A BBS that answers the challenge with its SID is not counted as a failed login; it is refused as a forward.
  This holds also with an S&F answer behind the SID: such a line is never checked against the login password.
- With FWDNEG on ("Aushandlung annehmen", R44), the PoPT SID comes on its own line before the challenge, and the
  answer `FWDNEG <n>` (exactly so) starts the forward negotiation instead of the login; B disconnects after it. A
  failed access there counts as a failed login (`bbs_fwdneg.md` 3.1, 6.3).
- The sysop at the terminal and the loopback path are never asked and never locked.
- The **first** password can only be set by a user whose call is proven: over Telnet with their own Telnet password
  (also via NODE → BBS). Otherwise the sysop sets it in the User DB editor. Changing a stored password or the
  procedure needs the BBS login of this connection first, or a call proven over Telnet with its own Telnet
  password (the login mode of that Telnet login counts).
- Over radio PoPT points out that the password was readable for everyone. Use a long random password for MD5.
- The answer and the password are never logged.

## 4. S&F password between mailboxes

Set per forward partner: procedure `OFF` (default), `BAYCOM` or `MD5` in the forward settings; the password is the
BBS password of the partner in the User DB (as OpenBCM `SETUSER <box> PW`). Line format as OpenBCM:

| Direction | Line |
|---|---|
| called box sends its SID and the challenge | BayCom `[PoPTBOX-<VER>-<flags>$]  7 23 49 87 34` (each position with a leading blank); MD5 `[PoPTBOX-<VER>-<flags>$] [1234567890]` |
| calling box answers with its SID and the answer | BayCom: SID, a blank, then 6 blocks of 5 characters, one of them the answer; MD5: SID, a blank, 32 hex digits |
| wrong or missing answer | `*** pw failure`, the called box disconnects |

- The SID of PoPT is `[PoPTBOX-<VER>-<flags>$]`: `BBS_SW_ID` (`cfg/constant.py`), the full version `VER` (e.g.
  `2.127.82`) and the feature flags, built by `bbs_fnc.generate_sid` (`bbs_forward.md` 2.1).
- Procedure set but no usable password for the partner: the forward fails closed and an error is logged.
- If the security system fails, an incoming forward with S&F password is refused; the partner tries again later.
- One check per challenge.
- The SID line may be at most 118 characters (as OpenBCM).
- The calling side answers only a challenge of the procedure set for this partner.

## 5. Deviations and limits

| # | Point | Note |
|---|---|---|
| B1 | no MD2 | FBB's MD2 number in `[…]` is ignored, only BayCom or MD5 is answered |
| B2 | node SYS prompt without call | PoPT's own SYS server uses the old prompt `Enter password chars>`; it is BayCom only |
| B3 | silent wrong SYS answers | no error text, as fake answers are normal; only a long series is noticed |
| B4 | BBS login lock in memory | over radio 5 failures in 1 h → 1 h lock, until restart (over Telnet the security wait counts); lasting locks via the security locks |
| B5 | strict client | PoPT answers only the prompt of the called station with nothing but the challenge; a station that puts more text in the same line gets no automatic answer |

## 6. Compatibility

| Station | SYS / user login | S&F password | State |
|---|---|---|---|
| OpenBCM | prompt and procedures as described in its manual | line format as OpenBCM | not tested against a running OpenBCM |
| FBB | combined prompt recognised | – | not tested |
| TNN | node prompts with alias recognised; 80-character limit and different positions as TNN | – | not tested |
| BPQ32 node | `PASSWORD` login with `Ok` check | – | built from a recorded session of BPQ32 4.09b; not tested live |
| PoPT | both sides | both sides | tested in the unit tests above |

Sources (by title): OpenBCM manual (password chapters), FBB documentation, TNN source, BPQ32 documentation of the
`PASSWORD` command, RFC 1321.
