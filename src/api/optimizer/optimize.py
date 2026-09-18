r"""Design -> fit -> optimize -> verify: finding the recall/latency frontier for an index.

The loop, and why each stage is there:

1. **Design.** A Sobol (low-discrepancy) sample of the knob box, plus anchors at the
   corners and at the mapping-default baseline. Space-filling rather than random,
   because with a dozen points a random sample clumps and leaves whole regions unseen.
2. **Measure.** Recall against exhaustive ground truth and server ``took`` for each
   design point. This is the only part that costs anything: one configuration is
   ``probe_queries x (warmup + repeats)`` searches.
3. **Fit.** Two regression surfaces over the knobs, recall and latency, with
   uncertainty bands (see :mod:`surrogate`).
4. **Optimize on the surface.** Predict over a dense grid -- thousands of points for
   the price of two ``predict`` calls -- and read off the frontier. Constraints use the
   *pessimistic* end of each band, so the optimizer cannot win by being uncertain.
5. **Verify.** Actually measure the surface's top proposals, plus one high-uncertainty
   point for information gain, then refit and repeat. A proposal that measures worse
   than predicted both loses and teaches the surface where the boundary really is.

**The reported recommendation is always a measured configuration, never a predicted
one.** The regressor decides where to spend measurements; measurement decides what to
report. Every verified point carries its prediction alongside its measurement, so the
surface's accuracy is auditable in the response rather than asserted here.
"""

import math
import time
from pathlib import Path

import numpy as np
from scipy.stats import qmc

from . import queries, store
from .engine import TuneError, cached_probes, collect_probes, ground_truth, profile_index
from .measure import measure, searches_per_config
from .space import active_knobs, baseline_config, config_key, decode, encode, example_query, grid
from .surrogate import Surrogate

# A proposal closer than this to an already-measured point (in scaled encoded space)
# tells the surface almost nothing new, so it is skipped in favour of the next one.
MIN_PROPOSAL_DISTANCE = 0.15


def sobol_design(knobs, count, seed=42):
    """Low-discrepancy sample of the knob box, in encoded space."""
    if count <= 0:
        return []
    sampler = qmc.Sobol(d=len(knobs), scramble=True, seed=seed)
    # random_base2 keeps Sobol's balance guarantees; the prefix of the sequence is
    # itself low-discrepancy, so slicing to an arbitrary count is safe.
    points = sampler.random_base2(m=max(1, math.ceil(math.log2(max(count, 2)))))[:count]
    lows = np.array([knob.encoded_bounds[0] for knob in knobs])
    highs = np.array([knob.encoded_bounds[1] for knob in knobs])
    return [decode(row, knobs) for row in lows + points * (highs - lows)]


def anchor_configs(knobs):
    """The box corners, which the surface should not have to guess.

    They bracket the achievable recall and latency, so the regressor interpolates
    between known extremes instead of extrapolating past them.
    """
    cheapest = {knob.name: knob.decode(knob.encoded_bounds[0]) for knob in knobs}
    richest = {knob.name: knob.decode(knob.encoded_bounds[1]) for knob in knobs}
    return [cheapest, richest]


def pareto_front(rows, recall=lambda row: row["recall_mean"], latency=lambda row: row["took_mean_ms"]):
    """Configurations no other point beats on both recall and latency, cheapest first.

    A sweep, not the pairwise comparison the definition suggests: sort by latency and
    keep each point that improves on the best recall seen so far. That is O(n log n),
    which matters because this also runs over the few thousand points of the prediction
    grid. Duplicate trade-offs fall out naturally -- repeating one (recall, latency)
    pair under different knob settings adds no choice to a frontier meant for choosing.
    """
    ordered = sorted(rows, key=lambda row: (round(latency(row), 3), -round(recall(row), 4)))
    front, best = [], -math.inf
    for row in ordered:
        value = round(recall(row), 4)
        if value > best:
            front.append(row)
            best = value
    return front


def knee(front, recall=lambda row: row["recall_mean"], latency=lambda row: row["took_mean_ms"]):
    """The frontier's elbow: the point furthest from the chord joining its extremes.

    With no recall target there is no single best configuration -- that is what a
    frontier means -- so the default pick is the point of diminishing returns, where
    buying more recall starts costing disproportionately more latency. Both axes are
    normalized first, otherwise the answer would depend on the unit of latency.
    """
    if not front:
        return None
    if len(front) < 3:
        return max(front, key=recall)
    recalls = np.array([recall(row) for row in front], dtype=float)
    latencies = np.array([latency(row) for row in front], dtype=float)
    recall_span = recalls.max() - recalls.min() or 1.0
    latency_span = latencies.max() - latencies.min() or 1.0
    points = np.column_stack(((latencies - latencies.min()) / latency_span, (recalls - recalls.min()) / recall_span))
    start, end = points[0], points[-1]
    chord = end - start
    length = float(np.hypot(*chord)) or 1.0
    offsets = points - start
    # |2-D cross product| / chord length = perpendicular distance from the chord.
    distances = np.abs(chord[0] * offsets[:, 1] - chord[1] * offsets[:, 0]) / length
    return front[int(np.argmax(distances))]


def select(rows, target_recall=None, latency_budget_ms=None):
    """Pick the configuration to recommend from measured rows, and say why."""
    if not rows:
        return None, False, "nothing was measured"
    within_budget = [row for row in rows if latency_budget_ms is None or row["took_mean_ms"] <= latency_budget_ms]
    if target_recall is not None:
        feasible = [row for row in within_budget if row["recall_mean"] >= target_recall]
        if feasible:
            best = min(feasible, key=lambda row: (row["took_mean_ms"], row["config"]["num_candidates"]))
            return best, True, f"lowest measured latency among configurations reaching recall {target_recall}"
        pool = within_budget or rows
        best = max(pool, key=lambda row: (row["recall_mean"], -row["took_mean_ms"]))
        return best, False, f"no measured configuration reached recall {target_recall}; highest recall found instead"
    if latency_budget_ms is not None and within_budget:
        best = max(within_budget, key=lambda row: (row["recall_mean"], -row["took_mean_ms"]))
        return best, True, f"highest measured recall within {latency_budget_ms} ms"
    if latency_budget_ms is not None:
        best = min(rows, key=lambda row: row["took_mean_ms"])
        return best, False, f"no measured configuration fit {latency_budget_ms} ms; fastest found instead"
    best = knee(pareto_front(rows))
    return best, True, "knee of the measured recall/latency frontier: past here, recall costs disproportionate latency"


def _distance_matrix(candidates, measured, knobs):
    """Per-knob-normalized distance from each candidate to the nearest measured point."""
    spans = np.array([max(knob.encoded_bounds[1] - knob.encoded_bounds[0], 1e-9) for knob in knobs])
    candidate_points = np.array([encode(config, knobs) for config in candidates], dtype=float) / spans
    measured_points = np.array([encode(config, knobs) for config in measured], dtype=float) / spans
    if not len(measured_points):
        return np.full(len(candidates), np.inf)
    return np.min(np.linalg.norm(candidate_points[:, None, :] - measured_points[None, :, :], axis=2), axis=1)


def propose(surrogate, candidates, measured_configs, knobs, target_recall, latency_budget_ms, count):
    """Which configurations to spend the next measurements on, and what we expect of them.

    Two kinds of pick, because the loop has two jobs. *Exploit*: the surface's best
    answer to the caller's actual question, which is what we want verified. *Explore*:
    the point where the recall surface is least sure near the interesting region --
    measuring there sharpens the next round's answer even if the point itself is a
    poor configuration.
    """
    prediction = surrogate.predict(candidates)
    recall_low, latency_high = prediction["recall_low"], prediction["latency_high_ms"]
    novelty = _distance_matrix(candidates, measured_configs, knobs)

    feasible = np.ones(len(candidates), dtype=bool)
    if target_recall is not None:
        feasible &= recall_low >= target_recall
    if latency_budget_ms is not None:
        feasible &= latency_high <= latency_budget_ms

    if target_recall is not None:
        # Cheapest configuration the surface is confident clears the target. If none is,
        # chase feasibility instead: rank by how close the pessimistic recall gets.
        order = (
            np.argsort(latency_high + np.where(feasible, 0.0, np.inf))
            if feasible.any()
            else np.argsort(-recall_low)
        )
    else:
        # No target: verify the predicted frontier itself, knee first, then spread.
        front = pareto_front(
            [{"i": index, "r": prediction["recall"][index], "l": prediction["latency_ms"][index]} for index in range(len(candidates))],
            recall=lambda row: row["r"],
            latency=lambda row: row["l"],
        )
        ranked = [knee(front, recall=lambda row: row["r"], latency=lambda row: row["l"])]
        ranked += [row for row in front if row is not ranked[0]]
        order = np.array([row["i"] for row in ranked] or [int(np.argmax(prediction["recall"]))])

    known = {config_key(config, knobs) for config in measured_configs}
    picks = []
    for index in order:
        config = candidates[int(index)]
        key = config_key(config, knobs)
        if key in known or novelty[int(index)] < MIN_PROPOSAL_DISTANCE:
            continue
        known.add(key)
        picks.append({"config": config, "kind": "exploit", "predicted": _prediction_at(prediction, int(index))})
        if len(picks) >= max(1, count - 1):
            break
    if not picks:
        # Everything worth exploiting is already measured or too close to a measured
        # point to be informative; verify the best unmeasured point regardless.
        for index in order:
            config = candidates[int(index)]
            if config_key(config, knobs) not in known:
                known.add(config_key(config, knobs))
                picks.append({"config": config, "kind": "exploit", "predicted": _prediction_at(prediction, int(index))})
                break

    interesting = feasible if feasible.any() else np.ones(len(candidates), dtype=bool)
    if target_recall is not None:
        # Near the boundary is where uncertainty changes the answer, not in the safe interior.
        interesting = np.abs(prediction["recall"] - target_recall) < 0.05
        if not interesting.any():
            interesting = np.ones(len(candidates), dtype=bool)
    unsure = prediction["recall_sigma"] * interesting * (novelty >= MIN_PROPOSAL_DISTANCE)
    if unsure.max() > 0:
        index = int(np.argmax(unsure))
        if config_key(candidates[index], knobs) not in known:
            picks.append({"config": candidates[index], "kind": "explore", "predicted": _prediction_at(prediction, index)})
    return picks[:count]


def _prediction_at(prediction, index):
    return {key: round(float(values[index]), 5) for key, values in prediction.items()}


def collect_probes_from(client, profile, count, request, seed, progress=None):
    """Probe vectors, honouring ``generate_queries`` or an explicit ``query_cache`` file.

    Probe choice decides what "recall" means for the whole run, so a missing or
    mismatched source is an error rather than a silent fall back to the built-in cache —
    otherwise a typo'd path would quietly measure a different, easier question.
    """
    if request.get("generate_queries"):
        return queries.probes(
            count,
            refresh=bool(request.get("refresh_queries")),
            dims=profile.get("dims"),
            model=request.get("generator_model") or queries.BEDROCK_MODEL,
            region=request.get("generator_region") or queries.BEDROCK_REGION,
            progress=progress,
        )
    path = request.get("query_cache")
    if not path:
        return collect_probes(
            client,
            profile,
            count,
            seed=seed,
            supplied=request.get("query_vectors"),
            use_cache=bool(request.get("use_query_cache", True)),
        )
    if not Path(path).exists():
        raise TuneError(f"[query_cache] {path} does not exist")
    probes = cached_probes(profile, count, cache=path)
    if not probes:
        raise TuneError(
            f"[query_cache] {path} has no usable vectors for [{profile['field']}]; "
            f"it must contain a 'vectors' array of {profile['dims']}-dimensional rows"
        )
    for probe in probes:
        probe["origin"] = f"query_cache:{Path(path).name}"
    return probes


def optimize(client, index, request, progress=None):
    """Run the full loop for one index. ``request`` is the validated endpoint body."""
    started = time.time()
    profile = profile_index(client, index, request.get("field"))

    k = int(request.get("k", 10))
    if k < 1:
        raise TuneError("[k] must be at least 1")
    probe_count = int(request.get("probe_queries", 8))
    if not 1 <= probe_count <= 500:
        raise TuneError("[probe_queries] must be between 1 and 500")
    target_recall = request.get("target_recall")
    if target_recall is not None and not 0 < float(target_recall) <= 1:
        raise TuneError("[target_recall] must be greater than 0 and at most 1")
    latency_budget_ms = request.get("latency_budget_ms")
    repeats, warmup = int(request.get("repeats", 3)), int(request.get("warmup", 1))
    design_points = int(request.get("design_points", 12))
    rounds = int(request.get("rounds", 3))
    per_round = int(request.get("proposals_per_round", 3))
    max_measurements = int(request.get("max_measurements", 28))
    deadline = time.monotonic() + float(request.get("max_seconds", 900))
    seed = int(request.get("seed", 42))

    knobs = active_knobs(
        profile,
        k,
        max_num_candidates=int(request.get("max_num_candidates", 3200)),
        tune_budget=bool(request.get("tune_visit_policy", True)),
        tune_oversample=bool(request.get("tune_oversample", True)),
    )

    probes = collect_probes_from(client, profile, probe_count, request, seed, progress)
    if progress:
        progress(f"{len(probes)} probe queries from {probes[0]['origin']}; knobs {[knob.name for knob in knobs]}")
    truth, truth_stats = ground_truth(
        client,
        profile,
        probes,
        k,
        overfetch=request.get("exact_overfetch"),
        timeout=request.get("exact_timeout", "5m"),
        progress=progress,
    )

    contract = store.signature(profile, probes, k, repeats, warmup)
    reused = store.load(profile, contract) if bool(request.get("reuse_measurements", True)) else []
    reused = [row for row in reused if all(knob.name in row["config"] for knob in knobs)]
    rows, seen = list(reused), {config_key(row["config"], knobs) for row in reused}
    fresh = []
    stopped_early = False

    def spent():
        return len(fresh) + (1 if baseline else 0)

    def exhausted():
        """Budget is work done *this* run: rows reused from the store were free."""
        nonlocal stopped_early
        if spent() >= max_measurements or time.monotonic() > deadline:
            stopped_early = True
            return True
        return False

    def run_config(config, stage):
        key = config_key(config, knobs)
        if key in seen:
            return next(row for row in rows if config_key(row["config"], knobs) == key)
        if exhausted():
            return None
        row = measure(client, profile, config, probes, truth, k, repeats, warmup)
        row["stage"] = stage
        seen.add(key)
        rows.append(row)
        fresh.append(row)
        if progress:
            progress(f"{stage}: {config} -> recall {row['recall_mean']:.3f} took {row['took_mean_ms']:.2f}ms")
        return row

    # The baseline is measured for comparison but kept out of the training set and the
    # recommendation pool. It leaves every optional knob out of the request, so its
    # position in the knob box is whatever the mapping defaults to -- unknown, and
    # therefore not encodable as a feature vector. The grid covers that region anyway
    # with knobs stated explicitly.
    baseline = measure(client, profile, baseline_config(knobs, k), probes, truth, k, repeats, warmup)
    baseline["stage"] = "baseline"
    if progress:
        progress(
            f"baseline: {baseline['config']} -> recall {baseline['recall_mean']:.3f} "
            f"took {baseline['took_mean_ms']:.2f}ms"
        )

    for config in anchor_configs(knobs):
        run_config(config, "anchor")
    for config in sobol_design(knobs, max(0, design_points - len(rows)), seed):
        run_config(config, "design")

    if len(rows) < 3:
        raise TuneError(
            "fewer than 3 configurations could be measured; raise max_measurements or max_seconds"
        )

    candidates = grid(knobs)
    surrogate = Surrogate(knobs, kind=request.get("model", "auto"), seed=seed).fit(rows)
    verification, history = [], [dict(surrogate.diagnostics)]

    for round_number in range(rounds):
        if exhausted():
            break
        picks = propose(
            surrogate,
            candidates,
            [row["config"] for row in rows],
            knobs,
            float(target_recall) if target_recall is not None else None,
            float(latency_budget_ms) if latency_budget_ms is not None else None,
            per_round,
        )
        if not picks:
            break
        measured_any = False
        for pick in picks:
            row = run_config(pick["config"], f"verify_{round_number + 1}_{pick['kind']}")
            if row is None:
                break
            measured_any = True
            verification.append(
                {
                    "round": round_number + 1,
                    "kind": pick["kind"],
                    "config": pick["config"],
                    "predicted": pick["predicted"],
                    "measured": {"recall_mean": row["recall_mean"], "took_mean_ms": row["took_mean_ms"]},
                    "recall_error": round(row["recall_mean"] - pick["predicted"]["recall"], 4),
                    "latency_error_ms": round(row["took_mean_ms"] - pick["predicted"]["latency_ms"], 3),
                }
            )
        if not measured_any:
            break
        surrogate = Surrogate(knobs, kind=request.get("model", "auto"), seed=seed).fit(rows)
        history.append(dict(surrogate.diagnostics))

    if fresh:
        store.save(profile, contract, fresh)

    recommended, objective_met, reason = select(
        rows,
        float(target_recall) if target_recall is not None else None,
        float(latency_budget_ms) if latency_budget_ms is not None else None,
    )
    front = pareto_front(rows)
    speedup = None
    if recommended and baseline and recommended["took_mean_ms"] > 0:
        speedup = round(baseline["took_mean_ms"] / recommended["took_mean_ms"], 2)

    prediction = surrogate.predict(candidates)
    predicted_front = pareto_front(
        [
            {
                "config": candidates[index],
                "predicted_recall": round(float(prediction["recall"][index]), 4),
                "predicted_recall_low": round(float(prediction["recall_low"][index]), 4),
                "predicted_latency_ms": round(float(prediction["latency_ms"][index]), 3),
            }
            for index in range(len(candidates))
        ],
        recall=lambda row: row["predicted_recall"],
        latency=lambda row: row["predicted_latency_ms"],
    )

    return {
        "index": profile["index"],
        "field": profile["field"],
        "k": k,
        "objective": (
            f"minimize latency subject to recall >= {target_recall}"
            if target_recall is not None
            else "maximize recall, minimize latency (frontier)"
        ),
        "objective_met": objective_met,
        "recommended": recommended,
        "recommendation_reason": reason,
        "example_query": example_query(profile, recommended["config"], k) if recommended else None,
        "baseline": baseline,
        "speedup_vs_baseline": speedup,
        "recall_gain_vs_baseline": (
            round(recommended["recall_mean"] - baseline["recall_mean"], 4) if recommended and baseline else None
        ),
        "measured_pareto": front,
        "predicted_pareto": predicted_front[:40],
        "verification": verification,
        "model": {
            **surrogate.diagnostics,
            "verdict": surrogate.trust(),
            "seeded_from_store": len(reused),
            "refits": len(history),
        },
        "knobs": [knob.as_dict() for knob in knobs],
        "measured": rows,
        "configs_measured": len(rows) + 1,
        "configs_measured_this_run": spent(),
        "searches_issued": spent() * searches_per_config(len(probes), repeats, warmup),
        "profile": profile,
        "ground_truth": {
            "mode": "exact_script_score",
            "probe_count": len(probes),
            "probe_origin": probes[0]["origin"],
            **truth_stats,
        },
        "stopped_early": stopped_early,
        "elapsed_seconds": round(time.time() - started, 2),
        "caveats": [
            "The recommendation is a measured configuration; the regressor only chose where to measure.",
            "Recall is measured against an exhaustive script_score scan of this index, not relevance labels.",
            "Latency is server-reported took on one single-node workstation under whatever else is running;"
            " differences smaller than took_stdev_ms are noise, not a result.",
            "predicted_pareto away from the verified region is interpolation, not measurement.",
            "Probe queries harvested from document vectors are easier than real user queries, so recall runs optimistic.",
        ],
    }, surrogate
