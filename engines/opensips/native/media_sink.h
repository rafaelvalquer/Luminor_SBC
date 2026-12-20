/* SPDX-License-Identifier: GPL-2.0-or-later */
#ifndef LUMINOR_MEDIA_SINK_H
#define LUMINOR_MEDIA_SINK_H

#include "media_observation.h"

int luminor_media_sink_init(int windows);
void luminor_media_sink_destroy(void);
void luminor_media_sink_run(int worker);
int luminor_media_sink_enabled(void);
int luminor_media_sink_offer(const struct luminor_media_observation *observation);

#endif
