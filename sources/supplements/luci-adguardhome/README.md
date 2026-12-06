# Maintained AdGuard Home LuCI settings

The optional LuCI app uses the immutable upstream LuCI commit
`8d1aecd0216a02ad52c830e9a03c21da734bf630` and a small local patch. It is
separate from firmware feed overlays and does not require a firmware rebuild.
Use with the maintained AdGuard Home package; the stock daemon may have a
different configuration contract. The version is `26.329.37301~8d1aecd-r1`.

Materialize from a checkout containing the exact pinned commit:

```sh
python3 -B scripts/materialize-luci-adguardhome.py /path/to/luci /private/new-luci-recipe
make package PACKAGE=luci-app-adguardhome CHANNEL=development \
  RECIPE=/private/new-luci-recipe SIGNING_KEY=/private/firmware.pem \
  OUTPUT=/private/new-luci-feed
```

Use the selected managed firmware channel and matching SDK/key; first qualify
with a separate test key as described in [the package guide](../../../docs/supplements.md).
The settings page validates the dedicated config and RAM work paths and canonical
MiB memory limit, exposes the UCI enable flag, and displays the service identity
and persistent cache without offering unsafe in-place migrations. Enable the
init service separately in System → Startup when automatic boot is desired.
Filesystem ownership, mounts and service readiness are validated on the router.
