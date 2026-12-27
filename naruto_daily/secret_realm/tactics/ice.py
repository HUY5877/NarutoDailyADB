"""罡体秘境。捡取风杀阵，追击结界偶忍，脱离连续受击。"""
from ..vision import at_ice_spawn
from .actions import Command, _direction, strike, walk


def opening(plan, s, t):
    if s.arrow:
        plan.ice_arrow = (s.arrow, t)
    if s.player:
        plan.ice_at_feet = s.barrier
    if s.barrier or s.right_barrier:
        x = s.barrier[0] if s.barrier else 960
        anchor, _ = plan.ice_anchor
        if anchor is None or abs(x-anchor) > 4 or t-plan.last_ice_wall[1] > 1.5:
            plan.ice_anchor = (x, t)
        plan.last_ice_wall = (x, t)
    # 替身后要等木桩进入冷却再按新位置追人，否则会从旧位置向反方向长走。
    if s.substitute and t-plan.last_escape < .45:
        return Command('复查罡体替身落点')
    # 左下卷轴比首轮冰封早出现。只从出生点抢卷，拾取后先面向右侧冰墙。
    if not plan.opening and t < 1.5 and not s.scroll and at_ice_spawn(s.player):
        plan.opening = 1
        return walk('开场前往左下方的罡体秘卷', -1, 1, 1070)
    if plan.opening == 1 and t < 5 and plan.facing < 0 and plan.last_attack < 0:
        # 拿到风杀阵时图标会先闪蓝光。此时已看到右侧首领就先转身，等图标确认后再放卷。
        if s.scroll or (t >= 1.5 and s.enemy and s.enemy[0] > 480 and not at_ice_spawn(s.player)):
            plan.opening = 2
            return walk('转向结界再开秘卷', 1, 0, 145)


def escape(plan, s, t):
    # 抓取时冰柱常被挡住。近卫的多段攻击每次只掉一两点血，按最近三秒
    # 的平滑读数累计，当前一帧还在掉血才脱身，避免把单帧闪光算成连击。
    loss = max(hp for _, hp in plan.ice_health) - plan.last_hp
    combo = loss >= 4 and s.hp < plan.last_hp and t >= plan.under_attack_until
    threshold = 2 if s.barrier or s.hp <= 20 else 3
    # 血量见底又没打动首领时，近卫连击的下一段可能致命。只比较近期连续读到的血量。
    if (s.hp <= 5 and t-plan.progress_at > 2.2
            and len(plan.ice_health) >= 3 and t-plan.ice_health[-3][0] <= .6):
        threshold = 1
    # 连招中第一次可能按不出去。木桩仍亮且再次受伤时，尽早再试。
    if s.substitute and t-plan.last_escape > 1.25 and (combo or plan.last_hp-s.hp >= threshold):
        plan.last_escape = plan.last_dodge = t
        return strike('罡体连续受击，尝试替身脱身', '替身')
    if combo and not s.barrier and t-plan.progress_at > 2.2 and t-plan.last_dodge > 3.5:
        return plan._dodge(s, t, '罡体遭到连击，先纵向离开攻击线')


def _camera_side(plan, s, t):
    # 在场地两端，中央冰墙会停在两组固定位置。只修正盲走，不据此触发秘卷。
    if (not s.barrier or s.arrow or t < 10 or t-plan.ice_anchor[1] < 1.4
            or t-plan.position_at < 1.4 or abs(s.barrier[1]-400) > 5):
        return None
    x = s.barrier[0]
    if abs(x-461) <= 2 or 470 <= x <= 472:
        side = -1
    elif abs(x-488) <= 2 or 478 <= x <= 480:
        side = 1
    else:
        return None
    # 替身后先等落点。只有被击飞的偶忍和镜头同时指向同一侧，才提前朝冰墙走。
    since_escape = t - plan.last_escape
    if s.enemy:
        airborne = .5 <= since_escape < 2 and s.enemy[1] < 300 and (x-s.enemy[0])*side > 160
        return side if airborne else None
    # 冰墙在替身前后都停在同一侧，落点仍被挡住时，等一秒就能按镜头回走。
    wait = 1 if plan.ice_anchor[1] < plan.last_escape else 2
    return side if since_escape >= wait else None


def turn_to_wall(plan, s, t):
    # 捡风杀阵时常会背对结界。捡卷后只转一次，下一帧再核对秘卷。
    if (not s.player or plan.last_move != plan.last_pickup or t-plan.last_pickup > 2
            or max(plan.last_scroll, plan.last_escape) >= plan.last_pickup or t-plan.progress_at < 3):
        return None
    target = s.barrier or s.enemy
    if target:
        dx, dy = target[0]-s.player[0], target[1]-s.player[1]
        if abs(dx) < 100 or abs(dy) > 60:
            return None
        side = _direction(dx)
    else:
        # 场外箭头会闪烁，只沿用捡卷后刚看到的方向。
        side, at = plan.ice_arrow
        if at <= plan.last_pickup or t-at > .5:
            return None
    if side == -plan.facing:
        # 近卫把人往反方向推时，短转身可能没生效，风杀阵会放到身后。
        if (s.barrier and abs(s.barrier[0]-s.player[0]) > 185 and s.hp is not None
                and any(hp > s.hp for at, hp in plan.ice_health if at >= plan.last_pickup)):
            return walk('捡卷时受击，迎着结界多走一步', side, 0, 520)
        return walk('捡到风杀阵，转向结界或首领', side, 0, 145)
    return None


def break_barrier(plan, s, t):
    player = s.player or (plan.last_position if t-plan.position_at < 1.4 else None)
    if player and t-plan.last_move > 1.6:
        # 两座冰墙明暗交替时，最清楚的可能是远处那座。脚环刚消失、近墙仍在
        # 原处且仍然较近、没有替身时，沿用刚才的目标。镜头移动时距离可能超出攻击范围。
        target = s.barrier
        if (not s.player and s.other_barrier and plan.ice_at_feet and plan.position_at > plan.last_escape
                and abs(s.other_barrier[0]-plan.ice_at_feet[0]) < 100
                and abs(s.other_barrier[0]-player[0]) < abs(s.barrier[0]-player[0])):
            target = s.other_barrier
        dx, dy = target[0]-player[0], target[1]-player[1]
        # 右墙和脚环常被问号键和技能交替盖住。刚在这里出招时，任一帧看清近墙都先短打。
        near = s.other_barrier or plan.ice_at_feet
        if (not (s.player or s.enemy or s.arrow) and dx < -320 and abs(dy) <= 46
                and plan.last_attack >= plan.position_at > max(plan.last_move, plan.last_escape)
                and near and 760 <= near[0] <= 855 and abs(near[0]-player[0]) <= 160):
            return strike('近墙旁的脚环被遮住，短打复查', '大招', '二技能', '一技能', '普攻')
        # 替身后镜头也跟着移动。只有旧脚环时，先朝冰墙短走，复查落点再追。
        if (abs(dx) > 160 and plan.position_at <= plan.last_escape and plan.ice_at_feet
                and abs(plan.ice_at_feet[0]-s.barrier[0]) > 160):
            return walk('替身后冰墙位置变化，先短走复查', _direction(dx), 0, 150)
        if abs(dx) > 160 or abs(dy) > 46:
            return walk('优先接近结界偶忍', _direction(dx) if abs(dx) > 90 else 0,
                        _direction(dy) if abs(dy) > 46 else 0,
                        min(880, max(abs(dx)*2, abs(dy)*6)))
        if abs(dx) > 45 and _direction(dx) != plan.facing:
            return walk('转向结界偶忍', _direction(dx), 0, 150)
    if not player and t-plan.last_move > 4:
        side = _camera_side(plan, s, t)
        if side:
            return walk('冰墙停在画面中央，按镜头偏移回去', side, 0, 540)
        return walk('特效挡住脚底，重新找结界偶忍', plan._inward(plan.last_position), 0, 540)
    return strike('先压制结界偶忍', '大招', '二技能', '一技能', '普攻')


def stay_near_wall(plan, s, t, chase):
    # 墙不完整，只拦住背离近墙的追击。原地出招、对行和仍能打到的敌人都不干预。
    if chase.move and chase.move[0] < 0 and (not s.enemy or t-plan.progress_at > 4):
        return walk('向右贴近冰墙', 1, 0, 150)
    return chase


def search(plan, s, t, side):
    # 还在攻击距离内时，最多向近墙挪一步，别按丢失目标的方向长走。
    if s.player and s.barrier and not (s.enemy or s.arrow):
        dx, dy = s.barrier[0]-s.player[0], s.barrier[1]-s.player[1]
        if abs(dx) <= 160 and abs(dy) <= 46:
            if abs(dx) > 45:
                return walk('靠近身边的结界偶忍', _direction(dx), 0, 150)
            return break_barrier(plan, s, t)
    if s.barrier and not (s.player or s.arrow):
        # 脚环刚被挡住，结界仍在原处时，别按默认方向走远。
        if (plan.ice_at_feet and abs(plan.ice_at_feet[0]-s.barrier[0]) < 100
                and t-plan.position_at < 1.25 and plan.position_at > plan.last_escape):
            dx = s.barrier[0]-plan.last_position[0]
            if dx*side < -160:
                return walk('脚环被挡住，朝刚看到的结界走', -side, 0, 760)
        if _camera_side(plan, s, t) == -side:
            return walk('按冰墙位置修正寻找方向', -side, 0, 760)
    # 伤害数字会同时挡住结界和脚环。两者都刚看见过，才沿用遮挡前的方向。
    if not (s.player or s.arrow or s.barrier or s.right_barrier):
        wall_x, at = plan.last_ice_wall
        seen = min(at, plan.position_at)
        if t-seen < 1.25 and seen > plan.last_escape:
            dx = wall_x - plan.last_position[0]
            if dx*side < -45:
                return walk('特效挡住冰墙，朝刚看到的结界走', -side, 0, 760 if abs(dx) > 160 else 150)
    # 左墙仅露窄边时，中间可能还有第二座。只在脚环和完整冰墙都消失一段时间后改盲走方向。
    if (s.left_barrier and side > 0
            and t - max(plan.last_ice_wall[1], plan.position_at) > 2):
        return walk('失去目标，沿左侧冰墙寻找结界偶忍', -1, 0, 760)
    if s.right_barrier and side < 0:
        return walk('失去目标，沿右侧冰墙寻找结界偶忍', 1, 0, 760)
