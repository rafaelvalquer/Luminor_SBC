"""Verify NG settlement and absence of destructive deletes before the call ends."""

from collections import defaultdict
import json
from pathlib import Path
import sys
from typing import NamedTuple


class SipFrame(NamedTuple):
    number: int
    source: str
    dest: str
    call_id: bytes
    cseq: bytes
    method: bytes
    status: int | None


def decode(content):
    if content.startswith(b"{"):
        return json.loads(content)

    def read(pos):
        token = content[pos:pos + 1]
        if token == b"i":
            end = content.index(b"e", pos)
            return int(content[pos + 1:end]), end + 1
        if token in (b"l", b"d"):
            values = []
            pos += 1
            while content[pos:pos + 1] != b"e":
                value, pos = read(pos)
                values.append(value)
            if token == b"d":
                return dict(zip(values[::2], values[1::2], strict=True)), pos + 1
            return values, pos + 1
        colon = content.index(b":", pos)
        end = colon + 1 + int(content[pos:colon])
        return content[colon + 1:end].decode("utf-8"), end

    result, end = read(0)
    assert isinstance(result, dict) and end == len(content), content
    return result


def verify(mode, path, extra_cancel, cancel_side="caller"):
    assert cancel_side == "caller" or (cancel_side == "callee" and mode == "deferred" and extra_cancel == 1)
    requests, calls = {}, defaultdict(list)
    instances = defaultdict(int)
    sip = []
    for row in Path(path).read_text().splitlines():
        frame, source_ip, dest_ip, source, dest, payload = row.split("\t")
        frame = int(frame)
        packet = bytes.fromhex(payload)
        if "2223" not in (source, dest):
            lines = packet.split(b"\r\n\r\n", 1)[0].split(b"\r\n")
            first = lines[0].split()
            if first:
                cseq, method = next(line for line in lines[1:] if line.lower().startswith(b"cseq:")).split(b":", 1)[1].split()
                call_id = next(line for line in lines[1:] if line.lower().startswith(b"call-id:")).split(b":", 1)[1].strip()
                status = int(first[1]) if first[0] == b"SIP/2.0" else None
                sip.append(SipFrame(frame, source_ip, dest_ip, call_id, cseq, method, status))
            continue
        cookie, _, content = packet.partition(b" ")
        data = decode(content)
        if source != "2223":
            if cookie in requests:
                assert requests[cookie][0] == content
                continue
            command = data.get("command")
            if command not in ("offer", "answer", "codec abort", "delete"):
                continue
            event = {"command": command, "generation": data.get("codec-transaction"),
                     "defer": data.get("codec-defer"), "from": data.get("from-tag"),
                     "to": data.get("to-tag"), "request_frame": frame}
            if command == "codec abort" or data.get("codec-defer") == 1:
                assert "sdp" in data if command != "codec abort" else "sdp" not in data
                assert "received-from" not in data and "transport-protocol" not in data
            call_id = data["call-id"]
            calls[(call_id, instances[call_id])].append(event)
            if command == "delete":
                instances[call_id] += 1
            requests[cookie] = content, event
        elif cookie in requests:
            event = requests[cookie][1]
            result = {"phase": data.get("codec-phase"), "result": data.get("result"),
                      "final": data.get("codec-final"), "reply_generation": data.get("codec-transaction")}
            for key, value in result.items():
                assert event.get(key, value) == value
                event[key] = value
            event.setdefault("reply_frame", frame)

    assert len(calls) == 2 + extra_cancel, calls
    for index, call_events in enumerate(calls.values()):
        phases = [event for event in call_events if event.get("phase")]
        if mode == "deferred":
            assert [event["phase"] for event in phases] == ["prepared", "aborted", "prepared", "committed",
                                                           "prepared", "committed"], call_events
            assert [event["command"] for event in phases] == ["offer", "codec abort", "offer", "answer", "offer", "answer"]
            for phase_index, phase in enumerate(phases):
                assert phase["generation"] == phase["reply_generation"] and phase["result"] == "ok"
                assert phase["final"] == int(phase["phase"] == "committed")
                if phase_index % 2:
                    assert phase["generation"] == phases[phase_index - 1]["generation"]
                else:
                    assert phase["defer"] == 1 and (phase_index == 0 or
                                                    phase["generation"] > phases[phase_index - 2]["generation"])
            assert (phases[0]["from"], phases[0]["to"]) == (phases[1]["from"], phases[1]["to"])
            from_callee = index == 1 or (index == 2 and cancel_side == "callee")
            upstream = "192.168.56.30" if from_callee else "192.168.56.10"
            downstream = "192.168.56.10" if from_callee else "192.168.56.30"
            sbc = "192.168.56.20"
            for gate, status in ((1, 488 if index == 0 else 487), (3, 200), (5, 200)):
                prepared, settled = phases[gate - 1], phases[gate]
                origination = [event for event in sip
                               if (event.source, event.dest, event.method, event.status) == (upstream, sbc, b"INVITE", None)
                               and event.number < prepared["request_frame"]]
                egress = [event for event in sip
                          if (event.source, event.dest, event.method, event.status) == (sbc, downstream, b"INVITE", None)
                          and prepared["reply_frame"] < event.number < settled["request_frame"]]
                assert origination and egress, (gate, status, prepared, settled)
                received = [event.number for event in sip
                            if (event.source, event.dest, event.status, event.method) == (downstream, sbc, status, b"INVITE")
                            and (event.call_id, event.cseq) == (egress[0].call_id, egress[0].cseq)]
                forwarded = [event.number for event in sip
                             if (event.source, event.dest, event.status, event.method) == (sbc, upstream, status, b"INVITE")
                             and (event.call_id, event.cseq) == (origination[-1].call_id, origination[-1].cseq)]
                assert received and egress[0].number < received[0] < settled["request_frame"], (gate, status, settled)
                assert forwarded and settled["reply_frame"] < forwarded[0] < call_events[-1]["request_frame"], (gate, status, settled)
                if extra_cancel and index == 2 and gate == 1:
                    cancel_ok = [event.number for event in sip
                                 if (event.source, event.dest, event.status, event.method) == (sbc, upstream, 200, b"CANCEL")
                                 and (event.call_id, event.cseq) == (origination[-1].call_id, origination[-1].cseq)
                                 and prepared["reply_frame"] < event.number < received[0]]
                    assert cancel_ok, (gate, status, prepared, settled)
        else:
            assert phases == [], call_events
        assert [event["command"] for event in call_events if event["command"] == "delete"] == ["delete"]
        assert call_events[-1]["command"] == "delete" and call_events[-1]["result"] == "ok", call_events
    print(json.dumps({"mode": mode, "calls": [{"call_id": call_id, "instance": instance, "events": events}
                                               for (call_id, instance), events in calls.items()]}, indent=2))


if __name__ == "__main__":
    verify(sys.argv[1], sys.argv[2], int(sys.argv[3]), *sys.argv[4:])
