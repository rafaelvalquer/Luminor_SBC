"""Build verified lab RTCP intervals from the fixed-endpoint failover PCAP."""

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path

wire = run_path(str(Path(__file__).with_name("check-p7-media-call-correlation.py")))


def rtcp_paths(stats):
    paths = {}
    for tag, leg in stats["tags"].items():
        media, = leg["medias"]
        stream, = [item for item in media["streams"] if "RTCP" in item["flags"]]
        remote = stream["endpoint"]
        assert remote["family"] == stream["family"] == "IPv4"
        paths[tag] = (f'{remote["address"]}:{remote["port"]}', f'{stream["local address"]}:{stream["local port"]}')
    assert paths.keys() == {"from_tag", "to_tag"} and len(set(paths.values())) == 2
    return paths


def export(pcap, correlated, *, monologues=False):
    report = json.loads(correlated.read_text(encoding="utf-8"))
    assert sha256(pcap.read_bytes()).hexdigest() == report["capture_sha256"]
    assert report["remaining_ng_sessions"] == 0 and len(report["calls"]) == 2
    exchanges = wire["ng_exchanges"](pcap)
    timestamps = {
        int(frame): int(Decimal(instant) * 1_000_000)
        for frame, instant in wire["fields"](pcap, "udp", "frame.number", "frame.time_epoch")
    }
    intervals = []
    for call in report["calls"]:
        rejected, answered = call["attempts"]
        assert rejected["sip"] == 503 and answered["sip"] == 200
        session = [
            row for row in exchanges if (identifier := row[1].get("call-id"))
            and sha256(identifier.encode()).hexdigest() == call["ng_id_sha256"]
        ]
        assert [row[1]["command"] for row in session] == ["offer", "delete", "offer", "answer", "query", "delete"]
        _, refusal, _, answer, query, delete = session
        start = call["ingress_answer_frame"]
        end, delete_request, delete_reply, final = delete
        assert refusal[2] == rejected["ng_delete_reply_frame"] < answer[2] < start
        assert start < query[0] < query[2] == call["ng_query_reply_frame"] < end
        assert delete_reply == answered["ng_delete_reply_frame"]
        assert answer[1]["via-branch"] == answered["ng_branch"]
        assert "via-branch" not in delete_request and delete_request["to-tag"] == answer[1]["to-tag"]
        assert final["result"] == query[3]["result"] == "ok" and "warning" not in final
        if monologues:
            path = answered["rtcp_monologues"]
            ids = path["ids"]
            for stats in (query[3], final):
                assert path["created"] == [stats["created"], stats["created_us"]]
                assert ids == {tag: leg["luminor_monologue_id"] for tag, leg in stats["tags"].items()}
            binding = {
                "session": call["ng_id_sha256"], "boot": call["call"]["generation"],
                "logical_call": call["call"]["logical_call"], "attempt": answered["attempt"],
                "ng_branch": answered["ng_branch"], "created_us": path["created"][0] * 1_000_000 + path["created"][1],
                "ingress": ids["from_tag"], "egress": ids["to_tag"],
                "start_us": timestamps[start], "end_us": timestamps[end],
            }
            if "generation" in path:
                binding["rtp_generation"] = path["generation"]
            if "epoch" in path:
                assert path["epoch"] == query[3]["luminor_rtcp_epoch"] == final["luminor_rtcp_epoch"]
                binding["rtp_epoch"] = path["epoch"]
            if "start_us" in path:
                receipt = answer[3]["luminor_rtcp_answer"]
                assert path["generation"] == receipt["generation"] == final["luminor_rtcp_generation"]
                assert path["start_us"] == receipt["observed_sec"] * 1_000_000 + receipt["observed_usec"]
                assert path["end_us"] == final["luminor_rtcp_closed_sec"] * 1_000_000 + final["luminor_rtcp_closed_usec"]
                assert timestamps[answer[0]] <= path["start_us"] <= timestamps[answer[2]]
                assert timestamps[end] <= path["end_us"] <= timestamps[delete_reply]
                binding.update(rtp_generation=path["generation"], start_us=path["start_us"], end_us=path["end_us"])
            intervals.append(binding)
            continue
        paths = rtcp_paths(query[3])
        assert paths == rtcp_paths(final)
        for tag, (remote, relay) in paths.items():
            assert remote.rsplit(":", 1)[0] == answered["legs"][tag]["endpoint"]
            intervals.append({
                **call["call"], "attempt": answered["attempt"], "leg": "ingress" if tag == "from_tag" else "egress",
                "capture_id": 271, "session": call["ng_id_sha256"], "source": remote, "relay": relay,
                "start_us": timestamps[start], "end_us": timestamps[end],
            })
    assert len(intervals) == (2 if monologues else 4)
    print(json.dumps(intervals, sort_keys=True, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path)
    parser.add_argument("correlation", type=Path)
    parser.add_argument("--monologues", action="store_true", help="export witnessed monologue bindings for the v2 replay")
    args = parser.parse_args()
    export(args.pcap, args.correlation, monologues=args.monologues)
