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
- **Installer (Linux):** Python 3.10 or higher (Debian 12, Ubuntu 22.04, Raspberry Pi OS Bookworm or newer).
- **PoPT code:** runs from Python 3.8 – on Python 3.8/3.9 only with the manual installation below;
  `requirements.txt` then installs an older Pillow (10.x/11.x) automatically.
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

#### Option 2: Manual installation
``` sh
$ sudo apt-get install git python3-tk python3-venv
$ git clone https://github.com/DerHirschi/AX25_POPT.git
$ cd AX25_POPT
$ python3 -m venv venv
$ ./venv/bin/python -m pip install -r requirements.txt
```
This also works on Python 3.8/3.9 (e.g. Debian 11, Ubuntu 20.04).

**notice:** If there are problems with sound (playsound3): install a player such as `gstreamer1.0-tools`,
`ffmpeg` or `mpv`.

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
- AX25KERNEL (Linux AX.25 Device) (root rights needed)
- TNC-EMU-TCP-SERVER (Pseudo TNC-Emulator Device to connect e.g. DOS-BOX (TFPCX).)
- TNC-EMU-TCP-CLIENT (Pseudo TNC-Emulator Device to connect e.g. Amiberry (AMIGA-Emulator) (AmigaTNC))
- Multiport TNC (via KISS Devices)

#### Tools / Functions / Buildins
  <img src="https://repository-images.githubusercontent.com/600855071/e2db0bca-43d0-4c66-815c-0dad85c4d500" width="60%" height="60%"/>

- APRS
  - Weather data evaluation
  - Beacon Tracer
  - Private Message System / Short Message System
  - APRS Monitor
  - APRS Decoder for Monitor
  - I-Gate
  - Digipeater (WIDE/TRACE)
- Dual Port (for two TNC's on same Frequency e.g. a SDR on a different Antenna)
- MultiPort TNC via KISS
- RX-Echo (Packet echoing to another Port/Device)
- Environment variablen replacement for:
  - Beacon
  - Scheduled Auto PR-Mail
  - C-Text, Info-Text, ...
  - Additional Vars from:
    - 1-wire Sensors 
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
- Comprehensive statistics for data traffic and AX-25network/BBS-network structures
- Security: IP bans, call block list, event log and system schema (Tools > Security)
- NetRom decoder
- Node/Digi Functions (No NetRom Routing)
- MCast Server (Multicast Server for AXIP)
- Remote Commands / CLI
  - Rights Level Management
  - SYSOP Rights-Level with SYS
- GPIO Functions (capable switch GPIO's on PI and other GPIO-Devices) (root rights needed)
- 1-Wirer Temperatur Sensors (Sensor data can be embedded in C-Text/I-Text/Beacon)
- Pipe-Tool 
  - Certain traffic or connections can be redirected to a file
  - Certain connections can be redirected to a TCP-Server
  - Certain connections can be redirected to a TCP-Client
  - Certain connections can be redirected to a Serial Device
- Filetransfer
  - YAPP
  - AutoBin
  - Bin
  - Textmode
  - Auto RNR-Mode (File transfer is paused by RNR state when other radio traffic is detected)
- Local Converse-Mode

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