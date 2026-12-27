SUMMARY = "Raspberry Pi telemetry appliance"
require recipes-core/images/core-image-minimal.bb
IMAGE_INSTALL:append = " edge-gateway iproute2 kernel-modules ca-certificates"
