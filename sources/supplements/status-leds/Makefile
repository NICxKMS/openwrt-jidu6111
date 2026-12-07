include $(TOPDIR)/rules.mk

PKG_NAME:=status-leds
PKG_VERSION:=0.1.0
PKG_RELEASE:=4
PKG_LICENSE:=MIT
PKGARCH:=all

include $(INCLUDE_DIR)/package.mk

define Package/status-leds
  SECTION:=utils
  CATEGORY:=Utilities
  TITLE:=User-configurable LED status rules
  DEPENDS:=+ubus +uci +jsonfilter +coreutils-stat
  PKGARCH:=all
endef

define Package/status-leds/description
 Low-memory UCI condition rules with priority-based LED patterns.
 No shell text execution from UI or periodic CAKE autorate watchdog.
endef

define Package/status-leds/conffiles
/etc/config/status-leds
endef

define Build/Configure
endef

define Build/Compile
endef

define Package/status-leds/install
	$(INSTALL_DIR) $(1)/usr/sbin $(1)/etc/init.d $(1)/etc/config $(1)/etc/status-leds/checks
	$(INSTALL_BIN) ./files/status-leds $(1)/usr/sbin/status-leds
	$(INSTALL_BIN) ./files/status-leds-status $(1)/usr/sbin/status-leds-status
	$(INSTALL_BIN) ./files/status-leds.init $(1)/etc/init.d/status-leds
	$(INSTALL_CONF) ./files/status-leds.config $(1)/etc/config/status-leds
endef

define Package/luci-app-status-leds
  SECTION:=luci
  CATEGORY:=LuCI
  SUBMENU:=3. Applications
  TITLE:=LuCI editor for configurable LED status rules
  DEPENDS:=+status-leds +luci-base +rpcd-mod-file
  PKGARCH:=all
endef

define Package/luci-app-status-leds/install
	$(INSTALL_DIR) $(1)/www/luci-static/resources/view \
		$(1)/usr/share/luci/menu.d $(1)/usr/share/rpcd/acl.d
	$(INSTALL_DATA) ./luci/htdocs/luci-static/resources/view/status-leds.js $(1)/www/luci-static/resources/view/status-leds.js
	$(INSTALL_DATA) ./luci/root/usr/share/luci/menu.d/luci-app-status-leds.json $(1)/usr/share/luci/menu.d/luci-app-status-leds.json
	$(INSTALL_DATA) ./luci/root/usr/share/rpcd/acl.d/luci-app-status-leds.json $(1)/usr/share/rpcd/acl.d/luci-app-status-leds.json
endef

define Package/luci-app-status-leds/postinst
#!/bin/sh
[ -n "$$IPKG_INSTROOT" ] || /etc/init.d/rpcd reload >/dev/null 2>&1 || :
endef

$(eval $(call BuildPackage,status-leds))
$(eval $(call BuildPackage,luci-app-status-leds))
