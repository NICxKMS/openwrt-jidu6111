# SPDX-License-Identifier: GPL-2.0-only

AGH_RECIPE_DIR:=$(abspath $(dir $(lastword $(MAKEFILE_LIST))))

include $(TOPDIR)/rules.mk

PKG_NAME:=adguardhome
PKG_VERSION:=1.0.1
AGH_ENGINE_PROFILE:=$(strip $(shell cat "$(AGH_RECIPE_DIR)/engine-profile"))
ifeq ($(AGH_ENGINE_PROFILE),optimized)
  AGH_VERSION_SUFFIX:=o
  PKG_RELEASE:=3
else ifeq ($(AGH_ENGINE_PROFILE),experimental)
  AGH_VERSION_SUFFIX:=x
  PKG_RELEASE:=3
else
  $(error Invalid AdGuard Home engine-profile)
endif

# Keep the upstream pin separate from the APK profile identity.
AGH_PACKAGE_VERSION:=$(PKG_VERSION)$(AGH_VERSION_SUFFIX)-r$(PKG_RELEASE)

PKG_SOURCE:=$(PKG_NAME)-$(PKG_VERSION).tar.gz
PKG_SOURCE_URL:=https://codeload.github.com/AdguardTeam/AdGuardHome/tar.gz/v$(PKG_VERSION)?
PKG_HASH:=4ebc7855bef72880b2aeb0fd0334dc9453160315e2703d218a2f9734986013aa
PKG_BUILD_DIR:=$(BUILD_DIR)/adguardhome-$(AGH_ENGINE_PROFILE)/AdGuardHome-$(PKG_VERSION)

FRONTEND_DEST:=$(PKG_NAME)-frontend-$(PKG_VERSION).tar.gz
FRONTEND_URL:=https://github.com/AdguardTeam/AdGuardHome/releases/download/v$(PKG_VERSION)/
FRONTEND_HASH:=b17b684eb57289455c620164f8734b06546e01f52424c3709ee6cf9656edddc9

PKG_LICENSE:=GPL-3.0-only
PKG_LICENSE_FILES:=LICENSE.txt
PKG_CPE_ID:=cpe:/a:adguard:adguardhome
PKG_MAINTAINER:=George Sapkin <george@sapk.in>

PKG_BUILD_DEPENDS:=golang/host
PKG_BUILD_PARALLEL:=1
PKG_BUILD_FLAGS:=no-mips16

GO_PKG:=github.com/AdguardTeam/AdGuardHome
GO_PKG_BUILD_PKG:=github.com/AdguardTeam/AdGuardHome
# Preserve the assets embedded by Go; the default helper copies code only.
GO_PKG_INSTALL_EXTRA:=^\./build/ ^\./internal/filtering/safesearch/rules/

AGH_VERSION_PKG:=github.com/AdguardTeam/AdGuardHome/internal/version
GO_PKG_LDFLAGS_X:=$(AGH_VERSION_PKG).channel=release \
  $(AGH_VERSION_PKG).committime=$(SOURCE_DATE_EPOCH) \
  $(AGH_VERSION_PKG).goarm=$(GO_ARM) \
  $(AGH_VERSION_PKG).gomips=$(GO_MIPS) \
  $(AGH_VERSION_PKG).version=$(PKG_VERSION)

include $(INCLUDE_DIR)/package.mk
include ../../lang/golang/golang-package.mk

# Sealed reusable SDKs validate recipe contents before each invocation.
# Use OpenWrt's own content hash there so switching the profile marker
# back to its previous value selects its existing prepared build tree.
# Editable local builds retain native timestamp-based autorebuild.
ifeq ($(CONFIG_AUTOREBUILD)$(CONFIG_AUTOREMOVE),)
  PKG_FILES_MD5 = $(eval PKG_FILES_MD5:=$(shell $(call find_md5_reproducible,${CURDIR} $(PKG_FILE_DEPENDS),)))$(PKG_FILES_MD5)
endif

define Package/adguardhome
  VERSION:=$(AGH_PACKAGE_VERSION)
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Network-wide ads and trackers blocking DNS server
  URL:=https://github.com/AdguardTeam/AdGuardHome
  DEPENDS:=$(GO_ARCH_DEPENDS) +ca-bundle +coreutils-stat
  USERID:=adguardhome=853:adguardhome=853
endef

define Package/adguardhome/conffiles
/etc/adguardhome/adguardhome.yaml
/etc/config/adguardhome
endef

define Package/adguardhome/description
  Free and open source, powerful network-wide ads and trackers blocking DNS
  server.
endef

define Download/adguardhome-frontend
  URL:=$(FRONTEND_URL)
  URL_FILE:=AdGuardHome_frontend.tar.gz
  FILE:=$(FRONTEND_DEST)
  HASH:=$(FRONTEND_HASH)
endef

define Build/Prepare
	$(call Build/Prepare/Default)

	gzip -dc $(DL_DIR)/$(FRONTEND_DEST) | $(HOST_TAR) -C $(PKG_BUILD_DIR)/ $(TAR_OPTIONS)
endef

# Prepare local module replacements after the pinned Go configure helper has
# copied the source.  Only the generated Go workspace is disposable.
define Build/Configure
	test -n "$(PKG_BUILD_DIR)" && test "$(GO_PKG_BUILD_DIR)" = "$(PKG_BUILD_DIR)/.go_work/build"
	rm -rf -- "$(GO_PKG_BUILD_DIR)"
	$(call GoPackage/Build/Configure)
	test -d "$(GO_PKG_BUILD_DIR)/src/$(GO_PKG)/build/static"
	test -f "$(GO_PKG_BUILD_DIR)/src/$(GO_PKG)/internal/filtering/safesearch/rules/google.txt"
	$(GO_BIN_PATH) python3 "$(AGH_RECIPE_DIR)/prepare-dependencies.py" \
		"$(GO_PKG_BUILD_DIR)/src/$(GO_PKG)" \
		--proxy "file://$(GO_MOD_CACHE_DIR)/cache/download,https://proxy.golang.org"
	cd "$(GO_PKG_BUILD_DIR)" && $(GO_BIN_PATH) GOENV=off GOTOOLCHAIN=local GOWORK=off \
		go work init "./src/$(GO_PKG)"
endef

define Build/Compile
	GOWORK="$(GO_PKG_BUILD_DIR)/go.work" $(call GoPackage/Build/Compile)
endef

define Package/adguardhome/install
	$(call GoPackage/Package/Install/Bin,$(1))
	$(INSTALL_DIR) $(1)/usr/share/adguardhome
	$(INSTALL_DATA) ./engine-profile $(1)/usr/share/adguardhome/engine-profile
	$(INSTALL_DIR) $(1)/etc/capabilities
	$(INSTALL_CONF) ./files/adguardhome.json $(1)/etc/capabilities/adguardhome.json

	$(INSTALL_DIR) $(1)/etc/config
	$(INSTALL_CONF) ./files/adguardhome.conf $(1)/etc/config/adguardhome

	$(INSTALL_DIR) $(1)/etc/init.d
	$(INSTALL_BIN) ./files/adguardhome.init $(1)/etc/init.d/adguardhome
	$(INSTALL_DIR) $(1)/usr/libexec
	$(INSTALL_BIN) ./files/adguardhome-neighbors $(1)/usr/libexec/adguardhome-neighbors

	$(INSTALL_DIR) $(1)/etc/sysctl.d
	$(INSTALL_CONF) ./files/adguardhome.sysctl $(1)/etc/sysctl.d/50-adguardhome.conf

endef

$(eval $(call Download,adguardhome-frontend))
$(eval $(call GoBinPackage,adguardhome))
$(eval $(call BuildPackage,adguardhome))
