"""Read the reboot proof from the systemd serial console."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re


def audit(output):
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
    return {
        **report,
        "serial_sha256": sha256(serial).hexdigest(),
        "qemu_exit_code": 0,
        "guest_module_service_failed": "systemd-modules-load.service: Failed with result" in text,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    print(json.dumps(audit(parser.parse_args().output), sort_keys=True))


if __name__ == "__main__":
    main()
