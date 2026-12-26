/* Fixture excluded from the normal candidate build. */
#include <limits.h>
#include <poll.h>

static int luminor_lifecycle_select(const struct luminor_media_batch *batch, const bp_char *buf, int length)
{
	static int used;
	uint32_t ssrc;
	if (!batch || batch->next != 1 || batch->count < 2 || length < 12)
		return -1;
	memcpy(&ssrc, buf + RTP_BUFFER_HEAD_ROOM + 8, sizeof(ssrc));
	if (ntohl(ssrc) != 0x50433600)
		return -1;
	const char *value = getenv("LUMINOR_P6_TEST_FD");
	if (!value)
		return -1;
	char *tail;
	long fd = strtol(value, &tail, 10);
	if (tail == value || *tail || fd < 3 || fd > INT_MAX)
		abort();
	if (!g_atomic_int_compare_and_exchange(&used, 0, 1))
		return -1;
	return (int) fd;
}

static void luminor_lifecycle_checkpoint(int channel, const struct luminor_media_batch *batch, int socket_fd)
{
	char message[80];
	int length = snprintf(message, sizeof(message), "pending %d %d %d", socket_fd, batch->count, batch->next);
	if (send(channel, message, length, MSG_NOSIGNAL) != length)
		abort();
	struct pollfd readiness = {.fd = channel, .events = POLLIN};
	int status;
	do {
		status = poll(&readiness, 1, 8000);
	} while (status < 0 && errno == EINTR);
	if (status != 1 || !(readiness.revents & POLLIN) || recv(channel, message, sizeof(message), MSG_TRUNC) != 7
			|| memcmp(message, "release", 7))
		abort();
}
