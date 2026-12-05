# urlfilter embedded screening benchmark

Use Go 1.27.4, Git, Python 3 and GNU time on WSL/Linux. Start in the
firmware checkout with its checksum-pinned recipe. Use a fresh private
directory, the same synthetic corpus and CPU allocation for all variants.
Do not use private query logs.

```sh
set -euo pipefail
repo="$PWD"
bench="$repo/scripts/benchmarks/adguard-urlfilter"
work=$(mktemp -d)
chmod 700 "$work"
python3 "$bench/generate.py" "$work/corpus"
git clone --no-checkout https://github.com/AdguardTeam/AdGuardHome.git "$work/agh"
git -C "$work/agh" checkout --detach 7a5e3850720d4479be09824b5663c08bcb0e897d
git clone --no-checkout https://github.com/AdguardTeam/urlfilter.git "$work/upstream"
git -C "$work/upstream" checkout --detach dba702354cd6a5a0eed03b41da0b22dd46a42af0
for variant in optimized experimental; do
    python3 "$repo/scripts/materialize-adguardhome.py" "$variant" "$work/recipe-$variant"
    mkdir "$work/app-$variant"
    cp "$work/agh/go.mod" "$work/agh/go.sum" "$work/app-$variant/"
    python3 "$work/recipe-$variant/prepare-dependencies.py" "$work/app-$variant"
    mv "$work/app-$variant/.downstream-modules/urlfilter" "$work/$variant"
done
for variant in upstream optimized experimental; do
    cp "$bench/"*test.go "$work/$variant/"
    (cd "$work/$variant" && GOMAXPROCS=4 go test -p 4 -c -o "$work/$variant.test" .) || exit 1
    (cd "$work/$variant" && go test -run '^TestEmbeddedDifferential$' -v .) > "$work/$variant-decisions.log" || exit 1
    for run in 1 2 3; do
        EMBEDDED_CORPUS="$work/corpus" GOMAXPROCS=4 /usr/bin/time -f 'MAXRSS_KIB=%M wall=%e' \
            "$work/$variant.test" -test.run '^TestEmbeddedBenchmark$' -test.v \
            > "$work/$variant-$run.log" 2>&1 || exit 1
    done
done
```

Stop if any command or test fails. Record medians and maximum RSS.
Compare `decision_digest` (match status, selected rule text and sorted unique
matched-rule sets) across all three variants. The separate
`attribution_digest` includes the selected list ID: optimized must match
upstream, but experimental may differ for equal-priority copies of the
same rule. The benchmark explicitly checks that the selected list ID
belongs to the matching synthetic rule. A decision digest difference is
not acceptable.

Compare the differential fixture's DECISION lines as well. Optimized
differs from upstream only in the documented mixed-case hostname
normalization. Experimental retains the split index: six of 116 cases
differ from optimized only in selected rule attribution (wild123.example
in the overlap case and tie-one.test in both modes, for A and AAAA).
Match status and sorted unique matched-rule sets must agree in those
cases. Investigate all other differences.

The corpus contains 436,765 entries and 356,373 distinct domains.
This is a focused filtering-engine screen, not a full daemon, network
latency or hardware acceptance test. Also test real public filter
snapshots, complex modifiers, sustained traffic and failed refreshes
before production qualification. Keep the generated corpora, binaries
and evidence out of the firmware repository.
