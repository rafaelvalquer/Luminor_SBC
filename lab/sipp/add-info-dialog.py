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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--convert", choices=("negotiated", "unnegotiated"))
    mode.add_argument("--from-rtp", action="store_true")
    mode.add_argument("--mixed-info-leg", choices=("caller", "callee"))
    parser.add_argument("--retransmit", action="store_true")
    args = parser.parse_args()
    if args.retransmit and args.convert != "negotiated":
        parser.error("--retransmit requires --convert negotiated")
    uac = args.directory / "p0-uac.xml"
    uas = args.directory / "p0-uas.xml"
    if args.mixed_info_leg == "callee":
        text = replace_once(uas.read_text(), '  <recv request="INVITE"/>', UAS_INVITE)
        text = replace_once(text, '  <recv request="BYE" timeout="12000"/>',
                            '  <pause milliseconds="1000"/>\n' + UAS_INFO + receive_info(5, 120, 7000)
                            + '  <recv request="BYE" timeout="12000"/>')
        uas.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))
        return
    if args.mixed_info_leg == "caller":
        text = replace_once(uac.read_text(), '  <pause milliseconds="5500"/>',
                            UAC_INFO + receive_info(9, 240, 7000) + '  <pause milliseconds="1300"/>')
        text = replace_once(text, "[last_To:]\nCall-ID: [call_id]\nCSeq: 2 BYE",
                            "To: [$6]\nCall-ID: [call_id]\nCSeq: 3 BYE")
        text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>', initial_to_capture())
        uac.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))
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
