"""十二人团本共用的战斗入口。选关、退队、复活均由外层处理。"""
from .combat import HealthWatch
from .member import LowDamageWatch, RaidMember
from .pain.battle import PainBattle, second_stage as pain_second_stage
from .pursuit import Pursuit, approach, small_player_feet, squad_feet, verified_squad_feet
from .shinobi_war.battle import (
    FugukiCharge, KinkakuBattle, ZetsuRecovery, asuma_portrait_step, asuma_recovery, asuma_short_return,
    asuma_wall_return, brothers, brothers_banner, brothers_recovery,
    fireball_dodge, gourd_dodge, gourd_obscured, gourd_retry, shadow_wall_ring, solo_damage,
    swords_corner_step, swords_entry, swords_lane_step, swords_side_step,
    swords_recovery, swords_score, swords_turnaround, swords_wall_ring, transformed, upper_wall_ring,
    war_feet, war_opening,
)
from .shinobi_war.puppets import PuppetGuard
from .tailed_beasts.battle import HostBattle, StatueBattle, TailBattle, final_stage, first_stage, second_stage


class SquadBattle:
    """每轮小战新建一份。使用本号当前的伤害行，返回摇杆参数、等待或原地出招。"""

    def __init__(self, level, *, phase=None):
        if level not in (110, 130, 140):
            raise ValueError('只支持十二人团本')
        self.level = level
        self.war_first = level == 130 and phase in (None, 1)
        self.war_swords = level == 130 and phase == 2
        self.war_third = level == 130 and phase == 3
        self.zetsu = None
        self.target = '小战'
        self.strategy = None
        self.charge = FugukiCharge() if level == 130 else None
        self.puppets = PuppetGuard() if level == 130 else None
        self.health = HealthWatch() if level == 130 else None
        self.chase = Pursuit()
        self.damage_watch = LowDamageWatch()
        self.mechanic_move = None
        self.opened = False
        self.hit = False
        self.zeroes = 0
        self.last_width = 0
        self.last_progress = 0
        self.last_move = None
        self.last_fireball = -10
        self.solo_fireball_at = None
        self.last_ground_fire = -10
        self.last_gourd = -10
        self.gourd_check = None
        self.side = 1
        self.retries = 0
        self.low_ring = None
        self.wall_ring = None
        self.support_pair = None
        self.sword_feet = None
        self.sword_lane = None
        self.support_return = False
        self.short_support = None

    def _identify(self, frame):
        # 有些开场帧被字效挡住，能看清后才切换。确认目标后不因后续遮挡重做开场动作。
        if self.level == 110:
            if pain_second_stage(frame):
                self.target, self.strategy = '佩恩第二阶段', PainBattle()
        elif self.level == 130:
            if transformed(frame):
                self.target, self.strategy = '尾兽化金角', KinkakuBattle()
            elif brothers(frame) is not None:
                self.target = '金银角'
            elif self.war_first and self.target == '小战' and frame.find('war_zetsu', (648, 0, 868, 40)):
                # 只匹配「团队共击杀白绝」，避开后面的动态击杀数。
                self.target, self.zetsu = '白绝', ZetsuRecovery()
                self.war_swords = False
            elif self.war_first and self.target == '小战' and not self.war_swords:
                self.war_swords = swords_score(frame) >= .80
        elif first_stage(frame):
            self.target, self.strategy = '人柱力', HostBattle()
        elif second_stage(frame):
            self.target, self.strategy = '尾兽', TailBattle()
        elif final_stage(frame):
            self.target, self.strategy = '魔像', StatueBattle()

    @property
    def _war_skirmish(self):
        return self.level == 130 and self.target in ('小战', '白绝')

    def _adjust(self, frame, *, edge_only=False, recent_arrow=None):
        feet = squad_feet(frame)
        if not feet and self._war_skirmish:
            # 西瓜山冲撞后镜头拉远。先找本号小圈，避免误以为没走到位而反向折返。
            feet = small_player_feet(frame, .45)
        if edge_only and (not feet or abs(feet[0] - 720) <= 570):
            return
        if feet and abs(feet[0] - 724) > 145:
            self.side = 1 if feet[0] < 724 else -1
        elif self.retries:
            # 即将靠轮换方向试探时，不在箭头刚消失的这一帧背向它长距离移动。
            if recent_arrow == ('right' if self.side > 0 else 'left'):
                return
            self.side = -self.side
        move = 328 + self.side * 276, 742 if feet and feet[1] > 608 else 834, 1370 if self.retries % 2 else 970
        self.retries += 1
        return move

    def _remember_low_ring(self, feet, elapsed):
        # 阿斯玛战会把角色打到场地下沿。技能白屏时仅沿用刚看到的脚圈，不反复横穿下沿。
        previous, self.low_ring = self.low_ring, None
        if feet and feet[1] >= 640:
            self.low_ring = elapsed, feet
        elif not feet and previous and elapsed - previous[0] < 1.8:
            self.low_ring = previous

    def _support_gap(self, frame, elapsed, damage):
        # 末名的橙条缩到一两列后可能无法读数。连续两次看清极短条才短暂保留复查机会。
        previous = self.short_support
        if damage is not None:
            self.short_support = None
            if (damage[0] == 480 and 0 < damage[1] <= 4 and self.damage_watch.share is not None
                    and self.damage_watch.share <= .02):
                start = previous[0] if previous and 0 < elapsed - previous[1] <= 2.5 else elapsed
                self.short_support = start, elapsed
            return False
        if not previous or not 0 < elapsed - previous[1] <= 4.5:
            self.short_support = None
            return False
        return (previous[1] - previous[0] >= .75 and elapsed - previous[0] >= 3
                and self.damage_watch.last_bar_faded(frame))

    def _swords_recheck(self, frame, elapsed, previous, *, zero):
        # 前一次走位、追击、冲撞或排行读数中断都会清掉上一帧。贴墙时不能凭一片蓝光回身。
        feet = verified_squad_feet(frame)
        if feet:
            if zero:
                self.sword_feet = elapsed, feet
            return
        recent = previous and 0 < elapsed - previous[0] <= 1.8
        if recent and zero and previous[1][0] < 1360:
            move = swords_lane_step(frame, previous[1])
            if move:
                self.sword_lane = elapsed, move[0]
                return move
        wall = swords_wall_ring(frame)
        if wall:
            if recent and previous[1][0] >= 1360 and abs(wall[1] - previous[1][1]) <= 12:
                return approach(wall, (720, 600))
            self.sword_feet = elapsed, wall

    def _return_from_wall(self, frame, elapsed, previous, damage):
        if damage is None:
            # 本号的短伤害条可能缩到不足一像素。其他读不出排行的情况不推断停滞。
            if not 0 < self.last_width <= 8 or elapsed - self.last_progress <= 7.5:
                return
        else:
            feet = war_feet(frame)
            if feet:
                if abs(feet[0] - 720) > 380:
                    return approach(feet, (724, 525))
                return
        # 葫芦吸到上沿、倒地时常看不见脚圈。等两帧青圈稳定后再往场内推。
        feet = upper_wall_ring(frame)
        if not feet and damage is not None:
            feet = shadow_wall_ring(frame)
        if not feet:
            return
        self.wall_ring = elapsed, feet
        if previous:
            seen, (x, y) = previous
            if (0 < elapsed - seen <= 3 and (feet[1] < 425) == (y < 425)
                    and abs(feet[0] - x) < 80 and abs(feet[1] - y) < 35):
                return approach(feet, (720, 525))

    def step(self, frame, elapsed, damage):
        """仅在本号存活且已确认战斗时调用。None 表示正常出招，'wait' 表示不按键。"""
        # 占比偏低时也可能触发机制。只记录本帧实际采用的走位，避免复盘时误判成追击。
        self.mechanic_move = None
        low = self.damage_watch.observe(frame, elapsed, damage)
        if self.strategy is None:
            self._identify(frame)
        if self.strategy is not None:
            action = self.strategy.step(frame, elapsed, damage, low_share=low)
            if action == 'wait' and self.damage_watch.share is not None:
                self.damage_watch = LowDamageWatch()
            return action
        previous_wall, self.wall_ring = self.wall_ring, None
        previous_pair, self.support_pair = self.support_pair, None
        sword_feet, self.sword_feet = self.sword_feet, None
        returned, self.support_return = self.support_return, False
        previous_solo, self.solo_fireball_at = self.solo_fireball_at, None
        if self.target == '金银角' and frame.has('war_gourd', .90):
            # 同一提示一般只躲一次。后续预警若碰上奥义，等画面恢复后复核一次实际位置。
            fresh = elapsed - self.last_gourd > 3
            dodge = None
            if fresh:
                dodge = gourd_dodge(frame)
                self.gourd_check = (elapsed if self.last_gourd >= 0 and dodge[1] == 555
                                    and gourd_obscured(frame) else None)
            elif self.gourd_check is not None and 3 <= elapsed - self.gourd_check <= 5.5:
                dodge = gourd_retry(frame)
                if dodge:
                    self.gourd_check = None
            self.last_gourd = elapsed
            if dodge:
                self.last_move = self.last_progress = elapsed
                self.zeroes = 0
                self.mechanic_move = '躲避红葫芦' if fresh else '红葫芦补避'
                return dodge
            return 'wait' if elapsed - self.last_move < 1.4 else None
        if self.target == '金银角' and elapsed - self.last_fireball >= 2:
            # 第一帧预警就可能需要离开火圈，可以用刚读到的上一帧单人排行交叉确认。
            recent_solo = previous_solo is not None and 0 < elapsed - previous_solo <= 4.5
            if solo_damage(frame, damage, confirming=recent_solo):
                self.solo_fireball_at = elapsed
            solo = self.solo_fireball_at is not None and recent_solo
            dodge = fireball_dodge(frame, solo=solo)
            if dodge:
                self.last_fireball = self.last_move = self.last_progress = elapsed
                self.zeroes = 0
                self.mechanic_move = '躲避追踪火球'
                return dodge
        if (self.target == '金银角' and elapsed - self.last_fireball >= 2
                and (self.last_move is None or elapsed - self.last_move > 1.3)):
            # 占比高也需要取盾。避让葫芦和追踪火球后才处理五行预警。
            action = self.puppets.step(frame, elapsed)
            if action:
                self.last_move = self.last_progress = elapsed
                self.zeroes = 0
                self.chase.side = self.wall_ring = None
                self.mechanic_move = '应对五行偶忍'
                return action
        stuck = False
        if self.target == '金银角':
            # 打偶忍时首领血条也会停。五行提示出现后重新计时，不能沿用之前的停滞。
            if not low or frame.has('war_puppet_hint', .83):
                self.health = HealthWatch()
            else:
                stuck = self.health.stalled(frame, elapsed)
        if self._war_skirmish:
            stuck = self.health.stalled(frame, elapsed)
            action = self.charge.step(frame, elapsed)
            if action and action != 'wait':
                self.mechanic_move = '躲避西瓜山冲撞'
            if (not action and self.war_swords and self.target == '小战' and not self.hit
                    and self.health.value is None and not frame.impact_flash and (damage is None or not damage[1])):
                action = swords_entry(frame, elapsed, self.last_move)
            if self.target == '白绝' and self.last_move is None and not self.hit:
                if action:
                    self.zetsu.wave = None
                else:
                    action = self.zetsu.wave_opening(frame, elapsed, damage)
            if (not action and elapsed < 1.8 and self.last_move is None and not self.hit and not frame.impact_flash
                    and (damage is None or damage[1] == 0)):
                action = war_opening(frame, elapsed, zetsu=self.target == '白绝', support=self.war_third)
            if action:
                self.chase.side = self.chase.blink = None
                if action != 'wait':
                    self.last_move = self.last_progress = elapsed
                    self.zeroes = 0
                return action
        feet = None
        previous_width = self.last_width
        if damage is None:
            self.zeroes = 0
            self.low_ring = None
        elif damage[1] > 0:
            if not self.hit or damage[1] >= self.last_width + 2:
                self.last_progress = elapsed
            self.hit = True
            self.last_width = damage[1]
            self.zeroes = 0
        elif not self.hit:
            self.zeroes += 1
            if self._war_skirmish and not self.war_swords and not self.war_third and self.zeroes >= 2:
                feet = verified_squad_feet(frame) if self.target == '白绝' else squad_feet(frame)
                self._remember_low_ring(feet, elapsed)

        if self.target == '白绝' and (self.zeroes <= 1 or frame.impact_flash):
            self.zetsu.arrows = ()
        if self._war_skirmish and frame.impact_flash:
            # 不跨过全屏特效拼接脚圈或箭头，也不走零伤、停滞时的试探步。保留伤害进展。
            self.low_ring = self.chase.side = self.chase.blink = self.short_support = None
            return
        recovery = None
        recent_fire = elapsed - self.last_ground_fire <= 4.5
        stalled = self.hit and (low and elapsed - self.last_progress >= 3
                                or self.last_width < 158 and elapsed - self.last_progress > 7.5)
        support = self.war_third and self.target == '小战'
        short_gap = support and self._support_gap(frame, elapsed, damage)
        correction = None
        if support and damage is not None and elapsed > 3.3 and (self.zeroes >= 2 or stalled):
            # 摇杆冷却时也观察脚圈，但仍由下面的冷却和箭头判断决定是否走位。
            recent = previous_pair and not self.chase.side and 0 < elapsed - previous_pair[0] <= 2.5
            # 第二名尚未触发低占比时，连续缩短的本号橙条也能提示贴墙空打。
            falling = stalled and damage[0] == 433 and 0 < damage[1] <= previous_width - 2
            pair, correction = asuma_recovery(frame, previous_pair[1] if recent else None,
                                              low=low, falling=falling)
            if pair:
                self.support_pair = elapsed, pair
        if (self.target == '金银角' and elapsed > 3.3 and damage is not None
                and (self.zeroes or stalled)):
            # 金角地火期间可能倒地，脚圈消失时短等一帧。起身后有明确目标才缩短追击间隔。
            if frame.has('war_fireball', .90):
                return
            recovery = brothers_recovery(frame, after_fire=recent_fire,
                                         low_share=low and elapsed - self.last_progress >= 5,
                                         stalled_boss=stuck and not self.chase.side)
            if recovery == 'blocked':
                self.last_ground_fire = elapsed
                return None if recent_fire else 'wait'
            if recovery == 'attack':
                return

        # 第三阶段支援阿斯玛也从左侧出生。先靠近再出招，避免被队友的奥义挡住视野后一直打空。
        # 如果已经按左下脚圈走过，不能再补一次横移。
        opening = self.target == '金银角' or (self.war_third and self.last_move is None)
        if opening and not self.opened and not self.hit and elapsed < 4:
            if elapsed < 1.12 or (self.target == '金银角' and brothers_banner(frame)):
                return 'wait'
            self.opened = True
            move = 602, 806, 860
        elif self.last_move is not None and elapsed - self.last_move <= (1.8 if recent_fire and recovery else 3.85):
            self.chase.observe(frame, elapsed)
            if self.target == '白绝' and self.zeroes:
                self.zetsu.observe_arrow(self.chase.side, elapsed)
            if (self.sword_lane and self.sword_lane[0] == self.last_move and self.war_swords
                    and self.target == '小战' and self.zeroes >= 3 and not self.chase.side
                    and elapsed - self.last_move >= 3):
                move = swords_turnaround(frame, self.sword_lane[1])
            elif (support and returned and self.zeroes == 1 and not self.chase.side
                  and elapsed - self.last_move >= 1.5):
                # 零伤贴边回场后可能短暂看见阿斯玛落在下排。只补一次有明确落点的纵向步。
                move = asuma_portrait_step(frame, war_feet(frame))
            else:
                return
        elif recovery and (recent_fire or self.zeroes >= 2 or stalled):
            move = recovery
            self.last_ground_fire = -10
        else:
            # 支援阿斯玛时队友仍能打掉首领血量。只在本号末名、持续低伤且没有进展时复核闪烁箭头。
            member_stalled = (support and low and stalled and frame.attack_button
                              and damage is not None and damage[0] == 480
                              and self.damage_watch.share is not None and self.damage_watch.share <= .10)
            # 只有队友已出伤、本号连续零伤的忍刀战才补读排行后面的箭头。仍需相邻两帧同向。
            ranked = False
            if (self.war_swords and self.target == '小战' and elapsed >= 8 and self.zeroes >= 5
                    and damage in ((433, 0), (480, 0)) and frame.attack_button
                    and not frame.has('war_charge', .78) and swords_score(frame) >= .80):
                leader = RaidMember._bar_at(frame, 386, teammate=True)
                ranked = leader is not None and leader[1] >= 180
            # 白绝已出伤后，排行短暂被遮住会中断低伤计时。只在末名低占比时记住相邻一帧的箭头。
            recent_arrow = None
            if (self.target == '白绝' and self.hit and damage and damage[0] == 480
                    and self.damage_watch.share is not None and self.damage_watch.share < .20
                    and 0 < elapsed - self.chase.last_seen <= 1.8):
                recent_arrow = self.chase.side
            move = self.chase.follow(frame, elapsed, member_stalled=member_stalled, ranked=ranked)
            chased = self.chase.next_move > 0 and elapsed < self.chase.next_move + 4
            # 左箭头只出现一帧时不抢跑。若同时看清右墙脚圈，下一帧箭头被遮住仍能核对贴墙位置。
            if ranked and not move and self.chase.side == 'left' and not chased and not verified_squad_feet(frame):
                wall = swords_wall_ring(frame)
                if wall:
                    self.sword_feet = elapsed, wall
            if self.target == '白绝' and not self.hit:
                if move:
                    self.zetsu.chased(move, elapsed)
                elif self.zeroes:
                    self.zetsu.observe_arrow(self.chase.side, elapsed)
            if not move and not self.chase.side and self.target == '金银角':
                # 地火消退或葫芦提示消失不代表已起身。无定位时不能沿默认方向横推。
                if not recent_fire and (damage is None or stalled or self.zeroes >= 3 and elapsed > 3.3):
                    move = self._return_from_wall(frame, elapsed, previous_wall, damage)
            elif not move and not self.chase.side and short_gap:
                # 读数仍是未知。只按本帧确认的贴墙脚圈回场，不沿用旧坐标或盲目左右试探。
                move = asuma_short_return(frame)
            elif not move and not self.chase.side and damage is not None:
                if self.war_swords and self.target == '小战':
                    zero = self.zeroes >= 3 and elapsed > 3.3
                    if zero or stalled or (self.hit and stuck and elapsed - self.last_progress > 7.5):
                        move = swords_recovery(frame, zero=zero, edge_only=not zero and not stalled,
                                               chased=chased)
                        faint = (low and stalled and damage[0] == 480 and self.damage_watch.share is not None
                                 and self.damage_watch.share <= .10)
                        if not move and not chased and (zero or faint) and not frame.has('war_charge', .78):
                            move = self._swords_recheck(frame, elapsed, sword_feet, zero=zero)
                            # 本号连续零伤、队友已经出伤时，核对右墙脚圈和左侧敌人。已有可靠站位就不改判。
                            if not move and ranked and not self.sword_feet:
                                move = swords_corner_step(frame) or swords_side_step(frame)
                elif support:
                    if self.zeroes >= 3 or stalled:
                        move = correction
                        self.support_return = bool(self.zeroes >= 3 and move and abs(move[1] - 826) < 20
                                                   and move[2] >= 700)
                    # 第一名的条一直全满。只有首领也停伤、左右两端分别看清目标与本号才回身。
                    full = stuck and damage[0] == 386 and damage[1] >= 180 and elapsed - self.last_progress > 7.5
                    if not move and ((low and stalled) or full):
                        move = asuma_wall_return(frame, low=low)
                elif self.zeroes >= 3 and elapsed > 3.3:
                    if self.low_ring and self._war_skirmish:
                        move = approach(self.low_ring[1], (724, 525))
                    elif self.target == '白绝':
                        move = self.zetsu.step(feet, elapsed)
                    else:
                        move = self._adjust(frame)
                elif low and self.hit and elapsed - self.last_progress >= 3:
                    # 低占比时只按可见的本号脚圈回场，不按上次摇杆的反方向盲走。
                    feet = verified_squad_feet(frame)
                    if feet and abs(feet[0] - 720) > 380:
                        move = approach(feet, (724, 525))
                elif self.hit and elapsed - self.last_progress > 7.5:
                    if self.last_width < 158:
                        move = self._adjust(frame, recent_arrow=recent_arrow)
                    elif stuck:
                        move = self._adjust(frame, edge_only=True)
        if move:
            self.low_ring = self.support_pair = self.short_support = self.chase.blink = None
            self.last_move = self.last_progress = elapsed
            self.zeroes = 0
        return move
