.DEFAULT_GOAL := help
.NOTPARALLEL:

JOBS ?= 8
CCACHE ?= 1
CCACHE_MAXSIZE ?= 4Gi
export CCACHE_MAXSIZE
OPTIONAL_PACKAGES ?= 1
# Native release caching qualified against independent uncached and warm builds.
RELEASE_CCACHE ?= 1
# Normal releases compile maintained optional modules with experimental AdGuard.
NATIVE_FEED ?= auto
NATIVE_ADGUARD_PROFILE ?= experimental
# Show native warnings without retaining verbose per-package logs.
V ?= w
# Prefer native incremental compilation; avoid duplicating both root filesystems by default.
ROOTFS_CACHE ?= 0
STATE_DIR := $(or $(XDG_STATE_HOME),$(HOME)/.local/state)
JIDU6111_CCACHE_DIR ?= $(STATE_DIR)/jidu6111/ccache
export JIDU6111_CCACHE_DIR
JIDU6111_BUILD_ROOT ?= $(STATE_DIR)/jidu6111/builds
JIDU6111_DOWNLOAD_CACHE ?= $(STATE_DIR)/jidu6111/builds/downloads
override JIDU6111_DOWNLOAD_CACHE := $(shell realpath -m -- '$(subst ','"'"',$(or $(JIDU6111_DOWNLOAD_CACHE),$(STATE_DIR)/jidu6111/builds/downloads))')
ifneq ($(.SHELLSTATUS),0)
$(error Cannot resolve the download cache path)
endif
export JIDU6111_BUILD_ROOT JIDU6111_DOWNLOAD_CACHE
# Mutating operations on the local checkout serialize on its directory inode.
LOCAL_LOCK := flock -n .
DOWNLOAD_LOCK := flock -n "$(JIDU6111_DOWNLOAD_CACHE)"
# Refuse an existing permissive cache instead of silently changing its mode.
PREPARE_DOWNLOAD_CACHE = python3 -B scripts/release_storage.py prepare-download-cache >/dev/null
SPACE_GUARD := python3 -B scripts/build-space.py --path openwrt --path "$(JIDU6111_DOWNLOAD_CACHE)" --openwrt-ccache openwrt --

BOARD_CONFIG := CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111
COMMIT ?= $(shell git rev-parse HEAD)
export JIDU6111_RADIO := $(BUILD_RADIO)
configure local-configure: export JIDU6111_CCACHE := $(CCACHE)
configure local-configure: export JIDU6111_OPTIONAL_PACKAGES := $(OPTIONAL_PACKAGES)

.PHONY: help host-deps source feeds configure menuconfig check download build package package-index

source local-source feeds configure menuconfig download build package package-index build-firmware update-package local-check local-menuconfig local-download local-build local-package local-package-index local-feeds local-configure local-clean: export PATH := $(shell printf '%s' "$$PATH" | awk -v RS=: '/^\// && !/[[:space:]]/ { printf "%s%s", separator, $$0; separator = ":" }')

help:
	@printf '%s\n' \
	  'make host-deps       Install Ubuntu/Debian build dependencies' \
	  'make source feeds    Prepare pinned OpenWrt and package sources' \
	  'make configure       Configure both radio variants. BUILD_RADIO=dual-band or wcss-off selects one.' \
	  '                     OPTIONAL_PACKAGES=0 skips explicit feed-only selections for local firmware checks.' \
	  '                     Local ccache is enabled by default; use CCACHE=0 to disable it.' \
	  '                     CCACHE_MAXSIZE=4Gi is the default trial compiler-cache limit.' \
	  '                     Builds show warnings by default; add V=s only for verbose diagnostics.' \
	  'make menuconfig      Customize this local build' \
	  'make download        Prefetch source archives' \
	  'make build           Build the configured images and packages (JOBS=8 by default)' \
	  'make package PACKAGE=<name> CHANNEL=stable|development SIGNING_KEY=<file> OUTPUT=<new-dir>' \
	  '                     Without CHANNEL, compile a selected package in the local checkout.' \
	  'make update-package PACKAGE=<name> RECIPE=<updated-recipe> SIGNING_KEY=<file> OUTPUT=<new-dir>' \
	  '                     Update against the verified local firmware SDK (PACKAGE_BASE overrides default).' \
	  'make package-index   Rebuild the signed APK index' \
	  'make build-firmware SIGNING_KEY=<file> OUTPUT=<new-dir>  Build both variants and optional APKs (default experimental AdGuard; NATIVE_FEED=0 legacy)' \
	  'make release-dev     Stage a Development candidate and request publication' \
	  'make promote         Stage the tested candidate and request Stable approval' \
	  'make verify-router   Read the installed firmware identity over SSH' \
	  'make install-packages ROUTER=<root@address>  Open package manager (ADGUARD_PROFILE=auto|optimized|experimental|none)' \
	  'make test-release    Run firmware and release tests' \
	  'make patch-report    Verify pins and report downstream patches' \
	  'make clean-local     Explicitly clean local target outputs; FULL=1 also removes tools/toolchain.' \
	  'make prune-package-cache  Preview generated SDK caches; CACHE_GROUP=<id> APPLY=1 removes just that group.' \
	  'make prune-sdk      Preview removal of retired Development SDKs; APPLY=1 confirms.' \
	  'make storage-report  Report build storage. REMOTE=1 includes GitHub.' \
	  'make cleanup         Preview cleanup. PRIMARY=1 includes the sealed release workspace. APPLY=1 removes listed workspaces.'

host-deps:
	sudo apt-get update
	sudo apt-get install build-essential flex bison bc bzip2 cpio curl device-tree-compiler file \
	  gawk gettext git libelf-dev libncurses-dev libssl-dev patch pkg-config python3-libfdt \
	  python3-dev python3-pyelftools python3-setuptools rsync swig time unzip \
	  wget xz-utils zlib1g-dev zstd openssl squashfs-tools u-boot-tools

source:
	$(LOCAL_LOCK) env -u JIDU6111_OPENWRT_PROJECT bash scripts/bootstrap-source.sh

feeds:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-feeds

configure:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-configure

.PHONY: local-source local-feeds local-configure
local-source:
	@env -u JIDU6111_OPENWRT_PROJECT bash scripts/bootstrap-source.sh

local-feeds: local-source
	@bash scripts/prepare-feeds.sh

local-configure: local-source
	@bash scripts/configure.sh

menuconfig:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-menuconfig

check:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-check

.PHONY: local-check local-menuconfig local-download local-build local-package local-package-index
local-check: local-source
	@test ! -e openwrt/.git/jidu6111-config-required || { echo 'Sources changed; run make configure before compiling.' >&2; exit 1; }
	@bash scripts/prepare-feeds.sh --check
	@grep -Fqx -e '$(BOARD_CONFIG)=y' -e '$(BOARD_CONFIG)-wcss-off=y' openwrt/.config || { echo 'Run make configure to select JIDU6111.' >&2; exit 1; }

local-menuconfig: local-check
	+$(MAKE) -C openwrt menuconfig

download:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-download

local-download: local-check
	@$(PREPARE_DOWNLOAD_CACHE)
	+$(DOWNLOAD_LOCK) $(SPACE_GUARD) $(MAKE) -C openwrt -j$(JOBS) DL_DIR="$(JIDU6111_DOWNLOAD_CACHE)" download

build:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-build

local-build: local-check
	@bash scripts/local-space.sh openwrt
	@$(PREPARE_DOWNLOAD_CACHE)
	+$(DOWNLOAD_LOCK) $(SPACE_GUARD) python3 -B scripts/prebuilt.py openwrt "$(JIDU6111_DOWNLOAD_CACHE)" sources/prebuilt.json
	+go_cache=$$(bash scripts/go-cache.sh openwrt "$(JIDU6111_DOWNLOAD_CACHE)"); test -n "$$go_cache" && $(DOWNLOAD_LOCK) $(SPACE_GUARD) $(MAKE) -C openwrt -j$(JOBS) V="$(V)" DL_DIR="$(JIDU6111_DOWNLOAD_CACHE)" GO_BUILD_CACHE_DIR="$$go_cache" JIDU6111_NO_ROOTFS_CACHE=$(if $(filter 1,$(ROOTFS_CACHE)),,1)

package: export OPENWRT_PACKAGE_NAME = $(PACKAGE)
ifdef CHANNEL
package: export OPENWRT_PACKAGE_CHANNEL = $(CHANNEL)
package: export OPENWRT_PACKAGE_RECIPE = $(RECIPE)
package:
	@python3 -B scripts/package_build.py build --channel "$$OPENWRT_PACKAGE_CHANNEL" \
	  --tag "$$JIDU_OP_TAG" --jobs "$(JOBS)" --verbosity "$(V)" --key "$${JIDU_OP_SIGNING_KEY:?Set SIGNING_KEY}" \
	  --output "$${JIDU_OP_OUTPUT:?Set OUTPUT to a new directory}" \
	  --recipe "$$OPENWRT_PACKAGE_RECIPE" "$$OPENWRT_PACKAGE_NAME"
else
package:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-package

local-package: export OPENWRT_PACKAGE_NAME = $(PACKAGE)
local-package: local-check
	@set -eu; \
	  name=$${OPENWRT_PACKAGE_NAME}; \
	  if ! printf '%s\n' "$$name" | grep -Eq '^[A-Za-z0-9][A-Za-z0-9_.+-]*$$'; then printf '%s\n' 'Usage: make package PACKAGE=<name>' >&2; exit 2; fi; \
	  if ! grep -Fqx -e "CONFIG_PACKAGE_$$name=m" -e "CONFIG_PACKAGE_$$name=y" openwrt/.config; then \
	    printf 'Select %s in make menuconfig before building it.\n' "$$name" >&2; exit 2; \
	  fi; \
	  recipe=$$(awk -v name="$$name" '$$1 == "Source-Makefile:" { recipe = $$2 } $$1 == "Package:" && $$2 == name { print recipe }' openwrt/tmp/.packageinfo | sort -u); \
	  if ! printf '%s\n' "$$recipe" | grep -Eq '^package/([A-Za-z0-9_.+-]+/)+Makefile$$' || [ ! -f "openwrt/$$recipe" ]; then \
	    printf 'No unique recipe for %s. Refresh the package metadata with make menuconfig.\n' "$$name" >&2; exit 2; \
	  fi; \
	  $(PREPARE_DOWNLOAD_CACHE); \
	  $(DOWNLOAD_LOCK) $(SPACE_GUARD) python3 -B scripts/prebuilt.py openwrt "$(JIDU6111_DOWNLOAD_CACHE)" sources/prebuilt.json; \
	  go_cache=$$(bash scripts/go-cache.sh openwrt "$(JIDU6111_DOWNLOAD_CACHE)") || exit 1; \
	  test -n "$$go_cache" || exit 1; \
	  $(DOWNLOAD_LOCK) $(SPACE_GUARD) $(MAKE) -C openwrt -j$(JOBS) V="$(V)" DL_DIR="$(JIDU6111_DOWNLOAD_CACHE)" GO_BUILD_CACHE_DIR="$$go_cache" "$${recipe%/Makefile}/compile"
endif

package-index:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-package-index

local-package-index: local-check
	+$(MAKE) -C openwrt package/index package/merge-index

.PHONY: clean-local local-clean
clean-local:
	+$(LOCAL_LOCK) $(MAKE) --no-print-directory local-clean

# Native cleanup preserves sources, feeds, downloads, host tools and cross-toolchain.
# Export recovery images before explicitly requesting this target.
local-clean:
	@test -f openwrt/.config || { echo "No configured local tree to clean." >&2; exit 1; }
	+$(MAKE) -C openwrt $(if $(filter 1,$(FULL)),dirclean,clean)

.PHONY: build-firmware verify-router release-dev promote cleanup prune-sdk storage-report test-release patch-report

export JIDU_OP_COMMIT := $(COMMIT)
export JIDU_OP_TAG := $(TAG)
export JIDU_OP_OUTPUT := $(OUTPUT)
export JIDU_OP_SIGNING_KEY := $(SIGNING_KEY)
export JIDU_OP_NATIVE_FEED := $(NATIVE_FEED)
export JIDU_OP_NATIVE_ADGUARD_PROFILE := $(NATIVE_ADGUARD_PROFILE)
PACKAGE_BASE ?= $(STATE_DIR)/jidu6111/outputs/firmware
export JIDU_OP_PACKAGE_BASE := $(PACKAGE_BASE)
export JIDU_OP_PACKAGE := $(PACKAGE)
export JIDU_OP_RECIPE := $(RECIPE)
export JIDU_OP_ROUTER := $(ROUTER)
export JIDU_OP_DEV := $(DEV)
export JIDU_OP_EVIDENCE := $(EVIDENCE)
export JIDU_OP_NOTES := $(NOTES)

build-firmware:
	@set -eu; set --; \
	  if [ "$$JIDU_OP_NATIVE_FEED" = auto ]; then \
	    test "$$JIDU_OP_COMMIT" = "$$(git rev-parse HEAD)"; \
	    test -z "$$(git status --porcelain --untracked-files=all)"; \
	    feed=$$(python3 -B scripts/resolve-native-feed.py --adguard-profile "$$JIDU_OP_NATIVE_ADGUARD_PROFILE"); \
	    set -- --native-feed "$$feed"; \
	  elif [ -n "$$JIDU_OP_NATIVE_FEED" ] && [ "$$JIDU_OP_NATIVE_FEED" != 0 ]; then \
	    set -- --native-feed "$$JIDU_OP_NATIVE_FEED"; \
	  fi; \
	  bash scripts/build-firmware.sh --commit "$$JIDU_OP_COMMIT" --output "$$JIDU_OP_OUTPUT" \
	    --signing-key "$$JIDU_OP_SIGNING_KEY" --jobs "$(JOBS)" --verbosity "$(V)" --ccache "$(RELEASE_CCACHE)" "$$@"

# Exact local-base updates do not rebuild firmware. The retained SDK remains
# the safe fallback until in-place recipe transitions are qualified.
.PHONY: update-package
update-package:
	@set -eu; set -- --ccache; \
	  case "$$JIDU_OP_PACKAGE" in adguardhome|tailscale) set -- "$$@" --prebuilt-go ;; esac; \
	  if [ -n "$$JIDU_OP_RECIPE" ]; then set -- "$$@" --recipe "$$JIDU_OP_RECIPE"; fi; \
	  python3 -B scripts/package_build.py build --local-base "$$JIDU_OP_PACKAGE_BASE" \
	    --exact-base --jobs "$(JOBS)" --retry-jobs 4 --verbosity "$(V)" \
	    --key "$$JIDU_OP_SIGNING_KEY" --output "$$JIDU_OP_OUTPUT" "$$@" "$$JIDU_OP_PACKAGE"

.PHONY: install-packages
ADGUARD_PROFILE ?= auto
install-packages: export JIDU_ADGUARD_PROFILE := $(ADGUARD_PROFILE)
install-packages: export JIDU_ADGUARD_FEED := $(ADGUARD_FEED)
install-packages:
	@set -- --router "$${JIDU_OP_ROUTER:-192.168.50.1}" --adguard-profile "$$JIDU_ADGUARD_PROFILE"; \
	  if [ -n "$$JIDU_ADGUARD_FEED" ]; then set -- "$$@" --adguard-feed "$$JIDU_ADGUARD_FEED"; fi; \
	  python3 -B scripts/install-packages.py "$$@"

verify-router:
	@python3 -B scripts/release_feed.py identify --router "$${JIDU_OP_ROUTER:-192.168.50.1}"

release-dev:
	@bash scripts/release-operator.sh development

promote:
	@bash scripts/release-operator.sh stable

cleanup:
	@python3 -B scripts/release_storage.py cleanup $(if $(filter 1,$(APPLY)),--apply) $(if $(filter 1,$(PRIMARY)),--primary)

.PHONY: prune-package-cache
prune-package-cache: export JIDU_CACHE_GROUP = $(CACHE_GROUP)
prune-package-cache:
	@python3 -B scripts/release_storage.py prune-package-cache --cache-group "$$JIDU_CACHE_GROUP" $(if $(filter 1,$(APPLY)),--apply)

prune-sdk:
	@python3 -B scripts/package_build.py prune-retired $(if $(filter 1,$(APPLY)),--apply)

storage-report:
	@python3 -B scripts/release_storage.py report $(if $(filter 1,$(REMOTE)),--remote)

patch-report:
	@python3 -B scripts/check_sources.py --report

test-release:
	@python3 -B -m unittest discover -s scripts/tests -v
