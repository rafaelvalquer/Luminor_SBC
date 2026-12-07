"""Extend the PCMA SIPp fixtures with two in-dialog DTMF INFO requests."""

import argparse
from pathlib import Path


UAC_INFO = """  <pause milliseconds="1000"/>
  <send retrans="500"><![CDATA[
INFO [next_url] SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch=[branch]
From: <sip:6000@[local_ip]>;tag=uac-[call_number]
[last_To:]
Call-ID: [call_id]
CSeq: 2 INFO
Max-Forwards: 70
Content-Type: application/dtmf-relay
Content-Length: [len]

Signal=5
Duration=120
  ]]></send>
  <recv response="200" timeout="4000"/>
"""

UAS_INFO = """  <send retrans="500"><![CDATA[
INFO [$3] SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch=[branch]
From: [$2];tag=uas-[call_number]
To: [$1]
Call-ID: [call_id]
CSeq: 10 INFO
Max-Forwards: 70
Content-Type: application/dtmf-relay
Content-Length: [len]

Signal=9
Duration=240
  ]]></send>
  <recv response="200" timeout="4000"/>
"""

UAS_INVITE = """  <recv request="INVITE">
    <action>
      <ereg regexp="&lt;[^&gt;]+&gt;;tag=[^;[:space:]]+" search_in="hdr" header="From:" check_it="true" assign_to="1"/>
      <ereg regexp="&lt;[^&gt;]+&gt;" search_in="hdr" header="To:" check_it="true" assign_to="2"/>
      <ereg regexp="sip:[^&gt;[:space:]]+" search_in="hdr" header="Contact:" check_it="true" assign_to="3"/>
    </action>
  </recv>"""


def receive_info(digit, duration, timeout=4000):
    return f"""  <recv request="INFO" timeout="{timeout}">
    <action>
      <ereg regexp="application/dtmf-relay" search_in="hdr" header="Content-Type:" check_it="true" assign_to="4"/>
      <ereg regexp="Signal={digit}[[:space:]]+Duration={duration}[[:space:]]*$" search_in="body" check_it="true" assign_to="5"/>
    </action>
  </recv>
  <send><![CDATA[
SIP/2.0 200 OK
[last_Via:]
[last_From:]
[last_To:]
[last_Call-ID:]
[last_CSeq:]
Content-Length: 0

  ]]></send>
"""


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f"unexpected SIPp fixture anchor {old!r}")
    return text.replace(old, new, 1)


def add_reinvite(uac, uas, info_leg, initiator):
    caller = uac.read_text()
    callee = uas.read_text()
    if info_leg == "callee":
        caller = replace_once(caller, '  <recv response="200" rrs="true" timeout="10000"/>', initial_to_capture())
        caller = replace_once(caller, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 BYE",
                              "To: [$6]\nCall-ID: [call_id]\nCSeq: 2 BYE")
    else:
        caller = replace_once(caller, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 INFO",
                              "To: [$6]\nCall-ID: [call_id]\nCSeq: 2 INFO")
    if initiator == "caller":
        caller = replace_once(caller, "CSeq: 3 BYE", "CSeq: 5 BYE") if info_leg == "caller" else (
            replace_once(caller, "CSeq: 2 BYE", "CSeq: 4 BYE")
        )
        if info_leg == "caller":
            caller = replace_once(caller, "CSeq: 2 INFO", "CSeq: 4 INFO")
    elif info_leg == "caller":
        callee = replace_once(callee, '  <recv request="INVITE"/>', UAS_INVITE)

    for file, text, leg, ip_user, old_port in (
        (uac, caller, "caller", 6000, 25000),
        (uas, callee, "callee", 7000, 26000),
    ):
        start = text.index("v=0\n")
        end = text.index("  ]]></send>", start)
        original_sdp = text[start:end]
        next_sdp = replace_once(original_sdp, "o=sipp 1 1", "o=sipp 1 2")
        old_sdp = original_sdp.replace("[rtpstream_audio_port]", str(old_port)).replace("[media_port]", str(old_port))
        text = replace_once(text, original_sdp, old_sdp)
        contact = f"Contact: <sip:{ip_user}@[local_ip]:[local_port];transport=[transport]>"
        if leg == initiator:
            rejected_sdp = next_sdp.replace("[rtpstream_audio_port]", "27000").replace("[media_port]", "27000")
            if leg == info_leg:
                rejected_sdp = replace_once(rejected_sdp, "RTP/AVP 8\n", "RTP/AVP 8 101\na=rtpmap:101 telephone-event/8000\n")
            else:
                rejected_sdp = "\n".join(line.split(" RTP/AVP ")[0] + " RTP/AVP 8" if line.startswith("m=audio ")
                                         else line for line in rejected_sdp.split("\n")
                                         if "telephone-event" not in line and not line.startswith("a=fmtp:"))
            seq = 3 if leg == "caller" else 9
            transition = ('  <pause milliseconds="250"/>\n' +
                          send_reinvite(leg, contact, rejected_sdp, seq - 1, 488) +
                          send_reinvite(leg, contact, next_sdp, seq, 200))
        else:
            transition = answer_reinvite(contact, next_sdp)
        media = text.index("  <nop><action><exec ")
        file.write_text(text[:media] + transition + text[media:])


def send_reinvite(leg, contact, sdp, seq, status):
    if leg == "caller":
        destination = "[next_url]"
        dialog_headers = "From: <sip:6000@[local_ip]>;tag=uac-[call_number]\nTo: [$6]"
    else:
        destination = "[$3]"
        dialog_headers = "From: [$2];tag=uas-[call_number]\nTo: [$1]"
    branch = "[branch]" if status == 200 else "z9hG4bK-rejected-[call_number]"
    return f"""  <send retrans="500"><![CDATA[
INVITE {destination} SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch={branch}
{dialog_headers}
Call-ID: [call_id]
CSeq: {seq} INVITE
{contact}
Max-Forwards: 70
Content-Type: application/sdp
Content-Length: [len]

{sdp}  ]]></send>
  <recv response="100" optional="true"/>
  <recv response="{status}" timeout="5000"/>
  <send><![CDATA[
ACK {destination} SIP/2.0
Via: SIP/2.0/[transport] [local_ip]:[local_port];branch={branch}
{dialog_headers}
Call-ID: [call_id]
CSeq: {seq} ACK
Max-Forwards: 70
Content-Length: 0

  ]]></send>
"""


def answer_reinvite(contact, sdp, timeout=5000):
    return f"""  <recv request="INVITE" timeout="{timeout}"/>
  <send retrans="500"><![CDATA[
SIP/2.0 200 OK
[last_Via:]
[last_From:]
[last_To:]
[last_Call-ID:]
[last_CSeq:]
{contact}
Content-Type: application/sdp
Content-Length: [len]

{sdp}  ]]></send>
  <recv request="ACK" timeout="5000"/>
"""


def withdraw_telephone_event(uac, uas, initiator):
    for file, leg, user in ((uac, "caller", 6000), (uas, "callee", 7000)):
        text = file.read_text()
        start = text.index("v=0\n")
        end = text.index("  ]]></send>", start)
        sdp = replace_once(text[start:end], "o=sipp 1 1", "o=sipp 1 2")
        sdp = "\n".join(line.split(" RTP/AVP ")[0] + " RTP/AVP 8" if line.startswith("m=audio ")
                        else line for line in sdp.split("\n")
                        if not line.startswith(("a=rtpmap:101 ", "a=fmtp:101 ")))
        contact = f"Contact: <sip:{user}@[local_ip]:[local_port];transport=[transport]>"
        peer = "uac" if leg == "caller" else "uas"
        if leg == "caller":
            text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>', initial_to_capture())
            bye_seq = 3 if initiator == "caller" else 2
            text = replace_once(text, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 BYE",
                                f"To: [$6]\nCall-ID: [call_id]\nCSeq: {bye_seq} BYE")
            # Keep the call active while the runner collects the second kernel snapshot.
            text = replace_once(text, '  <pause milliseconds="5500"/>', '  <pause milliseconds="9000"/>')
        elif leg == initiator:
            text = replace_once(text, '  <recv request="INVITE"/>', UAS_INVITE)
        if leg == initiator:
            seq = 2 if leg == "caller" else 9
            # Leave a stable media interval for the first kernel snapshot.
            transition = '  <pause milliseconds="7500"/>\n' + send_reinvite(leg, contact, sdp, seq, 200)
        else:
            transition = answer_reinvite(contact, sdp, timeout=12000)
        playback = f'  <nop><action><exec play_pcap_audio="{peer}-rtp.pcap"/></action></nop>\n'
        next_playback = playback.replace("-rtp.pcap", "-rtp-after.pcap")
        text = replace_once(text, playback, playback + transition + '  <pause milliseconds="150"/>\n' + next_playback)
        file.write_text(text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--convert", choices=("negotiated", "unnegotiated"))
    mode.add_argument("--from-rtp", action="store_true")
    mode.add_argument("--mixed-info-leg", choices=("caller", "callee"))
    mode.add_argument("--withdraw-telephone-event", action="store_true")
    parser.add_argument("--retransmit", action="store_true")
    parser.add_argument("--reinvite-from", choices=("caller", "callee"))
    args = parser.parse_args()
    if args.retransmit and args.convert != "negotiated":
        parser.error("--retransmit requires --convert negotiated")
    if args.reinvite_from and not (args.mixed_info_leg or args.withdraw_telephone_event):
        parser.error("--reinvite-from requires --mixed-info-leg or --withdraw-telephone-event")
    uac = args.directory / "p0-uac.xml"
    uas = args.directory / "p0-uas.xml"
    if args.withdraw_telephone_event:
        withdraw_telephone_event(uac, uas, args.reinvite_from or "caller")
        return
    if args.mixed_info_leg == "callee":
        text = replace_once(uas.read_text(), '  <recv request="INVITE"/>', UAS_INVITE)
        text = replace_once(text, '  <recv request="BYE" timeout="12000"/>',
                            '  <pause milliseconds="1000"/>\n' + UAS_INFO + receive_info(5, 120, 7000)
                            + '  <recv request="BYE" timeout="12000"/>')
        uas.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))
        if args.reinvite_from:
            add_reinvite(uac, uas, args.mixed_info_leg, args.reinvite_from)
        return
    if args.mixed_info_leg == "caller":
        text = replace_once(uac.read_text(), '  <pause milliseconds="5500"/>',
                            UAC_INFO + receive_info(9, 240, 7000) + '  <pause milliseconds="1300"/>')
        text = replace_once(text, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 BYE",
                            "To: [$6]\nCall-ID: [call_id]\nCSeq: 3 BYE")
        text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>', initial_to_capture())
        uac.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))
        if args.reinvite_from:
            add_reinvite(uac, uas, args.mixed_info_leg, args.reinvite_from)
        return
    if args.from_rtp:
        references = '  <Reference variables="4,5"/>\n</scenario>'
        text = replace_once(uac.read_text(), '  <pause milliseconds="5500"/>',
                            receive_info(9, 240, 7000) + '  <pause milliseconds="1300"/>')
        # The INFO's From identifies the remote leg after receiving that request.
        text = replace_once(text, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 BYE",
                            "To: [$6]\nCall-ID: [call_id]\nCSeq: 2 BYE")
        text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>',
                            initial_to_capture())
        uac.write_text(replace_once(text, "</scenario>", references))
        text = replace_once(uas.read_text(), '  <recv request="BYE" timeout="12000"/>',
                            receive_info(5, 120, 7000) + '  <recv request="BYE" timeout="12000"/>')
        uas.write_text(replace_once(text, "</scenario>", references))
        return
    inbound = "" if args.convert else receive_info(9, 240)
    outbound = '  <pause milliseconds="1800"/>\n' if args.convert else receive_info(5, 120)
    uac_info, uas_info = UAC_INFO, UAS_INFO
    bye_cseq = 3
    if args.convert == "unnegotiated":
        uac_info = uac_info.replace('<recv response="200"', '<recv response="488"')
        uas_info = uas_info.replace('<recv response="200"', '<recv response="488"')
    elif args.convert == "negotiated":
        malformed = UAC_INFO.split("\n", 1)[1].replace("CSeq: 2 INFO", "CSeq: 3 INFO")
        malformed = malformed.replace("Duration=120", "Duration=5001")
        if args.retransmit:
            uac_info = uac_info.replace("[branch]", "z9hG4bK-info-[call_number]")
            duplicate = uac_info.split("\n", 1)[1]
            uac_info += duplicate.replace('<send retrans="500">', "<send>")
        uac_info += malformed.replace('<recv response="200"', '<recv response="400"')
        bye_cseq = 4
    text = replace_once(uac.read_text(), '  <pause milliseconds="5500"/>',
                        uac_info + inbound + '  <pause milliseconds="4500"/>')
    text = replace_once(text, "CSeq: 2 BYE", f"CSeq: {bye_cseq} BYE")
    # The last received message on this endpoint is now a request in the reverse direction.
    text = replace_once(text, f"[last_To:]\nCall-ID: [call_id]\nCSeq: {bye_cseq} BYE",
                        f"To: [$6]\nCall-ID: [call_id]\nCSeq: {bye_cseq} BYE")
    text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>', initial_to_capture())
    references = "</scenario>" if args.convert else '  <Reference variables="4,5"/>\n</scenario>'
    uac.write_text(replace_once(text, "</scenario>", references))
    text = replace_once(uas.read_text(), '  <recv request="INVITE"/>', UAS_INVITE)
    text = replace_once(text, '  <recv request="BYE" timeout="12000"/>',
                        outbound + uas_info + '  <recv request="BYE" timeout="12000"/>')
    uas.write_text(replace_once(text, "</scenario>", references))


def initial_to_capture():
    return '''  <recv response="200" rrs="true" timeout="10000">
    <action>
      <ereg regexp="&lt;[^&gt;]+&gt;;tag=[^;[:space:]]+" search_in="hdr" header="To:" check_it="true" assign_to="6"/>
    </action>
  </recv>'''


if __name__ == "__main__":
    main()
