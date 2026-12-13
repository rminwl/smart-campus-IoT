"""경보 엔진 (계약 5절). 이벤트 루프 스레드에서만 호출된다.

구간(episode) 규칙
  - 조건을 만족하는 메시지가 오면 구간 시작 → 그 순간 경보 1건 생성
  - 조건을 만족하지 않는 메시지가 오면 구간 끝 (ended_at = 그 메시지의 수신 시각)
  - 끝난 뒤 60초 안에 다시 만족하면 같은 구간으로 이어 본다 → 경보를 새로 만들지 않는다
  - door_open_long: open 후 closed 없이 120초가 지난 시점이 구간 시작 (1초 타이머 tick 에서 판정)
시각은 모두 서버 수신 시각(ms). 기기 ts 는 쓰지 않는다.

재시작 복원
  - 구간 상태(alert_episodes)와 문 열린 시각(door_open)을 DB 에 저장해 두고 시작할 때 읽는다
    → 앱을 재시작해도 진행 중이던 구간에 경보를 한 번 더 내지 않는다.
  - 진행 중이던 구간이라도 마지막으로 조건을 만족한 지 60초가 지났으면 그 시각에 끝난 것으로 본다
    (문이 아직 열려 있는 door_open_long 은 제외 — 계속 진행 중으로 둔다)
    (꺼져 있던 동안 조건이 계속됐는지 알 수 없으므로 병합 규칙과 같은 기준을 쓴다).
  - 복원한 문 열림은 시작 후 10초 동안 판정하지 않는다. 앱이 꺼져 있던 동안 온 closed(QoS1)는
    브로커가 세션에 보관했다가 재접속 직후 넘겨주므로, 그것을 먼저 받아 오경보를 막는다.
"""
import logging
import math
from dataclasses import dataclass

import config

log = logging.getLogger("app.alerts")

ALERT_OF = {"env": "overheat", "co2": "co2_high", "power": "overload", "occupancy": "over_capacity",
            "imu": "fall", "door": "door_open_long"}


def condition(kind: str, data: dict) -> tuple[bool, str]:
    """메시지 하나가 경보 조건을 만족하는가 → (만족 여부, 메시지 문구). door 는 타이머로 따로 본다."""
    if kind == "env":
        t = data["temperature"]
        return t >= config.TEMP_HIGH, f"온도 {t}°C"
    if kind == "co2":
        c = data["co2"]
        return c >= config.CO2_HIGH, f"CO2 {c}ppm"
    if kind == "power":
        p = data["power"]
        return p >= config.POWER_HIGH, f"전력 {p}W"
    if kind == "occupancy":
        n, cap = data["count"], data["capacity"]
        return n > cap, f"재실 {n}명 / 정원 {cap}명"
    if kind == "imu":
        # 샘플 중 하나라도 |a| = √(ax²+ay²+az²) ≥ 2.5 g 이면 낙상
        peak = max(math.sqrt(r[0] ** 2 + r[1] ** 2 + r[2] ** 2) for r in data["samples"])
        return peak >= config.FALL_G, f"충격 {peak:.2f}g"
    return False, ""


@dataclass
class Episode:
    alert_id: str
    active: bool = True             # 지금 조건을 만족하는 중인가
    ended_at: int | None = None     # 마지막으로 끝난 시각 (active=False 일 때)
    last_hit_at: int = 0            # 마지막으로 조건을 만족한 시각 (재시작 복원 판단용)


RESTORE_GRACE_MS = 10_000           # 복원한 문 열림을 판정하지 않고 기다리는 시간


class AlertEngine:
    def __init__(self, writer, hub, existing: list[dict], state=None, now: int | None = None):
        self.writer, self.hub = writer, hub
        self.items: list[dict] = [{k: v for k, v in a.items() if k != "num"} for a in existing]
        self.num = max((a["num"] for a in existing), default=0)
        self.episodes: dict[tuple[str, str], Episode] = {}     # (device_id, type) → 현재/직전 구간
        self.door_open_since: dict[str, int] = {}              # door device_id → open 을 처음 본 시각
        self.restored_doors: set[str] = set()                  # DB 에서 복원한 문 열림 (아직 메시지로 확인 전)
        self.grace_until = 0
        if state:
            self._restore(*state, now=now if now is not None else config.now_ms())

    def _restore(self, eps: list[tuple], doors: dict[str, int], now: int):
        gap = config.MERGE_GAP_S * 1000
        for did, atype, aid, active, ended_at, last_hit in eps:
            ep = Episode(aid, bool(active), ended_at, last_hit)
            # door_open_long 은 문이 아직 열려 있으면(door_open 에 남아 있으면) 진행 중 그대로 둔다
            still_open = atype == "door_open_long" and did in doors
            if ep.active and now - last_hit > gap and not still_open:
                ep.active, ep.ended_at = False, last_hit       # 오래 소식이 없던 구간 → 마지막 만족 시각에 끝
            self.episodes[(did, atype)] = ep
        self.door_open_since.update(doors)
        self.restored_doors = set(doors)
        self.grace_until = now + RESTORE_GRACE_MS
        if eps or doors:
            log.info("경보 상태 복원: 구간 %d개 (진행 중 %d), 열린 문 %d개", len(eps),
                     sum(1 for e in self.episodes.values() if e.active), len(doors))

    def _save(self, did: str, atype: str):
        ep = self.episodes[(did, atype)]
        self.writer.put_state("ep", (did, atype, ep.alert_id, int(ep.active), ep.ended_at, ep.last_hit_at))

    # ---------- 메시지 입력 ----------
    def on_reading(self, dev, data: dict, now: int):
        kind = dev.type
        if kind == "door":
            self._door(dev, data["state"], now)
            return
        if kind not in ALERT_OF:
            return
        hit, text = condition(kind, data)
        self._step(dev, ALERT_OF[kind], hit, now, now, text)

    def _step(self, dev, atype: str, hit: bool, now: int, started_at: int, text: str):
        key = (dev.device_id, atype)
        ep = self.episodes.get(key)
        if hit:
            if ep is not None and (ep.active or started_at - ep.ended_at <= config.MERGE_GAP_S * 1000):
                ep.active, ep.ended_at = True, None            # 진행 중이거나 60초 안에 재발 → 같은 구간
                ep.last_hit_at = now
            else:
                self.episodes[key] = Episode(self._create(dev, atype, started_at, now, text), last_hit_at=now)
            self._save(*key)
        elif ep is not None and ep.active:
            ep.active, ep.ended_at = False, now                # 불만족 메시지 → 구간 끝
            self._save(*key)

    def _door(self, dev, state: str, now: int):
        did = dev.device_id
        restored = did in self.restored_doors
        self.restored_doors.discard(did)                        # 메시지로 확인했으니 더는 복원값이 아니다
        if state == "open":
            if did not in self.door_open_since:                 # 이미 열려 있으면 처음 열린 시각 유지
                self.door_open_since[did] = now
                self.writer.put_state("door", (did, now))
        else:
            t0 = self.door_open_since.pop(did, None)
            if t0 is not None:
                self.writer.put_state("door_del", (did,))
            if restored:
                t0 = None       # 꺼져 있던 동안 언제 닫혔는지 모른다 → 수신 시각으로 120초를 재면 오경보
            ep = self.episodes.get((did, "door_open_long"))
            # 120초가 지났는데 타이머가 아직 못 봤다 (예: 호스트 절전으로 VM 이 멈췄다가 깨어나
            # closed 가 tick 보다 먼저 처리됨) → 구간은 실제로 있었으므로 닫기 전에 경보를 만든다.
            limit = int(config.DOOR_OPEN_LONG_S * 1000)
            if t0 is not None and now - t0 >= limit and not (ep is not None and ep.active):
                self._step(dev, "door_open_long", True, now, t0 + limit, f"문 열림 {(now - t0) // 1000}초 지속")
                ep = self.episodes.get((did, "door_open_long"))
            if ep is not None and ep.active:
                ep.active, ep.ended_at = False, now            # closed → 구간 끝
                self._save(did, "door_open_long")

    # ---------- 1초 타이머 ----------
    def tick(self, registry, now: int):
        """door_open_long: 메시지가 오지 않아도 120초가 지나는 순간을 잡아야 하므로 타이머로 본다."""
        for did, t0 in list(self.door_open_since.items()):
            if now - t0 < config.DOOR_OPEN_LONG_S * 1000:
                continue
            if did in self.restored_doors and now < self.grace_until:
                continue                                       # 재시작 직후: 보관됐던 closed 를 먼저 받는다
            ep = self.episodes.get((did, "door_open_long"))
            if ep is not None and ep.active:
                continue                                       # 이번 열림에 대해 이미 경보를 냈다
            dev = registry.get(did)
            if dev is not None:
                secs = (now - t0) // 1000
                self._step(dev, "door_open_long", True, now, t0 + int(config.DOOR_OPEN_LONG_S * 1000),
                           f"문 열림 {secs}초 지속")

    # ---------- 경보 생성 ----------
    def _create(self, dev, atype: str, started_at: int, now: int, text: str) -> str:
        self.num += 1
        a = {"alert_id": f"a-{self.num}", "type": atype, "device_id": dev.device_id, "room": dev.room,
             "started_at": started_at, "created_at": now, "message": text}
        self.items.append(a)                                   # 메모리에 먼저 → /alerts 에 바로 보인다
        self.writer.put_alert((self.num, a["alert_id"], atype, dev.device_id, dev.room, started_at, now, text))
        if self.hub:
            self.hub.publish("alert", a)
        log.info("경보 %s %s %s %s", a["alert_id"], atype, dev.device_id, text)
        return a["alert_id"]

    def query(self, frm: int | None, to: int | None) -> list[dict]:
        return [a for a in self.items
                if (frm is None or a["created_at"] >= frm) and (to is None or a["created_at"] <= to)]
