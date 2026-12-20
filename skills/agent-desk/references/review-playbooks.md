# Cross-Model Research, Critique, Hole-Hunt & Review Playbooks

Use these contract patterns to get fast, high-signal cross-model intelligence without wasting tokens on vague "what do you think?" chats.

## 1. Adversarial Hole-Hunt (`--kind hole_hunt`)
Best when Model A designed/implemented a module and you want Model B (different provider) to break it:
```bash
desk delegate --kind hole_hunt --to auto \
  --title "Break transaction retry & lock recovery under crash/timeout" \
  --ptr src/storage/tx.py#L40-190 \
  --notes "Focus on partial writes, PID reuse, and clock skew"
```

## 2. Research / Algorithm Critique (`--kind critique`)
Best before committing hours to implementing an algorithm or ML pipeline hypothesis:
```bash
desk delegate --kind critique --to auto \
  --title "Evaluate O(N log N) streaming quantile sketch vs DDSketch for skewed latencies" \
  --ptr docs/proposal.md#L1-95 \
  --contract docs/latency_slo.md
```

## 3. Multi-Model Creative Ideation (`--kind ideate`)
Best when stuck in a local optimum and seeking orthogonal designs:
```bash
desk delegate --kind ideate --to auto \
  --title "3 zero-copy batching designs keeping p99 < 8ms under 4GB RAM" \
  --ptr src/pipeline/batcher.py#L1-110
```

## 4. Contract-First Code Review (`--kind code_review`)
Pin the contract file first so the reviewer verifies code strictly against the spec and tests:
```bash
desk delegate --kind code_review --to auto \
  --title "Audit implementation against API contract and concurrency invariants" \
  --contract specs/contract.md \
  --ptr src/api/handler.py#L1-160
```
