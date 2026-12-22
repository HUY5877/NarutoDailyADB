"""雷霆秘境。雷针、放电带、落雷和场边追击。"""
from dataclasses import replace

from .actions import _direction, strike, walk


# 预警消失后的短时间内，只认放电中心附近的站位。
_DISCHARGE_WINDOW = .65
_DISCHARGE_MARGIN = 40


def _discharge(plan, s, t):
    seen, feet = plan.lightning_feet
    if s.bolt_y is not None:
        plan.last_bolt = t, s.bolt_y
    nearby = (s.player and feet and t-seen <= .32
              and abs(s.player[0]-feet[0]) < 105 and abs(s.player[1]-feet[1]) < 20)
    if s.player:
        plan.lightning_feet = t, s.player
        # 地走的余光和放电时的电弧都可能像场边脚环。只限制失去目标时的长走。
        at, row = plan.last_bolt
        on_bolt = t-at <= 1.2 and abs(s.player[1]-row) <= 24
        plan.edge_flash = bool((s.danger or on_bolt) and not nearby)
    if s.danger:
        plan.last_lightning_lane = t, s.danger
        return s.danger
    # 预警消失时，放电线也可能被当成脚环。只在短时间内两次看到相邻的脚环，
    # 位置仍在红带内且没有走动或替身时补躲。
    at, row = plan.last_lightning_lane
    if (nearby and s.cue in (None, 'countdown') and t-at < _DISCHARGE_WINDOW
            and at > max(plan.last_move, plan.last_escape) and abs(s.player[1]-row) < _DISCHARGE_MARGIN):
        return row


def _recent_lower_lane(plan, s, t, window):
    # 横向追击不换排，可以沿用起步时的站位。换排、替身或看见新位置后就作废。
    return (not s.player and s.bolt_y is None and plan.last_position
            and plan.last_position[1] >= 420 and t-plan.position_at < window
            and plan.position_at > plan.last_escape
            and (plan.last_move < plan.position_at
                 or plan.last_move == plan.position_at and plan.last_move_horizontal))


def react(plan, s, t):
    lane = _discharge(plan, s, t)
    if s.cue == 'lightning' and t - plan.last_dodge > 2.2:
        # 只在按键附近沿用刚才的下排位置。场内的斜雷线也能短暂形成假脚环。
        if _recent_lower_lane(plan, s, t, 1.3) and plan.last_position[0] >= 680:
            s = replace(s, player=plan.last_position)
        return plan._dodge(s, t, '落雷只剩一两秒，避开原位置')
    if s.cue == 'needle' and t - plan.last_dodge > 10:
        # 第一轮雷针常遮住脚环。满血且刚才还在下排时向上躲，避免走到底边再反复换排。
        if t < 6 and s.hp == 100 and _recent_lower_lane(plan, s, t, 1.6):
            s = replace(s, player=plan.last_position)
        return plan._dodge(s, t, '纵向避雷针')
    # 电球把人击退时，等血量中位数下降再按替身，可能先走完一段追击才出招。
    # 已经打不中首领时，用本帧血量和前几帧的中位数比较。
    if s.substitute and s.hp and plan.last_hp and t-plan.last_escape > 3:
        damage = plan.last_hp - s.hp
        if damage >= 5 and plan.progress_at > 0 and t-plan.progress_at > 4:
            plan.last_escape = plan.last_dodge = t
            return strike('被电球击退且打不中，先用替身', '替身')
        # 放电每次只扣三四点，可能一直达不到连续受伤的阈值。残血时也别等首领停止掉血。
        if (s.hp <= 20 and damage >= 3 and t-plan.last_lightning_lane[0] < 1.6
                and s.cue in (None, 'countdown')):
            plan.last_escape = t
            return strike('残血遭放电，替身离开放电带', '替身')
    # 横向放电前会短暂出现红带。优先保住低血量，血量充足且连招命中时继续输出。
    low_hp = plan.last_hp is not None and plan.last_hp <= 50
    # 横向追击后重新看清脚环就能避雷。半血以下还可沿用刚出发时的排位。
    recent = plan.position_at > plan.last_move and t-plan.position_at < .65
    horizontal = plan.last_move_horizontal and (low_hp or recent) and t-plan.last_move <= 1.4
    # 纵向追击后可能正好落入新出现的红带。只按这一帧同时看清的红带和脚环补躲。
    inside = (s.player and 300 < s.player[1] < 420 and s.danger and s.cue in (None, 'countdown')
              and not plan.last_move_horizontal and t-plan.last_lane_correction > 1.4
              and .65 <= t-plan.last_move <= 1.4 and t-plan.last_escape > 1.4
              and abs(s.player[1]-s.danger) < _DISCHARGE_MARGIN)
    if (lane and s.cue != 'weak' and t-plan.last_dodge > 2.2
            and (t-plan.last_move > 1.4 or horizontal or inside) and t >= plan.under_attack_until
            and (t-plan.progress_at > 2.2 or low_hp)):
        player = s.player
        if (not player and plan.position_at > plan.last_escape
                and (recent or horizontal and plan.position_at == plan.last_move)):
            player = plan.last_position
        if player and 270 <= player[1] <= 530 and abs(player[1]-lane) < 58:
            direction = -1 if lane >= 350 else 1
            if 300 < player[1] < 420 and abs(player[1]-lane) > 16:
                direction = _direction(player[1]-lane)
            if inside:
                plan.last_lane_correction = t
            return walk('离开雷霆放电红带', 0, direction, 565)
    # 雷针和技能键会挡住脚环。停伤后连续两次看见首领靠边，才沿确定的方向追。
    if s.enemy and abs(s.enemy[0]-480) >= 280:
        x, y = s.enemy
        at, previous, _ = plan.edge_boss
        plan.edge_boss = t, x, y
        if (not s.player and not s.cue and not s.arrow and t-plan.last_lightning_lane[0] > 2.2
                and t-at < .55 and abs(x-previous) < 60 and t-plan.position_at > .5
                and 0 < plan.progress_at < t-6 and t >= plan.under_attack_until
                and t-max(plan.last_move, plan.last_escape) > 4):
            if y >= 510:
                return walk('脚环被挡，向下排靠近雷霆首领', _direction(x-480), 1, 1050)
            # 同侧遮挡也很常见。脚环刚消失时先等它露出来，避免贴墙还在横走。
            if abs(x-480) >= 390 and 320 <= y <= 470 and t-plan.position_at > 3:
                return walk('脚环被挡，横向追到雷霆首领一侧', _direction(x-480), 0, 1280)


def pursue(plan, s, t):
    # 首领被击出画面后，等打出的伤害结算完，再沿刚才看清的同排红圈追一步。
    if s.player and not (s.enemy or s.cue or s.danger):
        at, x, y = plan.edge_boss
        if (x in (0, 959) and at == plan.last_enemy and t-at < 1 and t-plan.last_move > 1
                and (not s.arrow or s.arrow == _direction(x-480))
                and at > max(plan.progress_at, plan.last_move, plan.last_escape)
                and t >= plan.under_attack_until and t-plan.last_lightning_lane[0] > 2.2
                and abs(s.player[1]-y) <= 49 and abs(x-s.player[0]) > 205):
            return walk('沿刚离屏的同排红圈追雷霆首领', _direction(x-480), 0, 760)


def align(plan, s, t, dx, dy):
    if abs(dy) <= 49:
        # 画面边缘只露半个红圈，追上去要长走。刚躲过一次但仍在放电带内时先不追。
        at, row = plan.last_lightning_lane
        live = t-at < _DISCHARGE_WINDOW and abs(s.player[1]-row) < _DISCHARGE_MARGIN
        if (s.enemy[0] in (0, 959) and abs(dx) > 205 and s.cue != 'weak'
                and (live or s.cue in ('lightning', 'needle'))):
            return strike('等身边的雷电消退再追场边首领')
        return None
    if s.cue != 'weak':
        # 红带消失后才放电。双方还在不同排时，不要为追首领立即走回去。
        at, row = plan.last_lightning_lane
        gap = s.player[1]-row
        # 低血量时，在外侧短打，等同排雷针再次放电。
        low_hp = plan.last_hp is not None and plan.last_hp <= 50
        wait, margin = (4.5, 50) if low_hp else (2.2, 60)
        # 红带刚消失时，超过补躲范围也不能立刻追回放电中心。
        if t-at < _DISCHARGE_WINDOW:
            margin = _DISCHARGE_MARGIN
        if t-at < wait and abs(gap) >= margin and gap*dy < 0 and abs(s.enemy[1]-row) < 48:
            return strike('暂留在放电红带外侧', '一技能', '二技能', '普攻')
    # 被雷球推到场边后，两人可能只差一排却隔着半个场地。短滑常被技能后摇吃掉。
    # 确认已停伤且没有落雷提示时才延长斜走，同时限制纵向距离，避免冲过头。
    if (not s.cue and abs(dx) > 360
            and plan.progress_at > 0 and t-plan.progress_at > 6):
        duration = min(1200, (abs(dx)-90)*3, abs(dy)*14)
        return walk('雷霆停伤，斜走靠近远端首领', _direction(dx), _direction(dy), duration)


def search(plan, s, t):
    if (t - max(plan.last_enemy, plan.progress_at) > 7
            and t - plan.last_move > 3):
        # 只露出半个脚环时沿用刚看到的位置。短滑常被技能后摇吃掉，反向试走会退回墙角。
        player = s.player or (plan.last_position if t - plan.position_at < 2 else None)
        if player and abs(player[0] - 480) > 210:
            if plan.edge_flash:
                # 横走没找到首领还挨了电击，先往回短走，别沿着电光继续顶墙。
                if (s.player and not s.danger and t < plan.under_attack_until
                        and plan.last_move_horizontal and t-plan.last_move < 5
                        and plan._inward(player) == plan.facing):
                    return walk('横走后仍受电击，回头短走', -plan.facing, 0, 760)
                return strike('电光遮住场边脚环，等站位确认')
            return walk('雷霆长时间没打中，离开场边向内找首领', plan._inward(player), 0, 1580)
