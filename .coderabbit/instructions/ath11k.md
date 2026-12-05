---
id: repo-ath11k
name: Qualcomm wireless driver review
paths:
- sources/openwrt/package/kernel/mac80211/patches/ath11k/**
- sources/openwrt.patch
---

# ath11k review

- Inspect IRQ control idempotency, locking, interrupt context, DMA map/unmap, buffer ownership, RXDMA page-fragment caches, monitor ring sizes, descriptors and allocation failure unwinding.
- Check partial initialization, teardown, firmware recovery, interface restart and radio disable for lifetime errors, leaks and races. Verify backports against the pinned kernel and firmware interfaces.
- Account for both IPQ9574 and QCN9074 and the JIDU6111's 512 MB physical RAM. Distinguish firmware/WCSS reserved regions, DMA buffers, reclaimable and unreclaimable slab, page caches, tmpfs and userspace RSS.
- Distinguish radio disable from device-tree removal of reserved memory. Do not attribute all RAM differences to ath11k. Require comparable hardware measurements of memory, throughput, loss, monitor operation, stability and recovery.
