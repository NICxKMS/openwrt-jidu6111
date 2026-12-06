# Maintained AdGuard Home LuCI settings

The optional LuCI app uses the immutable upstream LuCI commit
`8d1aecd0216a02ad52c830e9a03c21da734bf630` and a small local patch. It is
separate from firmware feed overlays and does not require a firmware rebuild.
Use with the maintained AdGuard Home package; the stock daemon may have a
different configuration contract. The version is `26.329.37301~8d1aecd-r1`.

Materialize from a checkout containing the exact pinned commit:

```sh
python3 -B scripts/materialize-luci-adguardhome.py /path/to/luci /private/new-luci-recipe
python3 -B scripts/package_build.py build --channel development --tag v1.1.0-dev.2 \
  --exact-base --qualification-public-key /private/release-public.pem \
  --key /private/test-key.pem --recipe /private/new-luci-recipe \
  --output /private/luci-qualification luci-app-adguardhome
```

Use an isolated test key for qualification. After the owner authorizes
production signing, build the installable feed separately with the matching
firmware key and a fresh output directory:

```sh
python3 -B scripts/package_build.py build --channel development --tag v1.1.0-dev.2 \
  --exact-base --key /private/firmware.pem --recipe /private/new-luci-recipe \
  --output /private/new-luci-feed luci-app-adguardhome
```

Use the selected managed firmware channel and exact tag; see
[the package guide](../../../docs/supplements.md).
The settings page validates the dedicated config and RAM work paths and canonical
MiB memory limit, exposes the UCI enable flag, and displays the service identity
and persistent cache without offering unsafe in-place migrations. Enable the
init service separately in System → Startup when automatic boot is desired.
Filesystem ownership, mounts and service readiness are validated on the router.
