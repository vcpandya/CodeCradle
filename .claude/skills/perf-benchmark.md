---
name: perf-benchmark
description: Run performance benchmarks on hot paths
---

When invoked:
1. Identify performance-critical code paths in changed files
2. Create benchmark scripts if they don't exist
3. Run before/after comparisons
4. Report latency, throughput, and memory metrics
5. Flag regressions above 10% threshold
