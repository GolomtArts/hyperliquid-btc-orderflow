"""Section V paper sizing and impact; inputs must be available before the decision."""
from decimal import Decimal as D


def finite(value):
    result = D(str(value))
    if not result.is_finite():
        raise ValueError("expected finite risk input")
    return result


def annual_vol_ewma(daily_returns, initial_daily_variance, decay="0.94", periods=365):
    variance, lam = finite(initial_daily_variance), finite(decay)
    if variance < 0 or not 0 < lam < 1 or periods <= 0:
        raise ValueError("invalid EWMA settings")
    for realized in daily_returns:
        variance = lam * variance + (1-lam) * finite(realized)**2
    return (variance * periods).sqrt()


def strategy_weight(annual_excess_return, annual_vol, cap, target_vol="0.12"):
    mu, sigma, cap, target = map(finite, (annual_excess_return, annual_vol, cap, target_vol))
    if sigma <= 0 or not 0 < cap <= 1 or target <= 0:
        raise ValueError("invalid sizing parameters")
    return max(D(0), min(target / sigma, mu / (4 * sigma**2), cap))


def impact_fraction(size_btc, daily_volume_btc, daily_vol, coefficient=1):
    size, volume, vol, factor = map(finite, (size_btc, daily_volume_btc, daily_vol, coefficient))
    if size < 0 or volume <= 0 or vol < 0 or factor < 0:
        raise ValueError("invalid square-root impact inputs")
    return factor * vol * (size / volume).sqrt()
