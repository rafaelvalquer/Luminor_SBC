"""Exercise locally originated non-B2B transactions on the private fixture MI."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import runpy
import sys

from opensips_statistics import request_mi


sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
directory = Path(sys.argv[1])
assert sip["request"]("list")["calls"] == []
with ExitStack() as stack, ThreadPoolExecutor(max_workers=1) as executor:
    peer = sip["Leg"](stack, 1)
    for with_sdp in (False, True):
        ruri = f"sip:lab1@{peer.address}:5060"
        headers = f"From: <sip:fixture@192.168.56.20>\r\nTo: <{ruri}>\r\n"
        params = {"method": "INVITE", "ruri": ruri, "headers": headers + "\r\n"}
        if with_sdp:
            params["headers"] = headers + "Content-Type: application/sdp\r\n\r\n"
            params["body"] = peer.sdp("sendrecv").replace(peer.address, "192.168.56.20")
        transaction = executor.submit(request_mi, directory, "t_uac_dlg", params)
        invite = sip["expect"](peer.sip, "INVITE")
        assert invite.body == params.get("body", "")
        peer.send_reply(invite, "486 Busy Here")
        sip["expect"](peer.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"))
        assert transaction.result()["Status"] == "486 Busy Here"
        assert sip["request"]("list")["calls"] == []
    assert request_mi(directory, "b2b_list")["Tuples"] == []
print(json.dumps({"local_invites": 2, "status": 486, "ng_calls": 0, "b2b_tuples": 0}))
