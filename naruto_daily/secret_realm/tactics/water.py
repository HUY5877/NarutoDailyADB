"""水牢秘境。水牢解控、躲两排气泡和追击本体。"""
from .actions import Command, strike, walk


def react(plan, s, t):
    if s.trapped:
        if not s.substitute or t - plan.last_escape < 1.5:
            return Command('水牢中等待解控机会')
        plan.last_escape = t
        return strike('被水牢困住，尝试替身解控', '替身')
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
            if player and player[1] >= 400 and s.water_tendo_x is not None:
                player = (s.water_tendo_x, player[1])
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
    at, previous = plan.lower_wave
    if t-plan.last_bubble_dodge <= 3.5:
        # 刚起身时上移可能只走几十像素。首波右侧气泡仍逼近且脚环还在下排，补走一次。
        # 保留首次躲避的读数，补走后 last_move 改变，同一波不会连续补走。
        return (t <= 35 and s.player is not None and player[1] >= 400 and s.upper_bubbles_x is None
                and at == plan.last_bubble_dodge == plan.last_move and at > plan.last_escape
                and t-at > 1 and -300 < gap < 0 and gap-previous >= 6)
    plan.lower_wave = t, gap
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
            at, gap = plan.lower_wave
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
    # 天道开场奥义结束时，水牢首领常在右侧落地后立刻往下走。
    # 只在这一排看清双方且下排没有气泡时斜走，避免横走后再追一段。
    if (s.pain_tendo and 11 <= t <= 13.5
            and 390 <= s.player[1] <= 425 and 185 <= dx <= 260 and abs(dy) <= 15
            and s.bubbles_x is None):
        return walk('天道奥义结束，斜走追水牢首领', 1, 1, 650)


def search(plan, s, t):
    # 天道开场奥义的黑幕会同时盖住两边脚环，首领刚在画面右侧落地时不要盲目向左走。
    if (s.pain_tendo and 11 <= t <= 13.5
            and not (s.player or s.enemy or s.arrow) and t-plan.progress_at < 4
            and plan.last_position and plan.last_position[0] < 480):
        return Command('天道奥义收尾，等脚环露出再追')
