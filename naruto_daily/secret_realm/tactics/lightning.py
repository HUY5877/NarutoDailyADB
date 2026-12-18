"""雷霆秘境。雷针、放电带、落雷和场边追击。"""
from dataclasses import replace

from .actions import _direction, strike, walk


def react(plan, s, t):
    if s.danger:
        plan.last_lightning_lane = t, s.danger
    if s.cue == 'lightning' and t - plan.last_dodge > 2.2:
        # 只在按键附近沿用刚才的下排位置。场内的斜雷线也能短暂形成假脚环。
        if (not s.player and s.bolt_y is None and plan.last_position
                and plan.last_position[0] >= 680 and plan.last_position[1] >= 420
                and plan.position_at > plan.last_escape and t-plan.position_at < 1.3
                and (plan.last_move < plan.position_at
                     or plan.last_move == plan.position_at and plan.last_move_horizontal)):
            s = replace(s, player=plan.last_position)
        return plan._dodge(s, t, '落雷只剩一两秒，避开原位置')
    if s.cue == 'needle' and t - plan.last_dodge > 10:
        # 第一轮雷针常遮住脚环。满血且刚才还在下排时向上躲，避免走到底边再反复换排。
        if (t < 6 and not s.player and s.hp == 100 and plan.last_position
                and plan.last_position[1] >= 420 and plan.last_move < plan.position_at
                and t-plan.position_at < 1.6):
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
    if (s.danger and s.cue != 'weak' and t-plan.last_dodge > 2.2
            and (t-plan.last_move > 1.4 or horizontal) and t >= plan.under_attack_until
            and (t-plan.progress_at > 2.2 or low_hp)):
        player = s.player
        if (not player and plan.position_at > plan.last_escape
                and (recent or horizontal and plan.position_at == plan.last_move)):
            player = plan.last_position
        if player and 270 <= player[1] <= 508 and abs(player[1]-s.danger) < 58:
            direction = -1 if s.danger >= 350 else 1
            if 300 < player[1] < 420 and abs(player[1]-s.danger) > 16:
                direction = _direction(player[1]-s.danger)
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
        return None
    if s.cue != 'weak':
        # 红带消失后才放电。双方还在不同排时，不要为追首领立即走回去。
        at, row = plan.last_lightning_lane
        gap = s.player[1]-row
        # 低血量时，在外侧短打，等同排雷针再次放电。
        low_hp = plan.last_hp is not None and plan.last_hp <= 50
        wait, margin = (4.5, 50) if low_hp else (2.2, 60)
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
            return walk('雷霆长时间没打中，离开场边向内找首领', plan._inward(player), 0, 1580)
