"""单人秘境的通用出招顺序和本场状态。每个地图的特殊处理在 tactics 下的同名文件。"""
from __future__ import annotations

from collections import deque
from statistics import median

from .tactics import fire, ice, lightning, poison, rock, water, yin_yang
from .tactics.actions import (
    Command, GROUND_DODGE_INTERVAL, _approach, _crosses_danger, _direction, _scroll_step, strike, walk,
)
from .vision import Scene


_OPENING = {'罡体秘境': ice.opening, '烈炎秘境': fire.opening, '阴阳秘境': yin_yang.opening}
_REACT = {'毒风秘境': poison.react, '阴阳秘境': yin_yang.react,
          '烈炎秘境': fire.react, '雷霆秘境': lightning.react}
_ALIGN = {'落岩秘境': rock.align, '雷霆秘境': lightning.align, '烈炎秘境': fire.align, '水牢秘境': water.align}


class Strategy:
    """状态仅在本场有效。时间单位为秒，走位为毫秒。"""

    def __init__(self, realm):
        self.realm = realm
        self.facing = 1
        self.last_move = self.last_scroll = self.last_dodge = -100.
        self.last_move_horizontal = False
        self.last_bubble_dodge = -100.
        self.last_upper_dodge = -100.
        self.lower_wave = (-100., 0, 0)
        self.upper_wave = (-100., 0, 0)
        self.last_escape = -100.
        self.last_enemy = self.last_attack = -100.
        self.arrow = None
        self.last_hp = None
        self.health = deque(maxlen=3)
        self.ice_health = deque()
        self.ice_arrow = (None, -100.)
        self.last_ice_wall = (None, -100.)
        self.ice_at_feet = None
        self.ice_anchor = (None, -100.)
        self.recent_bars = deque(maxlen=3)
        self.burst_at = -100.
        self.burst_bars = 0
        self.bars = None
        self.fractions = deque(maxlen=3)
        self.bar_percent = None
        self.progress_at = self.healing_at = 0.
        self.pending_hit_at = -100.
        self.under_attack_until = 0.
        self.opening = 0
        self.explore = 0
        self.color = None
        self.color_gap = None
        self.color_step = 0
        self.alignments = 0
        self.crossings = 0
        self.last_crossing = (-100., 0)
        self.color_at = 0.
        self.yin_return_at = -100.
        self.yin_white_at = -100.
        self.seal_step = 0
        self.unsealed = False
        self.wall_since = None
        self.wall_seen = -100.
        self.wall_side = None
        self.wall_at_edge = False
        self.wall_misses = 0
        self.pursue_until = 0.
        self.defeated = set()
        self.dueling_boss = False
        self.poison_edge = None
        self.below_poison_lane = False
        self.wall_trial = None
        self.wall_gains = self.charge_rounds = 0
        self.charge_at = self.aim_at = None
        self.cast_at = -100.
        self.last_position = self.rock_target = None
        self.rock_alignment = (-100., 0, 0)
        self.rock_velocity = (0., 0.)
        self.position_at = self.rock_at = self.stone_seen = -100.
        self.stone_prompt_at = self.stone_started = self.last_detour = -100.
        self.estimated_stone_at = -100.
        self.last_impact = -100.
        self.stone_waves = 0
        self.stone_chase = (-100., 0)
        self.stone_turn = None
        self.stone_arrow = (None, -100., -100.)
        self.checking_rock_escape = False
        self.summoner_still = False
        self.reserve_ultimate = False
        self.summons = 0
        self.reserve_until = 0.
        self.three_points_at = self.charged_at = -100.
        self.first_skill_until = -100.
        self.lane = -1
        self.lane_at = 0.
        self.lane_step = 0
        self.last_pickup = -100.
        self.split_pickup = False
        self.cursed_at = -100.
        self.last_fire = (-100., 0)
        self.fire_candidate = None
        self.last_lightning_lane = (-100., 0)
        self.last_lane_correction = -100.
        self.lightning_feet = (-100., None)
        self.last_bolt = (-100., 0)
        self.edge_flash = False
        self.edge_boss = (-100., 0, 0)
        self.checking_fire_escape = False
        self.cleanse_until = -100.
        self.last_cue = None
        self.cue_at = -100.

    def decide(self, scene: Scene, now: float) -> Command:
        self._track_boss(scene, now)
        if scene.hp is not None:
            self.health.append(scene.hp)
        if len(self.health) == 3:
            hp = median(self.health)
            if self.last_hp and self.last_hp - hp >= 5:
                self.under_attack_until = now + 2.5
            self.last_hp = hp
            if self.realm == '罡体秘境' and scene.hp is not None:
                self.ice_health.append((now, hp))
                while now-self.ice_health[0][0] > 3:
                    self.ice_health.popleft()
        if self.realm == '落岩秘境':
            scene = rock.observe(self, scene, now)
        elif scene.cue:
            self.last_cue, self.cue_at = scene.cue, now
        if self.realm == '烈炎秘境':
            scene = fire.observe(self, scene, now)
        elif self.realm == '水牢秘境':
            scene = water.observe(self, scene, now)
        elif self.realm == '毒风秘境':
            self.below_poison_lane = poison.below_lane(self, scene, now)
        if scene.enemy:
            self.last_enemy = now
        if scene.player:
            self.last_position, self.position_at = scene.player, now

        cmd = self._choose(scene, now)
        if self.realm == '落岩秘境':
            cmd = rock.after_action(self, scene, now, cmd)
        self.arrow = scene.arrow
        if cmd.move:
            self.last_move = now
            self.last_move_horizontal = cmd.move[1] == 0
            if cmd.move[0]:
                self.facing = cmd.move[0]
        elif cmd.keys:
            if cmd.keys == ('特殊秘卷',):
                self.last_scroll = now
            else:
                self.last_attack = now
        return cmd

    def _track_boss(self, s, t):
        self.recent_bars.append((s.bars, t))
        if not s.bars:
            return
        # 伤害高时数字可能连续从 12 跳到 8、5，等不到两个相同读数。
        # 仅短暂允许继续进攻。保留正式管数，避免把一次跳读当成后续回血。
        if len(self.recent_bars) == 3:
            (first, start), (middle, _), _ = self.recent_bars
            if (first and middle and first > middle > s.bars and first - s.bars >= 4
                    and t - start <= 2 and self.bars and middle <= self.bars):
                self.burst_at, self.burst_bars = t, s.bars
        if sum(n == s.bars for n, _ in self.recent_bars) < 2:
            return
        if s.bars != self.bars:
            if self.bars and s.bars < self.bars:
                self.progress_at = t
            if self.bars and s.bars > self.bars:
                self.healing_at = t
            self.bars = s.bars
            self.bar_percent = None
            self.fractions.clear()
            self.pending_hit_at = -100.
        if s.bar_percent is None:
            return
        self.fractions.append(s.bar_percent)
        if len(self.fractions) < 3:
            return
        percent = median(self.fractions)
        if self.bar_percent is None:
            self.bar_percent = percent
        elif abs(self.bar_percent - percent) >= 5:
            if percent < self.bar_percent:
                self.progress_at = t
            else:
                self.healing_at = t
            self.bar_percent = percent
        # 单帧下降只用来暂缓盲走。确认命中仍看连续读数的中位数。
        self.pending_hit_at = t if self.bar_percent - s.bar_percent >= 5 else -100.

    def _rapid_damage(self, s, t):
        if (t-self.burst_at >= 1.5 or self.burst_at <= self.healing_at
                or t < self.under_attack_until or self.last_hp is None or self.last_hp <= 50
                or s.hp is None or s.hp <= 50 or s.bars and s.bars > self.burst_bars
                or s.arrow or s.danger or s.cue or s.barrier or s.statues):
            return False
        if s.enemy:
            return (s.player is not None and abs(s.enemy[1]-s.player[1]) <= 49
                    and -53 <= (s.enemy[0]-s.player[0])*self.facing <= 184)
        return True

    def _choose(self, s, t):
        # 先处理开场和地图机制。每次只发一个动作，下一帧重新观察。
        opening = _OPENING.get(self.realm)
        if opening:
            action = opening(self, s, t)
            if action:
                return action
        if t < 1.5:
            if (self.realm == '落岩秘境' and not self.opening and t >= .8 and s.player
                    and rock.at_spawn(self, s, t)):
                return self._duel(s, t)
            return Command('等待开场')

        react = _REACT.get(self.realm)
        if react:
            action = react(self, s, t)
            if action:
                return action

        # 雷霆的放电红带由雷霆策略判断。其余地图先躲地面预警，再处理特殊攻击。
        if self.realm != '雷霆秘境' and s.danger and t - self.last_dodge > GROUND_DODGE_INTERVAL:
            dodge = self._ground_dodge(s, t)
            if dodge:
                return dodge
        if self.realm == '水牢秘境':
            return water.react(self, s, t) or self._engage(s, t)
        if self.realm == '罡体秘境' and s.hp is not None and self.last_hp is not None:
            return ice.escape(self, s, t) or self._engage(s, t)
        if self.realm == '落岩秘境':
            return rock.react(self, s, t)
        return self._engage(s, t)

    def _ground_dodge(self, s, t):
        player = s.player
        if (not player and self.realm == '烈炎秘境' and self.last_move < self.position_at
                and t-self.position_at < 1.2):
            player = self.last_position
        if player and abs(player[1] - s.danger) < 75:
            self.last_dodge = t
            if self.realm == '烈炎秘境':
                self.last_fire = t, s.danger
                # 靠近场地上下沿时纵移可能只挪几步。只有看清圆心且靠近侧边才横出，横贯全场的火带仍纵移。
                if s.fire_center_x is not None and (player[1] < 320 or player[1] > 400):
                    dx = player[0]-s.fire_center_x
                    if abs(dx) > 105 and 140 < player[0] < 820:
                        return walk('从侧面离开地火圈', _direction(dx), 0, max(310, 4*(218-abs(dx))))
            reason = '离开地火' if self.realm == '烈炎秘境' else '避开毒风红带'
            direction = 1 if s.danger < 345 else -1
            if 285 < player[1] < 408 and abs(player[1]-s.danger) > 12:
                direction = _direction(player[1]-s.danger)
            elif self.below_poison_lane:
                direction = 1
            return walk(reason, 0, direction, 610)

    def _engage(self, s, t):
        # 落岩先躲陨石、追石像，不能让霸体占掉替身或破招的时机。
        # 冰墙还在时，风杀阵可能被连招打断。新画面仍持有秘卷才提前补按。
        scroll_interval = 1.2 if self.realm == '罡体秘境' and s.barrier else 3
        if s.scroll and self.realm != '烈炎秘境' and t - self.last_scroll > scroll_interval:
            if self.realm == '罡体秘境':
                turn = ice.turn_to_wall(self, s, t)
                if turn:
                    return turn
            return strike('使用已拾取的特殊秘卷', '特殊秘卷')
        if (s.pickup and s.player and not s.scroll and t >= self.under_attack_until
                and (self.realm != '毒风秘境' or self.dueling_boss)):
            pickup = self._pick_up_scroll(s, t)
            if pickup:
                return pickup
        if t < self.under_attack_until and t - self.last_dodge > 3.5 and s.cue != 'weak':
            if s.substitute and self.last_hp is not None and self.last_hp <= 35 and t - self.last_escape > 3:
                self.last_escape = t
                return strike('生命偏低且持续受击，尝试替身', '替身')
            return self._dodge(s, t, '连续受伤，先脱离攻击线')
        if s.barrier and t - self.progress_at > 4:
            return ice.break_barrier(self, s, t)
        chase = self._duel(s, t)
        if self.realm == '罡体秘境' and s.near_right_wall:
            return ice.stay_near_wall(self, s, t, chase)
        return chase

    def _pick_up_scroll(self, s, t):
        dx, dy = s.pickup[0] - s.player[0], s.pickup[1] - s.player[1]
        crosses_danger = _crosses_danger(s, s.pickup)
        fire = self.realm == '烈炎秘境'
        # 残血时即使仍在打中首领，也优先捡一步能到的赤炎散。
        reach_x = 150 if s.hp is not None and s.hp <= 35 else 95
        close = fire and abs(dx) < reach_x and abs(dy) < 100
        if (close and not crosses_danger and self.last_move == self.last_pickup
                and t-self.last_pickup < 2 and abs(dx) <= 20 and abs(dy) <= 16):
            return strike('已到秘卷落点，原地攻击等拾取生效')
        # 附近没有攻击目标时，落岩和罡体也可以分两步拾取。先对齐所在行或列，复查后只补一次。
        clear = (self.realm in ('落岩秘境', '罡体秘境') and not (s.enemy or s.arrow or s.barrier)
                 and t-self.progress_at > 3)
        adjust = self.split_pickup and clear and abs(dx) < 95 and abs(dy) < 100
        if ((close or adjust) and not crosses_danger and self.last_move == self.last_pickup
                and t-self.last_pickup < 3 and (abs(dx) > 20 or abs(dy) > 16)):
            if adjust:
                self.split_pickup = False
                self.last_pickup = t
            return _scroll_step(dx, dy, correction=True)
        if t-self.last_pickup <= 6:
            return None
        # 一侧两卷都消耗后，对面常只剩一卷。先横移，避免斜走整段冲到另一排。
        across = (fire and not s.danger and s.hp is not None and s.hp <= 65
                  and 370 <= abs(dx) <= 570 and abs(dy) < 100 and t-self.progress_at > 4)
        # 贴上沿时同一列的赤炎散可能在下方约 140 像素。只放宽直走的距离。
        reach_y = 165 if fire and abs(dx) < 95 else 125
        nearby = (not crosses_danger and (close or t-self.progress_at > 3)
                  and abs(dx) < (370 if fire else 280) and abs(dy) < reach_y and (abs(dx) > 28 or abs(dy) > 25))
        if not (across or nearby):
            return None
        # 替身刚按下时还显示旧脚环。先等落点，避免长走落空又要等六秒才能重新捡卷。
        if fire and s.substitute and t-self.last_escape < .4 and abs(dx) > 100 and not s.danger:
            return Command('烈炎替身后复查落点再捡赤炎散')
        if across:
            self.last_pickup = t
            return walk('输出停滞，横移到对侧赤炎散', _direction(dx), 0, min(1480, abs(dx)*3))
        # 霸体和风阵壁可以顺路捡。刚按箭头追出画面时，不能为了远处的卷轴又折返。
        if self.realm in ('落岩秘境', '毒风秘境') and abs(dx) > 100:
            toward = s.enemy[0]-s.player[0] if s.enemy else s.arrow or self.arrow
            if toward and toward*dx < 0:
                return self._duel(s, t)
        self.last_pickup = t
        self.split_pickup = clear and 28 < abs(dx) < 2*abs(dy) and abs(dy) >= 55
        if fire or self.split_pickup:
            return _scroll_step(dx, dy)
        return walk('靠近掉落秘卷', _direction(dx) if abs(dx) > 28 else 0,
                    _direction(dy) if abs(dy) > 25 else 0, min(930, max(240, abs(dx)*3, abs(dy)*7)))

    def _dodge(self, s, t, reason):
        self.last_dodge = t
        row = s.player[1] if s.player else s.bolt_y
        down = row < 350 if row is not None else self.explore % 2 == 0
        self.explore += 1
        return walk(reason, 0, 1 if down else -1, 485)

    def _inward(self, player):
        if player:
            return 1 if player[0] < 480 else -1
        self.explore += 1
        return -1 if self.explore % 2 else 1

    def _follow_arrow(self, s, t):
        if self.realm == '落岩秘境' and t-self.progress_at > 6:
            # 石柱通常挡住下排。横向顶在原地时斜向切入，下一帧再向首领所在行靠拢。
            player = s.player or (self.last_position if t-self.position_at < 2 else None)
            if player and player[1] >= 430:
                return walk('沿场外箭头绕过下排石柱', s.arrow, -1, 1090)
        return walk('沿场外箭头追敌', s.arrow, 0, 1150)

    def _boss_strike(self, reason, t):
        if self.realm == '落岩秘境':
            return rock.boss_strike(self, reason, t)
        return strike(reason)

    def _duel(self, s, t):
        if self.realm == '落岩秘境' and self.opening < 2:
            return rock.opening(self, s, t)
        if self.opening == 0:
            self.opening = 1
            if self.realm in ('雷霆秘境', '烈炎秘境', '水牢秘境') and not s.enemy:
                return walk('开场接近首领', 1, 0, 930)
        if self._rapid_damage(s, t):
            return strike('首领连续掉管，原地继续连招')
        if self.progress_at > self.healing_at and t - self.progress_at < 2.2:
            return self._boss_strike('首领持续掉血，保持当前位置', t)
        if (s.arrow and self.arrow == s.arrow and t - self.last_enemy > 1.5
                and t - self.last_move > 2.5 and t - self.progress_at > 3):
            return self._follow_arrow(s, t)
        if self.realm == '落岩秘境':
            chase = rock.pursue(self, s, t)
            if chase:
                return chase
        if self.realm == '雷霆秘境':
            chase = lightning.pursue(self, s, t)
            if chase:
                return chase
        if s.player and s.enemy and t - self.last_move > 1:
            dx, dy = s.enemy[0] - s.player[0], s.enemy[1] - s.player[1]
            if abs(dy) > 49:
                # 旋风叠在毒风红带上也像首领脚下的红圈。已在安全侧时，别被目标带回预警区。
                if self.realm in ('烈炎秘境', '毒风秘境') and _crosses_danger(s, s.enemy):
                    gap = s.player[1]-s.danger
                    if abs(gap) >= 75:
                        return strike('追击路线有地面预警，在安全侧出招')
                    # 追击比下一次躲避早 0.2 秒恢复。已走到火带外沿时，别立刻折返。
                    at, row = self.last_fire
                    if (t-at <= GROUND_DODGE_INTERVAL and abs(row-s.danger) <= 45
                            and abs(gap) >= 45 and gap*dy < 0):
                        return strike('地火预警仍在，留在刚躲开的外侧攻击')
            align = _ALIGN.get(self.realm)
            if align:
                action = align(self, s, t, dx, dy)
                if action:
                    return action
            if abs(dy) > 49:
                return walk('对准首领所在行', _direction(dx) if abs(dx) > 205 else 0,
                            _direction(dy), min(720, abs(dy)*6+60))
            if abs(dx) > 184:
                return _approach('接近首领', dx)
            if abs(dx) > 53 and _direction(dx) != self.facing:
                return walk('转向首领', _direction(dx), 0, 138)
        if self.realm == '雷霆秘境':
            chase = lightning.search(self, s, t)
            if chase:
                return chase
        if t > 6 and t - max(self.last_move, self.last_enemy) > 5:
            # 换管的闪光会同时遮住目标和脚环，下一管数字要再读一帧才算数。
            # 只延后盲走，不用这次模糊读数刷新伤害时间。
            if (not s.player and s.boss_bar and self.bars and self.bars > 1
                    and self.progress_at > self.healing_at and t-self.progress_at < 4):
                dropping = s.bars and s.bars < self.bars
                flashing = s.bar_percent is None and self.bar_percent is not None and self.bar_percent <= 5
                if dropping or flashing:
                    return self._boss_strike('首领正在换血条，先原地补招', t)
            if self.realm == '水牢秘境':
                wait = water.search(self, s, t)
                if wait:
                    return wait
            if (s.boss_bar and not (s.arrow or s.danger) and s.bars in (None, self.bars)
                    and self.progress_at >= self.healing_at and t >= self.under_attack_until
                    and t - self.pending_hit_at < .45):
                return self._boss_strike('首领血条刚缩短，复查后再走', t)
            side = self._inward(s.player)
            if self.realm == '罡体秘境':
                chase = ice.search(self, s, t, side)
                if chase:
                    return chase
            # 刚打中时还没到长距离追击的时机，短走也不能背离连续两帧的场外箭头。
            if s.arrow and self.arrow == s.arrow and s.arrow != side:
                return walk('失去目标，按连续出现的箭头找回首领', s.arrow, 0, 760)
            if self.realm == '阴阳秘境':
                step = yin_yang.search(self, s, t, side)
                if step:
                    return step
            return walk('失去目标，向场内重新靠近', side, 0, 760)
        if self.realm == '落岩秘境':
            guard = rock.watch_meteors(self, s, t)
            if guard:
                return guard
        return self._boss_strike('首领虚弱，集中输出' if s.cue == 'weak' else '短打后重新观察', t)
