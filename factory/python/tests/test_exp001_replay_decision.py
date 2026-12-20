"""EXP-001 section 7: McNemar, Newcombe (method 10), the t interval, the decision rule and its precedence, the
Stage A rules and the simulation seed. Model-free."""
from __future__ import annotations

import math

import pytest
from forge_factory.afo import exp001_replay as X


def test_t_quantile_and_interval_golden_values():
    assert X.t_quantile(0.975, 23) == pytest.approx(2.068658, abs=1e-5)
    assert X.t_quantile(0.975, 31) == pytest.approx(2.039513, abs=1e-5)
    assert X.t_quantile(0.80, 23) == pytest.approx(0.857530, abs=1e-5)
    ci = X.t_interval([0.1, -0.2, 0.3, 0.0])
    sd = math.sqrt(sum((v - 0.05) ** 2 for v in (0.1, -0.2, 0.3, 0.0)) / 3)
    assert ci["mean"] == pytest.approx(0.05) and ci["sd"] == pytest.approx(sd)
    assert ci["upper"] - ci["mean"] == pytest.approx(X.t_quantile(0.975, 3) * sd / 2)


def test_mcnemar_exact_two_sided():
    assert X.mcnemar(0, 0) == 1.0
    assert X.mcnemar(0, 6) == pytest.approx(2 / 64)
    assert X.mcnemar(1, 7) == pytest.approx(2 * (1 + 8) / 256)
    assert X.mcnemar(4, 4) == 1.0


@pytest.mark.parametrize("n,bound", [(24, -0.138), (32, -0.107)])
def test_newcombe_all_concordant_at_rate_one_gives_the_attainable_bounds(n, bound):
    out = X.newcombe(n, 0, 0, 0)
    assert out["phi"] == 0 and out["delta"] == 0
    assert out["lower"] == pytest.approx(-(1 - n / (n + X.Z ** 2)), abs=1e-12)
    assert round(out["lower"], 3) == bound and out["lower"] > -X.DELTA_NI


def test_newcombe_phi_and_marginal_zero():
    out = X.newcombe(10, 2, 5, 7)
    assert out["delta"] == pytest.approx(3 / 24)
    assert out["phi"] == pytest.approx((10 * 7 - 2 * 5) / math.sqrt(12 * 12 * 15 * 9))
    assert out["lower"] < out["delta"] < out["upper"]
    assert X.newcombe(0, 0, 0, 24)["phi"] == 0  # a marginal total of 0


def et(mean, lower, upper, n=24):
    return {"n": n, "mean": mean, "lower": lower, "upper": upper, "sd": 0.3}


BASE = dict(sampled=24, unscored=0, reconstruction_failed=0, control_truncation_a=0.0, control_truncation_b=0.0,
            aa_interval={"lower": -0.1, "upper": 0.1}, ledger_complete=True)
ALL_ACCEPT = [(True, True)] * 24


@pytest.mark.parametrize("over,rule", [
    ({"unscored": 5}, "1a"),
    ({"unscored": 4, "reconstruction_failed": 1}, "1a"),
    ({"control_truncation_a": 0.21}, "1b"),
    ({"control_truncation_a": None, "control_truncation_b": 0.25}, "1b"),
    ({"aa_interval": {"lower": 0.01, "upper": 0.3}}, "1c"),
    ({"ledger_complete": False}, "1e"),
])
def test_inconclusive_rules_fire_first(over, rule):
    out = X.decide(**{**BASE, **over}, et=et(-0.3, -0.4, -0.2), pairs=ALL_ACCEPT)
    assert (out["decision"], out["rule"]) == ("INCONCLUSIVE", rule)


def test_fewer_than_16_et_pairs_is_inconclusive_and_stage_a_reduced_skips_1c():
    assert X.decide(**BASE, et=et(-0.3, -0.4, -0.2, n=15), pairs=ALL_ACCEPT)["rule"] == "1d"
    out = X.decide(**{**BASE, "aa_interval": None, "control_truncation_a": None}, et=et(-0.3, -0.4, -0.2),
                   pairs=ALL_ACCEPT)
    assert out["decision"] == "BETTER"


def test_worse_then_better_precedence():
    # McNemar significant with b > c is WORSE even when E-T is very efficient
    worse = [(True, False)] * 8 + [(True, True)] * 16
    assert X.decide(**BASE, et=et(-0.5, -0.6, -0.4), pairs=worse)[("rule")] == "2"
    # E-T lower bound above ln 1.10 with no acceptance gain
    assert X.decide(**BASE, et=et(0.2, 0.12, 0.3), pairs=ALL_ACCEPT)["decision"] == "WORSE"
    # B1: non-inferior and upper bound below ln 0.90
    b1 = X.decide(**BASE, et=et(-0.3, -0.4, -0.2), pairs=ALL_ACCEPT)
    assert (b1["decision"], b1["rule"]) == ("BETTER", "3-B1") and b1["newcombe"]["lower"] > -0.15
    # B2: variant accepts significantly more, E-T upper bound <= 0
    gain = [(False, True)] * 8 + [(False, False)] * 16
    assert X.decide(**BASE, et=et(-0.05, -0.1, 0.0), pairs=gain)["rule"] == "3-B2"
    # otherwise inconclusive
    assert X.decide(**BASE, et=et(-0.05, -0.2, 0.1), pairs=ALL_ACCEPT)["rule"] == "4"
    # an acceptance gain blocks the efficiency WORSE branch
    assert X.decide(**BASE, et=et(0.2, 0.12, 0.3), pairs=gain)["decision"] != "WORSE"


def test_simulation_is_reproducible_from_its_seed():
    a = X.simulate(7, 24, 0.4, [0.1, -0.1, 0.2, 0.0], draws=200)
    assert a == X.simulate(7, 24, 0.4, [0.1, -0.1, 0.2, 0.0], draws=200)
    assert a != X.simulate(8, 24, 0.4, [0.1, -0.1, 0.2, 0.0], draws=200)
    rates = a["rates"]["ln0.75"]["normal"]
    assert sum(rates.values()) == pytest.approx(1.0) and rates["BETTER"] > a["rates"]["0"]["normal"]["BETTER"]
