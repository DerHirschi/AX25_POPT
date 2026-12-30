![Python](https://img.shields.io/badge/python-3670A0?style=for-the-badge&logo=python&logoColor=ffdd54)

![Windows](https://img.shields.io/badge/Windows-0078D6?style=for-the-badge&logo=windows&logoColor=white)
![Linux](https://img.shields.io/badge/Linux-FCC624?style=for-the-badge&logo=linux&logoColor=black)
![Raspberry Pi](https://img.shields.io/badge/-RaspberryPi-C51A4A?style=for-the-badge&logo=Raspberry-Pi)
![MacOS](https://shields.io/badge/MacOS--9cf?logo=Apple&style=for-the-badge)

# P.ython o.ther P.acket T.erminal
### AX25 Terminal (AX25_POPT)

    $$$$$$$\   $$$$$$\     $$$$$$$\ $$$$$$$$|
    $$  __$$\ $$  __$$\    $$  __$$\|__$$ __|
    $$ |  $$ |$$ /  $$ |   $$ |  $$ |  $$ |
    $$$$$$$  |$$ |  $$ |   $$$$$$$  |  $$ |
    $$  ____/ $$ |  $$ |   $$  ____/   $$ |
    $$ |      $$ |  $$ |   $$ |        $$ |
    $$ |       $$$$$$  |   $$ |        $$ |
    \__|yton   \______/ther\__|acket   \__|erminal

## Overview
**PoPT** is a multi-platform terminal, node and mailbox program for AX.25 Packet Radio (KISS over TCP/serial,
AXIP over UDP, AGWPE, Linux AX.25 devices, Dire Wolf, Meshtastic/MeshCore and more, see "Functions").
It runs on Linux (also Raspberry Pi), Windows and macOS, with GUI, without GUI (server, service) or as a
remote GUI for a PoPT on another computer.

### Requirements
- **Python 3.8 or newer**, 3.10+ recommended (on 3.8/3.9 pip takes an older Pillow: 3.9 → 11.3.x, 3.8 → 10.4.0).
- GUI: tkinter (Debian/Ubuntu/Raspberry Pi OS: `python3-tk`). Without GUI no tkinter is needed.
- The install script needs Debian, Ubuntu or Raspberry Pi OS (apt); its dnf/pacman/zypper branches are untested.

## Quick start (Linux, Raspberry Pi)
``` sh
wget -O install_popt.sh https://raw.githubusercontent.com/DerHirschi/AX25_POPT/master/doc/Scripts/install_popt.sh
chmod +x install_popt.sh
./install_popt.sh            # asks: Full / Core only / GUI only, master / ai-dev
./AX25_PoPT/start_popt.sh
```

## Install
### Linux: install script (recommended)
Run it as a normal user, not with sudo: it shows every sudo command and asks before it runs it.
It clones PoPT into `./AX25_PoPT` (or uses the PoPT folder it is started in), creates `venv/`, writes
`start_popt.sh` and `update_popt.sh` and, with a desktop, a menu entry. German texts: `install_popt_de.sh`.

| Question | Choices |
|---|---|
| Variant | **Full** (station with GUI, `requirements.txt`) · **Core only** (station without GUI, server/Pi, `requirements-core.txt`, optional service) · **GUI only** (remote GUI for a PoPT elsewhere, `requirements-gui.txt`) |
| Branch | **master** (stable, default) · **ai-dev** (development, newest functions) |
| awthemes (GUI variants) | optional design, download from SourceForge, installed only if its fixed SHA-256 matches |
| Service (Core only) | **A** system service (own user `popt`, code read-only in `/opt/popt/app`) · **B** user service · **N** none |

- `./install_popt.sh --dry-run` shows every command and changes nothing.
- Without questions: `POPT_VARIANT=full|core|gui POPT_BRANCH=master|ai-dev POPT_SERVICE=A|B|N` (and
  `POPT_SUDO=yes` to allow sudo without a terminal).
- The choice is stored in `.popt_install`; `update_popt.sh` uses it.
- Meshtastic port type (optional, GPL-3.0, never bundled): Full and Core only ask "install Meshtastic support
  too?" (default no; without a terminal `POPT_MESHTASTIC=0|1`). `update_popt.sh` keeps it installed.
  By hand: `./venv/bin/python -m pip install -r requirements-meshtastic.txt`; remove: `pip uninstall meshtastic`
  and delete the line `POPT_MESHTASTIC=1` in `.popt_install`. Guide: `doc/meshtastic_install.txt`.

### Linux: by hand
``` sh
sudo apt-get install git python3-tk python3-venv     # without GUI: git python3-venv
git clone https://github.com/DerHirschi/AX25_POPT.git
cd AX25_POPT
python3 -m venv venv
./venv/bin/python -m pip install -r requirements.txt   # or requirements-core.txt / requirements-gui.txt
```
Optional packages (MySQL, Raspberry Pi GPIO, Meshtastic, gTTS) are listed as comments at the end of the
requirements files.

### macOS (Homebrew)
``` sh
brew install python@3.12 python-tk@3.12
cd AX25_POPT
python3.12 -m venv venv
./venv/bin/python -m pip install -r requirements.txt
./venv/bin/python PoPT.py
```

### Windows
Install Python 3.10+ from python.org (with tcl/tk), then in the PoPT folder:
``` bat
py -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
venv\Scripts\python PoPT.py
```
A stand-alone `PoPT.exe` (no Python needed) can be built with PyInstaller: `doc/exe/exe_bau.md`.

### awthemes (optional look)
The install script does it. By hand: unpack awthemes 10.4.0 (https://sourceforge.net/projects/tcl-awthemes/)
so that the folder `data/awthemes-10.4.0/` exists.

## Start
| Mode | Command | Notes |
|---|---|---|
| Full (core + GUI) | `./start_popt.sh` or `./venv/bin/python PoPT.py` | first start opens the setup wizard |
| Core only (no GUI) | `./venv/bin/python PoPT.py --nogui` or `PoPT_core.py` (also env `POPT_NOGUI=1`) | console prompt: [B] quit, [S] status; `--no-prompt` for scripts |
| GUI only (remote GUI) | `./venv/bin/python PoPT.py --remote` | asks host, port, call, password; runs next to a local PoPT |

`start_popt.sh` already adds `--nogui` (Core only) or `--remote` (GUI only) and passes further arguments on.
Other useful options: `--start-local` (skip the start choice), `--start-blocked` (no incoming connections for this
run), `--heartbeat MIN`. All options: `./venv/bin/python PoPT.py --help`.

### Set up without a screen
Console tools run instead of PoPT (stop PoPT first). `--setup` alone with `--nogui` (Core only:
`start_popt.sh` adds it) sets up and then **starts** PoPT; together with a tool such as `--add-port` it only
sets up and runs the tool.
``` sh
./start_popt.sh --setup --call MD1ABC --add-port AXIP,0.0.0.0,10093   # first setup + a port (without value: asks)
./start_popt.sh --set-password MD1ABC --for prp       # passwords ask without echo
./start_popt.sh --export-cfg FILE    /    --import-cfg FILE [--dry-run]
./start_popt.sh --get-cfg PATH       /    --set-cfg PATH VALUE
```
Details: manual (`doc/AX25_PoPT_en.pdf`), chapter "Operation without GUI".

### Headless with the remote GUI
A Core-only station can be run completely from a remote GUI. On the station (PoPT stopped):
``` sh
./start_popt.sh --setup --call MD1ABC --add-port AXIP,0.0.0.0,10093   # setup only, PoPT does not start
./start_popt.sh --set-password MD1ABC --for web --role admin   # account of the remote GUI, at least 12 characters
sh doc/Scripts/tls/tls_schluessel.sh                            # creates ~/popt_tls/cert.pem + key.pem, prints the fingerprint
./start_popt.sh --web gui on --web-host 0.0.0.0 --web-port 10094 \
    --web-tls "$HOME/popt_tls/cert.pem,$HOME/popt_tls/key.pem"
./start_popt.sh                                                 # or start the service
```
The log then names the address of the remote GUI listener (default port 10083, off and `127.0.0.1` by default).
On the other computer: `PoPT.py --remote` (or the menu "Connect to a remote PoPT …"), host, port, tick TLS,
call `MD1ABC` and the password; compare the fingerprint at the first connect. Ports and everything else can then
be set up in the remote GUI. TLS in detail: `doc/remote_gui_tls_en.md`. Without TLS, best keep the default `127.0.0.1` (leave out
`--web-host` and `--web-tls`) and reach it through an SSH tunnel (`ssh -L 10083:127.0.0.1:10083 <station>`, then
connect to `127.0.0.1`). Another address without TLS is accepted with a clear text warning: password and contents
then go through the network unencrypted, secrets stay masked (unless the switch `--web-secrets-plain` is on), a login from a public address is audited, and the
remote GUI asks before it connects without TLS to a public address.
Service A: run these steps as user `popt` in `/opt/popt/run`
(`sudo -u popt /opt/popt/app/venv/bin/python /opt/popt/app/PoPT.py ...`).

## PoPT as a service (Linux)
The install script (Core only, service A or B) does all of this; the unit files have the manual steps in their
header.

| File | Use |
|---|---|
| `doc/Scripts/popt.service` | system service A: user `popt`, `/opt/popt/app` (code, read-only) and `/opt/popt/run` (data), hardened |
| `doc/Scripts/popt-user.service` | user service B: runs as you from your PoPT folder (`systemctl --user`, `loginctl enable-linger` for a start without login) |
| `doc/Scripts/popt-xvfb.service` + `popt-gui.conf` | PoPT **with** GUI on a computer without screen (virtual display :42) |
| `doc/Scripts/popt-tun.service` | TUN device for IP over NET/ROM after a reboot |

``` sh
sudo systemctl status popt        # start | stop | restart; user service: systemctl --user status popt
journalctl -u popt                # console output; PoPT log: /opt/popt/run/data/logs/ (B: data/logs/)
```
Exit code 0 ends the service, 4 (restart from menu/PRP) lets systemd start it again.
`systemd-analyze security popt` shows the hardening.

## Update
``` sh
./update_popt.sh [master|ai-dev]      # without argument it asks
```
It checks that PoPT is not running, saves `data/` to `backups/popt_data_<time>.tgz` (last 5 kept), runs git
(fast-forward only) and touches the venv only after git succeeded. Service A:
`sudo systemctl stop popt`, `cd /opt/popt/app && ./update_popt.sh master`, `sudo systemctl start popt`
(as the owner of `/opt/popt/app`, never as `popt` or root).

## Sound and speech
PoPT plays sounds itself (Linux: `pw-play`, `paplay` or `aplay`; MP3 also with `mpg123`, `ffplay` or `mpv`).
Without a sound device it stays silent; without GUI it does not load sound at all. Speech uses the system voice
(Linux: `espeak-ng`); the Google voice (online) is optional: `pip install gTTS`.

## Functions

#### Supported AX.25 connection options:
- KISS via TCP (e.g. Direwolf)
- KISS via Serial (e.g. TNC, Linux AX.25 Device (kissattach))
- AGWPE Client
- AXIP via UDP
- AX25KERNEL (Linux AX.25 Device; no root, but the capability CAP_NET_RAW, see "Rights on Linux" below)
- TNC-EMU-TCP-SERVER (Pseudo TNC-Emulator Device to connect e.g. DOS-BOX (TFPCX).)
- TNC-EMU-TCP-CLIENT (Pseudo TNC-Emulator Device to connect e.g. Amiberry (AMIGA-Emulator) (AmigaTNC))
- TNC2-EMU (PoPT acts as a TNC2 with TheFirmware 2.7: WA8DED host mode, TF terminal mode, KISS; over TCP, PTY or serial)
- DIREWOLF (KISS via TCP, PoPT starts and watches Dire Wolf itself)
- MESHTASTIC / MESHCORE (AX.25 UI frames over a LoRa mesh; Meshtastic needs the optional package `meshtastic`;
  mesh chat window and console command MESH)
- TELNET (access to the node console over TCP/Telnet)
- Multiport TNC (via KISS Devices)

#### Rights on Linux
PoPT runs as a normal user; it never needs root. A few functions need one extra right:
- AX25KERNEL port: the capability `CAP_NET_RAW`. Never give it to the system Python, or every Python program on
  the computer gets raw sockets. Use a copy of the interpreter only for PoPT and start PoPT with it:
  `python3 -m venv --copies ~/popt-venv`, `sudo setcap cap_net_raw=ep ~/popt-venv/bin/python3`,
  `~/popt-venv/bin/python3 PoPT.py`. The interface call must differ from the PoPT call.
- Serial devices (KISS serial, 6PACK, TNC2-EMU serial, printer): the group `dialout` (printer on parallel/USB: `lp`).
- GPIO pins on a Raspberry Pi: access to `/dev/gpiochip*`, usually the group `gpio`. Sensor values (1-Wire,
  BME280 via the kernel IIO driver) are read from /sys and need no extra right.
- Kernel IP (console KERNELIF, Linux TUN): no right while running; root creates the TUN device once for the
  PoPT user, e.g. `ip tuntap add dev popt0 mode tun user <popt-user>`.
- A service port below 1024 (Telnet, web, mail servers) would need `CAP_NET_BIND_SERVICE`; use ports from 1024
  up instead (e.g. Telnet 4719).

#### Tools / Functions / Buildins
  <img src="https://repository-images.githubusercontent.com/600855071/e2db0bca-43d0-4c66-815c-0dad85c4d500" width="60%" height="60%"/>

- APRS
  - Weather stations window with graphs, weather statistics
  - Beacon Tracer
  - Private Message System / Short Message System
  - APRS Monitor with filter bar, packet details (path hop by hop, IGate/digi decision) and analysis
    (packets per minute, types, loudest stations, dupes, parser errors)
  - APRS Decoder for Monitor, overlay symbols
  - I-Gate
  - Digipeater (WIDE/TRACE)
- Port group, formerly Dual Port (two TNC's on the same frequency, e.g. a SDR on a different antenna; only one
  port sends at a time)
- MultiPort TNC via KISS
- RX-Echo (Packet echoing to another Port/Device)
- Environment variablen replacement for:
  - Beacon
  - Scheduled Auto PR-Mail
  - C-Text, Info-Text, ...
  - Additional Vars from:
    - 1-wire Sensors
    - System values and sensors ($cpuTemp, $load, $diskFree, BME280 via kernel IIO, GPIO inputs)
- PMS/BBS
  - S&F capable
  - BIN-Mail capable (compressed Mails (lzhuf))
  - Mail import
  - Remote Commands / CLI
  - Generates a network diagram of the forward routes 
  - Scheduled Auto Mail e.g.: Routingmails
    - Optional env-var replacement (e.g.: $uptime) 
- UserDB
  - Priv Tool for Baycom login procedure
- Comprehensive statistics for data traffic and AX-25network/BBS-network structures; statistics window with
  ports, routing, MCast, APRS, sensors and security (incl. audit of admin actions)
- Security: IP bans, call block list, event log and system schema (Tools > Security)
- NetRom decoder
- Routing (NET/ROM, INP, FlexNet), IP over NET/ROM, Node/Digi Functions
- MCast Server (Multicast Server for AXIP)
- Remote Commands / CLI
  - Rights Level Management
  - SYSOP Rights-Level with SYS
- GPIO Functions (switch GPIOs on a Pi and other GPIO devices; group `gpio`, see "Rights on Linux")
- 1-Wire temperature sensors and other sensors (sensor data can be embedded in C-Text/I-Text/Beacon)
- Pipe-Tool 
  - Certain traffic or connections can be redirected to a file
  - Certain connections can be redirected to a TCP-Server
  - Certain connections can be redirected to a TCP-Client
  - Certain connections can be redirected to a Serial Device
- Filetransfer
  - YAPP / YappC (with resume)
  - AutoBin (with resume)
  - DIDADIT
  - Bin
  - Textmode
  - Safe reception: accept list, size limit, clean file names (by default only from known calls)
  - File area: offer files for download (console command FS)
  - Auto RNR-Mode (File transfer is paused by RNR state when other radio traffic is detected)
- Converse (TNN conversd style, host links to other converse hosts)

#### QTH Locator Functions:
- Author: 4X5DM
- Source: https://github.com/4x1md/qth_locator_functions
- License location: doc-other/qth_locator_functions-master/LICENSE

#### Supported languages:
- German
- English
- Dutch   (Thanks to (NL1NOD (CB-Call)) Patrick for the Dutch translation)
- French  (Thanks to ClaudeMa)
- Spanish (Thanks to EA2SPS(HAM-Call) Santi for the Spanish translation)
- Portuguese (Thanks to CT1DRB(HAM-Call) David for the Portuguese translation)
  #### Partial translated (AI-Generated) (Fallback to English)
  - Czech
  - Polish
  - Italian
  - Russian
  - Ukrainian

#### Keybindings:
- ESC > New Connection
- ALT + C > New Connection
- ALT + D > Disconnect
- F1 - F10 > Channel 1 - 10
- F12 > Monitor Mode
- CTRL + plus > increase Text size
- CTRL + minus > decrease Text size
- SHIFT+F1 – SHIFT+F12 > F-Text (Macro Text)

#### File ext in Station Profile Folder (data/usertxt/<USER CALL>):
- *.ctx > C-Text
- *.btx > Bye-Text
- *.atx > News-Text
- *.itx > Info-Text
- *.litx > Long Info-Text
- *.popt > Programm Data Files (Don't change !) 


## Credits / Origin
- PoPT is written by its author and has been substantially reworked and extended with the help of AI tools
  (not fully AI-generated).
- The PoPT logo (`popt.png`) is AI-generated.
- APRS symbols in `data/image/APRS_icons/` and the arrow icons in `data/image/gui_png/`: cut out one by one by the author from the APRS symbol set
  https://github.com/hessu/aprs-symbols by Heikki Hannikainen (OH7LZB) and contributors. Licenses differ per
  symbol (e.g. CC BY-SA 2.0 for the OH7LZB originals); see COPYRIGHT.md in that repository.
- Partial translations are AI-generated (see "Supported languages").
- Parts of the NET/ROM, L4, FlexNet and routing core modules are adapted from TheNetNode-CB (licence ALAS,
  NORD><LINK); these and other third-party sources are listed in [THIRD_PARTY.md](THIRD_PARTY.md).

## Community & Support
- **Forum:** [Further Information](https://lk0nod.de/forum/forum-264.html)
- **Telegram:** [PoPT Support](https://t.me/poptsupport)
- **X:** [@AX25_PoPT](https://x.com/AX25_PoPT)

  <img src="https://github.com/DerHirschi/AX25_POPT/blob/master/popt.png?raw=true" width="20%" height="20%"/>

```    
    8b   d8 888b. d88b .d88b.    db  Yb        dP  Sysop: Manuel
    8YbmdP8 8   8 " dP YPwww.   dPYb  Yb  db  dP  QTH: Salzwedel - JO52NU
    8  "  8 8   8  dP      d8  dPwwYb  YbdPYbdP  BBS: MD2BBS.#SAW.SAA.DEU.EU
    8     8 888P' d888 `Y88P' dP    Yb  YP  YP  QRV: 27.235 MHz / LoRa 868
                                               Web: packetradio-salzwedel.de
    PR-Mail:  MD2SAW@MD2BBS.#SAW.SAA.DEU.EU
    E-Mail:   cb0saw@e-mail.de
    Terminal: MD2SAW via CB0SAW
    CB0SAW Teamspeak3-/I-Net-/HF-Gateway/I-Gate AXIP: cb0saw.ddnss.de U 8093
```    

## Contribute
PoPT is under active development. 
Feedback, bug reports, and contributions are welcome! 
Check it out on [GitHub](https://github.com/DerHirschi/AX25_POPT).

#### Console help pages
Every console command needs a help page `data/help/<lang>/<key>.txt` (format: `data/help/README.txt`).
For new commands, `python3 tests/cli_gen.py` (run in a test copy) creates the missing EN/DE page
skeletons and keeps the default right lists in step; `--check` only reports. The skeletons contain
TODO marks, so `tests/test_cli_help_files.py` fails until they are replaced by real text.