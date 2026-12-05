# Vantage optional packages

## Source and versions

The pinned commit `b166c48591ca333d488d36a906d79ef69959ca8f` corresponds
to upstream `v1.3.0`. The materializer verifies the commit, tree and exported
recipe archive without resolving a live tag. It retains the GPL-3.0-or-later source license, theme NOTICE and
OFL-1.1 font attribution. It does not run the upstream installer or import
its repository key.

All five generated recipes use version `1.3.0-r2`: the materializer changes
only `PKG_RELEASE:=1` to `PKG_RELEASE:=2` in each Makefile. Upstream defaults,
including `/etc/config/vantage` and `/etc/config/vantage_theme`, remain intact.

## Prepare recipes

From the firmware repository, use Git and Python with
`tarfile.data_filter` support (3.10.12+, 3.11.4+ or 3.12+):

```sh
python3 sources/supplements/vantage/materialize.py /path/to/new-vantage-recipes
```

The output must be a new directory under an existing parent. Without
`--source`, the materializer fetches the exact pinned commit from GitHub.
Use `--source /path/to/local-repository` to reuse a Git repository containing
that commit.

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

Preserve existing r1 artifacts and settings for authorized migration or
recovery. Do not reuse r1 for a new build or infer exact installed bytes from
a matching version. Recipe preparation does not prove APK reproducibility or
runtime acceptance.
