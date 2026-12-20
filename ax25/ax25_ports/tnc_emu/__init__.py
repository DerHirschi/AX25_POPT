"""
TNC2 emulator (port type 'TNC2-EMU', DEV-TNC, PRIO 29).

PoPT behaves like a TNC2 with "The Firmware" 2.7: TF terminal mode, WA8DED hostmode (with XHOST) and
KISS/SMACK after "ESC @K". Specification: doc/specs/tnc_emu_spec.txt.

Own implementation; behaviour derived from the TF/WA8DED documentation. No TF code or tables copied
(TF: "free for non-commercial usage", PoPT: MIT). Only the message strings are kept verbatim because
hostmode programs parse them.

Modules without PoPT dependency (testable alone): tfparse, tf_text, channels, hostmode, commands, session.
The only module that touches PoPT objects is the core adapter (adapter.CoreAdapter is its interface).
"""
