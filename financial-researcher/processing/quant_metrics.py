"""
Quantitative Factor Metrics for Jim Simons Expert Analysis

Statistical and factor-based analysis using price/volume data
and fundamental metrics. All functions return MetricResult.

No external dependencies — uses Python stdlib (math, statistics).
"""

from typing import List, Dict, Any, Optional
from statistics import mean, stdev, median
import math

from .metrics_calculator import MetricResult


# =============================================================================
# HELPERS
# =============================================================================

def _extract_closes(prices: List[Dict[str, Any]]) -> List[float]:
    """Extract close prices from price history, oldest first."""
    sorted_prices = sorted(prices, key=lambda p: p.get('date', p.get('time', '')))
    return [p.get('close', p.get('price', 0)) for p in sorted_prices if p.get('close', p.get('price', 0)) > 0]


def _extract_volumes(prices: List[Dict[str, Any]]) -> List[float]:
    """Extract volumes from price history, oldest first."""
    sorted_prices = sorted(prices, key=lambda p: p.get('date', p.get('time', '')))
    return [p.get('volume', 0) for p in sorted_prices]


def _returns(prices: List[float]) -> List[float]:
    """Calculate daily returns from price series."""
    return [(prices[i] / prices[i-1]) - 1 for i in range(1, len(prices)) if prices[i-1] != 0]


def _sma(values: List[float], window: int) -> float:
    """Simple moving average of last `window` values."""
    if len(values) < window:
        return mean(values) if values else 0
    return mean(values[-window:])


def _ema(values: List[float], window: int) -> float:
    """Exponential moving average."""
    if not values:
        return 0
    multiplier = 2 / (window + 1)
    ema_val = values[0]
    for price in values[1:]:
        ema_val = (price * multiplier) + (ema_val * (1 - multiplier))
    return ema_val


def _rsi(prices: List[float], period: int = 14) -> float:
    """Relative Strength Index."""
    if len(prices) < period + 1:
        return 50.0  # Neutral default
    rets = _returns(prices[-(period + 1):])
    gains = [r for r in rets if r > 0]
    losses = [-r for r in rets if r < 0]
    avg_gain = mean(gains) if gains else 0
    avg_loss = mean(losses) if losses else 0.0001
    rs = avg_gain / avg_loss
    return 100 - (100 / (1 + rs))


# =============================================================================
# METRIC FUNCTIONS
# =============================================================================

def momentum_score(
    prices: List[Dict[str, Any]],
) -> MetricResult:
    """
    Price momentum analysis (Jegadeesh & Titman).

    Calculates:
    - 12-month momentum (skip last month)
    - 6-month momentum
    - 3-month momentum
    - 1-month momentum (short-term reversal signal)
    - Momentum persistence (consistency of monthly returns)

    Medium-term focus: 1-6 month horizon.
    """
    closes = _extract_closes(prices)
    flags = []

    if len(closes) < 252:
        return MetricResult(
            value=0, interpretation="Insufficient price data for momentum analysis",
            flags=["Need at least 252 trading days"], data_quality=0.3
        )

    current = closes[-1]

    # Momentum calculations
    mom_12m_skip1m = (closes[-22] / closes[-252]) - 1 if len(closes) >= 252 else 0  # 12m skip last month
    mom_6m = (current / closes[-126]) - 1 if len(closes) >= 126 else 0
    mom_3m = (current / closes[-63]) - 1 if len(closes) >= 63 else 0
    mom_1m = (current / closes[-22]) - 1 if len(closes) >= 22 else 0

    # Momentum persistence: % of positive months in last 12
    monthly_returns = []
    for i in range(12):
        start_idx = -(i + 1) * 22
        end_idx = -i * 22 if i > 0 else None
        if abs(start_idx) <= len(closes):
            month_start = closes[start_idx]
            month_end = closes[end_idx] if end_idx else closes[-1]
            if month_start > 0:
                monthly_returns.append((month_end / month_start) - 1)

    persistence = sum(1 for r in monthly_returns if r > 0) / len(monthly_returns) if monthly_returns else 0.5

    # Composite momentum score: weighted blend
    composite = (mom_12m_skip1m * 0.4) + (mom_6m * 0.3) + (mom_3m * 0.2) + (mom_1m * 0.1)

    components = {
        "momentum_12m_skip1m": round(mom_12m_skip1m * 100, 2),
        "momentum_6m": round(mom_6m * 100, 2),
        "momentum_3m": round(mom_3m * 100, 2),
        "momentum_1m": round(mom_1m * 100, 2),
        "persistence": round(persistence * 100, 1),
        "composite": round(composite * 100, 2),
    }

    # Interpretation
    if composite > 0.20:
        interpretation = "Strong positive momentum — trend following favored"
    elif composite > 0.05:
        interpretation = "Moderate positive momentum"
    elif composite > -0.05:
        interpretation = "Neutral momentum — no clear trend"
    elif composite > -0.20:
        interpretation = "Moderate negative momentum"
    else:
        interpretation = "Strong negative momentum — trend is down"

    # Flags
    if mom_1m < -0.10 and mom_12m_skip1m > 0.15:
        flags.append("Short-term reversal in a long-term uptrend — potential buying opportunity")
    if mom_1m > 0.10 and mom_12m_skip1m < -0.15:
        flags.append("Short-term bounce in a long-term downtrend — potential dead cat bounce")
    if persistence > 0.75:
        flags.append(f"High momentum persistence ({persistence*100:.0f}% positive months) — trend is strong")
    if persistence < 0.25:
        flags.append(f"Persistent decline ({(1-persistence)*100:.0f}% negative months)")

    return MetricResult(
        value=round(composite * 100, 2),
        interpretation=interpretation,
        components=components,
        flags=flags,
    )


def volatility_metrics(
    prices: List[Dict[str, Any]],
    vix_prices: List[Dict[str, Any]] = None,
) -> MetricResult:
    """
    Volatility regime analysis.

    Calculates:
    - Realized volatility (20d, 60d, 252d annualized)
    - Volatility regime (high/normal/low relative to own history)
    - Vol-of-vol (stability of volatility)
    - VIX context (if available)
    """
    closes = _extract_closes(prices)
    flags = []

    if len(closes) < 60:
        return MetricResult(
            value=0, interpretation="Insufficient data for volatility analysis",
            flags=["Need at least 60 trading days"], data_quality=0.3
        )

    rets = _returns(closes)
    annualize = math.sqrt(252)

    # Realized volatility at different windows
    vol_20d = stdev(rets[-20:]) * annualize if len(rets) >= 20 else 0
    vol_60d = stdev(rets[-60:]) * annualize if len(rets) >= 60 else 0
    vol_252d = stdev(rets[-252:]) * annualize if len(rets) >= 252 else vol_60d

    # Vol regime: compare short-term vol to long-term
    vol_ratio = vol_20d / vol_252d if vol_252d > 0 else 1.0

    # Vol-of-vol: rolling 20d vol measured over 60d windows
    if len(rets) >= 120:
        rolling_vols = []
        for i in range(0, len(rets) - 20, 5):  # Every 5 days
            window = rets[i:i+20]
            if len(window) >= 20:
                rolling_vols.append(stdev(window) * annualize)
        vol_of_vol = stdev(rolling_vols) if len(rolling_vols) >= 2 else 0
    else:
        vol_of_vol = 0

    # VIX context
    vix_current = None
    if vix_prices:
        vix_closes = _extract_closes(vix_prices)
        if vix_closes:
            vix_current = vix_closes[-1]

    components = {
        "vol_20d": round(vol_20d * 100, 2),
        "vol_60d": round(vol_60d * 100, 2),
        "vol_252d": round(vol_252d * 100, 2),
        "vol_ratio_20d_vs_252d": round(vol_ratio, 2),
        "vol_of_vol": round(vol_of_vol * 100, 2),
        "vix_current": round(vix_current, 2) if vix_current else None,
    }

    # Regime classification
    if vol_ratio > 1.5:
        regime = "HIGH"
        interpretation = f"High volatility regime — 20d vol ({vol_20d*100:.1f}%) well above normal ({vol_252d*100:.1f}%)"
        flags.append("Elevated volatility — larger position sizing risk")
    elif vol_ratio > 1.15:
        regime = "ELEVATED"
        interpretation = f"Elevated volatility — 20d vol ({vol_20d*100:.1f}%) above normal"
    elif vol_ratio < 0.65:
        regime = "COMPRESSED"
        interpretation = f"Compressed volatility — potential breakout setup"
        flags.append("Vol compression often precedes large moves — direction unclear")
    elif vol_ratio < 0.85:
        regime = "LOW"
        interpretation = f"Low volatility — calm market conditions"
    else:
        regime = "NORMAL"
        interpretation = f"Normal volatility regime ({vol_20d*100:.1f}% annualized)"

    components["regime"] = regime

    if vix_current and vix_current > 30:
        flags.append(f"VIX at {vix_current:.1f} — market-wide fear elevated")
    elif vix_current and vix_current < 15:
        flags.append(f"VIX at {vix_current:.1f} — market complacency, low hedging demand")

    return MetricResult(
        value=round(vol_20d * 100, 2),
        interpretation=interpretation,
        components=components,
        flags=flags,
    )


def mean_reversion_signals(
    prices: List[Dict[str, Any]],
) -> MetricResult:
    """
    Mean reversion signal detection.

    Calculates:
    - Z-score vs 50-day and 200-day moving average
    - RSI (14-day)
    - Bollinger Band position (% B)
    - Distance from 52-week high/low
    """
    closes = _extract_closes(prices)
    flags = []

    if len(closes) < 50:
        return MetricResult(
            value=0, interpretation="Insufficient data for mean reversion analysis",
            flags=["Need at least 50 trading days"], data_quality=0.3
        )

    current = closes[-1]

    # Moving averages
    sma_50 = _sma(closes, 50)
    sma_200 = _sma(closes, 200) if len(closes) >= 200 else sma_50

    # Z-scores vs MAs
    std_50 = stdev(closes[-50:]) if len(closes) >= 50 else stdev(closes)
    z_vs_50 = (current - sma_50) / std_50 if std_50 > 0 else 0

    std_200 = stdev(closes[-200:]) if len(closes) >= 200 else std_50
    z_vs_200 = (current - sma_200) / std_200 if std_200 > 0 else 0

    # RSI
    rsi_val = _rsi(closes)

    # Bollinger Bands (20-day, 2 std)
    bb_sma = _sma(closes, 20)
    bb_std = stdev(closes[-20:]) if len(closes) >= 20 else stdev(closes)
    bb_upper = bb_sma + 2 * bb_std
    bb_lower = bb_sma - 2 * bb_std
    bb_pct = (current - bb_lower) / (bb_upper - bb_lower) if (bb_upper - bb_lower) > 0 else 0.5

    # 52-week range position
    high_52w = max(closes[-252:]) if len(closes) >= 252 else max(closes)
    low_52w = min(closes[-252:]) if len(closes) >= 252 else min(closes)
    range_position = (current - low_52w) / (high_52w - low_52w) if (high_52w - low_52w) > 0 else 0.5
    dist_from_high = (current / high_52w) - 1 if high_52w > 0 else 0

    components = {
        "z_score_vs_50dma": round(z_vs_50, 2),
        "z_score_vs_200dma": round(z_vs_200, 2),
        "rsi_14": round(rsi_val, 1),
        "bollinger_pct_b": round(bb_pct * 100, 1),
        "range_52w_position": round(range_position * 100, 1),
        "distance_from_52w_high": round(dist_from_high * 100, 2),
        "sma_50": round(sma_50, 2),
        "sma_200": round(sma_200, 2),
    }

    # Composite mean reversion score: -100 (oversold) to +100 (overbought)
    mr_score = (
        (z_vs_50 * 20) +  # Z-score contribution
        ((rsi_val - 50) * 0.8) +  # RSI contribution (centered on 50)
        ((bb_pct - 0.5) * 40) +  # Bollinger contribution
        ((range_position - 0.5) * 20)  # Range position contribution
    )
    mr_score = max(-100, min(100, mr_score))

    # Interpretation
    if mr_score > 50:
        interpretation = "Strongly overbought — high mean reversion probability to downside"
        flags.append("Multiple overbought signals aligned — caution on new longs")
    elif mr_score > 20:
        interpretation = "Moderately overbought — extended but not extreme"
    elif mr_score < -50:
        interpretation = "Strongly oversold — high mean reversion probability to upside"
        flags.append("Multiple oversold signals aligned — potential buying opportunity")
    elif mr_score < -20:
        interpretation = "Moderately oversold — pullback may present opportunity"
    else:
        interpretation = "Neutral — no strong mean reversion signal"

    # Specific flags
    if rsi_val > 70:
        flags.append(f"RSI overbought at {rsi_val:.0f}")
    elif rsi_val < 30:
        flags.append(f"RSI oversold at {rsi_val:.0f}")
    if current > sma_50 > sma_200:
        flags.append("Golden cross — price > 50 DMA > 200 DMA (bullish structure)")
    elif current < sma_50 < sma_200:
        flags.append("Death cross — price < 50 DMA < 200 DMA (bearish structure)")

    return MetricResult(
        value=round(mr_score, 1),
        interpretation=interpretation,
        components=components,
        flags=flags,
    )
