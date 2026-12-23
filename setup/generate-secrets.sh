#!/bin/sh
# Creates the secret files Authelia reads (authelia/authelia/secrets/), and copies the example
# users file. Existing files are never overwritten, so it is safe to run again.
#
#   ./setup/generate-secrets.sh
#
# Needs: openssl, docker (for the OIDC key pair). Run from the repository root.
set -eu

S=authelia/authelia/secrets
AUTHELIA_IMAGE=$(sed -n 's/^ *image: *\(authelia\/.*\)/\1/p' authelia/docker-compose.yaml)

umask 077
mkdir -p "$S/oidc"

random() {
    [ -s "$S/$1" ] && { echo "keep    $S/$1"; return; }
    openssl rand -hex 64 > "$S/$1"
    echo "created $S/$1"
}

random session_secret
random session_redis_password
random storage_encryption_key
random reset_password_jwt_secret
random oidc_hmac_secret

if [ ! -s "$S/smtp_password" ]; then
    echo CHANGEME_SMTP_PASSWORD > "$S/smtp_password"
    echo "created $S/smtp_password  <- put your mail account's password in there"
fi

if [ ! -s "$S/oidc/private.pem" ]; then
    docker run --rm --network none -u "$(id -u):$(id -g)" -v "$PWD/$S/oidc:/keys" \
        "$AUTHELIA_IMAGE" authelia crypto pair rsa generate --bits 2048 --directory /keys >/dev/null
    echo "created $S/oidc/private.pem (OIDC signing key)"
else
    echo "keep    $S/oidc/private.pem"
fi

if [ ! -e authelia/authelia/users_database.yml ]; then
    cp authelia/authelia/users_database.yml.example authelia/authelia/users_database.yml
    echo "created authelia/authelia/users_database.yml  <- set a password hash"
fi

echo
echo "Back up $S/storage_encryption_key: without it, Authelia's database cannot be read."
echo "Still to fill in:"
grep -rlnE 'CHANGEME|example\.com' --exclude='*.example' --exclude='*.md' --exclude-dir=.git --exclude-dir=setup . \
    || echo "  nothing, all placeholders replaced"
