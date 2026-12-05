---
id: repo-release-integrity
name: Firmware release integrity
paths:
- sources/feeds.conf
- scripts/firmware_artifacts.py
- scripts/promotion.py
- scripts/release_*.py
- scripts/release-operator.sh
- '**/sha256sums'
- '**/*.manifest'
- '**/*.bin'
- '**/*.apk'
- '**/*.adb'
- '**/*.itb'
- README.md
---

# Release and artifact metadata

- Review inspectable package metadata, target architecture, versions, full kernel ABI, required dependencies, signed repository consistency and provenance. Verify manifest and checksum naming, completeness, duplicates and consistency with release documentation.
- Verify actual hashes/signatures only when artifact bytes, expected trusted hashes/keys and appropriate tools are available. Never claim binary integrity merely from filenames or checksum text. Global filters deliberately exclude opaque binary formats, so use independent release verification for those files.
- Verify one Stable and one active Development, allowing temporary overlap for recovery. Promotion preserves the exact Development firmware and feed bytes. Verify compatibility of the sysupgrade image and package repository. Check the boot-selected device tree, WCSS reservation, exact build identity, shared signed feed, upgrade prerequisites and recovery. Require published successor verification and an exact offline recovery copy before retiring any release. Distinguish source revisions from compiled and installed versions.
- Keep private signing keys out of Git and logs. Verify historical releases with their own source and metadata contracts; never bypass signatures or board validation.
