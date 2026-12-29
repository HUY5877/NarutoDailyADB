"""四种已实测的玩法。日历决定本周有没有，入口卡片决定今天几点能开战。"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone


BEIJING = timezone(timedelta(hours=8))
Point = tuple[int, int]


@dataclass(frozen=True)
class Rule:
    title: str
    start: Point
    task: Point
    round_seconds: int
    challenge: str = '获胜一次'


# 顺序也是只为周宝箱时的优先级。未验证的玩法没有默认打法。
RULES = {
    'duel': Rule('无差别对战', (1710, 923), (1332, 1000), 60),
    'team': Rule('集结团队战', (1761, 944), (1175, 1001), 60),
    'squad': Rule('小队激斗', (1273, 816), (1591, 980), 60),
    'hundred': Rule('百忍大战', (1809, 963), (1811, 582), 300, '单局存活两分钟'),
}


@dataclass(frozen=True)
class Card:
    center: Point
    hours: str


def period(at: datetime):
    """每日重新读开放时间，周一 05:00 额外丢弃之前的任务进度。"""
    local = at.astimezone(BEIJING)
    shifted = (local - timedelta(hours=5)).date()
    return local.date(), shifted - timedelta(days=shifted.weekday())


def eligible(calendar, cards, at: datetime, *, mode='auto', blocked=()):
    """只使用实测过的时段和已识别的入口。指定玩法缺席时不换成别的。"""
    hour = at.astimezone(BEIJING).hour
    return [
        name for name in RULES
        if mode in ('auto', name) and name not in blocked
        and calendar.get(name) in ('permanent', 'current')
        and (card := cards.get(name)) is not None
        and (card.hours == 'all_day' or (card.hours == 'noon' and hour >= 12))
    ]
