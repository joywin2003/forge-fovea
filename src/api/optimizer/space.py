r"""The kNN parameter space: which knobs exist for an index, and how to encode them.

Three knobs matter, and which ones apply depends on the field's ``index_options``:

``num_candidates``       every ANN field
``budget_multiplier``    DiskBBQ only, via the experimental ``visit_policy``
``oversample``           quantized fields only, via ``rescore_vector``

All three raise recall and cost together, which is what makes a regression surface
over them well behaved enough to optimize on.

``num_candidates`` is encoded as ``log2`` because its effect on both recall and
latency is roughly log-linear: doubling it is the meaningful step, not adding 100.
A regressor fed the raw value spends most of its resolution on the expensive tail.
"""

import math

from .engine import TuneError

# Widest ranges worth exploring. budget_multiplier must stay finite and positive, and
# oversample below 1.0 would fetch fewer candidates than requested.
BUDGET_RANGE = (0.1, 3.0)
OVERSAMPLE_RANGE = (1.0, 6.0)
MIN_CANDIDATES = 10

# Grid resolution per knob for surrogate optimization. The product is a few thousand
# points, which is two numpy predict calls -- free next to one measured config.
GRID_STEPS = {"num_candidates": 24, "budget_multiplier": 9, "oversample": 7}


class Knob:
    """One tunable parameter and the box it is searched in."""

    def __init__(self, name, low, high, log=False, integer=False):
        self.name = name
        self.low = float(low)
        self.high = float(high)
        self.log = log
        self.integer = integer

    def encode(self, value):
        return math.log2(value) if self.log else float(value)

    def decode(self, encoded):
        value = 2.0**encoded if self.log else float(encoded)
        value = min(max(value, self.low), self.high)
        return int(round(value)) if self.integer else round(value, 4)

    @property
    def encoded_bounds(self):
        return self.encode(self.low), self.encode(self.high)

    def as_dict(self):
        return {"name": self.name, "low": self.decode(self.encode(self.low)), "high": self.decode(self.encode(self.high))}


def active_knobs(profile, k, max_num_candidates=3200, tune_budget=True, tune_oversample=True):
    """The knobs this index actually supports, in a fixed feature order."""
    low = max(k, MIN_CANDIDATES)
    high = max(low, int(max_num_candidates))
    if high < low:
        raise TuneError(f"[max_num_candidates] must be at least k ({k})")
    knobs = [Knob("num_candidates", low, high, log=True, integer=True)]
    if profile.get("ivf") and tune_budget:
        knobs.append(Knob("budget_multiplier", *BUDGET_RANGE))
    if profile.get("quantized") and tune_oversample:
        knobs.append(Knob("oversample", *OVERSAMPLE_RANGE))
    return knobs


def encode(config, knobs):
    return [knob.encode(config[knob.name]) for knob in knobs]


def decode(vector, knobs):
    return {knob.name: knob.decode(value) for knob, value in zip(knobs, vector)}


def config_key(config, knobs):
    """Identity of a configuration, so a knob setting is never measured twice."""
    return tuple(config[knob.name] for knob in knobs)


def baseline_config(knobs, k):
    """The index as the application uses it today: mapping defaults, 100 candidates.

    Every knob but ``num_candidates`` is left out of the request entirely, so this
    measures the mapping's own behavior rather than a neutral-looking override.
    """
    candidates = knobs[0]
    return {"num_candidates": int(round(min(max(100.0, candidates.low), candidates.high)))}


def axis_values(knob, steps=None):
    """Evenly spaced values along a knob, in encoded space so log knobs stay log."""
    steps = steps or GRID_STEPS.get(knob.name, 8)
    low, high = knob.encoded_bounds
    if steps < 2 or high <= low:
        return [knob.decode(low)]
    span = (high - low) / (steps - 1)
    values = [knob.decode(low + span * step) for step in range(steps)]
    return sorted(dict.fromkeys(values))


def grid(knobs, steps=None):
    """Every combination of per-knob axis values: the surrogate's candidate set."""
    configs = [{}]
    for knob in knobs:
        configs = [{**config, knob.name: value} for config in configs for value in axis_values(knob, steps)]
    return configs


def knn_body(profile, config, vector, k):
    """A ``_search`` body for one configuration.

    ``visit_percentage: 0`` is sent alongside ``visit_policy`` on purpose. An explicit
    positive percentage -- including a positive *mapping* default -- bypasses the
    automatic per-segment formula that the policy scales, so without the zero the
    budget knob can silently do nothing and the regressor would learn a flat, wrong
    response for it. Zero forces the automatic path the policy actually modifies.
    """
    knn = {
        "field": profile["field"],
        "query_vector": vector,
        "k": k,
        "num_candidates": int(config["num_candidates"]),
    }
    if config.get("budget_multiplier") is not None:
        knn["visit_percentage"] = 0
        knn["visit_policy"] = {"budget_multiplier": float(config["budget_multiplier"])}
    if config.get("oversample") is not None:
        knn["rescore_vector"] = {"oversample": float(config["oversample"])}
    return {"size": k, "_source": False, "track_total_hits": False, "knn": knn}


def example_query(profile, config, k):
    return knn_body(profile, config, ["<query vector>"], k)
