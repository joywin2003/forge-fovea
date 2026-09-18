# The maths

What the optimizer actually computes, and why each choice is the one it is. Companion to
[README.md](README.md), which covers how to run it. Code references point at the
implementation of each piece.

## 1. The problem

A configuration is a point in a box of tunable knobs:

```
x = (c, b, s) ∈ X ⊂ R³

  c = num_candidates                      ∈ [max(k,10), C]      any ANN field
  b = visit_policy.budget_multiplier      ∈ [0.1, 3.0]          DiskBBQ only
  s = rescore_vector.oversample           ∈ [1.0, 6.0]          quantized only
```

Which coordinates exist depends on the field's `index_options`, so `X` is 1-, 2-, or
3-dimensional ([`space.active_knobs`](space.py)). Two unknown functions map it to the
things we care about:

```
r : X → [0,1]     mean recall@k
ℓ : X → R₊        mean server-reported took, in milliseconds
```

Neither has a closed form. Both are *monotone non-decreasing* in every coordinate —
more candidates, more visit budget, more oversampling each search strictly more of the
index — and that single structural fact is what makes the whole approach work.

We want to maximize `r` and minimize `ℓ`. These conflict, so there is no single optimum;
there is a **Pareto set**

```
P = { x ∈ X : ∄ x′ ∈ X with r(x′) ≥ r(x) and ℓ(x′) ≤ ℓ(x), one strict }
```

The service answers three specializations, chosen by which fields the request sets:

| Request | Problem solved |
| --- | --- |
| neither | report `P`, recommend its knee (§6.2) |
| `target_recall = ρ` | `min ℓ(x) s.t. r(x) ≥ ρ` |
| `latency_budget_ms = L` | `max r(x) s.t. ℓ(x) ≤ L` |
| both | the above, intersected |

## 2. What a measurement is

Neither `r` nor `ℓ` is observed directly; both are estimated from a finite sample
([`measure.measure`](measure.py)).

**Recall.** For probe query `q` let `G_q` be the exact top-k neighbour set, obtained by
an exhaustive `script_score` scan under the field's own similarity, and `A_q(x)` the set
the ANN search returns. Ties at the boundary are not misses: with `σ_k` the score of the
k-th exact neighbour,

```
G_q = { d : score(d, q) ≥ σ_k }          (may exceed k documents)
recall_q(x) = |A_q(x) ∩ G_q| / k
```

Over `m` probes the estimator is the sample mean `r̂(x) = (1/m) Σ_q recall_q(x)`.

Two consequences worth internalizing:

- **Granularity.** Each `recall_q` is a multiple of `1/k`, so `r̂` is a multiple of
  `1/(mk)`. With m=4, k=10 the finest distinction observable is 0.025. No regressor can
  resolve structure below the quantization of its own training labels.
- **Variance.** Treating probes as i.i.d., `Var(r̂) = σ²_probe / m`, and probe-to-probe
  variation dominates repeat-to-repeat variation. Raising `probe_queries` reduces
  recall error; raising `repeats` does not.

The service also reports `recall_p10` and `recall_min`, because `r̂` is a mean over a
distribution that is usually left-skewed. A mean of 0.96 with a p10 of 0.70 means a
tenth of queries get a visibly worse result page, and optimizing `r̂` alone will select
exactly that.

**Latency.** `ℓ̂(x)` is the mean of the server's `took` over `m × repeats` timed
searches, after discarding `warmup` per probe. `took_stdev_ms` accompanies it: a
difference between two configurations smaller than that is noise, not a result.

## 3. Feature encoding

Before modelling, `x` is mapped to features ([`space.encode`](space.py)):

```
φ(x) = ( log₂ c , b , s )
```

`num_candidates` enters logarithmically because both objectives respond to *ratios*
of it, not differences: 25→50 changes recall about as much as 800→1600. On a linear
axis a smooth-kernel model would spend almost all its resolution on the expensive tail
and treat the sensitive region near the bottom as a single point.

Features are then standardized to zero mean and unit variance
([`Surrogate.fit`](surrogate.py)), which matters because both model families measure
distance in feature space, and `log₂c ∈ [3.3, 11.6]` against `b ∈ [0.1, 3.0]` would
otherwise let one coordinate dominate the metric for purely dimensional reasons.

## 4. The surrogates

Two independent regressions are fitted, one per objective, on `n` measured points
`{(φ(xᵢ), yᵢ)}`.

### 4.1 Gaussian process (default, n ≲ 60)

Model `y(φ) ~ GP(μ, K)` with a Matérn 5/2 kernel plus a white-noise term:

```
k(φ, φ′) = θ · (1 + √5·ρ + 5ρ²/3) · exp(−√5·ρ) + σ²_n · δ(φ, φ′)

        ρ = ‖(φ − φ′) ⊘ λ‖₂        λ = per-dimension length scales (ARD)
```

Posterior at a new point, with `K = K(Φ,Φ) + σ²_n I` and `k_* = K(Φ, φ_*)`:

```
mean      μ(φ_*) = k_*ᵀ K⁻¹ y
variance  σ²(φ_*) = k(φ_*, φ_*) − k_*ᵀ K⁻¹ k_*
```

Hyperparameters `(θ, λ, σ²_n)` are fitted by maximizing the log marginal likelihood

```
log p(y | Φ) = −½ yᵀK⁻¹y − ½ log|K| − (n/2) log 2π
```

Three reasons this is the right default here:

- **It works at n ≈ 12.** Matérn 5/2 assumes the surface is twice differentiable, which
  is a fair description of recall and latency against these knobs, and that assumption
  does most of the work when data is scarce.
- **It returns a calibrated `σ(φ_*)`**, not just a point estimate. §5 spends that.
- **The white-noise term is fitted, not assumed.** Timing jitter on a loaded workstation
  is absorbed into `σ²_n` rather than being interpolated as signal. ARD length scales
  do the same for knobs that turn out not to matter: `λⱼ → ∞` switches coordinate `j`
  off, which is why hyperparameters hitting their bounds is an expected outcome here
  rather than a fault, and why those warnings are suppressed.

The cost is `O(n³)` per fit — irrelevant at n < 100 next to one measured configuration.

### 4.2 Monotonic gradient boosting (n > 60, or on request)

An additive model `F(φ) = Σ_t η·h_t(φ)` of regression trees, each split constrained so
that `F` is non-decreasing in every feature (`monotonic_cst = [1,…,1]`). This encodes
the structural fact from §1 directly into the hypothesis class: no amount of data can
make it predict that more visit budget yields less recall. Where a GP reverts to its
prior mean outside the sampled region, this keeps extrapolating in the physically
correct direction.

Bounds come from two extra fits under the **pinball loss**

```
L_τ(y, ŷ) = max( τ(y − ŷ), (τ−1)(y − ŷ) )
```

at τ = 0.10 and τ = 0.90, whose minimizers are the conditional 10th and 90th
percentiles. The half-interquantile range `(q₉₀ − q₁₀)/2` is used as the spread, which
equals σ to within ~20% for near-normal residuals.

### 4.3 Why latency is modelled in log space

The latency surrogate is fitted on `log(1 + ℓ)` and inverted with `expm1`. This buys
three things at once: predictions can never go negative; multiplicative noise (latency
varies by a *percentage* under load, not by a fixed millisecond count) becomes additive
and homoscedastic, which is what both models assume; and the response to `log₂c` becomes
closer to linear, which is easier to fit from few points.

Reported diagnostics are inverted back to milliseconds before the error is computed, so
`model.latency_ms.mae` is readable rather than being an error in log-milliseconds.

## 5. From uncertainty to decisions

Each surrogate yields a mean and a spread. Decisions use one-sided 90% bounds, with
`z = Φ⁻¹(0.9) = 1.2816`:

```
r₋(x) = clip( μ_r(x) − z·σ_r(x), 0, 1 )        pessimistic recall
ℓ₊(x) = expm1( μ_ℓ(x) + z·σ_ℓ(x) )             pessimistic latency
```

Constraints are evaluated on `r₋` and ranked by `ℓ₊`, never on the means. This is not
conservatism for its own sake — it fixes a specific failure. Selecting `argmax μ̂` over
thousands of grid points is a maximum over noisy estimates, so the winner is
systematically the point whose *error* is most favourable, and its realized value is
biased below its prediction. That is the **optimizer's curse**, and it gets worse as the
candidate set grows. Penalizing by `z·σ` means a point predicted at 0.97 ± 0.05 loses to
one predicted at 0.95 ± 0.005 — uncertainty must be earned down by measurement, not
rewarded.

The same reasoning is why §7 exists: the service never reports a predicted optimum. It
reports a *measured* one.

## 6. Optimization on the surrogate

The fitted surfaces are evaluated on a dense grid `X_grid` — per-knob axes, evenly
spaced in *encoded* space so `num_candidates` stays geometric, ~1,500 points for a 3-knob
index ([`space.grid`](space.py)). Two `predict` calls over the whole grid cost
milliseconds, against ~30 seconds for one real measurement, so exhaustive enumeration is
simply cheaper than being clever.

### 6.1 Constrained selection

```
target_recall ρ:   argmin ℓ₊(x)  over { x : r₋(x) ≥ ρ }
latency budget L:  argmax r₋(x)  over { x : ℓ₊(x) ≤ L }
```

If the feasible set is empty, the ranking falls back to `argmax r₋` — chase feasibility
first, optimize second.

### 6.2 Frontier and knee

Pareto filtering is done by a sweep rather than the `O(n²)` pairwise definition
([`optimize.pareto_front`](optimize.py)): sort by `(ℓ ascending, r descending)`, walk the
list keeping a running maximum of recall, and retain a point only if it strictly
improves on that maximum. Correctness follows from the sort order — any point that could
dominate `x` appears before it and has already raised the running maximum to at least
`r(x)`. That is `O(n log n)`, which matters when it runs over the prediction grid.

With no target, the recommended point is the frontier's **knee**. Normalize the front to
the unit square,

```
r̃ᵢ = (rᵢ − r_min)/(r_max − r_min)        ℓ̃ᵢ = (ℓᵢ − ℓ_min)/(ℓ_max − ℓ_min)
```

take the chord `v` from the first frontier point `p₁` to the last `p_N`, and choose the
point of maximum perpendicular distance from it:

```
dᵢ = | v₁·(pᵢ − p₁)₂ − v₂·(pᵢ − p₁)₁ | / ‖v‖₂        knee = argmax dᵢ
```

This is the point of diminishing returns: past it, buying recall starts costing
disproportionate latency. Normalization is not cosmetic — without it the answer would
depend on whether latency is expressed in milliseconds or seconds. With fewer than three
frontier points there is no elbow to find, and the highest-recall point is returned.

## 7. Active learning: which measurements to buy next

Each round proposes up to `proposals_per_round` configurations
([`optimize.propose`](optimize.py)), of two kinds:

**Exploit** — the constrained optimum from §6.1. This is the answer the model currently
believes, and measuring it either confirms it or refutes it.

**Explore** — `argmax σ_r(x)` restricted to the *interesting* region: for a recall
target, the boundary band `|μ_r(x) − ρ| < 0.05`. Uncertainty deep in the feasible
interior is irrelevant, because resolving it cannot change the decision; uncertainty at
the constraint boundary is exactly what decides which side a configuration falls on.
This is a decision-theoretic value-of-information argument, not a generic
space-filling rule.

Both are filtered for novelty: a proposal within normalized distance 0.15 of an
already-measured point is skipped, since a near-duplicate mostly re-measures noise.

```
dist(x, X_measured) = min_{x′} ‖ (φ(x) − φ(x′)) ⊘ span ‖₂
```

After each round the models are refitted on the enlarged set. This is Bayesian
optimization with a constraint, and it is self-correcting: a proposal that measures at
0.91 against a prediction of 0.96 both loses the competition and moves the surface
locally, so the next round's proposal is better informed.

**The reported recommendation is always selected from measured rows** — §6.1 applied to
`{(r̂(xᵢ), ℓ̂(xᵢ))}`, not to predictions ([`optimize.select`](optimize.py)). The maths
above decides *where to spend measurements*; measurement decides *what to report*.

## 8. Validating the surrogate

Both surfaces are cross-validated by K-fold (K = min(5, n)) with predictions collected
out-of-fold ([`surrogate._cross_validated`](surrogate.py)):

```
MAE = (1/n) Σ |yᵢ − ŷ₍₋fold(i)₎|              R² = 1 − Σ(yᵢ−ŷᵢ)² / Σ(yᵢ−ȳ)²
```

MAE is the number to read. R² is unstable at n ≈ 12 because its denominator is the
sample variance of a small, deliberately spread-out design, and a space-filling design
inflates that variance — which flatters R² for reasons unrelated to fit quality.

`model.verdict` thresholds the recall MAE: ≤ 0.02 usable for ranking configurations,
≤ 0.05 directional only, above that unreliable. Note the floor from §2 — with m probes at
k neighbours, labels are quantized to `1/(mk)`, so an MAE materially below that is not
achievable no matter how good the model is.

Independently of cross-validation, the `verification` block reports each proposal's
prediction beside its measurement:

```
recall_error     = r̂(x) − μ_r(x)
latency_error_ms = ℓ̂(x) − expm1(μ_ℓ(x))
```

These are genuinely held-out — the point was chosen before it was measured — and they
are the most honest accuracy signal the service produces. Systematically negative
`recall_error` on exploit proposals is the optimizer's curse of §5 showing through, and
means `z` is too small for this surface.

## 9. Assumptions, and where they break

- **Monotonicity** is assumed by the GBT constraints and relied on by the search. The
  DiskBBQ per-segment formula clamps at a cap, so the true surface has a knee; the GP
  models it smoothly and can round the corner off. Verification rounds correct this at
  the optimum, not globally.
- **Stationarity.** A single kernel length scale per dimension assumes the surface is
  equally wiggly everywhere. Recall against `num_candidates` is not: it climbs steeply
  then saturates hard. The `log₂` encoding absorbs much of this; a warped or
  monotone-transformed GP would absorb the rest.
- **Independence of the two objectives.** They are fitted separately, though they are
  strongly correlated through `x`. A multi-output GP would share strength between them;
  with n ≈ 12 it would also have more hyperparameters than data to fit them.
- **Stable measurement conditions.** Latency is one sample of a machine-state
  distribution. Everything here is a comparison between configurations measured back to
  back, not a capacity estimate. When the between-configuration spread is smaller than
  the within-configuration `took_stdev_ms`, the latency half of the objective is
  unmeasurable at that scale, and the result should be read as "cheapest setting that
  holds recall" rather than "this setting is faster".
- **Recall is not relevance.** Ground truth is exhaustive vector search, not the ESCI
  judgements. `r(x) = 1` means the ANN search matched brute force; it says nothing about
  whether brute force ranks well for shoppers.
- **Extrapolation.** Outside the fitted box the GP reverts toward its prior mean and the
  bands widen, which is honest but useless. `/predict` flags any coordinate it had to
  clamp (`clamped_to_model_range`) rather than answering as if the point were in range.
