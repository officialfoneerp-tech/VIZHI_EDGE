"""Diagnose a Gate.io API key's SCOPE, read-only. Never prints the key.

Gate.io has no endpoint that reports a key's permissions, so scope is inferred
from how the API answers. This prints the exact Gate.io error label behind each
answer, which is what tells "Trade permission missing" apart from "IP not
allowed" - the adapter reports both as an authentication-class refusal.

    set GATEIO_API_KEY / GATEIO_API_SECRET in the environment
    python tools/gateio_key_scope.py

Places NO order. The trade probe cancels order id "1", which cannot exist (Gate
ids are 9+ digits); with no open orders on the account there is nothing it could
cancel. Nothing is written anywhere.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import ccxt                                                       # noqa: E402
from core import exchange_errors as xerr                          # noqa: E402
from core.gateio_handler import GateioHandler                      # noqa: E402

CFG = {'market_type': 'futures', 'dry_run': False,
       'risk': {'leverage': {'default': 10}, 'margin_mode': 'isolated'}}

# A timeout says nothing about a key's permissions, so those answers are retried
# rather than reported as a scope verdict.
RETRYABLE = (xerr.NETWORK, xerr.EXCHANGE_UNAVAILABLE, xerr.RATE_LIMIT)


def describe(exc):
    label = xerr.gate_error_label(exc) or '(no label)'
    return f'{type(exc).__name__} / label={label} / category={xerr.classify_exchange_error(exc, "gateio")}'


def attempt(fn, tries=3, pause=4.0):
    """Run fn(), retrying only while the failure is a transport one. Returns
    (value, None) or (None, exception)."""
    last = None
    for i in range(tries):
        try:
            return fn(), None
        except Exception as e:
            last = e
            if xerr.classify_exchange_error(e, 'gateio') not in RETRYABLE:
                return None, e
            if i + 1 < tries:
                print(f'        transport failure ({type(e).__name__}), retrying '
                      f'{i + 2}/{tries} in {pause:.0f}s')
                time.sleep(pause)
    return None, last


def main():
    key, sec = os.environ.get('GATEIO_API_KEY'), os.environ.get('GATEIO_API_SECRET')
    if not key or not sec:
        print('Set GATEIO_API_KEY and GATEIO_API_SECRET in the environment.')
        return 2
    h = GateioHandler(CFG, api_key=key, api_secret=sec, user_id=0)
    del key, sec
    print(f'host {h._client.urls["api"]["private"]["futures"]}  ccxt {ccxt.__version__}')

    # Which permission SECTIONS the key actually holds. Gate.io grants read and
    # write per section, so a key can be valid, IP-allowed, and still answer
    # FORBIDDEN everywhere because the wrong rows were ticked. All GETs.
    print('\n0a. permission map (read-only probe of each section)')
    sections = [
        ('Perpetual Futures (USDT)  <- the one this bot needs',
         lambda: h._client.privateFuturesGetSettleAccounts({'settle': 'usdt'})),
        ('Account', lambda: h._client.privateAccountGetDetail()),
        ('Spot', lambda: h._client.privateSpotGetAccounts()),
        ('Wallet', lambda: h._client.privateWalletGetTotalBalance()),
        ('Unified account', lambda: h._client.privateUnifiedGetAccounts()),
    ]
    granted = {}
    for name, call in sections:
        _v, e = attempt(call, tries=2, pause=3.0)
        if e is None:
            granted[name] = True
            print(f'   READ OK   {name}')
        else:
            label = (xerr.gate_error_label(e) or '').upper() or type(e).__name__
            granted[name] = False
            print(f'   DENIED    {name}   [{label}]')
    if not any(granted.values()):
        print('   -> EVERY section is denied. Either no permission row was granted to this key,')
        print('      or it has not finished activating. A brand-new Gate.io key can need a few')
        print('      minutes and an email/2FA confirmation before it answers.')

    print('\n0. account / key settings (GET /account/detail)')
    detail, derr = attempt(h._client.privateAccountGetDetail)
    if derr is not None:
        print(f'   FAIL {describe(derr)}')
    else:
        wl = detail.get('ip_whitelist')
        print(f'   OK   user_id={detail.get("user_id")} tier={detail.get("tier")} '
              f'key={detail.get("key")}')
        print(f'        ip_whitelist={wl if wl else "EMPTY"}')
        if not wl:
            print('        NOTE: no IP is bound to this key. Gate.io restricts an unbound key to')
            print('              read-only on many accounts - binding an IP is often what makes the')
            print('              trade/write permission selectable at all.')

    print('\n1. READ scope - futures account')
    acct, err = attempt(h._futures_account)
    if err is not None:
        print(f'   FAIL {describe(err)}')
        if xerr.classify_exchange_error(err, 'gateio') in RETRYABLE:
            print('   ??   This is a TRANSPORT failure, not an answer about the key. Gate.io could')
            print('        not be reached. Nothing is known about the key\'s scope - run it again.')
            print('\nVERDICT: INCONCLUSIVE (network)')
            return 1
        print('   -> the key cannot READ the futures account; fix that first.')
        print('\nVERDICT: NO READ ACCESS')
        return 1
    print(f'   OK   total={acct.get("total")} available={acct.get("available")} '
          f'position_margin={acct.get("position_margin")} order_margin={acct.get("order_margin")}')
    print(f'        margin_mode={acct.get("margin_mode")!r} in_dual_mode={acct.get("in_dual_mode")!r} '
          f'position_mode={acct.get("position_mode")!r}')

    print('\n2. READ scope - markets and a position read')
    pairs, err = attempt(h.supported_pairs)
    if err is None:
        print(f'   OK   {len(pairs)} USDT perpetuals visible')
        pos, perr = attempt(lambda: h.fetch_positions_cached(max_age_s=0))
        print(f'   OK   positions readable: {len(pos)} open' if perr is None else f'   FAIL {describe(perr)}')
    else:
        print(f'   FAIL {describe(err)}')

    print('\n3. TRADE scope probe - cancel of an id that cannot exist (places nothing)')
    verdict = 'UNKNOWN'
    _done, e = attempt(lambda: h._client.cancel_order('1', h._market('BTC/USDT')['symbol']))
    if e is None:
        print('   OK   the cancel was accepted (unexpected, but it proves trade scope)')
        verdict = 'TRADE OK'
    else:
        info = describe(e)
        label = (xerr.gate_error_label(e) or '').upper()
        cat = xerr.classify_exchange_error(e, 'gateio')
        print(f'   ->   {info}')
        if cat == xerr.ORDER_NOT_FOUND:
            print('   OK   Gate.io looked the order up and did not find it: the key MAY TRADE.')
            verdict = 'TRADE OK'
        elif label == 'READ_ONLY':
            print('   FAIL label READ_ONLY: the key is READ-ONLY on futures.')
            print('        Fix: Gate.io -> API Management -> this key -> Perpetual Futures (USDT)')
            print('             -> set to Read AND Trade (not Read only). Then connect again.')
            verdict = 'READ ONLY'
        elif label == 'IP_FORBIDDEN':
            print('   FAIL label IP_FORBIDDEN: the key is IP-restricted and THIS machine is not allowed.')
            print('        Fix: add this machine\'s public IP to the key\'s allowed list, or remove')
            print('             the IP restriction. The permission itself may be fine.')
            verdict = 'IP BLOCKED'
        elif label == 'FORBIDDEN':
            print('   FAIL label FORBIDDEN: the key lacks permission for futures trading.')
            verdict = 'NO TRADE PERMISSION'
        elif cat == xerr.AUTHENTICATION:
            print(f'   FAIL authentication-class refusal (label {label or "none"}).')
            verdict = 'AUTH REFUSED'
        elif cat in (xerr.NETWORK, xerr.EXCHANGE_UNAVAILABLE, xerr.RATE_LIMIT):
            print('   ??   Gate.io could not be reached cleanly; scope is undetermined. Retry.')
            verdict = 'INCONCLUSIVE'
        else:
            print('   ??   not an authentication refusal, so trade scope is probably present,')
            print('        but Gate.io did not answer ORDER_NOT_FOUND. Treat as unconfirmed.')
            verdict = 'UNCONFIRMED'

    print('\n4. WITHDRAW scope')
    print('   Gate.io exposes no endpoint that reports a key\'s permissions, so this CANNOT be')
    print('   checked from here. Confirm in Gate.io that Withdraw is OFF. For what it is worth,')
    print('   this adapter never calls a withdrawal, transfer or sub-account endpoint.')

    print(f'\nVERDICT: {verdict}')
    try:
        h.close()
    except Exception:
        pass
    return 0 if verdict == 'TRADE OK' else 1


if __name__ == '__main__':
    sys.exit(main())
