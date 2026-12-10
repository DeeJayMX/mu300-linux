// SPDX-License-Identifier: GPL-2.0
#include <linux/module.h>
#include <linux/of.h>
#include <linux/of_platform.h>
#include <linux/platform_device.h>
#include <linux/slab.h>

static int __init mu300_dp_enable_init(void)
{
	struct device_node *np, *pnp;
	struct device *parent_dev;
	struct platform_device *parent, *pdev;
	struct property *prop;

	np = of_find_node_by_path("/soc/ipa-apb/dptx@31890000");
	if (!np)
		return -ENODEV;
	if (of_find_device_by_node(np)) {
		of_node_put(np);
		return 0;
	}

	prop = of_find_property(np, "status", NULL);
	if (prop) {
		prop->value = kstrdup("okay", GFP_KERNEL);
		prop->length = sizeof("okay");
	}
	if (!of_device_is_available(np)) {
		of_node_put(np);
		return -EIO;
	}

	pnp = of_get_parent(np);
	parent = of_find_device_by_node(pnp);
	parent_dev = parent ? &parent->dev : NULL;
	pdev = of_platform_device_create(np, NULL, parent_dev);
	of_node_put(pnp);
	of_node_put(np);
	if (!pdev)
		return -EIO;

	pr_info("mu300-dp-enable: DPTX enabled as %s\n", dev_name(&pdev->dev));
	return 0;
}
module_init(mu300_dp_enable_init);

MODULE_DESCRIPTION("Enable the U30 Air DisplayPort controller at runtime");
MODULE_LICENSE("GPL");
