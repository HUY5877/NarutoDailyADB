"""水牢秘境。水牢解控、躲两排气泡和追击本体。"""
from dataclasses import replace

from .actions import Command, strike, walk


def observe(plan, s, t):
    # 下沿的脚环会被血条遮住。气泡和水光偶尔会在远处拼出蓝圈，别立刻向下折返。
    if s.trapped or s.cue or s.pickup or s.bubbles_x is not None:
        return s
    prev = plan.last_position
    turning_down = s.upper_bubbles_x is not None or (s.enemy and s.enemy[1] >= 440)
    if (turning_down and s.player and prev and prev[1] >= 475
            and t >= plan.under_attack_until and t-max(plan.last_escape, plan.last_move) > .6
            and 0 < t-plan.position_at <= .45
            and prev[1]-s.player[1] >= 100 and abs(prev[0]-s.player[0]) >= 180):
        return replace(s, player=None)
    return s


def react(plan, s, t):
    if s.trapped:
        if not s.substitute or t - plan.last_escape < 1.5:
            return Command('水牢中等待解控机会')
        plan.last_escape = t
        return strike('被水牢困住，尝试替身解控', '替身')
    # 残血被分身打中时，下一击可能紧跟着来。先核对受击前的血量。
    if (s.substitute and s.hit_from is not None and plan.last_hp is not None
            and abs(s.hit_from-plan.last_hp) <= 1 and t-plan.last_escape > 3):
        plan.last_escape = plan.last_dodge = t
        return strike('水牢受击只剩一线血，尝试替身', '替身')
    # 后半场两侧都可能来泡。被抓后人物升空，首领还会回血，要在接触前离开。
    if t > 35 and s.player and s.upper_bubbles_x is not None and _upper_wave_near(plan, s, t):
        if s.bubbles_x is not None and abs(s.player[0]-s.bubbles_x) < 360:
            return strike('两排气泡交叠，原地攻击')
        if s.player[1] <= 395 and t-max(plan.last_bubble_dodge, plan.last_upper_dodge) > 3.5:
            plan.last_upper_dodge = plan.last_dodge = t
            return walk('下移避开上排小气泡', 0, 1, min(1350, (465-s.player[1])*9))
    if s.bubbles_x is not None:
        player = s.player
        # 技能水光可能让上一帧的脚环落在首领脚下，优先用当前画面的下排位置。
        if not player and s.water_edge_x is not None:
            player = (s.water_edge_x, 530)
        if not player and plan.last_move < plan.position_at and t-plan.position_at < 1.2:
            player = plan.last_position
            if player and player[1] >= 400 and s.water_lower_x is not None:
                player = (s.water_lower_x, player[1])
        if player and player[1] >= 335 and _lower_wave_near(plan, s, player, t):
            retry = t-plan.last_bubble_dodge <= 3.5
            plan.last_bubble_dodge = plan.last_dodge = t
            reason = '起身后仍在下排，补走避开小气泡' if retry else '上移避开下排小气泡'
            return walk(reason, 0, -1, min(1400, max(600, (player[1]-310)*9)))
    # 水柱连续击退时每次只掉一两点血，等大幅掉血时可能已经被困住。
    if (s.cue == 'water_jet' and s.substitute and s.hp and plan.last_hp and s.hp < plan.last_hp
            and 0 < plan.progress_at < t-3 and t-plan.last_escape > 3):
        plan.last_escape = t
        return strike('水柱连续击退，先用替身', '替身')


def _upper_wave_near(plan, s, t):
    at, previous, player = plan.upper_wave
    x = s.player[0]
    center = s.upper_bubbles_x
    plan.upper_wave = t, center, x
    gap = center-x
    if -320 < gap < 45:
        return True
    # 右侧也可能是已经飘过去的泡群。只在人物没换位、泡心向左且距离缩短时提前下移。
    return (s.player[1] <= 395 and 45 <= gap < 360 and 0 < t-at < .5
            and at > max(plan.last_move, plan.last_escape) and abs(x-player) < 45
            and 6 <= previous-center < 80 and previous-player > gap)


def _lower_wave_near(plan, s, player, t):
    # 从最下排上移需要一秒多。同侧泡群连续靠近时提前躲，避免等到贴脸才走。
    gap = player[0] - s.bubbles_x
    at, previous, x = plan.lower_wave
    dodge = plan.last_bubble_dodge
    if t-dodge <= 3.5:
        # 补走时保留旧读数。补走后 at < dodge，同一波不会再补走。
        if (not s.player or s.upper_bubbles_x is not None or dodge != plan.last_move
                or dodge <= plan.last_escape or t-dodge <= 1 or at < dodge):
            return False
        if t <= 35:
            # 首波右侧气泡靠近时，看起身后还在不在下排。
            return at == dodge and player[1] >= 400 and -300 < gap < 0 and gap-previous >= 6
        # 后半场两排都会来泡。上移被打断后，必须再次看清泡群正从首领方向逼近。
        if dodge <= 35 or player[1] < 390 or plan.upper_wave[0] > dodge or s.cue == 'water_jet':
            return False
        if (at > dodge and 0 < t-at < .5 and abs(player[0]-x) < 35
                and previous*gap > 0 and 25 <= abs(previous)-abs(gap) < 100
                and s.enemy and s.enemy[1] >= 365 and abs(gap) < 280
                and gap*(s.bubbles_x-s.enemy[0]) > 0):
            return True
        plan.lower_wave = t, gap, player[0]
        return False
    plan.lower_wave = t, gap, player[0]
    if (player[1] >= 400 and s.upper_bubbles_x is None and t-at < .4
            and at > max(plan.last_move, plan.last_escape) and previous*gap > 0
            and abs(previous)-abs(gap) >= 6):
        return abs(gap) < 430
    # 中排给上排气泡留出空间。普通受击闪避不会占用躲泡的间隔。
    return abs(gap) < (360 if player[1] >= 370 else 280)


def align(plan, s, t, dx, dy):
    if abs(dy) > 49:
        if (dy < 0 and s.player[1] >= 400
                and t-plan.last_upper_dodge < 2.4):
            return strike('躲过上排气泡后暂留在下方攻击')
        if dy > 0 and s.enemy[1] >= 365:
            # 首波从右边来。水柱打断上移时，首领还在下方，直接追过去会撞回同一波气泡。
            at, gap, _ = plan.lower_wave
            recent = t-plan.last_bubble_dodge < 2.4
            if (recent and t <= 35 and s.player[1] > 360 and s.upper_bubbles_x is None
                    and at == plan.last_bubble_dodge == plan.last_move and at > plan.last_escape
                    and -360 < gap < 0):
                plan.last_bubble_dodge = plan.last_dodge = t
                return walk('追击前补走避开下排气泡', 0, -1, min(1100, max(600, (s.player[1]-310)*9)))
            near = s.bubbles_x is not None and min(
                abs(s.player[0]-s.bubbles_x), abs(s.enemy[0]-s.bubbles_x)) < 360
            if recent or (s.player[1] <= 360 and near):
                return strike('暂留在下排气泡外侧攻击')
    # 开场首领在右侧落地后常会立刻往下走。
    # 只在这一排看清双方且下排没有气泡时斜走，避免横走后再追一段。
    if (11 <= t <= 13.5
            and 390 <= s.player[1] <= 425 and 185 <= dx <= 260 and abs(dy) <= 15
            and s.bubbles_x is None):
        return walk('首领落在右侧，斜走追到下排', 1, 1, 650)


def search(plan, s, t):
    if not s.player and s.upper_bubbles_x is not None and not s.arrow:
        return strike('复查上排气泡旁的脚环')
    # 开场特效会同时盖住两边脚环，刚打中时不要盲目向左走。
    if (11 <= t <= 13.5
            and not (s.player or s.enemy or s.arrow) and t-plan.progress_at < 4
            and plan.last_position and plan.last_position[0] < 480):
        return Command('开场命中后等脚环露出再追')
