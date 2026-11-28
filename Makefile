.DEFAULT_GOAL := help
.NOTPARALLEL:

JOBS ?= 4
BOARD_CONFIG := CONFIG_TARGET_DEVICE_qualcommbe_ipq95xx_DEVICE_jiorouter_ax6000-jidu6111
COMMIT ?= $(shell git rev-parse HEAD)
export JIDU6111_RADIO := $(BUILD_RADIO)
export JIDU6111_CCACHE := $(CCACHE)

.PHONY: help host-deps source feeds configure menuconfig check download build package package-index

feeds configure menuconfig download build package package-index build-firmware: export PATH := $(shell printf '%s' "$$PATH" | awk -v RS=: '/^\// && !/[[:space:]]/ { printf "%s%s", separator, $$0; separator = ":" }')

help:
	@printf '%s\n' \
	  'make host-deps       Install Ubuntu/Debian build dependencies' \
	  'make source feeds    Prepare pinned OpenWrt and package sources' \
	  'make configure       Configure both radio variants. BUILD_RADIO=dual-band or wcss-off selects one.' \
	  '                     Use CCACHE=1 for an incremental build with ccache installed.' \
	  'make menuconfig      Customize this local build' \
	  'make download        Prefetch source archives' \
	  'make build           Build the configured images and packages (JOBS=4 by default)' \
	  'make package PACKAGE=<name>  Compile a selected package' \
	  'make package-index   Rebuild the signed APK index' \
	  'make build-firmware SIGNING_KEY=<file> OUTPUT=<new-dir>  Build both release variants from COMMIT (default HEAD)' \
	  'make release-dev     Stage a Development candidate and request publication' \
	  'make promote         Stage the tested candidate and request Stable approval' \
	  'make verify-router   Read the installed firmware identity over SSH' \
	  'make test-release    Run firmware and release tests' \
	  'make patch-report    Verify pins and report downstream patches' \
	  'make storage-report  Report build storage. REMOTE=1 includes GitHub.' \
	  'make cleanup         Preview abandoned build cleanup. APPLY=1 deletes the listed workspaces.'

host-deps:
	sudo apt-get update
	sudo apt-get install build-essential flex bison bc bzip2 cpio curl device-tree-compiler file \
	  gawk gettext git libelf-dev libncurses-dev libssl-dev patch pkg-config python3-libfdt \
	  python3-dev python3-pyelftools python3-setuptools rsync swig time unzip \
	  wget xz-utils zlib1g-dev zstd openssl squashfs-tools u-boot-tools

source:
	bash scripts/bootstrap-source.sh

feeds: source
	bash scripts/prepare-feeds.sh

configure: source
	bash scripts/configure.sh

menuconfig: check
	$(MAKE) -C openwrt menuconfig

check: source
	@cmp -s sources/feeds.conf openwrt/feeds.conf || { echo 'Run make feeds to prepare pinned feeds.' >&2; exit 1; }
	@grep -Fqx -e '$(BOARD_CONFIG)=y' -e '$(BOARD_CONFIG)-wcss-off=y' openwrt/.config || { echo 'Run make configure to select JIDU6111.' >&2; exit 1; }

download: check
	$(MAKE) -C openwrt -j$(JOBS) download

build: check
	$(MAKE) -C openwrt -j$(JOBS)

package: export OPENWRT_PACKAGE_NAME = $(PACKAGE)
package: check
	@set -eu; \
	  name=$${OPENWRT_PACKAGE_NAME}; \
	  if [ -z "$$name" ]; then printf '%s\n' 'Usage: make package PACKAGE=<name>' >&2; exit 2; fi; \
	  if ! grep -Fqx -e "CONFIG_PACKAGE_$$name=m" -e "CONFIG_PACKAGE_$$name=y" openwrt/.config; then \
	    printf 'Select %s in make menuconfig before building it.\n' "$$name" >&2; exit 2; \
	  fi; \
	  recipe=$$(awk -v name="$$name" '$$1 == "Source-Makefile:" { recipe = $$2 } $$1 == "Package:" && $$2 == name { print recipe }' openwrt/tmp/.packageinfo | sort -u); \
	  if [ -z "$$recipe" ] || [ ! -f "openwrt/$$recipe" ]; then \
	    printf 'No unique recipe for %s. Refresh the package metadata with make menuconfig.\n' "$$name" >&2; exit 2; \
	  fi; \
	  $(MAKE) -C openwrt -j$(JOBS) "$${recipe%/Makefile}/compile"

package-index: check
	$(MAKE) -C openwrt package/index package/merge-index

.PHONY: build-firmware verify-router release-dev promote cleanup storage-report test-release patch-report

export JIDU_OP_COMMIT := $(COMMIT)
export JIDU_OP_TAG := $(TAG)
export JIDU_OP_OUTPUT := $(OUTPUT)
export JIDU_OP_SIGNING_KEY := $(SIGNING_KEY)
export JIDU_OP_ROUTER := $(ROUTER)
export JIDU_OP_DEV := $(DEV)
export JIDU_OP_EVIDENCE := $(EVIDENCE)
export JIDU_OP_NOTES := $(NOTES)

build-firmware:
	@bash scripts/build-firmware.sh --commit "$$JIDU_OP_COMMIT" --output "$$JIDU_OP_OUTPUT" \
	    --signing-key "$$JIDU_OP_SIGNING_KEY" --jobs "$(JOBS)"

verify-router:
	@python3 -B scripts/release_feed.py identify --router "$${JIDU_OP_ROUTER:-192.168.50.1}"

release-dev:
	@bash scripts/release-operator.sh development

promote:
	@bash scripts/release-operator.sh stable

cleanup:
	@python3 -B scripts/release_storage.py cleanup $(if $(filter 1,$(APPLY)),--apply)

storage-report:
	@python3 -B scripts/release_storage.py report $(if $(filter 1,$(REMOTE)),--remote)

patch-report:
	@python3 -B scripts/check_sources.py --report

test-release:
	@python3 -B -m unittest discover -s scripts/tests -v
