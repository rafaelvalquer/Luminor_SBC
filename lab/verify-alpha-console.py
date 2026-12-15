#!/usr/bin/env python3
"""Check the persistent lab console while holding the Lightsail suite lock."""

import argparse
from datetime import datetime, timedelta, timezone
import json
import re
import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler
from urllib.parse import urlencode

HOST = "http://127.0.0.1:8080"
NETWORK = "/api/v1/network/interfaces"
VERSIONS = "/api/v1/config/versions"
SIP_METRICS = "/api/v1/sip/metrics"
COLLECTION_METRICS = "/api/v1/system/collection/metrics"
PASSWORD_FILE = Path("/etc/luminor/sbc/alpha/initial-admin-password")
CURRENT = Path("/opt/luminor/sbc/alpha/current")
HTTP = build_opener(ProxyHandler({}))


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def request(path, expected, data=None, token=None, raw=False):
    headers = {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    if data is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(data).encode()
    query = Request(HOST + path, data=data, headers=headers)
    try:
        with HTTP.open(query, timeout=10) as response:
            status, body = response.status, response.read()
    except HTTPError as exc:
        status, body = exc.code, exc.read()
    print(f"{query.get_method()} {path}: HTTP {status}", flush=True)
    check(status == expected, f"Esperado HTTP {expected} em {path}")
    if raw:
        return body
    if body and status < 400:
        return json.loads(body)
    return None


def verify_comparison(token):
    revisions = request(VERSIONS, 200, token=token)
    check(len(revisions) >= 2, "A comparação exige duas revisões na primeira página")
    target = revisions[0]
    base = next((item for item in revisions[1:]
                 if item["opensips_sha256"] != target["opensips_sha256"]), None)
    check(base is not None, "A página não contém um par de artefatos distintos")
    path = f"{VERSIONS}/{target['id']}/compare?base={base['id']}"
    comparison = request(path, 200, token=token)
    for role, revision in (("base", base), ("target", target)):
        received = comparison[role]
        for field in ("id", "profile_sha256", "opensips_sha256"):
            check(received[field] == revision[field], "Identidade ou hash divergente na comparação")
    check(comparison["restart_required"] is True and comparison.get("first_changed_line", 0) > 0 and
          (comparison["removed"] or comparison["added"]), "A comparação não mostrou a alteração esperada")
    print(f"Comparação de #{base['id']} para #{target['id']}: linha {comparison['first_changed_line']}, "
          f"{len(comparison['removed'])} removidas, {len(comparison['added'])} adicionadas")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="admin")
    parser.add_argument("--password-stdin", action="store_true")
    parser.add_argument("--sip-exporter-offline", action="store_true",
                        help="check the SIP metrics route while its exporter is disabled")
    parser.add_argument("--collection-metrics", action="store_true",
                        help="check authorized Node Agent collection counters")
    parser.add_argument("--comparison-only", action="store_true",
                        help="compare existing revisions without creating a demonstration draft")
    parser.add_argument("--call-intelligence", action="store_true",
                        help="check the Call Intelligence search and routing admissions")
    args = parser.parse_args()
    if args.comparison_only and (args.sip_exporter_offline or args.collection_metrics):
        parser.error("--comparison-only cannot be combined with metrics checks")

    index = request("/", 200, raw=True)
    check(b"Luminor SBC" in index, "HTML do console ausente")
    asset = re.search(rb'src="(/assets/[^"]+\.js)"', index)
    check(asset is not None, "JavaScript compilado ausente do HTML")
    javascript = request(asset[1].decode(), 200, raw=True)
    check(javascript, "JavaScript compilado vazio")
    if args.comparison_only:
        check("Comparar revisões".encode() in javascript, "A comparação não está no frontend instalado")
    if args.call_intelligence:
        check("Consultar recusas do período".encode() in javascript, "O painel de recusas não está no frontend instalado")
        now = datetime.now(timezone.utc)
        interval = urlencode({"from": (now - timedelta(days=1)).isoformat(), "to": now.isoformat()})
        admissions = f"/api/v1/call-intelligence/routing-admissions?{interval}"
        request(admissions, 401)
    request(NETWORK, 401)
    if args.sip_exporter_offline:
        request(SIP_METRICS, 401)
    if args.collection_metrics:
        request(COLLECTION_METRICS, 401)

    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    elif PASSWORD_FILE.is_file():
        password = PASSWORD_FILE.read_text().rstrip("\r\n")
    else:
        raise SystemExit("Informe a senha por stdin com --password-stdin")
    login = request("/api/v1/auth/login", 200, {"username": args.username, "password": password})
    token = login["access_token"]
    try:
        if args.call_intelligence:
            report = request(admissions, 200, token=token)
            check(isinstance(report.get("decisions"), list) and isinstance(report.get("truncated"), bool),
                  "Resposta de recusas inválida")
            report = request(f"/api/v1/call-intelligence/calls?{interval}", 200, token=token)
            check(isinstance(report.get("calls"), list), "Resposta da busca de chamadas inválida")
            request("/api/v1/sip-traces", 200, token=token)
        if args.comparison_only:
            verify_comparison(token)
            return
        inventory = request(NETWORK, 200, token=token)
        loopback = next((item for item in inventory["interfaces"] if item["name"] == "lo"), {})
        check(any(address["address"] == "127.0.0.1" for address in loopback.get("addresses", ())),
              "Inventário de rede sem loopback IPv4")
        status = request("/api/v1/system/status", 200, token=token)
        print(f"Diagnóstico real das engines: healthy={status['healthy']}")
        if args.sip_exporter_offline:
            detail = json.loads(request(SIP_METRICS, 503, token=token, raw=True))
            check(detail == {"error": "SIP statistics unavailable"}, "Resposta SIP indisponível inesperada")
        if args.collection_metrics:
            sample = request(COLLECTION_METRICS, 200, token=token, raw=True)
            for source in (b"linux", b"media"):
                values = re.findall(rb'^luminor_sbc_collection_(attempts|failures)_total\{source="' +
                                    source + rb'"\} ([0-9]+)$', sample, re.MULTILINE)
                counts = {name: int(value) for name, value in values}
                check(len(values) == 2 and counts.keys() == {b"attempts", b"failures"} and
                      counts[b"failures"] <= counts[b"attempts"], "Contadores de coleta ausentes ou inválidos")
            if args.sip_exporter_offline:
                check(b'{source="sip"}' not in sample, "Contadores SIP presentes sem exportador ativo")

        version = CURRENT.joinpath("COMMIT").read_text().strip()[:12]
        description = f"Demonstração Alpha Lightsail ({version})"
        revisions = request(VERSIONS, 200, token=token)
        revision = next((item for item in revisions if item["description"] == description), None)
        if revision is None:
            profile = json.loads(CURRENT.joinpath("fixtures/p1-trunks.example.json").read_text())
            revision = request("/api/v1/config/drafts", 201, {"description": description, "profile": profile}, token)
        revision_id = revision["id"]
        stored = request(f"{VERSIONS}/{revision_id}", 200, token=token)
        check(stored["profile_sha256"] == revision["profile_sha256"], "Hash da revisão divergente")
        request("/api/v1/config/validate", 200, {"revision_id": revision_id}, token)
        simulation = request("/api/v1/routing/simulate", 200,
                             {"revision_id": revision_id, "inbound": "pbx", "number": "7000"}, token)
        selected = simulation["decision"]["selected"]
        check(simulation["revision_id"] == revision_id and selected["outbound"] == "operator_a",
              "Decisão do simulador divergente")
        print(f"Revisão {revision_id}: pbx → operator_a para 7000")
    finally:
        request("/api/v1/auth/logout", 204, {}, token)
        request(NETWORK, 401, token=token)
        if args.call_intelligence:
            request(admissions, 401, token=token)
        if args.sip_exporter_offline:
            request(SIP_METRICS, 401, token=token)
        if args.collection_metrics:
            request(COLLECTION_METRICS, 401, token=token)


if __name__ == "__main__":
    main()
