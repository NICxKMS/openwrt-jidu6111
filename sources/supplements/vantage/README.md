# Vantage optional packages

## Source and versions

Each materialization resolves the latest stable GitHub release, rejects drafts
and prereleases, and verifies the fetched tag, commit and tree against the
resolved Git objects. The exact source identities and exported archive SHA-256
are recorded in `vantage-source.json`; retain this record with the build.
The materializer retains the GPL-3.0-or-later license, theme NOTICE and OFL-1.1
font attribution. It does not run upstream installers or import their keys.

All five recipes must match the resolved release version. The materializer
changes upstream `PKG_RELEASE:=1` to local `PKG_RELEASE:=4`; an unexpected recipe
layout or release number fails closed for review. Local r4 distinguishes the
corrected directory permissions from earlier r2 APKs and the local-only r3
cache qualification fixture. The upstream version still follows latest stable.
Latest-stable discovery is automatic, but the discovered tag, tag object,
commit, tree and exported archive SHA-256 must match the checked-in
APPROVED_RELEASE in materialize.py. The current record is the previously
build-qualified v1.3.2-r4 source. An unapproved newer release stops with a
review request rather than silently compiling it or falling back to an
older version. Review upstream source and payload changes, update the
approval record and any changed normalized build contracts in a reviewed
commit, then run the existing package and firmware verification gates.
This is a source approval gate, not a claim of an exhaustive security audit
or router runtime qualification. Explicitly supplied local recipes and
frozen snapshots remain trusted operator inputs.
Upstream defaults,
including `/etc/config/vantage` and `/etc/config/vantage_theme`, remain intact.

## Prepare recipes

From the firmware repository, use Git and Python with
`tarfile.data_filter` support (3.10.12+, 3.11.4+ or 3.12+):

```sh
python3 sources/supplements/vantage/materialize.py /path/to/new-vantage-recipes
```

The output must be a new directory under an existing parent. Without
`--source`, the materializer fetches the resolved stable tag from GitHub.
CI uses `--approved-only` to verify the checked-in release without API discovery.
For local latest-release discovery, an optional read-only token can be supplied
via `JIDU6111_VANTAGE_READ_TOKEN`. Use `--source /path/to/local-repository` to reuse a Git repository containing
the resolved commit.

## Build and install

Each generated package directory is a native OpenWrt recipe. Use the exact
managed release SDK and the [supplement build guide](../../../docs/supplements.md).
Pass the generated directory as `--recipe` (or `RECIPE` with Make).

| Recipe | Additional local recipe |
| --- | --- |
| `luci-app-vantage` | None |
| `luci-theme-vantage` | None |
| `luci-app-vantage-traffic` | Core dashboard |
| `luci-app-vantage-aps` | Core dashboard |
| `luci-app-vantage-tailscale` | Core dashboard |

For the last three, pass
`--dependency-recipe luci-app-vantage=/path/to/new-vantage-recipes/luci-app-vantage`.
The theme and dashboard are separately selectable. APS and Tailscale are
optional. Nothing is added to the firmware root filesystem or installed by
default; do not add an upstream feed.

A first install with new theme registration selects Vantage by upstream
default. Upgrades and reinstalls preserve the administrator's chosen theme.
Materialization and compilation do not change router configuration.

Preserve earlier artifacts and settings for authorized migration or
recovery. Do not reuse an earlier release for changed bytes or infer exact installed bytes from
a matching version. Recipe preparation does not prove APK reproducibility or
runtime acceptance.
