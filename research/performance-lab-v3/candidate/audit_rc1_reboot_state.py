"""Read the reboot proof from the systemd serial console."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


def audit(output, *, require_media=False, require_automatic=False):
    serial = (output / "serial.log").read_bytes()
    text = serial.decode("utf-8", errors="replace")
    if (output / "qemu.status").read_text().strip() != "0" or not re.search(
        r"reboot: Power down|Powering off", text
    ):
        raise ValueError("A VM não encerrou normalmente")
    marker = "RC1_REBOOT_STATE="
    # The serial console inserts prefixes and can append kernel messages to a line.
    reports = [json.JSONDecoder().raw_decode(line.split(marker, 1)[1])[0]
               for line in text.splitlines() if marker in line]
    if len(reports) != 1:
        raise ValueError("O console deve conter exatamente um resultado da nova inicialização")
    report = reports[0]
    if (report["status"] != "PASS_RETAINED_HANDBACK_STATE" or report["phase"] != "generic_committed"
            or not all(report.get(field) is True for field in (
                "boot_id_changed", "legacy_generation_link_resolved", "evidence_disk_read_only"))):
        raise ValueError("A nova inicialização não comprovou o estado persistido")
    result = {
        **report,
        "serial_sha256": sha256(serial).hexdigest(),
        "qemu_exit_code": 0,
        "guest_module_service_failed": "systemd-modules-load.service: Failed with result" in text,
    }

    if require_media or require_automatic:
        marker = "RC1_REBOOT_MEDIA="
        media, = [json.JSONDecoder().raw_decode(line.split(marker, 1)[1])[0]
                  for line in text.splitlines() if marker in line]
        if (media["status"] != "PASS_GENERIC_SIP_RTP_AFTER_REBOOT"
                or media["sip_dialogues"] != 1 or media["rtp_packets"] != [8, 8]
                or media["session_residual"] != 0):
            raise ValueError("O canário SIP/RTP ou a drenagem pós-reboot falhou")
        if require_automatic:
            sip_started = media.get("sip_active_enter_monotonic_us", 0)
            media_started = media.get("media_active_enter_monotonic_us", 0)
            check_started = media.get("check_exec_start_monotonic_us", 0)
            if (media.get("automatic_sip_media_start") is not True
                    or not 0 < media_started <= sip_started <= check_started):
                raise ValueError("As units de mídia e sinalização não comprovaram partida automática")
        result.update(post_reboot_sip_rtp_exercised=True, media=media)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--require-media", action="store_true")
    parser.add_argument("--require-automatic", action="store_true")
    args = parser.parse_args()
    print(json.dumps(audit(args.output, require_media=args.require_media,
                           require_automatic=args.require_automatic), sort_keys=True))


if __name__ == "__main__":
    main()
