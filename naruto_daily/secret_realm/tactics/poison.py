"""毒风秘境。进封印，打墙外施术者，再回场攻击首领。"""
from .actions import Command, _direction, strike, walk


def below_lane(plan, s, t):
    # 上一帧还在上排时，下排的蓝瓶也会被认成脚环。只用刚看清且没走动的两个落点。
    if (not plan.dueling_boss or s.danger is None or not 345 <= s.danger <= 390
            or not s.player or not plan.last_position or t-plan.position_at > .65
            or plan.position_at <= max(plan.last_move, plan.last_escape)):
        return False
    x, y = s.player
    px, py = plan.last_position
    return (y >= 408 and min(y, py)-s.danger >= 30
            and abs(px-x) <= 48 and abs(py-y) <= 20)


def react(plan, s, t):
    if s.drop:
        plan.defeated.add(s.drop)
    # 固定施术者所在侧。奥义会暂时改变墙内外颜色，不用后续闪光翻转方向。
    if plan.wall_side is None and s.wall is not None:
        plan.wall_side = s.outside
    side = plan.wall_side or -1
    if s.cue == 'venom' or len(plan.defeated) == 2:
        # 剧毒结界与第一阶段的施术结界都有紫墙，但此时目标已经变为读条首领。
        plan.dueling_boss = True
    if plan.dueling_boss:
        if plan.wall_since is not None:
            plan.wall_since = None
            return walk('已清施术者，回到首领身边', -side, 0, 1240)
        # 结界持续扣血时，按键之间的脚环只能确认在右下角。两次认到同排远处的真身才短走。
        previous = plan.poison_edge
        plan.poison_edge = None
        if (s.cue == 'poison_edge' and s.enemy and not (s.danger or s.scroll or s.arrow)
                and t-max(plan.last_move, plan.last_escape, plan.progress_at) > 5
                and t-plan.pending_hit_at > .45 and t >= plan.under_attack_until):
            plan.poison_edge = (t, s.enemy)
            if (previous and t-previous[0] <= .35 and abs(previous[1][0]-s.enemy[0]) <= 55
                    and abs(previous[1][1]-s.enemy[1]) <= 45):
                return walk('剧毒结界下沿同排接近首领', -1, 0, 520)
        # 分身也有场外箭头。首领在右边举手放毒时，跟着左右闪烁的箭头会离真身越来越远。
        if (s.cue == 'poison_cast' and s.player and s.enemy and not (s.danger or s.scroll)
                and t-plan.last_move > 1.5 and t-plan.progress_at > 1.55 and t >= plan.under_attack_until):
            dx = s.enemy[0]-s.player[0]
            if dx > 305 and abs(s.enemy[1]-s.player[1]) <= 65:
                return walk('分身出现后贴近右侧施术首领', 1, 0, min(1460, (dx-70)*3))
        return None
    if s.wall is not None or s.boss_bar or s.cue == 'wall':
        plan.unsealed = True
    if not plan.unsealed:
        if plan.seal_step == 0:
            plan.seal_step = 1
            return walk('向上对准封印', 0, -1, 730)
        if plan.seal_step == 1:
            plan.seal_step = 2
            return walk('向右进入封印', 1, 0, 1565)
        # 出生点的蓝色脚环也像封印。向右走过后才等触发白光，避免提前停在原地。
        if s.pool and 260 < s.pool[0] < 500 and not s.player and t-plan.last_move < 2:
            return Command('等待封印生效')
        if s.pool and s.player:
            dx, dy = s.pool[0] - s.player[0], s.pool[1] - s.player[1]
            if abs(dy) > 40:
                return walk('修正封印高度', 0, _direction(dy), min(660, abs(dy)*5))
            if abs(dx) > 48:
                return walk('走到封印中心', _direction(dx), 0, min(920, abs(dx)*3))
        if t-plan.last_move < 3.3:
            return Command('等待解封或首领出现')
        plan.seal_step += 1
        return walk('沿封印路线重新寻找蓝圈', 1, (0, 1, 0, -1)[plan.seal_step % 4], 610)
    if plan.wall_side and t >= plan.pursue_until:
        action = _charge_at_wall(plan, s, t, side)
        if action is not None:
            return action
    if t < plan.pursue_until:
        return None
    if plan.pursue_until:
        plan.pursue_until = 0.
        if s.wall is None and plan.healing_at > plan.progress_at:
            return walk('首领仍在回血，回到施术结界', side, 0, 1550)
        if s.wall_top and plan.wall_side is not None:
            return walk('结界顶边仍在，回到施术者一侧', side, 0, 1540)
    if s.cue == 'wall' and s.wall is None and plan.wall_since is None:
        return walk('解封后向左找结界边缘', -1, 0, 1050)
    if s.wall is not None:
        plan.wall_misses = 0
        plan.wall_seen = t
        if plan.wall_since is None:
            plan.wall_since = plan.lane_at = t
            plan.lane_step, plan.lane = 0, -1
        # 被风吹回场内时，结界会从原来的一侧滑出画面。只在内外方向也吻合时追墙。
        plan.wall_at_edge = s.outside == side and (s.wall-480)*side >= 275
        # 第一轮技能打残施术者后，留出第二轮冷却时间。换排后也要给剩下的目标完整的窗口。
        if t - plan.wall_since >= 46 and (not plan.defeated or t - plan.lane_at >= 24):
            # 近战忍者够不到外侧时给首领留出完整的输出窗口，再复核结界。
            plan.pursue_until = t + 24
            plan.wall_since = None
            return walk('两排均已尝试，靠近首领打断回血', -side, 0, 1410)
        if plan.lane in plan.defeated or (not plan.defeated and t - plan.lane_at > 23):
            plan.lane, plan.lane_at, plan.lane_step = -plan.lane, t, 0
        outside = side
        target = 292 if plan.lane == -1 else 393
        # 旋风和位移技能都可能把角色带回场内。只看朝向会隔着半个场地空打。
        if s.player and s.outside == outside and t-plan.last_move > 2:
            gap = (s.wall-s.player[0])*outside
            if gap > 200:
                return walk('被吹离结界，沿当前排靠回墙边', outside, 0, min(1430, (gap-80)*3))
        if plan.lane_step < 3:
            plan.lane_step += 1
            if s.player and abs(s.player[1]-target) > 14:
                dy = target-s.player[1]
                return walk('对准墙外施术者', 0, _direction(dy), min(760, max(145, abs(dy)*6+75)))
            if not s.player and plan.lane_step == 1:
                # 同一排刚看见脚环越过目标，别再盲推。蓝光也会像脚环，等看清了再修正方向。
                if (plan.last_position and plan.position_at > max(plan.lane_at, plan.last_move, plan.last_escape)
                        and t-plan.position_at < .4 and (plan.last_position[1]-target)*plan.lane > 24):
                    plan.lane_step = 4
                else:
                    return walk('换到另一排施术者', 0, plan.lane, 470)
        if s.player and (s.player[0] - s.wall)*outside > 35:
            dx = s.wall + outside*320 - s.player[0]
            if abs(dx) > 55:
                outside = _direction(dx)
        if plan.lane_step < 4 or plan.facing != outside:
            plan.lane_step = 4
            return walk('贴近结界并朝墙外转身', outside, 0, 420)
        if s.player and abs(s.player[1]-target) > 24 and t-plan.last_move > 2:
            plan.lane_step = 0
        # 被旋风击飞时可用替身脱离，站稳瞄准时不消耗替身。
        if s.substitute and t < plan.under_attack_until and t - plan.last_escape > 3:
            plan.last_escape = t
            return strike('在结界边受击，替身后重新对准', '替身')
        if (not plan.wall_trial and not plan.charge_rounds and s.outside == side
                and s.ultimate_points is not None and not s.ultimate_ready):
            plan.wall_trial = (t, s.ultimate_points)
        if s.player and abs(s.player[1]-target) <= 24 and t-plan.lane_at > 5:
            return strike('站稳后用范围技能追击墙外施术者', '大招', '二技能', '一技能', '普攻')
        return strike('隔墙打上排施术者' if plan.lane == -1 else '隔墙打下排施术者',
                      '二技能', '一技能', '普攻')
    if plan.wall_since is not None:
        plan.wall_misses += 1
        if plan.wall_misses < 3 or t - plan.wall_seen < 2.4:
            return Command('复查结界是否解除')
        plan.wall_since = None
        plan.opening = 3
        if s.wall_top and plan.wall_side is not None:
            return walk('结界顶边仍在，回到施术者一侧', side, 0, 1540)
        if plan.wall_at_edge and not plan.defeated:
            return walk('结界从画面边缘消失，沿原侧找回施术者', side, 0, 1540)
        return walk('未再见结界，回场找首领', -side, 0, 950)
    return None


def _need_charge(plan, s, t):
    """先隔墙试打。能攒点就原地输出，够不到再回场内蓄力。"""
    if not plan.wall_trial or plan.defeated or t >= 80:
        return False
    started, base = plan.wall_trial
    if s.ultimate_ready or s.ultimate_casting:
        plan.wall_gains = 2
        return False
    points = s.ultimate_points
    if points is not None:
        if points > base:
            plan.wall_gains = min(2, plan.wall_gains+1)
        elif plan.wall_gains == 1:
            plan.wall_gains = 0
    # 加点只说明曾打中。整轮技能过后墙还在、两排都没掉落，就换个角度。
    if t-started >= 24:
        return True
    return t-started >= 5.5 and not plan.wall_gains and points is not None


def _charge_at_wall(plan, s, t, side):
    """打首领攒点，贴回结界再放奥义。"""
    # 奥义和旋风会把结界挤出画面。过了动画仍确认首领回到高血量，说明还有施术者。
    # 已在首领身边，直接留点，不必等墙重新入镜，也不再向场内走一遍。
    can_retry = 0 < plan.charge_rounds < 3 and t < 111
    if (can_retry and plan.charge_at is None and plan.aim_at is None
            and 0 < plan.cast_at <= t-8 and s.wall is None
            and plan.healing_at == t and plan.bars >= 11):
        plan.charge_rounds += 1
        plan.charge_at = t
    if plan.charge_at is not None:
        # 高战力能压过回血。血条可能从九管直接跳到八管，不要求两帧完全相同。
        low_bars = sum(1 for n, _ in plan.recent_bars if n and n <= 9)
        if low_bars >= 2:
            plan.charge_at = plan.wall_since = None
            plan.pursue_until = t + 24
            return None
        timed_out = t-plan.charge_at >= 49
        if s.ultimate_ready and low_bars and (not s.bars or s.bars <= 9) and not timed_out:
            return Command('蓄满时首领已大幅掉血，再看一帧')
        # 旋风可能拖慢攒点。刚找回首领但还没蓄满时，直接在场内用下一次机会，
        # 避免空跑到墙边等待。沿用原有的次数和时间上限。
        if (timed_out and can_retry and not s.ultimate_ready
                and s.wall is None and s.boss_bar and t-plan.last_enemy < 5):
            plan.charge_rounds += 1
            plan.charge_at = t
        elif s.ultimate_ready or timed_out:
            plan.charge_at = None
            plan.aim_at = plan.wall_since = plan.lane_at = t
            plan.lane_step = 0
            plan.lane = 1 if -1 in plan.defeated else -1
            return walk('蓄力结束，返回墙边', side, 0, 1790)
        # 被旋风吹回墙边时，镜头的中心可能在墙外。失去首领后沿已确认的内侧重新靠近。
        if (s.wall is not None and s.outside == side and s.player and 0 < (s.wall-s.player[0])*side < 200
                and t-max(plan.charge_at, plan.last_move, plan.last_enemy, plan.progress_at) > 4.5):
            return walk('被吹回墙边，回场内继续攒奥义点', -side, 0, 1390)
        command = plan._duel(s, t)
        if '大招' in command.keys:
            # 首轮奥义后还在回血，普攻末段会穿过首领，让下一次小技能打空。
            # 刚接近时照常起手，久未攒满也恢复普攻。
            if (plan.charge_rounds >= 2 and 0 < plan.cast_at <= plan.healing_at
                    and plan.bars and plan.bars >= 11 and 3 < t-plan.charge_at < 28):
                return strike('首领在回血，蓄力时不用普攻穿身', '二技能', '一技能')
            return strike('先用小技能攒奥义点', '二技能', '一技能', '普攻')
        return command

    if plan.aim_at is not None:
        age = t-plan.aim_at
        fired = plan.cast_at >= plan.aim_at
        if fired and (not s.ultimate_ready or t-plan.cast_at < 1.1):
            if t-plan.cast_at < 4.5:
                return Command('奥义期间不追丢失的结界')
            plan.aim_at = None
        elif age >= 12:
            plan.aim_at = None
        elif s.wall is None or s.outside != side:
            if age < 7:
                return walk('重新找到结界正面', side, 0, 870)
        else:
            if s.player and (s.wall-s.player[0])*side > 180:
                return walk('向墙边补走到奥义范围', side, 0, 650)
            # 未知存活排时瞄两排中间。看见掉落后只打另一排。
            target = 390 if -1 in plan.defeated else 292 if 1 in plan.defeated else 343
            if s.player and abs(s.player[1]-target) > 14 and age < 6 and not fired:
                dy = target-s.player[1]
                return walk('对准剩余施术者', 0, _direction(dy), min(685, max(148, abs(dy)*8)))
            if s.ultimate_ready:
                if plan.facing != side or plan.last_move <= plan.aim_at:
                    return walk('朝施术者方向转身', side, 0, 385)
                # 已看见动画也从当前帧开始等待，避免上一回按键被击飞打断后提前换排。
                plan.cast_at = t
                if s.ultimate_casting:
                    return Command('奥义已经发动，等待结界变化')
                return strike('对准墙外施术者使用奥义', '大招')
            if age < 6:
                return Command('确认奥义点')

    first = not plan.charge_rounds and _need_charge(plan, s, t)
    retry = can_retry and plan.aim_at is None and not s.ultimate_ready and t-plan.cast_at >= 5.5
    if (first or retry) and s.wall is not None and s.outside == side and s.bars and s.bars >= 10:
        plan.charge_rounds += 1
        plan.charge_at = t
        plan.pursue_until = 0.
        plan.opening = 3
        return walk('施术者仍在，向首领蓄力', -side, 0, 1390)
    return None
