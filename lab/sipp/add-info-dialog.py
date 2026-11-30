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


def receive_info(digit, duration):
    return f"""  <recv request="INFO" timeout="4000">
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
    args = parser.parse_args()
    uac = args.directory / "p0-uac.xml"
    uas = args.directory / "p0-uas.xml"
    text = replace_once(uac.read_text(), '  <pause milliseconds="5500"/>',
                        UAC_INFO + receive_info(9, 240) + '  <pause milliseconds="4500"/>')
    text = replace_once(text, "CSeq: 2 BYE", "CSeq: 3 BYE")
    # The last received message on this endpoint is now a request in the reverse direction.
    text = replace_once(text, "[last_To:]\nCall-ID: [call_id]\nCSeq: 3 BYE",
                        "To: [$6]\nCall-ID: [call_id]\nCSeq: 3 BYE")
    text = replace_once(text, '  <recv response="200" rrs="true" timeout="10000"/>',
                        '''  <recv response="200" rrs="true" timeout="10000">
    <action>
      <ereg regexp="&lt;[^&gt;]+&gt;;tag=[^;[:space:]]+" search_in="hdr" header="To:" check_it="true" assign_to="6"/>
    </action>
  </recv>''')
    uac.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))
    text = replace_once(uas.read_text(), '  <recv request="INVITE"/>', UAS_INVITE)
    text = replace_once(text, '  <recv request="BYE" timeout="12000"/>',
                        receive_info(5, 120) + UAS_INFO + '  <recv request="BYE" timeout="12000"/>')
    uas.write_text(replace_once(text, "</scenario>", '  <Reference variables="4,5"/>\n</scenario>'))


if __name__ == "__main__":
    main()
