#!/usr/bin/env bash
# Generate a short-lived CA and peer certificates for isolated SIP labs.
set -euo pipefail
umask 077
d=${1:?use an existing PKI directory}
authority=${2:?set the CA common name}
shift 2

openssl req -new -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$authority" \
    -days 1 -addext 'keyUsage=critical,keyCertSign,cRLSign' -keyout "$d/ca-key.pem" -out "$d/ca.pem"
printf 'basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\nextendedKeyUsage=serverAuth,clientAuth\n' > "$d/extensions.cnf"
for peer in "$@"; do
    openssl req -new -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=$peer" \
        -keyout "$d/$peer-key.pem" -out "$d/$peer.csr"
    openssl x509 -req -in "$d/$peer.csr" -CA "$d/ca.pem" -CAkey "$d/ca-key.pem" -CAcreateserial \
        -days 1 -extfile "$d/extensions.cnf" -out "$d/$peer.pem"
done
