#!/bin/sh
# In the container "certificate": asks for a certificate, and twice a day whether it is time for the next. After trouble it waits longer each
# time, because Let's Encrypt allows only five failures an hour.
wait=900
while :; do
    if /lego run --accept-tos --domains "$DOMAIN" --key-type EC256 --http --http.webroot /run/certificate/webroot --path /run/certificate/lego; then wait=900; sleep 43200 & wait $!
    else
        # An account that was only half made when something broke would fail forever, so begin again with a new one.
        [ -e "/run/certificate/lego/certificates/$DOMAIN.crt" ] || rm -rf /run/certificate/lego/accounts
        sleep "$wait" & wait $!; wait=$((wait < 14400 ? wait * 2 : 14400))
    fi
done
