#!/bin/bash
set -eu
umask 077
cd "$1"
openssl req -x509 -newkey rsa:2048 -nodes -days 5 -subj /CN=GatewayLab -keyout ca.key -out ca.pem 2>/dev/null
for who in broker edge monitor;do
 openssl req -newkey rsa:2048 -nodes -keyout "$who.key" -out "$who.csr" -subj "/CN=$who" 2>/dev/null
 if [ "$who" = broker ]; then
 printf 'subjectAltName=IP:127.0.0.1,IP:10.0.2.2,DNS:localhost\nextendedKeyUsage=serverAuth\n' > ext
 else echo extendedKeyUsage=clientAuth > ext; fi
 openssl x509 -req -days 3 -in "$who.csr" -CA ca.pem -CAkey ca.key -CAcreateserial -extfile ext -out "$who.pem" 2>/dev/null
done
