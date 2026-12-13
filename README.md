# 스마트 캠퍼스 IoT 서비스 — 네트워크 구조 및 설계 기말 프로젝트

센서 시뮬레이터(9대)의 MQTT 데이터를 수집 · 검증 · 저장한다. 그 데이터로 기기 상태(online / stale / offline)와 경보 6종을 판정하고,
환기장치를 원격 제어하는 FastAPI 서비스와 실시간 대시보드다. 학번 `202302920`, 토픽 prefix `inu/s84d8`.

## 사전 요구사항

- Docker Desktop (Compose v2.20 이상)
- 자가 채점을 하려면 Python 3.10 이상 (추가 패키지 없음), 키트 폴더 `../kit`

## 실행

```bash
git clone <이 저장소> && cd <폴더>
docker compose up -d --build
```

`.env` 없이 바로 뜬다. 비밀값은 compose 의 `${VAR:-기본값}` 으로 들어가고, JWT 서명 키는 앱이 시작할 때 무작위로 만든다.
값을 바꾸려면 `cp .env.example .env` 후 수정한다 (`.env` 는 커밋하지 않는다).

고친 내용이 반영되지 않을 때:
- `mosquitto/mosquitto.conf` · `acl` · `entrypoint.sh` · `sim.yaml` (파일 하나씩 bind mount) → `docker compose up -d --force-recreate mosquitto` (또는 `sim`).
  편집기나 git 이 파일을 새로 만들어 바꿔 끼우면, 컨테이너는 마운트할 때의 옛 파일을 계속 볼 수 있다.
  `restart` 는 같은 마운트를 그대로 쓰므로 쓰지 말고, 컨테이너를 다시 만든다 (`down` 후 `up` 도 된다).
  브로커는 설정을 시작할 때만 읽으므로, 파일이 보이더라도 다시 띄워야 반영된다.
- `app/` 코드 · `.env` 값 → `docker compose up -d --build` (이미지와 환경 변수를 다시 만든다)
- 개발 DB 를 비우고 처음부터 → `docker compose down -v && docker compose up -d --build`
  (sim 을 다시 시작하면 seq 가 1부터 다시 시작해, 옛 DB 와 겹친 메시지가 중복으로 버려진다 — `docs/design-notes.md` 5절)

## 접속

| 무엇 | 주소 |
|---|---|
| 대시보드 | http://localhost:8000/ |
| API | http://localhost:8000/api/v1/… (계약: 키트 `CONTRACT.md`) |
| API 문서 (자동 생성) | http://localhost:8000/api/v1/docs |

## 테스트 계정 (채점용, grading.json 과 같음)

| 역할 | 아이디 | 비밀번호 | 권한 |
|---|---|---|---|
| viewer | `viewer` | `viewer-pass` | 조회 |
| manager | `manager` | `manager-pass` | 조회 + 환기장치 on/off |
| MQTT 채점용 | `grader` | `grader-pass` | `inu/s84d8/#` 읽기 전용 |

## 자가 채점

```bash
docker compose down -v                     # 채점기가 8000 포트를 쓰므로 개발 스택을 먼저 내린다
python ../kit/grader/grade.py . --sim-dir ../kit/sensor-sim      # 약 12분 → grade-report/report.md
```

제출 전에는 clone 한 사본(`.env` 없음)으로도 한 번 돌린다.

```bash
git clone . /tmp/check && python ../kit/grader/grade.py /tmp/check --sim-dir ../kit/sensor-sim
```

고장 주입으로 직접 확인하는 예:

```bash
docker compose exec sim simctl fault co2-01 drop -d 30      # → offline, 복귀 후 online
docker compose exec sim simctl fault env-01 silent -d 60    # → 30초 뒤 stale
docker compose exec sim simctl fault power-01 spike -d 30   # → overload 경보 1건
docker compose exec sim simctl fault vent-01 no-ack -d 60   # → 명령 결과 state_confirmed
```

ACL 거부를 브로커 로그로 확인하기 — mosquitto 2 는 `Denied PUBLISH` 를 debug 레벨에만 남기므로,
시연할 때만 `compose.debug.yaml` 로 debug 로그를 켠다 (채점·제출 기동은 `compose.yaml` 만 쓰므로 영향 없음):

```bash
docker compose -f compose.yaml -f compose.debug.yaml up -d mosquitto     # debug 로그 켜기
docker compose exec mosquitto mosquitto_pub -u bridge -P bridge-dev-pass -t inu/s84d8/r405/env/env-01 -m ACLTEST
docker compose logs mosquitto | grep Denied      # → Denied PUBLISH from … 'inu/s84d8/r405/env/env-01'
docker compose exec mosquitto mosquitto_sub -t 'inu/#' -C 1   # 익명 → Connection Refused: not authorised
docker compose up -d mosquitto                    # 원래 설정으로 되돌리기 (debug 는 초당 약 18줄로 로그가 많다)
```

## 구성도 요약

```
sim(기기 9대) ──MQTT──> mosquitto(내부 1883, 계정+ACL) ──MQTT QoS1──> app(FastAPI) ──> SQLite(/data)
                                ^                                          │
                                └────────── vent cmd (QoS1) <──────────────┤
브라우저 ──HTTP REST / SSE (호스트 8000, JWT)──> app ───────────────────────┘
```

| 폴더 · 파일 | 내용 |
|---|---|
| `compose.yaml` | mosquitto · sim · app. 호스트 포트는 app 8000 하나 |
| `mosquitto/` | 익명 거부, 계정(sim · bridge · grader)은 시작할 때 `entrypoint.sh` 가 생성, `acl` 최소 권한 |
| `sensor-sim/` | 키트 시뮬레이터 (수정하지 않음). 설정은 루트 `sim.yaml` |
| `app/` | FastAPI 앱 — 아래 표 |
| `docs/design-notes.md` | 구간표, 타임아웃 숫자, 설계 선택 |
| `AI_LOG.md` | AI 사용 기록 |

### 기능별 코드 위치

| 기능 | 파일 · 함수 |
|---|---|
| MQTT 연결 · 구독(on_connect 재구독) · 스레드 → asyncio 전달 | `app/mqtt_bridge.py` `MqttBridge._on_connect`, `_on_message` |
| 토픽 분류 · 수집 파이프라인 | `app/ingest.py` `Ingestor.handle`, `_data`, `_status` |
| 입력 검증 (4절) | `app/validate.py` `parse`, `valid_data` |
| 중복 제거 | `app/ingest.py` `Ingestor._data` (메모리 seq 집합) + `app/db.py` `Database.write_batch` (UNIQUE + INSERT OR IGNORE) |
| 배치 저장 (쓰기 큐) | `app/db.py` `DbWriter.run` |
| 상태 판정 (3절) | `app/devices.py` `compute_status`, `app/ingest.py` `Ingestor.refresh_status`, `ticker` |
| 경보 구간 (5절) | `app/alerts.py` `condition`, `AlertEngine._step`, `_door`, `tick` |
| 명령 · ack 타임아웃 · 멱등성 | `app/commands.py` `CommandService.execute`, `_run`, `on_ack` |
| SSE | `app/sse.py` `Hub.publish`, `Hub.stream`, `app/main.py` `events` |
| 인증 · 인가 (401 / 403) | `app/auth.py` `verify`, `current_user`, `require_manager` |
| REST 라우트 | `app/main.py` |
| 대시보드 (관제실) | `app/static/index.html`, `style.css`, `js/main.js`(SSE · 화면), `js/store.js`(시계열 버퍼 · 임계 판정), `js/charts.js`(Canvas 차트), `js/api.js`. 외부 CDN 없음 |
| 3D 뷰 | `app/static/js/scene3d.js` (three.js). 라이브러리는 `app/static/vendor/three/` (r187, MIT, 원본 그대로) 를 import map 으로 불러오고, 3D 탭을 처음 열 때만 읽는다 |
| 대시보드용 추가 API (계약 밖, GET) | `app/main.py` `info`(학번 · prefix · 임계값), `latest`(기기별 마지막 값), `stats` |
