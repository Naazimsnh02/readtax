# Read Tax

A memory-sharing profiler for [virtax](https://virtax.dev).

Forks of a machine share its memory until they write to it. Some programs write while they
only read: Redis, for one, stamps an access time on every value it looks up. Read Tax aims to
predict which pages such reads will cost a fork, and check that against virtax's own records.

**Status: feasibility test.** `experiments/probe.py` asks whether the prediction can be made
at all. Nothing here is a result yet.
