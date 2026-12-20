"""Instrument a disposable, already patched OpenSIPS 3.6.10 tree for NG identity tests."""

import argparse
from pathlib import Path


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected exactly one instrumentation point: {old!r}")
    return source.replace(old, new, 1)


def instrument(root):
    if root.name != "opensips-3.6.10":
        raise ValueError("expected the extracted opensips-3.6.10 directory")
    header = root / "modules/b2b_logic/ng_media_id.h"
    records = root / "modules/b2b_logic/records.c"
    scenarios = root / "modules/b2b_logic/logic.c"
    logic = root / "modules/b2b_logic/b2b_logic.c"
    relay = root / "modules/rtp_relay/rtp_relay_ctx.c"
    # Validate all sites before marking or changing the tree.
    files = {p: p.read_text(encoding="latin-1") for p in (header, records, scenarios, logic, relay)}
    helper = '''#include <stdlib.h>
#include <string.h>
#include "../../dprint.h"

static inline int luminor_ng_lab_fault(const char *point)
{
    const char *selected = getenv("LUMINOR_LAB_NG_IDENTITY_FAULT");
    if (!selected || strcmp(selected, point))
        return 0;
    LM_NOTICE("luminor NG identity lab fault %s\\n", point);
    return 1;
}

'''
    files[header] = replace_once(files[header], "#define B2BL_NG_NONCE_LEN",
                                 helper + "#define B2BL_NG_NONCE_LEN")
    # Keep the production lock and cleanup paths active at every fault site.
    files[records] = replace_once(files[records], "b2bl_generate_ng_nonce(ng_nonce) < 0",
                                  'luminor_ng_lab_fault("nonce") || b2bl_generate_ng_nonce(ng_nonce) < 0')
    site = "insertion publishes the key and may attach an RTP context. */\n\tctx = "
    files[scenarios] = replace_once(files[scenarios], site + "b2b_api.get_context();",
                                    site + 'luminor_ng_lab_fault("top-context") ? NULL : b2b_api.get_context();')
    files[logic] = replace_once(files[logic],
                                "struct b2b_context *route = b2b_api.get_context();",
                                'struct b2b_context *route = luminor_ng_lab_fault("context")'
                                ' ? NULL : b2b_api.get_context();')
    files[relay] = replace_once(files[relay], "!ctx->callid.len && shm_str_sync(&ctx->callid, &id)",
                                '!ctx->callid.len && !luminor_ng_lab_fault("bind-shm")'
                                ' && shm_str_sync(&ctx->callid, &id)')
    files[relay] = replace_once(files[relay], "\t\trtp_relay_peer_tag(p->req, &peer_tag);",
                                '\t\tif (!luminor_ng_lab_fault("peer-after-engage"))\n'
                                '\t\t\trtp_relay_peer_tag(p->req, &peer_tag);')
    for point, operation in (
        ("reply-shm", "param = shm_malloc(sizeof *param);"),
        ("request-register", "if (rtp_relay_tmb.register_tmcb(ps->req, t, TMCB_LOCAL_REQUEST_OUT,"),
        ("reply-register", "if (rtp_relay_tmb.register_tmcb(p->req, t, TMCB_LOCAL_RESPONSE_OUT|TMCB_LOCAL_COMPLETED,"),
    ):
        method = "ps->code" if point == "request-register" else "p->req->REQ_METHOD"
        condition = f'(rtp_relay_b2b_ng_context_identity && {method} == METHOD_INVITE && luminor_ng_lab_fault("{point}"))'
        if point == "reply-shm":
            injected = f"param = {condition} ? NULL : shm_malloc(sizeof *param);"
        else:
            injected = operation.replace("if (", f"if ({condition} ||\n\t\t\t", 1)
        files[relay] = replace_once(files[relay], operation, injected)

    # The existing Debian packaging guard rejects this build directory.
    with (root.parent / "INSTRUMENTED").open("x", encoding="ascii") as marker:
        marker.write("ng-context-identity-faults\n")
    for path, source in files.items():
        path.write_bytes(source.encode("latin-1"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="disposable opensips-3.6.10 build source")
    instrument(parser.parse_args().source.resolve())
