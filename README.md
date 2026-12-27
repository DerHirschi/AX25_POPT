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
**PoPT** is a modern, multi-platform terminal program for AX.25 Packet Radio.
It supports versatile connections such as KISS over TCP/Serial, AXIP over UDP and Linux AX.25 Devices.
Currently under development, tested on Python 3.11, it runs on Windows, Linux, MacOS, and 
Raspberry Pi.

### Requirements
- **Python 3.10 or higher** (e.g. Debian 12, Ubuntu 22.04, Raspberry Pi OS Bookworm or newer).
  Python 3.8/3.9: no longer supported (may run, not tested).
- Supported platforms: Windows, Linux, Raspberry Pi, MacOS

## Install on Linux (including Raspberry Pi)
#### Option 1: Install script (Debian, Ubuntu, Raspberry Pi OS)
Run it as a normal user (not with sudo; it asks for sudo only for the system packages):
``` sh
$ wget -O install_popt.sh https://raw.githubusercontent.com/DerHirschi/AX25_POPT/master/doc/Scripts/install_popt.sh
$ chmod +x install_popt.sh
$ ./install_popt.sh
```
German texts: `install_popt_de.sh` instead of `install_popt.sh`.

The script installs `git python3-tk python3-venv wget unzip`, clones PoPT into `./AX25_PoPT`
(or uses the PoPT folder it is started in), creates a venv with all Python packages,
`start_popt.sh`, `update_popt.sh` and a menu entry, and optionally installs awthemes (checked against a
fixed checksum). The branches for Fedora, Arch and SUSE are untested.

- Start: `./start_popt.sh` (without GUI: `./start_popt.sh --nogui`)
- Update: `./update_popt.sh` – asks for `master` (stable) or `ai-dev` (development), saves `data/` to
  `backups/` first and only touches the venv after git has succeeded.
- Server without GUI (24/7): see the example unit `doc/Scripts/popt.service` – its header shows the
  installation to `/opt/popt` with an own system user and the update way
  (`sudo systemctl stop popt`, `sudo -u popt /opt/popt/update_popt.sh master`, `sudo systemctl start popt`).
  IP over NET/ROM (TUN) after a reboot: `doc/Scripts/popt-tun.service`.
- Set up without a screen (PoPT stopped): `PoPT.py --nogui --setup --call MD1ABC --add-port AXIP,0.0.0.0,10093`,
  `PoPT.py --nogui --set-password MD2XYZ --for prp` (asks without echo), or set up on a PC and take it over
  with `--export-cfg FILE` / `--import-cfg FILE [--dry-run]`. Details: manual, chapter "Operation without GUI".

#### Option 2: Manual installation
``` sh
$ sudo apt-get install git python3-tk python3-venv
$ git clone https://github.com/DerHirschi/AX25_POPT.git
$ cd AX25_POPT
$ python3 -m venv venv
$ ./venv/bin/python -m pip install -r requirements.txt
```
**Sound and speech:** PoPT plays sounds itself (Linux: `pw-play`, `paplay` or `aplay`; one of them is almost
always there, otherwise install `alsa-utils`; MP3 also with `mpg123`, `ffplay` or `mpv`). Without a sound device
PoPT stays silent and only notes it in the log; without GUI (`--nogui`) PoPT does not load sound at all. Speech output uses the local system voice, on Linux
`espeak-ng` (`sudo apt-get install espeak-ng`). The Google voice (online, sends the text to Google) is optional:
`./venv/bin/python -m pip install gTTS` and set it in the config (`gui_cfg_sprech_engine = 'gtts'`).
Further optional packages (MySQL, Meshtastic, …) are listed at the end of `requirements.txt`.

## Run
``` sh
$ ./venv/bin/python PoPT.py
```
or `./start_popt.sh` after the install script.


## Install on MacOS (homebrew required):
``` sh
$ brew install python@3.12
$ brew install python-tk@3.12
$ brew install python-matplotlib
$ cd AX25_POPT
$ python3.12 -m venv venv
$ source venv/bin/activate
$ pip install -r requirements.txt
$ python PoPT.py
```

#### Leave Environment:
``` sh
$ deactivate
```

#### To Start PoPT in Environment:
``` sh
$ cd AX25_POPT
$ source venv/bin/activate
$ python PoPT.py
```

## Optional: Install awthemes

To enhance the visual appearance of PoPT, you can optionally install awthemes. Follow these steps:

1. Download the awthemes-10.4.0 package from:
   https://sourceforge.net/projects/tcl-awthemes/

2. Extract the contents of awthemes-10.4.0.zip into the data/ folder of your PoPT installation.

Note: the result must be the folder `data/awthemes-10.4.0/`. The install script does this for you and
checks the download against a fixed checksum.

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
- GPIO Functions (capable switch GPIO's on PI and other GPIO-Devices) (root rights needed)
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