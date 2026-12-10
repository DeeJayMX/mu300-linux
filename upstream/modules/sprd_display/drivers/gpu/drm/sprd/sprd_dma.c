// SPDX-License-Identifier: GPL-2.0
#include <linux/bitmap.h>
#include <linux/device.h>
#include <linux/dma-map-ops.h>
#include <linux/io.h>
#include <linux/of_address.h>
#include <linux/of_reserved_mem.h>
#include <linux/slab.h>

#include "sprd_dma.h"

struct dma_coherent_mem {
	void *virt_base;
	dma_addr_t device_base;
	unsigned long pfn_base;
	int size;
	unsigned long *bitmap;
	spinlock_t spinlock;
	bool use_dev_dma_pfn_offset;
};

static struct dma_coherent_mem *sprd_dma_mem;

int sprd_dma_pool_init(struct device *dev)
{
	struct dma_coherent_mem *mem;
	struct device_node *np;
	struct resource r;
	void *virt;
	int ret;

	ret = of_reserved_mem_device_init_by_idx(dev, dev->of_node, 0);
	if (ret != -ENODEV)
		return ret;

	np = of_find_node_by_path("/reserved-memory/cma_share@f00000000");
	if (!np)
		return 0;
	ret = of_address_to_resource(np, 0, &r);
	of_node_put(np);
	if (ret)
		return ret;
	if (!resource_size(&r) || !IS_ALIGNED(resource_size(&r), PAGE_SIZE))
		return -EINVAL;

	mem = kzalloc(sizeof(*mem), GFP_KERNEL);
	if (!mem)
		return -ENOMEM;
	mem->bitmap = bitmap_zalloc(resource_size(&r) >> PAGE_SHIFT, GFP_KERNEL);
	if (!mem->bitmap) {
		kfree(mem);
		return -ENOMEM;
	}
	virt = phys_to_virt(r.start);
	if (!virt) {
		bitmap_free(mem->bitmap);
		kfree(mem);
		return -ENOMEM;
	}

	mem->virt_base = virt;
	mem->device_base = r.start;
	mem->pfn_base = PFN_DOWN(r.start);
	mem->size = resource_size(&r) >> PAGE_SHIFT;
	spin_lock_init(&mem->spinlock);
	dev->dma_mem = mem;
	sprd_dma_mem = mem;
	dev_info(dev, "using %zu MiB coherent display memory at %pa\n",
		(size_t)(resource_size(&r) >> 20), &r.start);
	return 0;
}

void sprd_dma_pool_release(struct device *dev)
{
	if (sprd_dma_mem && dev->dma_mem == sprd_dma_mem) {
		dev->dma_mem = NULL;
		bitmap_free(sprd_dma_mem->bitmap);
		kfree(sprd_dma_mem);
		sprd_dma_mem = NULL;
		return;
	}

	of_reserved_mem_device_release(dev);
}
