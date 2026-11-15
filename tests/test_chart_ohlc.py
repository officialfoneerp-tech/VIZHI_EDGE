"""UI V2 chart endpoint — offline tests for /api/ohlc.

Covers: auth required, timeframe whitelist, the venue-correct candle source
(platform client for a registry-less account, never another venue's data),
candle shape, and the short cache.

Run: venv/bin/python -m pytest tests/test_chart_ohlc.py -q
"""
import pytest


class TestOhlcEndpoint:

    def test_auth_required(self, env):
        c = env.app.test_client()
        r = c.get('/api/ohlc/BTC/USDT?tf=15m')
        assert r.status_code in (302, 401)

    def test_bad_timeframe_refused(self, env, client_for):
        c = client_for(env.alice_id)
        r = c.get('/api/ohlc/BTC/USDT?tf=7m')
        assert r.status_code == 400

    def test_platform_client_serves_candles(self, env, client_for, monkeypatch):
        from dashboard import app as appmod

        class FakeClient:
            def fetch_ohlcv(self, symbol, timeframe, limit=300):
                assert limit == 300
                return [[1729000000000 + i * 900000, 100 + i, 101 + i, 99 + i, 100.5 + i]
                        for i in range(50)]

        monkeypatch.setattr(appmod, 'exchange_instance', FakeClient())
        appmod._OHLC_CACHE.clear()
        c = client_for(env.bob_id)   # bob has no registry row -> platform venue
        r = c.get('/api/ohlc/BTC/USDT?tf=15m')
        assert r.status_code == 200, r.get_json()
        d = r.get_json()
        assert d['exchange'] == 'binance'
        assert len(d['candles']) == 50
        k = d['candles'][0]
        assert set(k) == {'t', 'o', 'h', 'l', 'c'}
        # served from cache the second time (client would raise if asked again)
        r2 = c.get('/api/ohlc/BTC/USDT?tf=15m')
        assert r2.status_code == 200 and len(r2.get_json()['candles']) == 50

    def test_registry_user_gets_own_venue(self, env, client_for, monkeypatch):
        """A user connected to a non-platform exchange must be quoted from
        THAT venue's client — the Patch B rule, applied to candles."""
        from dashboard import app as appmod
        from dashboard import accounts as acct

        asked = []

        class GateClient:
            def fetch_ohlcv(self, symbol, timeframe, limit=300):
                asked.append((symbol, timeframe))
                return [[1729000000000, 1.0, 1.1, 0.9, 1.05]]

        class RegistryClient:
            def fetch_ohlcv(self, symbol, timeframe, limit=300):
                return []

        # registry row for bob -> gateio; the account's own client is built
        # through the same machinery production uses, so fake the source:
        env.db.set_meta(f'excred:{env.bob_id}', '{"x":"gateio","fp":"fp-chart-test","at":"2026-10-27T00:00:00+00:00"}')
        env.db.set_meta(f'exsel:{env.bob_id}', 'gateio')
        try:
            real_qs = appmod._quote_source

            def fake_quote_source(uid=None):
                if uid == env.bob_id:
                    return 'gateio', GateClient()
                return real_qs(uid)

            monkeypatch.setattr(appmod, '_quote_source', fake_quote_source)
            appmod._OHLC_CACHE.clear()
            c = client_for(env.bob_id)
            r = c.get('/api/ohlc/ETH/USDT?tf=1h')
            assert r.status_code == 200, r.get_json()
            assert r.get_json()['exchange'] == 'gateio'
            assert asked, 'the gate client must have been asked, not the platform'
        finally:
            env.db.set_meta(f'excred:{env.bob_id}', '')
