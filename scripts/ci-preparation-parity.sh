#!/usr/bin/env bash
# One-off hosted benchmark, after candidate make feeds/configure, before native imports.
# Usage: bash compare-preparation.sh BASE_SHA
set -euo pipefail
base=${1:?Pass exact verified baseline commit}
project=$(git rev-parse --show-toplevel)
cd "$project"
git cat-file -e "$base^{commit}"
git diff --exit-code "$base" HEAD -- sources config
[[ -d openwrt/.git && -f openwrt/.config ]]
work=$(mktemp -d "${RUNNER_TEMP:?Hosted runner only}/jidu-preparation-parity.XXXXXXXX")
trap 'rm -rf -- "$work"' EXIT
old="$work/baseline"
mkdir "$old"
git archive "$base" | tar -xf - -C "$old"
# Only reuse immutable source objects; do not reuse feeds or indexes.
(cd "$old"; JIDU6111_OPENWRT_REFERENCE="$project/openwrt" make source COMMIT="$base")
(cd "$old"; env -u JIDU6111_OPENWRT_REFERENCE -u JIDU6111_OPENWRT_BUNDLE /usr/bin/time -v make feeds COMMIT="$base")
# Exact pin and effective patched source content, ignoring generated state.
for side in baseline candidate; do
  tree="$project/openwrt"; [[ $side != baseline ]] || tree="$old/openwrt"
  {
    git -C "$tree" rev-parse HEAD 'HEAD^{tree}'
    bash "$project/scripts/bootstrap-source.sh" --seal "$tree"
    for feed in packages luci routing; do
      git -C "$tree/feeds/$feed" rev-parse HEAD
      git -C "$tree/feeds/$feed" diff --binary HEAD | sha256sum
      (cd "$tree/feeds/$feed"; git ls-files -z --others --exclude-standard | tar --null --no-recursion --mtime=@0 --owner=0 --group=0 -cf - -T -) | sha256sum
    done
  } > "$work/$side.identities"
  (cd "$tree"; find package/feeds -type l -printf '%P %l\n' | LC_ALL=C sort) > "$work/$side.links"
done
cmp "$work/baseline.identities" "$work/candidate.identities"
cat "$work/candidate.identities"
echo 'Exact pinned source and effective overlay parity OK' 
for feed in packages luci routing; do
  for suffix in index targetindex; do
    python3 - "$old/openwrt" "$project/openwrt" "feeds/$feed.$suffix" <<'PY'
import pathlib, sys
left, right, rel = sys.argv[1:]
a = (pathlib.Path(left) / rel).read_bytes().replace(left.encode(), b'@OPENWRT_DIR@')
b = (pathlib.Path(right) / rel).read_bytes().replace(right.encode(), b'@OPENWRT_DIR@')
if a != b:
    raise SystemExit(f'Index parity failed: {rel}')
print(f'Index parity OK: {rel}')
PY
  done
done
cmp "$work/baseline.links" "$work/candidate.links"
echo 'Installed recipe link parity OK'
# Resolve all variants from the exact same seed, without changing the active candidate.
sha256sum "$project/openwrt/.config" > "$work/active.sha256"
for radio in both dual-band wcss-off; do
  for cc in 0 1; do
    for side in baseline candidate; do
      root=$project; [[ $side != baseline ]] || root=$old
      JIDU6111_RADIO="$radio" JIDU6111_CCACHE="$cc" JIDU6111_CCACHE_DIR="$work/ccache" \
        /usr/bin/time -v bash "$root/scripts/configure.sh" --resolve "$root/config/jidu6111.diffconfig" "$work/$side-$radio-$cc.config"
    done
    python3 - "$old/openwrt" "$project/openwrt" "$work/baseline-$radio-$cc.config" "$work/candidate-$radio-$cc.config" <<'PY'
import pathlib, sys
left, right, a, b = sys.argv[1:]
a = pathlib.Path(a).read_bytes().replace(left.encode(), b'@OPENWRT_DIR@')
b = pathlib.Path(b).read_bytes().replace(right.encode(), b'@OPENWRT_DIR@')
if a != b:
    raise SystemExit('Resolved configuration parity failed')
print('Resolved configuration parity OK')
PY
  done
done
sha256sum -c "$work/active.sha256"
echo 'EXACT_PREPARATION_PARITY_OK'
