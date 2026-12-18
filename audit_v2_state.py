#!/usr/bin/env python3
"""Run a structural SQLite integrity check on a PBTC V2 state database."""
import argparse
import json
from pbtc.v2_state_db import V2StateDB


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--datadir', required=True, help='directory containing v2-state.sqlite')
    args = parser.parse_args()
    db = V2StateDB(f"{args.datadir.rstrip('/')}/v2-state.sqlite")
    result = db.audit()
    print(json.dumps(result, indent=2, sort_keys=True))
    raise SystemExit(0 if result['ok'] else 1)


if __name__ == '__main__':
    main()
