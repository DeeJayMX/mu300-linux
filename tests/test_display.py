import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DISPLAY = ROOT / 'upstream/modules/sprd_display'
SPRD = DISPLAY / 'drivers/gpu/drm/sprd'


class DisplayPortStack(unittest.TestCase):
    def test_build_and_modules(self):
        build = (DISPLAY / 'build.sh').read_text()
        for text in ('CONFIG_DRM_DISPLAY_DP_HELPER=y', 'CONFIG_DRM_DISPLAY_HDMI_HELPER=y',
                     'CONFIG_DRM_SPRD_DPU1=y', 'CONFIG_DRM_SPRD_DP=y', '../mu300_dp_enable'):
            self.assertIn(text, build)
        self.assertIn('sprd_dma.o', (SPRD / 'Makefile').read_text())
        enable = (ROOT / 'upstream/modules/mu300_dp_enable/mu300-dp-enable.c').read_text()
        self.assertIn('/soc/ipa-apb/dptx@31890000', enable)
        self.assertNotIn('sc27xx', enable)

    def test_typec_hpd_and_aux(self):
        dp = (SPRD / 'sprd_dp.c').read_text()
        self.assertIn('.oob_hotplug_event = sprd_dp_oob_hotplug_event', dp)
        self.assertIn('software_node_find_by_name(NULL, "connector")', dp)
        self.assertNotIn('extcon_get_edev_by_phandle', dp)
        self.assertIn('dptx->aux_dev.drm_dev = drm_dev;', (SPRD / 'dp/dw_dptx.c').read_text())
        link = (SPRD / 'dp/dp_link.c').read_text()
        self.assertIn('drm_dp_link_train_channel_eq_delay(&dptx->aux_dev, dptx->rx_caps);', link)
        self.assertNotIn('dptx->rx_caps[DP_TRAINING_AUX_RD_INTERVAL]', link)

    def test_coherent_memory_uses_the_existing_reserved_region(self):
        dma = (SPRD / 'sprd_dma.c').read_text()
        self.assertIn('/reserved-memory/cma_share@f00000000', dma)
        self.assertIn('phys_to_virt(r.start)', dma)
        self.assertIn('dev->dma_mem = mem;', dma)
        self.assertNotIn('memremap(', dma)
        self.assertNotIn('memunmap(', dma)

    def test_gem_has_no_double_mmap_and_planes_have_one_primary(self):
        drm = (SPRD / 'sprd_drm.c').read_text()
        self.assertIn('.mmap\t\t= drm_gem_mmap,', drm)
        self.assertIn('.fop_flags\t= FOP_UNSIGNED_OFFSET,', drm)
        self.assertNotIn('.mmap\t\t= sprd_gem_mmap,', drm)
        gem = (SPRD / 'sprd_gem.c').read_text()
        self.assertIn('return drm_gem_mmap(filp, vma);', gem)
        self.assertIn('return drm_gem_prime_mmap(obj, vma);', gem)
        plane = (SPRD / 'sprd_plane.c').read_text()
        self.assertIn('i == 0 ? type : DRM_PLANE_TYPE_OVERLAY', plane)

    def test_display_service_order(self):
        loader = (ROOT / 'rootfs/overlay/usr/local/sbin/mu300-display-load').read_text()
        self.assertIn('for m in mu300-dp-enable drm_display_helper sprd-drm;', loader)
        self.assertIn('blacklist sprd_drm', (ROOT / 'rootfs/overlay/etc/modprobe.d/mu300-display.conf').read_text())
        service = (ROOT / 'rootfs/overlay/etc/systemd/system/mu300-display.service').read_text()
        self.assertIn('After=systemd-modules-load.service systemd-udevd.service mu300-fixups.service', service)
        self.assertIn('mu300-display.service:multi-user.target', (ROOT / 'rootfs/assemble.sh').read_text())


if __name__ == '__main__':
    unittest.main()
