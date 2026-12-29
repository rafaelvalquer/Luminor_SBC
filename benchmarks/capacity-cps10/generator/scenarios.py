"""Cenários SIPp 3.7.3 e especificações dos modos da campanha CAPS 10."""
from __future__ import annotations

from pathlib import Path

MODES = {
    "bridge": {
        "uac_codec": "PCMA", "uas_codec": "PCMA", "ng_port": 2223,
        "rc2_engine": None, "relay_policy": "bridge",
    },
    "passthrough_g711": {
        "uac_codec": "PCMU", "uas_codec": "PCMU", "ng_port": 2223,
        "rc2_engine": None, "relay_policy": "bridge",
    },
    "passthrough_g729": {
        "uac_codec": "G729", "uas_codec": "G729", "ng_port": 2223,
        "rc2_engine": None, "relay_policy": "bridge",
    },
    "standard": {
        "uac_codec": "PCMA", "uas_codec": "G729", "ng_port": 22230,
        "rc2_engine": "reference", "relay_policy": "PCMA_to_G729",
    },
    "luminor": {
        "uac_codec": "PCMA", "uas_codec": "G729", "ng_port": 22231,
        "rc2_engine": "optimized", "relay_policy": "PCMA_to_G729",
    },
}
ALIASES = {
    "transcoding_standard": "standard",
    "transcoding_padrao": "standard",
    "transcoding_luminor": "luminor",
    "luminor_engine": "luminor",
    "pass_through_g711": "passthrough_g711",
    "pass_through_g729": "passthrough_g729",
}
CODEC_PROFILE = {
    "PCMA": {"pt": 8, "extension": "alaw", "suffix": "alaw", "rtpmap": "PCMA/8000"},
    "PCMU": {"pt": 0, "extension": "mulaw", "suffix": "mulaw", "rtpmap": "PCMU/8000"},
    "G729": {"pt": 18, "extension": "g729", "suffix": "g729", "rtpmap": "G729/8000"},
}
def transcode_input_timestamp(timestamp: int, *, forward: bool, ingress: bool) -> int:
    """Projeta o timestamp no eixo de ingresso do P4 RC.2 PCMA ↔ G.729."""
    # Os três recortes do Standard conciliaram o mesmo SSRC/seq com +80 ticks
    # no egresso G.729. O sentido G.729 → PCMA preservou o timestamp de entrada.
    return (timestamp - 80) % (1 << 32) if forward and not ingress else timestamp


P4_CODEC_BY_MODE = {"bridge": "PCMA", "passthrough_g711": "PCMU", "passthrough_g729": "G729"}
RC2_ELF_SHA256 = {
    "reference": "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d",
    "optimized": "0e681d9805e787a8976a9b655225dad75c410800b07ee747fdb1ef0e9db4b33b",
}
RTP_20MS_BYTES = {"PCMA": 160, "PCMU": 160, "G729": 20}
UAC_IP = "192.168.56.10"
SBC_IP = "192.168.56.20"
UAS_IP = "192.168.56.30"
SIP_PORT = 5060


def canonical_mode(name: str) -> str:
    canonical = ALIASES.get(name, name)
    if canonical not in MODES:
        raise ValueError(f"modo desconhecido: {name}")
    return canonical


def sdp_lines(codec: str, ip_expr: str, port_expr: str) -> str:
    profile = CODEC_PROFILE[codec]
    lines = [
        "v=0",
        f"o=sipp 1 1 IN IP4 {ip_expr}",
        "s=Luminor CPS10",
        f"c=IN IP4 {ip_expr}",
        "t=0 0",
        f"m=audio {port_expr} RTP/AVP {profile['pt']}",
        f"a=rtpmap:{profile['pt']} {profile['rtpmap']}",
    ]
    if codec == "G729":
        lines.append(f"a=fmtp:{profile['pt']} annexb=no")
    lines += ["a=ptime:20", "a=sendrecv"]
    return "\r\n".join(lines)


def render_uac(codec: str, called_number: str = "7000") -> str:
    profile = CODEC_PROFILE[codec]
    sdp = sdp_lines(codec, "[media_ip]", "[rtpstream_audio_port]")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<scenario name="Luminor CPS10 UAC {codec}">
  <send retrans="500"><![CDATA[
INVITE sip:{called_number}@[remote_ip]:[remote_port] SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch=[branch]
From: <sip:6000@[local_ip]>;tag=uac-[call_number]
To: <sip:{called_number}@[remote_ip]>
Call-ID: [call_id]
CSeq: 1 INVITE
Contact: <sip:6000@[local_ip]:[local_port];transport=[transport]>
Max-Forwards: 70
Content-Type: application/sdp
Content-Length: [len]

{sdp}
  ]]></send>
  <recv response="100" optional="true"/>
  <recv response="200" rrs="true" timeout="15000"/>
  <send><![CDATA[
ACK [next_url] SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch=[branch]
From: <sip:6000@[local_ip]>;tag=uac-[call_number]
[last_To:]
Call-ID: [call_id]
CSeq: 1 ACK
Max-Forwards: 70
Content-Length: 0

  ]]></send>
  <nop><action><exec rtp_stream="uac.{profile['extension']},1,{profile['pt']},{profile['rtpmap']}"/></action></nop>
  <pause/>
  <send retrans="500"><![CDATA[
BYE [next_url] SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch=[branch]
From: <sip:6000@[local_ip]>;tag=uac-[call_number]
[last_To:]
Call-ID: [call_id]
CSeq: 2 BYE
Max-Forwards: 70
Content-Length: 0

  ]]></send>
  <recv response="200" timeout="10000"/>
</scenario>
"""


def render_uas(codec: str, call_timeout_ms: int) -> str:
    profile = CODEC_PROFILE[codec]
    sdp = sdp_lines(codec, "[media_ip]", "[rtpstream_audio_port]")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<scenario name="Luminor CPS10 UAS {codec}">
  <recv request="INVITE"/>
  <send retrans="500"><![CDATA[
SIP/2.0 200 OK
[last_Via:]
[last_From:]
[last_To:];tag=uas-[call_number]
[last_Call-ID:]
[last_CSeq:]
Contact: <sip:7000@[local_ip]:[local_port];transport=[transport]>
Content-Type: application/sdp
Content-Length: [len]

{sdp}
  ]]></send>
  <recv request="ACK" timeout="10000"/>
  <nop><action><exec rtp_stream="uas.{profile['extension']},1,{profile['pt']},{profile['rtpmap']}"/></action></nop>
  <recv request="ACK" optional="true" advance_state="false"/>
  <recv request="BYE" timeout="{call_timeout_ms}"/>
  <send><![CDATA[
SIP/2.0 200 OK
[last_Via:]
[last_From:]
[last_To:]
[last_Call-ID:]
[last_CSeq:]
Content-Length: 0

  ]]></send>
</scenario>
"""


def write_scenarios(directory: Path, mode: str, call_duration_s: float,
                    called_numbers: list[str] | None = None) -> dict[str, Path]:
    canonical = canonical_mode(mode)
    spec = MODES[canonical]
    directory.mkdir(parents=True, exist_ok=True)
    timeout_ms = int(round((call_duration_s + 60.0) * 1000))
    uas_text = render_uas(spec["uas_codec"], timeout_ms)
    if called_numbers:
        result: dict[str, Path] = {}
        for index, number in enumerate(called_numbers):
            uac = directory / f"uac_{index}.xml"
            uas = directory / f"uas_{index}.xml"
            uac.write_text(render_uac(spec["uac_codec"], number), encoding="utf-8", newline="\n")
            uas.write_text(uas_text, encoding="utf-8", newline="\n")
            result[f"uac_{index}"] = uac
            result[f"uas_{index}"] = uas
        return result
    uac = directory / "uac.xml"
    uas = directory / "uas.xml"
    uac.write_text(render_uac(spec["uac_codec"]), encoding="utf-8", newline="\n")
    uas.write_text(uas_text, encoding="utf-8", newline="\n")
    return {"uac": uac, "uas": uas}
