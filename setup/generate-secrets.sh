#!/bin/sh
# Creates the secret files Authelia and Forgejo read (authelia/authelia/secrets/, forgejo/secrets/), and
# copies the example users file. Existing files are never overwritten, so it is safe to run again.
#
#   ./setup/generate-secrets.sh
#
# Needs: openssl, docker (for the OIDC key pair). Run from the repository root.
set -eu

S=authelia/authelia/secrets
AUTHELIA_IMAGE=$(sed -n 's/^ *image: *\(authelia\/.*\)/\1/p' authelia/docker-compose.yaml)

umask 077
mkdir -p "$S/oidc" forgejo/secrets

random() {
    [ -s "$1" ] && { echo "keep    $1"; return; }
    openssl rand -hex 64 > "$1"
    echo "created $1"
}

random "$S/session_secret"
random "$S/session_redis_password"
random "$S/storage_encryption_key"
random "$S/reset_password_jwt_secret"
random "$S/oidc_hmac_secret"
random forgejo/secrets/secret_key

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
echo "The same goes for forgejo/secrets/secret_key and the secrets stored in Forgejo."
echo "Still to fill in:"
# find instead of "grep -r --exclude": the small grep of Alpine Linux does not know that option
left=$(find . \( -name .git -o -path ./setup \) -prune -o -type f ! -name '*.example' ! -name '*.md' \
    -exec grep -lE 'CHANGEME|example\.com' {} + || true)
echo "${left:-  nothing, all placeholders replaced}"
