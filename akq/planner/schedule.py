"""按日期生成减肥 / 股票 / 软考三轨待办。"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass
from typing import Any, Optional

from akq.notify.ruankao import (
    EXAM_START,
    load_user_config,
    phase_for,
    resolve_user_window,
    window_status,
)
from akq.planner.exam_days import ExamDay, exam_for
from akq.planner.store import day_done, empty_log, once_done

TRACK_FAT = "fat"
TRACK_STOCK = "stock"
TRACK_EXAM = "exam"

TRACK_LABELS = {
    TRACK_FAT: "减肥",
    TRACK_STOCK: "股票",
    TRACK_EXAM: "软考",
}

SLOT_ORDER = ("urgent", "wake", "morning", "noon", "afternoon", "evening")
SLOT_LABELS = {
    "urgent": "先做",
    "wake": "起床",
    "morning": "上午",
    "noon": "午饭",
    "afternoon": "下午",
    "evening": "晚饭后",
}

WEEKDAY_CN = "一二三四五六日"

FAT_START = dt.date(2026, 8, 16)
FAT_MINT_END = dt.date(2026, 8, 29)
FAT_START_JIN = 150.0
FAT_TARGET_JIN = 140.0
STRENGTH_WEEKDAYS = (1, 4)  # 周二、周五
SLEEP_BOOKING_UNTIL = dt.date(2026, 8, 22)

ONCE_SLEEP_OBSERVE = "once-sleep-observe"
ONCE_SLEEP_BOOKING = "once-sleep-booking"


@dataclass(frozen=True)
class Task:
    id: str
    track: str
    slot: str
    title: str
    detail: str = ""
    duration: str = ""
    once: bool = False
    priority: str = "should"


@dataclass(frozen=True)
class DayPlan:
    day: dt.date
    weekday_cn: str
    trading: bool
    fat_day_no: Optional[int]
    exam: Optional[ExamDay]
    exam_days_left: int
    tasks: tuple[Task, ...]


def _weekday_cn(d: dt.date) -> str:
    return WEEKDAY_CN[d.weekday()]


def _resolve_trading(day: dt.date, trading: Optional[bool]) -> bool:
    if trading is not None:
        return trading
    try:
        from akq.notify.intraday import is_open_trade_date

        flag = is_open_trade_date(day)
        if flag is not None:
            return bool(flag)
    except Exception:
        pass
    return day.weekday() < 5


def _portfolio_stale(day: dt.date, override: Optional[bool]) -> bool:
    if override is not None:
        return override
    try:
        from akq.portfolio.profile import load_profile, portfolio_is_stale

        return bool(portfolio_is_stale(load_profile(), today=day))
    except Exception:
        return False


def fat_day_no(day: dt.date) -> Optional[int]:
    if day < FAT_START:
        return None
    return (day - FAT_START).days + 1


def _fat_tasks(day: dt.date, done_once: set[str]) -> list[Task]:
    out: list[Task] = []
    n = fat_day_no(day)
    if n is None:
        if ONCE_SLEEP_OBSERVE not in done_once:
            out.append(
                Task(
                    id=ONCE_SLEEP_OBSERVE,
                    track=TRACK_FAT,
                    slot="evening",
                    title="今晚让家人看睡觉时有没有憋气/暂停",
                    detail="打鼾 + 腰围 98 + 白天困，优先假设睡眠呼吸暂停。看一次即可。",
                    once=True,
                    priority="must",
                )
            )
        if day <= SLEEP_BOOKING_UNTIL and ONCE_SLEEP_BOOKING not in done_once:
            out.append(
                Task(
                    id=ONCE_SLEEP_BOOKING,
                    track=TRACK_FAT,
                    slot="morning",
                    title="本周内预约睡眠或耳鼻喉评估",
                    detail="不用今天就看完病，但要挂上号。",
                    once=True,
                    priority="must",
                )
            )
        return out

    out.append(
        Task(
            id="fat-weigh",
            track=TRACK_FAT,
            slot="wake",
            title="起床如厕后称体重（同样衣服）",
            detail="看 7 日均线，单日 ±1–2 斤当噪声。目标第一阶段 140 斤。",
            priority="must",
        )
    )
    out.append(
        Task(
            id="fat-breakfast",
            track=TRACK_FAT,
            slot="morning",
            title="早餐：零肉包；茶叶蛋 + 1–2 个鸡蛋 + 蔬菜",
            detail="还饿加一份瘦肉菜，不加包子/馒头/粥。杯子里只有水。约 450–550 kcal，蛋白约 40 g。",
            priority="must",
        )
    )
    out.append(
        Task(
            id="fat-lunch",
            track=TRACK_FAT,
            slot="noon",
            title="午饭：肉照吃，加一份蔬菜，米饭半碗～三分之二",
            detail="水；汤当汤，粥/羹/浓白汤不当饭。约 650–800 kcal。",
            priority="must",
        )
    )
    out.append(
        Task(
            id="fat-dinner",
            track=TRACK_FAT,
            slot="evening",
            title="晚饭：同一锅，米饭改半碗，菜和肉照吃",
            detail="不另开小灶。不喝甜汤、饮料。",
            priority="must",
        )
    )
    out.append(
        Task(
            id="fat-walk",
            track=TRACK_FAT,
            slot="evening",
            title="晚饭后走路 30–40 分钟，回家不吃",
            detail="17:45 后封厨。水/茶可以。这既是消耗，也是封厨工具。",
            duration="30–40 分钟",
            priority="must",
        )
    )
    if day <= FAT_MINT_END:
        out.append(
            Task(
                id="fat-mint",
                track=TRACK_FAT,
                slot="evening",
                title="三餐记进薄荷健康（只盯热量和蛋白）",
                detail="没把握就估高 50–100 kcal。全天进食 1600–1700，蛋白 120 g+。前 14 天每天记。",
            )
        )
    if day.weekday() in STRENGTH_WEEKDAYS:
        out.append(
            Task(
                id="fat-strength",
                track=TRACK_FAT,
                slot="evening",
                title="家里哑铃力量 20 分钟（5 kg 一对）",
                detail="分腿蹲、俯身划船、地板卧推、罗马尼亚硬拉、平板支撑。每项 3 组，组间 45–60 秒。不要练到第二天走不动。",
                duration="20 分钟",
                priority="must",
            )
        )
    if n == 1 or day.weekday() == 6 or n == 14:
        out.append(
            Task(
                id="fat-waist",
                track=TRACK_FAT,
                slot="wake",
                title="量腰围（肚脐一圈，呼气后）",
                detail="起点 98 cm。腰围往下掉才算打中脂肪肝，秤只是代理指标。",
            )
        )
    if day <= SLEEP_BOOKING_UNTIL and ONCE_SLEEP_BOOKING not in done_once:
        out.append(
            Task(
                id=ONCE_SLEEP_BOOKING,
                track=TRACK_FAT,
                slot="morning",
                title="本周内预约睡眠或耳鼻喉评估",
                detail="不用今天就看完病，但要挂上号。",
                once=True,
                priority="must",
            )
        )
    if ONCE_SLEEP_OBSERVE not in done_once:
        out.append(
            Task(
                id=ONCE_SLEEP_OBSERVE,
                track=TRACK_FAT,
                slot="evening",
                title="让家人看睡觉时有没有憋气/暂停",
                detail="看一次即可。",
                once=True,
            )
        )
    return out


def _stock_tasks(day: dt.date, *, trading: bool, stale: bool) -> list[Task]:
    if not trading:
        return []
    out = [
        Task(
            id="stock-morning",
            track=TRACK_STOCK,
            slot="morning",
            title="约 10:00 看计划可挂单（微信 / 仪表盘）",
            detail="有价就挂，没有就不动。不追涨新开。计划持仓不当成相对策略的超配。",
            priority="must",
        ),
        Task(
            id="stock-tail",
            track=TRACK_STOCK,
            slot="afternoon",
            title="约 14:30 尾盘：计划单还在就处理",
            detail="没有未成交计划就收工。系统盘中异动会自己推，不必一直盯。",
        ),
        Task(
            id="stock-close",
            track=TRACK_STOCK,
            slot="evening",
            title="16:30 后看收盘摘要和策略差额",
            detail="差额不当天追（T+1）。今天若成交了，到侧栏「持仓更新」记账。",
        ),
    ]
    if stale:
        out.append(
            Task(
                id="stock-stale",
                track=TRACK_STOCK,
                slot="urgent",
                title="持仓快照超过约 3 天，打开「持仓更新」对一下",
                detail="推送和差额都认这份快照。对过市值/股数再保存。",
                priority="must",
            )
        )
    return out


def _exam_admin_tasks(
    day: dt.date,
    *,
    cfg: dict[str, Any],
    now: dt.datetime,
) -> list[Task]:
    out: list[Task] = []
    phase = phase_for(now)
    registered = bool(cfg.get("registered"))
    paid = bool(cfg.get("paid"))
    region = str(cfg.get("region") or "").strip()
    user_w = resolve_user_window(region) if region else None
    if phase == "signup" and registered and not paid:
        left = ""
        if user_w is not None:
            st = window_status(user_w, now)
            if st in ("open", "pay_only"):
                hours = int((user_w.end - now).total_seconds() // 3600)
                if hours >= 0:
                    left = f"浙江窗口约剩 {hours} 小时（至 {user_w.end.strftime('%m/%d %H:%M')}）。"
                else:
                    pay_end = user_w.pay_end or user_w.end
                    left = f"报名截止，缴费看到 {pay_end.strftime('%m/%d %H:%M')}。"
        out.append(
            Task(
                id="exam-pay",
                track=TRACK_EXAM,
                slot="urgent",
                title="软考已填报：审核通过后立刻缴费",
                detail=(left + " 多数地区不设补报。缴完把 data/ruankao-reminder.json 的 paid 改成 true。").strip(),
                priority="must",
            )
        )
    elif phase == "admit":
        out.append(
            Task(
                id="exam-admit",
                track=TRACK_EXAM,
                slot="urgent",
                title="打印准考证（纸质），核对科目/批次/考点",
                detail="约考前 3 天。带身份证原件。逾期可能无法考。",
                priority="must",
            )
        )
    elif phase == "exam":
        out.append(
            Task(
                id="exam-day",
                track=TRACK_EXAM,
                slot="urgent",
                title="考试日：身份证 + 纸质准考证，提前到场人脸核验",
                detail="机考按准考证批次入场，勿带手机入座。窗口 10/24–27。",
                priority="must",
                duration="考场当天",
            )
        )
    return out


def _exam_study_task(day: dt.date) -> Optional[Task]:
    row = exam_for(day.isoformat())
    if row is None:
        return None
    return Task(
        id=f"exam-study-{row.date}",
        track=TRACK_EXAM,
        slot="evening",
        title=f"软考 · {row.subject}（{row.duration}）",
        detail=row.task,
        duration=row.duration,
        priority="must",
    )


def build_day(
    day: Optional[dt.date] = None,
    *,
    log: Optional[dict[str, Any]] = None,
    trading: Optional[bool] = None,
    portfolio_stale: Optional[bool] = None,
    ruankao_cfg: Optional[dict[str, Any]] = None,
    now: Optional[dt.datetime] = None,
) -> DayPlan:
    day = day or dt.date.today()
    now = now or dt.datetime.combine(day, dt.time(9, 0))
    data = log if log is not None else empty_log()
    done_once = once_done(data)
    cfg = ruankao_cfg if ruankao_cfg is not None else load_user_config()
    is_trading = _resolve_trading(day, trading)
    stale = _portfolio_stale(day, portfolio_stale)

    tasks: list[Task] = []
    tasks.extend(_exam_admin_tasks(day, cfg=cfg, now=now))
    tasks.extend(_fat_tasks(day, done_once))
    tasks.extend(_stock_tasks(day, trading=is_trading, stale=stale))
    study = _exam_study_task(day)
    if study is not None:
        tasks.append(study)

    slot_rank = {s: i for i, s in enumerate(SLOT_ORDER)}
    track_rank = {TRACK_EXAM: 0, TRACK_FAT: 1, TRACK_STOCK: 2}
    tasks.sort(
        key=lambda t: (
            0 if t.priority == "must" and t.slot == "urgent" else 1,
            slot_rank.get(t.slot, 9),
            track_rank.get(t.track, 9),
            t.id,
        )
    )
    return DayPlan(
        day=day,
        weekday_cn=_weekday_cn(day),
        trading=is_trading,
        fat_day_no=fat_day_no(day),
        exam=exam_for(day.isoformat()),
        exam_days_left=(EXAM_START - day).days,
        tasks=tuple(tasks),
    )


def visible_tasks(plan: DayPlan, log: dict[str, Any]) -> tuple[Task, ...]:
    """一次性事项若已勾过则不再出现。"""
    done = once_done(log)
    return tuple(t for t in plan.tasks if not (t.once and t.id in done))


def progress(plan: DayPlan, log: dict[str, Any]) -> tuple[int, int]:
    vis = visible_tasks(plan, log)
    if not vis:
        return 0, 0
    done = day_done(log, plan.day.isoformat())
    once = once_done(log)
    n = 0
    for t in vis:
        if t.once:
            if t.id in once:
                n += 1
        elif t.id in done:
            n += 1
    return n, len(vis)


def week_preview(
    start: dt.date,
    *,
    log: Optional[dict[str, Any]] = None,
    ruankao_cfg: Optional[dict[str, Any]] = None,
    days: int = 7,
) -> list[DayPlan]:
    data = log if log is not None else empty_log()
    cfg = ruankao_cfg if ruankao_cfg is not None else load_user_config()
    out: list[DayPlan] = []
    for i in range(days):
        d = start + dt.timedelta(days=i)
        trading = d.weekday() < 5
        out.append(
            build_day(
                d,
                log=data,
                trading=trading,
                portfolio_stale=False,
                ruankao_cfg=cfg,
                now=dt.datetime.combine(d, dt.time(9, 0)),
            )
        )
    return out
