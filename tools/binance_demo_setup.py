#!/usr/bin/env python3
"""Securely store Binance Futures Demo credentials.

Run interactively in your own terminal. Input is hidden and is never sent to
the assistant, printed, logged, or written to the repository.

    python tools/binance_demo_setup.py
"""
import getpass
import os
import pathlib
import sys

PATH = pathlib.Path.home() / '.config' / 'vizhi-edge' / 'binance-demo.env'


def _read(label):
    value = getpass.getpass(label)
    value = value.strip()
    if not value or '\n' in value or '\r' in value:
        raise SystemExit('empty or invalid value; nothing was saved')
    if any(c in value for c in ('"', "'", '\\')):
        raise SystemExit('value contains an unsupported quote or backslash; nothing was saved')
    return value


def main():
    print('Binance Futures DEMO credentials only. Never paste production keys.')
    key = _read('1. Enter Binance API Key: ')
    secret = _read('2. Enter Binance Secret Key: ')
    PATH.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(PATH.parent, 0o700)
    fd = os.open(PATH, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as fh:
        fh.write('# Binance Futures Demo (https://demo-fapi.binance.com)\n')
        fh.write(f'BINANCE_DEMO_API_KEY={key}\n')
        fh.write(f'BINANCE_DEMO_API_SECRET={secret}\n')
    os.chmod(PATH, 0o600)
    print(f'Saved to {PATH} (chmod 600). No keys were printed.')
    return 0


if __name__ == '__main__':
    sys.exit(main())
