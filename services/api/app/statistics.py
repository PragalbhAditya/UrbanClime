"""The few statistical tests the results rest on, written out so each can be checked against a table."""

import math

import numpy as np

_X, _WEIGHT = np.polynomial.legendre.leggauss(96)


def p_value(t, freedom) -> np.ndarray:
    """How often chance alone gives Student's t at least this far from zero, on either side."""
    t, freedom = np.broadcast_arrays(np.abs(np.asarray(t, float)), np.asarray(freedom, float))
    angle = np.arctan(t / np.sqrt(freedom))
    # With t = sqrt(freedom) tan(a), the share between -t and t is the integral of cos(a)^(freedom - 1).
    a = (angle[..., None] / 2) * (_X + 1)
    area = (np.cos(a) ** (freedom[..., None] - 1) * _WEIGHT).sum(-1) * angle / 2
    scale = np.exp(np.vectorize(math.lgamma)((freedom + 1) / 2) - np.vectorize(math.lgamma)(freedom / 2))
    return np.clip(1 - 2 * scale / math.sqrt(math.pi) * area, 0, 1)


def quantile(freedom: float, share: float = 0.95) -> float:
    """How many standard errors to either side of an estimate hold the truth in this share of studies."""
    low, high = 0.0, 1e4
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (middle, high) if p_value(middle, freedom) > 1 - share else (low, middle)
    return high


def welch(old: np.ndarray, new: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Change of the mean from old to new in each column, its standard error and p-value. Gaps are NaN."""
    counts = [np.isfinite(sample).sum(0) for sample in (old, new)]
    enough = (counts[0] >= 2) & (counts[1] >= 2)
    n = [np.where(enough, count, 2) for count in counts]
    with np.errstate(invalid="ignore", divide="ignore"):
        means = [np.nansum(sample, 0) / count for sample, count in zip((old, new), n, strict=True)]
        squares = [
            np.nansum((sample - mean) ** 2, 0) / (count - 1) / count
            for sample, mean, count in zip((old, new), means, n, strict=True)
        ]
        change = np.where(enough, means[1] - means[0], np.nan)
        error = np.where(enough, np.sqrt(squares[0] + squares[1]), np.nan)
        freedom = (squares[0] + squares[1]) ** 2 / (
            squares[0] ** 2 / (n[0] - 1) + squares[1] ** 2 / (n[1] - 1)
        )
        usable = enough & (error > 0)
        p = np.full(change.shape, np.nan)
        p[usable] = p_value(change[usable] / error[usable], freedom[usable])
    return change, error, p


def stands_out(p: np.ndarray, false_share: float) -> np.ndarray:
    """Which of many tests to believe, so that about this share of them at most is chance.
    Benjamini and Hochberg (1995)."""
    known = np.sort(p[np.isfinite(p)])
    good = np.flatnonzero(known <= false_share * np.arange(1, known.size + 1) / max(known.size, 1))
    if not good.size:
        return np.zeros(p.shape, bool)
    return np.nan_to_num(p, nan=np.inf) <= known[good[-1]]
