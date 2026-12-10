#!/bin/sh
# Подставляет community из переменной окружения, если она задана,
# и запускает snmpd в foreground.
set -eu

CONF=/etc/snmp/snmpd.conf
if [ -n "${SNMP_COMMUNITY:-}" ]; then
  sed -i "s/labpublic/${SNMP_COMMUNITY}/g" "$CONF"
fi

exec snmpd -f -Lo -C -c "$CONF"
