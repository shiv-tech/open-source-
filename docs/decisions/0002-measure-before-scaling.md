# ADR 2 · Measure before adding runtimes

**Status** Accepted.

Keep the default package usable without a compiler, scientific stack or broker. Use Python and standard library collections for small windows. Expose NumPy and SciPy routines as optional functions for array workloads. Profile the committed workload before proposing native code. Likewise, require a concrete latency or deployment need before introducing gRPC, a separate service or a deep learning runtime. Revisit this decision if representative measurements and operational costs justify doing so.
