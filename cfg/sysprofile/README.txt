System profiles of foreign software (PRIO 62)
=============================================

One file per software, <id>.ini, id = a-z, 0-9, '.', '-' (1 to 32 characters, not starting with '.'
or '-'). A profile only describes forms: how a remote station shows its prompt, its login challenge,
its texts. Rights, passwords and the check that a prompt belongs to the called station stay in the
code; no profile can change them.

Where
  cfg/sysprofile/<id>.ini            shipped with PoPT, versioned
  data/userdata/sysprofile/<id>.ini  your own profiles and changes; the same id changes a shipped
                                     profile key by key. Read again within about 10 seconds after a
                                     change, no restart.

Rules for shipped profiles
  * No user data: no calls except MD<n>xxx and placeholders like <CALL> and <ALIAS>, no IP addresses
    except 192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24, no ports except 10093 and up, no
    passwords, names, QTH or locators (tests/test_sysprofile_no_userdata.py checks it).
  * Only what we observed ourselves, in our own words. No help texts, command tables or other text
    taken from the documentation or the source of the foreign software.
  * Every value at most 80 characters.

Format
  INI, UTF-8. Comments only as whole lines starting with # or ;. No comment at the end of a line,
  no %-variables. Text with blanks stands in double quotes; the quotes are removed.

  [profile]
  format   = 1              required (in a file of your own only for a new id)
  name     = text           shown name
  family   = TNN            catalog: BPQ XROUTER TNN-CB TNN-BCM TNN FBB OPENBCM BAYCOM POPT
                            FLEXNET JNOS XNET URONODE OTHER
  role     = NODE           catalog: NODE BBS SYSOP CONV DIGI
  extends  = tnn            inherits everything, this file replaces single keys (at most 3 levels)
  versions = >=1.79, <1.80  operators >= < ==; empty = every version

  [detect]                  how the profile is recognised; one rule per line, more lines indented:
  banner  = startswith "SOME-NODE"
            contains "NODE"
  ident   = equals "SOMENODE"    name from the station ident {...} or [...]
  sid     = startswith "SOMEBBS-"
  nr_type = equals "N+"
  version = after "Version "     reads the version behind this word
  Comparisons: startswith contains endswith equals (version: after), upper and lower case are
  the same. No regular expressions. In a child profile a key replaces the rules of the parent for
  this key; an empty key switches them off.

  [prompt]
  style        = catalog: gt alias_gt tnn_de two_line brace tnn_mod xnet arrow bcm fbb bpq_bbs unknown
  reply_prefix = catalog: none alias_gt alias_brace
  line_end     = catalog: CR CRLF LF
  charset      = catalog: ascii cp437 latin1 utf8

  [login]
  style        = catalog: tnn_pos fbb_pos_md5 bpq_password bpq_sysoph xrouter_matrix popt_legacy none
  cmd             = SYS       login command of the remote station
  answer_form     = catalog: chars (only the characters) cmd_chars (command, blank, characters)
  prompt_end      = catalog: > }
  fill_ok         = yes/no    the answer may hide the characters between fill characters
  fake_answers_ok = yes/no    extra wrong answers are accepted (the sysop's setting wins)
  leading_zero    = yes/no    positions come with a leading zero (08)
  md5             = yes/no
  ok_text         = Ok        text of a successful login, empty = none
  How the challenge is recognised and answered stays in the code.

  [connect] [commands] [forward] [converse] [features] [quirks]
  read by the parts of PoPT that use them; described when they do.

  A value outside its catalog is ignored (the code keeps its default; for the login that means: no
  answer). A broken file is skipped with one warning in the log; generic always exists.
