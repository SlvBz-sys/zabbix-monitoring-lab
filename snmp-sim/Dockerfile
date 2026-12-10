FROM alpine:3.20

RUN apk add --no-cache net-snmp net-snmp-tools \
    && mkdir -p /var/lib/net-snmp

COPY snmpd.conf /etc/snmp/snmpd.conf
COPY snmpd-entrypoint.sh /usr/local/bin/snmpd-entrypoint.sh
RUN chmod +x /usr/local/bin/snmpd-entrypoint.sh

EXPOSE 161/udp

ENTRYPOINT ["/usr/local/bin/snmpd-entrypoint.sh"]
