from dataclasses import dataclass

import numpy as np
from scipy.linalg import LinAlgError, cho_factor, cho_solve

from geotrace.model import Profile, TrackError, check_cancel

IDENTITY = np.eye(4)


def symmetric(matrix: np.ndarray) -> np.ndarray:
    return (matrix + matrix.T) * 0.5


def motion_matrices(dt: float, density: float) -> tuple[np.ndarray, np.ndarray]:
    transition = np.array([[1, 0, dt, 0], [0, 1, 0, dt], [0, 0, 1, 0], [0, 0, 0, 1]])
    position_var = dt**3 / 3
    cross_var = dt**2 / 2
    process = density * np.array(
        [
            [position_var, 0, cross_var, 0],
            [0, position_var, 0, cross_var],
            [cross_var, 0, dt, 0],
            [0, cross_var, 0, dt],
        ]
    )
    return transition, process


def measurement_update(state, covariance, measurement, variance, threshold):
    innovation = measurement - state[:2]
    innovation_covariance = covariance[:2, :2] + np.eye(2) * variance
    factor = cho_factor(innovation_covariance, lower=True, check_finite=False)
    score = float(innovation @ cho_solve(factor, innovation, check_finite=False))
    if score > threshold:
        return state, covariance, score, True
    gain = cho_solve(factor, covariance[:2, :], check_finite=False).T
    residual_map = IDENTITY.copy()
    residual_map[:, :2] -= gain
    updated = residual_map @ covariance @ residual_map.T + variance * (gain @ gain.T)
    return state + gain @ innovation, symmetric(updated), score, False


@dataclass(slots=True)
class Estimate:
    state: np.ndarray
    covariance: np.ndarray
    score: np.ndarray
    rejected: np.ndarray
    reset: np.ndarray


def estimate(times, coordinates, profile: Profile, cancelled=lambda: False, tick=lambda n: None):
    count = len(times)
    state = np.full((count, 4), np.nan)
    covariance = np.full((count, 4, 4), np.nan)
    predicted = np.empty_like(state) if profile.smooth else None
    predicted_covariance = np.empty_like(covariance) if profile.smooth else None
    score = np.full(count, np.nan)
    rejected = np.zeros(count, dtype=bool)
    reset = np.zeros(count, dtype=bool)
    observed = np.isfinite(coordinates[:, 0])
    variance = profile.measurement_sigma**2
    initial_covariance = np.diag([variance, variance, *([max(2, profile.speed_limit / 2) ** 2] * 2)])
    threshold = -2 * np.log1p(-profile.gate_probability)
    last_accepted = None
    try:
        for i in range(count):
            if i % 128 == 0:
                check_cancel(cancelled)
                tick(i)
            if last_accepted is None or times[i] - times[last_accepted] > profile.gap_seconds:
                if last_accepted is not None:
                    state[last_accepted + 1 : i] = np.nan
                    covariance[last_accepted + 1 : i] = np.nan
                    reset[i] = True
                    last_accepted = None
                if observed[i]:
                    state[i] = [*coordinates[i], 0, 0]
                    covariance[i] = initial_covariance
                    last_accepted = i
                    reset[i] = True
                continue
            transition, process = motion_matrices(times[i] - times[i - 1], profile.acceleration_density)
            prior = transition @ state[i - 1]
            prior_covariance = symmetric(transition @ covariance[i - 1] @ transition.T + process)
            if profile.smooth:
                predicted[i] = prior
                predicted_covariance[i] = prior_covariance
            if observed[i]:
                state[i], covariance[i], score[i], rejected[i] = measurement_update(
                    prior, prior_covariance, coordinates[i], variance, threshold
                )
                if not rejected[i]:
                    last_accepted = i
            else:
                state[i], covariance[i] = prior, prior_covariance

        if profile.smooth:
            for i in range(count - 2, -1, -1):
                if i % 128 == 0:
                    check_cancel(cancelled)
                    tick(2 * count - i)
                if reset[i + 1] or not (np.isfinite(state[i, 0]) and np.isfinite(state[i + 1, 0])):
                    continue
                transition, _ = motion_matrices(times[i + 1] - times[i], profile.acceleration_density)
                factor = cho_factor(predicted_covariance[i + 1], lower=True, check_finite=False)
                gain = cho_solve(factor, transition @ covariance[i], check_finite=False).T
                state[i] += gain @ (state[i + 1] - predicted[i + 1])
                covariance[i] = symmetric(
                    covariance[i] + gain @ (covariance[i + 1] - predicted_covariance[i + 1]) @ gain.T
                )
    except (LinAlgError, FloatingPointError, ValueError) as error:
        raise TrackError(
            "The estimator encountered an unstable covariance or numerical input."
        ) from error
    expected = observed & ~rejected
    if not np.all(np.isfinite(state[expected])) or not np.all(np.isfinite(covariance[expected])):
        raise TrackError("The estimator produced non-finite states or covariance.")
    return Estimate(state, covariance, score, rejected, reset)
