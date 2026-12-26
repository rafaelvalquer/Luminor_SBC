"""Confere o perfil nftables IPv4 gerenciado em um snapshot JSON completo."""

from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network, collapse_addresses, summarize_address_range
import json
from pathlib import Path
import runpy


RENDERER = Path(__file__).resolve().parents[1] / "infrastructure/nftables/render-firewall.py"
TABLE = {"family": "inet", "name": "luminor_sbc"}
MEMBER = {"family": "inet", "table": "luminor_sbc"}
CHAIN = {**MEMBER, "name": "input", "type": "filter", "hook": "input", "prio": 0, "policy": "accept"}


def unique_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"chave JSON duplicada no snapshot nftables: {key}")
        result[key] = value
    return result


def networks(elements):
    if not isinstance(elements, list) or not elements:
        raise ValueError("set de peers precisa de elementos estáticos explícitos")
    peers = []
    for item in elements:
        if isinstance(item, str):
            network = IPv4Address(item)
            peers.extend(summarize_address_range(network, network))
        elif isinstance(item, dict) and set(item) == {"prefix"}:
            prefix = item["prefix"]
            if (not isinstance(prefix, dict) or set(prefix) != {"addr", "len"}
                    or not isinstance(prefix["addr"], str) or type(prefix["len"]) is not int):
                raise ValueError("prefixo nftables inválido")
            peers.append(IPv4Network((prefix["addr"], prefix["len"])))
        elif (isinstance(item, dict) and set(item) == {"range"}
              and isinstance(item["range"], list) and len(item["range"]) == 2
              and all(isinstance(value, str) for value in item["range"])):
            peers.extend(summarize_address_range(*(IPv4Address(value) for value in item["range"])))
        else:
            raise ValueError("elemento dinâmico ou expressão de peers fora do perfil")
    return tuple(str(peer) for peer in collapse_addresses(peers))


def encode_match(rule_match):
    if rule_match.protocol == "meta":
        left = {"meta": {"key": rule_match.field}}
    else:
        left = {"payload": {"protocol": rule_match.protocol, "field": rule_match.field}}
    right = rule_match.value
    if rule_match.collection == "set":
        right = {"set": sorted(right)}
    elif rule_match.collection == "range":
        right = {"range": list(right)}
    return {"match": {"op": rule_match.operator, "left": left, "right": right}}


def rule_expr(raw):
    if not isinstance(raw, list):
        raise ValueError("regra nftables sem expressões ordenadas")
    expressions = []
    for node in raw:
        if not isinstance(node, dict) or len(node) != 1:
            raise ValueError("expressão nftables inválida")
        if "counter" in node:
            counter = node["counter"]
            if (not isinstance(counter, dict) or set(counter) != {"packets", "bytes"}
                    or any(type(value) is not int or value < 0 for value in counter.values())):
                raise ValueError("contador nftables fora do formato de captura")
            node = {"counter": None}
        elif "match" in node and isinstance(node["match"], dict):
            terms = node["match"]
            right = terms.get("right")
            if isinstance(right, dict) and set(right) == {"set"}:
                values = right["set"]
                if (not isinstance(values, list) or not values
                        or type(values[0]) not in (int, str) or any(type(value) is not type(values[0]) for value in values)):
                    raise ValueError("set anônimo fora do perfil nftables")
                node = {"match": {**terms, "right": {"set": sorted(values)}}}
        expressions.append(node)
    return expressions


def compare(raw, *, bind, ports, sip_peers, media_peers):
    renderer = runpy.run_path(str(RENDERER))
    port_spec = renderer["media_range"](f"{ports[0]}-{ports[1]}")
    expected_text = renderer["render"](bind, sip_peers, media_peers, port_spec)
    expected_sets = {
        "sip_peers": tuple(str(peer) for peer in collapse_addresses(sip_peers)),
        "media_peers": tuple(str(peer) for peer in collapse_addresses(media_peers)),
    }
    try:
        document = json.loads(raw, object_pairs_hook=unique_keys)
    except RecursionError as exc:
        raise ValueError("aninhamento JSON fora do formato nftables gerenciado") from exc
    if not isinstance(document, dict) or set(document) != {"nftables"} or not isinstance(document["nftables"], list):
        raise ValueError("snapshot precisa conter a lista nftables completa")

    metadata, tables, chains = [], [], []
    sets, rules = {}, []
    for obj in document["nftables"]:
        if not isinstance(obj, dict) or len(obj) != 1:
            raise ValueError("objeto nftables fora do formato de captura")
        kind, item = next(iter(obj.items()))
        if not isinstance(item, dict):
            raise ValueError("objeto nftables sem propriedades")
        props = dict(item)
        if "handle" in props:
            handle = props.pop("handle")
            if type(handle) is not int or handle <= 0:
                raise ValueError("handle nftables inválido")
        if kind == "metainfo":
            metadata.append(props)
        elif kind == "table":
            tables.append(props)
        elif kind == "chain":
            chains.append(props)
        elif kind == "set":
            elements = props.pop("elem", None)
            name = props.get("name")
            if (not isinstance(name, str) or name in sets or name not in expected_sets
                    or props != {**MEMBER, "name": name, "type": "ipv4_addr", "flags": ["interval"]}):
                raise ValueError("set nftables inesperado, duplicado ou dinâmico")
            sets[name] = networks(elements)
        elif kind == "rule":
            expr = props.pop("expr", None)
            if props != {**MEMBER, "chain": "input"}:
                raise ValueError("regra fora da cadeia IPv4 gerenciada")
            rules.append(rule_expr(expr))
        else:
            raise ValueError(f"objeto nftables fora do perfil gerenciado: {kind}")

    if (len(metadata) != 1 or set(metadata[0]) - {"version", "release_name", "json_schema_version"}
            or type(metadata[0].get("json_schema_version")) is not int or metadata[0]["json_schema_version"] != 1
            or any(not isinstance(metadata[0].get(key, ""), str) for key in ("version", "release_name"))):
        raise ValueError("versão do schema JSON nftables não suportada")
    if (tables != [TABLE] or chains != [CHAIN] or type(chains[0]["prio"]) is not int
            or sets != expected_sets):
        raise ValueError("tabela, hook, cadeia ou peers divergem da política declarada")
    expected = [[*(encode_match(term) for term in rule), {"counter": None}, {"drop": None}]
                for rule in renderer["input_policy"](bind, port_spec)]
    semantic = json.dumps(rules, sort_keys=True, separators=(",", ":"))
    if semantic != json.dumps(expected, sort_keys=True, separators=(",", ":")):
        raise ValueError("regras nftables divergem da política IPv4 declarada")
    return {"scope": "offline_ruleset_snapshot", "startup_attested": False,
            "ruleset_sha256": sha256(raw).hexdigest(), "rendered_policy_sha256": sha256(expected_text.encode()).hexdigest(),
            "schema": 1, "rule_count": len(rules)}
