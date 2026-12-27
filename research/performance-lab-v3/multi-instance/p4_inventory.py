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
        if payload is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(payload)
        if authenticated and self.token is not None:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            with ManagementConnection() as connection:
                connection.request(method, path, body=payload, headers=headers)
                with connection.getresponse() as response:
                    body = response.read(HTTP_LIMIT + 1)
                    if len(body) > HTTP_LIMIT:
                        raise ValueError("resposta da Management API excede o limite")
                    return response.status, json.loads(body) if body else None
        except (OSError, http.client.HTTPException, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ValueError(f"resposta inválida da Management API em {method} {path}") from exc

    def authenticate(self, credentials):
        path = "/api/v1/media/sessions"
        anonymous, _ = self.request("GET", path)
        if anonymous != 401:
            raise ValueError(f"inventário sem sessão retornou HTTP {anonymous}")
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
        forbidden, _ = self.request("GET", path)
        if forbidden != 403:
            raise ValueError(f"inventário com viewer retornou HTTP {forbidden}")
        self.token = tokens["operator"]
        operator, _ = self.request("GET", path)
        if operator != 200:
            raise ValueError(f"inventário com operator retornou HTTP {operator}")
        self.evidence.update(anonymous=anonymous, viewer=forbidden, operator=operator)

    def login(self, credentials):
        status, body = self.request("POST", "/api/v1/auth/login", credentials, authenticated=False)
        if status == 429:
            # O limitador global do canário anuncia Retry-After: 1.
            time.sleep(1)
            status, body = self.request("POST", "/api/v1/auth/login", credentials, authenticated=False)
        if status != 200:
            raise ValueError(f"login {credentials['username']} retornou HTTP {status}")
        return body["access_token"]

    def unavailable(self, daemon):
        status, body = self.request("GET", "/api/v1/media/sessions")
        if status != 503 or body != {"error": "media sessions unavailable"}:
            raise ValueError(f"inventário incompleto da Management API retornou HTTP {status}")
        self.evidence["unavailable"] = {"status": status, "set_id": daemon.set_id, "ng_port": daemon.ng_port}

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

    def check_management(self, phase, expected):
        status, body = self.management.request("GET", "/api/v1/media/sessions")
        if status != 200:
            raise ValueError(f"inventário da Management API falhou em {phase}: HTTP {status}")
        verify_inventory(body, self.layout, expected, source="Management API")
        return {"status": status, "inventory": body}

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
