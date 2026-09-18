# Submission

Fill this in as you build. It is the first thing judges read.

## Team

- Team name: FOVEA
- Project name: FOVEA: Adaptive Elasticsearch Search Optimizer
- Members: Joywin Bennis, Vaibhav K Salian, Santhsim Virile Pinto

## Problem

Elasticsearch provides powerful retrieval capabilities such as BM25, ANN, DiskBBQ, and RRF, but these are designed as general-purpose retrieval mechanisms. In e-commerce, every product catalog has its own product types, attributes, vector distributions, and query patterns.

At 1M product vectors, the choice of retrieval parameters becomes increasingly important. Parameters that work well for one catalog may not work well for another, creating a trade-off between Recall@10 and p95 latency. Finding the right configuration currently requires repeated benchmarking on the actual catalog, while some DiskBBQ retrieval controls are not exposed for tuning in standard Elasticsearch.

The challenge is therefore to build a production-grade hybrid search system that can automatically determine where to search and how much search effort to use for a specific e-commerce catalog, while maintaining high Recall@10 and low p95 latency.

## Solution

**FOVEA** is an automated Elasticsearch retrieval optimizer for e-commerce. A retailer provides its product catalog, which is embedded using **Jina v5 Small Text** and indexed in Elasticsearch with **BM25 + DiskBBQ**. **RRF** combines keyword and semantic retrieval results.

### How does FOVEA optimize it?

FOVEA benchmarks the actual product catalog and optimizes the **Recall@k vs. latency trade-off**.

It automatically tunes the parameters supported by the Elasticsearch index, including:

- num_candidates
- budget_multiplier (DiskBBQ)
- oversample (quantized vectors)

We modified the Elasticsearch Java core to expose additional DiskBBQ controls that are not normally available for tuning.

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

FOVEA returns the **optimized parameters together with their measured benchmark results**, allowing the user to understand exactly what was gained and what configuration produced it. This is explained better in the video given below

FOVEA uses:

1. Measured benchmark and judgement results from the real esci-data from amazong 1.2M vectors 
2. Constrained Bayesian optimization using surrogate models of the observed recall and log-transformed latency to select promising configurations for evaluation.
3. Pessimistic uncertainty bounds to avoid selecting configurations based only on optimistic predictions
4. Verification rounds to validate predicted improvements with real measurements with actual searches shown in the video below

### Benchmarking & Results

We benchmarked **FOVEA against the existing non-optimized Elasticsearch setup** using the same product catalog and query workload.

- **Baseline:** Traditional Elasticsearch retrieval using **BM25 + DiskBBQ + RRF** with the existing/default retrieval parameters.
- **FOVEA:** The same Elasticsearch search stack with **catalog-specific optimized retrieval parameters**.
- Both setups were evaluated using the same queries and ground-truth methodology.
- We compared **Recall@k and search latency** to measure the impact of optimization.
- This demonstrates the improvement achieved by **optimizing the existing Elasticsearch retrieval stack rather than replacing it**.

**Baseline Search → FOVEA Optimization → Optimized Search → Compare Recall@k + Latency**


## Architecture

<img width="1536" height="1024" alt="f2f6c478-0f2c-408e-8985-8624887ca09c (1)" src="https://github.com/user-attachments/assets/1444669d-5ce1-4087-b619-47a6292da019" />


## Demo

- Recordings: https://www.youtube.com/watch?v=uHn8TPGddrY
- How to run locally: check /RUNNING.md 
- Sample queries or prompts: "What is the best runner shoes for summer season"
- PPT: https://canva.link/gn9w4hp4ub5jkwo

## What we used

- **Elastic:** Elasticsearch forked from GitHub and customized at the Java core level to expose and tune additional DiskBBQ retrieval parameters(`num_candidates`, `budget_multiplier`, `oversample`)

  FOVEA then benchmarks these parameters on the actual product catalog to optimize Recall@10 and latency. :contentReference[oaicite:0]{index=0}

- **AWS:** Amazon EC2 to host Elasticsearch and the backend. Amazon Bedrock for generating realistic shopper queries and AI-based summarization. :contentReference[oaicite:1]{index=1}

- **Sarvam:** Used for AI-based language processing and conversational capabilities.

- **Other:**
  - **Next.js:** Frontend
  - **FastAPI:** Backend and optimization service
  - **Jina v5 Small Text:** Product and query embeddings
  - **Python:** Optimization, benchmarking, and ML
  - **Docker:** Deployment and local development

## What we would do next

- **Business-aware Ranking:** Prioritize products based on popularity, sales, demand, inventory, sponsorships, or retailer-defined business goals.
- **Dynamic Prioritization:** Adapt product ranking based on seasonal trends, changing demand, and real-time product performance.
- **Personalized Search:** Use a customer's buying style, preferences, and search/purchase history to personalize which products are prioritized for them.
- **Direct Product Linking:** Use the product ID or catalog identifier to resolve the corresponding product page on the retailer's actual website, allowing users to go directly from the search result to the product page and complete their purchase instead of only viewing a listing.
