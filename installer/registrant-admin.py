"""Local privileged API for the managed OpenSIPS registrant."""

import contextlib
import csv
import fcntl
import hashlib
import http.server
import io
import json
import os
from pathlib import Path
import re
import secrets
import select
import socketserver
import stat
import subprocess
import tempfile
import time

import registrant


BASE = Path("/etc/luminor/sbc")
CONTROL = Path("/run/luminor-registrant-admin/control.sock")
MI_FIFO = Path("/run/luminor-sbc-signaling/registrant-mi.fifo")
LOCK = BASE / "opensips.cfg.deployment-lock"
BINDINGS = BASE / "registrant-bindings.json"
PENDING = Path("/var/lib/luminor-registrant-admin/pending.json")
ENDPOINT = re.compile(r"/v1/registrations/([a-z][a-z0-9_-]{0,31})")
MAX_BODY = 4096
MAX_REPLY = 8192
CONFIRMING = {}
STATUS = {
    "NOT_REGISTERED_STATE": "not_registered",
    "REGISTERING_STATE": "registering",
    "AUTHENTICATING_STATE": "authenticating",
    "REGISTERED_STATE": "registered",
    "REGISTER_TIMEOUT_STATE": "timeout",
    "INTERNAL_ERROR_STATE": "error",
    "WRONG_CREDENTIALS_STATE": "auth_failed",
    "REGISTRAR_ERROR_STATE": "registrar_error",
    "UNREGISTERING_STATE": "unregistering",
    "AUTHENTICATING_UNREGISTER_STATE": "unregistering",
}


class RequestError(Exception):
    def __init__(self, code, message, reason="unsupported_trunk"):
        self.code = code
        self.message = message
        self.reason = reason


class RuntimeUnavailable(Exception):
    pass


class ReadinessRejected(RuntimeUnavailable):
    pass


def unavailable(reason):
    return {"available": False, "configured": False, "status": "unavailable", "reason": reason}


def check_fifo():
    parent = MI_FIFO.parent.lstat()
    info = MI_FIFO.lstat()
    if (not stat.S_ISDIR(parent.st_mode) or stat.S_IMODE(parent.st_mode) != 0o700
            or not stat.S_ISFIFO(info.st_mode) or info.st_nlink != 1
            or info.st_uid not in (0, parent.st_uid) or stat.S_IMODE(info.st_mode) != 0o600):
        raise RuntimeUnavailable()
    return parent, info


def wait_for_reply(fd, timeout):
    deadline = time.monotonic() + timeout
    data = bytearray()
    while (remaining := deadline - time.monotonic()) > 0:
        ready, _, _ = select.select([fd], [], [], remaining)
        if not ready:
            break
        chunk = os.read(fd, MAX_REPLY + 1 - len(data))
        data.extend(chunk)
        if len(data) > MAX_REPLY:
            break
        try:
            reply = json.loads(data)
        except (ValueError, UnicodeError):
            continue
        if isinstance(reply, dict) and reply.get("jsonrpc") == "2.0" and reply.get("id") == 1:
            return reply
        break
    raise RuntimeUnavailable()


def mi(method, coords=None):
    try:
        parent, expected = check_fifo()
        name = "register" + secrets.token_hex(8)
        reply = MI_FIFO.with_name(name)
        os.mkfifo(reply, 0o600)
        try:
            os.chown(reply, parent.st_uid, parent.st_gid, follow_symlinks=False)
            read_fd = os.open(reply, os.O_RDWR | os.O_NONBLOCK | os.O_NOFOLLOW)
            try:
                request = {"jsonrpc": "2.0", "id": 1, "method": method}
                if coords is not None:
                    request["params"] = dict(zip(("aor", "contact", "registrar"), coords, strict=True))
                data = (":" + name + ":" + json.dumps(request, separators=(",", ":")) + "\n").encode("ascii")
                write_fd = os.open(MI_FIFO, os.O_WRONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
                try:
                    if not os.path.samestat(os.fstat(write_fd), expected) or os.write(write_fd, data) != len(data):
                        raise RuntimeUnavailable()
                finally:
                    os.close(write_fd)
                result = wait_for_reply(read_fd, 3)
            finally:
                os.close(read_fd)
        finally:
            reply.unlink()
    except OSError as error:
        raise RuntimeUnavailable() from error
    error = result.get("error")
    if isinstance(error, dict) and error.get("code") == 404 and method == "reg_list":
        return None
    value = result.get("result")
    if (method == "reg_list" and isinstance(value, dict)) or (method != "reg_list" and value == "OK"):
        return value
    raise RuntimeUnavailable()


def psql(database, sql, step):
    try:
        result = subprocess.run(
            ["/usr/lib/postgresql/17/bin/psql", "-XAtqw",
             "-h", "/var/run/postgresql", "-p", "5432", "-d", database, "-v", "ON_ERROR_STOP=1"],
            input=sql, text=True, capture_output=True, timeout=5 if step == "readiness" else 3,
            user="postgres", group="postgres", extra_groups=(),
            env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False,
        )
    except (subprocess.SubprocessError, OSError) as error:
        if step == "readiness":
            print(f"REGISTER: acesso local a {database} falhou ({type(error).__name__}).", flush=True)
        raise registrant.ProvisionError(f"PostgreSQL failed during {step}") from error
    if result.returncode:
        if step == "readiness":
            # Both readiness queries are fixed, read-only statements without credentials.
            diagnostic = result.stderr.strip().splitlines()[:2]
            print(f"REGISTER: falha no acesso local a {database}: {diagnostic!r}", flush=True)
        # PostgreSQL diagnostics on COPY may contain a credential.
        raise registrant.ProvisionError(f"PostgreSQL failed during {step}")
    return result.stdout.rstrip("\n")

def active_profile():
    data = psql("luminor_alpha", """
SELECT json_build_array(r.opensips_sha256, convert_from(r.profile, 'UTF8'))
FROM luminor.configuration_deployments d
JOIN luminor.configuration_revisions r ON r.id = d.revision_id
WHERE d.status = 'applied' AND NOT EXISTS (
    SELECT 1 FROM luminor.configuration_deployments
    WHERE status IN ('pending', 'applying', 'recovery_required')
)
ORDER BY d.id DESC LIMIT 1;
""", "trunk lookup")
    if not data:
        raise RuntimeUnavailable()
    digest, profile = json.loads(data)
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise RuntimeUnavailable()
    artifact = BASE / "opensips.cfg"
    with os.fdopen(os.open(artifact, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
        info = os.fstat(source.fileno())
        if (not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1
                or stat.S_IMODE(info.st_mode) & 0o022 or not 1 <= info.st_size <= 524288):
            raise RuntimeUnavailable()
        config = source.read(524289)
    if len(config) != info.st_size or hashlib.sha256(config).hexdigest() != digest:
        raise RuntimeUnavailable()
    return json.loads(profile)


def configured_trunk(name):
    marker = BASE / "registrant.enabled"
    if not marker.exists():
        raise RequestError(503, "O REGISTER não está provisionado neste nó.", "not_provisioned")
    try:
        with os.fdopen(os.open(marker, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as source:
            marker_info = os.fstat(source.fileno())
            if (not stat.S_ISREG(marker_info.st_mode) or marker_info.st_uid != 0
                    or marker_info.st_nlink != 1 or stat.S_IMODE(marker_info.st_mode) != 0o644
                    or source.read(32) != b"registrant-unix-v1\n"):
                raise RuntimeUnavailable()
        profile = active_profile()
        bindings = registrant.read_binding_contract(BINDINGS)
        trunk = next((entry for entry in profile["trunks"] if entry["id"] == name), None)
        if not trunk or trunk["direction"] != "outbound" or trunk.get("transport", "udp") != "udp":
            raise RequestError(404, "Selecione um trunk UDP de saída da revisão aplicada.")
        expected = bindings.get(name)
        sample = new_row(profile, trunk, {"user": "check", "auth_user": "check", "password": "check", "expiry": 60})
        if expected is not None and expected != binding_values(sample):
            raise RuntimeUnavailable()
        return profile, trunk, expected
    except (OSError, registrant.ProvisionError, ValueError, KeyError, TypeError) as error:
        raise RuntimeUnavailable() from error


def stored_row(name, include_secret=True):
    secret = "r.password" if include_secret else "NULL"
    # name matches ENDPOINT and cannot contain SQL syntax.
    rows = json.loads(psql(registrant.DATABASE, f"""
SELECT coalesce(json_agg(json_build_array(r.registrar, r.aor, r.username, {secret},
    r.binding_uri, r.expiry, r.forced_socket, m.trunk, r.state,
    r.state IN (0, 1) AND r.proxy IS NULL AND r.third_party_registrant IS NULL
      AND r.binding_params IS NULL AND r.cluster_shtag IS NULL)), '[]')
FROM public.registrant r JOIN public.luminor_registrant_trunk m USING (aor, binding_uri, registrar)
WHERE m.trunk = '{name}';
""", "registration metadata"))
    if len(rows) > 1 or (rows and rows[0][-1] is not True):
        raise RequestError(409, "O trunk tem registros além do formato gerenciado pelo editor.")
    return rows[0][:-1] if rows else None


def binding_values(row):
    return [row[0], row[4].split("@", 1)[1], row[6][4:]]


def coordinates(row):
    return row[1], row[4], row[0]


def verify_binding(row, bindings):
    if not isinstance(bindings, list) or len(bindings) != 3:
        raise RuntimeUnavailable()
    user = registrant.registration_user(row[1], row[2], row[3] if row[3] is not None else "verify", row[5])
    if (row[0], row[4], row[6]) != (bindings[0], f"sip:{user}@{bindings[1]}", "udp:" + bindings[2]):
        raise RequestError(409, "O REGISTER atual não corresponde ao endpoint aprovado.")


def response(row, result=None, reason=None):
    status = "not_configured" if row is None else "unknown"
    if isinstance(result, dict):
        entry = result.get("Registrant")
        if isinstance(entry, dict):
            key = (entry.get("AOR"), entry.get("binding"), entry.get("registrar"))
            if row and key == coordinates(row) and entry.get("enabled") == ("yes" if row[8] == 0 else "no"):
                status = "disabled" if row[8] == 1 else STATUS.get(entry.get("state"), "unknown")
                confirming = CONFIRMING.get(row[7])
                if confirming:
                    if confirming == (key, entry.get("last_register_sent")):
                        if status == "registered":
                            status = "pending"
                    else:
                        CONFIRMING.pop(row[7], None)
    result = {"available": reason is None, "configured": row is not None, "status": status}
    if row:
        result.update(user=row[1].split("@", 1)[0][4:], auth_user=row[2], expiry=row[5], enabled=row[8] == 0)
    if reason:
        result["reason"] = reason
    return result


def new_row(profile, trunk, body, old=None):
    user, auth_user, expiry = (body[key] for key in ("user", "auth_user", "expiry"))
    if (not isinstance(user, str) or not re.fullmatch(r"[A-Za-z0-9_.+~-]{1,64}", user)
            or not isinstance(auth_user, str) or not re.fullmatch(r"[!-~]{1,64}", auth_user)
            or type(expiry) is not int or not 60 <= expiry <= 3600):
        raise RequestError(422, "Confira o usuário, o usuário de autorização e a expiração entre 60 e 3600 segundos.")
    if old:
        address = old[1].split("@", 1)[1]
        if user != old[1].split("@", 1)[0][4:]:
            raise RequestError(409, "Alterar o usuário de registro exige desativar primeiro a inscrição anterior.")
    else:
        address = trunk["address"]
    enabled = body.get("enabled", old[8] == 0 if old else True)
    if type(enabled) is not bool:
        raise RequestError(422, "O estado do registro deve ser habilitado ou desabilitado.")
    password = body.get("password", "")
    if not isinstance(password, str):
        raise RequestError(422, "Senha inválida.")
    if not password:
        if old:
            password = old[3]
        else:
            raise RequestError(422, "Informe a senha para criar o primeiro registro.")
    if not re.fullmatch(r"[ -~]{1,64}", password):
        raise RequestError(422, "A senha precisa ter de 1 a 64 caracteres ASCII imprimíveis.")
    settings = {"registrations": [{"trunk": trunk["id"], "aor": f"sip:{user}@{address}",
                                   "username": auth_user, "password": password, "expiry": expiry, "enabled": enabled}]}
    return list(registrant.rows_from_profile(settings, profile)[0][0])


@contextlib.contextmanager
def lock():
    fd = os.open(LOCK, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != 0 or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600:
            raise RuntimeUnavailable()
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise RequestError(409, "Aguarde a publicação SIP ou a alteração de REGISTER em andamento.") from error
        yield
    finally:
        os.close(fd)


def save_row(row, mode):
    """Use COPY for credentials, never SQL literals, process arguments or logs."""
    values = io.StringIO()
    csv.writer(values, lineterminator="\n").writerow(row)
    sql = """
BEGIN;
SET LOCAL log_error_verbosity = terse;
LOCK TABLE public.registrant IN EXCLUSIVE MODE;
CREATE TEMP TABLE desired ON COMMIT DROP AS
    SELECT registrar, aor, username, password, binding_uri, expiry, forced_socket, state
    FROM public.registrant WITH NO DATA;
ALTER TABLE desired ADD COLUMN trunk varchar(32) NOT NULL;
COPY desired (registrar, aor, username, password, binding_uri, expiry, forced_socket, trunk, state)
    FROM STDIN WITH (FORMAT csv);
""" + values.getvalue() + "\\\x2e\n"
    if mode == "insert":
        sql += """
DO $guard$
BEGIN
    IF EXISTS (
        SELECT 1 FROM public.luminor_registrant_trunk m JOIN desired d ON m.trunk = d.trunk
    ) THEN RAISE EXCEPTION 'registrant already exists'; END IF;
END;
$guard$;
INSERT INTO public.registrant (registrar, aor, username, password, binding_uri, expiry, forced_socket, state)
SELECT registrar, aor, username, password, binding_uri, expiry, forced_socket, state FROM desired;
INSERT INTO public.luminor_registrant_trunk (aor, binding_uri, registrar, trunk)
SELECT aor, binding_uri, registrar, trunk FROM desired;
"""
    elif mode == "update":
        sql += """
DO $guard$
BEGIN
    UPDATE public.registrant r SET username=d.username, password=d.password, expiry=d.expiry, state=d.state
    FROM desired d, public.luminor_registrant_trunk m
    WHERE (r.aor, r.binding_uri, r.registrar) = (m.aor, m.binding_uri, m.registrar)
      AND (m.aor, m.binding_uri, m.registrar, m.trunk) = (d.aor, d.binding_uri, d.registrar, d.trunk);
    IF NOT FOUND THEN RAISE EXCEPTION 'registrant does not exist'; END IF;
END;
$guard$;
"""
    elif mode == "rollback_insert":
        sql += """
DELETE FROM public.luminor_registrant_trunk m USING desired d
WHERE (m.aor, m.binding_uri, m.registrar, m.trunk) = (d.aor, d.binding_uri, d.registrar, d.trunk);
DELETE FROM public.registrant r USING desired d
WHERE (r.aor, r.binding_uri, r.registrar) = (d.aor, d.binding_uri, d.registrar);
"""
    else:
        raise ValueError("invalid operation")
    psql(registrant.DATABASE, sql + "COMMIT;\n", "protected registration update")


def durable_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def rewrite_binding(name, endpoint, insert):
    bindings = registrant.read_binding_contract(BINDINGS)
    if insert:
        before = bindings.get(name)
        if before is not None and before != endpoint:
            raise RequestError(409, "O vínculo protegido do trunk mudou.")
        if before is None and len(bindings) >= 128:
            raise RequestError(409, "O limite de vínculos de REGISTER foi atingido.")
        bindings[name] = endpoint
    elif bindings.get(name) == endpoint:
        del bindings[name]
    else:
        return
    metadata = BINDINGS.lstat()
    if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_nlink != 1:
        raise RuntimeUnavailable()
    registrant.replace_file(BINDINGS, (json.dumps(bindings, sort_keys=True) + "\n").encode("ascii"), metadata)
    durable_directory(BINDINGS.parent)


def start_pending(name, added, coords):
    if PENDING.exists():
        raise RuntimeUnavailable()
    fd, tmp = tempfile.mkstemp(prefix=".pending-", dir=PENDING.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write((json.dumps({"trunk": name, "added": added, "coordinates": coords}) + "\n").encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, PENDING)
        durable_directory(PENDING.parent)
    finally:
        Path(tmp).unlink(missing_ok=True)


def clear_pending():
    PENDING.unlink()
    durable_directory(PENDING.parent)


def recover_pending():
    if not PENDING.exists():
        return
    pending = registrant.read_secret(PENDING)
    name, added = pending["trunk"], pending["added"]
    if not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", name):
        raise RuntimeUnavailable()
    coords = pending["coordinates"]
    if (not isinstance(coords, list) or len(coords) != 3
            or not all(isinstance(value, str) and value.startswith("sip:") and len(value) <= 255 for value in coords)):
        raise RuntimeUnavailable()
    row = stored_row(name, include_secret=False)
    if row:
        if list(coordinates(row)) != coords:
            raise RuntimeUnavailable()
        if added:
            rewrite_binding(name, added, True)
        _, _, expected = configured_trunk(name)
        verify_binding(row, expected)
        reload_and_confirm(row)
    else:
        # A crash may have interrupted compensation after deleting the DB row.
        remove_live_registration(coords)
        if added:
            rewrite_binding(name, added, False)
    clear_pending()


def remove_live_registration(coords):
    if mi("reg_list", coords) is not None:
        # OpenSIPS cannot reload a single absent row. The full reload preserves
        # the unchanged runtime records and discards the compensated insertion.
        mi("reg_reload")
        if mi("reg_list", coords) is not None:
            raise RuntimeUnavailable()


def reload_and_confirm(row, observed=None):
    coords = coordinates(row)
    if row[8] == 1:
        if observed is None:
            observed = mi("reg_list", coords)
        if observed is None:
            mi("reg_reload", coords)
        elif observed.get("Registrant", {}).get("enabled") == "yes":
            # Keep the existing transaction and credentials for a challenged unREGISTER.
            # PostgreSQL state is written by the broker, so the engine's role stays read-only.
            mi("reg_disable", coords)
        # Edits while disabled are loaded on reactivation, leaving an ongoing unREGISTER intact.
    else:
        mi("reg_reload", coords)
    result = mi("reg_list", coords)
    durable = stored_row(row[7], include_secret=False)
    if durable != [*row[:3], None, *row[4:]] or response(row, result)["status"] == "unknown":
        raise RuntimeUnavailable()
    if row[8] == 1:
        CONFIRMING.pop(row[7], None)
        return result
    last_sent = result["Registrant"].get("last_register_sent")
    mi("reg_force_register", coords)
    if isinstance(last_sent, str):
        CONFIRMING[row[7]] = (coords, last_sent)
    return result


def get_registration(name):
    try:
        _, _, bindings = configured_trunk(name)
        row = stored_row(name, include_secret=False)
        if row:
            verify_binding(row, bindings)
        try:
            check_fifo()
            result = mi("reg_list", coordinates(row)) if row else None
        except (OSError, RuntimeUnavailable):
            return response(row, reason="runtime_unavailable")
        return response(row, result)
    except RequestError as error:
        return unavailable(error.reason)
    except (RuntimeUnavailable, registrant.ProvisionError):
        return unavailable("runtime_unavailable")


def put_registration(name, body):
    if (not isinstance(body, dict) or not {"user", "auth_user", "expiry"} <= body.keys()
            or body.keys() - {"user", "auth_user", "password", "expiry", "enabled", "create_only"}
            or ("create_only" in body and body["create_only"] is not True)):
        raise RequestError(422, "Campos do REGISTER inválidos.")
    with lock():
        recover_pending()
        profile, trunk, bindings = configured_trunk(name)
        old = stored_row(name)
        if old and body.get("create_only"):
            raise RequestError(409, "Já existe uma conta de REGISTER neste trunk.")
        if old:
            verify_binding(old, bindings)
        row = new_row(profile, trunk, body, old)
        added = binding_values(row) if bindings is None else None
        verify_binding(row, added if added else bindings)
        # Test the control channel before changing the durable store.
        observed = mi("reg_list", coordinates(row))
        if old == row and response(old, observed)["status"] != "unknown":
            return response(old, observed)
        if (old and old[8] == 1 and row[8] == 0 and observed is not None
                and observed.get("Registrant", {}).get("state") in
                ("UNREGISTERING_STATE", "AUTHENTICATING_UNREGISTER_STATE")):
            raise RequestError(409, "Aguarde a conclusÃ£o da retirada do registro SIP.")
        start_pending(name, added, coordinates(row))
        try:
            if added:
                rewrite_binding(name, added, True)
            save_row(row, "update" if old else "insert")
            result = reload_and_confirm(row, observed)
        except (RuntimeUnavailable, registrant.ProvisionError, OSError) as error:
            try:
                if old:
                    save_row(old, "update")
                    reload_and_confirm(old)
                else:
                    current = stored_row(name, include_secret=False)
                    if current:
                        if coordinates(current) != coordinates(row):
                            raise RuntimeUnavailable()
                        save_row(row, "rollback_insert")
                    remove_live_registration(coordinates(row))
                    if added:
                        rewrite_binding(name, added, False)
                clear_pending()
            except (RuntimeUnavailable, registrant.ProvisionError, OSError) as rollback_error:
                raise RequestError(503, "O retorno do REGISTER não pôde ser confirmado. Verifique o estado antes de repetir.") from rollback_error
            raise RequestError(503, "O OpenSIPS não aplicou o REGISTER. A configuração anterior foi preservada.") from error
        clear_pending()
        return response(row, result)


def ready():
    try:
        registrant.read_binding_contract(BINDINGS)
    except (registrant.ProvisionError, OSError, ValueError) as error:
        raise ReadinessRejected("contrato de endpoints") from error
    try:
        deployed = psql("luminor_alpha", "SELECT 1 FROM luminor.configuration_deployments LIMIT 1;", "readiness")
        schema = psql(registrant.DATABASE, """
SELECT to_regclass('public.registrant') IS NOT NULL AND
       to_regclass('public.luminor_registrant_trunk') IS NOT NULL;
""", "readiness")
        if deployed != "1" or schema != "t":
            raise RuntimeUnavailable()
    except (registrant.ProvisionError, RuntimeUnavailable, OSError) as error:
        raise ReadinessRejected("PostgreSQL") from error
    try:
        mi("reg_list")
    except RuntimeUnavailable as error:
        raise ReadinessRejected("FIFO OpenSIPS") from error


class Handler(http.server.BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(4)
        super().setup()

    def log_message(self, *args):
        pass

    def send_json(self, status, content):
        encoded = json.dumps(content, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.send_header("Content-Length", str(len(encoded)))
        self.end_headers()
        self.wfile.write(encoded)

    def do_GET(self):
        try:
            self.handle_request()
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_PUT(self):
        self.handle_request()

    def handle_request(self):
        if self.command == "GET" and self.path == "/v1/ready":
            try:
                ready()
            except ReadinessRejected as error:
                print(f"REGISTER indisponível durante a verificação de {error}.", flush=True)
                self.send_json(503, {"ready": False})
            else:
                self.send_json(200, {"ready": True})
            return
        match = ENDPOINT.fullmatch(self.path)
        if not match:
            self.send_json(404, {"error": "Endpoint inexistente."})
            return
        try:
            if self.command == "GET":
                result = get_registration(match[1])
            else:
                length = int(self.headers.get("Content-Length", "0"))
                if length < 1 or length > MAX_BODY or self.headers.get("Transfer-Encoding"):
                    raise RequestError(400, "Corpo de requisição inválido.")
                payload = json.loads(self.rfile.read(length), object_pairs_hook=registrant.unique_object)
                result = put_registration(match[1], payload)
            status = 200
        except RequestError as error:
            status, result = error.code, {"error": error.message}
        except (ValueError, UnicodeError):
            status, result = 400, {"error": "Corpo de requisição inválido."}
        except (RuntimeUnavailable, registrant.ProvisionError, OSError, TypeError, KeyError):
            status, result = 503, {"error": "O REGISTER local está indisponível."}
        self.send_json(status, result)


def main():
    os.umask(0o117)
    if PENDING.exists():
        with lock():
            recover_pending()
    with socketserver.UnixStreamServer(str(CONTROL), Handler) as server:
        os.chmod(CONTROL, 0o660)
        server.serve_forever()


if __name__ == "__main__":
    main()
