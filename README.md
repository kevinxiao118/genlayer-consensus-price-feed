# ConsensusPriceFeed

A GenLayer Intelligent Contract that builds a consensus price from multiple independent web sources.

## Problem

A single price endpoint can be stale, manipulated, or simply wrong. Downstream contracts that read one feed inherit every one of those failures.

## Approach

1. `configure(asset, source_urls_json, tolerance_bps, min_sources)` registers the asset, source URLs, outlier tolerance (basis points) and minimum surviving sources.
2. `update_price()` fetches every source, normalises each into a canonical integer quote via `gl.nondet.web.request` + `gl.nondet.exec_prompt` inside a single `gl.eq_principle.strict_eq` consensus block, then:
   - computes the cohort median,
   - rejects quotes deviating beyond `tolerance_bps` (labelled `OUTLIER`) and unusable pages (`NO_QUOTE`),
   - publishes the median of surviving quotes, or `INSUFFICIENT` if fewer than `min_sources` survive.
3. All observations, accepted/rejected sets and the final price are persisted and replayable from state.

## Public API

| Method | Kind | Purpose |
|---|---|---|
| `configure` | write | Register asset, sources, tolerance and minimum |
| `update_price` | write | Fetch, filter, publish consensus price |
| `get_price` | view | Current asset, status, median price and parameters |
| `get_observations` | view | Full per-source quotes and rejection reasons |
| `stats` | view | Number of update rounds |

## SDK

GenLayer v0.4.0 — `gl.contract.Contract`, `gl.public.write/view`, `gl.nondet.web.request`, `gl.nondet.exec_prompt`, `gl.eq_principle.strict_eq`, `u256`.

Deployed on GenLayer Studio Next (chain 61997).
