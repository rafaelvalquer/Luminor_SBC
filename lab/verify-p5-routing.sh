#!/usr/bin/env bash
# Compare compiled routing decisions with outbound SIP captured in an isolated namespace.
set -euo pipefail
umask 077
out=$(realpath -m -- "${1:?use a new evidence directory}")
repo=$(cd -- "$(dirname -- "$0")/.." && pwd)
if [[ ${2:-} != --inside ]]; then
    exec unshare --net -- "$BASH" "$0" "$out" --inside
fi
[[ $(stat -Lc %i /proc/self/ns/net) != "$(stat -Lc %i /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
ip link set lo up
for address in 192.168.56.{10,20,30,31,40,41}; do ip addr add "$address/32" dev lo; done
mkdir -- "$out"
python3 "$repo/lab/render-p0.py" --uac 192.168.56.10 --sbc 192.168.56.20 --uas 192.168.56.30 --out "$out/config"
python3 - "$repo" "$out" <<'PY'
from copy import deepcopy
import json
from pathlib import Path
import sys

repo, out = map(Path, sys.argv[1:])
profile = json.loads((repo / 'engines/opensips/templates/p1-trunks.example.json').read_text())
profile['trunks'].append({'id': 'plain', 'direction': 'inbound', 'address': '192.168.56.41', 'port': 5060})
profile['ingress_number_normalization'] = {'pbx': {'remove_characters': '-.()'}}
profile['number_profiles'] = {
    'national': {'strip': 2, 'prepend': '55'},
    'strip-ddi': {'strip': 2, 'prepend': ''},
    'replace-national': {'replace_prefix': {'from': '771', 'to': '55'}},
    'regex-national': {'regex_replace': {'pattern': r'^78([0-9]{2})([0-9]{3,4})$', 'replacement': '$20$1'}},
}
members = [
    {'trunk': 'operator_b', 'priority': 20, 'cost_micros_per_minute': 100},
    {'trunk': 'operator_a', 'priority': 10, 'cost_micros_per_minute': 200},
]
profile['route_groups'] = {
    'cost': {'strategy': 'least_cost', 'currency': 'BRL', 'members': members},
    'priority': {'strategy': 'priority', 'currency': 'BRL', 'members': members},
    'tie': {'strategy': 'least_cost', 'currency': 'BRL',
            'members': [dict(member, priority=10, cost_micros_per_minute=100) for member in members]},
}
def tariff(prefix, start, end, cost):
    return {'prefix': prefix, 'valid_from': f'{start}-01-01T00:00:00Z',
            'valid_until': f'{end}-01-01T00:00:00Z', 'cost_micros_per_minute': cost}


profile['route_groups']['dated'] = {'strategy': 'least_cost', 'currency': 'BRL', 'members': [
    members[0], dict(members[1], tariffs=[tariff('75', 2020, 2037, 40), tariff('751', 2020, 2037, 150),
                                        tariff('751', 2010, 2020, 20)])]}
profile['route_groups']['weighted'] = {'strategy': 'weighted', 'currency': 'BRL', 'members': [
    dict(members[0], weight=3), dict(members[1], weight=1),
]}
profile['routes'] = [
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '7'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '71'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '7100', 'request_domain': 'voice.example.invalid'},
    {'inbound': 'pbx', 'route_group': 'cost', 'prefix': '720', 'number_profile': 'national',
     'uri_parameters': {'user': 'phone', 'x-policy': 'national', 'x-screened': None}},
    {'inbound': 'pbx', 'route_group': 'priority', 'number': '7300'},
    {'inbound': 'pbx', 'route_group': 'tie', 'number': '7400'},
    {'inbound': 'pbx', 'route_group': 'dated', 'prefix': '75', 'request_domain': 'tariff.example.invalid', 'uri_parameters': {'user': 'phone'}},
    {'inbound': 'pbx', 'route_group': 'weighted', 'number': '7600', 'request_domain': 'weighted.example.invalid'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '55'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '55', 'number_length': 12, 'number_profile': 'strip-ddi'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number_regex': r'^54[0-9]{10}$', 'number_profile': 'strip-ddi'},
]
fixed_length_index = len(profile['routes']) - 2
regex_index = len(profile['routes']) - 1
profile['routes'] += [
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '56'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '56', 'min_number_length': 5,
     'max_number_length': 9, 'number_profile': 'strip-ddi'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '56', 'min_number_length': 6, 'max_number_length': 7},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '56', 'min_number_length': 7,
     'max_number_length': 8, 'number_profile': 'strip-ddi'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'number': '5699999'},
    {'inbound': 'pbx', 'outbound': 'operator_b', 'prefix': '561'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '57', 'min_number_length': 19},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '58', 'max_number_length': 2},
]
min_only_index = len(profile['routes']) - 2
max_only_index = len(profile['routes']) - 1
profile['routes'] += [
    {'inbound': 'pbx', 'route_group': 'cost', 'prefix': '77', 'number_profile': 'replace-national'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '77111', 'number_profile': 'replace-national'},
    {'inbound': 'pbx', 'route_group': 'cost', 'prefix': '78', 'number_profile': 'regex-national'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'number': '7898765', 'number_profile': 'regex-national'},
    {'inbound': 'plain', 'outbound': 'operator_a', 'number': '7100'},
]
profile['header_rules'] = [
    dict(name=name, priority=priority, direction='outbound', message='request', method='INVITE',
         inbound='pbx', prefix='7100', header=header, operation=operation, value=value, enabled=enabled)
    for name, priority, header, operation, value, enabled in [
        ('trace-add', 20, 'X-Lab-Trace', 'add', 'SBC', True),
        ('marker-add', 20, 'X-Lab-Marker', 'add', 'SBC', True),
        ('class-replace', 10, 'X-Lab-Class', 'replace', 'verified', True),
        ('class-lower-priority', 20, 'X-Lab-Class', 'replace', 'lower-priority', True),
        ('class-disabled', 1, 'X-Lab-Class', 'replace', 'disabled', False),
        ('private-remove', 10, 'X-Lab-Private', 'remove', '', True),
    ]
]
profile['header_rules'][2]['match_value'] = 'original'
profile['header_rules'].append(dict(profile['header_rules'][2], name='class-nonmatching',
                                    priority=5, match_value='different', value='unexpected'))
profile['header_rules'].append(dict(profile['header_rules'][0], name='regex-route', header='X-Lab-Route',
                                    operation='regex_replace', pattern='ext[0-9]+', value='internal'))
profile['header_rules'].append(dict(profile['header_rules'][0], name='response-add',
                                    direction='inbound', message='response',
                                    header='X-Lab-Reply', value='approved'))
profile['header_rules'].extend([
    dict(profile['header_rules'][-1], name='response-replace', operation='replace',
         header='X-Lab-Result', match_value='raw', value='normalized'),
    dict(profile['header_rules'][-1], name='response-remove', operation='remove',
         header='X-Lab-Private-Reply', value=''),
])
(out / 'profile.json').write_text(json.dumps(profile))
reversed_profile = dict(profile, routes=list(reversed(profile['routes'])))
(out / 'reversed-routes.json').write_text(json.dumps(reversed_profile))
legacy_lengths = dict(profile, routes=[
    {'inbound': 'pbx', 'outbound': 'operator_b', 'number_regex': r'^55[0-9]{10}$'},
    {'inbound': 'pbx', 'outbound': 'operator_a', 'prefix': '55', 'number_length': 11},
])
(out / 'legacy-lengths.json').write_text(json.dumps(legacy_lengths))
missing = deepcopy(profile)
missing['routes'][3]['number_profile'] = 'missing'
empty = deepcopy(profile)
empty['number_profiles']['national'] = {'strip': 4, 'prepend': ''}
empty['routes'][3].pop('prefix')
empty['routes'][3]['number'] = '7200'
mixed = deepcopy(profile)
mixed['trunks'][2]['transport'] = 'tcp'
mixed['routes'] = [mixed['routes'][3]]
overlap = deepcopy(profile)
overlap['route_groups']['dated']['members'][1]['tariffs'].append(tariff('751', 2019, 2021, 30))
weight = deepcopy(profile)
weight['route_groups']['weighted']['members'][0]['weight'] = 0
protected = deepcopy(profile)
protected['header_rules'][0]['header'] = 'Call-ID'
injected = deepcopy(profile)
injected['header_rules'][0]['value'] = 'value\r\nVia: SIP/2.0/UDP 192.168.56.40'
bad_length = deepcopy(profile)
bad_length['routes'][fixed_length_index]['number_length'] = 1
bad_regex = deepcopy(profile)
bad_regex['routes'][regex_index]['number_regex'] = r'^(54)+[0-9]{10}$'
duplicate_selector = deepcopy(profile)
duplicate_selector['routes'][regex_index]['number_regex'] = r'^55[0-9]{10}$'
unconfirmed_strip = deepcopy(profile)
unconfirmed_strip['routes'][fixed_length_index]['number_length'] = 2
invalid_minimum = deepcopy(profile)
invalid_minimum['routes'][min_only_index]['min_number_length'] = False
invalid_maximum = deepcopy(profile)
invalid_maximum['routes'][max_only_index]['max_number_length'] = 21
inverted_bounds = deepcopy(profile)
inverted_bounds['routes'][max_only_index]['min_number_length'] = 3
mixed_length = deepcopy(profile)
mixed_length['routes'][fixed_length_index]['min_number_length'] = 12
duplicate_bounds = deepcopy(profile)
fixed_length_route = dict(duplicate_bounds['routes'][fixed_length_index])
fixed_length_route.pop('number_length')
duplicate_bounds['routes'].append(dict(fixed_length_route, min_number_length=12, max_number_length=12))
strip_at_minimum = deepcopy(profile)
strip_at_minimum['routes'][max_only_index]['number_profile'] = 'strip-ddi'
non_prefix_bounds = deepcopy(profile)
non_prefix_bounds['routes'][regex_index]['min_number_length'] = 12
empty_source = deepcopy(profile)
empty_source['number_profiles']['replace-national']['replace_prefix']['from'] = ''
invalid_destination = deepcopy(profile)
invalid_destination['number_profiles']['replace-national']['replace_prefix']['to'] = '55@invalid'
mixed_number_profile = deepcopy(profile)
mixed_number_profile['number_profiles']['replace-national']['strip'] = 3
bad_separator = deepcopy(profile)
bad_separator['ingress_number_normalization']['pbx']['remove_characters'] = '+'
bad_normalization_trunk = deepcopy(profile)
bad_normalization_trunk['ingress_number_normalization']['operator_a'] = {'remove_characters': '-'}
for name, settings in (
    ('regex-unanchored', {'pattern': '78([0-9]{2})'}),
    ('regex-ambiguous', {'pattern': '^78([0-9]{1,2})([0-9]{3,4})$'}),
    ('regex-nested', {'pattern': '^78(([0-9]{2}))$'}),
    ('regex-undefined', {'replacement': '$3'}),
    ('regex-too-long', {'replacement': '$2$2$2$2$2$2'}),
):
    invalid = deepcopy(profile)
    invalid['number_profiles']['regex-national']['regex_replace'].update(settings)
    (out / f'{name}.json').write_text(json.dumps(invalid))
for name, fixture in [('missing-profile', missing), ('empty-number', empty), ('mixed-transport', mixed),
                      ('overlap', overlap), ('weight', weight), ('protected', protected), ('injected', injected),
                      ('bad-length', bad_length), ('bad-regex', bad_regex), ('duplicate-selector', duplicate_selector),
                      ('unconfirmed-strip', unconfirmed_strip), ('invalid-minimum', invalid_minimum),
                      ('invalid-maximum', invalid_maximum), ('inverted-bounds', inverted_bounds),
                      ('mixed-length', mixed_length), ('duplicate-bounds', duplicate_bounds),
                      ('strip-at-minimum', strip_at_minimum), ('non-prefix-bounds', non_prefix_bounds),
                      ('empty-source', empty_source), ('invalid-destination', invalid_destination),
                      ('mixed-number-profile', mixed_number_profile), ('bad-separator', bad_separator),
                      ('bad-normalization-trunk', bad_normalization_trunk)]:
    (out / f'{name}.json').write_text(json.dumps(fixture))
PY
compiler="$repo/engines/opensips/compile-trunks.py"
python3 "$compiler" "$out/legacy-lengths.json" --out "$out/legacy-lengths.cfg"
python3 - "$out/legacy-lengths.cfg" <<'PY'
from pathlib import Path
import sys

config = Path(sys.argv[1]).read_text()
assert config.index('^55[0-9]{9}$') < config.index('^55[0-9]{10}$'), 'legacy fixed-length order changed'
PY
for case in 'missing-profile:unknown number profile' 'empty-number:produces an empty number' \
    'mixed-transport:all group members must keep the inbound SIP transport' 'overlap:overlapping tariff windows' \
    'weight:weight must be between 1 and 1000' 'protected:header rules require an extension header' \
    'injected:invalid header rule value' 'bad-length:number_length must be an integer' \
    'bad-regex:number_regex requires an anchored' 'duplicate-selector:duplicate route' \
    'unconfirmed-strip:strips too many digits' 'invalid-minimum:min_number_length must be an integer' \
    'invalid-maximum:max_number_length must be an integer' 'inverted-bounds:min_number_length cannot exceed' \
    'mixed-length:number_length cannot be combined' 'duplicate-bounds:duplicate route' \
    'strip-at-minimum:strips too many digits' 'non-prefix-bounds:expected exactly these fields' \
    'empty-source:replace_prefix.from must contain' 'invalid-destination:replace_prefix.to must contain' \
    'mixed-number-profile:expected exactly these fields: replace_prefix' \
    'regex-unanchored:requires an anchored digit expression' 'regex-ambiguous:one variable-width atom' \
    'regex-nested:unnested capture groups' 'regex-undefined:references an undefined capture' \
    'regex-too-long:may exceed 20 digits' 'bad-separator:requires distinct visual separators' \
    'bad-normalization-trunk:requires a configured inbound trunk'; do
    IFS=: read -r fixture reason <<< "$case"
    if python3 "$compiler" "$out/$fixture.json" --out "$out/$fixture.cfg" > "$out/$fixture.log" 2>&1; then
        echo "Compiler accepted invalid profile: $fixture" >&2
        exit 1
    fi
    grep -F "$reason" "$out/$fixture.log"
    [[ ! -e $out/$fixture.cfg ]]
done
python3 "$compiler" "$out/profile.json" --out "$out/config/routing.cfg"
mv -- "$out/config/routing.cfg" "$out/config/opensips.cfg"
module=$(find /usr/lib -name b2b_logic.so -print -quit)
test -n "$module"
engine= capture=
cleanup() {
    for pid in "$capture" "$engine"; do
        if [[ $pid ]]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
}
trap cleanup EXIT
python3 -u "$repo/lab/run-p0-sbc.py" --config-dir "$out/config" --module-dir "${LUMINOR_LAB_MODULE_DIR:-${module%/*}}" \
    --logs "$out/engines" > "$out/launcher.log" 2>&1 &
engine=$!
for ((i=0; i<80; i++)); do
    kill -0 "$engine"
    if ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -F '192.168.56.20:5060' > /dev/null
python3 "$repo/lab/sipp/check-p5-weighted.py" "$compiler" "$out/profile.json" | tee "$out/weighted.txt"
artifact=$(sha256sum "$out/config/opensips.cfg" | cut -d ' ' -f1)
sed '/^CSeq: 1 INVITE/a X-Lab-Trace: caller\nX-Lab-Class: original\nX-Lab-Private: private\nX-Lab-Route: EXT123' \
    "$repo/lab/sipp/p0-uac.xml" > "$out/hmr-uac.xml"
sed '0,/^\[last_CSeq:\]/{s/^\[last_CSeq:\].*$/[last_CSeq:]\nX-Lab-Result: raw\nX-Lab-Private-Reply: private/;}' \
    "$repo/lab/sipp/p0-uas.xml" > "$out/hmr-uas.xml"
for instant in 2019-12-31T23:59:59Z 2020-01-01T00:00:00Z 2037-01-01T00:00:00Z; do
    python3 "$compiler" "$out/profile.json" --simulate pbx 7512 --at "$instant" > "$out/at-$instant.json"
done
python3 - "$out" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
for instant, trunk, price in [('2019-12-31T23:59:59Z', 'operator_a', 20),
                              ('2020-01-01T00:00:00Z', 'operator_b', 100),
                              ('2037-01-01T00:00:00Z', 'operator_b', 100)]:
    route = json.loads((out / f'at-{instant}.json').read_text())['selected']
    if route['outbound'] != trunk or route['group']['cost_micros_per_minute'] != price:
        raise SystemExit(f'Wrong tariff at {instant}: {route}')
PY
for case in '(78)12.345:31:operator_b:prefix:345012:cost' 771-234:31:operator_b:prefix:55234:cost \
    7-100:30:operator_a:number:7100 7812345:31:operator_b:prefix:345012:cost 78123456:31:operator_b:prefix:3456012:cost \
    781234:31:operator_b:prefix:781234:cost 7898765:30:operator_a:number:765098 \
    7100:30:operator_a:number:7100 712345:31:operator_b:prefix:712345 765432:30:operator_a:prefix:765432 \
    720123:31:operator_b:prefix:550123:cost 7300:30:operator_a:number:7300:priority 7400:30:operator_a:number:7400:tie \
    7522:30:operator_a:prefix:7522:dated 7512:31:operator_b:prefix:7512:dated \
    551132451234:30:operator_a:prefix:1132451234::12 55113245123:31:operator_b:prefix:55113245123 \
    541132451234:30:operator_a:number_regex:1132451234::12 \
    5623:31:operator_b:prefix:5623 56234:30:operator_a:prefix:234:::5:9 \
    562345:31:operator_b:prefix:562345:::6:7 5623456:30:operator_a:prefix:23456:::7:8 \
    56234567:30:operator_a:prefix:234567:::7:8 562345678:30:operator_a:prefix:2345678:::5:9 \
    5623456789:31:operator_b:prefix:5623456789 5612345:31:operator_b:prefix:5612345 \
    5699999:31:operator_b:number:5699999 57123456789012345678:30:operator_a:prefix:57123456789012345678:::19 \
    58:30:operator_a:prefix:58::::2 \
    771234:31:operator_b:prefix:55234:cost 771:31:operator_b:prefix:55:cost \
    77234:31:operator_b:prefix:77234:cost 77111:30:operator_a:number:5511; do
    IFS=: read -r number octet trunk selector normalized group length minimum maximum <<< "$case"
    target=192.168.56.$octet
    instant=$(date -u +%FT%TZ)
    python3 "$compiler" "$out/profile.json" --simulate pbx "$number" --at "$instant" > "$out/$number.json"
    python3 "$compiler" "$out/reversed-routes.json" --simulate pbx "$number" --at "$instant" > "$out/$number-reversed.json"
    bash "$repo/lab/sipp/verify-published-call.sh" "$out/$number" 192.168.56.20 "$number" "$target" "$out/hmr-uac.xml" "$out/hmr-uas.xml"
    tshark -r "$out/$number/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
        -T fields -e ip.dst -e sip.r-uri | sort -u > "$out/$number/invite.tsv"
    python3 - "$out" "$number" "$target" "$trunk" "$selector" "$artifact" "$normalized" "$group" "$length" "$minimum" "$maximum" <<'PY'
import json
from pathlib import Path
import sys

out, number, target, trunk, selector, sha, normalized, group, length, minimum, maximum = sys.argv[1:]
out = Path(out)
result = json.loads((out / f'{number}.json').read_text())
route = result['selected']
expected_uri = f'sip:{normalized}@{target}:5060'
if number in ('7100', '7-100'):
    expected_uri = 'sip:7100@voice.example.invalid:5060'
    assert route["next_hop"] == f'sip:{target}:5060'
elif number == '720123':
    expected_uri += ';user=phone;x-policy=national;x-screened'
elif number in ('7522', '7512'):
    expected_uri = f'sip:{normalized}@tariff.example.invalid:5060;user=phone'
    assert route["next_hop"] == f'sip:{target}:5060'
invite = (out / number / 'invite.tsv').read_text().splitlines()
if (result['artifact_sha256'] != sha or route['outbound'] != trunk or route['selector'] != selector
        or result['normalized_number'] != normalized or route['uri'] != expected_uri
        or route.get('number_length') != (int(length) if length else None)
        or route.get('min_number_length') != (int(minimum) if minimum else None)
        or route.get('max_number_length') != (int(maximum) if maximum else None)
        or (route.get('group') or {}).get('id', '') != group or invite != [f'{target}\t{expected_uri}']):
    raise SystemExit(f'Unexpected routing decision or capture for {number}: {result}, {invite}')
reversed_result = json.loads((out / f'{number}-reversed.json').read_text())
for digest_key in ('artifact_sha256', 'profile_sha256'):
    result.pop(digest_key)
    reversed_result.pop(digest_key)
assert result == reversed_result, (result, reversed_result)
if number in ('5623', '5623456789'):
    assert any(candidate.get('min_number_length') == 5 and candidate['reason'] == 'number_length_mismatch'
               for candidate in result['discarded']), result
if number == '5623456':
    assert any(candidate.get('min_number_length') == 6 and candidate['reason'] == 'lower_precedence'
               for candidate in result['discarded']), result
if number in ('771234', '771', '77234', '77111'):
    assert route['manipulation'] == {'replace_prefix': {'from': '771', 'to': '55'},
                                     'applied': number != '77234'}, route
if number in ('7812345', '78123456', '781234', '7898765'):
    assert route['manipulation'] == {'regex_replace': {'pattern': '^78([0-9]{2})([0-9]{3,4})$',
                                                       'replacement': '$20$1'}, 'applied': number != '781234'}, route
assert result['original_number'] == number
assert result['ingress_normalization'] == {'remove_characters': '-.()',
                                           'number': number.translate(str.maketrans('', '', '-.()'))}
print(f'{number} -> {expected_uri} ({trunk}, {selector}{", grupo " + group if group else ""})')
PY
done | tee "$out/routes.txt"
for number in 7100 7-100 712345; do
    tshark -r "$out/$number/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
        -T fields -e udp.payload | sed -n '1p' > "$out/$number/headers.hex"
    tshark -r "$out/$number/call.pcap" -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.10' \
        -T fields -e udp.payload | sed -n '1p' > "$out/$number/ingress.hex"
    python3 - "$out/$number" <<'PY'
from pathlib import Path
import sys

folder = Path(sys.argv[1])
payload = (folder / 'ingress.hex').read_text().strip().replace(':', '')
(folder / 'ingress.sip').write_bytes(bytes.fromhex(payload))
PY
    python3 "$compiler" "$out/profile.json" --simulate-headers pbx "$out/$number/ingress.sip" \
        > "$out/$number/hmr-preview.json"
done
python3 - "$out" <<'PY' | tee "$out/hmr.txt"
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
for number, expected in [(number, ['x-lab-trace: caller', 'x-lab-marker: sbc', 'x-lab-class: verified', 'x-lab-route: internal']) for number in ('7100', '7-100')] + [
                         ('712345', [])]:
    payload = bytes.fromhex((out / number / 'headers.hex').read_text().strip().replace(':', ''))
    lines = payload.decode('ascii').lower().split('\r\n')
    headers = [line for line in lines if line.startswith('x-lab-')]
    if sorted(headers) != sorted(expected):
        raise SystemExit(f'Unexpected outbound headers for {number}: {headers}')
    preview = json.loads((out / number / 'hmr-preview.json').read_text())
    original = (out / number / 'ingress.sip').read_bytes().decode('utf-8')
    before, _, original_body = original.partition('\r\n\r\n')
    after, _, resulting_body = preview['result'].partition('\r\n\r\n')
    if preview['original'] != original or resulting_body != original_body or preview['errors']:
        raise SystemExit(f'HMR preview failed to preserve the original message or the body for {number}')
    if sorted(line.lower() for line in after.split('\r\n') if line.lower().startswith('x-lab-')) != sorted(headers):
        raise SystemExit(f'HMR preview differs from the outbound INVITE for {number}')
    structural = lambda section: [line for line in section.split('\r\n') if not line.lower().startswith('x-lab-')]
    if structural(before) != structural(after):
        raise SystemExit(f'HMR preview changed a SIP field outside its scope for {number}')
    expected_changes = {'added': ['x-lab-marker'], 'removed': ['x-lab-private'], 'changed': ['x-lab-class', 'x-lab-route']}
    if number == '712345':
        expected_changes = {'added': [], 'removed': ['x-lab-class', 'x-lab-private', 'x-lab-route', 'x-lab-trace'], 'changed': []}
    if any([entry['header'] for entry in preview[action]] != names for action, names in expected_changes.items()):
        raise SystemExit(f'HMR preview reported the wrong changes for {number}')
    print(f'{number}: {headers}')
PY
tshark -r "$out/7100/call.pcap" -Y 'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.dst == 192.168.56.10' \
    -T fields -e udp.payload | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read().replace(chr(58), chr(32))))' | grep -Ei '^x-lab-(reply|result|private-reply):' > "$out/hmr-response.txt"
tshark -r "$out/7100/call.pcap" -Y 'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == 192.168.56.30' \
    -T fields -e udp.payload | tr -d ':' | python3 -c 'import sys; sys.stdout.buffer.write(bytes.fromhex(sys.stdin.read()))' \
    > "$out/7100/trunk-response.sip"
python3 "$compiler" "$out/profile.json" --simulate-response-headers pbx 7100 "$out/7100/trunk-response.sip" \
    > "$out/7100/response-preview.json"
python3 - "$out" <<'PY'
import json
from pathlib import Path
import sys

out = Path(sys.argv[1])
preview = json.loads((out / "7100/response-preview.json").read_text())
captured = (out / "hmr-response.txt").read_text().splitlines()
expected = ["x-lab-reply: approved", "x-lab-result: normalized"]
assert sorted(line.lower() for line in captured) == expected, captured
assert preview["added"][0]["after"] == ["approved"]
assert preview["changed"][0]["before"] == ["raw"]
assert preview["changed"][0]["after"] == ["normalized"]
assert preview["removed"][0]["before"] == ["private"]
assert sorted(line.lower() for line in preview["result"].splitlines()
              if line.lower().startswith("x-lab-")) == expected
assert preview["original"].partition("\r\n\r\n")[2] == preview["result"].partition("\r\n\r\n")[2]
print("PASS: response preview matched the caller capture")
PY
printf 'SIP/2.0 200 OK\r\nContent-Length: 0\r\n\r\n' > "$out/not-invite.sip"
if python3 "$compiler" "$out/profile.json" --simulate-headers pbx "$out/not-invite.sip" \
    > "$out/hmr-error.json"; then
    echo 'HMR preview accepted a SIP response as an initial INVITE' >&2
    exit 1
fi
grep -F 'expected an initial INVITE' "$out/hmr-error.json"
python3 "$compiler" "$out/profile.json" --simulate pbx 8999 > "$out/8999.json"
cd -- "$out"
python3 - "$repo" <<'PY'
from pathlib import Path
import json
import sys

if json.loads(Path('8999.json').read_text())['selected'] is not None:
    raise SystemExit('Simulation selected an unconfigured number')
invite = (Path(sys.argv[1]) / 'lab/sipp/p0-uac.xml').read_text().split('</send>', 1)[0] + '</send>'
for name, code, number in (('403', 403, '7100'), ('404', 404, '8999'), ('bad-user', 400, '7x100'),
                           ('only-separators', 400, '().-'), ('too-many-digits', 400, '123456789012345678901'),
                           ('plain-trunk', 404, '7-100')):
    scenario = invite.replace('7000', number)
    Path(f'negative-{name}.xml').write_text(scenario + f'<recv response="{code}" timeout="3000"/>\n</scenario>\n')
PY
tcpdump --immediate-mode -ni lo -U -s0 -w denied.pcap 'udp port 5060' > denied-capture.log 2>&1 &
capture=$!
sleep .25
kill -0 "$capture"
for case in 403:40 404:10 bad-user:10 only-separators:10 too-many-digits:10 plain-trunk:41; do
    IFS=: read -r code octet <<< "$case"
    sipp 192.168.56.20:5060 -sf "negative-$code.xml" -i "192.168.56.$octet" -p 5060 \
        -m 1 -l 1 -trace_msg -timeout 7s -timeout_error > "negative-$code.log" 2>&1
done
kill -TERM "$capture"
wait "$capture"
capture=
tshark -r denied.pcap -Y 'sip.Method == "INVITE" && ip.src == 192.168.56.20' \
    -T fields -e sip.r-uri > denied-egress.txt
[[ ! -s denied-egress.txt ]]
echo 'PASS: 403 and 404 with no outbound INVITE' | tee -a routes.txt
echo 'PASS: invalid formatted users and a trunk without normalization produced no outbound INVITE'
