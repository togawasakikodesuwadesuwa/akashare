"""软考报名/准考证/考试日微信提醒。

日历截至 2026-08-15，以中国计算机技术职业资格网为准。
用户可在 data/ruankao-reminder.json 指定报考地区、科目、是否已报名。
"""
from __future__ import annotations

import datetime as dt
import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from akq.notify.pushplus import send_pushplus

log = logging.getLogger("akq.notify.ruankao")

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
_CONFIG_PATH = _PROJECT_ROOT / "data" / "ruankao-reminder.json"
_STATE_PATH = _PROJECT_ROOT / "reports" / "ruankao_push_state.json"

OFFICIAL_HOME = "https://www.ruankao.org.cn/"
OFFICIAL_SIGNUP = "https://bm.ruankao.org.cn/sign/welcome"

EXAM_START = dt.date(2026, 10, 24)
EXAM_END = dt.date(2026, 10, 27)
# 多数科目实际集中在前两天（周六日）
EXAM_CORE = dt.date(2026, 10, 25)
ADMIT_HINT_START = dt.date(2026, 10, 18)
ADMIT_TYPICAL = "约考试前 3 天（上海已公布：10/21 10:00–10/23 16:00）"
CALENDAR_AS_OF = dt.date(2026, 8, 15)

H2_SUBJECTS = (
    "高级：系统分析师、系统架构设计师、网络规划设计师、系统规划与管理师",
    "中级：软件设计师、网络工程师、系统集成项目管理工程师、"
    "信息系统管理工程师、多媒体应用设计师、信息安全工程师",
    "初级：程序员、网络管理员、信息处理技术员",
)

_WEEKDAY = "一二三四五六日"

DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "region": "",
    "subject": "",
    "registered": False,
    "paid": False,
}


@dataclass(frozen=True)
class RegionWindow:
    region: str
    start: dt.datetime
    end: dt.datetime
    pay_end: Optional[dt.datetime] = None
    note: str = ""


def _dt(y: int, m: int, d: int, hh: int = 0, mm: int = 0) -> dt.datetime:
    return dt.datetime(y, m, d, hh, mm)


# 2026 下半年已公布窗口（时间缺省按 00:00 / 23:59）
H2_WINDOWS: tuple[RegionWindow, ...] = (
    RegionWindow("浙江", _dt(2026, 8, 14, 10, 0), _dt(2026, 8, 20, 16, 0), note="窗口很短"),
    RegionWindow("宁波", _dt(2026, 8, 14, 9, 0), _dt(2026, 8, 20, 16, 0), note="单独考区"),
    RegionWindow(
        "安徽",
        _dt(2026, 8, 14, 9, 0),
        _dt(2026, 8, 25, 16, 0),
        pay_end=_dt(2026, 8, 28, 16, 0),
    ),
    RegionWindow(
        "甘肃",
        _dt(2026, 8, 14, 9, 0),
        _dt(2026, 8, 21, 18, 0),
        pay_end=_dt(2026, 8, 23, 18, 0),
    ),
    RegionWindow(
        "西藏",
        _dt(2026, 8, 15, 0, 0),
        _dt(2026, 8, 21, 17, 0),
        pay_end=_dt(2026, 8, 21, 23, 59),
    ),
    RegionWindow(
        "广东",
        _dt(2026, 8, 17, 9, 0),
        _dt(2026, 8, 25, 17, 0),
        pay_end=_dt(2026, 8, 26, 17, 0),
    ),
    RegionWindow(
        "深圳",
        _dt(2026, 8, 17, 9, 0),
        _dt(2026, 8, 25, 17, 0),
        pay_end=_dt(2026, 8, 26, 17, 0),
        note="与广东同期",
    ),
    RegionWindow(
        "江西",
        _dt(2026, 8, 17, 9, 0),
        _dt(2026, 9, 17, 17, 0),
        pay_end=_dt(2026, 9, 18, 17, 0),
    ),
    RegionWindow(
        "江苏",
        _dt(2026, 8, 17, 9, 0),
        _dt(2026, 9, 17, 17, 0),
        pay_end=_dt(2026, 9, 18, 17, 0),
    ),
    RegionWindow(
        "上海",
        _dt(2026, 8, 17, 10, 0),
        _dt(2026, 8, 26, 16, 0),
        pay_end=_dt(2026, 8, 27, 16, 0),
        note="不设补报",
    ),
    RegionWindow("海南", _dt(2026, 8, 17, 0, 0), _dt(2026, 8, 26, 23, 59), pay_end=_dt(2026, 8, 27, 23, 59)),
    RegionWindow(
        "山西",
        _dt(2026, 8, 17, 14, 30),
        _dt(2026, 9, 15, 11, 30),
        pay_end=_dt(2026, 9, 15, 11, 30),
    ),
    RegionWindow(
        "广西",
        _dt(2026, 8, 19, 9, 0),
        _dt(2026, 8, 28, 17, 0),
        pay_end=_dt(2026, 8, 31, 17, 0),
    ),
    RegionWindow("黑龙江", _dt(2026, 8, 20, 0, 0), _dt(2026, 8, 26, 23, 59), pay_end=_dt(2026, 8, 27, 23, 59)),
    RegionWindow("四川", _dt(2026, 8, 26, 0, 0), _dt(2026, 9, 9, 23, 59), pay_end=_dt(2026, 9, 11, 23, 59)),
    RegionWindow(
        "河北",
        _dt(2026, 9, 10, 9, 30),
        _dt(2026, 9, 16, 17, 0),
        pay_end=_dt(2026, 9, 17, 17, 0),
    ),
)

UNPUBLISHED = (
    "北京",
    "天津",
    "重庆",
    "福建",
    "湖北",
    "湖南",
    "山东",
    "河南",
    "辽宁",
    "大连",
    "吉林",
    "内蒙古",
    "宁夏",
    "青海",
    "贵州",
    "云南",
    "陕西",
    "新疆",
    "兵团",
)

_REGION_ALIASES = {
    "杭州": "浙江",
    "温州": "浙江",
    "金华": "浙江",
    "广州": "广东",
    "佛山": "广东",
    "东莞": "广东",
    "南京": "江苏",
    "苏州": "江苏",
    "无锡": "江苏",
    "合肥": "安徽",
    "成都": "四川",
    "拉萨": "西藏",
    "兰州": "甘肃",
    "南宁": "广西",
    "海口": "海南",
    "哈尔滨": "黑龙江",
    "太原": "山西",
    "石家庄": "河北",
    "南昌": "江西",
}


def _norm_region(name: str) -> str:
    s = (name or "").strip()
    for suffix in (
        "维吾尔自治区",
        "壮族自治区",
        "回族自治区",
        "自治区",
        "特别行政区",
        "省",
        "市",
    ):
        if s.endswith(suffix) and len(s) > len(suffix):
            s = s[: -len(suffix)]
            break
    return _REGION_ALIASES.get(s, s)


def _fmt_dt(t: dt.datetime) -> str:
    if t.hour == 0 and t.minute == 0 and t.second == 0:
        return t.strftime("%m/%d")
    if t.hour == 23 and t.minute == 59:
        return t.strftime("%m/%d")
    return t.strftime("%m/%d %H:%M")


def _fmt_span(w: RegionWindow) -> str:
    return f"{_fmt_dt(w.start)}–{_fmt_dt(w.end)}"


def _weekday_cn(d: dt.date) -> str:
    return _WEEKDAY[d.weekday()]


def _days_left(target: dt.date, today: dt.date) -> int:
    return (target - today).days


def load_user_config(path: Optional[Path] = None) -> dict[str, Any]:
    p = path or _CONFIG_PATH
    cfg = dict(DEFAULT_CONFIG)
    if not p.exists():
        return cfg
    try:
        raw = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        log.warning("读取软考提醒配置失败：%s", e)
        return cfg
    if not isinstance(raw, dict):
        return cfg
    for k in DEFAULT_CONFIG:
        if k in raw:
            cfg[k] = raw[k]
    return cfg


def set_user_flags(
    *,
    registered: Optional[bool] = None,
    paid: Optional[bool] = None,
    path: Optional[Path] = None,
) -> dict[str, Any]:
    """更新报名/缴费标记，保留文件里的其它字段。"""
    p = path or _CONFIG_PATH
    raw: dict[str, Any] = dict(DEFAULT_CONFIG)
    if p.exists():
        try:
            loaded = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw.update(loaded)
        except (OSError, json.JSONDecodeError):
            pass
    if registered is not None:
        raw["registered"] = bool(registered)
    if paid is not None:
        raw["paid"] = bool(paid)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_user_config(p)


def ensure_default_config(path: Optional[Path] = None) -> Path:
    """若无用户配置则写入一份可改的默认文件。"""
    p = path or _CONFIG_PATH
    p.parent.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        sample = {
            **DEFAULT_CONFIG,
            "_comment": "region 填浙江/上海/江苏等；registered/paid 报名缴费后改 true",
        }
        p.write_text(json.dumps(sample, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        log.info("已写入默认配置：%s", p)
    return p


def resolve_user_window(
    region: str, windows: tuple[RegionWindow, ...] = H2_WINDOWS
) -> Optional[RegionWindow]:
    key = _norm_region(region)
    if not key:
        return None
    for w in windows:
        if w.region == key:
            return w
    return None


def window_status(w: RegionWindow, now: dt.datetime) -> str:
    if now < w.start:
        return "upcoming"
    if now <= w.end:
        return "open"
    pay_end = w.pay_end
    if pay_end is not None and now <= pay_end:
        return "pay_only"
    return "closed"


def _urgent_windows(now: dt.datetime, windows: tuple[RegionWindow, ...]) -> list[tuple[RegionWindow, str]]:
    out: list[tuple[RegionWindow, str]] = []
    for w in windows:
        st = window_status(w, now)
        if st == "upcoming":
            days_to_start = (w.start.date() - now.date()).days
            if days_to_start == 0:
                out.append((w, "今日开报"))
            elif days_to_start <= 2:
                out.append((w, "即将开报"))
        elif st == "open":
            days_to_end = (w.end.date() - now.date()).days
            if days_to_end <= 5:
                out.append((w, "即将截止"))
            elif now.date() == w.start.date():
                out.append((w, "今日开报"))
            else:
                out.append((w, "报名中"))
        elif st == "pay_only":
            out.append((w, "仅缴费"))
    # 优先：即将截止 > 今日开报 > 即将开报 > 仅缴费 > 报名中
    rank = {"即将截止": 0, "今日开报": 1, "即将开报": 2, "仅缴费": 3, "报名中": 4}
    out.sort(key=lambda x: (rank.get(x[1], 9), x[0].end))
    return out


def phase_for(now: dt.datetime) -> str:
    today = now.date()
    if today > EXAM_END:
        return "done"
    if EXAM_START <= today <= EXAM_END:
        return "exam"
    if ADMIT_HINT_START <= today < EXAM_START:
        return "admit"
    return "signup"


def _checklist(phase: str, cfg: dict[str, Any], user_w: Optional[RegionWindow], now: dt.datetime) -> list[str]:
    registered = bool(cfg.get("registered"))
    paid = bool(cfg.get("paid"))
    items: list[str] = []
    if phase == "signup":
        if not registered:
            items.extend(
                [
                    "打开报名入口，确认本省是否已开通（各地窗口不同、有的只有一周）",
                    "准备：白底证件照 JPG（>30KB，约 295×413）、身份证",
                    "属地材料（居住证/连续社保/学籍，按本省通知三选一或按要求）",
                    "国家网络身份认证 APP 实名（多省改为扫码登录）",
                    "提交后盯审核，通过后务必缴费；多数地区不设补报",
                ]
            )
            if user_w is not None:
                st = window_status(user_w, now)
                if st == "upcoming":
                    items.insert(0, f"你关注的「{user_w.region}」尚未开报，先备齐材料，开报当天提交")
                elif st == "open":
                    left = user_w.end - now
                    hours = int(left.total_seconds() // 3600)
                    items.insert(0, f"你关注的「{user_w.region}」正在报名，约剩 {hours} 小时，尽快提交")
                elif st == "pay_only":
                    items.insert(0, f"「{user_w.region}」报名已截止，若已审过请马上缴费")
                elif st == "closed":
                    items.insert(0, f"「{user_w.region}」窗口已过，核对系统是否显示报名成功")
        else:
            if not paid:
                items.append("已填报：登录系统看审核状态，通过后立刻缴费")
            else:
                items.append("已缴费：视为报名成功。接下来等准考证打印通知（约考前 3 天）")
            items.append("收藏报名入口，避免只记了培训机构的二手链接")
    elif phase == "admit":
        items.extend(
            [
                f"准考证打印窗口临近：{ADMIT_TYPICAL}",
                "登录报名系统下载并打印纸质准考证，逾期可能无法考",
                "核对科目、批次、考点；备好身份证原件",
            ]
        )
    elif phase == "exam":
        items.extend(
            [
                "今日/本周末考试：带身份证 + 纸质准考证，提前到场做人脸核验",
                "机考：按准考证批次入场；勿带手机入座",
            ]
        )
    return items


def build_reminder(
    now: Optional[dt.datetime] = None,
    *,
    config: Optional[dict[str, Any]] = None,
    windows: tuple[RegionWindow, ...] = H2_WINDOWS,
) -> Optional[tuple[str, str]]:
    """生成 (title, content)。无需推送时返回 None。"""
    now = now or dt.datetime.now()
    cfg = config if config is not None else load_user_config()
    if not cfg.get("enabled", True):
        return None

    phase = phase_for(now)
    if phase == "done":
        return None

    today = now.date()
    wd = _weekday_cn(today)
    exam_left = _days_left(EXAM_START, today)
    title = f"软考报名提醒｜{today.isoformat()} 周{wd}"
    if phase == "exam":
        title = f"软考考试日｜{today.isoformat()} 周{wd}"
    elif phase == "admit":
        title = f"软考准考证｜{today.isoformat()} 周{wd}"

    lines: list[str] = []
    if phase == "signup":
        lines.append("【今日状态】2026 下半年报名窗口陆续开启，请当天确认本省是否可报")
    elif phase == "admit":
        lines.append("【今日状态】报名已过，转入准考证打印")
    else:
        lines.append("【今日状态】考试周，按准考证批次赴考")

    if exam_left > 0:
        lines.append(f"距考试 {exam_left} 天（计划 {EXAM_START.isoformat()}–{EXAM_END.isoformat()}，多数科目前两天考完）")
    elif exam_left == 0:
        lines.append(f"今天起考试（计划至 {EXAM_END.isoformat()}）")
    else:
        lines.append(f"考试进行中（至 {EXAM_END.isoformat()}）")

    region = str(cfg.get("region") or "").strip()
    subject = str(cfg.get("subject") or "").strip()
    user_w = resolve_user_window(region, windows) if region else None
    if region:
        if user_w is None:
            lines.append(f"【你关注的地区】{region}：日历里尚无精确窗口，以官网当地公告为准")
        else:
            st = window_status(user_w, now)
            extra = f"；{user_w.note}" if user_w.note else ""
            pay = f"；缴费至 {_fmt_dt(user_w.pay_end)}" if user_w.pay_end else ""
            label = {"upcoming": "未开报", "open": "报名中", "pay_only": "仅缴费", "closed": "已截止"}[st]
            lines.append(
                f"【你关注的地区】{user_w.region} {label} {_fmt_span(user_w)}{pay}{extra}"
            )
    else:
        lines.append("【你关注的地区】未指定（可在 data/ruankao-reminder.json 填 region，如 浙江）")
    if subject:
        lines.append(f"意向科目：{subject}")

    items = _checklist(phase, cfg, user_w, now)
    if items:
        lines.append("")
        lines.append("【今日待办】")
        for i, it in enumerate(items, 1):
            lines.append(f"{i}. {it}")

    if phase == "signup":
        urgent = _urgent_windows(now, windows)
        if urgent:
            lines.append("")
            lines.append("【已公布窗口】")
            shown = 0
            for w, tag in urgent:
                if shown >= 10:
                    break
                mark = "! " if tag in ("即将截止", "今日开报") else ""
                note = f" {w.note}" if w.note else ""
                lines.append(f"· {mark}{w.region} {tag} {_fmt_span(w)}{note}")
                shown += 1
        unpublished = "、".join(UNPUBLISHED[:10])
        lines.append(f"尚未见精确窗口（节选）：{unpublished} 等，每天打开官网核对")
        lines.append("")
        lines.append("【下半年开考科目】")
        lines.extend(f"· {s}" for s in H2_SUBJECTS)

    lines.append("")
    lines.append("【官方入口】")
    lines.append(f"官网 {OFFICIAL_HOME}")
    lines.append(f"报名 {OFFICIAL_SIGNUP}")
    lines.append(f"日历截至 {CALENDAR_AS_OF.isoformat()}，最终以当地公告为准")
    return title, "\n".join(lines)


def _load_state() -> dict[str, Any]:
    if not _STATE_PATH.exists():
        return {}
    try:
        data = json.loads(_STATE_PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_state(state: dict[str, Any]) -> None:
    _STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    _STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def send_ruankao_reminder(
    *,
    dry_run: bool = False,
    force: bool = False,
    push: bool = True,
    now: Optional[dt.datetime] = None,
) -> dict[str, Any]:
    now = now or dt.datetime.now()
    ensure_default_config()
    cfg = load_user_config()
    if not cfg.get("enabled", True) and not force:
        log.info("软考提醒已关闭（data/ruankao-reminder.json enabled=false）")
        return {"ok": True, "skipped": "disabled"}

    cfg_build = dict(cfg)
    if force:
        cfg_build["enabled"] = True
    built = build_reminder(now, config=cfg_build)
    if built is None:
        log.info("当前阶段无需推送（考试已结束或未启用）")
        return {"ok": True, "skipped": "done"}

    title, content = built
    today = now.date().isoformat()
    state = _load_state()
    if not force and not dry_run and state.get("last_date") == today:
        log.info("今日已推送过，跳过（--force 可重发）")
        return {"ok": True, "skipped": "already", "title": title}

    log.info("文案标题：%s", title)
    if dry_run:
        log.info("dry-run 正文：\n%s", content)
        return {"ok": True, "dry_run": True, "title": title, "content": content}

    sent = False
    if push:
        sent = send_pushplus(title, content, template="txt")
        if not sent:
            return {"ok": False, "title": title, "sent": False}

    if push or not dry_run:
        _save_state({"last_date": today, "title": title, "updated_at": now.isoformat(timespec="seconds")})
    return {"ok": True, "title": title, "sent": sent}
