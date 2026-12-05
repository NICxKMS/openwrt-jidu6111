# Vantage optional packages

The five Vantage recipes are materialized from upstream tag `v1.3.0`, exact commit
`b166c48591ca333d488d36a906d79ef69959ca8f`, with commit tree and exported recipe
archive checks enforced by `materialize.py`. The GPL-3.0-or-later source license,
theme NOTICE, and OFL-1.1 font attribution are retained. No upstream installation
script or repository key is imported. Upstream recipe defaults (including
`/etc/config/vantage` and `/etc/config/vantage_theme`) are retained in the
recipes; materialization does not apply any router configuration.

Run from the firmware repository using Python with `tarfile.data_filter`
support (3.10.12+, 3.11.4+, or 3.12+):

```sh
python3 sources/supplements/vantage/materialize.py /path/to/new-vantage-recipes
```

An existing local Git repository containing the pin may be supplied with
`--source`. The generated directories are ordinary native OpenWrt recipes for
`RECIPE`; the only planned recipe change is `PKG_RELEASE:=2` for all five.
A new build must not reuse the previous r1 identity. Build each against the exact
managed release SDK, and explicitly pass the core dashboard recipe as a
dependency when building traffic, APS or Tailscale. Theme and dashboard are
separately selectable. Explicit theme installation selects the Vantage theme
through upstream defaults; materialization and compilation do not. APS and Tailscale are optional and not installed by
default. Do not add Vantage to the firmware root filesystem or install an upstream
feed. Preserve existing r1 artifacts and configurations for separate authorized
migration/recovery. The exact installed r1 byte identity is not inferred from a
matching version. No claim of bit-for-bit rebuild or runtime acceptance is made.
