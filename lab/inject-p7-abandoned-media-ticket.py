"""Instrument a disposable OpenSIPS build with one abandoned media ticket."""

import argparse
from pathlib import Path


def replace(path, before, after):
    source = path.read_text(encoding="utf-8")
    if source.count(before) != 1:
        raise ValueError(f"unexpected OpenSIPS source in {path.name}")
    path.write_text(source.replace(before, after, 1), encoding="utf-8")


def inject(source):
    main = source / "main.c"
    anchor = "\tpt[process_no].flags |= OSS_PROC_IS_RUNNING|OSS_PROC_NO_IPC|OSS_PROC_NO_LOAD;\n"
    replace(main, anchor, anchor + r"""
	if (getenv("LUMINOR_MEDIA_FIXTURE_STARTUP_MARKER")) {
		const char *marker = getenv("LUMINOR_MEDIA_FIXTURE_STARTUP_MARKER");
		for (unsigned int i = 0; i < 200 && access(marker, F_OK) < 0; i++)
			usleep(10000);
		if (access(marker, F_OK) == 0)
			LM_INFO("P7 fixture interrupted startup after RUNNING with a pending ticket\n");
		goto error;
	}
""")
    relay = source / "modules/rtp_relay"
    module = relay / "rtp_relay.c"
    replace(module, 'static proc_export_t rtp_relay_procs[] = {\n',
            'void luminor_fixture_media_producer(int worker);\n\n'
            'static proc_export_t rtp_relay_procs[] = {\n')
    terminator = '\t{ NULL, NULL, NULL, NULL, 0, 0 },\n};\n\nstatic const param_export_t mod_params[]'
    replace(module, terminator,
            '\t{ "Luminor media test producer", NULL, NULL, luminor_fixture_media_producer, 0, 0 },\n' + terminator)
    replace(module, '\t\trtp_relay_procs[0].no = 1;\n',
            '\t\trtp_relay_procs[0].no = 1;\n\t\trtp_relay_procs[1].no = 2;\n')

    sink = relay / "luminor_media_sink.c"
    replace(sink, '#include <poll.h>\n', '#include <poll.h>\n#include <fcntl.h>\n#include <signal.h>\n#include <stdlib.h>\n#include <unistd.h>\n')
    with sink.open("a", encoding="utf-8") as output:
        output.write(r'''
/* Test build only. The first normal child reserves a slot and exits
 * without writing it. The second child uses the production offer path. */
void luminor_fixture_media_producer(int worker)
{
	static const struct luminor_media_observation after_gap = {
		.node = "fixture-node",
		.generation = "0123456789abcdef0123456789abcdef",
		.logical_call = "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
		.attempt = 2,
		.observed_us = 1700000200000000LL,
		.ng_session_sha256 = "abcdef0123456789abcdef0123456789abcdef0123456789abcdef0123456789",
		.stats.streams[0] = { .packets = 7, .bytes = 1204, .present = 1 },
	};
	unsigned long initial = 0;

	if (signal(SIGTERM, SIG_IGN) == SIG_ERR)
		_exit(2);
	if (worker == 0) {
		if (!atomic_compare_exchange_strong(&sink->queue.admission, &initial, 1))
			_exit(3);
		LM_INFO("P7 fixture reserved the first media slot\n");
	} else {
		while (!atomic_load_explicit(&sink->queue.admission, memory_order_acquire)) {
			if (sr_get_core_status() == STATE_TERMINATING)
				_exit(4);
			poll(NULL, 0, 10);
		}
		if (luminor_media_queue_offer(&sink->queue, &after_gap) != LUMINOR_MEDIA_QUEUE_OK)
			_exit(5);
		increment(MEDIA_ENQUEUED);
		LM_INFO("P7 fixture published the second media slot\n");
		const char *marker = getenv("LUMINOR_MEDIA_FIXTURE_STARTUP_MARKER");
		if (marker) {
			int fd = open(marker, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
			if (fd < 0)
				_exit(6);
			close(fd);
		}
	}

	while (sr_get_core_status() != STATE_TERMINATING)
		poll(NULL, 0, 10);
	if (worker == 0) {
		LM_INFO("P7 fixture producer holds its reservation during shutdown\n");
		poll(NULL, 0, getenv("LUMINOR_MEDIA_TEST_ABANDONED_TIMEOUT") ? 6500 : 180);
		LM_INFO("P7 fixture producer exits without publishing\n");
	}
	_exit(0);
}
''')


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    arguments = parser.parse_args()
    inject(arguments.source.resolve(strict=True))
