# Documentation

[Project home](../README.md) · [Downloads](https://github.com/NICxKMS/openwrt-jidu6111/releases)

## Use the firmware

| Task | Guide |
| --- | --- |
| Install from stock, upgrade or switch radio variants | [Install firmware](user/installation.md) |
| Set up LAN, WAN, Wi-Fi and security | [Configure your router](user/configuration.md) |
| Add software, manage packages and back up applications | [Install packages](user/packages.md) |
| Diagnose connectivity, DNS, memory or wireless problems | [Troubleshooting](user/troubleshooting.md) |
| Recover access, restore configuration or recover firmware | [Recovery](user/recovery.md) |

Start with the release notes for the image you installed. Documentation at the repository's default branch may describe newer source, so check the actual installed build and available artifacts before following a release-specific procedure.

## Configure optional services

- [SQM and CAKE autorate](sqm-autorate.md): reduce latency under load, select rates and understand offloading.
- [Maintained supplements](supplements.md): AdGuard Home, CAKE autorate and Vantage; source, operational limitations and build qualification.
- [DNS enforcement and emergency recovery](../scripts/router/README.md): optional firewall helper.
- [Router Monitor](https://github.com/NICxKMS/openwrt-router-monitor): separately maintained monitoring agent and LuCI application.

## Develop and maintain

| Task | Guide |
| --- | --- |
| Contribute changes | [Contributor guide](../CONTRIBUTING.md) |
| Compile firmware locally | [Building](building.md) |
| Track build-cache improvements and qualification | [Build cache roadmap](cache-roadmap.md) |
| CI performance audit and outstanding engineering work | [CI architecture roadmap](ci-roadmap.md) |
| Compile additional APKs and verify package trust | [Package development](packages.md) |
| Understand downstream patches and board support | [Patch catalog](patches.md) · [Platform provenance](../sources/jidu6111-driver-audit.md) |
| Inspect Linux and service accounting | [Observability](observability.md) |
| Interpret Qualcomm network counters | [PPE/EDMA](ppe-edma.md) |
| Use sanitized diagnostic samples | [Fixtures](fixtures/README.md) |
| Validate hardware behavior | [Hardware testing](hardware-testing.md) |
| Publish, promote or recover release artifacts | [Release operations](release-operations.md) |
| Work as an AI coding agent | [AGENTS.md](../AGENTS.md) |

The source, published releases and hardware test results are distinct. A successful build does not establish that an image has been installed or tested on a router.
