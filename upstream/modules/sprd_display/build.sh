#!/bin/bash
set -euo pipefail

KV=${KV:-6.18.60}
K=${K:-/src/linux-$KV}
O=${O:-/src/out-$KV}
ROOT=$(cd "$(dirname "$0")" && pwd)
OUT=${OUT:-$ROOT/out}
JOBS=${JOBS:-1}
HELPERS=$K/drivers/gpu/drm/display

make -C "$K" O="$O" ARCH=arm64 M="$HELPERS" \
  CONFIG_DRM_DISPLAY_HELPER=m CONFIG_DRM_DISPLAY_DP_HELPER=y CONFIG_DRM_DISPLAY_HDMI_HELPER=y \
  -j"$JOBS" modules
make -C "$K" O="$O" ARCH=arm64 M="$ROOT/drivers/gpu/drm/sprd" \
  CONFIG_DRM_SPRD=m CONFIG_DRM_SPRD_DPU1=y CONFIG_DRM_SPRD_DP=y CONFIG_DRM_SPRD_GSP=n \
  KBUILD_EXTRA_SYMBOLS="$HELPERS/Module.symvers" \
  KCFLAGS="-DCONFIG_DRM_SPRD_MODULE=1 -DCONFIG_DRM_SPRD_DPU1=1 -DCONFIG_DRM_SPRD_DP=1 ${KCFLAGS:--Wno-error}" \
  -j"$JOBS" modules
make -C "$K" O="$O" ARCH=arm64 M="$ROOT/../mu300_dp_enable" -j"$JOBS" modules

mkdir -p "$OUT"
cp "$HELPERS/drm_display_helper.ko" "$ROOT/drivers/gpu/drm/sprd/sprd-drm.ko" \
  "$ROOT/../mu300_dp_enable/mu300-dp-enable.ko" "$OUT/"
${STRIP:-strip} --strip-debug "$OUT"/*.ko
ls -lh "$OUT"/*.ko
