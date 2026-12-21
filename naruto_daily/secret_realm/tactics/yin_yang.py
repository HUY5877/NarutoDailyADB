"""阴阳秘境。判断圈色、跨排、避开回血区域。"""
from .actions import Command, _direction, strike, walk


def opening(plan, s, t):
    # 阴阳的首轮冲刺很早。看见出生点就先到下沿，仍等属性提示决定横向走哪边。
    if (not plan.opening and t < 1.5
            and s.player and s.player[1] < 395):
        plan.opening = 1
        return walk('阴阳开场先避开中间的冲刺', 0, 1, 1400)


def search(plan, s, t, side):
    # 黑圈左边丢失目标，长走容易越过圈心，紧接着又要折返。只缩短向右的盲走。
    if (side == 1 and s.cue == plan.color == 'black' and plan.color_step == 6 and not s.arrow
            and s.bars and s.bar_percent is not None and t-plan.healing_at < 4 and t-plan.progress_at > 4
            and t-plan.position_at < .75 and plan.position_at > max(plan.last_move, plan.last_escape)):
        x, y = plan.last_position
        if x < 90 and abs(y-390) <= 45:
            return walk('黑圈左侧丢失目标，短走到圈心复查', 1, 0, min(370, (133-x)*3+90))


def react(plan, s, t):
    if s.cue in ('white', 'black') and plan.color != s.cue:
        prepared = plan.color_gap is not None or (not plan.color and plan.opening == 1)
        at_bottom = prepared and s.player and s.player[1] >= 435
        plan.alignments = plan.crossings = 0
        plan.color, plan.color_step, plan.color_at = s.cue, 1 if at_bottom else 0, t
    if s.cue or t-plan.cue_at >= 5:
        plan.color_gap = None
    if not plan.color:
        if t < 7:
            return Command('等待阴阳属性提示')
        return None
    side = 1 if plan.color == 'white' else -1
    # 白圈中心约在 x=827，黑圈约在 x=133。替身会移到攻击者背后，可能横跨整个场地。
    offset = (s.player[0]-480)*side-347 if s.player else None
    near_circle = s.cue == plan.color and offset is not None and offset >= -90
    # 横穿途中尽早解控。已经到圈边或圈下方时，只有残血或重击才值得冒折返风险。
    crossing = plan.color_step < 6 or plan.color_gap is not None
    threshold = 3 if crossing else 5
    # 开场从场边短走进圈后，第一轮技能会遮住脚环。此时替身可能把人送回反色圈。
    # 只沿用这一步的受击阈值。看到新位置、换色或再次移动后立即失效。
    returned = (not s.player and s.cue == plan.color and plan.color_step == 6
                and t-plan.yin_return_at < 2.5
                and plan.position_at == plan.last_move == plan.yin_return_at)
    if (near_circle or returned) and s.hp is not None and s.hp > 35:
        threshold = 10
    if (s.substitute and s.hp is not None and plan.last_hp is not None
            and plan.last_hp - s.hp >= threshold and t - plan.last_escape > 3):
        plan.last_escape = plan.last_dodge = t
        return strike('阴阳受击，先替身脱身再找圈', '替身')
    # 进圈后首领还在回血。连续看见两次白炎才补走，避免把一次受击闪光当成没换色。
    previous_white = plan.yin_white_at
    plan.yin_white_at = -100.
    if (s.yin_white_feet and s.cue == plan.color == 'black' and plan.color_step == 6
            and offset is not None and offset >= 41 and s.hp is not None and s.hp >= 15
            and s.bars and s.bar_percent is not None and t >= plan.under_attack_until
            and s.bars == plan.bars and plan.bar_percent is not None and s.bar_percent > plan.bar_percent-5
            and t-plan.progress_at >= 8 and t-plan.healing_at < 4
            and t-max(plan.last_move, plan.last_escape) > 1.5 and plan.yin_return_at < plan.color_at):
        plan.yin_white_at = t
        if t-previous_white <= .5:
            plan.yin_return_at = t
            if s.player[1] > 425:
                return walk('黑圈下方仍有白炎，先向上回圈', 0, -1, (s.player[1]-390)*9)
            return walk('脚下仍有白炎，向右补走到黑圈中心', 1, 0, min(360, offset*3+60))
    # 首轮换色前横幅会消失约四秒，此时追怪容易被困在中路。先下移避开冲刺，
    # 新颜色仍须实际看见，单帧漏读不走位，长时间没有提示也不无限等待。
    if not s.cue and plan.cue_at >= 55 and t-plan.cue_at < 5:
        if plan.color_gap is None:
            plan.color_gap = t
            return Command('复查阴阳换色提示')
        if plan.last_move < plan.color_gap and (not s.player or s.player[1] < 435):
            return walk('换色前先到下沿，保留技能', 0, 1, 980)
        return Command('等待新属性，确认后再横穿')

    # 刚替身时落点还会变。只改变原定的横移方向，沿用回圈次数和落地复查。
    def cross(reason, duration):
        if (s.yin_guard and s.cue == plan.color == 'black' and offset is not None
                and offset < -190 and t-plan.last_escape > .45 and t-plan.progress_at > 4):
            return walk('看见回血忍偶挡路，向左下绕行', -1, 1, min(1550, -offset*3+590))
        return walk(reason, side, 0, duration)

    if plan.color_step == 0:
        # 久攻无效后重新找同色圈。已经在圈的正下方就直接上移，避免先向下走再横穿。
        if (s.cue == plan.color and plan.last_escape < plan.color_at < t
                and offset is not None and offset >= -49 and s.player[1] >= 450):
            plan.color_step = 4
        else:
            plan.color_step = 1
            return walk('绕开中间陷阱，先到下沿', 0, 1, 720)
    # 击飞能把上移完全打断。圈外侧的下角没有敌人、血条也没动时，
    # 给一次起身后的校正机会，之后重新看脚环再往圈心走。
    pinned = (near_circle and plan.alignments == 4 and offset > 50 and not s.enemy
              and t-plan.last_move > 2.5 and s.bar_percent is not None and plan.bar_percent is not None)
    retry_up = (near_circle and s.player[1] >= 480 and s.bars and t-plan.last_move > 2
                and (plan.alignments < 4 or pinned))
    # 连招会把人一路带到反色圈。确认血条停住且附近没有目标时，早于场外箭头回圈。
    # 替身落地后，若首领已经回血，看到自己在错误半场就按远离属性圈处理。
    displaced = .45 < t-plan.last_escape <= 2 and plan.healing_at > plan.last_escape
    opposite = (offset is not None and offset < (-347 if displaced else -600) and not s.enemy
                and s.bars and s.bar_percent is not None and plan.bar_percent is not None)
    if (plan.color_step == 6 and s.cue == plan.color and offset is not None and (offset < -110 or retry_up)
            and t - max(plan.color_at, plan.progress_at) > (3 if opposite else 6)):
        # 首领血条刚发生大幅变化时多看一帧，避免平滑读数尚未更新就打断连招。
        if plan.bars and s.bars and (s.bars < plan.bars or (
                s.bars == plan.bars and s.bar_percent is not None and plan.bar_percent is not None
                and s.bar_percent < plan.bar_percent-10)):
            return strike('刚打中首领，复查掉血再决定是否回圈')
        # 被击到下沿时脚环可能在试探阶段才重新露出。
        if retry_up:
            duration = min(1260, (s.player[1]-390)*9)
            if pinned:
                plan.alignments = 5
                plan.color_step = 5
                return walk('仍困在场角，起身后重新对准属性圈', 0, -1, duration)
            plan.alignments = 4
            return walk('被击退到属性圈下方，补走回圈', 0, -1, duration)
        plan.color_at, plan.color_step = t, 4
        plan.alignments = plan.crossings = 0
        return cross('被打离属性圈且伤害停滞，沿原侧回圈', min(1450, -offset*3+90))
    if plan.color_step < 4 and offset is not None and offset >= -49:
        plan.color_step = 4
    if plan.color_step in (1, 2):
        plan.color_step += 1
        # 换到黑圈时，替身或前一段横移可能已落在圈旁。贴着下沿按剩余距离走，避免撞到左墙。
        if s.cue == 'black' and offset is not None and offset >= -230 and s.player[1] >= 435:
            return walk('沿下沿短走至黑圈下方', side, 0, -offset*3+90)
        return cross('右下找白圈' if side == 1 else '左下找黑圈', 1630)
    if plan.color_step == 3:
        plan.color_step = 4
        if offset is not None and offset < -49:
            return cross('途中被打断，继续贴近属性圈', min(1370, -offset*3+90))
        # 开局替身落回左下角时，第二段只走到右下按键后。此时还没有越过白圈。
        if (not s.player and s.cue == 'white' and t < 9 and t-plan.last_escape < 3.5
                and t-plan.position_at < 2.8 and plan.last_position[0] < 380 and plan.last_position[1] >= 435):
            return walk('替身后沿下方补走到白圈', 1, 0, 960)
    if plan.color_step == 4:
        # 替身落地时脚环可能还在圈的斜下方。先横走到圈下，再上移，避免被中路的回血忍偶挡住。
        escaped = .45 < t-plan.last_escape < 2.8 and s.cue == plan.color
        # 第二段绕到忍偶下方后可能只走完了纵向距离。此时沿下沿补走一次，避免上移撞回忍偶。
        crossed_at, _ = plan.last_crossing
        below = (s.cue == plan.color and s.player and s.player[1] >= 460
                 and plan.last_escape <= crossed_at == plan.last_move and t-crossed_at < 2.8)
        displaced = (plan.crossings == 2 and plan.color_at <= crossed_at and t-plan.progress_at > 6
                     and offset is not None and offset < -190
                     and (below or (crossed_at < plan.last_escape and escaped and not s.substitute)))
        if offset is not None and (plan.crossings < 2 or displaced):
            y = s.player[1]
            # 脚环被挡时前两段可能都没走到位。换色后长时间没有伤害，先横走一次再向上进圈。
            short = (s.cue == 'black' and y >= 460 and offset < -90 and plan.crossings == 0
                     and t-plan.progress_at > 6)
            if y >= 435 and (offset < -190 or short or (escaped and y >= 470 and offset < -110)):
                plan.crossings += 1
                plan.alignments = 0
                return walk('沿下沿继续穿过忍偶，再对准属性圈', side, 0, min(1500, -offset*3+90))
            if escaped and offset < -190 and 390 <= y < 435:
                plan.crossings += 1
                plan.alignments = 0
                return walk('替身后沿斜下方绕过忍偶', side, 1, min(1500, -offset*3+410))
        # 技能键遮挡时前两次可能只是在试走。确认已到目标侧、仍在圈下方，
        # 再给一次看得见脚环的校正机会，避免直接横移后在圈外空打。
        below_circle = offset is not None and offset >= -50 and s.player[1] >= 450
        if plan.alignments < (4 if below_circle else 3):
            plan.alignments += 1
            if s.player:
                dy = 390 - s.player[1]
                if below_circle:
                    return walk('从下沿对准属性圈高度', 0, -1, min(1260, abs(dy)*9))
                if abs(dy) > 24:
                    return walk('按脚底位置对准属性圈', 0, _direction(dy), min(915, abs(dy)*6+75))
            elif plan.alignments == 1:
                # 贴着下沿横穿后脚环可能被挡。被打出圈后刚沿原侧折返时，
                # 也已在下排，短按后复查，避免再走一秒撞到底边。
                if (s.cue == plan.color and plan.last_move_horizontal
                        and plan.last_escape < plan.position_at == plan.last_move
                        and t-plan.position_at < 2):
                    y = plan.last_position[1]
                    returning = plan.last_move == plan.color_at and y >= 460
                    if returning or (plan.color == 'black' and y >= 500):
                        return walk('刚在下沿横穿，短走后复查', 0, 1, 270)
                return walk('技能遮挡，先贴住下沿', 0, 1, 1080)
            elif plan.alignments == 2:
                return walk('从下沿回到属性圈', 0, -1, 495)
        plan.color_step = 5
    if plan.color_step == 5:
        if offset is not None and offset < -40 and plan.crossings < 2:
            plan.crossings += 1
            plan.color_step = 4
            at, gap = plan.last_crossing
            plan.last_crossing = (t, offset)
            # 横走后仍在反色圈一侧、前面又有同排忍偶时，第一次补走就绕开。
            # 刚替身时落点还会变，没看清时仍等横移确实受阻。
            blocked = (plan.crossings == 1 and plan.last_escape <= plan.color_at and 1 < t-plan.color_at < 3
                       and s.cue == plan.color and offset < -410 and t-plan.progress_at > 4 and s.enemy
                       and 35 < (s.enemy[0]-s.player[0])*side < 300 and abs(s.enemy[1]-s.player[1]) < 60)
            stuck = (plan.crossings == 2 and plan.color_at <= at and t-at < 3 and abs(gap-offset) < 45
                     and offset < -175 and t-plan.progress_at > 6)
            if 325 <= s.player[1] < 435 and (blocked or stuck):
                if stuck:
                    plan.alignments = 0
                return walk('回圈受阻，从下方绕过忍偶', side, 1, min(1550, -offset*3+590))
            return cross('按实际位置补足到属性圈的距离', min(1400, -offset*3+90))
        plan.color_step = 6
        plan.opening = 3
        if plan.alignments == 5 and offset is None:
            return strike('场角起身后脚环被挡，先原地攻击')
        # 刚从黑圈右下方直走上来，摇杆和忍偶可能把脚环挡住。还没有越过圈心，别再向右折返。
        if (offset is None and s.cue == plan.color == 'black' and plan.alignments == 3
                and plan.position_at == plan.last_move > plan.last_escape and not plan.last_move_horizontal
                and t-plan.position_at < 1.6 and t-plan.progress_at > 6
                and plan.last_position[1] >= 450 and 183 <= plan.last_position[0] <= 330):
            return walk('上移后脚环被挡，继续向左进黑圈', -1, 0, min(540, (plan.last_position[0]-133)*3+90))
        if (offset is None and t-plan.position_at < 2.4
                and (plan.last_position[0]-480)*side < 150):
            return strike('上次还没到属性圈，先清理围攻再确认位置')
        # 首次从场边回走时还没有受到围攻，按正常速度走。走满 370 毫秒会越过圈心。
        if t < 10 and s.cue == plan.color and offset is not None and offset >= 75:
            if abs(s.player[1]-390) < 50:
                plan.yin_return_at = t
            return walk('开场向内短走至属性圈中心', -side, 0, offset*2+22)
        if offset is None or offset > 35:
            return walk('向场内走到属性圈中心', -side, 0, 285 if offset is None else min(370, offset*3+90))
        return strike('尝试从围攻中脱身' if offset < -40 else '已站到属性圈内，试探伤害',
                      '二技能', '一技能', '普攻')
    if t - plan.color_at < 11 and plan.progress_at <= plan.color_at:
        # 横穿时按键遮住脚环，恢复可见时已经越过圈心。还朝场外且一直没打中时，向内转一次。
        if (s.cue == plan.color and offset is not None and offset >= 85 and abs(s.player[1]-390) < 48
                and plan.facing == side and plan.color_at <= plan.last_move == plan.last_crossing[0]
                and 1 < t-plan.last_move < 5 and t-plan.progress_at > 6):
            return walk('横穿越过属性圈，回头朝场内打', -side, 0, offset*2+22)
        # 连续被击退会反复重置试探时间。已看到血条且落在目标圈旁时不再一直扣着奥义。
        if s.bars and offset is not None and abs(offset) < 100 and abs(s.player[1]-390) < 50:
            return strike('已贴近属性圈，用范围技能清理围攻的忍偶', '大招', '二技能', '一技能', '普攻')
        return strike('在属性圈边缘试探', '二技能', '一技能', '普攻')
    if s.cue == plan.color and t - max(plan.color_at, plan.progress_at) > 16:
        plan.color_at, plan.color_step = t, 0
        plan.alignments = plan.crossings = 0
        return Command('未见首领掉血，再次核对属性')
    if (s.cue == plan.color and offset is not None and -145 < offset < 105
            and abs(s.player[1]-390) <= 45 and plan.progress_at > plan.healing_at
            and t-plan.progress_at < 5):
        return strike('圈边仍能打中，先清理围攻的忍偶')
    return None
