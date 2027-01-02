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


def audit_persistent(output):
    """Require a clean shutdown and identical CDR state across both boots."""
    boots = []
    fingerprints = ("sessions_sha256", "events_sha256", "milestones_sha256", "journal_sha256", "cursor_sha256")
    for cycle in (1, 2):
        directory = output / f"cycle-{cycle}"
        result = audit(directory, require_automatic=True)
        marker = "RC1_REBOOT_PERSISTENT="
        text = (directory / "serial.log").read_text(errors="replace")
        reports = [json.JSONDecoder().raw_decode(line.split(marker, 1)[1])[0]
                   for line in text.splitlines() if marker in line]
        if len(reports) != 1:
            raise ValueError("O console deve comprovar um checkpoint persistente por boot")
        report, = reports
        before = report["before"]
        after = report["after"]
        if (report["cycle"] != cycle or report.get("postgres_stopped_cleanly") is not True
                or report.get("journal_on_distinct_device") is not True):
            raise ValueError("O boot não comprovou volume separado e encerramento limpo do PostgreSQL")
        for phase, count in ((before, 2 + cycle), (after, 3 + cycle)):
            if (phase["counts"] != {"sessions": count, "events": count * 5, "milestones": count * 5}
                    or not re.fullmatch(r"[1-9][0-9]*", phase["cluster_system_identifier"])
                    or not all(re.fullmatch(r"[0-9a-f]{64}", phase[key]) for key in fingerprints)):
                raise ValueError("Checkpoint persistente inválido")
        if before["cluster_system_identifier"] != after["cluster_system_identifier"]:
            raise ValueError("O cluster PostgreSQL mudou dentro do mesmo boot")
        if result["media"]["postgres_after_canary"] != after["counts"]:
            raise ValueError("A prova SIP/CDR diverge do checkpoint persistente")
        boots.append({**result, "persistent": report})
    one, two = (boot["persistent"] for boot in boots)
    if one["boot_id"] == two["boot_id"] or one["after"] != two["before"]:
        raise ValueError("A segunda inicialização não retomou o mesmo journal, cursor e linhas CDR")
    return {"status": "PASS_PERSISTENT_POSTGRES_AFTER_HANDBACK", "boots": boots,
            "same_cluster_and_projection_across_reboot": True, "fixture_only": True}



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--require-media", action="store_true")
    parser.add_argument("--require-automatic", action="store_true")
    parser.add_argument("--require-persistent", action="store_true")
    args = parser.parse_args()
    if args.require_persistent:
        result = audit_persistent(args.output)
    else:
        result = audit(args.output, require_media=args.require_media, require_automatic=args.require_automatic)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
