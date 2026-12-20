#!/usr/bin/env python3
"""Export the public fields of the PoPT user database (data/UserDB.json) to a CSV file.

Only the fields in PUBLIC_FIELDS are written (whitelist): passwords, hashes, rights, AXIP addresses and
other private fields never end up in the file, also not when PoPT adds new fields later.

Usage:  python3 exportUserDBtoCSV.py [--db data/UserDB.json] [--out output.csv] [--sep "|"]
Default for --db: data/UserDB.json of the PoPT folder this script belongs to (doc/Scripts/../../).
"""
import argparse
import csv
import json
import os
import sys

PUBLIC_FIELDS = [
    'Alias', 'TYP', 'Name', 'Land', 'ZIP', 'QTH', 'LOC', 'Lat', 'Lon',
    'PRmail', 'Email', 'HTTP', 'NODE', 'BBS', 'Other', 'Sysop_Call',
    'QRG1', 'QRG2', 'QRG3', 'QRG4', 'QRG5', 'Software',
    'last_edit', 'last_conn', 'Connects',
]


def default_db() -> str:
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.normpath(os.path.join(here, '..', '..', 'data', 'UserDB.json'))


def cell(value) -> str:
    if value is None:
        return ''
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)           # numbers (e.g. negative Lat/Lon) stay numbers
    if isinstance(value, (list, tuple)):
        text = ','.join(str(v) for v in value)
    else:
        text = str(value)
    # values partly come from other stations: never let a spreadsheet run them as a formula
    if text[:1] in ('=', '+', '-', '@', '\t', '\r'):
        text = "'" + text
    return text


def main() -> int:
    parser = argparse.ArgumentParser(description='Export public fields of data/UserDB.json to CSV.')
    parser.add_argument('--db', default=default_db(), help='path of UserDB.json')
    parser.add_argument('--out', default='output.csv', help='CSV file to write')
    parser.add_argument('--sep', default='|', help='field separator (default: |)')
    args = parser.parse_args()

    try:
        with open(args.db, 'r', encoding='utf-8') as inp:
            user_db = json.load(inp)
    except (OSError, ValueError) as ex:
        print(f'Cannot read {args.db}: {ex}', file=sys.stderr)
        return 1
    if not isinstance(user_db, dict):
        print(f'{args.db} is not a PoPT user DB', file=sys.stderr)
        return 1

    with open(args.out, 'w', encoding='utf-8', newline='') as csv_file:
        wr = csv.writer(csv_file, delimiter=args.sep)
        wr.writerow(['Call'] + PUBLIC_FIELDS)
        for call in sorted(user_db):
            entry = user_db[call] if isinstance(user_db[call], dict) else {}
            wr.writerow([call] + [cell(entry.get(k)) for k in PUBLIC_FIELDS])
    print(f'{len(user_db)} entries written to {args.out}')
    return 0


if __name__ == '__main__':
    sys.exit(main())
