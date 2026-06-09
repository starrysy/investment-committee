"""Pure computation functions — no I/O, no side effects."""
from __future__ import annotations

import numpy as np
import pandas as pd
from scipy import stats as scipy_stats
import statsmodels.api as sm
from statsmodels.tsa.stattools import adfuller, acf, pacf
from statsmodels.stats.diagnostic import het_arch


def moving_averages(series: pd.Series) -> dict[str, pd.Series]:
    return {
        "MA20": series.rolling(20).mean(),
        "MA50": series.rolling(50).mean(),
        "MA200": series.rolling(200).mean(),
    }


def rsi(series: pd.Series, window: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0).rolling(window).mean()
    loss = (-delta.clip(upper=0)).rolling(window).mean()
    return 100 - (100 / (1 + gain / loss))


def macd(
    series: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9
) -> tuple[pd.Series, pd.Series, pd.Series]:
    ema_fast = series.ewm(span=fast, adjust=False).mean()
    ema_slow = series.ewm(span=slow, adjust=False).mean()
    line = ema_fast - ema_slow
    sig = line.ewm(span=signal, adjust=False).mean()
    return line, sig, line - sig


def bollinger(
    series: pd.Series, window: int = 20, k: float = 2.0
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    mid = series.rolling(window).mean()
    std = series.rolling(window).std()
    upper = mid + k * std
    lower = mid - k * std
    pct_b = (series - lower) / (upper - lower)
    return upper, mid, lower, pct_b


def drawdown_series(series: pd.Series) -> pd.Series:
    return (series / series.cummax() - 1) * 100


def return_stats(daily_returns: pd.Series) -> dict:
    r = daily_returns.dropna()
    ann_vol = r.std() * np.sqrt(252) * 100
    sharpe = (r.mean() * 252) / (r.std() * np.sqrt(252))
    return {
        "mean_daily": r.mean() * 100,
        "ann_vol": ann_vol,
        "sharpe": sharpe,
        "skewness": float(r.skew()),
        "excess_kurtosis": float(r.kurtosis()),
        "best_day": (r.max() * 100, r.idxmax()),
        "worst_day": (r.min() * 100, r.idxmin()),
        "pct_positive": (r > 0).mean() * 100,
    }


def var_cvar(
    returns: pd.Series, levels: tuple[float, ...] = (0.95, 0.99)
) -> dict:
    r = returns.dropna()
    mu, sigma = r.mean(), r.std()
    out: dict = {}
    for conf in levels:
        alpha = 1 - conf
        key = f"{int(conf * 100)}%"
        h_var = float(np.percentile(r, alpha * 100))
        h_cvar = float(r[r <= h_var].mean())
        p_var = float(scipy_stats.norm.ppf(alpha, mu, sigma))
        p_cvar = float(mu - sigma * scipy_stats.norm.pdf(scipy_stats.norm.ppf(alpha)) / alpha)
        out[key] = {"h_var": h_var, "h_cvar": h_cvar, "p_var": p_var, "p_cvar": p_cvar}
    return out


def adf_test(series: pd.Series) -> dict:
    res = adfuller(series.dropna())
    return {
        "statistic": res[0],
        "pvalue": res[1],
        "lags": res[2],
        "critical_1%": res[4]["1%"],
        "critical_5%": res[4]["5%"],
        "critical_10%": res[4]["10%"],
    }


def arch_test(returns: pd.Series, nlags: int = 5) -> dict:
    res = het_arch(returns.dropna(), nlags=nlags)
    return {"statistic": res[0], "pvalue": res[1]}


def ols_log_trend(series: pd.Series) -> dict:
    log_p = np.log(series.dropna())
    t = np.arange(len(log_p))
    fit = sm.OLS(log_p.values, sm.add_constant(t)).fit()
    annual_cagr = ((np.exp(fit.params[1])) ** 252 - 1) * 100
    return {
        "beta": fit.params[1],
        "r2": fit.rsquared,
        "pvalue": fit.pvalues[1],
        "annual_cagr": annual_cagr,
    }


def capm(
    stock_log_ret: pd.Series, spy_log_ret: pd.Series, window: int = 90
) -> dict:
    common = stock_log_ret.index.intersection(spy_log_ret.index)
    y = stock_log_ret.loc[common].values
    x = spy_log_ret.loc[common].values
    fit = sm.OLS(y, sm.add_constant(x)).fit()
    alpha_annual = fit.params[0] * 252 * 100
    beta_val = fit.params[1]

    betas: dict = {}
    for i in range(window, len(common)):
        cov = np.cov(y[i - window : i], x[i - window : i])
        betas[common[i]] = cov[0, 1] / cov[1, 1]
    beta_series = pd.Series(betas)

    return {
        "alpha_annual": alpha_annual,
        "beta": beta_val,
        "r2": fit.rsquared,
        "beta_current": beta_series.iloc[-1] if len(beta_series) else beta_val,
        "beta_min": beta_series.min() if len(beta_series) else beta_val,
        "beta_max": beta_series.max() if len(beta_series) else beta_val,
    }


def autocorrelation(
    returns: pd.Series, nlags: int = 10
) -> tuple[np.ndarray, np.ndarray]:
    r = returns.dropna()
    return acf(r, nlags=nlags, fft=True), pacf(r, nlags=nlags)
