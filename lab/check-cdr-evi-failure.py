"""Drive a rejected or retried CDR dialog using the existing SIP fixture."""
from contextlib import ExitStack
import json
import os
import runpy
from pathlib import Path
import sys
import time

sip = runpy.run_path(str(Path(__file__).with_name("check-p2-deferred-reinvite-sip.py")))
leg = sip["Leg"]
expect = sip["expect"]
scenario = sys.argv[1]
sample_media = os.getenv("LUMINOR_FAILOVER_MEDIA") == "1"
sample_rtcp_reports = os.getenv("LUMINOR_FAILOVER_RTCP_REPORTS") == "1"
terminal_retention = os.getenv("LUMINOR_FAILOVER_TERMINAL_RETENTION") == "1"
if sample_media and scenario != "failover":
    raise ValueError("media sampling requires the failover fixture")
if terminal_retention and not sample_media:
    raise ValueError("terminal retention sampling requires the media fixture")
if sample_rtcp_reports and not sample_media:
    raise ValueError("RTCP report blocks require the media fixture")
call_factory = sip["Call"]
if sample_rtcp_reports:
    call_factory = runpy.run_path(str(Path(__file__).with_name("check-p7-media-concurrent-fixture.py")))["QualityCall"]

if scenario == "bye-481":
    for index in (0, 1):
        with ExitStack() as stack:
            call = sip["Call"](stack)
            call.setup()
            sender, recipient = call.legs[index], call.legs[1 - index]
            sequence, _ = sender.send_request("BYE")
            bye = expect(recipient.sip, "BYE", call_id=recipient.call_id)
            recipient.send_reply(bye, "481 Call/Transaction Does Not Exist")
            expect(sender.sip, "SIP/2.0", cseq=f"{sequence} BYE", status=481, call_id=sender.call_id)
            for _ in range(20):
                if not sip["request"]("list")["calls"]:
                    break
                time.sleep(0.1)
            assert not sip["request"]("list")["calls"]
    print(json.dumps({"bye_responses": [481, 481], "remaining_rtp_sessions": 0}))
    sys.exit(0)

with ExitStack() as stack:
    call = call_factory(stack)
    caller, primary = call.legs
    seq, branch = caller.send_request("INVITE", body=caller.sdp("sendrecv"))
    first = sip["forwarded_invite"](caller, primary)
    if scenario == "admin-cancel":
        from opensips_statistics import request_mi

        primary.send_reply(first, "180 Ringing")
        expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=180)
        request_mi(Path(sys.argv[2]), "t_uac_cancel", [first.fields["call-id"], first.fields["cseq"].split()[0]])
        cancel = expect(primary.sip, "CANCEL", cseq=first.fields["cseq"].replace("INVITE", "CANCEL"))
        primary.send_reply(cancel, "200 OK")
        primary.send_reply(first, "503 Service Unavailable")
        expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=503)
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=seq, branch=branch)
        print(json.dumps({"admin_cancel": 200, "final": 503}))
    elif scenario == "timeout-cancel":
        primary.send_reply(first, "180 Ringing")
        provisional = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=180)
        caller.destination = provisional.fields["to"]
        caller.send_request("CANCEL", cseq=seq, branch=branch)
        cancel = expect(primary.sip, "CANCEL", cseq=first.fields["cseq"].replace("INVITE", "CANCEL"))
        primary.send_reply(cancel, "200 OK")
        primary.send_reply(first, "487 Request Terminated")
        expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        expect(caller.sip, "SIP/2.0", cseq=f"{seq} CANCEL", status=200)
        expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=487)
        caller.send_request("ACK", cseq=seq, branch=branch)
        print(json.dumps({"cancel": 200, "final": 487}))
    elif scenario == "timeout-direct":
        response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=408)
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=seq, branch=branch)
        print(json.dumps({"primary": "silent", "final": 408}))
    elif scenario in ("no-200", "remote-408", "remote-503", "early-503"):
        if scenario == "early-503":
            primary.send_reply(first, "183 Session Progress", body=primary.sdp("sendrecv"))
            progress = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=183)
            sip["validate_sdp"](progress.body, "sendrecv")
        reply = {"no-200": "486 Busy Here", "remote-408": "408 Request Timeout",
                 "remote-503": "503 Service Unavailable", "early-503": "503 Service Unavailable"}[scenario]
        status = int(reply[:3])
        primary.send_reply(first, reply)
        expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=status)
        caller.destination = response.fields["to"]
        caller.send_request("ACK", cseq=seq, branch=branch)
        print(json.dumps({"primary": status, "final": status}))
    else:
        alternate = leg(stack, 1, (caller.address, "192.168.56.31"))
        timeout = scenario in ("timeout-failover", "timeout-exhausted")
        if not timeout:
            primary.send_reply(first, "503 Service Unavailable")
            expect(primary.sip, "ACK", cseq=first.fields["cseq"].replace("INVITE", "ACK"))
        if scenario == "cleanup-inconclusive":
            response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=503)
            caller.destination = response.fields["to"]
            caller.send_request("ACK", cseq=seq, branch=branch)
            print(json.dumps({"primary": 503, "final": 503}))
            sys.exit(0)
        second = sip["forwarded_invite"](caller, alternate)
        if scenario == "timeout-exhausted":
            response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=408)
            caller.destination = response.fields["to"]
            caller.send_request("ACK", cseq=seq, branch=branch)
            print(json.dumps({"primary": "silent", "alternate": "silent", "final": 408}))
            sys.exit(0)
        if scenario == "failover-exhausted":
            alternate.send_reply(second, "480 Temporarily Unavailable")
            expect(alternate.sip, "ACK", cseq=second.fields["cseq"].replace("INVITE", "ACK"))
            response = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=480)
            caller.destination = response.fields["to"]
            caller.send_request("ACK", cseq=seq, branch=branch)
            print(json.dumps({"primary": 503, "alternate": 480, "final": 480}))
            sys.exit(0)
        alternate.call_id = second.fields["call-id"]
        alternate.origin = second.fields["to"] + ";tag=" + alternate.local_tag
        alternate.destination = second.fields["from"]
        alternate.uri = sip["contact"](second.fields)
        alternate.send_reply(second, "200 OK", body=alternate.sdp("sendrecv"))
        answer = expect(caller.sip, "SIP/2.0", cseq=f"{seq} INVITE", status=200)
        caller.destination = answer.fields["to"]
        caller.uri = sip["contact"](answer.fields)
        caller.send_request("ACK", cseq=seq)
        expect(alternate.sip, "ACK", cseq=second.fields["cseq"].replace("INVITE", "ACK"))
        if sample_media:
            caller.relay_port = sip["validate_sdp"](answer.body, "sendrecv")
            alternate.relay_port = sip["validate_sdp"](second.body, "sendrecv")
            call.session_ids = sip["request"]("list")["calls"]
            assert len(call.session_ids) == 1
            call.legs = [caller, alternate]
            call.sample("failover-media")
            assert call.received["failover-media"] == [sip["WIDTH"]] * 2
            sip["request"]("query", call.session_ids[0])
        bye_seq, _ = caller.send_request("BYE")
        bye = expect(alternate.sip, "BYE", call_id=alternate.call_id)
        alternate.send_reply(bye, "200 OK")
        expect(caller.sip, "SIP/2.0", cseq=f"{bye_seq} BYE", status=200)
        if sample_media:
            if terminal_retention:
                started = time.monotonic()
                expected = set(call.session_ids)
                assert set(sip["request"]("list")["calls"]) == expected
                while True:
                    active = set(sip["request"]("list")["calls"])
                    if not active:
                        break
                    assert active == expected and time.monotonic() - started < 40
                    time.sleep(.25)
                assert time.monotonic() - started >= 25, "terminal delete did not preserve retention"
            else:
                sip["wait_empty_media"]()
        print(json.dumps({"primary": "silent" if timeout else 503, "alternate": 200, "bye": 200}))
