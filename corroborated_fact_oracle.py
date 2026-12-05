# { "Depends": "py-genlayer:1jb45aa8ynh2a9c9xn3b7qqh8sm5q93hwfp7jqmwsfhh8jpz09h6" }
"""
CorroboratedFactOracle - a multi-source fact-resolution primitive for GenLayer.

Problem it solves
-----------------
A fact oracle that trusts one page and one LLM call is a single point of
failure. This contract resolves a claim against several independent sources and
only declares it RESOLVED when a quorum of sources agrees.

Consensus has two explicit layers
---------------------------------
1. Per source: `gl.eq_principle.strict_eq` over a canonical JSON payload.
   Validators re-fetch and re-extract and must produce byte-identical canonical
   JSON, so drifting, hallucinated, or partially-parsed extractions cannot pass.
2. Cross source: majority vote over the per-source verdicts against a
   caller-supplied quorum. Disagreement is a first-class outcome, recorded as
   UNRESOLVED with the full split preserved - it is never silently collapsed.

State is designed to be replayable: every resolution keeps the claim, the source
set, the quorum, the per-source evidence and the final verdict, so any reviewer
can re-derive the outcome from chain state alone.
"""

import json
from dataclasses import dataclass
from genlayer import *


ALLOWED_VERDICTS = ("YES", "NO", "UNKNOWN")


@allow_storage
@dataclass
class FactRequest:
    id: str
    claim: str
    sources_json: str
    threshold: str
    resolved: bool
    verdict: str
    votes_json: str
    evidence_json: str
    requester: str


class CorroboratedFactOracle(gl.Contract):
    requests: TreeMap[str, FactRequest]
    next_id: u256
    resolved_total: u256
    unresolved_total: u256

    def __init__(self):
        self.requests = TreeMap()
        self.next_id = u256(0)
        self.resolved_total = u256(0)
        self.unresolved_total = u256(0)

    def _ask_source(self, source_url: str, claim: str) -> dict:
        """Ask a single source for a single verdict, under its own consensus."""

        def read_and_extract() -> str:
            page_text = gl.nondet.web.render(source_url, mode="text")

            task = f"""
You are a strict fact-checking extractor.
CLAIM: {claim}
SOURCE CONTENT:
{page_text}

Decide whether the source content supports the claim.
Rules:
- "YES" only if the source explicitly supports the claim.
- "NO" only if the source explicitly contradicts the claim.
- "UNKNOWN" if the source is silent, ambiguous, or does not resolve the claim.

Respond with JSON only, no prose and no markdown:
{{"verdict": "YES" | "NO" | "UNKNOWN", "quote": "supporting excerpt, max 200 chars"}}
"""
            extracted = gl.nondet.exec_prompt(task, response_format="json")

            verdict = str(extracted.get("verdict", "UNKNOWN")).strip().upper()
            if verdict not in ALLOWED_VERDICTS:
                verdict = "UNKNOWN"

            canonical = {
                "verdict": verdict,
                "quote": str(extracted.get("quote", ""))[:200],
            }
            return json.dumps(canonical, sort_keys=True)

        return json.loads(gl.eq_principle.strict_eq(read_and_extract))

    @gl.public.write
    def create_request(self, claim: str, sources_json: str, threshold: int) -> str:
        sources = json.loads(sources_json)
        if not isinstance(sources, list) or len(sources) == 0:
            raise Exception("sources_json must be a non-empty JSON array of URLs")
        if threshold < 1:
            raise Exception("threshold must be at least 1")
        if threshold > len(sources):
            raise Exception("threshold cannot exceed the number of sources")
        if not claim.strip():
            raise Exception("claim must not be empty")

        request_id = "req-" + str(int(self.next_id))
        self.next_id = u256(int(self.next_id) + 1)

        self.requests[request_id] = FactRequest(
            id=request_id,
            claim=claim,
            sources_json=json.dumps(sources),
            threshold=str(threshold),
            resolved=False,
            verdict="",
            votes_json="{}",
            evidence_json="[]",
            requester=gl.message.sender_address.as_hex,
        )
        return request_id

    @gl.public.write
    def resolve_request(self, request_id: str) -> str:
        request = self.requests[request_id]
        if request.resolved:
            raise Exception("Request already resolved")

        sources = json.loads(request.sources_json)
        evidence = []
        yes_votes = 0
        no_votes = 0
        unknown_votes = 0

        for source_url in sources:
            try:
                outcome = self._ask_source(str(source_url), request.claim)
                verdict = outcome["verdict"]
                quote = outcome["quote"]
            except Exception as error:
                verdict = "UNKNOWN"
                quote = ("source unusable: " + str(error))[:200]

            evidence.append({"url": str(source_url), "verdict": verdict, "quote": quote})

            if verdict == "YES":
                yes_votes = yes_votes + 1
            elif verdict == "NO":
                no_votes = no_votes + 1
            else:
                unknown_votes = unknown_votes + 1

        request.votes_json = json.dumps(
            {"YES": yes_votes, "NO": no_votes, "UNKNOWN": unknown_votes}, sort_keys=True
        )
        request.evidence_json = json.dumps(evidence, sort_keys=True)

        quorum = int(request.threshold)
        decided = (yes_votes >= quorum and yes_votes > no_votes) or (
            no_votes >= quorum and no_votes > yes_votes
        )

        if decided:
            request.verdict = "YES" if yes_votes > no_votes else "NO"
            request.resolved = True
            self.resolved_total = u256(int(self.resolved_total) + 1)
        else:
            request.verdict = "UNRESOLVED"
            request.resolved = False
            self.unresolved_total = u256(int(self.unresolved_total) + 1)

        self.requests[request_id] = request
        return request.verdict

    @gl.public.view
    def get_request(self, request_id: str) -> dict:
        request = self.requests[request_id]
        return {
            "id": request.id,
            "claim": request.claim,
            "sources": json.loads(request.sources_json),
            "threshold": int(request.threshold),
            "resolved": request.resolved,
            "verdict": request.verdict,
            "votes": json.loads(request.votes_json),
            "evidence": json.loads(request.evidence_json),
            "requester": request.requester,
        }

    @gl.public.view
    def claim_holds(self, request_id: str) -> bool:
        request = self.requests[request_id]
        return request.resolved and request.verdict == "YES"

    @gl.public.view
    def stats(self) -> dict:
        return {
            "requests_created": int(self.next_id),
            "resolved": int(self.resolved_total),
            "unresolved_attempts": int(self.unresolved_total),
        }
