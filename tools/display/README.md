# USB-C DisplayPort / HDMI on the U30 Air (6.18, experimental)

The U30 Air can now negotiate DisplayPort Alt Mode and drive its DPU1/DPTX display pipeline. The supported path is
**USB-C PD and VDM → Type-C DP Alt Mode → DPU1 → DPTX → DRM `DP-1`**. DPU0/DSI are not needed: this router has no
internal panel. One `DP-1` connector is exposed; two receptacles on a dock are not two independent display pipes.

## Sources and build

- `upstream/patches/0020`: the UMP9620 Type-C connector and its local DFP_D/HBR3 DP mode.
- `upstream/patches/0037`: optional VDM during SinkTxNG, required by the tested powered dock (Rp 1.5 A).
- `upstream/modules/sprd_display`: ZTE/Unisoc DPU1/DPTX and DRM sources ported to 6.18, plus the coherent-memory pool.
- `upstream/modules/mu300_dp_enable`: creates the disabled `dptx@31890000` platform device at runtime.
- `rootfs/overlay/etc/modules-load.d/mu300-displayport.conf`: loads the mainline Type-C DP partner driver.
- `rootfs/overlay/etc/systemd/system/mu300-display.service`: loads DPTX, helpers and DRM in the required order.

Build against a prepared 6.18.60 tree:

```sh
K=/src/linux-6.18.60 O=/src/out-6.18.60 upstream/modules/sprd_display/build.sh
```

The output modules are `drm_display_helper.ko`, `mu300-dp-enable.ko` and `sprd-drm.ko`. Install them in
`/lib/modules/<release>/extra`, run `depmod -a`, then install `mu300-display-load`, `mu300-display.service` and
`mu300-display.conf`. `rootfs/assemble.sh` enables the service. `mu300-display-load` writes
`/var/log/mu300-display-load.log`.

The 48 MiB `/reserved-memory/cma_share@f00000000` region is used for coherent framebuffers. The running kernel has
`CONFIG_CMA=n`, so the driver creates the per-device coherent pool itself and uses its existing linear mapping. This
avoids requiring a new kernel or boot image.

## Checks

```sh
modetest -c
modetest -s 96:1920,2008,2052,2200,1080,1084,1089,1125-60 -v
```

The connector ID may differ; read it from `modetest -c`. The second command uses explicit CEA 1080p60 timings because
a disconnected connector has no EDID mode list. `modetest -p` shows one primary plane and three overlays.

**Checked on 6.18.60:** DP Alt Mode returns after reboot; `/dev/dri/card0` and `DP-1` are created; custom 1080p60
allocates two framebuffers and reaches `dpu run` without a kernel warning or panic. **Not yet checked:** a physical
monitor with HPD high, EDID and link training. HPD was 0 during the initial tests. The older 5.4 prototype in
`kernel/build-display.sh` is not the implementation used here.
