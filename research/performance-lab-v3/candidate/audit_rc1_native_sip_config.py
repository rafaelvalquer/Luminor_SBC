"""Compara a configuração SIP instalada com o controle G.729 c1640."""
import argparse
import hashlib
import json
from pathlib import Path
import re


# Restringe a equivalência às diferenças conhecidas entre as duas fixtures.
PATHS = {
    "control": (
        "/runtime/modules/",
        "/scratch/mi_datagram.so",
        r"/tmp/p4-services-[a-z0-9]+/sip/server\.sock",
        r"/tmp/p4-services-[a-z0-9]+/evi/events\.sock",
        r"/tmp/p4-services-[a-z0-9]+/journal/cdr\.log",
        "fixture-node",
    ),
    "installed": (
        "/opt/luminor-rc1/runtime/modules/",
        "/opt/luminor-rc1/runtime/mi_datagram.so",
        r"/run/luminor-rc1-lab-sip/server\.sock",
        r"/run/luminor-rc1-cdr-evi/events\.sock",
        r"/proof/cdr/calls\.log",
        "rc1-systemd-lab",
    ),
}


def normalize(payload, role, sealed):
    module_path, mi_module, mi_socket, evi_socket, journal, node = PATHS[role]
    expected = [(rf'^mpath="{re.escape(module_path)}"$', 'mpath="<MODULES>"')]
    if not sealed:
        expected += [
            (rf'^loadmodule "{re.escape(mi_module)}"$', 'loadmodule "<MI_MODULE>"'),
            (rf'^(modparam\("mi_datagram", "socket_name", "){mi_socket}("\))$',
             r'\g<1><MI_SOCKET>\g<2>'),
            (r'^(    pv_printf\(\$var\(cdr_seed\), ")[0-9a-f]{32}(:\$var\(cdr_sec\):\$var\(cdr_usec\):\$pp"\);)$',
             r'\g<1><CDR_BOOT>\g<2>'),
            (rf'^(    subscribe_event\("E_LUMINOR_P7_CDR", "unix:){evi_socket}("\);)$',
             r'\g<1><CDR_EVI>\g<2>'),
            (rf'^(    subscribe_event\("E_LUMINOR_CDR_JOURNAL", "flatstore:){journal}("\);)$',
             r'\g<1><CDR_JOURNAL>\g<2>'),
            (rf'^(    \$avp\(cdr_value\) = "){re.escape(node)}(";)$', r'\g<1><CDR_NODE>\g<2>'),
            (rf'^(    pv_printf\(\$avp\(cdr_row\), "){re.escape(node)}(\|[^\n]*)$',
             r'\g<1><CDR_NODE>\g<2>'),
        ]
    text = payload.decode("utf-8")
    for expression, replacement in expected:
        text, changed = re.subn(expression, replacement, text, flags=re.MULTILINE)
        if changed != 1:
            raise ValueError(f"{role}: campo esperado ausente ou duplicado: {expression}")
    return text.encode("utf-8")


def comparison(control, installed, sealed):
    raw_control = control.read_bytes()
    raw_installed = installed.read_bytes()
    left = normalize(raw_control, "control", sealed)
    right = normalize(raw_installed, "installed", sealed)
    if left != right:
        raise ValueError(f"{control.name}: divergência fora dos campos de operação permitidos")
    return {
        "control_sha256": hashlib.sha256(raw_control).hexdigest(),
        "installed_sha256": hashlib.sha256(raw_installed).hexdigest(),
        "normalized_sha256": hashlib.sha256(left).hexdigest(),
        "normalized_fields": 1 if sealed else 8,
        "identical_after_normalization": True,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control_dir", type=Path)
    parser.add_argument("installed_generation", type=Path)
    args = parser.parse_args()
    try:
        result = {"status": "PASS_RC1_SIP_CONFIG_PARITY"}
        for filename in ("opensips.rc1.cfg", "opensips.cfg"):
            result[filename] = comparison(
                args.control_dir / filename,
                args.installed_generation / filename,
                sealed=filename == "opensips.rc1.cfg",
            )
    except (OSError, ValueError) as error:
        parser.exit(1, f"Comparação SIP recusada: {error}\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
