/* SPDX-License-Identifier: GPL-2.0-or-later */
#include <limits.h>
#include <time.h>

#include "../../sr_module.h"
#include "../../pvar.h"
#include "../../ut.h"

static int check_writable(void **param)
{
	pv_spec_t *output = *param;

	return pv_is_w(output) ? 0 : -1;
}

static int write_integer(struct sip_msg *msg, pv_spec_t *output, int number)
{
	char buffer[INT2STR_MAX_LEN];
	pv_value_t value = {
		.flags = PV_VAL_STR | PV_VAL_INT | PV_TYPE_INT,
		.ri = number
	};

	value.rs.s = int2bstr(number, buffer, &value.rs.len);
	return pv_set_value(msg, output, 0, &value);
}

/* Callers must use distinct writable destinations and consume both on success. */
static int monotonic_now(struct sip_msg *msg, pv_spec_t *seconds,
		pv_spec_t *microseconds)
{
	struct timespec sample;

	if (clock_gettime(CLOCK_MONOTONIC, &sample) != 0 ||
			sample.tv_sec < 0 || sample.tv_sec > INT_MAX ||
			sample.tv_nsec < 0 || sample.tv_nsec >= 1000000000L)
		return -1;

	if (write_integer(msg, seconds, (int)sample.tv_sec) != 0 ||
			write_integer(msg, microseconds, (int)(sample.tv_nsec / 1000)) != 0)
		return -1;

	return 1;
}

static const cmd_export_t commands[] = {
	{"luminor_monotonic_now", (cmd_function)monotonic_now, {
		{CMD_PARAM_VAR, check_writable, NULL},
		{CMD_PARAM_VAR, check_writable, NULL}, {0, NULL, NULL}},
		REQUEST_ROUTE},
	{0}
};

struct module_exports exports = {
	.name = "luminor_monotonic",
	.type = MOD_TYPE_DEFAULT,
	.ver_info = MODULE_VERSION,
	.dlflags = DEFAULT_DLFLAGS,
	.cmds = commands
};
