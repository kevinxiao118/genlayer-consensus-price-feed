# v0.4.0
# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }
"""
ConsensusPriceFeed - multi-source price aggregation with outlier rejection
and median consensus for GenLayer.

A single price endpoint can be stale, manipulated or simply wrong. This feed
fetches the same asset from several independent web sources, normalises each
into a canonical numeric quote inside one strict_eq consensus block, discards
quotes that deviate beyond a caller-supplied tolerance from the cohort median,
and publishes the median of the surviving quotes. If too few sources survive,
the feed returns INSUFFICIENT instead of silently emitting a bad price.

Every observation, the rejected set and the final consensus are persisted, so
each published price is replayable and auditable from contract state alone.
"""

import json
import genlayer as gl
from genlayer.types import *


class ConsensusPriceFeed(gl.contract.Contract):
    asset: str
    source_urls: str
    tolerance_bps: u256
    min_sources: u256
    observations: str
    accepted: str
    rejected: str
    median_price: u256
    status: str
    rounds_total: u256

    def __init__(self):
        self.asset = ""
        self.source_urls = "[]"
        self.tolerance_bps = u256(500)
        self.min_sources = u256(2)
        self.observations = "[]"
        self.accepted = "[]"
        self.rejected = "[]"
        self.median_price = u256(0)
        self.status = ""
        self.rounds_total = u256(0)

    def _median(self, values):
        ordered = sorted(values)
        n = len(ordered)
        if n == 0:
            return 0
        mid = n // 2
        if n % 2 == 1:
            return ordered[mid]
        return (ordered[mid - 1] + ordered[mid]) // 2

    @gl.public.write
    def configure(self, asset: str, source_urls_json: str, tolerance_bps: u256, min_sources: u256) -> str:
        urls = json.loads(source_urls_json)
        if not isinstance(urls, list) or len(urls) == 0:
            raise Exception("source_urls_json must be a non-empty JSON array of URLs")
        if not asset.strip():
            raise Exception("asset must not be empty")
        if int(tolerance_bps) < 0 or int(tolerance_bps) > 10000:
            raise Exception("tolerance_bps must be between 0 and 10000")
        if int(min_sources) < 1 or int(min_sources) > len(urls):
            raise Exception("min_sources must be between 1 and the number of sources")

        self.asset = asset
        self.source_urls = json.dumps(urls, sort_keys=True)
        self.tolerance_bps = tolerance_bps
        self.min_sources = min_sources
        self.observations = "[]"
        self.accepted = "[]"
        self.rejected = "[]"
        self.median_price = u256(0)
        self.status = "CONFIGURED"
        return "CONFIGURED"

    @gl.public.write
    def update_price(self) -> str:
        urls = json.loads(self.source_urls)
        if len(urls) == 0:
            raise Exception("feed is not configured")
        asset = self.asset
        tolerance = int(self.tolerance_bps)
        minimum = int(self.min_sources)

        def collect() -> str:
            rows = []
            for source_url in urls:
                url = str(source_url)
                try:
                    page_text = str(gl.nondet.web.request(url))[:6000]
                    task = (
                        "You are a strict market data normaliser.\n"
                        "ASSET: " + asset + "\n"
                        "PAGE CONTENT FROM " + url + ":\n" + page_text + "\n\n"
                        "Extract the current spot price of the asset from this page.\n"
                        "Respond with JSON only, no prose and no markdown:\n"
                        '{"price": <positive integer in USD, no decimals>, "observed": true}\n'
                        "If the page does not state a usable price, respond:\n"
                        '{"price": 0, "observed": false}'
                    )
                    raw = str(gl.nondet.exec_prompt(task)).strip()
                    start = raw.find("{")
                    end = raw.rfind("}")
                    if start >= 0 and end > start:
                        raw = raw[start:end + 1]
                    parsed = json.loads(raw)
                    price = int(parsed.get("price", 0))
                    observed = bool(parsed.get("observed", False))
                    if not observed or price <= 0:
                        price = 0
                except Exception as error:
                    price = 0

                rows.append({"url": url, "price": price})
            return json.dumps(rows, sort_keys=True)

        payload = gl.eq_principle.strict_eq(collect)
        observations = json.loads(payload if isinstance(payload, str) else str(payload))

        positive = [int(r["price"]) for r in observations if int(r["price"]) > 0]
        accepted = []
        rejected = []
        if len(positive) > 0:
            centre = self._median(positive)
            for row in observations:
                price = int(row["price"])
                if price <= 0:
                    row["reason"] = "NO_QUOTE"
                    rejected.append(row)
                    continue
                deviation_bps = abs(price - centre) * 10000 // centre if centre > 0 else 0
                row["deviation_bps"] = deviation_bps
                if deviation_bps > tolerance:
                    row["reason"] = "OUTLIER"
                    rejected.append(row)
                else:
                    accepted.append(row)

        self.observations = json.dumps(observations, sort_keys=True)
        self.accepted = json.dumps(accepted, sort_keys=True)
        self.rejected = json.dumps(rejected, sort_keys=True)
        self.rounds_total = u256(int(self.rounds_total) + 1)

        if len(accepted) < minimum:
            self.status = "INSUFFICIENT"
            return self.status

        self.median_price = u256(self._median([int(r["price"]) for r in accepted]))
        self.status = "PUBLISHED"
        return self.status

    @gl.public.view
    def get_price(self) -> dict:
        return {
            "asset": self.asset,
            "status": self.status,
            "median_price": int(self.median_price),
            "tolerance_bps": int(self.tolerance_bps),
            "min_sources": int(self.min_sources),
        }

    @gl.public.view
    def get_observations(self) -> dict:
        return {
            "observations": json.loads(self.observations),
            "accepted": json.loads(self.accepted),
            "rejected": json.loads(self.rejected),
        }

    @gl.public.view
    def stats(self) -> dict:
        return {"rounds": int(self.rounds_total)}
