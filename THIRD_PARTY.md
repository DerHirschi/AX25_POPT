# Third-party code and licences

PoPT itself is licensed under the MIT License (see `LICENSE.txt`). That does not change.
This file names the parts of PoPT that are taken over, adapted or modelled on code of other projects,
and the licences of those sources. It is a notice, not legal advice.

> **Kurzfassung (DE):** PoPT bleibt unter MIT. Die Module für NET/ROM, L4, FlexNet und den Routing-Kern sind
> strukturell aus TheNetNode-CB übernommen und verändert (Lizenz ALAS, NORD><LINK); für diese Teile gelten die
> Bedingungen der ALAS (nicht kommerziell, Weitergabe mit Quelltext und gleichen Rechten, Hinweis auf die Herkunft,
> wahlweise GPL). Jede betroffene Datei trägt eine Kopfzeile mit Verweis auf diese Datei. Weitere Fremdquellen
> stehen in Abschnitt 2.

## 1. TheNetNode-CB (licence: ALAS, NORD><LINK)

TheNetNode-CB (TNN) is a node software in C. Several PoPT modules are not copies of TNN source lines, but
structural translations into Python: the same split into functions, the same names for functions and variables,
the same order of steps and the same formulas; some user texts, table headers and error texts are taken over
word for word on purpose, so that users and evaluation scripts used to TNN find the same output.
In the sense of the ALAS these modules are parts of TNN "taken over in a changed form".

### 1.1 What the ALAS asks for (in our own words)

- Use is allowed only for non-commercial purposes.
- Whoever passes the software on, changed or not, must pass on the source code with it and give the recipients
  the same rights.
- Whoever takes over parts of the software, word for word or changed, must point this out clearly.
- Instead of the ALAS, a recipient may choose to use the software under the GNU General Public License.

For PoPT this means: the MIT License of PoPT covers PoPT's own code. The files listed in 1.2 contain parts that
come from TNN; for those parts the ALAS conditions above apply in addition (or, by choice, the GPL). In particular
the MIT permission for commercial use does not extend to these parts.

### 1.2 Affected files

Each of these files carries a header line that points to this file.

| File | What follows TNN |
|---|---|
| `ax25/ax25_flexnet/flexnet_l3.py` | FlexNet neighbour protocol: route query, call comparison, route messages, RTT answer |
| `ax25/ax25_netrom/netrom_l3.py` | NET/ROM layer 3: broadcasts, informing neighbours, INP broadcasts, L3RTT |
| `ax25/ax25_netrom/nrr.py` | NET/ROM route record (NRR): receive, request, user output |
| `ax25/ax25_netrom/l4.py` | NET/ROM layer 4 circuits: structure, SRTT and timer formulas, acknowledgements |
| `core/routing/routing_db.py` | routing core: quality smoothing, neighbour quality, best route, periodic service |
| `core/routing/cli_view.py` | ROUTES and NODES output: columns, formats and header lines |
| `ax25/ax25_netrom/codec.py` | single functions (INP broadcast decode) |
| `core/routing/local_measure.py` | single functions (local status) |
| `core/routing/admin.py` | parameter table with TNN names and numbers |
| `core/routing/ip/ip_router.py` | single functions (IP route) |
| `core/routing/ip/ip_codec.py` | single functions |
| `core/routing/ip/ip_view.py` | IP table headers |
| `fnc/ascii_graph.py` | header lines and grid logic of the graph output |
| `converse/commands.py` | command table in TNN order with TNN aliases |
| `converse/texts.py` | about 20 user messages ("*** ...") and time formats, word for word |
| `converse/hostcmds.py` | single rules of the host links |
| `cli/cli_commands/cli_cmd_routing.py` | syntax and error texts, word for word |
| `cli/cli_commands/cli_cmd_ip.py` | syntax and error texts, word for word |

Checked only on the surface so far (no header yet; a header is added if a closer check finds TNN structure):
`core/routing/auto_route.py`, `core/routing/l3_heard.py`, `core/routing/ip/ip_tables.py`,
`core/routing/ip/ip_inp.py`, `core/routing/ip/ip_ping.py`, `core/routing/ip/ip_ax25.py`,
`core/routing/ip/ip_netrom.py`, `core/routing/ip/ip_kernel.py`.

Other modules name TNN only as a reference for behaviour on the air or for interoperability (for example the
AX.25 layer 2, the status beacon, the TNB import, the local converse and the TNN commands of the CLI); they
contain no TNN structure and are not listed.

## 2. Other sources

| Part of PoPT | Source | Licence of the source | State in PoPT |
|---|---|---|---|
| `fnc/loc_fnc.py` (locator functions) | qth_locator_functions by 4X5DM, https://github.com/4x1md/qth_locator_functions | MIT | taken over; licence in `doc-other/qth_locator_functions-master/LICENSE` |
| `fnc/lzhuf.py` | LZHUF.C 1.0 by Haruyasu Yoshizaki and Haruhiko Okumura | freely distributed original (no licence text in the source) | translated to Python, authors named in the file |
| `bbs/bbs_fnc.py` `FBB_LZHUF` | F6FBB BBS | GPL-3.0-or-later | one parameter of the FBB variant |
| `bbs/bbs_constant.py`, `bbs/bbs_fwd_connection.py` | FBB forward protocol (answer list, also in paclink-unix) | protocol description | a short list of protocol answers |
| `ax25/ax25_ports/tnc_emu/tf_text.py` | TF 2.7 host mode texts (NORD><LINK) | NORD><LINK | message texts word for word, because hostmode programs parse them |
| `ax25/ax25_l2/ax25Kiss.py` | ampledata/kiss, https://github.com/ampledata/kiss | Apache-2.0 | idea and some docstrings; the code is rewritten |
| `fnc/gui_fnc.py` (4 functions), `gui/guiDualPortMon.py` | answers on Stack Overflow (URLs in the files) | CC BY-SA | small snippets, source URL in the file |
| `ax25aprs/aprs_is_override.py` | aprslib, https://github.com/rossengeorgiev/aprs-python | GPL-2.0-or-later | aprslib is imported as a library (`requirements.txt`); since R42 the module adds to it and copies no aprslib code |
| `fnc/crc_fnc.py` (AutoBIN/YAPP CRC) | 7PLUS | HAMWARE (non-commercial) | since R42 the table is computed from the CRC polynomial; no 7PLUS code left |
| `data/image/APRS_icons/`, arrow icons in `data/image/gui_png/` | aprs-symbols by Heikki Hannikainen (OH7LZB) and contributors, https://github.com/hessu/aprs-symbols | differs per symbol (e.g. CC BY-SA 2.0), see COPYRIGHT.md there | cut out from the symbol set |

Foreign specifications and documents in `doc-other/` keep the licence their authors gave them; they are not part
of PoPT's code.
