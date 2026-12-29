"""Seals the experimental G.729 media layout together with its OpenSIPS artifact."""
import hashlib
import json
import re
from dataclasses import asdict

from capacity_config import RC1_EXPANDED_POOLS, capacity_layout


MARKER = b"# luminor-requires: rc1-g729-lab-v1\n"
ENGINE_INPUTS = ("compile_trunks", "g729_encoder_lib", "opensips", "rtpengine")


def digest_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def seal_revision(profile: bytes, base: bytes, cpus: list[int], hashes: dict[str, str],
                  *, cdr_nice: int, admission_cfgutils_sha256: str | None = None,
                  media_instances: int = 4, capacity_calls: int = 1500) -> tuple[bytes, bytes]:
    """Return the rendered draft and a canonical manifest. Never start a daemon here."""
    if cdr_nice not in (0, 5):
        raise ValueError("prioridade do spool fora das opções verificadas para a RC.1")
    if type(capacity_calls) is not int:
        raise ValueError("capacidade da revisão RC.1 deve ser inteira")
    if any(not re.fullmatch(r"[0-9a-f]{64}", hashes.get(key, "")) for key in ENGINE_INPUTS):
        raise ValueError("hash de componente da RC.1 ausente ou inválido")
    if MARKER in base:
        raise ValueError("o ponto de partida deve ser o OpenSIPS antes do renderizador RC.1")
    if media_instances != 4 and (media_instances != 1 or admission_cfgutils_sha256 is None):
        raise ValueError("o controle 1×4 da RC.1 exige admissão fechada no arranque")
    if capacity_calls != 1500 and (capacity_calls not in RC1_EXPANDED_POOLS or media_instances != 4
                                   or cdr_nice != 5 or admission_cfgutils_sha256 is None):
        raise ValueError("o selo da capacidade expandida exige 4×1, admissão fechada e spool em nice 5")
    layout = capacity_layout(cpus, media_instances, capacity_calls, shards=4, rc1_ports=True)
    artifact = MARKER + layout.render(base.decode("utf-8")).encode("utf-8")
    manifest = {
        "schema": "luminor-rc1-g729-lab-v1",
        "profile_sha256": digest_bytes(profile),
        "base_opensips_sha256": digest_bytes(base),
        "opensips_sha256": digest_bytes(artifact),
        "inputs_sha256": {key: hashes[key] for key in ENGINE_INPUTS},
        "media": {
            "codec": "G729",
            "kernel_table": -1,
            "ng_address": "127.0.0.1",
            "cdr_nice": cdr_nice,
            "trunk_sets": layout.trunk_sets,
            "daemons": [asdict(daemon) for daemon in layout.daemons],
        },
    }
    if capacity_calls in RC1_EXPANDED_POOLS:
        manifest["media"]["capacity_calls"] = capacity_calls
    if admission_cfgutils_sha256 is not None:
        if not re.fullmatch(r"[0-9a-f]{64}", admission_cfgutils_sha256):
            raise ValueError("hash do cfgutils da revisão RC.1 inválido")
        from rc1_admission import render_closed

        artifact = render_closed(artifact, before_cdr_overlay=True)
        manifest["opensips_sha256"] = digest_bytes(artifact)
        manifest["admission"] = {"initial_state": "closed", "cfgutils_sha256": admission_cfgutils_sha256}
    return artifact, (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def verify_revision(profile: bytes, base: bytes, artifact: bytes, manifest: bytes,
                    expected_sha256: str, cpus: list[int], hashes: dict[str, str], *,
                    cdr_nice: int, admission_cfgutils_sha256: str | None = None,
                    media_instances: int = 4, capacity_calls: int = 1500) -> None:
    """Rebuild the pair using trusted inputs and compare against an external manifest hash."""
    if digest_bytes(manifest) != expected_sha256:
        raise ValueError("hash do manifesto RC.1 divergente da referência")
    expected_artifact, expected_manifest = seal_revision(
        profile, base, cpus, hashes, cdr_nice=cdr_nice, admission_cfgutils_sha256=admission_cfgutils_sha256,
        media_instances=media_instances, capacity_calls=capacity_calls
    )
    if artifact != expected_artifact or manifest != expected_manifest:
        raise ValueError("artefato ou topologia RC.1 diverge do plano reproduzido")

def verify_effective_config(sealed: bytes, effective: bytes) -> None:
    """The laboratory CDR overlay may change other lines, but must preserve the media route."""
    tokens = (b'"rtpengine_sock"', b"$var(p4_set)", b"$b2b_logic.ctx(p4_set)",
              b"$var(ingress_trunk)", b"rtp_relay_engage(")
    def media_routes(config: bytes) -> list[bytes]:
        return [line for line in config.splitlines() if any(token in line for token in tokens)]

    if not effective.startswith(MARKER) or media_routes(sealed) != media_routes(effective):
        raise ValueError("a configuração efetiva modificou o roteamento de mídia RC.1")
    from rc1_admission import VARIABLE, verify_closed_config

    if VARIABLE.encode() in sealed:
        verify_closed_config(effective)
