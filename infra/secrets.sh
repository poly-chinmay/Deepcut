#!/bin/sh
# Fills the secrets that Terraform can't make by itself: certificates and the way to send mail. Run it once, after the first
# terraform apply, and again when the pooler's certificate runs out (after 2 years) or to change the key for mail.
#   infra/secrets.sh us-east-1
set -eu
region=${1:?usage: infra/secrets.sh REGION}
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
put() { aws secretsmanager put-secret-value --region "$region" --secret-id "deepcut/$1" --secret-string "file://$2" > /dev/null; echo "saved: $1"; }

curl -fsS "https://truststore.pki.rds.amazonaws.com/$region/$region-bundle.pem" -o "$work/database_ca"

# A certificate authority that lives for this one certificate: its key is thrown away at the end.
openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 730 -subj "/CN=Deepcut pooler" -addext keyUsage=critical,keyCertSign,cRLSign -keyout "$work/ca.key" -out "$work/pooler_ca" 2> /dev/null
openssl req -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -subj "/CN=pooler.deepcut.internal" -keyout "$work/key" -out "$work/csr" 2> /dev/null
printf 'subjectAltName=DNS:pooler.deepcut.internal\nextendedKeyUsage=serverAuth\n' > "$work/ext"
openssl x509 -req -in "$work/csr" -CA "$work/pooler_ca" -CAkey "$work/ca.key" -CAcreateserial -days 730 -extfile "$work/ext" -out "$work/crt" 2> /dev/null
python3 -c 'import json, sys; print(json.dumps({"crt": open(sys.argv[1]).read(), "key": open(sys.argv[2]).read()}))' "$work/crt" "$work/key" > "$work/pooler_tls"

# SES takes a password that is worked out from the key of the user deepcut-mail.
aws iam create-access-key --user-name deepcut-mail > "$work/access"
python3 - "$region" "$work/access" > "$work/mail" <<'PY'
import base64, hashlib, hmac, json, sys
region, key = sys.argv[1], json.load(open(sys.argv[2]))["AccessKey"]
# https://docs.aws.amazon.com/ses/latest/dg/smtp-credentials.html
signed = ("AWS4" + key["SecretAccessKey"]).encode()
for part in ("11111111", region, "ses", "aws4_request", "SendRawEmail"): signed = hmac.new(signed, part.encode(), hashlib.sha256).digest()
print(json.dumps({"url": f"smtps://{key['AccessKeyId']}@email-smtp.{region}.amazonaws.com:465", "password": base64.b64encode(b"\x04" + signed).decode()}))
PY

for s in database_ca pooler_ca pooler_tls mail; do put "$s" "$work/$s"; done
echo "Older keys of deepcut-mail, if any, still work. Delete them when the worker runs with the new one: aws iam list-access-keys --user-name deepcut-mail"
