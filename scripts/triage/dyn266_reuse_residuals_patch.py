"""External dyn-184 variant: reuse current residuals in generic Jacobians.

Loaded only by the A/B harness in the variant child process. Production source
is deliberately left untouched.
"""

from __future__ import annotations

from typing import Any


def install(surface_fit: Any, counters: dict[str, Any], *, reuse: bool = True) -> None:
    """Install matched instrumented baseline or residual reuse variant."""
    def bump(name: str, amount: int = 1) -> None:
        counters[name] += amount
        rows = counters.get("group_rows", [])
        if rows:
            rows[-1][name] = int(rows[-1].get(name, 0)) + amount

    original = surface_fit._numeric_jacobian_generic

    def reused(residual_fn, params, steps, *, base_residuals=None):
        base = base_residuals if reuse else None
        if base is None:
            bump("residual_evaluations")
            base = residual_fn(params)
        if base is None:
            return None
        rows = len(base)
        jacobian = [[0.0] * len(params) for _ in range(rows)]
        for column, step in enumerate(steps):
            high = list(params)
            low = list(params)
            high[column] += step
            low[column] -= step
            bump("residual_evaluations", 2)
            high_block = residual_fn(high)
            low_block = residual_fn(low)
            if high_block is None or low_block is None or len(high_block) != rows:
                return None
            inverse = 1.0 / (2.0 * step)
            for row in range(rows):
                jacobian[row][column] = (high_block[row] - low_block[row]) * inverse
        return jacobian, base

    def lm_with_reuse(residual_fn, initial, steps, *, max_iterations=surface_fit.LM_MAX_ITERATIONS):
        bump("lm_calls")
        block = reused(residual_fn, initial, steps)
        if block is None:
            return None
        jacobian, residuals = block
        cost = sum(value * value for value in residuals)
        params = list(initial)
        damping = surface_fit.LM_INITIAL_DAMPING
        n = len(params)
        for _ in range(max_iterations):
            bump("lm_iterations")
            normal = [[0.0] * n for _ in range(n)]
            gradient = [0.0] * n
            for row, residual in enumerate(residuals):
                values = jacobian[row]
                for i in range(n):
                    gradient[i] += values[i] * residual
                    for j in range(i, n):
                        normal[i][j] += values[i] * values[j]
            for i in range(n):
                for j in range(i):
                    normal[i][j] = normal[j][i]
            if max((abs(value) for value in gradient), default=0.0) <= 1e-15 * max(cost, 1.0):
                break
            accepted = False
            improvement = 1.0
            for _attempt in range(surface_fit.LM_MAX_RETRIES):
                damped = [list(row) for row in normal]
                for i in range(n):
                    damped[i][i] += damping * (normal[i][i] + 1e-15)
                delta = surface_fit._solve_symmetric(damped, [-value for value in gradient])
                if delta is None:
                    damping = min(surface_fit.LM_MAX_DAMPING, damping * 10.0)
                    continue
                trial = [params[i] + delta[i] for i in range(n)]
                bump("residual_evaluations")
                trial_residuals = residual_fn(trial)
                if trial_residuals is None or len(trial_residuals) != len(residuals):
                    damping = min(surface_fit.LM_MAX_DAMPING, damping * 10.0)
                    continue
                trial_cost = sum(value * value for value in trial_residuals)
                if trial_cost < cost:
                    improvement = (cost - trial_cost) / max(cost, 1e-300)
                    params = trial
                    residuals = trial_residuals
                    cost = trial_cost
                    damping = max(surface_fit.LM_MIN_DAMPING, damping * 0.1)
                    accepted = True
                    break
                damping = min(surface_fit.LM_MAX_DAMPING, damping * 10.0)
            if not accepted:
                break
            if surface_fit._max_abs(residuals) <= surface_fit.LM_EXACT_EPS:
                break
            if improvement <= 1e-9:
                break
            block = reused(
                residual_fn, params, steps,
                base_residuals=residuals if reuse else None,
            )
            if block is None:
                break
            jacobian, residuals = block
        return params, residuals

    surface_fit._numeric_jacobian_generic = reused
    surface_fit._levenberg_marquardt_generic = lm_with_reuse
    counters["lm_instrumentation"] = "matched-copy-of-production-generic-lm"
    counters["variant"] = "reuse-current-residuals-v1" if reuse else "instrumented-production-baseline"
