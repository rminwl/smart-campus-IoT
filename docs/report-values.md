# 설계 문서용 값 정리 (저장소 실측)

- 기준: 커밋 `3b79681` (2026-12-11), 채점 리포트 `grade-report/report.md`·`report.json` (2026-12-13 23:29 생성, 키트 채점기 v1.3.1, public)
- 리포트는 경보 구간 상태 DB 복원(design-notes 5절)을 넣은 작업 트리로 돌린 결과다. 그 전에 `3b79681` 을 GitHub 에서 새로 clone 한 사본(`.env` 없음)으로도 70/70 을 확인했다.
- 근거 표기는 `파일:줄`. 코드·설정에 없으면 **없음**.
- 실행 중인 스택에서 확인한 값은 "실행 확인"으로 표시했다 (`docker compose logs sim`, `simctl list`).

---

## A. 기본 정보

| 항목 | 값 | 근거 |
|---|---|---|
| 학번 | 202302920 | `sim.yaml:4`, `compose.yaml:29`, `compose.yaml:40`, `grading.json:2` |
| prefix | `inu/s84d8` | sim 로그 첫 줄 (실행 확인): `# sensor-sim 1.3.0  student=202302920  prefix=inu/s84d8  broker=mosquitto:1883  time_scale=30.0  sim_start=월 09:00`. 설정 쪽은 `sim.yaml:15` (`auto`), `compose.yaml:41` |
| 방 목록·정원 | lab1 33명 · r405 57명 · r203 20명 | sim 로그 둘째 줄 (실행 확인): `# rooms: lab1(정원 33), r405(정원 57), r203(정원 20)`. 저장소 파일에는 **없음** (학번으로 생성, 코드에 하드코딩하지 않음: `app/config.py:3`) |
| 방 개수 | 3 | `sim.yaml:17` |
| 기기 구성 | env 2 · co2 2 · occupancy 1 · door 1 · power 1 · imu 1 · vent 1 = **합계 9대** | `sim.yaml:23-29` |
| 기기 배치 | lab1: co2-01, door-01, vent-01 / r405: env-01, co2-02, power-01 / r203: env-02, occupancy-01, imu-01 | sim 로그 (실행 확인) |
| imu 샘플링 | 50 Hz, 10개씩 묶어 초당 5 메시지 | `sim.yaml:41-42` |
| time_scale | 30 (실제 1초 = 시뮬레이션 30초) | `sim.yaml:18` |
| sim 시작 시각 | 월 09:00 | `sim.yaml:19` |

## B. 아키텍처

### B-1. compose 서비스

| 서비스 | image / build | ports | networks | volumes | environment 변수 이름 | 근거 |
|---|---|---|---|---|---|---|
| mosquitto | image `eclipse-mosquitto:2` | **없음** | internal | mosquitto.conf, acl, entrypoint.sh (모두 `:ro`) | SIM_PW, BRIDGE_PW, GRADER_PW | `compose.yaml:9-22` |
| sim | build `./sensor-sim` | **없음** | internal | `./sim.yaml:/config/sim.yaml:ro` | STUDENT_ID, BROKER_USERNAME, BROKER_PASSWORD | `compose.yaml:24-34` |
| app | build `./app` | `8000:8000` | internal | `appdata:/data` | STUDENT_ID, TOPIC_PREFIX, MQTT_HOST, MQTT_PORT, MQTT_USER, MQTT_PW, JWT_SECRET, VIEWER_PW, MANAGER_PW, DB_PATH | `compose.yaml:36-54` |
| (네트워크) | `internal` 하나 | | | | | `compose.yaml:56-57` |
| (볼륨) | `appdata` 하나 | | | | | `compose.yaml:58-59` |

- 앱 실행: `uvicorn main:app --host 0.0.0.0 --port 8000` (워커 1개), `app/Dockerfile:10`. 베이스 이미지 `python:3.12-slim`, `app/Dockerfile:1`.
- 라이브러리: fastapi 0.115.6, uvicorn 0.34.0, paho-mqtt 2.1.0, PyJWT 2.10.1, `app/requirements.txt:1-4`.

### B-2. 구간별

| 구간 | 프로토콜 | 포트 | 상대 이름 | 인증 | ACL (그 계정의 토픽) | 근거 |
|---|---|---|---|---|---|---|
| sim → 브로커 | MQTT 3.1.1 / TCP. 데이터 QoS 0 (door·vent 는 QoS 1), status 는 QoS 1 + retain | 1883 (내부) | `mosquitto:1883` | MQTT 계정 `sim` | write `inu/s84d8/+/+/+`, write `…/+/+/+/status`, write `…/+/vent/+/ack`, **readwrite** `…/+/vent/+/cmd` | `sim.yaml:7-8`, `sim.yaml:36`, `compose.yaml:30-31`, `mosquitto/acl:8-12`. QoS 는 sim 로그 (실행 확인: door·vent `qos=1`, 나머지 `qos=0`) |
| 브로커 → app (수집) | MQTT 3.1.1, QoS 1 구독 | 1883 (내부) | `mosquitto:1883` (MQTT_HOST, MQTT_PORT) | MQTT 계정 `bridge` | read `inu/s84d8/#`, write `inu/s84d8/+/vent/+/cmd` | `compose.yaml:42-45`, `mosquitto/acl:15-17`, `app/mqtt_bridge.py:25` |
| app → 기기 (명령) | MQTT QoS 1 `…/vent/<id>/cmd`, 응답 `…/ack` | 1883 (내부) | `mosquitto` | `bridge` | 위와 같음 (cmd 쓰기만 가능) | `app/commands.py:70-75`, `mosquitto/acl:17` |
| 채점기 → 브로커 | MQTT | 1883 (내부) | `mosquitto` | MQTT 계정 `grader` | read `inu/s84d8/#` | `mosquitto/acl:20-21`, `grading.json:9` |
| 브라우저 → app (REST) | HTTP/1.1 JSON | **8000 (호스트 공개)** | `localhost:8000` | JWT Bearer (`Authorization` 헤더) | 해당 없음 | `compose.yaml:38`, `app/auth.py:41-45` |
| app → 브라우저 (실시간) | SSE `text/event-stream` | 8000 | `/api/v1/events` | JWT, `?token=` 쿼리 | 해당 없음 | `app/main.py:137-144` |
| app ↔ DB | SQLite 파일 I/O | 해당 없음 | `/data/app.db` | 없음 (컨테이너 파일) | 해당 없음 | `compose.yaml:49`, `app/db.py:1` |

브로커 설정:
- `listener 1883` (`mosquitto/mosquitto.conf:11`)
- `allow_anonymous false` (`:14`)
- `password_file /mosquitto/data/passwd` (`:17`)
- `acl_file` (`:20`)
- `persistence false` (`:24`)

계정 파일(`sim`, `bridge`, `grader`)은 브로커가 시작할 때 환경 변수로 만든다 (`mosquitto/entrypoint.sh:16-18`).

### B-3. 앱의 MQTT 클라이언트

| 항목 | 값 | 근거 |
|---|---|---|
| client_id | `app-bridge-inu-s84d8` (`app-bridge-` + prefix 의 `/` 를 `-` 로), 환경 변수 MQTT_CLIENT_ID 로 바꿀 수 있음 | `app/config.py:16` |
| clean_session | False (고정 client_id 로 세션 유지) | `app/mqtt_bridge.py:25`, `app/config.py:15` |
| 프로토콜 | MQTT v3.1.1 | `app/mqtt_bridge.py:25` |
| keepalive | 30초 | `app/mqtt_bridge.py:38` |
| 자동 재접속 | 1초 ~ 10초 | `app/mqtt_bridge.py:27` |
| 구독 토픽·QoS | `inu/s84d8/+/+/+` QoS 1, `inu/s84d8/+/+/+/status` QoS 1, `inu/s84d8/+/vent/+/ack` QoS 1 (cmd 는 구독 안 함) | `app/mqtt_bridge.py:22-23` |
| 구독 위치 | `on_connect` 안 (재접속마다 다시 구독) | `app/mqtt_bridge.py:46-53` |
| 수신 스레드 처리 | paho 스레드에서는 수신 시각만 찍고 `call_soon_threadsafe` 로 이벤트 루프에 넘김 | `app/mqtt_bridge.py:64-66` |
| 송신 큐 | `max_inflight_messages_set(100)`, `max_queued_messages_set(0)` (무제한) | `app/mqtt_bridge.py:28-29` |
| (참고) sim 의 keepalive | 30초 | `sim.yaml:13` |

### B-4. DB

| 항목 | 값 | 근거 |
|---|---|---|
| 종류 | SQLite (WAL, `synchronous=NORMAL`) | `app/db.py:1`, `app/db.py:50-51` |
| 저장 위치 | `/data/app.db` → 볼륨 `appdata` | `compose.yaml:49-51`, `app/config.py:18` |
| 테이블 `readings` | device_id TEXT, seq INTEGER, ts INTEGER, received_at INTEGER, data TEXT(JSON), **UNIQUE(device_id, seq)**, 인덱스 (device_id, received_at) | `app/db.py:16-24` |
| 테이블 `alerts` | num INTEGER PK, alert_id TEXT UNIQUE, type, device_id, room, started_at, created_at, message, 인덱스 (created_at) | `app/db.py:25-35` |
| 연결 | 쓰기 1개 + 읽기 1개 (각각 잠금) | `app/db.py:40-46` |

## C. 신뢰성 설계

### 1) 중복 제거
- **키**: `(device_id, seq)`
- **1차, 메모리**: 기기별 seq 집합 `seen`. 처음 본 seq 만 저장·경보·SSE 로 보낸다 (`app/ingest.py:79-86`).
- **최종, DB**: `UNIQUE (device_id, seq)` (`app/db.py:22`) + `INSERT OR IGNORE` (`app/db.py:63-65`).
- **재시작 복원**: DB 에서 seq 집합을 다시 읽는다 (`app/db.py:77-82`, `app/main.py:44`).
- 중복 건수를 센다: `stats["duplicate"]` (`app/ingest.py:84`).

### 2) 입력 검증
검사 항목 (`app/validate.py`):

| 검사 | 내용 | 근거 |
|---|---|---|
| JSON | JSON 객체가 아니면 버림 | `app/validate.py:24-29` |
| 필수 키 | device_id, seq, ts, data | `app/validate.py:30-32` |
| 기기 일치 | device_id 가 토픽의 기기와 같아야 함 | `app/validate.py:33-34` |
| 타입 | seq 정수, ts 숫자, data 객체. bool·문자열·NaN 은 숫자로 보지 않음 | `app/validate.py:17-19`, `app/validate.py:36-37` |
| 빈 data | 버림 | `app/validate.py:44-45` |
| 종류별 필수 필드 | env: temperature·humidity / co2: co2 / occupancy: count·capacity / power: power·energy / door·vent: state / imu: samples | `app/validate.py:10-13` |
| state 값 | door `open`·`closed`, vent `on`·`off` | `app/validate.py:14` |
| 범위 | temperature −40~85, humidity 0~100, co2 0~10000, count 0~1000, capacity 0~1000, power 0~20000, energy 0 이상 | `app/validate.py:5-8` |
| imu | 샘플마다 숫자 6개, 가속도 \|a\| ≤ 16 g, 자이로 ≤ 2000 deg/s | `app/validate.py:51-60` |

- **순서**: 검증(`app/ingest.py:74-78`) → 중복 제거(`:79-86`) → 저장 큐(`:93`) → 상태(`:96`) → 경보(`:97-98`) → SSE(`:99-101`). 검증이 저장·경보·SSE 보다 **앞에 있다**.
- **버린 메시지 수**: 이유별로 센다, `stats["invalid:<이유>"]` (`app/ingest.py:77`, `app/ingest.py:26`). `/api/v1/stats` 로 볼 수 있다 (`app/main.py:148`).

### 3) stale

| 항목 | 값 | 근거 |
|---|---|---|
| 기준 | 기본 30초 (env·co2·occupancy·power·imu), vent 90초, door 판정 안 함 | `app/config.py:32-33` |
| 판정 주기 | 1초 타이머. 데이터·status 메시지가 오면 그때도 바로 다시 판정 | `app/config.py:34`, `app/ingest.py:116-122`, `app/ingest.py:103-105` |
| 시각 기준 | 서버 수신 시각 (`received_at`). 기기 ts 는 쓰지 않음 | `app/mqtt_bridge.py:65`, `app/config.py:54-56`, `app/devices.py:28` |
| 기준점 | max(마지막 데이터, 다시 online 된 시각, 처음 본 시각) | `app/devices.py:41-42` |
| 우선순위 | offline > stale > online | `app/devices.py:28`, `app/devices.py:36-42` |
| 통보 | 상태가 바뀔 때만 SSE `status` 이벤트 | `app/ingest.py:107-114` |

### 4) offline
- `…/<id>/status` 토픽의 payload 가 `online` 또는 `offline` 이면 그대로 conn 에 기록한다. 그 밖의 값(retain 을 지우는 빈 payload 등)은 무시한다 (`app/ingest.py:55-66`).
- 마지막 status 가 `offline`(LWT 포함)이면 offline 으로 판정한다 (`app/devices.py:30`, `app/devices.py:36-37`).
- status 토픽의 방·토픽을 정본으로 쓴다 (`app/devices.py:58-60`).
- **retain**: 기기가 status 를 QoS 1 + retain 으로 보낸다 (`sim.yaml:36`). 그래서 앱이 늦게 구독해도 마지막 상태를 바로 받는다. 앱 쪽에는 retain 을 따로 다루는 코드가 **없음** (구독만 한다).
- 브로커는 `persistence false` 라서, 브로커를 재시작하면 retain 이 사라진다 (`mosquitto/mosquitto.conf:24`).

### 5) 경보

임계값:

| 종류 | 조건 | 근거 |
|---|---|---|
| overheat | temperature ≥ 30.0 | `app/config.py:39`, `app/alerts.py:24-26` |
| co2_high | co2 ≥ 2500 | `app/config.py:40`, `app/alerts.py:27-29` |
| overload | power ≥ 600 | `app/config.py:41`, `app/alerts.py:30-32` |
| over_capacity | count > capacity | `app/alerts.py:33-35` |
| fall | 샘플 하나라도 √(ax²+ay²+az²) ≥ 2.5 g | `app/config.py:42`, `app/alerts.py:36-39` |
| door_open_long | open 후 closed 없이 120초 | `app/config.py:38`, `app/alerts.py:97-109` |

- **구간 병합 60초**: (device_id, 종류)마다 구간 하나를 둔다 (`app/alerts.py:55`). 조건을 만족하지 않는 메시지가 오면 구간이 끝난다 (`ended_at`). 끝난 지 60초 안에 다시 만족하면 같은 구간으로 이어 보고, 경보를 새로 만들지 않는다 (`app/config.py:37`, `app/alerts.py:69-78`).
- **door_open_long 타이머**: 1초 타이머 `tick` (`app/ingest.py:123-124`, `app/config.py:34`). 구간 시작 시각은 open 시각 + 120초다 (`app/alerts.py:108`). 120초 판정 전에 closed 가 먼저 처리되면 닫기 전에 경보를 만든다 (`app/alerts.py:87-92`).
- **경보 생성 시점**: 구간이 시작되는 그 메시지(또는 tick)를 처리하는 순간.
  1. 메모리 목록에 먼저 넣어 `/alerts` 에 바로 보이게 한다 (`app/alerts.py:116`).
  2. 저장 큐에 넣는다 (`:117`).
  3. SSE `alert` 이벤트를 보낸다 (`:118-119`).
- 시각 기준은 서버 수신 시각이다 (`app/alerts.py:8`).

### 6) 명령

| 항목 | 값 | 근거 |
|---|---|---|
| ack 대기 | 최대 10초 | `app/config.py:45`, `app/commands.py:84-94` |
| 재전송 | 5초까지 ack 도 없고 state 로도 확인이 안 되면 1회 재전송. **같은 cmd_id 를 다시 쓴다** | `app/config.py:46`, `app/commands.py:86-89` |
| state 확인 대기 | ack 가 없으면 데이터 토픽 state 를 최대 3초 더 기다림 (0.2초 간격) | `app/config.py:47`, `app/commands.py:102-106` |
| 전체 최악 | 약 13초 (계약 15초 안) | `app/config.py:44-47`, `app/commands.py:3` |
| 결과 | ack `result=ok` → acked, ack 가 그 밖이면 failed, ack 없음 + state 일치 → state_confirmed, 아니면 failed | `app/commands.py:98-106` |
| cmd_id | `c-` + 무작위 12 hex | `app/commands.py:69` |
| 발행 QoS | 1 | `app/commands.py:75` |
| state 확인 조건 | 명령을 보낸 뒤 서버가 받은 데이터의 state 가 action 과 같음 | `app/commands.py:78-80` |
| Idempotency-Key 보관 | 10분 (600초), **메모리 dict** (앱 재시작 시 사라짐). 진행 중이면 같은 결과를 기다려서 돌려주고, MQTT 재발행은 없음. 내부 오류는 저장하지 않음 | `app/config.py:48`, `app/commands.py:29`, `app/commands.py:43-65` |
| 키 정리 시점 | 새 요청이 올 때 10분 지난 키를 지움 (monotonic 시계) | `app/commands.py:46-49` |

### 7) burst 대응
- **수집 큐**: MQTT 콜백은 `asyncio.Queue` 에 넣기만 한다. 수집 태스크 하나가 순서대로 처리한다 (`app/ingest.py:24`, `app/ingest.py:28-38`).
- **배치 저장**: `DbWriter` 가 큐에 쌓인 것을 한 번에 꺼낸다. 최대 **5000건**을 한 트랜잭션으로 `asyncio.to_thread` 에서 넣는다 (`app/db.py:125-150`, `MAX_BATCH = 5000` `app/db.py:131`).
- **배치 주기**: 고정 주기는 **없음**. 큐가 비면 기다렸다가, 하나가 오면 그때 쌓인 만큼 바로 꺼낸다 (`app/db.py:146-148`). 몰릴수록 배치가 커진다.
- **DB 실패 시**: 같은 배치를 최대 5회 다시 시도한다 (0.5·n 초 대기) (`app/db.py:151-159`).
- **SSE 에서 뺀 것**: imu 는 초당 5건이라 SSE 로 보내지 않는다 (`app/ingest.py:99`).

### 8) SSE

| 항목 | 값 | 근거 |
|---|---|---|
| 이벤트 종류 | `reading`, `status`, `alert` | `app/ingest.py:100`, `app/ingest.py:114`, `app/alerts.py:119` |
| 연결 직후 | `retry: 3000`, 그다음 모든 기기의 현재 `status` | `app/sse.py:41-43`, `app/main.py:143` |
| keep-alive | 15초마다 `: keep-alive` 주석 | `app/sse.py:12`, `app/sse.py:46-50` |
| 구독자 큐 | 구독자마다 `asyncio.Queue(maxsize=2000)`. 가득 차면 그 구독자의 이벤트만 버림 | `app/sse.py:13`, `app/sse.py:20-36` |
| 토큰 전달 | `?token=<JWT>` 쿼리 (EventSource 는 헤더를 붙일 수 없음) | `app/main.py:138-140` |
| 로그 | uvicorn access log 끔 (URL 의 토큰이 로그에 남지 않게) | `app/Dockerfile:10`, `docs/design-notes.md:77` |
| 대시보드 재연결 | 자체 지수 backoff 1초 → 최대 30초 | `app/static/js/main.js:139`, `app/static/js/main.js:158-162` |

### 9) JWT

| 항목 | 값 | 근거 |
|---|---|---|
| 알고리즘 | HS256 | `app/auth.py:10` |
| 만료 | 12시간 (`exp = iat + 43200`) | `app/config.py:23`, `app/auth.py:25` |
| 필수 클레임 | exp, sub. role 은 viewer 또는 manager 만 허용 | `app/auth.py:33-37` |
| 서명 키 | 환경 변수 `JWT_SECRET`, 비어 있으면 시작할 때 `secrets.token_urlsafe(48)` 로 무작위 생성 | `app/config.py:20-22` |
| 기본값 없음 확인 | compose 는 `${JWT_SECRET:-}` (빈 값) | `compose.yaml:46` |
| 기본값 없음 확인 | `.env.example` 은 `JWT_SECRET=` (빈 값) | `.env.example` 마지막 줄 |
| 기본값 없음 확인 | 코드에 고정 키 **없음** | `app/config.py:22` |
| 비밀번호 비교 | `hmac.compare_digest`. 없는 계정도 비교해서 시간 차를 줄임 | `app/auth.py:13-20` |
| 오류 응답 | 토큰 없음·위조 → 401, 역할 부족 → 403 | `app/auth.py:29-37`, `app/auth.py:48-51` |

## D. 설계 선택 (근거가 저장소에 있는 것)

| 선택 | 고른 것 | 이유가 적힌 곳 |
|---|---|---|
| SSE vs WebSocket | SSE | 계약이 SSE 를 정한다 (`C:\dev\kit\CONTRACT.md:106`). 토큰을 쿼리로 넘기는 이유는 `app/main.py:139`. **WebSocket 과 비교한 이유는 없음** |
| SQLite vs PostgreSQL | SQLite (WAL) | `app/db.py:1-5` 에 SQLite 와 WAL 을 쓴다는 설명만 있음. **PostgreSQL 과 비교한 이유는 없음** |
| 배치 저장 vs 즉시 저장 | 쓰기 큐 + 배치 트랜잭션 | `docs/design-notes.md:54-57` (대안: 메시지마다 INSERT+COMMIT → fsync, 이벤트 루프 막힘. 저장률 99%와 SSE p95 2초를 함께 지키려고), `app/db.py:125-129` |
| 중복 제거 위치 | 메모리 1차 + DB UNIQUE 최종 | `docs/design-notes.md:48-52`, `app/ingest.py:82-83` |
| ack 대기 시간 | ack 10초 (5초에 같은 cmd_id 재전송) + state 3초 | `docs/design-notes.md:59-63`, `app/config.py:44-47`, `app/commands.py:3-12` |
| 브리지 세션 | 고정 client_id + clean_session=False + QoS1 구독 | `docs/design-notes.md:65-67`, `app/config.py:15` |
| stale 기준점 | max(last_seen, online_since) | `docs/design-notes.md:69-70`, `app/devices.py:33-34` |
| 브로커 persistence | false (재시작마다 같은 결과) | `mosquitto/mosquitto.conf:22-24` (주석), `docs/design-notes.md:78` |
| 처리 스레드 모델 | 이벤트 루프 하나에서 순서대로 처리 (잠금 없음) | `app/ingest.py:3-4`, `app/mqtt_bridge.py:3-4` |

AI_LOG.md 에는 위 설계 선택의 이유를 적은 항목이 **없음**. AI_LOG 는 오류와 수정 기록이다.

## E. 채점 리포트 (`grade-report/report.md`)

**합계 70.0 / 70** (`grade-report/report.md:3`). 채점기 v1.3.1, profile public (`report.json`).

### 영역별 점수 (`report.md:5-12`)

| 영역 | 점수 |
|---|---|
| 기동·계약 | 15.0 / 15 |
| 데이터 품질 | 15.0 / 15 |
| 상태 판정 | 10.0 / 10 |
| 경보 | 15.0 / 15 |
| 제어 | 10.0 / 10 |
| 보안 | 5.0 / 5 |

### 항목별 점수 (`report.md:14-42`)

| 영역 | 항목 | 점수 | 비고 |
|---|---|---|---|
| 기동·계약 | health | 1 / 1 | |
| 기동·계약 | 로그인 viewer·manager | 2 / 2 | |
| 기동·계약 | 잘못된 비밀번호 401 | 1 / 1 | → 401 |
| 기동·계약 | 토큰 없음·위조 401 | 1 / 1 | → 401, 401 |
| 기동·계약 | 기기 목록 | 3 / 3 | 9/9대 |
| 기동·계약 | readings 형식·limit·페이지 | 3 / 3 | |
| 기동·계약 | alerts 형식 | 1 / 1 | |
| 기동·계약 | SSE reading 수신 | 1 / 1 | 34건 |
| 기동·계약 | SSE 지연 p95 | 2 / 2 | 0.00초 |
| 상태 판정 | 끊김 → offline | 3 / 3 | env-02 1초 |
| 상태 판정 | 복귀 → online | 2 / 2 | 1초 |
| 상태 판정 | 멈춤 → stale | 3 / 3 | power-01 29초 |
| 제어 | viewer 명령 → 403 | 1 / 1 | → 403 |
| 제어 | 정상 명령 | 3 / 3 | → 200 acked 0.1초 |
| 제어 | 같은 Idempotency-Key 재요청 | 2 / 2 | cmd 메시지 1→1 |
| 제어 | ack 없음 | 2 / 2 | → 200 state_confirmed 10.0초, 실제 상태 off |
| 제어 | 늦은 ack | 2 / 2 | → 200 state_confirmed 10.0초, 보낸 명령 1개, 상태 변화 0번 |
| 보안 | 호스트 공개 포트 = API 하나 | 2 / 2 | 공개 포트 [8000] |
| 보안 | 익명 MQTT 거부 | 2 / 2 | 익명 접속 거부 확인 |
| 보안 | .env 미포함 | 1 / 1 | |
| 데이터 품질 | 저장률 | 6 / 6 | 기기별 평균 100.0% (전체 100.0%, 3463/3463건, 최저 env-01 100.0%) |
| 데이터 품질 | 값 일치 (위조·변형 없음) | 3 / 3 | 없는 seq 0, 값 불일치 0 |
| 데이터 품질 | 중복 저장 없음 | 3 / 3 | 중복 0건 |
| 데이터 품질 | 깨진 메시지 처리 | 3 / 3 | 주입 중 health 100%, 잘못된 값 저장 0, 이후 수신 기기 9/9 |
| 상태 판정 | 정상 기기를 stale·offline 로 잘못 표시 없음 | 2 / 2 | 0회 |
| 경보 | 정답 구간 대비 F1 | 12 / 12 | 구간 7 · 탐지 7 · 늦음 0 · 놓침 0 · 오경보 0 |
| 경보 | 중복 경보 억제 | 3 / 3 | 중복 0건 |

### 측정값 요약

| 측정 | 값 | 근거 |
|---|---|---|
| 저장률 | 100.0% (3463/3463건, 최저 env-01 100.0%) | `report.md:36` |
| offline 감지 | 1초 (env-02) | `report.md:25` |
| online 복귀 | 1초 | `report.md:26` |
| stale 감지 | 29초 (power-01) | `report.md:27` |
| SSE 지연 p95 | 0.00초 (reading 34건) | `report.md:23-24` |
| 경보 F1 | 1.0 (tp 7, late 0, fn 0, fp 0) | `report.md:41`, `report.json` alerts |
| 경보 중복 | 0건 | `report.md:42` |
| 제어 | 403 / acked 0.1초 / 멱등 cmd 1→1 / no-ack state_confirmed 10.0초 / 늦은 ack state_confirmed 10.0초, 상태 변화 0번 | `report.md:28-32` |

경보 구간별 탐지 지연 (`report.md:46-54`):

| 기기 | 종류 | 지연 |
|---|---|---|
| imu-01 | fall | 0.8초 |
| imu-01 | fall | 1.4초 |
| power-01 | overload | 0.3초 |
| co2-02 | co2_high | 0.3초 |
| occupancy-01 | over_capacity | 0.1초 |
| env-01 | overheat | 1.2초 |
| door-01 | door_open_long | 0.7초 |

### 가장 낮은 항목 2개

**모든 항목이 만점이라, 점수가 낮은 항목은 없음.** 대신 계약 한도에 가장 가까운(여유가 적은) 측정 2개를 적는다.

1. **stale 감지 29초** (`report.md:27`). 계약 기준은 30초다 (`CONTRACT.md:125`).
   - 29초는 채점기가 고장을 넣은 시각부터 잰 값이다 (실행마다 29~30초). 앱은 마지막 데이터 수신 시각부터 30초를 잰다 (`app/devices.py:41-42`). power 는 2초마다 보내므로 (`sim.yaml:27`) 마지막 데이터가 고장 주입보다 최대 약 2초 앞설 수 있다.
   - 여유: 1초 타이머 (`app/config.py:34`) 때문에 판정이 최대 1초 늦을 수 있다.
2. **제어 ack 없음·늦은 ack 10.0초** (`report.md:31-32`). 계약 한도는 15초다 (`CONTRACT.md:102`).
   - ack 를 10초 기다린 뒤 (`app/config.py:45`) state 로 확인하므로 응답이 10초에 나온다.
   - state 가 늦으면 최악 약 13초까지 간다 (`app/config.py:47`). 여유는 약 2초다.

## F. AI_LOG

- **전체 15건** (`AI_LOG.md:7-21`)
- **AI 가 틀려서 고친 사례 11건** (제목은 "요청" 칸):

| # | 제목 | 분류 | 근거 |
|---|---|---|---|
| 2 | ACL 확인: bridge 로 센서 토픽에 발행하면 로그에 Denied PUBLISH 가 찍히는지 | AI 결과가 틀림 | `AI_LOG.md:8` |
| 3 | dup · malformed 고장을 넣어 중복 제거 · 검증 확인 | AI 테스트 설계가 틀림 | `AI_LOG.md:9` |
| 4 | SSE Hub 의 이벤트 포맷을 `fmt()` 하나로 합치기 | AI 결과가 틀림 | `AI_LOG.md:10` |
| 5 | 대시보드 환기 버튼 (Idempotency-Key) | AI 결과가 틀림 | `AI_LOG.md:11` |
| 9 | 키트 v1.3.1 받아 재채점 (door_open_long 1건 놓침) | AI 추측이 틀림 | `AI_LOG.md:15` |
| 10 | 대시보드를 관제실 화면으로 전면 리디자인 | AI 결과가 틀림 | `AI_LOG.md:16` |
| 11 | 같은 리디자인 — 방 카드 한 줄 배치 | AI 결과가 틀림 | `AI_LOG.md:17` |
| 12 | 같은 리디자인 — 환기 제어 패널 | AI 결과가 틀림 | `AI_LOG.md:18` |
| 13 | three.js 3D 관제 뷰 | AI 결과가 틀림 | `AI_LOG.md:19` |
| 14 | 같은 3D 뷰 — 배치 · 색 | AI 결과가 틀림 | `AI_LOG.md:20` |
| 15 | 같은 3D 뷰 — 툴팁 | AI 결과가 틀림 | `AI_LOG.md:21` |

AI 오류가 아닌 항목:
- 1, 6: "(AI 오류 아님)"으로 적혀 있음.
- 7, 8: 틀린 점 칸이 "-".

3D 화면이 잘 안 보이던 문제와 그 수정(커밋 `3b79681`)은 AI_LOG 에 **없음**.

## G. 체크

| 항목 | 결과 | 근거 |
|---|---|---|
| `.env` 가 git 이력에 없음 | `git log --all --oneline -- .env` → 0줄 (이력 없음) | 실행 확인, `.gitignore:2` |
| 공개 포트 | `ports:` 는 app 의 `8000:8000` 하나뿐. mosquitto·sim 에는 ports 가 없다. 리포트도 공개 포트 [8000] | `compose.yaml:38`, `compose.yaml:21`, `compose.yaml:33`, `report.md:33` |
| README 실행 방법 | 있음: `git clone` → `docker compose up -d --build`, 접속 주소는 `http://localhost:8000/` | `README.md:11-15`, `README.md:21-27` |
| 익명 MQTT | 거부 | `mosquitto/mosquitto.conf:14`, `report.md:34` |

---

## ⚠ 문서와 리포트 측정값·코드가 어긋나는 곳

1. **ack 없음의 응답 시간** — `docs/design-notes.md:41` 은 "최악 약 13초", `docs/design-notes.md:23` 은 "ack 없음 → 10초 뒤 state 확인"이라고 적었다. 실측은 **10.0초**다 (`report.md:31`). state 가 10초 시점에 이미 확인돼서 3초를 더 기다리지 않았다. 설계 문서에는 "설계상 최악 13초, 실측 10.0초"로 둘 다 적어야 한다.
2. **늦은 ack 의 결과** — 문서는 ack 가 오면 acked 라고 설명한다 (`app/commands.py:8`). 그런데 채점의 "늦은 ack"는 ack 가 10초 대기보다 늦게 와서 결과가 **state_confirmed** 였다 (`report.md:32`). "늦은 ack = acked" 로 적으면 틀린다.
3. **stale 측정값이 실행마다 다름** — 이번 리포트는 29초 (`report.md:27`), 그 전 실행은 30초였다. 기준은 30초다 (`app/config.py:33`). 측정 시작점(고장 주입 시각)과 앱의 기준점(마지막 데이터)이 달라서 ±1~2초 흔들린다 (위 E 참고). 29초가 기준 30초보다 작은 것은 측정 시작점 차이 때문이다. 설계 문서에 수치를 적을 때는 이번 리포트 값(29초)을 쓰고 이 설명을 붙인다.
4. **SSE 재연결** — `docs/design-notes.md:26` 은 "끊기면 EventSource 가 `retry: 3000` 으로 자동 재연결"이라고 적었다. 서버가 `retry: 3000` 을 보내는 것은 맞다 (`app/sse.py:41`). 하지만 현재 대시보드는 오류가 나면 EventSource 를 닫고 **1초 → 30초 지수 backoff** 로 직접 다시 연결한다 (`app/static/js/main.js:158-162`). (고침) `docs/design-notes.md:26` 을 실제 동작대로 바꿨다.
5. **sim 계정의 cmd 권한** (고침) — ACL 은 **readwrite** 다 (`mosquitto/acl:12`). 키트 `sensor-sim/mosquitto/secure/acl.example` 에 원래 그렇게 적혀 있어 ACL 은 그대로 두고, `docs/design-notes.md:21` 의 "cmd 읽기"를 "cmd readwrite (키트 acl.example 그대로)"로 고쳤다.
6. **SSE reading 34건** — `report.md:23` 의 34건에는 imu 가 없다. imu 를 SSE 에서 뺐기 때문이다 (`app/ingest.py:99`). "모든 데이터를 SSE 로 보낸다"고 쓰면 틀린다.
7. **리포트 시점** — 리포트는 경보 상태 복원을 넣은 코드로 2026-12-13 23:29 에 다시 생성했다 (70/70). 이전 리포트(12-11, `beb2270`)의 수치를 캡처나 본문에 쓰고 있다면 이번 값으로 바꿔야 한다.

## H. 고장 모드별 직접 확인 (simctl, 2026-12-14)

새 볼륨의 격리 스택(`docker compose -p simtest`)에서 고장을 하나씩 넣고 API 로 확인했다. 코드 수정이 필요한 항목은 없었다.

| 모드 | 해야 할 일 | 확인 결과 | 구현 위치 |
|---|---|---|---|
| drop (co2-02, 20초) | offline → 다시 붙으면 online | 3초 뒤 `offline`, 해제 뒤 `online` | `app/ingest.py:55-66`, `app/devices.py:36-37` |
| silent (co2-01, 60초) | 30초 뒤 stale | 34초 시점 `stale`, 해제 뒤 `online` | `app/devices.py:38-42`, `app/ingest.py:116-122` |
| silent (vent-01, 100초) | 90초 뒤 stale | 29초 `online`, 95초 `stale` | `app/config.py:32-33` |
| dup (type:env, 30초) | 한 번만 저장 | duplicate 12건 (2대 × 5초 주기 × 30초), 저장 seq 모두 고유 | `app/ingest.py:79-86`, `app/db.py:22` |
| burst (all, ×10, 20초) | 빠짐없이 저장, 화면이 멈추지 않음 | imu 발행 1,429 → 저장 1,432 (조회 시점 차이), co2·occupancy 발행 수 = 저장 수. 그동안 SSE reading 226건, 지연 p95 6ms · 최대 9ms | `app/db.py:125-150`, `app/sse.py` |
| malformed (env-01, 20초) | 버리고 저장·경보·SSE 에 쓰지 않음 | 4건 모두 버림 (`invalid:json` 1, `invalid:type` 1, `invalid:missing:data` 2). env-01 발행 59 = 저장 55 + 버림 4 | `app/validate.py`, `app/ingest.py:74-78` |
| skew (power-01, +3600초) | 시간 판정은 서버 수신 시각 | ts − received_at = 3599초인 메시지가 와도 상태 `online` 유지. 상태 · 경보는 `received_at` 기준 | `app/mqtt_bridge.py:65`, `app/devices.py:41` |
| spike (env·co2·power·occupancy·imu, 15초) | 구간당 경보 1건, 30초 안 | 종류별 1건씩 5건, created_at − started_at 0.0초. 끝난 뒤 약 45초 만에 다시 spike → 같은 구간으로 병합, 경보 늘지 않음 | `app/alerts.py:69-78` |
| no-ack (vent-01) | 15초 안에 state 로 확인 | `200 state_confirmed`, state on | `app/commands.py:102-108` |
| slow-ack (vent-01, 8초) | 기다리는 시간 안에 처리, 재전송은 같은 cmd_id | 8.4초에 `200 acked`. 5초 시점에 데이터 state 로 이미 확인돼 재전송 생략 (cmd 1건). 재전송할 때는 같은 payload(같은 cmd_id)를 다시 발행 | `app/commands.py:84-89` |
| simctl cmd 같은 `--id` 두 번 | 기기가 중복 처리 | 두 번째 ack `duplicate: true`, 상태 한 번만 바뀜 | (기기 쪽 동작) |
| stuck (co2-02) | 진단 연습 | 같은 값(2277)이 seq 만 바뀌어 저장됨. 앱은 값 고착을 판정하지 않는다 | — |
| topic-typo (env-02) | 진단 연습 | 데이터가 `R203` 토픽으로 와도 `+` 구독에 잡혀 저장. 방 이름은 status 토픽의 `r203` 을 정본으로 유지 | `app/devices.py:58-60` |
| clash (power-01) | 진단 연습 | 브로커에 status offline/online 이 15초 동안 7번씩 번갈아 옴 → 앱 로그 `상태 power-01: online → offline` 이 1초 간격으로 반복. 원인은 같은 client_id 로 접속한 두 클라이언트가 서로 밀어냄 | `app/ingest.py:111` 로그 |

- 새 스택 기동 직후 첫 메시지(seq 1)가 일부 기기에서 저장되지 않았다. sim 이 앱보다 약 0.8초 먼저 접속해 발행했고, 앱 세션이 아직 없어 QoS1 인 door · vent 도 보관되지 않았다. 기동 직후 1초 동안만 생기며, 채점 저장률(100%)에는 영향이 없다.
