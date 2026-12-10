#!/usr/bin/env python3
"""Настройка учебного стенда Zabbix: группа узлов, хосты, шаблоны.

Скрипт идемпотентен: повторный запуск не создаёт дубликаты, а обновляет
существующие объекты. Использует только стандартную библиотеку Python 3.

Пример:
    python3 scripts/bootstrap.py --url http://localhost:8081
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

AGENT_TEMPLATES = ["Linux by Zabbix agent", "Template OS Linux by Zabbix agent"]
SNMP_TEMPLATES = ["Generic by SNMP", "Generic SNMP", "Network Generic Device by SNMP"]
WINDOWS_TEMPLATES = ["Windows by Zabbix agent", "Template OS Windows by Zabbix agent"]

AGENT_HOSTS = [
    {"host": "linux-web-01", "dns": "agent-linux-1", "template": AGENT_TEMPLATES},
    {"host": "linux-db-01", "dns": "agent-linux-2", "template": AGENT_TEMPLATES},
    {"host": "linux-app-01", "dns": "agent-linux-3", "template": AGENT_TEMPLATES},
]
SNMP_HOST = {"host": "core-switch", "dns": "snmp-sim", "community": "labpublic"}


class ApiError(RuntimeError):
    pass


class Zabbix:
    def __init__(self, url: str, timeout: int = 20) -> None:
        self.url = url.rstrip("/") + "/api_jsonrpc.php"
        self.timeout = timeout
        self.token: str | None = None
        self._id = 0

    def call(self, method: str, params: dict | None = None):
        self._id += 1
        payload = {"jsonrpc": "2.0", "method": method, "params": params or {}, "id": self._id}
        if self.token and method != "apiinfo.version":
            payload["auth"] = self.token
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json-rpc"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                body = json.load(response)
        except urllib.error.URLError as exc:
            raise ApiError(f"{method}: сервер недоступен ({exc})") from exc
        if "error" in body:
            error = body["error"]
            raise ApiError(f"{method}: {error.get('message')} — {error.get('data')}")
        return body["result"]

    def login(self, username: str, password: str) -> None:
        self.token = None
        try:
            self.token = self.call("user.login", {"username": username, "password": password})
        except ApiError:
            # Zabbix 6.x и раньше: параметр назывался user.
            self.token = self.call("user.login", {"user": username, "password": password})


def find_template(api: Zabbix, candidates: list[str]) -> str:
    for name in candidates:
        found = api.call("template.get", {"filter": {"host": [name]}, "output": ["templateid", "host"]})
        if found:
            return found[0]["templateid"]
    raise ApiError(f"не найден шаблон ни из списка: {', '.join(candidates)}")


def ensure_group(api: Zabbix, name: str) -> str:
    found = api.call("hostgroup.get", {"filter": {"name": [name]}, "output": ["groupid"]})
    if found:
        return found[0]["groupid"]
    created = api.call("hostgroup.create", {"name": name})
    return created["groupids"][0]


def ensure_host(api: Zabbix, spec: dict, group_id: str, template_id: str) -> str:
    found = api.call("host.get", {"filter": {"host": [spec["host"]]}, "output": ["hostid"]})
    interface = {
        "type": 1,
        "main": 1,
        "useip": 0,
        "ip": "",
        "dns": spec["dns"],
        "port": "10050",
    }
    if found:
        host_id = found[0]["hostid"]
        api.call("host.update", {"hostid": host_id, "templates": [{"templateid": template_id}]})
        return host_id
    created = api.call(
        "host.create",
        {
            "host": spec["host"],
            "name": spec["host"],
            "groups": [{"groupid": group_id}],
            "interfaces": [interface],
            "templates": [{"templateid": template_id}],
        },
    )
    return created["hostids"][0]


def ensure_snmp_host(api: Zabbix, spec: dict, group_id: str, template_id: str) -> str:
    found = api.call("host.get", {"filter": {"host": [spec["host"]]}, "output": ["hostid"]})
    if found:
        return found[0]["hostid"]
    created = api.call(
        "host.create",
        {
            "host": spec["host"],
            "name": spec["host"],
            "groups": [{"groupid": group_id}],
            "interfaces": [
                {
                    "type": 2,
                    "main": 1,
                    "useip": 0,
                    "ip": "",
                    "dns": spec["dns"],
                    "port": "161",
                    "details": {"version": 2, "community": spec["community"]},
                }
            ],
            "templates": [{"templateid": template_id}],
        },
    )
    return created["hostids"][0]


def main() -> int:
    parser = argparse.ArgumentParser(description="Наполнение учебного стенда Zabbix")
    parser.add_argument("--url", default="http://localhost:8081", help="адрес веб-интерфейса")
    parser.add_argument("--user", default="Admin")
    parser.add_argument("--password", default="zabbix")
    parser.add_argument("--snmp-community", default="labpublic")
    parser.add_argument("--windows-ip", help="IP рабочей станции Windows (необязательно)")
    parser.add_argument("--group", default="Portfolio / Lab")
    args = parser.parse_args()

    api = Zabbix(args.url)
    api.login(args.user, args.password)
    print(f"API {args.url}: версия {api.call('apiinfo.version')}")

    group_id = ensure_group(api, args.group)
    templates = {
        "agent": find_template(api, AGENT_TEMPLATES),
        "snmp": find_template(api, SNMP_TEMPLATES),
    }

    for spec in AGENT_HOSTS:
        host_id = ensure_host(api, spec, group_id, templates["agent"])
        print(f"  хост {spec['host']:<14} agent  id={host_id}")

    snmp_spec = dict(SNMP_HOST, community=args.snmp_community)
    host_id = ensure_snmp_host(api, snmp_spec, group_id, templates["snmp"])
    print(f"  хост {snmp_spec['host']:<14} snmp   id={host_id}")

    if args.windows_ip:
        windows = {
            "host": "workstation-01",
            "dns": args.windows_ip,
            "ip": args.windows_ip,
        }
        found = api.call("host.get", {"filter": {"host": [windows["host"]]}, "output": ["hostid"]})
        if not found:
            api.call(
                "host.create",
                {
                    "host": windows["host"],
                    "name": windows["host"],
                    "groups": [{"groupid": group_id}],
                    "interfaces": [
                        {"type": 1, "main": 1, "useip": 1, "ip": windows["ip"], "dns": "", "port": "10050"}
                    ],
                    "templates": [{"templateid": find_template(api, WINDOWS_TEMPLATES)}],
                },
            )
        print(f"  хост {windows['host']:<14} agent  ip={windows['ip']}")

    api.call("user.logout")
    print("Готово. Откройте Monitoring → Hosts и дождитесь зелёного ZBX.")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except ApiError as error:
        print(f"ОШИБКА: {error}", file=sys.stderr)
        sys.exit(1)
