""""""
""" Sound Files """
CFG_sound_DICO      = '//data//sound//disco_alarm.wav'
CFG_sound_CONN      = '//data//sound//conn_alarm.wav'
CFG_sound_RX_BEEP   = '//data//sound//rx_beep.wav'
CFG_sound_BELL      = '//data//sound//bell.wav'
CFG_sound_APRS_MAIL = '//data//sound//new_aprs_mail.wav'
CFG_sound_BBS_MAIL  = '//data//sound//new_bbs_mail.wav'

""" Speech engines (constants only; sound.speech keeps the old names as aliases, R63) """
ENGINE_LOCAL        = 'local'       # system voice (default)
ENGINE_GTTS         = 'gtts'        # Google, online: sends the text to Google
ENGINES             = (ENGINE_LOCAL, ENGINE_GTTS)
