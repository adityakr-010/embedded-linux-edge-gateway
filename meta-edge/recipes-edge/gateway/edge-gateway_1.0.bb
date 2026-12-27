SUMMARY = "Four-input read-only edge telemetry service"
LICENSE = "MIT"
LIC_FILES_CHKSUM = "file://LICENSE;md5=1cffe33962694718e935dc37cfa2f0a2"
inherit cmake systemd useradd
DEPENDS = "sqlite3 mosquitto"
FILESEXTRAPATHS:prepend := "${THISDIR}/../../../:"
SRC_URI = "file://LICENSE file://CMakeLists.txt file://src file://include file://deploy"
S = "${WORKDIR}"
EXTRA_OECMAKE = "-DBUILD_LAB=OFF"
USERADD_PACKAGES = "${PN}"
GROUPADD_PARAM:${PN} = "--system edge"
USERADD_PARAM:${PN} = "--system --no-create-home --gid edge --shell /sbin/nologin edge"
SYSTEMD_SERVICE:${PN} = "edge.service"
SYSTEMD_AUTO_ENABLE:${PN} = "enable"
do_install:append() {
    install -d ${D}${sysconfdir}/edge ${D}${systemd_system_unitdir} ${D}${nonarch_base_libdir}/udev/rules.d
    install -m 0644 ${S}/deploy/gateway.conf ${D}${sysconfdir}/edge/
    install -m 0644 ${S}/deploy/edge.service ${D}${systemd_system_unitdir}/
    install -m 0644 ${S}/deploy/80-edge.rules ${D}${nonarch_base_libdir}/udev/rules.d/
}
FILES:${PN} += "${nonarch_base_libdir}/udev/rules.d/80-edge.rules"
CONFFILES:${PN} = "${sysconfdir}/edge/gateway.conf"
