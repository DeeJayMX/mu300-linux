/* SPDX-License-Identifier: GPL-2.0 */
#ifndef _SPRD_DMA_H_
#define _SPRD_DMA_H_

struct device;

int sprd_dma_pool_init(struct device *dev);
void sprd_dma_pool_release(struct device *dev);

#endif
