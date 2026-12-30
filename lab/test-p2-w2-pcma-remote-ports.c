#include <assert.h>
#include <stdio.h>

#include "sdp.h"

static GString *project_remote_ports(const char *sdp)
{
	str body = STR_INIT(sdp);
	sdp_sessions_q sessions = TYPED_GQUEUE_INIT;
	sdp_ng_flags flags = {0};
	GString *projected = NULL;
	if (!sdp_parse(&body, &sessions, &flags))
		projected = sdp_project_audio_payload(&body, &sessions, 8, true);
	sdp_sessions_clear(&sessions);
	return projected;
}

static void test_pcma_remote_port_projection(void)
{
	const char *prefix = "v=0\r\no=fixture 1 1 IN IP4 192.168.56.10\r\ns=PCMA\r\nt=0 0\r\n"
		"c=IN IP4 192.168.56.10\r\n";
	g_autofree char *old_sdp = g_strconcat(prefix, "m=audio 21000/1 RTP/AVP 8\r\n", NULL);
	g_autofree char *new_sdp = g_strconcat(prefix, "m=audio 21010/1 RTP/AVP 8\r\n", NULL);
	g_autoptr(GString) old = project_remote_ports(old_sdp);
	g_autoptr(GString) updated = project_remote_ports(new_sdp);
	assert(old && updated && g_string_equal(old, updated));
	assert(strstr(old->str, "m=audio #/1 RTP/AVP 8"));

	g_autofree char *old_rtcp = g_strconcat(old_sdp, "a=rtcp:23000 IN IP4 192.168.56.10\r\n", NULL);
	g_autofree char *new_rtcp = g_strconcat(new_sdp, "a=rtcp:23010 IN IP4 192.168.56.10\r\n", NULL);
	g_autofree char *other_ip = g_strconcat(new_sdp, "a=rtcp:23010 IN IP4 192.168.56.11\r\n", NULL);
	g_autoptr(GString) old_explicit = project_remote_ports(old_rtcp);
	g_autoptr(GString) new_explicit = project_remote_ports(new_rtcp);
	g_autoptr(GString) changed_ip = project_remote_ports(other_ip);
	assert(old_explicit && new_explicit && g_string_equal(old_explicit, new_explicit));
	assert(changed_ip && !g_string_equal(old_explicit, changed_ip));

	g_autofree char *duplicate = g_strconcat(old_rtcp, "a=rtcp:23002\r\n", NULL);
	g_autofree char *invalid_port = g_strconcat(old_sdp, "a=rtcp:65536\r\n", NULL);
	g_autofree char *several_ports = g_strconcat(prefix, "m=audio 21000/2 RTP/AVP 8\r\n", NULL);
	g_autoptr(GString) duplicated = project_remote_ports(duplicate);
	g_autoptr(GString) invalid = project_remote_ports(invalid_port);
	g_autoptr(GString) several = project_remote_ports(several_ports);
	assert(!duplicated && !invalid && !several);
	puts("PASS: W2 PCMA port projection preserves SDP form and address, with separate explicit RTCP");
}
