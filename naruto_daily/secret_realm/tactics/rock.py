"""落岩秘境。真身跟踪、石像换位、留招和躲陨石。"""
from dataclasses import replace

from .actions import Command, _approach, _direction, strike, walk


STONE_FLASH_SECONDS = 1.5


def _skill_glow_above(plan, s, t):
    # 召唤和攻击石像时，蓝色光效都可能被当成上一排的脚环。
    old = plan.last_position
    if (s.cue != 'statues' or not old or not s.player or t-plan.position_at >= .4
            or plan.position_at <= max(plan.last_move, plan.last_escape, plan.last_impact)):
        return False
    x, y = s.player
    if s.statues:
        # 刚在石像旁出招，脚环却突然升高。受击和预警时保留新位置。
        if (old[1]-y <= 95 or s.danger is not None or s.hit_from is not None
                or t < plan.under_attack_until):
            return False
        return any(abs(sx-old[0]) <= 180 and abs(sy-old[1]) <= 45 for sx, sy in s.statues)
    return (s.enemy is not None and abs(s.enemy[1]-old[1]) <= 45
            and s.enemy[1]-y > 95 and abs(x-s.enemy[0]) < 180)


def observe(plan, scene, now):
    if scene.arrow:
        # 陨石遮住箭头时会漏读一帧。记住同方向最近两次出现的时间，换向就重新计。
        side, last, _ = plan.stone_arrow
        plan.stone_arrow = scene.arrow, now, last if scene.arrow == side else -100.
    if scene.ultimate_points is not None:
        plan.three_points_at = now if scene.ultimate_points == 3 else -100.
    if scene.cue:
        if (scene.cue == 'statues' and not scene.statues and now-plan.stone_prompt_at > 8
                and (plan.last_cue != scene.cue or now-plan.cue_at > 4)):
            plan.stone_prompt_at = now
            # 出土前就打碎真身时可能看不见石像。按召唤提示计算下一次留招的时机。
            if now >= 14:
                plan.summons += 1
                plan.reserve_until = 0.
        plan.last_cue, plan.cue_at = scene.cue, now
    # 石像刚被打白时，头顶的火焰斩击偶尔先于右上血条出现。短暂保留原落点。
    if (scene.enemy and scene.enemy[1] < 390 and not scene.statues
            and now-plan.stone_seen < .65 and plan.last_attack >= plan.rock_at):
        scene = replace(scene, enemy=None)
    if _skill_glow_above(plan, scene, now):
        scene = replace(scene, player=None)
    if scene.enemy and not scene.statues:
        plan.summoner_still = (
            plan.rock_target is not None and plan.rock_at >= plan.stone_prompt_at
            and now-plan.rock_at < .45 and abs(scene.enemy[0]-plan.rock_target[0]) <= 20
            and abs(scene.enemy[1]-plan.rock_target[1]) <= 20
        )
        # 霸体瓶只露出蓝光时也像脚环。首领没动，刚看清的脚环突然跳到远端，先复查。
        if (plan.summoner_still and scene.player and plan.last_position and now-plan.position_at < .4
                and plan.position_at > max(plan.last_move, plan.last_escape, plan.last_impact)
                and (scene.player[0] <= 50 or scene.player[0] >= 910) and 365 <= scene.player[1] <= 475
                and abs(scene.player[0]-plan.last_position[0]) > 420):
            scene = replace(scene, player=None)
        plan.rock_target, plan.rock_at = scene.enemy, now
        plan.rock_velocity = (0., 0.)
    if scene.player:
        # 转向时石像常被烟尘遮住，脚环先于石像重现。只补偿转向那一帧锁定的旧目标。
        if ((scene.statues or _turned_to_stone(plan)) and plan.rock_target
                and plan.last_position and now-plan.position_at < 2.6):
            # 转身后镜头会把角色和三座石像一起推向转身的反方向。先平移旧目标，
            # 否则离旧坐标最近的通常是另一座。角色实际向前走时不作补偿。
            dx = scene.player[0] - plan.last_position[0]
            # 脚环仍被遮挡时已重新看见变身前的首领，落点就在新画面里，不用再平移。
            reacquired = plan.stone_seen < plan.rock_at and plan.position_at <= plan.last_move < plan.rock_at
            if (not reacquired and now-plan.last_move < 1.8 and dx*plan.facing < -95
                    and abs(scene.player[1]-plan.last_position[1]) < 50):
                plan.rock_target = plan.rock_target[0]+dx, plan.rock_target[1]
                plan.rock_velocity = (0., 0.)
    return scene


def opening(plan, s, t):
    plan.opening += 1
    if plan.opening == 1:
        return walk('落岩开场对齐下排', 0, 1, 240)
    # 下移后复查双方间距，仍在出生点附近才合并两次横移。
    if at_spawn(plan, s, t):
        return walk('落岩开场同排，直接靠近首领', 1, 0, 1690)
    return walk('落岩开场靠近首领', 1, 0, 1370)


def after_action(plan, scene, now, cmd):
    if plan.stone_seen < 0 and now < 27:
        if not plan._rapid_damage(scene, now):
            return opening_combo(plan, scene, cmd, now)
    return cmd


def react(plan, s, t):
    if plan.summons == 1 and s.ultimate_ready and t-plan.stone_prompt_at > 7 and plan.charged_at < 0:
        plan.charged_at = t
    # 首次击飞时替身会花掉奥义点。只在血量充足时留点，场外追击和后续陨石照常替身。
    if (not plan.stone_waves and 17 <= t < 20.5
            and s.substitute and not s.arrow and s.ultimate_ready and plan.bars and plan.bars >= 9
            and s.hp is not None and s.hp >= 80):
        s = replace(s, substitute=False)
    # 石像出土后一直没打中首领，陨石连击可能让血条连续几帧不可读。
    # 只在白条末端与之前的血量吻合时抢按，不占用读到真实掉血后的替身机会。
    if s.hp is None:
        if (s.hit_from is not None and plan.last_hp is not None
                and _can_escape_meteors(plan, s, t) and t-plan.last_impact > .4):
            # 长走可能漏掉第一击。后续陨石连击时，允许白条末端比上次读数低一击，不能反过来。
            gap = plan.last_hp - s.hit_from
            missed_hit = (plan.stone_waves >= 2 and 16.5 <= t-plan.stone_started < 20.5
                          and t-plan.last_escape > 1.25 and 4 < gap <= 14)
            if abs(gap) <= 4 or missed_hit:
                plan.last_impact = plan.last_dodge = t
                return strike('陨石命中血条闪白，提前替身', '替身')
        if t-plan.last_impact < .4:
            return Command('复查受击后替身状态')
    # 陨石约每半秒命中一次。替身仍亮时等血条恢复可读，再掉血才补按。
    # 血条被下一击遮住时最多等一秒，避免一次长走漏掉两段伤害。
    # 石像换位后可能在镜头外停留十秒。确认这轮确实出过石像且首领
    # 一直没再掉血时，召唤后约 22 秒落下的陨石也要复查替身。
    meteor_window = (plan.stone_seen >= plan.stone_prompt_at and not s.enemy
                     and 20 <= t-plan.stone_prompt_at < 26 and t-plan.progress_at > 6)
    recent_stone = t-plan.stone_seen < 6 or meteor_window
    escape_interval = 1.25 if recent_stone else 3
    # 陨石已经命中时，横幅和最后一座分身还会多显示一两帧。
    falling = recent_stone and not s.enemy and s.substitute and (not s.statues or s.cue == 'statues')
    if not falling:
        plan.checking_rock_escape = False
    elif t-plan.last_escape < (1. if s.hp is None else .45):
        plan.checking_rock_escape = True
        return Command('复查陨石命中后的替身状态')
    elif plan.checking_rock_escape:
        escape_interval = .45
    # 首领在场外也能击飞角色。连续两帧箭头一致时，替身可以直接追到它身边。
    offscreen = not s.enemy and not s.statues and s.arrow and s.arrow == plan.arrow
    if (s.substitute and s.hp is not None and plan.last_hp is not None
            and plan.last_hp-s.hp >= (4 if offscreen else 7) and t-plan.last_escape > escape_interval):
        plan.checking_rock_escape = False
        # 第一波石像后被击飞，此时替身可能落到首领远处，还会花掉一格奥义。
        # 最近仍能打中首领、血量充足时才等一帧。连击、场外追击和陨石照常处理。
        if (plan.summons == 1 and 10 <= t-plan.stone_prompt_at <= 14 and not recent_stone
                and plan.bars in (9, 10) and t-plan.progress_at <= 2 and t >= plan.under_attack_until
                and s.ultimate_points == 2 and s.hp >= 80 and plan.last_hp-s.hp <= 8
                and not (s.arrow or s.statues or s.cue) and s.danger is None):
            return Command('首轮石像后轻伤，留两格奥义复查')
        plan.last_escape = plan.last_dodge = t
        return strike('受击后替身追场外首领' if offscreen else '陨石连续命中，尝试替身脱离', '替身')
    if s.cue == 'pillars' and t - plan.last_dodge > 3.5:
        return plan._dodge(s, t, '拉开落石与脚下石柱')
    # 先开霸体时，陨石仍会扣血，替身却可能连续按不出来。等替身用掉或陨石结束再开。
    # 已持有秘卷时也别折返去捡场上另一瓶。
    if s.scroll and _can_escape_meteors(plan, s, t):
        s = replace(s, scroll=False, pickup=None)
    stone = _statues(plan, s, t)
    if stone:
        if t < plan.first_skill_until and not s.ultimate_ready and '一技能' in stone.keys:
            return strike('一技能即将转好，石像换位前先出招', '一技能')
        return stone
    return plan._engage(s, t)


def at_spawn(plan, s, t):
    if not s.enemy or not plan.last_position or t-plan.position_at >= 1:
        return False
    x, y = plan.last_position
    return 650 <= s.enemy[0]-x <= 700 and abs(s.enemy[1]-y) <= 35


def _cast_at_statues(plan, s, t):
    # 只在奥义已亮、面向真身且脚环刚落地时提前出招，贴身时别再走过首领。
    first = plan.summons == 1
    # 击飞中发出的转向可能被打断。奥义起手前看落地后的镜头，仍然背对石像就补转一次。
    if (first and s.ultimate_ready and s.player and s.enemy
            and 20.8 <= t < 21.18 and t-plan.last_move > 1.2):
        x, y = s.player
        dx = s.enemy[0]-x
        if 72 < abs(dx) <= 235 and abs(s.enemy[1]-y) <= 55 and (x-480)*_direction(dx) > 140:
            return walk('落地后重新转向石像', _direction(dx), 0, 175)
    since = t-plan.stone_prompt_at
    if (not s.ultimate_ready or not s.enemy or not plan.bars or plan.summons not in (1, 2, 3)
            or plan.bars < (6 if first else 3) or not 1.45 < since < 3.6):
        return None
    player = s.player
    if not player:
        if (not first or s.arrow or not s.hp or not plan.last_position
                or plan.position_at <= plan.last_move or t-plan.position_at >= .7):
            return None
        player = plan.last_position
    x, y = player
    dx, dy = (s.enemy[0]-x)*plan.facing, abs(s.enemy[1]-y)
    if (not 358 < y < 510 or not -55 <= dx <= 235 or dy > 55
            or (not s.player and (dx > 88 or dy > 36))):
        return None
    if first and not 21.18 <= t < 22.31:
        if 20.1 <= t < 21.18 and s.player and dx <= 72 and dy <= 45:
            return Command('贴身等待石像，不再转身')
        return None
    if since <= 1.7 or (not first and since > 3.2) or t-plan.last_move < .65:
        return None
    return strike('对准召唤位置，提前用奥义打石像', '大招')


def _reserve_ultimate(plan, t):
    # 第四点往往在九管见底时亮起，首领血条还要几帧才更新。
    # 按这次充满的时刻补留六秒。停伤时只等血条刷新，不能反复续期。
    charged = t-plan.charged_at
    end_of_nine = plan.bars == 9 and plan.bar_percent is not None and plan.bar_percent <= 25
    if (plan.summons == 1 and plan.reserve_until and charged < 6
            and (plan.bars in (7, 8) or end_of_nine)
            and (t-plan.progress_at < 5 or charged < .75)):
        return True
    # 升到四点的同一帧可能已经按下奥义，提前一管开始留。超时、停伤或快收尾时放开。
    if (plan.summons not in (1, 2) or not plan.bars or t-plan.stone_prompt_at < 7
            or t-plan.stone_seen <= 2.5 or plan.progress_at <= max(plan.stone_seen, plan.stone_prompt_at)
            or t-plan.progress_at >= 5):
        return False
    # 首轮石像耗时较长时，首领重新掉到十管就可能有奥义。
    # 先留给第二轮，九管再开始计时。
    slow_first = plan.summons == 1 and plan.stone_seen-plan.stone_started >= 9
    if slow_first and plan.bars == 10 and t-plan.stone_started < 33:
        return True
    goal = 8 if plan.summons == 1 else 4
    # 第二轮破招后可能一次打掉半管。第六管剩约一半就留点，避免下一帧抢放奥义。
    early = (plan.summons == 2 and plan.bars == 6
             and plan.bar_percent is not None and plan.bar_percent <= 55)
    if not plan.reserve_until and (early or goal <= plan.bars <= goal+1):
        plan.reserve_until = t + (14 if early else 11)
    # 第二次召唤多在第八管末段。首轮拖得久时，提前到还剩四分之三管就能续等。
    near_spawn = (plan.summons == 1 and plan.bars == 8
                  and plan.bar_percent is not None and plan.bar_percent <= (75 if slow_first else 50))
    # 第四点亮前游戏就可能接收奥义。换管时特效会遮住蓝点，沿用至多半秒。
    if plan.summons == 1 and plan.charged_at < 0 and t-plan.progress_at < 2:
        if plan.bars == 8 and t < plan.reserve_until+2:
            return True
        if (plan.bars == 8 or end_of_nine) and t-plan.three_points_at < .5 and t < plan.reserve_until+7:
            return True
    return plan.bars >= goal-1 and t < plan.reserve_until + (7 if near_spawn else 0)


def opening_combo(plan, s, cmd, t):
    # 开场从满血掉到十二管，可能夹着一帧闪白。等到两次读数一致再留招，
    # 第四点刚亮时游戏可能已经接收了前一串按键里的奥义。只暂缓这个键。
    if not plan.bars and 4 <= t < 10 and '大招' in cmd.keys:
        recent = [n for n, at in plan.recent_bars if n and t-at < .6]
        if 13 in recent and min(recent) >= 12:
            return replace(cmd, reason='首领刚开始掉血，先留奥义给石像',
                           keys=tuple(k for k in cmd.keys if k != '大招'))
    # 专门对准出土时机的单独奥义已经通过站位检查，不再按开局连招过滤。
    if not plan.bars or t < 5 or (plan.summons and cmd.keys == ('大招',)):
        return cmd
    if t >= 12.5 and plan.bars >= 9:
        plan.reserve_ultimate = True
    slow = plan.bars >= (6 if plan.reserve_ultimate else 9)
    # 奥义还没亮时，给马上出土的石像留一个小技能。已蓄满就继续用小技能压血。
    if not s.ultimate_ready and 16.55 <= t < 24.5 and plan.bars >= 6 and '一技能' in cmd.keys:
        return strike('保留一技能打首轮石像', '二技能', '普攻')
    # 首轮伤害不足时，降到八管仍留奥义。只剩五管或石像迟迟未出现就放开。
    if slow and '大招' in cmd.keys:
        return strike('落岩首轮先留奥义给石像', '二技能', '一技能', '普攻')
    return cmd


def _turned_to_stone(plan):
    return plan.stone_turn is not None and plan.stone_turn[0] == plan.last_move == plan.rock_at


def _follow_stone(plan, candidates, player, t):
    """短时间内按前两帧估计交叉方向。走位后镜头会移动，不能沿用旧速度。"""
    age = t - plan.rock_at
    anchor = plan.rock_target if age < 2.8 else None
    x, y = anchor or player or (480, 390)
    # 雷电相邻两帧常只差 0.16 秒。首个受击闪白也要保留目标，不能转追仍可见的分身。
    tracking = anchor is not None and 0 < age < STONE_FLASH_SECONDS and plan.last_move < plan.rock_at
    if tracking:
        vx, vy = plan.rock_velocity
        x += vx * min(age, .65)
        y += vy * min(age, .65)

    def distance(point):
        return abs(point[0]-x) + 2*abs(point[1]-y)

    target = min(candidates, key=distance)
    plan.rock_velocity = (0., 0.)
    announced = plan.stone_seen < plan.stone_prompt_at and t-plan.stone_prompt_at < 6
    # 后续波次可能没有横幅。仅在出土首帧且刚看见过变身前的首领时沿用它的位置。
    unannounced = plan.stone_waves >= 2 and plan.stone_seen < plan.stone_started and tracking
    if (anchor and (announced or unannounced)
            and plan.last_move < plan.rock_at and abs(target[1]-y) < 25):
        # 刚出土的三座石像相隔约 270 像素。中间一座被人物挡住时，
        # 从可见的分身倒推落点。只在第一帧用，之后石像会交叉移动。
        dx = target[0]-x
        if 170 < abs(dx) < 370:
            target = target[0]-270*_direction(dx), target[1]
            plan.estimated_stone_at = t
    # 真身被击中到破碎前，画面里可能只剩下同一排、相隔约 270 像素的分身。
    # 出土首帧之后又见过目标，且出招后没走动，才多等这一下。
    seen = plan.rock_at > plan.estimated_stone_at
    if (seen and plan.last_move < plan.rock_at <= plan.last_attack and plan.stone_started < plan.rock_at
            and t-plan.stone_started < 2.1 and abs(target[1]-y) < 25 and 220 < abs(target[0]-x) < 325):
        return None
    # 出土后转身补招，真身也会闪白。只短暂保留直接识别的石像，不锁定推算位置。
    just_hit = (seen and _turned_to_stone(plan) and plan.rock_at < plan.last_attack
                and t - plan.stone_started < STONE_FLASH_SECONDS)
    if ((just_hit or tracking and plan.last_attack >= plan.rock_at)
            and (distance(target) > 220 or (age < .45 and abs(target[0]-x) > 180))):
        # 石像受击时会闪白。先原地补一招，不立刻追两边的分身，也不刷新旧位置的时限。
        return None
    # 不能把推算点和实际位置的偏差当作速度。直接看见的两帧仍可用于跟踪交叉。
    if tracking and seen and distance(target) < 180:
        dx, dy = target[0]-anchor[0], target[1]-anchor[1]
        plan.rock_velocity = (dx / max(age, .5), dy / max(age, .5))
    plan.rock_target, plan.rock_at = target, t
    return target


def _chase_stone(plan, s, player, dx, dy, t):
    hidden = not s.statues
    vertical = abs(dy) > 55
    horizontal = hidden or abs(dx) > (195 if vertical else 230)
    if horizontal:
        # 换位后如果真身在画外，能看见的可能只剩分身。两帧箭头都指向反面时，先沿箭头找一次。
        age = t-plan.stone_started
        opposite = (s.arrow and plan.arrow == s.arrow and dx*s.arrow < 0 and not s.enemy
                    and t-plan.stone_arrow[2] <= .4 and t-plan.progress_at > 6)
        if (opposite and len(s.statues) < 3 and 3.5 <= age < 13
                and plan.last_detour < plan.stone_started and t >= plan.under_attack_until
                and s.hp is not None and s.hp >= max(plan.health)):
            plan.last_detour = t
            return plan._follow_arrow(s, t)
        # 镜头会跟人转，比较走位前后人和石像的相对距离。三像还在换位时先跟住真身。
        at, gap = plan.stone_chase
        stalled = at == plan.last_move and t-at < 2.6 and gap*dx > 0 and abs(dx) > abs(gap)-50
        # 石像被挡住时只有旧坐标。连续两次都看不到、估计仍在远处才改道。
        if hidden:
            stalled = stalled and plan.stone_seen < at and abs(dx) > 295
        if (stalled and s.player and t-plan.last_detour > 3
                and t-plan.stone_prompt_at > 8 and len(s.statues) < 3):
            if s.scroll and abs(dx) > 295 and t-plan.last_scroll > 3:
                return strike('追远处石像受阻，先开霸体再绕行', '特殊秘卷')
            plan.last_detour = t
            row = _direction(dy) if vertical else (1 if player[1] < 380 else -1)
            return walk('追石像未能靠近，斜走绕开石柱', _direction(dx), row, 960)
        # 陨石落下时石像可能已经碎了。原本就要短走，连续箭头比消失几秒的旧坐标更可靠。
        if (hidden and opposite and s.player and s.hp is not None and 15 <= age < 24
                and t-plan.stone_seen > STONE_FLASH_SECONDS
                and t-max(plan.last_move, plan.last_escape, plan.last_impact) > 1):
            return walk('石像已消失，顺场外箭头短走', s.arrow, 0, 650)
        plan.stone_chase = (t, dx)
    if hidden:
        return walk('石像被遮挡，沿最后位置靠近', _direction(dx), 0, 650)
    if vertical:
        # 石像在身后时，单纯换行会把它留在镜头外。脚环可见且石像没有迎面靠近才同时转身。
        turn = s.player and dx*plan.facing < -125 and dx*plan.rock_velocity[0] >= 0
        return walk('对准石像所在行', _direction(dx) if horizontal or turn else 0,
                    _direction(dy), min(700, 6*abs(dy)))
    if horizontal:
        return walk('缩短与石像的距离', _direction(dx), 0, min(1500, 3*(abs(dx)-100)))
    if abs(dx) > 45 and _direction(dx) != plan.facing:
        # 转身后镜头还会平移。脚环从出土前一秒就被遮住时，不凭旧坐标掉头，先朝原方向出招。
        if plan.stone_started-plan.position_at > 1 and t-plan.last_move < 2.6:
            return None
        # 出土后刚换过朝向，镜头平移会把石像带到旧脚环的另一侧。脚环重现前先补招。
        if (plan.position_at <= plan.last_move and plan.stone_started <= plan.last_move
                and t-plan.stone_started < 1.9):
            return None
        plan.stone_turn = (t, dx, plan.rock_target) if s.player else None
        return walk('转向石像', _direction(dx), 0, 175)
    # 转身可能被石柱击飞打断。石像未换位而脚环反向远离时，只补走一次。
    if plan.stone_turn and s.player:
        at, gap, target = plan.stone_turn
        if (t-at < 3.5 and t-plan.last_move > .75 and dx*gap > 0
                and abs(dx) >= max(95, abs(gap)+25)
                and abs(plan.rock_target[0]-target[0]) < 55 and abs(plan.rock_target[1]-target[1]) < 45):
            plan.stone_turn = None
            return walk('转身后反而远离石像，向石像补走一步', _direction(dx), 0, min(530, abs(dx)*3))
    return None


def _can_escape_meteors(plan, s, t, *, start=14):
    return s.substitute and not s.enemy and start <= t-plan.stone_started < 24 and t-plan.progress_at > 5


def _statues(plan, s, t):
    player = s.player or (plan.last_position if t-plan.position_at < 1.6 else None)
    can_move = t-plan.last_move > 1.8 or plan.last_attack > plan.last_move
    if not s.statues and plan.stone_seen < plan.stone_prompt_at and t-plan.stone_prompt_at < 6:
        if plan.summons:
            cast = _cast_at_statues(plan, s, t)
            if cast:
                return cast
        # 横幅或双手蓝光比石像早约四秒，蓝光消失到石像现身之间也要留招。
        # 召唤前的纵向躲避常被击飞打断。落地后同排的远端首领可能只露一帧，趁还能看清就追。
        if (not can_move and s.player and s.enemy and plan.last_move == plan.last_dodge < plan.stone_prompt_at
                and abs(s.enemy[0]-s.player[0]) > 325 and abs(s.enemy[1]-s.player[1]) <= 55):
            can_move = True
        if player and s.enemy and can_move:
            dx, dy = s.enemy[0]-player[0], s.enemy[1]-player[1]
            if abs(dy) > 55 and player[1] >= 300:
                return walk('提前对准石像所在行', _direction(dx) if abs(dx) > 195 else 0,
                            _direction(dy), min(700, 6*abs(dy)))
            if abs(dx) > 235:
                # 首轮落地后距真身常有三四百像素。留出约 80 像素出招，
                # 别在击飞中沿用旧坐标长走，也别走过石像换位的时机。
                if plan.stone_seen < 0 and s.player and 20.1 < t < 22.2:
                    duration = min(1120, round(3.5*(abs(dx)-80)))
                    return walk('按落地距离贴近首座石像', _direction(dx), 0, duration)
                # 替身键会短暂挡住脚环。只沿用击飞落地且走位之后的位置。
                recent = (t-plan.position_at < .4
                          and plan.position_at > max(plan.last_move, plan.stone_prompt_at+1))
                if plan.stone_waves and (s.player or recent) and abs(dx) > 325:
                    return _approach('贴近后续远端石像再出招', dx)
                return walk('预先靠近即将变身的石像', _direction(dx), 0, 500)
            if dx*plan.facing < -55:
                return walk('提前转向即将变身的石像', _direction(dx), 0, 175)
            # 击飞时发出的转向可能无效。落地后镜头会在面朝的一侧留出空地。
            # 面具可能在提示后约 1.7 秒消失。落地后趁还能看清方向补转，
            # 时间窗不超过两次移动的间隔，避免同一轮反复转身。
            if (s.player and 1.6 < t-plan.stone_prompt_at < 3.4 and t-plan.last_move > 1.8
                    and abs(dx) > 50 and (player[0]-480)*_direction(dx) > 140):
                return walk('落地后重新转向石像', _direction(dx), 0, 175)
        # 火焰会连续遮住脚环。等击飞落地，只向仍能看见的远端首领走一次。
        if (not player and s.enemy and 1.2 < t-plan.stone_prompt_at < 4
                and plan.last_move < plan.stone_prompt_at and 330 <= s.enemy[1] <= 510
                and abs(s.enemy[0]-480) > 310):
            # 击倒前已在奥义范围内，起身时脚环可能晚半秒出现。根据旧位置等待或短按转向，
            # 避免长走穿过真身。放奥义前仍须看清落点。
            if (plan.summons == 1 and s.ultimate_ready and not s.arrow and plan.last_position
                    and t < 22.31 and max(plan.last_move, plan.last_escape) < plan.position_at):
                x, y = plan.last_position
                dx, dy = s.enemy[0]-x, abs(s.enemy[1]-y)
                if (20.1 <= t < 21.18 and t-plan.position_at < 4.1 and -185 <= dx*plan.facing < -55
                        and dy <= 42 and (x-480)*_direction(dx) > 140):
                    return walk('击倒前已在近处，起身只转向石像', _direction(dx), 0, 175)
                if t-plan.position_at < 3.2 and 0 <= dx*plan.facing <= 235 and dy <= 55:
                    return Command('等待起身，再确认石像位置')
                # 连续看见首领在边上召唤，脚环却还没从倒地特效中露出。
                # 旧坐标只能用来少走一步，等起身后再决定转向，最迟等到第 21 秒。
                if (plan.summoner_still and 20 <= t < 21 and (x-480)*_direction(dx) > 140
                        and abs(dx) <= 235 and dy <= 55):
                    return Command('召唤位置未变，等起身再靠近')
            return walk('脚环被遮挡，在石像出现前靠近远端首领', _direction(s.enemy[0]-480), 0, 920)
        if (not s.enemy and s.player and s.arrow and plan.arrow == s.arrow
                and plan.last_move < plan.stone_prompt_at and 1 < t-plan.stone_prompt_at < 3.3
                and (s.player[0]-480)*s.arrow < -190):
            return walk('石像出土前沿连续箭头提前追近', s.arrow, 0, 1250)
        return Command('保留范围技能，等待石像现身')
    if not s.statues and s.cue != 'statues' and (s.enemy or t-plan.stone_seen >= 3.5):
        return None
    # 石像已经出画时，沿旧位置长走会漏掉头两次陨石。等短招后复查受击白条。
    if (not s.statues and _can_escape_meteors(plan, s, t) and t-plan.stone_seen > .5
            and 16.5 <= t-plan.stone_started < 20.5 and t-plan.last_escape > 1.25
            and (s.cue == 'statues' or 21 <= t-plan.stone_prompt_at < 24)):
        return strike('陨石将落，原地短打复查血条', '二技能', '一技能', '普攻')
    if s.statues:
        # 确认过召唤提示的石像会离开画面十多秒。若还没打回首领，别重置陨石计时。
        same_wave = (0 <= plan.stone_started-plan.stone_prompt_at < 6
                     and t-plan.stone_started < 24 and plan.progress_at <= plan.stone_seen)
        if t-plan.stone_seen > 9 and not same_wave:
            plan.stone_waves += 1
            # 上一轮出土前就破招时，只看见召唤提示。新石像如期出现，按已确认的轮次留招。
            if t-plan.stone_prompt_at < 6 and plan.stone_waves < plan.summons <= 3:
                plan.stone_waves = plan.summons
            plan.stone_started = t
            # 第二轮有时只差零点几秒转好。优先按一技能，别让普攻或二技能占住出招时间。
            if plan.stone_waves == 2 and not s.ultimate_ready and s.first_skill_soon:
                plan.first_skill_until = t + .75
        target = _follow_stone(plan, s.statues, player, t)
        plan.stone_seen = t
        if target is None:
            return strike('目标短暂消失，保持朝向补招', '二技能', '一技能', '普攻')
        if player and can_move:
            dx, dy = target[0]-player[0], target[1]-player[1]
            approach = _chase_stone(plan, s, player, dx, dy, t)
            if approach:
                # 陨石快落地时石像可能还在。长走期间无法按替身，只走一步就复查血条。
                if approach.move and approach.move[2] > 300 and t-plan.stone_started < 20.5:
                    start = 16.5
                    # 后续波次血量偏低时，走完才进入危险时段也要提前缩短这一步。
                    if plan.stone_waves >= 2 and plan.last_hp is not None and plan.last_hp <= 60:
                        start -= approach.move[2] / 1000
                    if _can_escape_meteors(plan, s, t, start=start):
                        return walk('陨石将落，短走一步复查血条', *approach.move[:2], 160)
                return approach
        if not player or (abs(target[0]-player[0]) <= 230 and abs(target[1]-player[1]) <= 55):
            if plan.stone_waves >= 2:
                # 出土后很快换位。没有奥义时先用小技能，避免攒满后在换位中放空。
                if not s.ultimate_ready and t-plan.stone_started < 1.9:
                    return strike('后续石像出土先用小技能', '二技能', '一技能', '普攻')
                # 血量不足或没看清时给替身留点。残血时提前两秒，免得被连击。
                if plan.last_hp is None or plan.last_hp <= 60:
                    start = 12 if plan.last_hp is not None and plan.last_hp <= 40 else 14
                    if _can_escape_meteors(plan, s, t, start=start):
                        return strike('陨石将落，给替身留奥义点', '二技能', '一技能', '普攻')
            return strike('石像现身，用奥义和范围技能破招', '大招', '二技能', '一技能', '普攻')
    elif (not player and plan.last_move < plan.rock_at <= plan.last_attack
          and plan.rock_at <= plan.stone_seen
          and (t-plan.rock_at < STONE_FLASH_SECONDS
               or (t-plan.stone_started < 2.5 and t-plan.stone_seen < 1.2))):
        # 真身闪白后有时只看得见分身。出土后短暂补招，别在技能特效中盲走。
        return strike('脚环和石像同时被挡住，保持朝向补招', '二技能', '一技能', '普攻')
    elif player and can_move and t-plan.stone_seen < 3.5 and plan.rock_target:
        dx = plan.rock_target[0] - player[0]
        if abs(dx) > 200:
            # 替身会换位。按键已暗，人物和石像却都只有替身前的坐标，先短打等新画面。
            if not s.substitute and max(plan.position_at, plan.rock_at) <= max(plan.last_escape, plan.last_impact):
                return strike('替身后复查落点和石像', '二技能', '一技能', '普攻')
            # 石像破碎后，首领可能在镜头的另一侧重现。两帧箭头都指向反面时，
            # 不再按石像的旧坐标绕路。刚闪白或正在挨陨石时仍保留原来的处理。
            if (s.player and not s.cue and s.arrow and plan.arrow == s.arrow and dx*s.arrow < 0
                    and t-plan.stone_seen >= 1.5 and t-plan.last_move > 1 and t-plan.progress_at > 6
                    and t >= plan.under_attack_until and s.hp is not None and s.hp >= max(plan.health)):
                return plan._follow_arrow(s, t)
            return _chase_stone(plan, s, player, dx, 0, t)
    elif t-plan.last_move > 3.5:
        # 石像碎掉后横幅可能还在。已经看见首领时，别按旧的搜索方向离开它。
        if s.enemy and not player and t-plan.stone_seen < 2:
            return strike('石像旁重新看见首领，短打复查位置', '二技能', '一技能', '普攻')
        direction = plan._inward(player)
        # 换位后石像已离开画面，搜索时不要背着连续两帧的场外箭头走。
        # 石像刚闪白、已经受击或快落陨石时沿用原来的处理。
        if (not s.enemy and s.cue == 'statues' and plan.arrow == s.arrow == -direction
                and plan.stone_seen >= plan.stone_prompt_at and t-plan.stone_seen > STONE_FLASH_SECONDS
                and 6 <= t-plan.stone_started < 15 and t >= plan.under_attack_until
                and s.hp is not None and s.hp >= max(plan.health)):
            return walk('沿场外箭头寻找剩余石像', s.arrow, 0, 650)
        # 替身后脚环还没露出时，左右轮流搜索可能继续顶墙。只信换位后两次新读数。
        side, _, first = plan.stone_arrow
        escape = max(plan.last_escape, plan.last_impact)
        if (not player and not s.enemy and s.cue == 'statues' and not s.substitute
                and plan.stone_seen >= plan.stone_prompt_at and t-plan.stone_seen > STONE_FLASH_SECONDS
                and t-plan.stone_started >= 15 and t-escape < 3
                and side == -direction and first > escape and t-first <= .4):
            return walk('替身后按场外箭头找回石像', side, 0, 650)
        return walk('石像暂时不可见，回到场内', direction, 0, 650)
    return strike('用范围技能覆盖相邻石像', '二技能', '一技能', '普攻')


def boss_strike(plan, reason, t):
    if plan.summons and _reserve_ultimate(plan, t):
        return strike('保留奥义等待后续石像', '一技能', '二技能', '普攻')
    # 第三次召唤已经开始，即使石像没露头就被打破，也不用再给下一轮留技能。
    if not plan.bars or plan.summons >= 3:
        return strike(reason)
    # 首轮拖到陨石后只剩半血时，首领重现到第二波出土常不足一次技能冷却。
    # 只在这段空隙留招，石像迟迟没来或首领快倒下就恢复输出。
    if (plan.stone_waves == 1 and plan.stone_seen-plan.stone_started >= 9
            and 20 <= t-plan.stone_started < 33 and plan.bars >= 4
            and plan.last_hp is not None and plan.last_hp <= 50):
        return strike('陨石后血量偏低，留一技能打第二轮', '二技能', '大招', '普攻')
    # 第二轮破招后一技能往往已恢复。留给下一轮，
    # 但打不动首领、快收尾或石像还没破时都正常出招。
    if plan.stone_waves == 2 and 3 <= plan.bars <= 6 and plan.progress_at > plan.stone_seen:
        # 刚追上被击飞的首领，换管前常有短暂空档。临近召唤时多留两秒，免得出土时还在冷却。
        near_wave = plan.bars in (4, 5) or (plan.bars == 6 and plan.bar_percent is not None
                                            and plan.bar_percent <= 50)
        window = 8
        if near_wave and t-plan.last_enemy < 1.5:
            # 残血时很难扛过下一轮陨石。刚追上首领再给普攻两秒，避免石像出现前交掉一技能。
            low = plan.last_hp is not None and plan.last_hp <= 40
            window = 12 if low and t-plan.last_move < 3 else 10
        if t-plan.progress_at < window:
            return strike('留一技能打后段石像', '二技能', '大招', '普攻')
    return strike(reason)


def pursue(plan, s, t):
    if (s.enemy and t - plan.progress_at > 6
            and t - plan.last_detour > 3 and t - plan.last_move > 1 and abs(s.enemy[0]-480) > 245):
        # 对准首领的短步也会卡在石柱上，不能用短步反复重置绕路的等待时间。
        player = s.player or (plan.last_position if t-plan.position_at < 2 else None)
        if not player or abs(s.enemy[0]-player[0]) > 380:
            plan.last_detour = t
            side = _direction(s.enemy[0]-480)
            # 首轮石像破得快，首领已经重新出现，奥义特效却还挡着脚环。
            # 刚才就在同一排、同一侧时先走半程复查，避免穿过首领再折返。
            if (not player and plan.last_position and plan.summons == 1 and not plan.stone_waves
                    and 6 <= t-plan.stone_prompt_at < 10 and plan.summoner_still and not s.arrow
                    and t-plan.position_at < 5 and plan.last_escape < plan.position_at):
                x, y = plan.last_position
                if 0 < (s.enemy[0]-x)*side <= 235 and abs(s.enemy[1]-y) <= 50:
                    return walk('首轮破招后首领仍在近处，短走复查', side, 0, 650)
            dy = -1 if player and player[1] >= 370 else 0
            return walk('落岩长时间没打中，绕过石柱追到远端', side, dy, 1520)
    # 捡霸体时首领可能在背后重现。等满一秒再转身，会先向错误方向放掉奥义。
    if (s.player and s.enemy and plan.last_pickup == plan.last_move
            and .5 < t-plan.last_move <= 1 and t-plan.progress_at > 4):
        dx = s.enemy[0] - s.player[0]
        if dx*plan.facing < -300 and abs(s.player[1]-s.enemy[1]) < 50:
            return _approach('捡霸体后首领在身后，先回头再出招', dx)


def align(plan, s, t, dx, dy):
    # 远端首领仍在下排时，斜走可能再次撞上同一根石柱。先离开上排再横向追。
    if (t-plan.progress_at > 8 and t-plan.last_detour < 3
            and plan.last_move == plan.last_detour and abs(dx) > 410 and dy > 70 and s.player[1] < 370):
        return walk('绕石柱后仍在上排，先下移到首领所在行', 0, 1, min(1080, dy*9))
    if (t-plan.progress_at > 6 and abs(dx) > 145 and 20 < abs(dy) < 50):
        return walk('绕开挡路石柱，斜向靠近首领', _direction(dx), _direction(dy), 630)
    if abs(dx) > 380 and dy > 60 and t-plan.progress_at < 5:
        # 斜走后还在原处，沿石柱边缘下移一次。没有新伤害就保留原来的长距离绕行。
        at, x, y = plan.rock_alignment
        if (at == plan.last_move > max(plan.last_escape, plan.progress_at) and t-at < 2
                and abs(s.player[0]-x) < 55 and abs(s.player[1]-y) < 16):
            return walk('斜走撞上石柱，先下移到首领所在行', 0, 1, min(1080, dy*9))
        plan.rock_alignment = (t, *s.player)


def watch_meteors(plan, s, t):
    # 石像离屏几秒后已恢复普通连招。陨石仍可能落下，没看见目标时别空放奥义耗尽替身点数。
    if (not s.statues and s.cue != 'weak'
            and plan.progress_at <= plan.stone_seen and t-plan.stone_seen < 10
            and t-plan.stone_started < 20.5 and _can_escape_meteors(plan, s, t)):
        return strike('首领和石像都不在画面内，给替身留点', '一技能', '二技能', '普攻')
