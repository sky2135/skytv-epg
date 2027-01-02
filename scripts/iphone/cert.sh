#!/bin/bash
# A certificate for the made-up https names. The simulated iPhone is told to trust it. $1: folder, the rest: names.
cd "$1" || exit 1; shift
names=$(printf 'DNS:%s,' "$@"); names=${names%,}
openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 30 -subj "/CN=Walk" -keyout key.pem -out cert.pem \
  -addext "subjectAltName=$names" -addext "extendedKeyUsage=serverAuth" -addext "basicConstraints=critical,CA:TRUE" 2>/dev/null
