"""从同一账号的完整单刷记录估算拿满目标胜场的总时间，默认五胜。只读本地 CSV 或一份单刷日志，不连接游戏。"""

import argparse
import csv
from collections import defaultdict, deque
from dataclasses import dataclass, replace
from itertools import combinations
import math
from pathlib import Path
import re


MAPS = ('水牢', '落岩', '毒风', '雷霆', '罡体', '阴阳', '烈炎')
# 只读 handler 在已确认回房后写的这一行。胜利动画和首胜通知都不能单独证明领奖。
ROUND = re.compile(
    r'秘境第(\d+)场回房，地图 ([^，]+)秘境，停止原因 ([^，]+)，(已确认奖励|未确认奖励)。'
    r'.*?。出战到回房 (\d+\.\d+) 秒(?:，上次回房到出战 (\d+\.\d+) 秒)?'
)


@dataclass(frozen=True)
class Redraw:
    """换完必打的那一场。"""
    repeat: float
    win_rate: float
    seconds: float


@dataclass
class Results:
    count: int = 0
    wins: int = 0
    seconds: float = 0
    redraw: Redraw | None = None

    def add(self, won, seconds):
        self.count += 1
        self.wins += won
        self.seconds += seconds


def read_log(path, gap):
    maps = {}
    count = 0
    intervals = 0.
    with path.open(encoding='utf-8-sig') as stream:
        for line_no, line in enumerate(stream, 1):
            if '场回房，地图' not in line:
                continue
            found = ROUND.search(line)
            if not found:
                raise ValueError(f'第 {line_no} 行缺少地图、结果或出战到回房用时')
            number, name, stop, reward, raw, pause = found.groups()
            if int(number) != count+1 or bool(pause) != bool(count):
                raise ValueError(f'第 {line_no} 行场次或间隔不连续，请只选一次单刷的完整日志')
            won = reward == '已确认奖励'
            if name not in MAPS or (not won and stop != '秘境失败结算'):
                raise ValueError(f'第 {line_no} 行地图或胜负未确认，无法估算')
            seconds = float(raw)
            intervals += float(pause or 0)
            if not math.isfinite(seconds) or seconds <= 0 or not math.isfinite(intervals):
                raise ValueError(f'第 {line_no} 行用时有误')
            maps.setdefault(name, Results()).add(won, seconds)
            count += 1
    if not count:
        raise ValueError('未找到秘境回房日志')
    if gap is None:
        if count == 1:
            raise ValueError('只有一场，无法计算间隔，请用 --gap 填回房到下次出战的秒数')
        gap = intervals / (count-1)
    elapsed = sum(item.seconds for item in maps.values()) + intervals
    for item in maps.values():
        item.seconds += item.count * gap
    return maps, gap, elapsed


def read_periods(path, gap, holdout):
    early, tails = {}, defaultdict(deque)

    def add(maps, name, won, seconds):
        maps.setdefault(name, Results()).add(won, seconds + gap)

    with path.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = ('忍者', '战力', '地图', '结果', '出战到回房秒')
        if not set(required).issubset(reader.fieldnames or ()):
            raise ValueError('需要列名 忍者、战力、地图、结果、出战到回房秒')
        for row in reader:
            hero, power, name, result, raw = ((row[k] or '').strip() for k in required)
            try:
                seconds = float(raw)
            except ValueError:
                seconds = 0
            if (not hero or not power or name not in MAPS or result not in ('胜', '负')
                    or not math.isfinite(seconds) or seconds <= 0):
                raise ValueError(f'第 {reader.line_num} 行有误，请填忍者、战力、地图、胜或负、正数秒数')
            version = (row.get('版本') or '').strip()
            key = hero, power, version
            maps = early.setdefault(key, {})
            won = result == '胜'
            if holdout:
                # 每组只缓存最后几场，数据交错时仍按本组的实战顺序分段。
                tail = tails[key]
                tail.append((name, won, seconds))
                if len(tail) <= holdout:
                    continue
                name, won, seconds = tail.popleft()
            add(maps, name, won, seconds)
    if not early:
        raise ValueError('没有单刷记录')
    later = {}
    for key, tail in tails.items():
        later[key] = {}
        for row in tail:
            add(later[key], *row)
    return early, later


def read_results(path, gap):
    early, _ = read_periods(path, gap, 0)
    return {key[:2] if not key[2] else key: maps for key, maps in early.items()}


def combine(rows):
    # 同一份名单共享换图次数。先合并对局，再算换图收益，不能把各图的省时相加。
    total = Results()
    for row in rows:
        total.count += row.count
        total.wins += row.wins
        total.seconds += row.seconds
    return total


def expected_exits(total, target, *, wins=5, limit=3):
    """换完必须打下一张。按还差几胜和还可换几次计算平均退出次数。"""
    p = target.count / total.count
    win = target.redraw.win_rate if target.redraw else total.wins / total.count
    other_win = (total.wins - target.wins) / total.count
    exits = [0.] * (limit + 1)
    for _ in range(wins):
        previous, exits = exits, [0.] * (limit + 1)
        for j in range(1, limit + 1):
            after = win * previous[j - 1] + (1 - win) * exits[j - 1]
            # 普通战败后胜场、换图机会均不变，把这部分移到等式左边。
            exits[j] = (p * (1 + after) + other_win * previous[j]) / (p + other_win)
    return exits[limit]


def break_even(total, target):
    # 退出省下这一场，但放弃的胜场需要按全图平均每胜时间补回来。
    per_win = total.seconds / total.wins
    edge = (target.seconds - target.wins * per_win) / target.count
    if target.redraw:
        if target.redraw.repeat == 1:
            return 0.
        edge -= target.redraw.seconds - target.redraw.win_rate * per_win
    return edge


def round_time_limits(total, target, gap, reroll, *, goal=None):
    """保持其他地图记录不变，算单图按原胜率和全胜时，打与换等时的出战到回房均值。"""
    other_wins = total.wins - target.wins
    if not other_wins or (target.redraw and target.redraw.repeat == 1):
        return None

    def threshold(all_maps, row):
        fee = reroll
        if goal is not None:
            fee -= goal.wait_saved_per_exit(all_maps, row)
        if row.redraw:
            # 重抽到原图时仍要打。只在抽到别的图时才省去这一局。
            fee *= (1 - row.count / all_maps.count) / (1 - row.redraw.repeat)
        per_win = (all_maps.seconds - row.seconds + row.count * fee) / other_wins
        return fee - gap + row.wins / row.count * per_win

    # 该图若能全胜，抽回原图时也能赢。另算这时的连败等待。
    perfect = replace(target, wins=target.count)
    if perfect.redraw:
        repeat = perfect.redraw.repeat
        rate = repeat + (1 - repeat) * other_wins / (total.count - target.count)
        perfect.redraw = replace(perfect.redraw, win_rate=rate)
    return threshold(total, target), threshold(replace(total, wins=other_wins + target.count), perfect)


def savings(total, target, reroll, *, wins=5):
    return expected_exits(total, target, wins=wins) * (break_even(total, target) - reroll)


def finish_chance(total, target=None, *, wins=5, limit=3, defeat_limit=2):
    """在连败停手前拿满目标胜场的概率。"""
    win = total.wins / total.count
    if target is None or not limit:
        return (1 - (1 - win) ** defeat_limit) ** wins
    reroll = target.count / total.count
    other_win = (total.wins - target.wins) / total.count
    other_loss = 1 - reroll - other_win
    after = target.redraw.win_rate if target.redraw else win
    # 数组下标是剩余换图次数。胜利清空连败，退出重抽不清空。
    fresh = [1.] * (limit + 1)
    for _ in range(wins):
        # 从再输一次就停手开始往回算。胜利后还差的胜场减一，并清空连败。
        retry = [0.] * (limit + 1)
        for _ in range(defeat_limit):
            # 换完的那一场必须打，输掉后不清空连败。
            forced = [after * a + (1 - after) * b for a, b in zip(fresh, retry)]
            current = [win * fresh[0] + (1 - win) * retry[0]]
            for j in range(1, limit + 1):
                current.append(other_win * fresh[j] + other_loss * retry[j] + reroll * forced[j - 1])
            retry = current
        fresh = retry
    return fresh[limit]


def expected_stops(total, target=None, *, wins=5, limit=3, defeat_limit=2):
    """遇到连败就暂停。继续时连败归零，保留已赢场次和剩余换图次数。"""
    loss = (total.count - total.wins) / total.count
    streak = loss ** defeat_limit
    if target is None or not limit:
        # 每一胜前可能反复停手，同一轮连续失败的概率为 streak。
        return wins * streak / (1 - streak)

    redraw = target.count / total.count
    forced_win = target.redraw.win_rate if target.redraw else total.wins / total.count
    normal_win = (total.wins - target.wins) / total.count
    normal_loss = (total.count - target.count - total.wins + target.wins) / total.count
    fresh = [0.] * (limit + 1)
    for _ in range(wins):
        after_win, fresh = fresh, []
        # fewer[k] 表示少一次换图机会、再输 k 次就暂停时，到目标还要停几次。
        # 先填不能再换图的情形。k 为 0 时含眼前这次停手。
        fewer = [after_win[0] + loss ** k / (1 - streak) for k in range(defeat_limit + 1)]
        fresh.append(fewer[-1])
        for j in range(1, limit + 1):
            won = normal_win * after_win[j] + redraw * forced_win * after_win[j - 1]
            stops = [1.]
            for k in range(defeat_limit):
                stops.append(won + normal_loss * stops[k] + redraw * (1 - forced_win) * fewer[k])
            # 连败期间一次也没换图，重开又回到本状态。补上这条路径后续的停手次数。
            restart = stops[-1] / (1 - normal_loss ** defeat_limit)
            fewer = [v + normal_loss ** k * restart for k, v in enumerate(stops)]
            fresh.append(restart)
    return fresh[-1]


@dataclass(frozen=True)
class Goal:
    wins: int = 5
    defeat_limit: int = 2
    repeat: float | None = None
    resume_wait: float = 0.

    def choose(self, maps, names, total):
        target = combine(maps[name] for name in names)
        if self.repeat is None or len(maps) < 2:
            return target
        # 先按退出前的地图分开算。换掉落岩，仍可能抽到名单里的罡体。
        win_rate = seconds = 0.
        for name in names:
            row = maps[name]
            share = row.count / target.count
            other = (1 - self.repeat) / (total.count - row.count)
            win_rate += share * (self.repeat * row.wins / row.count + other * (total.wins - row.wins))
            seconds += share * (self.repeat * row.seconds / row.count + other * (total.seconds - row.seconds))
        target.redraw = Redraw(self.repeat, win_rate, seconds)
        return target

    @property
    def label(self):
        return {1: '首胜', 5: '五胜'}.get(self.wins, f' {self.wins} 胜')

    def chance(self, total, target=None):
        return finish_chance(total, target, wins=self.wins, defeat_limit=self.defeat_limit)

    def wait(self, total, target=None):
        if not self.resume_wait:
            return 0.
        return self.resume_wait * expected_stops(
            total, target, wins=self.wins, defeat_limit=self.defeat_limit)

    def wait_saved_per_exit(self, total, target):
        if not self.resume_wait:
            return 0.
        saved = self.wait(total) - self.wait(total, target)
        return saved / expected_exits(total, target, wins=self.wins)

    def gain(self, total, target, reroll):
        gain = savings(total, target, reroll, wins=self.wins)
        return gain + (self.wait(total) - self.wait(total, target))

    def elapsed(self, total, gap):
        return self.wins * total.seconds / total.wins - gap + self.wait(total)


def best_choices(maps, reroll, goal=Goal()):
    """同一批记录比较所有名单。返回最快的一组，以及估计一次跑完概率不低于全打的最快一组。"""
    total = combine(maps.values())
    baseline = goal.chance(total)
    candidates = [((), 0., baseline)]
    names = [name for name in MAPS if name in maps]
    # 独立重抽时，全退只会多花换图时间。指定重抽概率后，下一张的分布可能不同。
    include_all = goal.repeat is not None and len(names) > 1
    for n in range(1, len(names) + int(include_all)):
        for pick in combinations(names, n):
            target = goal.choose(maps, pick, total)
            gain = goal.gain(total, target, reroll)
            if gain >= .05:
                candidates.append((pick, gain, goal.chance(total, target)))

    def order(item):
        return round(item[1], 1), round(item[2], 12), -len(item[0])

    steady = [c for c in candidates if c[2] >= baseline or math.isclose(c[2], baseline, rel_tol=1e-12)]
    return max(candidates, key=order), max(steady, key=order)


def chance_note(total, target=None, goal=Goal()):
    if total.wins == total.count:
        return '' if target else '，样本全胜，连败风险未知'
    chance = goal.chance(total, target)
    if chance >= .9995:
        return '，一次跑完的概率超过 99.9%'
    if chance < .0005:
        return '，一次跑完的概率低于 0.1%'
    return f'，一次跑完约 {chance:.1%}'


def check_pick(maps, pick, gap, reroll, goal=Goal()):
    total = combine(maps.values())
    label = f'后段 {total.wins} 胜 / {total.count} 场'
    if not total.wins:
        return f'{label}，缺少胜场，无法复核'
    base = goal.elapsed(total, gap)
    label += f'，全打{goal.label}约 {base:.1f} 秒'
    label += chance_note(total, goal=goal)
    if not pick:
        return label
    missing = [name for name in pick if name not in maps]
    if missing:
        return f'{label}。缺少{"、".join(missing)}记录，无法复核换图'
    if len(pick) == len(maps) and (len(maps) == 1 or goal.repeat is None):
        return f'{label}。没有名单外的对局，无法复核换图'
    target = goal.choose(maps, pick, total)
    gain = goal.gain(total, target, reroll)
    change = f'省 {gain:.1f} 秒' if gain > 0 else f'多用 {-gain:.1f} 秒'
    if abs(gain) < .05:
        change = '与全打持平'
    sample = '、'.join(f'{name} {maps[name].count} 场' for name in pick)
    return f'{label}。仍换{"、".join(pick)}约 {base-gain:.1f} 秒，{change}{chance_note(total, target, goal)}（{sample}）'


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('path', type=Path, help='同一账号、同一打法的 UTF-8 对局记录')
    parser.add_argument('--log', action='store_true', help='读取单次秘境任务的回房日志，默认使用实际平均间隔')
    parser.add_argument('--gap', type=float, help='正常回房到下次点击出战的平均秒数，CSV 必填')
    parser.add_argument('--reroll', type=float, help='出战、退出到再次点击出战的总秒数。不填时只估算换图要多快才省时')
    parser.add_argument('--combine', nargs='+', choices=MAPS, metavar='地图',
                        help='额外比较一份换图名单，例如 --combine 落岩 罡体')
    parser.add_argument('--repeat', type=float, metavar='概率',
                        help='假设退出后抽回原图的概率为 0 到 1，其余图按原比例分配。默认独立重抽')
    parser.add_argument('--best', action='store_true', help='结合 --reroll 比较所有换图名单，同时检查一次跑完概率')
    parser.add_argument('--holdout', type=int, metavar='场数',
                        help='配合 --best，按 CSV 顺序在每组末尾留出这些场次，仅复核前段挑出的名单')
    parser.add_argument('--wins', type=int, default=5, help='目标胜场，默认 5。只拿首胜时填 1')
    parser.add_argument('--defeat-limit', type=int, default=2, help='连续战败几场会停手，默认 2，对应 max_consecutive_defeats')
    parser.add_argument('--resume-wait', type=float, default=0, metavar='秒',
                        help='每次连败停手到继续出战，正常间隔之外额外等的秒数，默认 0')
    args = parser.parse_args(argv)
    if args.wins < 1:
        parser.error('--wins 需要正整数')
    if not 1 <= args.defeat_limit <= 10:
        parser.error('--defeat-limit 需要 1 到 10 之间的整数')
    if args.repeat is not None and not 0 <= args.repeat <= 1:
        parser.error('--repeat 需要 0 到 1 之间的概率')
    goal = Goal(args.wins, args.defeat_limit, args.repeat, args.resume_wait)
    if args.holdout is not None and (args.holdout < 1 or not args.best or args.log):
        parser.error('--holdout 需要正整数，只用于 CSV 与 --best')
    if args.best and args.reroll is None:
        parser.error('--best 需要用 --reroll 填写一次换图的总秒数')
    if args.combine and (not 2 <= len(args.combine) <= 6 or len(set(args.combine)) != len(args.combine)):
        parser.error('--combine 需要 2 到 6 张不同的地图，可选' + '、'.join(MAPS))
    if not all(math.isfinite(t) and t >= 0 for t in (args.gap, args.reroll, args.resume_wait) if t is not None):
        parser.error('时间必须是有限的非负秒数')
    try:
        if args.log:
            maps, args.gap, elapsed = read_log(args.path, args.gap)
            groups = {('本次单刷', None, ''): maps}
            print(f'日志中出战至最后回房共 {elapsed:.1f} 秒。估算采用每场间隔 {args.gap:.2f} 秒。')
        else:
            if args.gap is None:
                parser.error('读取 CSV 请填写 --gap')
            groups, later = read_periods(args.path, args.gap, args.holdout or 0)
    except (OSError, ValueError, csv.Error) as exc:
        parser.error(str(exc))
    if goal.wins == 1:
        print('从首次点击出战到首胜回房。最多换三次，换完下一张必打。')
    else:
        print(f'从首次点击出战到第{goal.label}回房。最多换三次，换完下一张必打。')
    draw = '按实测比例独立抽图' if args.repeat is None else (
        f'假设退出后抽回原图的概率为 {args.repeat:.1%}，其他图按实测比例分配')
    wait = f'每次连败停手另等 {goal.resume_wait:g} 秒' if goal.resume_wait else '未计中断后人工恢复的等待'
    print(f'{draw}，失败计时，{wait}。样本少时结果易变。')
    if goal.resume_wait:
        print('继续时连败归零，保留已赢场次和剩余换图次数。掉线等其他中断另计。')
    stop = {1: '首次战败', 2: '两连败'}.get(goal.defeat_limit, f'连续战败 {goal.defeat_limit} 场')
    target = '拿到首胜' if goal.wins == 1 else f'拿满{goal.label}'
    print(f'一次跑完指在{stop}停手前{target}，假设战败不扣券、换图不清空连败。')
    if args.holdout:
        print(f'每组只用前段选图，留出最后 {args.holdout} 场复核。后段仍是估算，未实际退出换图。')
    for key, maps in groups.items():
        hero, power, version = key
        total = combine(maps.values())
        label = f'{hero} {power} 战力' if power else hero
        if version:
            label += f'，版本 {version}'
        if args.holdout:
            if not maps:
                print(f'{label}，只有 {combine(later[key].values()).count} 场，留出后没有前段记录')
                continue
            label += '，前段'
        print(f'\n{label}，{total.wins} 胜 / {total.count} 场')
        if not total.wins:
            print(f'没有胜场，无法估计{goal.label}时间')
            continue
        base = goal.elapsed(total, args.gap)
        print(f'全打{goal.label}约 {base:.1f} 秒{chance_note(total, goal=goal)}')
        if len(maps) == 1:
            print('只遇到一张图，无法比较')
            continue
        if args.best:
            quickest, steady = best_choices(maps, args.reroll, goal)
            print(f'已遇到 {len(maps)} 种图。用同一批记录挑选和估算，结果可能偏乐观，建议用后续记录复测。')
            for title, (pick, gain, _) in [(f'按{goal.label}用时选', quickest), ('要求一次跑完概率不低于全打', steady)]:
                if pick:
                    target = goal.choose(maps, pick, total)
                    print(f'{title}，换{"、".join(pick)}，约 {base - gain:.1f} 秒，省 {gain:.1f} 秒'
                          f'{chance_note(total, target, goal)}')
                else:
                    print(f'{title}，保留全打')
                if args.holdout:
                    print('  ' + check_pick(later[key], pick, args.gap, args.reroll, goal))
                if quickest == steady:
                    break
        choices = [[name] for name in MAPS if name in maps]
        if args.combine:
            choices.append(args.combine)
        for names in choices:
            missing = [name for name in names if name not in maps]
            if missing:
                print(f'缺少{"、".join(missing)}记录，无法估算这份换图名单')
                continue
            row = goal.choose(maps, names, total)
            label = f'只换{"、".join(names)}（原记录 {row.wins} 胜 / {row.count} 场）'
            edge = break_even(total, row) + goal.wait_saved_per_exit(total, row)
            threshold = f'每次换图约 {edge:.1f} 秒时持平' if edge > 0 else '换图即使不花时间也不会更快'
            note = chance_note(total, row, goal)
            if args.reroll is None:
                print(f'{label}{threshold}{note}')
                continue
            gain = goal.gain(total, row, args.reroll)
            change = f'省 {gain:.1f} 秒' if gain > 0 else f'多 {-gain:.1f} 秒'
            if abs(gain) < .05:
                change = '与全打持平'
            print(f'{label}约 {base - gain:.1f} 秒，{change}{note}。{threshold}')
            if len(names) == 1 and (limits := round_time_limits(total, row, args.gap, args.reroll, goal=goal)):
                mean = row.seconds / row.count - args.gap
                current, perfect = limits
                detail = f'按原胜率，平均 {current:.1f} 秒时与换图持平。' if 0 < row.wins < row.count and current > 0 else ''
                print(f'  {names[0]}出战到回房平均 {mean:.1f} 秒。{detail}若能全胜，平均每局少于 {perfect:.1f} 秒就值得打。')


if __name__ == '__main__':
    main()
