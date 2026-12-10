# zabbix-monitoring-lab

[![compose-check](https://github.com/SlvBz-sys/zabbix-monitoring-lab/actions/workflows/compose-check.yml/badge.svg)](https://github.com/SlvBz-sys/zabbix-monitoring-lab/actions/workflows/compose-check.yml)

Учебный стенд мониторинга: Zabbix 7.0 LTS + PostgreSQL 16 в Docker Compose.
Пять наблюдаемых узлов, пассивные проверки через агентов, опрос сетевого
устройства по SNMP v2c и автоматическая настройка через API.

Стенд поднимается одной командой и проверен целиком: контейнеры, регистрация
узлов, сбор данных, срабатывание триггера при падении агента.

![Список узлов](img/01-hosts.png)

## Что внутри

| Сервис | Образ | Роль |
| --- | --- | --- |
| `db` | `postgres:16-alpine` | база Zabbix, healthcheck через `pg_isready` |
| `zabbix-server` | `zabbix-server-pgsql:alpine-7.0-latest` | сервер опроса, порт 10051 |
| `zabbix-web` | `zabbix-web-nginx-pgsql:alpine-7.0-latest` | веб-интерфейс, `localhost:8081` |
| `agent-linux-1..3` | `zabbix-agent2:alpine-7.0-latest` | три Linux-узла, порт 10050 |
| `agent-server` | `zabbix-agent2:alpine-7.0-latest` | агент для самого сервера, делит netns с `zabbix-server` |
| `snmp-sim` | сборка из `snmp-sim/` | эмуляция коммутатора: net-snmp, community `labpublic` |

Наблюдаемые узлы: `Zabbix server`, `linux-web-01`, `linux-db-01`,
`linux-app-01`, `core-switch` (SNMP).

## Схема

```mermaid
flowchart LR
    WEB[zabbix-web :8081] --> SRV[zabbix-server]
    SRV --> DB[(postgres 16)]
    SRV -->|10050 passive| A1[linux-web-01]
    SRV -->|10050 passive| A2[linux-db-01]
    SRV -->|10050 passive| A3[linux-app-01]
    SRV -->|161 SNMPv2c| SW[core-switch]
    AS[agent-server] -.->|netns: service| SRV
```

Подсеть стенда — `172.28.0.0/24`, имена контейнеров резолвятся между собой
по DNS Docker.

## Быстрый старт

```bash
git clone https://github.com/SlvBz-sys/zabbix-monitoring-lab.git
cd zabbix-monitoring-lab
cp .env.example .env          # при необходимости поменяйте пароль БД
docker compose up -d --build  # первый запуск: инициализация схемы БД ~30 с
python3 scripts/bootstrap.py  # узлы, группа, шаблоны
```

Веб-интерфейс: <http://localhost:8081>, учётка по умолчанию `Admin / zabbix`.
Смените пароль сразу после первого входа.

`bootstrap.py` идемпотентен: повторный запуск не создаёт дубликаты, а обновляет
шаблоны у существующих узлов.

```text
$ python3 scripts/bootstrap.py
API http://localhost:8081: версия 7.0.32
  хост linux-web-01   agent  id=10683
  хост linux-db-01    agent  id=10684
  хост linux-app-01   agent  id=10685
  хост core-switch    snmp   id=10686
Готово. Откройте Monitoring → Hosts и дождитесь зелёного ZBX.
```

## Как устроено

- **Пассивные проверки.** Сервер сам опрашивает агентов по TCP/10050, поэтому
  в `host.create` интерфейс указывает на DNS-имя контейнера (`agent-linux-1`),
  а не на IP: адреса в bridge-сети меняются при пересоздании.
- **`ZBX_SERVER_HOST` и `ZBX_SERVER_ACTIVE`.** Первый нужен для пассивных
  проверок и списка разрешённых адресов, второй — для активных, когда агент
  сам подключается к серверу на 10051.
- **Агент для самого сервера.** Контейнер `agent-server` запущен с
  `network_mode: "service:zabbix-server"` и слушает `127.0.0.1:10050` в общем
  сетевом пространстве. Встроенный хост `Zabbix server` сразу становится
  доступным, и в интерфейсе нет вечного «сервер недоступен».
- **SNMP.** `snmpd` в контейнере отдаёт MIB-2 по community `labpublic`, ACL
  ограничен подсетью `172.28.0.0/24`. Наружу порт опубликован как
  `1161:161/udp` — можно проверить руками: `snmpwalk -v2c -c labpublic localhost:1161 system`.
- **Ожидание БД.** У `db` есть healthcheck, а `zabbix-server` стартует только
  после `service_healthy`: без этого сервер падает при первом запуске, пока
  PostgreSQL ещё поднимает кластер.

## Проверка

Состояние узлов через API:

```bash
curl -s -X POST http://localhost:8081/api_jsonrpc.php \
  -H 'Content-Type: application/json-rpc' \
  -d '{"jsonrpc":"2.0","method":"user.login","params":{"username":"Admin","password":"zabbix"},"id":1}'
```

Дальше с полученным токеном:

```bash
curl -s -X POST http://localhost:8081/api_jsonrpc.php \
  -H 'Content-Type: application/json-rpc' \
  -d '{"jsonrpc":"2.0","method":"host.get","params":{"output":["host"],"selectInterfaces":["available"]},"auth":"<TOKEN>","id":2}'
```

`available: 1` — узел опрашивается. Проверка идёт и через интерфейс:
Monitoring → Hosts (колонка Availability), Latest data, Graphs.

![График загрузки CPU](img/03-graph-cpu.png)

## Алерты

Триггеры приходят вместе с шаблонами — отдельно настраивать ничего не нужно.
Проверка «на живом»: остановить один агент и подождать, пока сработает
`Zabbix agent is not available` (по умолчанию — 3 минуты недоступности).

```bash
docker stop zbx-agent-3      # через ~3 минуты: проблема + красный ZBX
docker start zbx-agent-3     # проблема закрывается автоматически
```

Агент лежит — узел красный, в Problems висит триггер Average:

![Узел недоступен](img/04-hosts-down.png)
![Сработавший триггер](img/05-problem.png)

Уведомления наружу в стенде не настроены: для этого нужен SMTP/Telegram
media type и действие (Actions → Trigger actions).

## Подключение Windows-ПК

Стенд рассчитан и на Windows-агент: контейнер с Windows не собрать, поэтому
это отдельный шаг на реальной машине.

```powershell
# имя агента должно совпадать с техническим именем хоста в Zabbix
msiexec /i zabbix_agent2-7.0.0-windows-amd64.msi /qn ^
  SERVER=127.0.0.1 SERVERACTIVE=127.0.0.1 HOSTNAME=workstation-01

New-NetFirewallRule -DisplayName "Zabbix agent 2" -Direction Inbound `
  -Protocol TCP -LocalPort 10050 -Action Allow
```

`127.0.0.1` в примере — адрес, по которому Windows-машина видит сервер
Zabbix (замените на IP хоста со стендом, если сервер не на этой же машине).
Затем создайте узел с шаблоном Windows:

```bash
python3 scripts/bootstrap.py --windows-ip 192.168.1.50
```

## Грабли

1. **Узел создан, но ZBX серый.** Интерфейс должен указывать на DNS-имя
   контейнера или на реальный IP. `127.0.0.1` внутри контейнера сервера —
   это сам сервер, а не агент.
2. **`cannot send list of active checks` в логе сервера.** Агент не знает,
   куда отправлять активные проверки: проверьте `ZBX_SERVER_ACTIVE` и что в
   хосте включён интерфейс агента.
3. **Смена `POSTGRES_PASSWORD` после первого старта ничего не меняет.** Пароль
   применяется только при инициализации кластера в томе `db-data`. Сброс:
   `docker compose down -v` (вместе с историей).
4. **`apiinfo.version` вызывается без авторизации.** Если передать `auth`,
   API отвечает `Invalid params` — это первое, на чём спотыкается скрипт.
5. **Время в интерфейсе не совпадает с локальным.** Часовой пояс веб-морды
   задаётся `PHP_TZ` (в примере `Europe/Moscow`), а не TZ контейнера сервера.
6. **Сервер стартует раньше базы и падает.** Лечится `depends_on` с
   `condition: service_healthy` у PostgreSQL и healthcheck'ом `pg_isready`.
7. **SNMP-узел серый при рабочем `snmpwalk` с хоста.** Community в Zabbix и
   ACL в `snmpd.conf` должны совпадать; по умолчанию разрешена только
   подсеть `172.28.0.0/24`.

## Остановка и очистка

```bash
docker compose down       # остановить, данные сохранить
docker compose down -v    # остановить и удалить том с базой
```

## Структура

```text
.
├── compose.yaml
├── .env.example
├── snmp-sim/
│   ├── Dockerfile
│   ├── snmpd.conf
│   └── snmpd-entrypoint.sh
├── scripts/
│   └── bootstrap.py
├── img/
└── .github/workflows/compose-check.yml
```

CI проверяет `docker compose config` и синтаксис `bootstrap.py` при каждом пуше.

## Лицензия

MIT, см. [LICENSE](LICENSE).
