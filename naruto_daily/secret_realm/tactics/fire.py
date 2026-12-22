"""烈炎秘境。离开地火、拾取赤炎散、判断黑祸和躲避后的回身时机。"""
from dataclasses import replace

from .actions import Command, _direction, strike, walk


def observe(plan, s, t):
    check = plan.fire_candidate
    plan.fire_candidate = None
    # 蓝光和细线偶尔在脚环斜上方拼出假弧。刚走位、替身或受击时可能真换了排。
    if (s.player and s.player[1] < 300 and not s.danger and plan.last_position
            and t >= max(9, plan.under_attack_until) and t-max(plan.last_move, plan.last_escape) > .4
            and 0 < t-plan.position_at <= .32
            and plan.last_position[1]-s.player[1] >= 76 and abs(s.player[0]-plan.last_position[0]) >= 60):
        # 也可能是上一帧看错。连续两帧都在新位置附近就接受，不必等计时结束。
        if check and abs(check[0]-s.player[0]) < 45 and abs(check[1]-s.player[1]) < 25:
            return s
        plan.fire_candidate = s.player
        # 最近一卷也按脚环选取。两处一起等下一帧复查，不能用旧坐标冒充当前位置。
        return replace(s, player=None, pickup=None)
    return s


def opening(plan, s, t):
    # 烈炎出生点已经在掉血。左侧两卷离出生点更近，沿左上撤出火圈再按落点校正。
    if not plan.opening and not s.scroll and t < 3:
        # 入场火光可能一直盖住脚环。此时用地火和已经受伤的血条同时确认。
        if s.player or (s.danger is not None and s.hp is not None and s.hp < 100):
            plan.opening = 1
            return walk('烈炎开场先离开火圈', -1, -1, 1020)


def react(plan, s, t):
    # 开场约第 5 到 8 秒会介绍黑祸。只看到教程不耗赤炎散，紫条和实际掉血仍处理。
    cursed = s.cursed or (t >= 9 and s.cue == 'fire')
    if cursed:
        plan.cursed_at = t
    damage = plan.last_hp - s.hp if s.hp is not None and plan.last_hp is not None else 0
    if plan.opening and t < 4 and s.hp is not None and s.hp >= 90:
        # 出生点持续扣血。刚拿到赤炎散时，不能把入场时的掉血当作黑祸。
        damage = 0
    if not s.scroll:
        plan.cleanse_until = -100.
        # 驱散后紫条还会短暂残留。刚用过一份，图标和紫条都消失才清掉旧提示。
        if t-plan.last_scroll < 2 and not cursed:
            plan.cursed_at = -100.
    # 击飞时替身可能按不出去。木桩连续亮着且再次掉血才补一次，黑祸仍在时优先驱散。
    low_hp = s.hp is not None and s.hp <= 25
    since_escape = t-plan.last_escape
    if not s.substitute or since_escape >= 1.5:
        plan.checking_fire_escape = False
    elif since_escape < .4:
        plan.checking_fire_escape = True
    elif (plan.checking_fire_escape and damage >= (3 if low_hp else 4)
            and (not s.scroll or (t-plan.last_scroll < 1.8 and not cursed))):
        plan.checking_fire_escape = False
        if s.scroll:
            plan.cleanse_until = t + 4
        return strike('烈炎替身仍亮且再次受击，补试一次', '替身')
    # 灼烧可能每次只掉两三点。残血时提早驱散，仍只对重击使用首次替身。
    cleanse = damage >= (2 if low_hp else 4)
    if s.scroll and t-plan.last_scroll > 1.2 and (t-plan.cursed_at < 2 or cleanse):
        if cleanse:
            plan.cleanse_until = t + 4
        return strike('烈炎出现黑祸或正在受伤，使用赤炎散', '特殊秘卷')
    if s.substitute and since_escape > 3:
        if damage >= 4:
            plan.last_escape = plan.last_dodge = t
            return strike('烈炎受击，尝试替身离开火圈', '替身')
        # 赤炎散被连击打断。只用替身解围，下一帧仍能躲地火或补用秘卷。
        if (low_hp and damage >= 3 and s.scroll and not cursed and not s.danger
                and t < plan.cleanse_until and .4 <= t-plan.last_scroll <= 1.2):
            plan.last_escape = t
            return strike('烈炎残血时赤炎散未生效，再次受击尝试替身', '替身')
    # 倒地时秘卷按不出去。起身后仍明确持有才补按一次，消失后新捡的卷不能沿用旧指令。
    if s.scroll and t < plan.cleanse_until and t-plan.last_scroll > 1.8 and not s.danger:
        plan.cleanse_until = -100.
        return strike('受击后赤炎散仍在，补用一次', '特殊秘卷')
    # 火光挡住脚环时，紫条只能判断方向。只向明显错排的卷轴走一段，再重新看图。
    if (not s.player and s.curse_estimate and s.pickup and not s.scroll and not s.danger
            and plan.last_hp is not None and plan.last_hp <= 65 and t-plan.last_pickup > 6
            and t-plan.progress_at > 2.2 and t-plan.last_move > 1):
        dx, dy = s.pickup[0]-s.curse_estimate[0], s.pickup[1]-s.curse_estimate[1]
        if abs(dx) < 340 and abs(dy) > 110:
            plan.last_pickup = t
            return walk('黑祸遮住脚环，先向赤炎散所在排移动', _direction(dx) if abs(dx) > 100 else 0,
                        _direction(dy), 1100)
    # 开场火焰偶尔盖住出生点。已看到左上卷轴和红区左缘时，不等下一帧再撤。
    if (plan.opening < 2 and t < 4.5 and plan.last_attack < 0
            and s.scroll and not s.enemy and s.fire_exit_left):
        plan.opening = 2
        if s.danger:
            plan.last_dodge = t
            plan.last_fire = t, s.danger
            return walk('拿到赤炎散，斜走避开地火和红区', -1, 1, 560)
        return walk('拿到赤炎散，斜走离开红区', -1, 1, 560)
    if (plan.opening == 1 and t < 4.5 and plan.last_attack < 0
            and s.player and s.player[1] < 303 and not s.danger):
        # 快速截图可能比卷轴刷新早一帧。此时空放技能会把角色锁在落点上方。
        if (t < 2.6 and not s.enemy and not s.scroll and not s.pickup
                and s.hp is not None and s.hp >= 90):
            return Command('等待赤炎散出现')
        if (t < 3.1 and s.pickup and not s.scroll and abs(s.player[0]-s.pickup[0]) < 35
                and 0 <= s.pickup[1]-s.player[1] < 35 and (not s.enemy or abs(s.player[0]-s.enemy[0]) > 330)):
            plan.opening = 2
            return walk('向下走过赤炎散落点再出招', 0, 1, 300)
        if s.scroll and not s.enemy:
            plan.opening = 2
            return walk('拿到赤炎散，先下移再出招', 0, 1, 560)


def leave_circle(plan, s, player, t):
    # 上下沿不好纵移。横躲需要确定圆心，还得保证向外走有空间。
    x, y = player
    if s.fire_center_x is None or 320 <= y <= 400 or not 140 < x < 820:
        return None
    dx = x-s.fire_center_x
    if not s.player:
        # 技能遮住脚环时，只认刚才还在圈沿的站位。替身或开场期间不猜落点。
        if (t < 9 or t-plan.position_at > .4 or t-plan.last_escape <= .4
                or not 165 <= abs(dx) <= 235):
            return None
    if abs(dx) > 105:
        return walk('从侧面离开地火圈', _direction(dx), 0, max(310, 4*(218-abs(dx))))


def align(plan, s, t, dx, dy):
    if abs(dy) > 49:
        if (plan.last_hp is not None and plan.last_hp <= 35
                and (not s.danger or abs(s.player[1]-s.danger) >= 75)):
            # 红圈消失后才喷火。先避免从火带一侧穿到另一侧，再短暂避开原来的落点。
            at, row = plan.last_fire
            start, end = s.player[1]-row, s.enemy[1]-row
            if ((t-at < 1.6 and abs(start) > 20 and start*end < 0)
                    or (t-at < 3.3 and abs(start) > 49 and abs(end) < 48)):
                return strike('暂留在刚躲开的地火外侧')
    elif 184 < abs(dx) <= 350 and t-plan.progress_at < 6:
        if _direction(dx) != plan.facing:
            return walk('转向烈炎首领，先在火圈外攻击', _direction(dx), 0, 138)
        return strike('烈炎先在火圈外攻击')
