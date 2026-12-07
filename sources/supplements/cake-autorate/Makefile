include $(TOPDIR)/rules.mk

PKG_NAME:=cake-autorate
PKG_VERSION:=3.2.2
PKG_RELEASE:=6
PKG_SOURCE_VERSION:=495038fd673a2146be08c2c4b76f77125c3c274b
PKG_SOURCE:=$(PKG_SOURCE_VERSION).tar.gz
PKG_SOURCE_URL:=https://github.com/lynxthecat/cake-autorate/archive
PKG_HASH:=a4548b80ebbe2641f239aef06dd4fdf9054eec3b3ec197dab0fd2358cbb088ed
PKG_BUILD_DIR:=$(BUILD_DIR)/$(PKG_NAME)-$(PKG_SOURCE_VERSION)
PKG_LICENSE:=GPL-2.0-only
PKG_LICENSE_FILES:=LICENCE.md

include $(INCLUDE_DIR)/package.mk

define Package/cake-autorate
  SECTION:=net
  CATEGORY:=Network
  TITLE:=Adaptive rate control for existing SQM CAKE queues
  URL:=https://github.com/lynxthecat/cake-autorate
  DEPENDS:=+bash +fping +sqm-scripts +coreutils-stat
  PKGARCH:=all
endef

define Package/cake-autorate/description
 A separately enabled, single-instance controller for ordinary root CAKE queues.
 Requires an explicitly selected, working SQM configuration.
endef

define Build/Configure
endef

define Build/Compile
endef

define Package/cake-autorate/conffiles
/etc/cake-autorate/config.primary.sh
/etc/config/cake-autorate
endef

define Package/cake-autorate/install
	$(INSTALL_DIR) $(1)/usr/lib/cake-autorate $(1)/usr/share/cake-autorate
	$(INSTALL_BIN) $(PKG_BUILD_DIR)/cake-autorate.sh $(1)/usr/lib/cake-autorate/
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/defaults.sh $(PKG_BUILD_DIR)/lib.sh $(1)/usr/lib/cake-autorate/
	$(INSTALL_DATA) $(PKG_BUILD_DIR)/LICENCE.md $(1)/usr/share/cake-autorate/
	$(INSTALL_BIN) ./files/run $(1)/usr/lib/cake-autorate/run
	$(INSTALL_DIR) $(1)/usr/sbin
	$(INSTALL_BIN) ./files/health $(1)/usr/sbin/cake-autorate-health
	$(INSTALL_DIR) $(1)/etc/init.d $(1)/etc/config $(1)/etc/cake-autorate $(1)/etc/hotplug.d/iface
	$(INSTALL_BIN) ./files/cake-autorate.init $(1)/etc/init.d/cake-autorate
	$(INSTALL_CONF) ./files/cake-autorate.config $(1)/etc/config/cake-autorate
	$(INSTALL_CONF) ./files/config.primary.sh $(1)/etc/cake-autorate/config.primary.sh
	$(INSTALL_BIN) ./files/95-cake-autorate $(1)/etc/hotplug.d/iface/95-cake-autorate
endef

# Stop the old implementation before replacing it; upgrade never opts in for r1.
define Package/cake-autorate/preinst
#!/bin/sh
[ -n "$$IPKG_INSTROOT" ] || [ ! -x /etc/init.d/cake-autorate ] || /etc/init.d/cake-autorate stop
endef

# A single lightweight cron sample every two minutes; no resident watchdog.
# Health state and transition deduplication live exclusively in /var/run.
define Package/cake-autorate/postinst
#!/bin/sh
[ -n "$$IPKG_INSTROOT" ] && exit 0
[ -d /etc/crontabs ] && [ ! -L /etc/crontabs ] || exit 0
[ ! -L /etc/crontabs/root ] || exit 0
[ -f /etc/crontabs/root ] || touch /etc/crontabs/root || exit 0
if ! grep -Fq '# nicx-cake-autorate-health-v1' /etc/crontabs/root; then
  printf '%s\n' '*/2 * * * * /usr/sbin/cake-autorate-health --watch >/dev/null 2>&1 # nicx-cake-autorate-health-v1' >> /etc/crontabs/root
  chmod 600 /etc/crontabs/root
fi
# BusyBox crond can cache crontabs until reloaded: explicitly reload a
# running cron service, without enabling a service the administrator disabled.
if [ -x /etc/init.d/cron ] && /etc/init.d/cron status 2>/dev/null | grep -qx running; then
  /etc/init.d/cron restart >/dev/null 2>&1 || :
fi
endef

define Package/cake-autorate/postrm
#!/bin/sh
[ -n "$$IPKG_INSTROOT" ] && exit 0
[ -f /etc/crontabs/root ] && [ ! -L /etc/crontabs/root ] || exit 0
sed -i '/# nicx-cake-autorate-health-v1$$/d' /etc/crontabs/root
if [ -x /etc/init.d/cron ] && /etc/init.d/cron status 2>/dev/null | grep -qx running; then
  /etc/init.d/cron restart >/dev/null 2>&1 || :
fi
endef

$(eval $(call BuildPackage,cake-autorate))
