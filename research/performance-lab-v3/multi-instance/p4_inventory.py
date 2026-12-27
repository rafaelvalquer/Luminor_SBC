"""Confronta os inventários administrativos com o inventário NG do ensaio P4."""

import http.client
import json
import re
import secrets
import socket
import subprocess
import time
from pathlib import Path


ENV = "LUMINOR_LAB_MEDIA_NG_SETS"
LIST_LIMIT = 64
HTTP_LIMIT = 128 * 1024
METRICS_LIMIT = 512 * 1024
SESSIONS_PATH = "/api/v1/media/sessions"
METRICS_PATH = "/api/v1/media/metrics"
HEALTH_PATH = "/api/v1/media/health"


class StaleMetrics(ValueError):
    """A amostra pode pertencer a uma janela anterior do cache do Node Agent."""


def wait_metrics(probe, timeout=7):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return probe()
        except StaleMetrics:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            time.sleep(min(0.25, remaining))


def validate_management_credentials(credentials, arm):
    fixture = Path("/shared")
    if (credentials != fixture / arm or not (fixture / "ready").is_file()
            or not (fixture / "socket" / ".s.PGSQL.5432").is_socket()):
        raise ValueError("credenciais fora da fixture PostgreSQL descartável do P4")
    for name in ("db-url", "totp-key", "password"):
        file = credentials / name
        if file.resolve() != file or not file.is_file() or file.stat().st_mode & 0o077:
            raise ValueError(f"arquivo de fixture inválido: {name}")
    if not re.fullmatch(rf"host=/shared/socket dbname=luminor_p4_{re.escape(arm)} "
                        r"user=luminor_p4_api password=[0-9a-f]{48} sslmode=disable\s*",
                        (credentials / "db-url").read_text()):
        raise ValueError("DSN fora da fixture PostgreSQL descartável do P4")


def verify_inventory(payload, layout, expected, source="CLI"):
    """Verifica a partição da lista de sessões pela ordem dos sets do layout."""
    if set(expected) != {daemon.ng_port for daemon in layout}:
        raise ValueError("inventário NG de referência não cobre todas as portas P4")
    if not isinstance(payload, dict) or payload.get("limit_reached") is not False:
        raise ValueError(f"inventário do {source} ausente ou truncado")
    calls, instances = payload.get("calls"), payload.get("instances")
    if (not isinstance(calls, list) or any(not isinstance(item, str) for item in calls)
            or len(calls) != sum(map(len, expected.values()))
            or type(payload.get("limit")) is not int or payload["limit"] != LIST_LIMIT * len(layout)
            or not isinstance(instances, list) or len(instances) != len(layout)):
        raise ValueError(f"inventário do {source} não cobre a cardinalidade e os sets P4")

    offset = 0
    for daemon, instance in zip(layout, instances, strict=True):
        call_ids = expected[daemon.ng_port]
        if (not isinstance(instance, dict) or instance.get("limit_reached") is not False
                or any(type(instance.get(key)) is not int for key in ("set_id", "offset", "count", "limit"))
                or instance["set_id"] != daemon.set_id or instance["limit"] != LIST_LIMIT
                or instance["offset"] != offset or instance["count"] != len(call_ids)
                or sorted(calls[offset:offset + len(call_ids)]) != sorted(call_ids)):
            raise ValueError(f"inventário do {source} diverge do NG no set {daemon.set_id}")
        offset += len(call_ids)


def verify_metrics(body, sessions):
    if not isinstance(body, str):
        raise ValueError("métricas RTPengine não vieram em texto Prometheus")

    def values(name, labels):
        metric = f"luminor_sbc_rtpengine_{name}"
        samples = {}
        for line in body.splitlines():
            if not re.match(rf"^{metric}(?=[{{\s]|$)", line):
                continue
            match = re.fullmatch(rf"{metric}{labels}\s+([0-9]+)", line)
            if match is None or match[1] in samples:
                raise ValueError(f"amostra inválida ou duplicada de {metric}")
            samples[match[1]] = int(match[2])
        return samples

    per_set_label = r'\{set_id="([0-9]+)"\}'
    actual = values("sessions_by_set", per_set_label)
    packets = values("relayed_packets_by_set_total", per_set_label)
    expected = {str(set_id): count for set_id, count in sessions.items()}
    if actual.keys() != expected.keys() or packets.keys() != expected.keys():
        raise ValueError("métricas RTPengine não cobrem todos os sets do inventário NG")
    if values("sessions", "()") != {"": sum(actual.values())}:
        raise ValueError("sessões agregadas RTPengine divergem da soma por set")
    if values("relayed_packets_total", "()"):
        raise ValueError("contador agregado legado presente no perfil RTPengine por set")
    if actual != expected:
        raise StaleMetrics("métricas RTPengine divergem do inventário NG por set")
    return {"sessions_by_set": actual, "relayed_packets_by_set": packets,
            "relayed_packets_sum": sum(packets.values())}


def verify_health(body, layout, unavailable=None):
    instances = body.get("instances") if isinstance(body, dict) else None
    if not isinstance(instances, list) or len(instances) != len(layout):
        raise ValueError("saúde RTPengine não cobre todos os sets")
    for daemon, instance in zip(layout, instances, strict=True):
        if (not isinstance(instance, dict) or type(instance.get("set_id")) is not int
                or instance["set_id"] != daemon.set_id
                or instance.get("reachable") is not (daemon.set_id != unavailable)):
            raise ValueError(f"saúde RTPengine inesperada no set {daemon.set_id}")


class AgentConnection(http.client.HTTPConnection):
    def __init__(self, socket_path):
        super().__init__("localhost", timeout=8)
        self.socket_path = socket_path

    def connect(self):
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.settimeout(self.timeout)
        self.sock.connect(str(self.socket_path))


class ManagementProbe:
    """Usa a autenticação real da API e registra somente evidência sem credenciais."""

    def __init__(self):
        self.token = None
        self.evidence = {}

    def request(self, method, path, payload=None, authenticated=True):
        headers = {}
        limit = METRICS_LIMIT if path == METRICS_PATH else HTTP_LIMIT
        if payload is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(payload)
        if authenticated and self.token is not None:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with ManagementConnection() as connection:
                connection.request(method, path, body=payload, headers=headers)
                with connection.getresponse() as response:
                    body = response.read(limit + 1)
                    if len(body) > limit:
                        raise ValueError("resposta da Management API excede o limite")
                    if body and path == METRICS_PATH and response.status == 200:
                        return response.status, body.decode("utf-8")
                    return response.status, json.loads(body) if body else None
        except (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"resposta inválida da Management API em {method} {path}") from exc

    def authenticate(self, credentials):
        paths = (SESSIONS_PATH, METRICS_PATH, HEALTH_PATH)

        def check_access(expected):
            results = {}
            for path in paths:
                status, _ = self.request("GET", path)
                if status != expected:
                    raise ValueError(f"{path} retornou HTTP {status} no controle de acesso (esperado {expected})")
                results[path] = status
            return results

        anonymous = check_access(401)
        password = (credentials / "password").read_text().strip()
        self.token = self.login({"username": "admin", "password": password})
        tokens = {}
        for role in ("viewer", "operator"):
            data = {"username": f"{role}-{secrets.token_hex(6)}", "password": secrets.token_urlsafe(32)}
            creation_status, _ = self.request("POST", "/api/v1/users", {**data, "role": role})
            if creation_status != 201:
                raise ValueError(f"criação do {role} retornou HTTP {creation_status}")
            tokens[role] = self.login(data)
        self.token = tokens["viewer"]
        forbidden = check_access(403)
        self.token = tokens["operator"]
        operator = check_access(200)
        self.evidence.update(anonymous=anonymous[SESSIONS_PATH], viewer=forbidden[SESSIONS_PATH],
                             operator=operator[SESSIONS_PATH], access_by_role={
                                 "anonymous": anonymous, "viewer": forbidden, "operator": operator,
                             })

    def login(self, credentials):
        status, body = self.request("POST", "/api/v1/auth/login", credentials, authenticated=False)
        if status == 429:
            # O limitador global do canário anuncia Retry-After: 1.
            time.sleep(1)
            status, body = self.request("POST", "/api/v1/auth/login", credentials, authenticated=False)
        if status != 200:
            raise ValueError(f"login {credentials['username']} retornou HTTP {status}")
        return body["access_token"]

    def unavailable(self, daemon, layout):
        status, body = self.request("GET", SESSIONS_PATH)
        if status != 503 or body != {"error": "media sessions unavailable"}:
            raise ValueError(f"inventário incompleto da Management API retornou HTTP {status}")
        def metrics_unavailable():
            status, body = self.request("GET", METRICS_PATH)
            if status == 200:
                raise StaleMetrics("métricas parciais da Management API continuaram em HTTP 200")
            if status != 503 or body != {"error": "media statistics unavailable"}:
                raise ValueError(f"resposta inesperada de métricas da Management API durante pausa: HTTP {status}")
            return {"status": status, "body": body}

        metrics = wait_metrics(metrics_unavailable)
        health_status, health = self.request("GET", HEALTH_PATH)
        if health_status != 200:
            raise ValueError(f"saúde parcial da Management API retornou HTTP {health_status}")
        verify_health(health, layout, unavailable=daemon.set_id)
        self.evidence["unavailable"] = {
            "status": status, "set_id": daemon.set_id, "ng_port": daemon.ng_port,
            "metrics": metrics,
            "health": {"status": health_status, "body": health},
        }

    def finish(self):
        status, _ = self.request("POST", "/api/v1/auth/logout")
        revoked, _ = self.request("GET", "/api/v1/media/sessions")
        if status != 204 or revoked != 401:
            raise ValueError(f"logout e revogação retornaram HTTP {status} e {revoked}")
        self.evidence.update(logout=status, revoked=revoked)


class ManagementConnection(http.client.HTTPConnection):
    def __init__(self):
        super().__init__("127.0.0.1", port=8080, timeout=8)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


class InventoryProbe:
    def __init__(self, cli, layout, env, agent_socket=None):
        self.command = [str(cli), "--json", "media", "sessions"]
        self.layout = layout
        self.endpoints = [(daemon.set_id, daemon.ng_port) for daemon in layout]
        self.env = env
        self.agent_socket = agent_socket
        self.management = None
        self.ng_packets = None
        self.evidence = {"endpoints": self.endpoints, "snapshots": [], "unavailable": None}

    def configured_env(self, endpoints=None):
        if endpoints is None:
            endpoints = self.endpoints
        value = ",".join(f"{set_id}:{port}" for set_id, port in endpoints)
        return {**self.env, ENV: value}

    def query(self, endpoints):
        return subprocess.run(self.command, env=self.configured_env(endpoints), capture_output=True,
                              text=True, encoding="utf-8", timeout=8)

    def query_agent(self, phase):
        connection = AgentConnection(self.agent_socket)
        try:
            connection.request("GET", "/v1/media/sessions")
            with connection.getresponse() as response:
                if response.status != 200:
                    raise ValueError(f"consulta de inventário do Node Agent falhou em {phase}: HTTP {response.status}")
                body = response.read(HTTP_LIMIT + 1)
                if len(body) > HTTP_LIMIT:
                    raise ValueError(f"inventário HTTP do Node Agent excede {HTTP_LIMIT} bytes em {phase}")
                return {"status": response.status, "inventory": json.loads(body)}
        except (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"consulta de inventário do Node Agent falhou em {phase}: {exc}") from exc
        finally:
            connection.close()

    def check(self, phase, expected):
        result = self.query(self.endpoints)
        if result.returncode != 0:
            raise ValueError(f"consulta de inventário do CLI falhou em {phase}: {result.stderr.strip()}")
        payload = json.loads(result.stdout)
        verify_inventory(payload, self.layout, expected)
        evidence = {"phase": phase, "inventory": payload}
        if self.agent_socket is not None:
            agent = self.query_agent(phase)
            verify_inventory(agent["inventory"], self.layout, expected, source="Node Agent")
            evidence["agent"] = agent
        if self.management is not None:
            evidence["management"] = self.check_management(phase, expected)
        self.evidence["snapshots"].append(evidence)

    def check_management(self, phase, expected, *, recovering=False):
        status, body = self.management.request("GET", SESSIONS_PATH)
        if status != 200:
            raise ValueError(f"inventário da Management API falhou em {phase}: HTTP {status}")
        verify_inventory(body, self.layout, expected, source="Management API")
        sessions = {daemon.set_id: len(expected[daemon.ng_port]) for daemon in self.layout}
        # Só confronte valores absolutos em repouso, quando leituras sequenciais são comparáveis.
        ng_packets = self.ng_packets() if self.ng_packets is not None and not any(sessions.values()) else None

        def matching_metrics():
            status, body = self.management.request("GET", METRICS_PATH)
            if status == 503 and recovering:
                raise StaleMetrics("métricas da Management API ainda indisponíveis após recuperação NG")
            if status != 200:
                raise ValueError(f"métricas da Management API falharam em {phase}: HTTP {status}")
            metrics = verify_metrics(body, sessions)
            if ng_packets is not None:
                if metrics["relayed_packets_by_set"] != ng_packets:
                    raise StaleMetrics(f"contadores da Management API divergem do NG em {phase}")
                metrics["ng_relayed_packets_by_set"] = ng_packets
            return {"status": status, "body": body, **metrics}

        metrics = wait_metrics(matching_metrics)
        health_status, health = self.management.request("GET", HEALTH_PATH)
        if health_status != 200:
            raise ValueError(f"saúde da Management API falhou em {phase}: HTTP {health_status}")
        verify_health(health, self.layout)
        return {"status": status, "inventory": body,
                "metrics": metrics,
                "health": {"status": health_status, "body": health}}

    def record_packet_deltas(self):
        first = self.evidence["snapshots"][0]["management"]["metrics"]["ng_relayed_packets_by_set"]
        last = self.evidence["snapshots"][-1]["management"]["metrics"]["ng_relayed_packets_by_set"]
        deltas = {set_id: last[set_id] - first[set_id] for set_id in first}
        if any(delta < 0 for delta in deltas.values()):
            raise ValueError("contador de pacotes RTPengine regrediu no ciclo de vida")
        self.management.evidence["relayed_packets_delta_by_set"] = deltas

    def check_unavailable(self):
        if len(self.endpoints) < 2:
            return
        missing_set = self.endpoints[1][0]
        # Reserve a port that accepts datagrams but cannot reply to NG in this namespace.
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
            sink.bind(("127.0.0.1", 0))
            missing_port = sink.getsockname()[1]
            endpoints = self.endpoints.copy()
            endpoints[1] = missing_set, missing_port
            result = self.query(endpoints)
        if result.returncode != 1 or result.stdout or f"media set {missing_set} unavailable:" not in result.stderr:
            raise ValueError(f"CLI não rejeitou inventário incompleto com set {missing_set} indisponível")
        self.evidence["unavailable"] = {
            "set_id": missing_set, "port": missing_port, "exit_code": result.returncode,
            "partial_output": False,
        }
