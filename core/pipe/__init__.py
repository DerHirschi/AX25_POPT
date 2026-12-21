"""
Pipe tool, new (PRIO 60 P3b, planung/PIPE/SKIZZE_P3b.md): backends, bounded buffers and (from S4) one loop thread
for all pipes. Built step by step next to the old ax25/ax25_util/ax25UI_Pipe.py, which keeps running until S6.
Tk-free, no ax25 imports at module level. Python >= 3.8.
"""
