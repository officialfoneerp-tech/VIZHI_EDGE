"""What the product says about itself must be true.

Each check here pins a claim that was once false: "AI-powered" (no strategy
uses AI), a 7-day trial (accounts get TRIAL_DAYS), "50 pairs", "120 days
backtested", a risk/reward of 1 : 2.0 computed from a retired strategy's
config, an R column estimated from a stop multiple no strategy uses, and an
Adaptive description naming modes that are switched off.
"""
import pathlib
import re

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
PUBLIC = [ROOT / 'site/index.html', ROOT / 'site/_head.part', ROOT / 'site/manifest.json',
          ROOT / 'dashboard/static/manifest.json'] + sorted((ROOT / 'site/body').glob('*.html')) \
    + sorted((ROOT / 'dashboard/templates').glob('*.html'))


def test_no_ai_claims_anywhere_customers_read():
    for f in PUBLIC:
        text = f.read_text(encoding='utf-8')
        assert not re.search(r'AI[- ]powered|artificial intelligence', text, re.I), f.name


def test_no_stale_numbers_on_the_public_site():
    home = (ROOT / 'site/index.html').read_text(encoding='utf-8')
    for stale in ('UVZT', '7-day free trial', 'All 50 monitored pairs', '>50<', '120 days',
                  'only ships if it stays profitable', 'pairs you want traded'):
        assert stale not in home, stale


def test_the_trial_length_quoted_is_the_one_granted(env):
    from dashboard import accounts
    home = (ROOT / 'site/index.html').read_text(encoding='utf-8')
    assert f'{accounts.TRIAL_DAYS}-day free trial' in home
    page = env.app.test_client().get('/register').get_data(as_text=True)
    assert f'{accounts.TRIAL_DAYS}-day free trial' in page


def test_strategy_cards_describe_what_runs():
    from dashboard.app import STRATEGIES
    from core.adaptive_strategy import AdaptiveStrategy
    adaptive = STRATEGIES['adaptive']['blurb']
    disabled = AdaptiveStrategy(yaml.safe_load((ROOT / 'config.yaml').read_text())).disabled_modes
    assert 'LIQUIDITY_REVERSAL' in disabled and 'liquidity sweep' not in adaptive.lower()
    assert 'Bitcoin' in adaptive


def test_my_bot_page_does_not_quote_a_fixed_pair_count():
    assert 'It scans 50 pairs' not in (ROOT / 'dashboard/templates/mybot.html').read_text(encoding='utf-8')


def test_risk_reward_is_measured_not_taken_from_a_retired_config(env, client_for):
    import uuid
    r = env.db.create_user(f'rr-{uuid.uuid4().hex[:8]}@test.local', 'password-x1', 'R')
    data = client_for(r['user_id']).get('/api/status').get_json()
    assert data['risk_reward'] is None                     # no trades yet -> "Not measured yet"
    assert 'stop_loss_atr_multiplier' not in data and 'use_trailing_stop' not in data


def test_trades_api_carries_the_original_stop_for_an_exact_r():
    src = (ROOT / 'dashboard/app.py').read_text(encoding='utf-8')
    assert "'original_stop_loss': getattr(t, 'original_stop_loss', None)" in src
    js = (ROOT / 'dashboard/static/js/dashboard.js').read_text(encoding='utf-8')
    assert 'stop_loss_atr_multiplier' not in js and 'original_stop_loss' in js


def test_config_holds_no_settings_nothing_reads():
    c = yaml.safe_load((ROOT / 'config.yaml').read_text())
    assert 'momentum' not in c
    for k in ('stop_loss_atr_multiplier', 'take_profit_atr_multiplier', 'use_trailing_stop'):
        assert k not in c['risk'], k
    assert 'strategy_mode' not in c['strategy']


def test_example_config_matches_the_real_one_except_dry_run():
    real = yaml.safe_load((ROOT / 'config.yaml').read_text())
    ex = yaml.safe_load((ROOT / 'config.example.yaml').read_text())
    assert ex.pop('dry_run') is True
    real.pop('dry_run')
    assert ex == real


def test_refund_policy_is_the_same_everywhere():
    """The owner's policy is no refunds; the public page once promised several."""
    page = (ROOT / 'site/body/legal-refund.html').read_text(encoding='utf-8')
    built = (ROOT / 'site/legal/refund.html').read_text(encoding='utf-8')
    terms = (ROOT / 'dashboard/templates/legal.html').read_text(encoding='utf-8')
    assert 'Payments are not refundable' in page and 'Payments are not refundable' in built
    assert 'Payments are not refundable' in terms
    # the single exception the owner agreed, stated on both
    assert 'charged twice for the same period' in page and 'taken twice for the same period' in terms
    for promise in ('Within 7 days of your first payment', 'refund that month', 'Extended outage'):
        assert promise not in page and promise not in built, promise


def test_text_sent_to_the_ai_service_is_scrubbed():
    """The Privacy Policy says no email addresses, keys or signatures go to Google."""
    from core.notifier import scrub_for_ai
    raw = ('[user 7] owner@example.com - runtime started; binance GET https://fapi.binance.com/fapi/v1/order?'
           'symbol=BTCUSDT&timestamp=1&signature=9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08 '
           'apiKey="AbCdEf0123456789AbCdEf0123456789AbCdEf0123456789" secret: s3cr3tvalue '
           'Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.abc.def')
    out = scrub_for_ai(raw)
    for leak in ('owner@example.com', '9f86d081884c7d659a2feaa0c55ad015', 'AbCdEf0123456789', 's3cr3tvalue', 'eyJhbGci'):
        assert leak not in out, leak
    assert '[user 7]' in out and 'BTCUSDT' in out                       # what is disclosed stays readable


def test_privacy_policy_describes_where_and_how_data_goes():
    terms = (ROOT / 'dashboard/templates/legal.html').read_text(encoding='utf-8')
    assert 'Tencent' not in terms                                         # the old host
    assert '{{ hosting.provider }}' in terms and 'hosting.behind_cloudflare' in terms
    assert 'sent to it automatically' in terms                            # automatic error diagnosis disclosed
    assert 'Gate.io' in terms


def test_privacy_page_renders_the_configured_host(env):
    page = env.app.test_client().get('/privacy').get_data(as_text=True)
    assert 'Amazon Web Services (AWS)' in page
    assert 'passes through Cloudflare' not in page                        # off unless configured
