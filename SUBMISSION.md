# Submission

Fill this in as you build. It is the first thing judges read.

## Team

- Team name: FOVEA
- Project name: FOVEA: Adaptive Elasticsearch Search Optimizer
- Members: Joywin Bennis, Vaibhav K Salian, Santhsim Virile Pinto

## Problem

Elasticsearch provides powerful retrieval capabilities such as BM25, ANN, DiskBBQ, and RRF, but these are designed as general-purpose retrieval mechanisms. In e-commerce, every product catalog is different, with its own product types, attributes, vector distributions, and query patterns.

The retrieval parameters that work well for one catalog may not work well for another, creating a trade-off between recall and latency. Finding the right configuration for each catalog currently requires manual experimentation and benchmarking, while some DiskBBQ retrieval controls are not exposed for tuning in standard Elasticsearch.

## Solution

**FOVEA** is an automated Elasticsearch retrieval optimizer for e-commerce. A retailer provides its product catalog, which is embedded using **Jina v5 Small Text** and indexed in Elasticsearch with **BM25 + DiskBBQ**. **RRF** combines keyword and semantic retrieval results.

### How does FOVEA optimize it?

FOVEA benchmarks the actual product catalog and optimizes the **Recall@k vs. latency trade-off**. It tests parameters such as:

- `budget_multiplier`
- `min_visit_percentage`
- `max_visit_percentage`
- `small_segment_boost_multiplier`
- `segment_size_cap_multiplier`
- `num_candidates`
- `oversample`

We modified the **Elasticsearch Java core** to expose additional DiskBBQ controls that are not normally available for tuning. FOVEA's optimizer then uses **measured results, surrogate models, and active learning** to identify and verify the best configuration.

### How does a user go from question to answer?

```text
User Query
    ↓
Query Embedding
    ↓
Search Prioritizer
    ↓
BM25 + DiskBBQ
    ↓
RRF
    ↓
Ranked Products
```
**Result**

FOVEA stores the verified configuration for the catalog, so subsequent searches use catalog-specific retrieval parameters instead of generic defaults, targeting better Recall@k with low latency.


## Architecture

<img width="1536" height="1024" alt="f2f6c478-0f2c-408e-8985-8624887ca09c (1)" src="https://github.com/user-attachments/assets/1444669d-5ce1-4087-b619-47a6292da019" />


## Demo

- Live URL or recording:
- How to run locally:
- Sample queries or prompts:

## What we used

- Elastic:
- AWS:
- Sarvam:
- Other:

## What we would do next

What would you add with more time?
