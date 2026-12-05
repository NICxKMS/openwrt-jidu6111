# urlfilter embedded screening benchmark

Run outside the firmware tree in separate disposable source directories. Use
Go 1.27.4 and the same pinned module graph, filter corpus and CPU allocation
for all three variants: upstream baseline, optimized and experimental. Do not use private query logs.

1. Generate a fresh corpus with `python3 "/path/to/firmware/scripts/benchmarks/adguard-urlfilter/generate.py" "/private/corpus"`.
2. Prepare three disposable module roots, e.g. `/private/upstream`,
   `/private/optimized`, and `/private/experimental`. Materialize each patched
   profile from the same upstream pin; copy both Go test files into all three.
3. In each module root, run `GOMAXPROCS=4 go test -p 4 -c -o /private/variant.test .`,
   substituting the actual variant name for `variant`.
4. Run each of the three test executables three times with `EMBEDDED_CORPUS=/private/corpus
   GOMAXPROCS=4 /usr/bin/time -f 'MAXRSS_KIB=%M wall=%e'
   /private/variant.test -test.run '^TestEmbeddedBenchmark$' -test.v`.
5. Run `go test -run '^TestEmbeddedDifferential$' -v .` in all three module roots
   and compare the `DECISION` lines, including rule/list attribution.

Record medians and maximum RSS; the benchmark decision digests must match.
For the differential fixture, optimized differs from upstream only in the
documented mixed-case hostname normalization. Experimental intentionally
retains the split index: six of the 116 cases differ from optimized only in
selected rule attribution (wild123.example in the overlap case and
tie-one.test in both modes, each for A and AAAA). Match status and sorted
unique matched-rule sets must agree; investigate any additional difference.
The synthetic corpus contains 436,765 entries and 356,373 distinct domains.
This is a focused x86/ARM64 filtering-engine screen, not a full daemon,
network latency or hardware acceptance test. Also test real public filter
snapshots, complex modifiers, sustained traffic and failed refreshes before
production qualification. Do not commit generated corpora or binaries.
