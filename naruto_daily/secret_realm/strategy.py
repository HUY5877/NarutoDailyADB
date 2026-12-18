"""秘境单帧决策。每次只交出一次走位或短招，下一步必须重新观察。"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, replace
from math import copysign
from statistics import median

from .vision import Scene, at_ice_spawn


STONE_FLASH_SECONDS = 1.5
GROUND_DODGE_INTERVAL = 1.2


@dataclass(frozen=True)
class Command:
    reason: str
    move: tuple[int, int, int] | None = None
    keys: tuple[str, ...] = ()


def walk(reason, dx, dy, duration):
    return Command(reason, (dx, dy, int(duration)))


def strike(reason, *keys):
    return Command(reason, keys=keys or ('一技能', '二技能', '大招', '普攻'))


def _direction(value):
    return int(copysign(1, value))


def _approach(reason, dx):
    # 横向追到目标前约 90 像素时停下，留出出招距离。
    return walk(reason, _direction(dx), 0, min(915, (abs(dx)-90)*3))


def _crosses_danger(scene, target):
    y, end = scene.player[1], target[1]
    return scene.danger is not None and min(y, end)-65 <= scene.danger <= max(y, end)+65


def _scroll_step(dx, dy, *, correction=False):
    # 斜走时横向速度约为纵向的四倍。按高度一直斜走会越过近处的卷轴。
    # 横向距离很短时先调高度，否则到卷轴所在列就停，再按新画面修正一次。
    horizontal = abs(dx) > 20 and (correction or abs(dx) >= 95 or abs(dx) >= 2*abs(dy))
    vertical = abs(dy) > 16 and (not horizontal or 8*abs(dy) > abs(dx))
    if horizontal:
        duration = abs(dx) * (3 if vertical else 3.4)
    else:
        duration = abs(dy) * 9
    return walk('按落脚位置补走到秘卷' if correction else '靠近掉落秘卷',
                _direction(dx) if horizontal else 0, _direction(dy) if vertical else 0,
                min(930 if horizontal else 1400, max(140, duration)))


class Strategy:
    """状态仅在本场有效。时间单位为秒，走位为毫秒。"""

    def __init__(self, realm):
        self.realm = realm
        self.facing = 1
        self.last_move = self.last_scroll = self.last_dodge = -100.
        self.last_move_horizontal = False
        self.last_bubble_dodge = -100.
        self.last_upper_dodge = -100.
        self.lower_wave = (-100., 0)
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
        self.bars = None
        self.fractions = deque(maxlen=3)
        self.bar_percent = None
        self.progress_at = self.healing_at = 0.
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
        self.pain_rounds = 0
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
        self.checking_rock_escape = False
        self.reserve_ultimate = False
        self.rock_tendo_reads = 0
        self.gaara_reads = self.sand_waves = 0
        self.sand_until = 0.
        self.sand_charge_at = -100.
        self.rock_pull_until = -100.
        self.lane = -1
        self.lane_at = 0.
        self.lane_step = 0
        self.last_pickup = -100.
        self.split_pickup = False
        self.cursed_at = -100.
        self.last_fire = (-100., 0)
        self.last_lightning_lane = (-100., 0)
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
        if self.realm == '落岩秘境' and scene.gaara and now < 12:
            self.gaara_reads += 1
        if scene.cue:
            if (scene.cue == 'statues' and not scene.statues and now-self.stone_prompt_at > 8
                    and (self.last_cue != scene.cue or now-self.cue_at > 4)):
                self.stone_prompt_at = now
                # 砂瀑可能在石像被识别前就打碎真身。用召唤提示记录我爱罗需要留招的轮次。
                if self.gaara_reads >= 2 and now >= 14:
                    self.sand_waves += 1
                    self.sand_until = 0.
            self.last_cue, self.cue_at = scene.cue, now
        # 石像刚被打白时，头顶的火焰斩击偶尔先于右上血条出现。短暂保留原落点。
        if (self.realm == '落岩秘境' and scene.enemy and scene.enemy[1] < 390 and not scene.statues
                and now-self.stone_seen < .65 and self.last_attack >= self.rock_at):
            scene = replace(scene, enemy=None)
        if scene.enemy:
            self.last_enemy = now
            if self.realm == '落岩秘境' and not scene.statues:
                self.rock_target, self.rock_at = scene.enemy, now
                self.rock_velocity = (0., 0.)
        if scene.player:
            # 转向时石像常被烟尘遮住，脚环先于石像重现。只补偿转向那一帧锁定的旧目标。
            if ((scene.statues or self._turned_to_stone()) and self.rock_target
                    and self.last_position and now-self.position_at < 2.6):
                # 转身后镜头会把角色和三座石像一起推向转身的反方向。先平移旧目标，
                # 否则离旧坐标最近的通常是另一座。角色实际向前走时不作补偿。
                dx = scene.player[0] - self.last_position[0]
                # 脚环仍被遮挡时已重新看见变身前的首领，落点就在新画面里，不用再平移。
                reacquired = self.stone_seen < self.rock_at and self.position_at <= self.last_move < self.rock_at
                if (not reacquired and now-self.last_move < 1.8 and dx*self.facing < -95
                        and abs(scene.player[1]-self.last_position[1]) < 50):
                    self.rock_target = self.rock_target[0]+dx, self.rock_target[1]
                    self.rock_velocity = (0., 0.)
            self.last_position, self.position_at = scene.player, now

        cmd = self._choose(scene, now)
        if self.realm == '落岩秘境' and self.stone_seen < 0 and now < 27:
            # 出招闪光会遮住名字。只在本场开局两次读到天道后用他的连招。
            if scene.pain_tendo:
                self.rock_tendo_reads += 1
            cmd = self._rock_opening(cmd, now)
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
        self.recent_bars.append(s.bars)
        if not s.bars or self.recent_bars.count(s.bars) < 2:
            return
        if s.bars != self.bars:
            if self.bars and s.bars < self.bars:
                self.progress_at = t
            if self.bars and s.bars > self.bars:
                self.healing_at = t
            self.bars = s.bars
            self.bar_percent = None
            self.fractions.clear()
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

    def _choose(self, s, t):
        # 开场、地图机制、通用出招依次处理，一帧只执行一个动作。
        opening = self._opening_action(s, t)
        if opening:
            return opening

        instruction = None
        if self.realm == '毒风秘境':
            instruction = self._poison(s, t)
        elif self.realm == '阴阳秘境':
            instruction = self._yin_yang(s, t)
        elif self.realm == '烈炎秘境':
            instruction = self._fire(s, t)
        elif self.realm == '雷霆秘境':
            instruction = self._lightning(s, t)
        if instruction:
            return instruction

        # 雷霆的放电红带由雷霆策略判断。其余地图先躲地面预警，再处理特殊攻击。
        if self.realm != '雷霆秘境' and s.danger and t - self.last_dodge > GROUND_DODGE_INTERVAL:
            dodge = self._ground_dodge(s, t)
            if dodge:
                return dodge
        if self.realm == '水牢秘境':
            instruction = self._water(s, t)
        elif self.realm == '罡体秘境' and s.hp is not None and self.last_hp is not None:
            instruction = self._ice_escape(s, t)
        elif self.realm == '落岩秘境':
            return self._rock(s, t)
        return instruction or self._engage(s, t)

    def _opening_action(self, s, t):
        if self.realm == '罡体秘境':
            if s.arrow:
                self.ice_arrow = (s.arrow, t)
            if s.player:
                self.ice_at_feet = s.barrier
            if s.barrier or s.right_barrier:
                x = s.barrier[0] if s.barrier else 960
                anchor, _ = self.ice_anchor
                if anchor is None or abs(x-anchor) > 4 or t-self.last_ice_wall[1] > 1.5:
                    self.ice_anchor = (x, t)
                self.last_ice_wall = (x, t)
            # 替身后要等木桩进入冷却再按新位置追人，否则会从旧位置向反方向长走。
            if s.substitute and t-self.last_escape < .45:
                return Command('复查罡体替身落点')
            # 左下卷轴比首轮冰封早出现。只从出生点抢卷，拾取后先面向右侧冰墙。
            if not self.opening and t < 1.5 and not s.scroll and at_ice_spawn(s.player):
                self.opening = 1
                return walk('开场前往左下方的罡体秘卷', -1, 1, 1070)
            if self.opening == 1 and t < 5 and self.facing < 0 and self.last_attack < 0:
                # 拿到风杀阵时图标会先闪蓝光。此时已看到右侧首领就先转身，等图标确认后再放卷。
                if s.scroll or (t >= 1.5 and s.enemy and s.enemy[0] > 480 and not at_ice_spawn(s.player)):
                    self.opening = 2
                    return walk('转向结界再开秘卷', 1, 0, 145)
        # 烈炎出生点已经在掉血。左侧两卷离出生点更近，沿左上撤出火圈再按落点校正。
        if self.realm == '烈炎秘境' and not self.opening and not s.scroll and t < 3:
            # 入场火光可能一直盖住脚环。此时用地火和已经受伤的血条同时确认。
            if s.player or (s.danger is not None and s.hp is not None and s.hp < 100):
                self.opening = 1
                return walk('烈炎开场先离开火圈', -1, -1, 1020)
        # 阴阳的首轮冲刺很早。看见出生点就先到下沿，仍等属性提示决定横向走哪边。
        if (self.realm == '阴阳秘境' and not self.opening and t < 1.5
                and s.player and s.player[1] < 395):
            self.opening = 1
            return walk('阴阳开场先避开中间的冲刺', 0, 1, 1400)
        if t < 1.5:
            # 天道利用开场等待时间往下对齐，让二技能提早进入冷却。
            if (self.realm == '落岩秘境' and not self.opening and t >= .8 and s.player
                    and self._tendo_at_rock_spawn(s, t)):
                return self._duel(s, t)
            return Command('等待开场')

    def _fire(self, s, t):
        # 开场约第 5 到 8 秒会介绍黑祸。只看到教程不耗赤炎散，紫条和实际掉血仍处理。
        cursed = s.cursed or (t >= 9 and s.cue == 'fire')
        if cursed:
            self.cursed_at = t
        damage = self.last_hp - s.hp if s.hp is not None and self.last_hp is not None else 0
        if self.opening and t < 4 and s.hp is not None and s.hp >= 90:
            # 出生点持续扣血。刚拿到赤炎散时，不能把入场时的掉血当作黑祸。
            damage = 0
        if not s.scroll:
            self.cleanse_until = -100.
            # 驱散后紫条还会短暂残留。刚用过一份，图标和紫条都消失才清掉旧提示。
            if t-self.last_scroll < 2 and not cursed:
                self.cursed_at = -100.
        # 击飞时替身可能按不出去。木桩连续亮着且再次掉血才补一次，黑祸仍在时优先驱散。
        low_hp = s.hp is not None and s.hp <= 25
        since_escape = t-self.last_escape
        if not s.substitute or since_escape >= 1.5:
            self.checking_fire_escape = False
        elif since_escape < .4:
            self.checking_fire_escape = True
        elif (self.checking_fire_escape and damage >= (3 if low_hp else 4)
                and (not s.scroll or (t-self.last_scroll < 1.8 and not cursed))):
            self.checking_fire_escape = False
            if s.scroll:
                self.cleanse_until = t + 4
            return strike('烈炎替身仍亮且再次受击，补试一次', '替身')
        # 灼烧可能每次只掉两三点。残血时提早驱散，仍只对重击使用首次替身。
        cleanse = damage >= (2 if low_hp else 4)
        if s.scroll and t-self.last_scroll > 1.2 and (t-self.cursed_at < 2 or cleanse):
            if cleanse:
                self.cleanse_until = t + 4
            return strike('烈炎出现黑祸或正在受伤，使用赤炎散', '特殊秘卷')
        if s.substitute and since_escape > 3:
            if damage >= 4:
                self.last_escape = self.last_dodge = t
                return strike('烈炎受击，尝试替身离开火圈', '替身')
            # 赤炎散被连击打断。只用替身解围，下一帧仍能躲地火或补用秘卷。
            if (low_hp and damage >= 3 and s.scroll and not cursed and not s.danger
                    and t < self.cleanse_until and .4 <= t-self.last_scroll <= 1.2):
                self.last_escape = t
                return strike('烈炎残血时赤炎散未生效，再次受击尝试替身', '替身')
        # 倒地时秘卷按不出去。起身后仍明确持有才补按一次，消失后新捡的卷不能沿用旧指令。
        if s.scroll and t < self.cleanse_until and t-self.last_scroll > 1.8 and not s.danger:
            self.cleanse_until = -100.
            return strike('受击后赤炎散仍在，补用一次', '特殊秘卷')
        # 火光挡住脚环时，紫条只能判断方向。只向明显错排的卷轴走一段，再重新看图。
        if (not s.player and s.curse_estimate and s.pickup and not s.scroll and not s.danger
                and self.last_hp is not None and self.last_hp <= 65 and t-self.last_pickup > 6
                and t-self.progress_at > 2.2 and t-self.last_move > 1):
            dx, dy = s.pickup[0]-s.curse_estimate[0], s.pickup[1]-s.curse_estimate[1]
            if abs(dx) < 340 and abs(dy) > 110:
                self.last_pickup = t
                return walk('黑祸遮住脚环，先向赤炎散所在排移动', _direction(dx) if abs(dx) > 100 else 0,
                            _direction(dy), 1100)
        # 开场火焰偶尔盖住出生点。已看到左上卷轴和红区左缘时，不等下一帧再撤。
        if (self.opening < 2 and t < 4.5 and self.last_attack < 0
                and s.scroll and not s.enemy and s.fire_exit_left):
            self.opening = 2
            if s.danger:
                self.last_dodge = t
                self.last_fire = t, s.danger
                return walk('拿到赤炎散，斜走避开地火和红区', -1, 1, 560)
            return walk('拿到赤炎散，斜走离开红区', -1, 1, 560)
        if (self.opening == 1 and t < 4.5 and self.last_attack < 0
                and s.player and s.player[1] < 303 and not s.danger):
            # 快速截图可能比卷轴刷新早一帧。此时空放技能会把角色锁在落点上方。
            if (t < 2.6 and not s.enemy and not s.scroll and not s.pickup
                    and s.hp is not None and s.hp >= 90):
                return Command('等待赤炎散出现')
            if (t < 3.1 and s.pickup and not s.scroll and abs(s.player[0]-s.pickup[0]) < 35
                    and 0 <= s.pickup[1]-s.player[1] < 35 and (not s.enemy or abs(s.player[0]-s.enemy[0]) > 330)):
                self.opening = 2
                return walk('向下走过赤炎散落点再出招', 0, 1, 300)
            if s.scroll and not s.enemy:
                self.opening = 2
                return walk('拿到赤炎散，先下移再出招', 0, 1, 560)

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
            return walk(reason, 0, direction, 610)

    def _lightning(self, s, t):
        if s.danger:
            self.last_lightning_lane = t, s.danger
        if s.cue == 'lightning' and t - self.last_dodge > 2.2:
            # 只在按键附近沿用刚才的下排位置。场内的斜雷线也能短暂形成假脚环。
            if (not s.player and s.bolt_y is None and self.last_position
                    and self.last_position[0] >= 680 and self.last_position[1] >= 420
                    and self.position_at > self.last_escape and t-self.position_at < 1.3
                    and (self.last_move < self.position_at
                         or self.last_move == self.position_at and self.last_move_horizontal)):
                s = replace(s, player=self.last_position)
            return self._dodge(s, t, '落雷只剩一两秒，避开原位置')
        if s.cue == 'needle' and t - self.last_dodge > 10:
            # 第一轮雷针常遮住脚环。满血且刚才还在下排时向上躲，避免走到底边再反复换排。
            if (t < 6 and not s.player and s.hp == 100 and self.last_position
                    and self.last_position[1] >= 420 and self.last_move < self.position_at
                    and t-self.position_at < 1.6):
                s = replace(s, player=self.last_position)
            return self._dodge(s, t, '纵向避雷针')
        # 电球把人击退时，等血量中位数下降再按替身，可能先走完一段追击才出招。
        # 已经打不中首领时，用本帧血量和前几帧的中位数比较。
        if s.substitute and s.hp and self.last_hp and t-self.last_escape > 3:
            damage = self.last_hp - s.hp
            if damage >= 5 and self.progress_at > 0 and t-self.progress_at > 4:
                self.last_escape = self.last_dodge = t
                return strike('被电球击退且打不中，先用替身', '替身')
            # 放电每次只扣三四点，可能一直达不到连续受伤的阈值。残血时也别等首领停止掉血。
            if (s.hp <= 20 and damage >= 3 and t-self.last_lightning_lane[0] < 1.6
                    and s.cue in (None, 'countdown')):
                self.last_escape = t
                return strike('残血遭放电，替身离开放电带', '替身')
        # 横向放电前会短暂出现红带。优先保住低血量，血量充足且连招命中时继续输出。
        low_hp = self.last_hp is not None and self.last_hp <= 50
        # 横向追击后重新看清脚环就能避雷。半血以下还可沿用刚出发时的排位。
        recent = self.position_at > self.last_move and t-self.position_at < .65
        horizontal = self.last_move_horizontal and (low_hp or recent) and t-self.last_move <= 1.4
        if (s.danger and s.cue != 'weak' and t-self.last_dodge > 2.2
                and (t-self.last_move > 1.4 or horizontal) and t >= self.under_attack_until
                and (t-self.progress_at > 2.2 or low_hp)):
            player = s.player
            if (not player and self.position_at > self.last_escape
                    and (recent or horizontal and self.position_at == self.last_move)):
                player = self.last_position
            if player and 270 <= player[1] <= 508 and abs(player[1]-s.danger) < 58:
                direction = -1 if s.danger >= 350 else 1
                if 300 < player[1] < 420 and abs(player[1]-s.danger) > 16:
                    direction = _direction(player[1]-s.danger)
                return walk('离开雷霆放电红带', 0, direction, 565)
        # 雷针和技能键会挡住脚环。停伤后连续两次看见首领靠边，才沿确定的方向追。
        if s.enemy and abs(s.enemy[0]-480) >= 280:
            x, y = s.enemy
            at, previous, _ = self.edge_boss
            self.edge_boss = t, x, y
            if (not s.player and not s.cue and not s.arrow and t-self.last_lightning_lane[0] > 2.2
                    and t-at < .55 and abs(x-previous) < 60 and t-self.position_at > .5
                    and 0 < self.progress_at < t-6 and t >= self.under_attack_until
                    and t-max(self.last_move, self.last_escape) > 4):
                if y >= 510:
                    return walk('脚环被挡，向下排靠近雷霆首领', _direction(x-480), 1, 1050)
                # 同侧遮挡也很常见。脚环刚消失时先等它露出来，避免贴墙还在横走。
                if abs(x-480) >= 390 and 320 <= y <= 470 and t-self.position_at > 3:
                    return walk('脚环被挡，横向追到雷霆首领一侧', _direction(x-480), 0, 1280)

    def _water(self, s, t):
        if s.trapped:
            if not s.substitute or t - self.last_escape < 1.5:
                return Command('水牢中等待解控机会')
            self.last_escape = t
            return strike('被水牢困住，尝试替身解控', '替身')
        # 后半场两侧都可能来泡。被抓后人物升空，首领还会回血，要在接触前离开。
        if t > 35 and s.player and s.upper_bubbles_x is not None and self._upper_wave_near(s, t):
            if s.bubbles_x is not None and abs(s.player[0]-s.bubbles_x) < 360:
                return strike('两排气泡交叠，原地攻击')
            if s.player[1] <= 395 and t-max(self.last_bubble_dodge, self.last_upper_dodge) > 3.5:
                self.last_upper_dodge = self.last_dodge = t
                return walk('下移避开上排小气泡', 0, 1, min(1350, (465-s.player[1])*9))
        if s.bubbles_x is not None:
            player = s.player
            # 技能水光可能让上一帧的脚环落在首领脚下，优先用当前画面的下排位置。
            if not player and s.water_edge_x is not None:
                player = (s.water_edge_x, 530)
            if not player and self.last_move < self.position_at and t-self.position_at < 1.2:
                player = self.last_position
                if player and player[1] >= 400 and s.water_tendo_x is not None:
                    player = (s.water_tendo_x, player[1])
            if player and player[1] >= 335 and self._lower_wave_near(s, player, t):
                retry = t-self.last_bubble_dodge <= 3.5
                self.last_bubble_dodge = self.last_dodge = t
                reason = '起身后仍在下排，补走避开小气泡' if retry else '上移避开下排小气泡'
                return walk(reason, 0, -1, min(1400, max(600, (player[1]-310)*9)))
        # 水柱连续击退时每次只掉一两点血，等大幅掉血时可能已经被困住。
        if (s.cue == 'water_jet' and s.substitute and s.hp and self.last_hp and s.hp < self.last_hp
                and 0 < self.progress_at < t-3 and t-self.last_escape > 3):
            self.last_escape = t
            return strike('水柱连续击退，先用替身', '替身')

    def _ice_escape(self, s, t):
        # 抓取时冰柱常被挡住。近卫的多段攻击每次只掉一两点血，按最近三秒
        # 的平滑读数累计，当前一帧还在掉血才脱身，避免把单帧闪光算成连击。
        loss = max(hp for _, hp in self.ice_health) - self.last_hp
        combo = loss >= 4 and s.hp < self.last_hp and t >= self.under_attack_until
        threshold = 2 if s.barrier or s.hp <= 20 else 3
        # 血量见底又没打动首领时，近卫连击的下一段可能致命。只比较近期连续读到的血量。
        if (s.hp <= 5 and t-self.progress_at > 2.2
                and len(self.ice_health) >= 3 and t-self.ice_health[-3][0] <= .6):
            threshold = 1
        # 连招中第一次可能按不出去。木桩仍亮且再次受伤时，尽早再试。
        if s.substitute and t-self.last_escape > 1.25 and (combo or self.last_hp-s.hp >= threshold):
            self.last_escape = self.last_dodge = t
            return strike('罡体连续受击，尝试替身脱身', '替身')
        if combo and not s.barrier and t-self.progress_at > 2.2 and t-self.last_dodge > 3.5:
            return self._dodge(s, t, '罡体遭到连击，先纵向离开攻击线')

    def _rock(self, s, t):
        if self.sand_waves == 1 and s.ultimate_ready and t-self.stone_prompt_at > 7 and self.sand_charge_at < 0:
            self.sand_charge_at = t
        # 首次击飞时替身会花掉奥义点。只在血量充足时留点，场外追击和后续陨石照常替身。
        if (self.gaara_reads >= 2 and not self.stone_waves and 17 <= t < 20.5
                and s.substitute and not s.arrow and s.ultimate_ready and self.bars and self.bars >= 9
                and s.hp is not None and s.hp >= 80):
            s = replace(s, substitute=False)
        # 石像出土后一直没打中首领，陨石连击可能让血条连续几帧不可读。
        # 只在白条末端与之前的血量吻合时抢按，不占用读到真实掉血后的替身机会。
        if s.hp is None:
            if (s.hit_from is not None and self.last_hp is not None and abs(self.last_hp-s.hit_from) <= 4
                    and self._can_escape_meteors(s, t) and t-self.last_impact > .4):
                self.last_impact = self.last_dodge = t
                return strike('陨石命中血条闪白，提前替身', '替身')
            if t-self.last_impact < .4:
                return Command('复查受击后替身状态')
        # 陨石约每半秒命中一次。替身仍亮时等血条恢复可读，再掉血才补按。
        # 血条被下一击遮住时最多等一秒，避免一次长走漏掉两段伤害。
        # 石像换位后可能在镜头外停留十秒。确认这轮确实出过石像且首领
        # 一直没再掉血时，召唤后约 22 秒落下的陨石也要复查替身。
        meteor_window = (self.stone_seen >= self.stone_prompt_at and not s.enemy
                         and 20 <= t-self.stone_prompt_at < 26 and t-self.progress_at > 6)
        recent_stone = t-self.stone_seen < 6 or meteor_window
        escape_interval = 1.25 if recent_stone else 3
        # 陨石已经命中时，横幅和最后一座分身还会多显示一两帧。
        falling = recent_stone and not s.enemy and s.substitute and (not s.statues or s.cue == 'statues')
        if not falling:
            self.checking_rock_escape = False
        elif t-self.last_escape < (1. if s.hp is None else .45):
            self.checking_rock_escape = True
            return Command('复查陨石命中后的替身状态')
        elif self.checking_rock_escape:
            escape_interval = .45
        # 首领在场外也能击飞角色。连续两帧箭头一致时，替身可以直接追到它身边。
        offscreen = not s.enemy and not s.statues and s.arrow and s.arrow == self.arrow
        if (s.substitute and s.hp is not None and self.last_hp is not None
                and self.last_hp-s.hp >= (4 if offscreen else 7) and t-self.last_escape > escape_interval):
            self.checking_rock_escape = False
            self.last_escape = self.last_dodge = t
            return strike('受击后替身追场外首领' if offscreen else '陨石连续命中，尝试替身脱离', '替身')
        if s.cue == 'pillars' and t - self.last_dodge > 3.5:
            return self._dodge(s, t, '拉开落石与脚下石柱')
        # 先开霸体时，陨石仍会扣血，替身却可能连续按不出来。等替身用掉或陨石结束再开。
        # 已持有秘卷时也别折返去捡场上另一瓶。
        if s.scroll and self._can_escape_meteors(s, t):
            s = replace(s, scroll=False, pickup=None)
        stone = self._statues(s, t)
        if stone:
            if t < self.rock_pull_until and '一技能' in stone.keys:
                return strike('一技能即将转好，石像换位前先抓', '一技能')
            return stone
        return self._engage(s, t)

    def _engage(self, s, t):
        # 落岩先躲陨石、追石像，不能让霸体占掉替身或破招的时机。
        # 冰墙还在时，风杀阵可能被连招打断。新画面仍持有秘卷才提前补按。
        scroll_interval = 1.2 if self.realm == '罡体秘境' and s.barrier else 3
        if s.scroll and self.realm != '烈炎秘境' and t - self.last_scroll > scroll_interval:
            if self.realm == '罡体秘境':
                turn = self._wind_scroll_turn(s, t)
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
            player = s.player or (self.last_position if t-self.position_at < 1.4 else None)
            if player and t-self.last_move > 1.6:
                dx, dy = s.barrier[0]-player[0], s.barrier[1]-player[1]
                # 替身后镜头也跟着移动。只有旧脚环时，先朝冰墙短走，复查落点再追。
                if (abs(dx) > 160 and self.position_at <= self.last_escape and self.ice_at_feet
                        and abs(self.ice_at_feet[0]-s.barrier[0]) > 160):
                    return walk('替身后冰墙位置变化，先短走复查', _direction(dx), 0, 150)
                if abs(dx) > 160 or abs(dy) > 46:
                    return walk('优先接近结界偶忍', _direction(dx) if abs(dx) > 90 else 0,
                                _direction(dy) if abs(dy) > 46 else 0,
                                min(880, max(abs(dx)*2, abs(dy)*6)))
                if abs(dx) > 45 and _direction(dx) != self.facing:
                    return walk('转向结界偶忍', _direction(dx), 0, 150)
            if not player and t-self.last_move > 4:
                side = self._ice_camera_side(s, t)
                if side:
                    return walk('冰墙停在画面中央，按镜头偏移回去', side, 0, 540)
                return walk('特效挡住脚底，重新找结界偶忍', self._inward(self.last_position), 0, 540)
            return strike('先压制结界偶忍', '大招', '二技能', '一技能', '普攻')
        return self._duel(s, t)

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

    def _ice_camera_side(self, s, t):
        # 在场地两端，中央冰墙会停在两组固定位置。只修正盲走，不据此触发秘卷。
        if (not s.barrier or s.arrow or t < 10 or t-self.ice_anchor[1] < 1.4
                or t-self.position_at < 1.4 or abs(s.barrier[1]-400) > 5):
            return None
        x = s.barrier[0]
        if abs(x-461) <= 2 or 470 <= x <= 472:
            side = -1
        elif abs(x-488) <= 2 or 478 <= x <= 480:
            side = 1
        else:
            return None
        # 替身后先等落点。只有被击飞的偶忍和镜头同时指向同一侧，才提前朝冰墙走。
        since_escape = t - self.last_escape
        if s.enemy:
            airborne = .5 <= since_escape < 2 and s.enemy[1] < 300 and (x-s.enemy[0])*side > 160
            return side if airborne else None
        # 冰墙在替身前后都停在同一侧，落点仍被挡住时，等一秒就能按镜头回走。
        wait = 1 if self.ice_anchor[1] < self.last_escape else 2
        return side if since_escape >= wait else None

    def _wind_scroll_turn(self, s, t):
        # 捡风杀阵时常会背对结界。捡卷后只转一次，下一帧再核对秘卷。
        if (not s.player or self.last_move != self.last_pickup or t-self.last_pickup > 2
                or max(self.last_scroll, self.last_escape) >= self.last_pickup or t-self.progress_at < 3):
            return None
        target = s.barrier or s.enemy
        if target:
            dx, dy = target[0]-s.player[0], target[1]-s.player[1]
            if abs(dx) < 100 or abs(dy) > 60:
                return None
            side = _direction(dx)
        else:
            # 场外箭头会闪烁，只沿用捡卷后刚看到的方向。
            side, at = self.ice_arrow
            if at <= self.last_pickup or t-at > .5:
                return None
        if side == -self.facing:
            # 近卫把人往反方向推时，短转身可能没生效，风杀阵会放到身后。
            if (s.barrier and abs(s.barrier[0]-s.player[0]) > 185 and s.hp is not None
                    and any(hp > s.hp for at, hp in self.ice_health if at >= self.last_pickup)):
                return walk('捡卷时受击，迎着结界多走一步', side, 0, 520)
            return walk('捡到风杀阵，转向结界或首领', side, 0, 145)
        return None

    def _upper_wave_near(self, s, t):
        at, previous, player = self.upper_wave
        x = s.player[0]
        center = s.upper_bubbles_x
        self.upper_wave = t, center, x
        gap = center-x
        if -320 < gap < 45:
            return True
        # 右侧也可能是已经飘过去的泡群。只在人物没换位、泡心向左且距离缩短时提前下移。
        return (s.player[1] <= 395 and 45 <= gap < 360 and 0 < t-at < .5
                and at > max(self.last_move, self.last_escape) and abs(x-player) < 45
                and 6 <= previous-center < 80 and previous-player > gap)

    def _lower_wave_near(self, s, player, t):
        # 从最下排上移需要一秒多。同侧泡群连续靠近时提前躲，避免等到贴脸才走。
        gap = player[0] - s.bubbles_x
        at, previous = self.lower_wave
        if t-self.last_bubble_dodge <= 3.5:
            # 刚起身时上移可能只走几十像素。首波右侧气泡仍逼近且脚环还在下排，补走一次。
            # 保留首次躲避的读数，补走后 last_move 改变，同一波不会连续补走。
            return (t <= 35 and s.player is not None and player[1] >= 400 and s.upper_bubbles_x is None
                    and at == self.last_bubble_dodge == self.last_move and at > self.last_escape
                    and t-at > 1 and -300 < gap < 0 and gap-previous >= 6)
        self.lower_wave = t, gap
        if (player[1] >= 400 and s.upper_bubbles_x is None and t-at < .4
                and at > max(self.last_move, self.last_escape) and previous*gap > 0
                and abs(previous)-abs(gap) >= 6):
            return abs(gap) < 430
        # 中排给上排气泡留出空间。普通受击闪避不会占用躲泡的间隔。
        return abs(gap) < (360 if player[1] >= 370 else 280)

    def _dodge(self, s, t, reason):
        self.last_dodge = t
        row = s.player[1] if s.player else s.bolt_y
        down = row < 350 if row is not None else self.explore % 2 == 0
        self.explore += 1
        return walk(reason, 0, 1 if down else -1, 485)

    def _pain_wall(self, s, t, side):
        """天道的小技能够不到墙外。打首领攒点，贴回结界再放地爆天星。"""
        # 奥义和旋风会把结界挤出画面。过了动画仍确认首领回到高血量，说明还有施术者。
        # 已在首领身边，直接留点，不必等墙重新入镜，也不再向场内走一遍。
        can_retry = 0 < self.pain_rounds < 3 and t < 111
        if (can_retry and self.charge_at is None and self.aim_at is None
                and 0 < self.cast_at <= t-8 and s.wall is None
                and self.healing_at == t and self.bars >= 11):
            self.pain_rounds += 1
            self.charge_at = t
        if self.charge_at is not None:
            # 高战力能压过回血。血条可能从九管直接跳到八管，不要求两帧完全相同。
            low_bars = sum(1 for n in self.recent_bars if n and n <= 9)
            if low_bars >= 2:
                self.charge_at = self.wall_since = None
                self.pursue_until = t + 24
                return None
            timed_out = t-self.charge_at >= 49
            if s.ultimate_ready and low_bars and (not s.bars or s.bars <= 9) and not timed_out:
                return Command('蓄满时首领已大幅掉血，再看一帧')
            # 旋风可能拖慢攒点。刚找回首领但还没蓄满时，直接在场内用下一次机会，
            # 避免空跑到墙边等待。沿用原有的次数和时间上限。
            if (timed_out and can_retry and not s.ultimate_ready
                    and s.wall is None and s.boss_bar and t-self.last_enemy < 5):
                self.pain_rounds += 1
                self.charge_at = t
            elif s.ultimate_ready or timed_out:
                self.charge_at = None
                self.aim_at = self.wall_since = self.lane_at = t
                self.lane_step = 0
                self.lane = 1 if -1 in self.defeated else -1
                return walk('蓄力结束，返回墙边', side, 0, 1790)
            # 被旋风吹回墙边时，镜头的中心可能在墙外。失去首领后沿已确认的内侧重新靠近。
            if (s.wall is not None and s.outside == side and s.player and 0 < (s.wall-s.player[0])*side < 200
                    and t-max(self.charge_at, self.last_move, self.last_enemy, self.progress_at) > 4.5):
                return walk('被吹回墙边，回场内继续攒奥义点', -side, 0, 1390)
            command = self._duel(s, t)
            if '大招' in command.keys:
                # 首轮奥义后还在回血，普攻末段会穿过首领，让下一次小技能打空。
                # 刚接近时照常起手，久未攒满也恢复普攻。
                if (self.pain_rounds >= 2 and 0 < self.cast_at <= self.healing_at
                        and self.bars and self.bars >= 11 and 3 < t-self.charge_at < 28):
                    return strike('首领在回血，蓄力时不用普攻穿身', '二技能', '一技能')
                return strike('先用小技能攒奥义点', '二技能', '一技能', '普攻')
            return command

        if self.aim_at is not None:
            age = t-self.aim_at
            fired = self.cast_at >= self.aim_at
            if fired and (not s.ultimate_ready or t-self.cast_at < 1.1):
                if t-self.cast_at < 4.5:
                    return Command('奥义期间不追丢失的结界')
                self.aim_at = None
            elif age >= 12:
                self.aim_at = None
            elif s.wall is None or s.outside != side:
                if age < 7:
                    return walk('重新找到结界正面', side, 0, 870)
            else:
                if s.player and (s.wall-s.player[0])*side > 180:
                    return walk('向墙边补走到奥义范围', side, 0, 650)
                # 未知存活排时瞄两排中间。看见掉落后只打另一排。
                target = 390 if -1 in self.defeated else 292 if 1 in self.defeated else 343
                if s.player and abs(s.player[1]-target) > 14 and age < 6 and not fired:
                    dy = target-s.player[1]
                    return walk('对准剩余施术者', 0, _direction(dy), min(685, max(148, abs(dy)*8)))
                if s.ultimate_ready:
                    if self.facing != side or self.last_move <= self.aim_at:
                        return walk('朝施术者方向转身', side, 0, 385)
                    # 已看见动画也从当前帧开始等待，避免上一回按键被击飞打断后提前换排。
                    self.cast_at = t
                    if s.ultimate_casting:
                        return Command('地爆天星已经发动，等待结界变化')
                    return strike('对准墙外施术者使用奥义', '大招')
                if age < 6:
                    return Command('确认奥义点')

        first = not self.pain_rounds and t < 17 and not self.defeated
        retry = can_retry and self.aim_at is None and t-self.cast_at >= 5.5
        if (first or retry) and s.wall is not None and s.outside == side and s.bars and s.bars >= 10:
            self.pain_rounds += 1
            self.charge_at = t
            self.pursue_until = 0.
            self.opening = 3
            return walk('施术者仍在，向首领蓄力', -side, 0, 1390)
        return None

    def _poison(self, s, t):
        if s.drop:
            self.defeated.add(s.drop)
        # 固定施术者所在侧。奥义会暂时改变墙内外颜色，不用后续闪光翻转方向。
        if self.wall_side is None and s.wall is not None:
            self.wall_side = s.outside
        side = self.wall_side or -1
        if s.cue == 'venom' or len(self.defeated) == 2:
            # 剧毒结界与第一阶段的施术结界都有紫墙，但此时目标已经变为读条首领。
            self.dueling_boss = True
        if self.dueling_boss:
            if self.wall_since is not None:
                self.wall_since = None
                return walk('已清施术者，回到首领身边', -side, 0, 1240)
            return None
        if s.wall is not None or s.boss_bar or s.cue == 'wall':
            self.unsealed = True
        if not self.unsealed:
            if self.seal_step == 0:
                self.seal_step = 1
                return walk('向上对准封印', 0, -1, 730)
            if self.seal_step == 1:
                self.seal_step = 2
                return walk('向右进入封印', 1, 0, 1565)
            # 出生点的蓝色脚环也像封印。向右走过后才等触发白光，避免提前停在原地。
            if s.pool and 260 < s.pool[0] < 500 and not s.player and t-self.last_move < 2:
                return Command('等待封印生效')
            if s.pool and s.player:
                dx, dy = s.pool[0] - s.player[0], s.pool[1] - s.player[1]
                if abs(dy) > 40:
                    return walk('修正封印高度', 0, _direction(dy), min(660, abs(dy)*5))
                if abs(dx) > 48:
                    return walk('走到封印中心', _direction(dx), 0, min(920, abs(dx)*3))
            if t-self.last_move < 3.3:
                return Command('等待解封或首领出现')
            self.seal_step += 1
            return walk('沿封印路线重新寻找蓝圈', 1, (0, 1, 0, -1)[self.seal_step % 4], 610)
        if self.wall_side and t >= self.pursue_until and (s.pain_tendo or self.pain_rounds):
            action = self._pain_wall(s, t, side)
            if action is not None:
                return action
        if t < self.pursue_until:
            return None
        if self.pursue_until:
            self.pursue_until = 0.
            if s.wall is None and self.healing_at > self.progress_at:
                return walk('首领仍在回血，回到施术结界', side, 0, 1550)
            if s.wall_top and self.wall_side is not None:
                return walk('结界顶边仍在，回到施术者一侧', side, 0, 1540)
        if s.cue == 'wall' and s.wall is None and self.wall_since is None:
            return walk('解封后向左找结界边缘', -1, 0, 1050)
        if s.wall is not None:
            self.wall_misses = 0
            self.wall_seen = t
            if self.wall_since is None:
                self.wall_since = self.lane_at = t
                self.lane_step, self.lane = 0, -1
            # 被风吹回场内时，结界会从原来的一侧滑出画面。只在内外方向也吻合时追墙。
            self.wall_at_edge = s.outside == side and (s.wall-480)*side >= 275
            # 第一轮技能打残施术者后，留出第二轮冷却时间。换排后也要给剩下的目标完整的窗口。
            if t - self.wall_since >= 46 and (not self.defeated or t - self.lane_at >= 24):
                # 近战忍者够不到外侧时给首领留出完整的输出窗口，再复核结界。
                self.pursue_until = t + 24
                self.wall_since = None
                return walk('两排均已尝试，靠近首领打断回血', -side, 0, 1410)
            if self.lane in self.defeated or (not self.defeated and t - self.lane_at > 23):
                self.lane, self.lane_at, self.lane_step = -self.lane, t, 0
            outside = side
            target = 292 if self.lane == -1 else 393
            # 旋风和位移技能都可能把角色带回场内。只看朝向会隔着半个场地空打。
            if s.player and s.outside == outside and t-self.last_move > 2:
                gap = (s.wall-s.player[0])*outside
                if gap > 200:
                    return walk('被吹离结界，沿当前排靠回墙边', outside, 0, min(1430, (gap-80)*3))
            if self.lane_step < 3:
                self.lane_step += 1
                if s.player and abs(s.player[1]-target) > 14:
                    dy = target-s.player[1]
                    return walk('对准墙外施术者', 0, _direction(dy), min(760, max(145, abs(dy)*6+75)))
                if not s.player and self.lane_step == 1:
                    return walk('换到另一排施术者', 0, self.lane, 470)
            if s.player and (s.player[0] - s.wall)*outside > 35:
                dx = s.wall + outside*320 - s.player[0]
                if abs(dx) > 55:
                    outside = _direction(dx)
            if self.lane_step < 4 or self.facing != outside:
                self.lane_step = 4
                return walk('贴近结界并朝墙外转身', outside, 0, 420)
            if s.player and abs(s.player[1]-target) > 24 and t-self.last_move > 2:
                self.lane_step = 0
            # 被旋风击飞时可用替身脱离，站稳瞄准时不消耗替身。
            if s.substitute and t < self.under_attack_until and t - self.last_escape > 3:
                self.last_escape = t
                return strike('在结界边受击，替身后重新对准', '替身')
            if s.player and abs(s.player[1]-target) <= 24 and t-self.lane_at > 5:
                return strike('站稳后用范围技能追击墙外施术者', '大招', '二技能', '一技能', '普攻')
            return strike('隔墙打上排施术者' if self.lane == -1 else '隔墙打下排施术者',
                          '二技能', '一技能', '普攻')
        if self.wall_since is not None:
            self.wall_misses += 1
            if self.wall_misses < 3 or t - self.wall_seen < 2.4:
                return Command('复查结界是否解除')
            self.wall_since = None
            self.opening = 3
            if s.wall_top and self.wall_side is not None:
                return walk('结界顶边仍在，回到施术者一侧', side, 0, 1540)
            if self.wall_at_edge and not self.defeated:
                return walk('结界从画面边缘消失，沿原侧找回施术者', side, 0, 1540)
            return walk('未再见结界，回场找首领', -side, 0, 950)
        return None

    def _yin_yang(self, s, t):
        if s.cue in ('white', 'black') and self.color != s.cue:
            prepared = self.color_gap is not None or (not self.color and self.opening == 1)
            at_bottom = prepared and s.player and s.player[1] >= 435
            self.alignments = self.crossings = 0
            self.color, self.color_step, self.color_at = s.cue, 1 if at_bottom else 0, t
        if s.cue or t-self.cue_at >= 5:
            self.color_gap = None
        if not self.color:
            if t < 7:
                return Command('等待阴阳属性提示')
            return None
        side = 1 if self.color == 'white' else -1
        # 白圈中心约在 x=827，黑圈约在 x=133。替身会移到攻击者背后，可能横跨整个场地。
        offset = (s.player[0]-480)*side-347 if s.player else None
        near_circle = s.cue == self.color and offset is not None and offset >= -90
        # 横穿途中尽早解控。已经到圈边或圈下方时，只有残血或重击才值得冒折返风险。
        crossing = self.color_step < 6 or self.color_gap is not None
        threshold = 3 if crossing else 5
        if near_circle and s.hp is not None and s.hp > 35:
            threshold = 10
        if (s.substitute and s.hp is not None and self.last_hp is not None
                and self.last_hp - s.hp >= threshold and t - self.last_escape > 3):
            self.last_escape = self.last_dodge = t
            return strike('阴阳受击，先替身脱身再找圈', '替身')
        # 首轮换色前横幅会消失约四秒，此时追怪容易被困在中路。先下移避开冲刺，
        # 新颜色仍须实际看见，单帧漏读不走位，长时间没有提示也不无限等待。
        if not s.cue and self.cue_at >= 55 and t-self.cue_at < 5:
            if self.color_gap is None:
                self.color_gap = t
                return Command('复查阴阳换色提示')
            if self.last_move < self.color_gap and (not s.player or s.player[1] < 435):
                return walk('换色前先到下沿，保留技能', 0, 1, 980)
            return Command('等待新属性，确认后再横穿')

        # 刚替身时落点还会变。只改变原定的横移方向，沿用回圈次数和落地复查。
        def cross(reason, duration):
            if (s.yin_guard and s.cue == self.color == 'black' and offset is not None
                    and offset < -190 and t-self.last_escape > .45 and t-self.progress_at > 4):
                return walk('看见回血忍偶挡路，向左下绕行', -1, 1, min(1550, -offset*3+590))
            return walk(reason, side, 0, duration)

        if self.color_step == 0:
            self.color_step = 1
            return walk('绕开中间陷阱，先到下沿', 0, 1, 720)
        # 击飞能把上移完全打断。圈外侧的下角没有敌人、血条也没动时，
        # 给一次起身后的校正机会，之后重新看脚环再往圈心走。
        pinned = (near_circle and self.alignments == 4 and offset > 50 and not s.enemy
                  and t-self.last_move > 2.5 and s.bar_percent is not None and self.bar_percent is not None)
        retry_up = (near_circle and s.player[1] >= 480 and s.bars and t-self.last_move > 2
                    and (self.alignments < 4 or pinned))
        # 连招会把人一路带到反色圈。确认血条停住且附近没有目标时，早于场外箭头回圈。
        # 替身落地后，若首领已经回血，看到自己在错误半场就按远离属性圈处理。
        displaced = .45 < t-self.last_escape <= 2 and self.healing_at > self.last_escape
        opposite = (offset is not None and offset < (-347 if displaced else -600) and not s.enemy
                    and s.bars and s.bar_percent is not None and self.bar_percent is not None)
        if (self.color_step == 6 and s.cue == self.color and offset is not None and (offset < -110 or retry_up)
                and t - max(self.color_at, self.progress_at) > (3 if opposite else 6)):
            # 首领血条刚发生大幅变化时多看一帧，避免平滑读数尚未更新就打断连招。
            if self.bars and s.bars and (s.bars < self.bars or (
                    s.bars == self.bars and s.bar_percent is not None and self.bar_percent is not None
                    and s.bar_percent < self.bar_percent-10)):
                return strike('刚打中首领，复查掉血再决定是否回圈')
            # 被击到下沿时脚环可能在试探阶段才重新露出。
            if retry_up:
                duration = min(1260, (s.player[1]-390)*9)
                if pinned:
                    self.alignments = 5
                    self.color_step = 5
                    return walk('仍困在场角，起身后重新对准属性圈', 0, -1, duration)
                self.alignments = 4
                return walk('被击退到属性圈下方，补走回圈', 0, -1, duration)
            self.color_at, self.color_step = t, 4
            self.alignments = self.crossings = 0
            return cross('被打离属性圈且伤害停滞，沿原侧回圈', min(1450, -offset*3+90))
        if self.color_step < 4 and offset is not None and offset >= -49:
            self.color_step = 4
        if self.color_step in (1, 2):
            self.color_step += 1
            # 换到黑圈时，替身或前一段横移可能已落在圈旁。贴着下沿按剩余距离走，避免撞到左墙。
            if s.cue == 'black' and offset is not None and offset >= -230 and s.player[1] >= 435:
                return walk('沿下沿短走至黑圈下方', side, 0, -offset*3+90)
            return cross('右下找白圈' if side == 1 else '左下找黑圈', 1630)
        if self.color_step == 3:
            self.color_step = 4
            if offset is not None and offset < -49:
                return cross('途中被打断，继续贴近属性圈', min(1370, -offset*3+90))
            # 开局替身落回左下角时，第二段只走到右下按键后。此时还没有越过白圈。
            if (not s.player and s.cue == 'white' and t < 9 and t-self.last_escape < 3.5
                    and t-self.position_at < 2.8 and self.last_position[0] < 380 and self.last_position[1] >= 435):
                return walk('替身后沿下方补走到白圈', 1, 0, 960)
        if self.color_step == 4:
            # 替身落地时脚环可能还在圈的斜下方。先横走到圈下，再上移，避免被中路的回血忍偶挡住。
            escaped = .45 < t-self.last_escape < 2.8 and s.cue == self.color
            # 第二段绕到忍偶下方后可能只走完了纵向距离。此时沿下沿补走一次，避免上移撞回忍偶。
            crossed_at, _ = self.last_crossing
            below = (s.cue == self.color and s.player and s.player[1] >= 460
                     and self.last_escape <= crossed_at == self.last_move and t-crossed_at < 2.8)
            displaced = (self.crossings == 2 and self.color_at <= crossed_at and t-self.progress_at > 6
                         and offset is not None and offset < -190
                         and (below or (crossed_at < self.last_escape and escaped and not s.substitute)))
            if offset is not None and (self.crossings < 2 or displaced):
                y = s.player[1]
                # 脚环被挡时前两段可能都没走到位。换色后长时间没有伤害，先横走一次再向上进圈。
                short = (s.cue == 'black' and y >= 460 and offset < -90 and self.crossings == 0
                         and t-self.progress_at > 6)
                if y >= 435 and (offset < -190 or short or (escaped and y >= 470 and offset < -110)):
                    self.crossings += 1
                    self.alignments = 0
                    return walk('沿下沿继续穿过忍偶，再对准属性圈', side, 0, min(1500, -offset*3+90))
                if escaped and offset < -190 and 390 <= y < 435:
                    self.crossings += 1
                    self.alignments = 0
                    return walk('替身后沿斜下方绕过忍偶', side, 1, min(1500, -offset*3+410))
            # 技能键遮挡时前两次可能只是在试走。确认已到目标侧、仍在圈下方，
            # 再给一次看得见脚环的校正机会，避免直接横移后在圈外空打。
            below_circle = offset is not None and offset >= -50 and s.player[1] >= 450
            if self.alignments < (4 if below_circle else 3):
                self.alignments += 1
                if s.player:
                    dy = 390 - s.player[1]
                    if below_circle:
                        return walk('从下沿对准属性圈高度', 0, -1, min(1260, abs(dy)*9))
                    if abs(dy) > 24:
                        return walk('按脚底位置对准属性圈', 0, _direction(dy), min(915, abs(dy)*6+75))
                elif self.alignments == 1:
                    # 横穿黑圈下方，血条可能挡住脚环。刚从场底横走只需补一小步，再看落点。
                    if (s.cue == self.color == 'black' and self.last_move_horizontal
                            and self.last_escape < self.position_at == self.last_move
                            and t-self.position_at < 2 and self.last_position[1] >= 500):
                        return walk('刚在下沿横穿，短走后复查', 0, 1, 270)
                    return walk('技能遮挡，先贴住下沿', 0, 1, 1080)
                elif self.alignments == 2:
                    return walk('从下沿回到属性圈', 0, -1, 495)
            self.color_step = 5
        if self.color_step == 5:
            if offset is not None and offset < -40 and self.crossings < 2:
                self.crossings += 1
                self.color_step = 4
                at, gap = self.last_crossing
                self.last_crossing = (t, offset)
                # 横走后仍在反色圈一侧、前面又有同排忍偶时，第一次补走就绕开。
                # 刚替身时落点还会变，没看清时仍等横移确实受阻。
                blocked = (self.crossings == 1 and self.last_escape <= self.color_at and 1 < t-self.color_at < 3
                           and s.cue == self.color and offset < -410 and t-self.progress_at > 4 and s.enemy
                           and 35 < (s.enemy[0]-s.player[0])*side < 300 and abs(s.enemy[1]-s.player[1]) < 60)
                stuck = (self.crossings == 2 and self.color_at <= at and t-at < 3 and abs(gap-offset) < 45
                         and offset < -175 and t-self.progress_at > 6)
                if 325 <= s.player[1] < 435 and (blocked or stuck):
                    if stuck:
                        self.alignments = 0
                    return walk('回圈受阻，从下方绕过忍偶', side, 1, min(1550, -offset*3+590))
                return cross('按实际位置补足到属性圈的距离', min(1400, -offset*3+90))
            self.color_step = 6
            self.opening = 3
            if self.alignments == 5 and offset is None:
                return strike('场角起身后脚环被挡，先原地攻击')
            # 刚从黑圈右下方直走上来，摇杆和忍偶可能把脚环挡住。还没有越过圈心，别再向右折返。
            if (offset is None and s.cue == self.color == 'black' and self.alignments == 3
                    and self.position_at == self.last_move > self.last_escape and not self.last_move_horizontal
                    and t-self.position_at < 1.6 and t-self.progress_at > 6
                    and self.last_position[1] >= 450 and 183 <= self.last_position[0] <= 330):
                return walk('上移后脚环被挡，继续向左进黑圈', -1, 0, min(540, (self.last_position[0]-133)*3+90))
            if (offset is None and t-self.position_at < 2.4
                    and (self.last_position[0]-480)*side < 150):
                return strike('上次还没到属性圈，先清理围攻再确认位置')
            # 首次从场边回走时还没有受到围攻，按正常速度走。走满 370 毫秒会越过圈心。
            if t < 10 and s.cue == self.color and offset is not None and offset >= 75:
                return walk('开场向内短走至属性圈中心', -side, 0, offset*2+22)
            if offset is None or offset > 35:
                return walk('向场内走到属性圈中心', -side, 0, 285 if offset is None else min(370, offset*3+90))
            return strike('尝试从围攻中脱身' if offset < -40 else '已站到属性圈内，试探伤害',
                          '二技能', '一技能', '普攻')
        if t - self.color_at < 11 and self.progress_at <= self.color_at:
            # 横穿时按键遮住脚环，恢复可见时已经越过圈心。还朝场外且一直没打中时，向内转一次。
            if (s.cue == self.color and offset is not None and offset >= 85 and abs(s.player[1]-390) < 48
                    and self.facing == side and self.color_at <= self.last_move == self.last_crossing[0]
                    and 1 < t-self.last_move < 5 and t-self.progress_at > 6):
                return walk('横穿越过属性圈，回头朝场内打', -side, 0, offset*2+22)
            # 连续被击退会反复重置试探时间。已看到血条且落在目标圈旁时不再一直扣着奥义。
            if s.bars and offset is not None and abs(offset) < 100 and abs(s.player[1]-390) < 50:
                return strike('已贴近属性圈，用范围技能清理围攻的忍偶', '大招', '二技能', '一技能', '普攻')
            return strike('在属性圈边缘试探', '二技能', '一技能', '普攻')
        if s.cue == self.color and t - max(self.color_at, self.progress_at) > 16:
            self.color_at, self.color_step = t, 0
            self.alignments = self.crossings = 0
            return Command('未见首领掉血，再次核对属性')
        if (s.cue == self.color and offset is not None and -145 < offset < 105
                and abs(s.player[1]-390) <= 45 and self.progress_at > self.healing_at
                and t-self.progress_at < 5):
            return strike('圈边仍能打中，先清理围攻的忍偶')
        return None

    def _tendo_at_rock_spawn(self, s, t):
        if self.rock_tendo_reads < 2 or not s.enemy or not self.last_position or t-self.position_at >= 1:
            return False
        x, y = self.last_position
        return 650 <= s.enemy[0]-x <= 700 and abs(s.enemy[1]-y) <= 35

    def _sand_at_statues(self, s, t):
        # 砂瀑要在石像出土前起手。只认刚落地的脚环，贴身时别再走过首领。
        first = self.sand_waves == 1
        # 击飞中发出的转向可能被打断。奥义起手前看落地后的镜头，仍然背对石像就补转一次。
        if (first and s.ultimate_ready and s.player and s.enemy
                and 20.8 <= t < 21.18 and t-self.last_move > 1.2):
            x, y = s.player
            dx = s.enemy[0]-x
            if 72 < abs(dx) <= 235 and abs(s.enemy[1]-y) <= 55 and (x-480)*_direction(dx) > 140:
                return walk('落地后重新转向石像', _direction(dx), 0, 175)
        since = t-self.stone_prompt_at
        if (not s.ultimate_ready or not s.enemy or not self.bars or self.sand_waves not in (1, 2, 3)
                or self.bars < (6 if first else 3) or not 1.45 < since < 3.6):
            return None
        player = s.player
        if not player:
            if (not first or s.arrow or not s.hp or not self.last_position
                    or self.position_at <= self.last_move or t-self.position_at >= .7):
                return None
            player = self.last_position
        x, y = player
        dx, dy = (s.enemy[0]-x)*self.facing, abs(s.enemy[1]-y)
        if (not 358 < y < 510 or not -55 <= dx <= 235 or dy > 55
                or (not s.player and (dx > 88 or dy > 36))):
            return None
        if first and not 21.18 <= t < 22.31:
            if 20.1 <= t < 21.18 and s.player and dx <= 72 and dy <= 45:
                return Command('贴身等待石像，不再转身')
            return None
        if since <= 1.7 or (not first and since > 3.2) or t-self.last_move < .65:
            return None
        return strike('我爱罗提前引砂覆盖出土石像' if first else '我爱罗引砂覆盖后续石像', '大招')

    def _save_sand(self, t):
        # 第四点往往在九管见底时亮起，首领血条还要几帧才更新。
        # 按这次充满的时刻补留六秒。停伤时只等血条刷新，不能反复续期。
        charged = t-self.sand_charge_at
        if (self.sand_waves == 1 and self.sand_until and charged < 6
                and (self.bars in (7, 8) or (self.bars == 9 and self.bar_percent is not None and self.bar_percent <= 25))
                and (t-self.progress_at < 5 or charged < .75)):
            return True
        # 升到四点的同一帧可能已经按下奥义，提前一管开始留。超时、停伤或快收尾时放开。
        if (self.sand_waves not in (1, 2) or not self.bars or t-self.stone_prompt_at < 7
                or t-self.stone_seen <= 2.5 or self.progress_at <= max(self.stone_seen, self.stone_prompt_at)
                or t-self.progress_at >= 5):
            return False
        # 首轮石像耗时较长时，首领重新掉到十管就可能有奥义。
        # 先留给第二轮，九管再开始计时。
        slow_first = self.sand_waves == 1 and self.stone_seen-self.stone_started >= 9
        if slow_first and self.bars == 10 and t-self.stone_started < 33:
            return True
        goal = 8 if self.sand_waves == 1 else 4
        # 第二轮破招后可能一次打掉半管。第六管剩约一半就留点，避免下一帧抢放奥义。
        early = (self.sand_waves == 2 and self.bars == 6
                 and self.bar_percent is not None and self.bar_percent <= 55)
        if not self.sand_until and (early or goal <= self.bars <= goal+1):
            self.sand_until = t + (14 if early else 11)
        # 第二次召唤多在第八管末段。首轮拖得久时，提前到还剩四分之三管就能续等。
        near_spawn = (self.sand_waves == 1 and self.bars == 8
                      and self.bar_percent is not None and self.bar_percent <= (75 if slow_first else 50))
        # 刚打到第八管时，游戏可能在第四点亮起前就接收了连招里的奥义。
        if (self.sand_waves == 1 and self.bars == 8 and self.sand_charge_at < 0
                and t-self.progress_at < 2 and t < self.sand_until+2):
            return True
        return self.bars >= goal-1 and t < self.sand_until + (7 if near_spawn else 0)

    def _rock_opening(self, cmd, t):
        # 专门对准出土时机的单独奥义已经通过站位检查，不再按开局连招过滤。
        if not self.bars or t < 5 or (self.sand_waves and cmd.keys == ('大招',)):
            return cmd
        if t >= 12.5 and self.bars >= 9:
            self.reserve_ultimate = True
        slow = self.bars >= (6 if self.reserve_ultimate else 9)
        if self.rock_tendo_reads >= 2:
            # 天道的奥义动画很长，石像刚出现时放容易让真身跑出范围。
            # 先用奥义打首领。约第 18 秒一技能恢复时别抢放，出土后再抓。
            if t < 15 and slow and '大招' in cmd.keys:
                return strike('天道开场先用奥义打首领', '大招', '二技能', '一技能', '普攻')
            if 16.55 <= t < 24.5 and self.bars >= 6 and '一技能' in cmd.keys:
                return strike('天道保留一技能打首轮石像', '二技能', '普攻')
        # 首轮伤害不足时，降到八管仍留奥义。只剩五管或石像迟迟未出现就放开。
        if slow and '大招' in cmd.keys:
            return strike('落岩首轮先留奥义给石像', '二技能', '一技能', '普攻')
        return cmd

    def _turned_to_stone(self):
        return self.stone_turn is not None and self.stone_turn[0] == self.last_move == self.rock_at

    def _follow_stone(self, candidates, player, t):
        """短时间内按前两帧估计交叉方向。走位后镜头会移动，不能沿用旧速度。"""
        age = t - self.rock_at
        anchor = self.rock_target if age < 2.8 else None
        x, y = anchor or player or (480, 390)
        # 雷电相邻两帧常只差 0.16 秒。首个受击闪白也要保留目标，不能转追仍可见的分身。
        tracking = anchor is not None and 0 < age < STONE_FLASH_SECONDS and self.last_move < self.rock_at
        if tracking:
            vx, vy = self.rock_velocity
            x += vx * min(age, .65)
            y += vy * min(age, .65)

        def distance(point):
            return abs(point[0]-x) + 2*abs(point[1]-y)

        target = min(candidates, key=distance)
        self.rock_velocity = (0., 0.)
        announced = self.stone_seen < self.stone_prompt_at and t-self.stone_prompt_at < 6
        # 后续波次可能没有横幅。仅在出土首帧且刚看见过变身前的首领时沿用它的位置。
        unannounced = self.stone_waves >= 2 and self.stone_seen < self.stone_started and tracking
        if (anchor and (announced or unannounced)
                and self.last_move < self.rock_at and abs(target[1]-y) < 25):
            # 刚出土的三座石像相隔约 270 像素。中间一座被人物挡住时，
            # 从可见的分身倒推落点。只在第一帧用，之后石像会交叉移动。
            dx = target[0]-x
            if 170 < abs(dx) < 370:
                target = target[0]-270*_direction(dx), target[1]
                self.estimated_stone_at = t
        # 真身被击中到破碎前，画面里可能只剩下同一排、相隔约 270 像素的分身。
        # 出土首帧之后又见过目标，且出招后没走动，才多等这一下。
        seen = self.rock_at > self.estimated_stone_at
        if (seen and self.last_move < self.rock_at <= self.last_attack and self.stone_started < self.rock_at
                and t-self.stone_started < 2.1 and abs(target[1]-y) < 25 and 220 < abs(target[0]-x) < 325):
            return None
        # 出土后转身补招，真身也会闪白。只短暂保留直接识别的石像，不锁定推算位置。
        just_hit = (seen and self._turned_to_stone() and self.rock_at < self.last_attack
                    and t - self.stone_started < STONE_FLASH_SECONDS)
        if ((just_hit or tracking and self.last_attack >= self.rock_at)
                and (distance(target) > 220 or (age < .45 and abs(target[0]-x) > 180))):
            # 石像受击时会闪白。先原地补一招，不立刻追两边的分身，也不刷新旧位置的时限。
            return None
        # 不能把推算点和实际位置的偏差当作速度。直接看见的两帧仍可用于跟踪交叉。
        if tracking and seen and distance(target) < 180:
            dx, dy = target[0]-anchor[0], target[1]-anchor[1]
            self.rock_velocity = (dx / max(age, .5), dy / max(age, .5))
        self.rock_target, self.rock_at = target, t
        return target

    def _chase_stone(self, s, player, dx, dy, t):
        hidden = not s.statues
        vertical = abs(dy) > 55
        horizontal = hidden or abs(dx) > (195 if vertical else 230)
        if horizontal:
            # 镜头会跟人转，比较走位前后人和石像的相对距离。三像还在换位时先跟住真身。
            at, gap = self.stone_chase
            stalled = at == self.last_move and t-at < 2.6 and gap*dx > 0 and abs(dx) > abs(gap)-50
            # 石像被挡住时只有旧坐标。连续两次都看不到、估计仍在远处才改道。
            if hidden:
                stalled = stalled and self.stone_seen < at and abs(dx) > 295
            if (stalled and s.player and t-self.last_detour > 3
                    and t-self.stone_prompt_at > 8 and len(s.statues) < 3):
                if s.scroll and abs(dx) > 295 and t-self.last_scroll > 3:
                    return strike('追远处石像受阻，先开霸体再绕行', '特殊秘卷')
                self.last_detour = t
                row = _direction(dy) if vertical else (1 if player[1] < 380 else -1)
                return walk('追石像未能靠近，斜走绕开石柱', _direction(dx), row, 960)
            self.stone_chase = (t, dx)
        if hidden:
            return walk('石像被遮挡，沿最后位置靠近', _direction(dx), 0, 650)
        if vertical:
            # 石像在身后时，单纯换行会把它留在镜头外。脚环可见且石像没有迎面靠近才同时转身。
            turn = s.player and dx*self.facing < -125 and dx*self.rock_velocity[0] >= 0
            return walk('对准石像所在行', _direction(dx) if horizontal or turn else 0,
                        _direction(dy), min(700, 6*abs(dy)))
        if horizontal:
            return walk('缩短与石像的距离', _direction(dx), 0, min(1500, 3*(abs(dx)-100)))
        if abs(dx) > 45 and _direction(dx) != self.facing:
            # 转身后镜头还会平移。脚环从出土前一秒就被遮住时，不凭旧坐标掉头，先朝原方向出招。
            if self.stone_started-self.position_at > 1 and t-self.last_move < 2.6:
                return None
            # 出土后刚换过朝向，镜头平移会把石像带到旧脚环的另一侧。脚环重现前先补招。
            if (self.position_at <= self.last_move and self.stone_started <= self.last_move
                    and t-self.stone_started < 1.9):
                return None
            self.stone_turn = (t, dx, self.rock_target) if s.player else None
            return walk('转向石像', _direction(dx), 0, 175)
        # 转身可能被石柱击飞打断。石像未换位而脚环反向远离时，只补走一次。
        if self.stone_turn and s.player:
            at, gap, target = self.stone_turn
            if (t-at < 3.5 and t-self.last_move > .75 and dx*gap > 0
                    and abs(dx) >= max(95, abs(gap)+25)
                    and abs(self.rock_target[0]-target[0]) < 55 and abs(self.rock_target[1]-target[1]) < 45):
                self.stone_turn = None
                return walk('转身后反而远离石像，向石像补走一步', _direction(dx), 0, min(530, abs(dx)*3))
        return None

    def _can_escape_meteors(self, s, t, *, start=14):
        return s.substitute and not s.enemy and start <= t-self.stone_started < 24 and t-self.progress_at > 5

    def _statues(self, s, t):
        player = s.player or (self.last_position if t-self.position_at < 1.6 else None)
        can_move = t-self.last_move > 1.8 or self.last_attack > self.last_move
        if not s.statues and self.stone_seen < self.stone_prompt_at and t-self.stone_prompt_at < 6:
            if self.sand_waves:
                cast = self._sand_at_statues(s, t)
                if cast:
                    return cast
            # 横幅或双手蓝光比石像早约四秒，蓝光消失到石像现身之间也要留招。
            # 召唤前的纵向躲避常被击飞打断。落地后同排的远端首领可能只露一帧，趁还能看清就追。
            if (not can_move and s.player and s.enemy and self.last_move == self.last_dodge < self.stone_prompt_at
                    and abs(s.enemy[0]-s.player[0]) > 325 and abs(s.enemy[1]-s.player[1]) <= 55):
                can_move = True
            if player and s.enemy and can_move:
                dx, dy = s.enemy[0]-player[0], s.enemy[1]-player[1]
                if abs(dy) > 55 and player[1] >= 300:
                    return walk('提前对准石像所在行', _direction(dx) if abs(dx) > 195 else 0,
                                _direction(dy), min(700, 6*abs(dy)))
                if abs(dx) > 235:
                    # 天道首轮落地后距真身常有三四百像素。留出约 80 像素出招，
                    # 别在击飞中沿用旧坐标长走，也别走过石像换位的时机。
                    if self.rock_tendo_reads >= 2 and self.stone_seen < 0 and s.player and 20.1 < t < 22.2:
                        duration = min(1120, round(3.5*(abs(dx)-80)))
                        return walk('按落地距离贴近首座石像', _direction(dx), 0, duration)
                    # 替身键会短暂挡住脚环。只沿用击飞落地且走位之后的位置。
                    recent = (t-self.position_at < .4
                              and self.position_at > max(self.last_move, self.stone_prompt_at+1))
                    if self.stone_waves and (s.player or recent) and abs(dx) > 325:
                        return _approach('贴近后续远端石像再抓', dx)
                    return walk('预先靠近即将变身的石像', _direction(dx), 0, 500)
                if dx*self.facing < -55:
                    return walk('提前转向即将变身的石像', _direction(dx), 0, 175)
                # 击飞时发出的转向可能无效。落地后镜头会在面朝的一侧留出空地。
                # 面具可能在提示后约 1.7 秒消失。落地后趁还能看清方向补转，
                # 时间窗不超过两次移动的间隔，避免同一轮反复转身。
                if (s.player and 1.6 < t-self.stone_prompt_at < 3.4 and t-self.last_move > 1.8
                        and abs(dx) > 50 and (player[0]-480)*_direction(dx) > 140):
                    return walk('落地后重新转向石像', _direction(dx), 0, 175)
            # 火焰会连续遮住脚环。等击飞落地，只向仍能看见的远端首领走一次。
            if (not player and s.enemy and 1.2 < t-self.stone_prompt_at < 4
                    and self.last_move < self.stone_prompt_at and 330 <= s.enemy[1] <= 510
                    and abs(s.enemy[0]-480) > 310):
                # 我爱罗首轮被击倒时脚环会消失两秒。上次已在奥义范围内就先等落地，
                # 不盲走穿过首领。旧位置只用来等待，施放仍要复核脚环。
                if (self.sand_waves == 1 and s.ultimate_ready and not s.arrow and self.last_position
                        and t < 22.31 and max(self.last_move, self.last_escape) < self.position_at
                        and t-self.position_at < 3.2):
                    x, y = self.last_position
                    if 0 <= (s.enemy[0]-x)*self.facing <= 235 and abs(s.enemy[1]-y) <= 55:
                        return Command('等待我爱罗起身，再确认石像位置')
                return walk('脚环被遮挡，在石像出现前靠近远端首领', _direction(s.enemy[0]-480), 0, 920)
            if (not s.enemy and s.player and s.arrow and self.arrow == s.arrow
                    and self.last_move < self.stone_prompt_at and 1 < t-self.stone_prompt_at < 3.3
                    and (s.player[0]-480)*s.arrow < -190):
                return walk('石像出土前沿连续箭头提前追近', s.arrow, 0, 1250)
            return Command('保留范围技能，等待石像现身')
        if not s.statues and s.cue != 'statues' and (s.enemy or t-self.stone_seen >= 3.5):
            return None
        # 石像已经出画时，沿旧位置长走会漏掉头两次陨石。等短招后复查受击白条。
        if (not s.statues and self._can_escape_meteors(s, t) and t-self.stone_seen > .5
                and 16.5 <= t-self.stone_started < 20.5 and t-self.last_escape > 1.25
                and (s.cue == 'statues' or 21 <= t-self.stone_prompt_at < 24)):
            return strike('陨石将落，原地短打复查血条', '二技能', '一技能', '普攻')
        if s.statues:
            # 确认过召唤提示的石像会离开画面十多秒。若还没打回首领，别重置陨石计时。
            same_wave = (0 <= self.stone_started-self.stone_prompt_at < 6
                         and t-self.stone_started < 24 and self.progress_at <= self.stone_seen)
            if t-self.stone_seen > 9 and not same_wave:
                self.stone_waves += 1
                self.stone_started = t
                # 第二轮有时只差零点几秒转好。先按抓取，别让普攻或二技能占住出招时间。
                if self.stone_waves == 2 and self.rock_tendo_reads >= 2 and s.first_skill_soon:
                    self.rock_pull_until = t + .75
            target = self._follow_stone(s.statues, player, t)
            self.stone_seen = t
            if target is None:
                return strike('目标短暂消失，保持朝向补招', '二技能', '一技能', '普攻')
            if player and can_move:
                dx, dy = target[0]-player[0], target[1]-player[1]
                approach = self._chase_stone(s, player, dx, dy, t)
                if approach:
                    # 陨石快落地时石像可能还在。长走期间无法按替身，只走一步就复查血条。
                    if (approach.move and approach.move[2] > 300 and t-self.stone_started < 20.5
                            and self._can_escape_meteors(s, t, start=16.5)):
                        return walk('陨石将落，短走一步复查血条', *approach.move[:2], 160)
                    return approach
            if not player or (abs(target[0]-player[0]) <= 230 and abs(target[1]-player[1]) <= 55):
                if self.stone_waves >= 2:
                    # 出土后很快换位。只有确认天道时才用小技能抓真身。
                    tendo = self.rock_tendo_reads >= 2
                    if tendo and t-self.stone_started < 1.9:
                        return strike('后续石像出土先用小技能抓取', '二技能', '一技能', '普攻')
                    # 后段一轮陨石可能打掉六成血。低血量时也给替身留点，继续用小技能破招。
                    low_health = self.last_hp is not None and self.last_hp <= 60
                    # 天道的奥义动画容易拖到陨石落下。残血时提前两秒留点，照常用小技能抓石像。
                    start = 12 if tendo and low_health and self.last_hp <= 40 else 14
                    if (tendo or low_health) and self._can_escape_meteors(s, t, start=start):
                        return strike('陨石将落，给替身留奥义点', '二技能', '一技能', '普攻')
                return strike('石像现身，用奥义和范围技能破招', '大招', '二技能', '一技能', '普攻')
        elif (not player and self.last_move < self.rock_at <= self.last_attack
              and self.rock_at <= self.stone_seen
              and (t-self.rock_at < STONE_FLASH_SECONDS
                   or (t-self.stone_started < 2.5 and t-self.stone_seen < 1.2))):
            # 真身闪白后有时只看得见分身。出土后短暂补招，别在砂浪或引力特效中盲走。
            return strike('脚环和石像同时被挡住，保持朝向补招', '二技能', '一技能', '普攻')
        elif player and can_move and t-self.stone_seen < 3.5 and self.rock_target:
            dx = self.rock_target[0] - player[0]
            if abs(dx) > 200:
                # 石像破碎后，首领可能在镜头的另一侧重现。两帧箭头都指向反面时，
                # 不再按石像的旧坐标绕路。刚闪白或正在挨陨石时仍保留原来的处理。
                if (s.player and not s.cue and s.arrow and self.arrow == s.arrow and dx*s.arrow < 0
                        and t-self.stone_seen >= 1.5 and t-self.last_move > 1 and t-self.progress_at > 6
                        and t >= self.under_attack_until and s.hp is not None and s.hp >= max(self.health)):
                    return self._follow_arrow(s, t)
                return self._chase_stone(s, player, dx, 0, t)
        elif t-self.last_move > 3.5:
            # 石像碎掉后横幅可能还在。已经看见首领时，别按旧的搜索方向离开它。
            if s.enemy and not player and t-self.stone_seen < 2:
                return strike('石像旁重新看见首领，短打复查位置', '二技能', '一技能', '普攻')
            return walk('石像暂时不可见，回到场内', self._inward(player), 0, 650)
        return strike('用范围技能覆盖相邻石像', '二技能', '一技能', '普攻')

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
        if self.sand_waves and self._save_sand(t):
            return strike('我爱罗保留奥义等待后续石像', '一技能', '二技能', '普攻')
        if self.rock_tendo_reads < 2 or not self.bars:
            return strike(reason)
        # 首轮拖到陨石后只剩半血时，首领重现到第二波出土常不足一次抓取冷却。
        # 只在这段空隙留招，石像迟迟没来或首领快倒下就恢复输出。
        if (self.stone_waves == 1 and self.stone_seen-self.stone_started >= 9
                and 20 <= t-self.stone_started < 33 and self.bars >= 4
                and self.last_hp is not None and self.last_hp <= 50):
            return strike('陨石后血量偏低，留一技能打第二轮', '二技能', '大招', '普攻')
        # 天道在第二轮破招后一技能往往已恢复。留给下一轮，
        # 但打不动首领、快收尾或石像还没破时都正常出招。
        if self.stone_waves == 2 and 3 <= self.bars <= 6 and self.progress_at > self.stone_seen:
            # 刚追上被击飞的首领，换管前常有短暂空档。临近召唤时多留两秒，免得出土时还在冷却。
            near_wave = self.bars in (4, 5) or (self.bars == 6 and self.bar_percent is not None
                                                and self.bar_percent <= 50)
            window = 8
            if near_wave and t-self.last_enemy < 1.5:
                # 残血时很难扛过下一轮陨石。刚追上首领再给普攻两秒，避免石像出现前交掉抓取。
                low = self.last_hp is not None and self.last_hp <= 40
                window = 12 if low and t-self.last_move < 3 else 10
            if t-self.progress_at < window:
                return strike('天道留一技能打后段石像', '二技能', '大招', '普攻')
        return strike(reason)

    def _duel(self, s, t):
        if self.realm == '落岩秘境' and self.opening < 2:
            self.opening += 1
            if self.opening == 1:
                return walk('落岩开场对齐下排', 0, 1, 240)
            # 下移后复查双方间距，仍在出生点附近才合并两次横移。
            if self._tendo_at_rock_spawn(s, t):
                return walk('天道开场直接靠近首领', 1, 0, 1690)
            return walk('落岩开场靠近首领', 1, 0, 1370)
        if self.opening == 0:
            self.opening = 1
            if self.realm in ('雷霆秘境', '烈炎秘境', '水牢秘境') and not s.enemy:
                return walk('开场接近首领', 1, 0, 930)
        if self.progress_at > self.healing_at and t - self.progress_at < 2.2:
            return self._boss_strike('首领持续掉血，保持当前位置', t)
        if (s.arrow and self.arrow == s.arrow and t - self.last_enemy > 1.5
                and t - self.last_move > 2.5 and t - self.progress_at > 3):
            return self._follow_arrow(s, t)
        if (self.realm == '落岩秘境' and s.enemy and t - self.progress_at > 6
                and t - self.last_detour > 3 and t - self.last_move > 1 and abs(s.enemy[0]-480) > 245):
            # 对准首领的短步也会卡在石柱上，不能用短步反复重置绕路的等待时间。
            player = s.player or (self.last_position if t-self.position_at < 2 else None)
            if not player or abs(s.enemy[0]-player[0]) > 380:
                self.last_detour = t
                dy = -1 if player and player[1] >= 370 else 0
                return walk('落岩长时间没打中，绕过石柱追到远端', _direction(s.enemy[0]-480), dy, 1520)
        # 捡霸体时首领可能在背后重现。等满一秒再转身，会先向错误方向放掉奥义。
        if (self.realm == '落岩秘境' and s.player and s.enemy and self.last_pickup == self.last_move
                and .5 < t-self.last_move <= 1 and t-self.progress_at > 4):
            dx = s.enemy[0] - s.player[0]
            if dx*self.facing < -300 and abs(s.player[1]-s.enemy[1]) < 50:
                return _approach('捡霸体后首领在身后，先回头再出招', dx)
        # 首领被击出画面后，等打出的伤害结算完，再沿刚才看清的同排红圈追一步。
        if self.realm == '雷霆秘境' and s.player and not (s.enemy or s.arrow or s.cue or s.danger):
            at, x, y = self.edge_boss
            if (x in (0, 959) and at == self.last_enemy and t-at < 1 and t-self.last_move > 1
                    and at > max(self.progress_at, self.last_move, self.last_escape)
                    and t >= self.under_attack_until and t-self.last_lightning_lane[0] > 2.2
                    and abs(s.player[1]-y) <= 49 and abs(x-s.player[0]) > 205):
                return walk('沿刚离屏的同排红圈追雷霆首领', _direction(x-480), 0, 760)
        if s.player and s.enemy and t - self.last_move > 1:
            dx, dy = s.enemy[0] - s.player[0], s.enemy[1] - s.player[1]
            # 远端首领仍在下排时，斜走可能再次撞上同一根石柱。先离开上排再横向追。
            if (self.realm == '落岩秘境' and t-self.progress_at > 8 and t-self.last_detour < 3
                    and self.last_move == self.last_detour and abs(dx) > 410 and dy > 70 and s.player[1] < 370):
                return walk('绕石柱后仍在上排，先下移到首领所在行', 0, 1, min(1080, dy*9))
            if (self.realm == '落岩秘境' and t-self.progress_at > 6 and abs(dx) > 145 and 20 < abs(dy) < 50):
                return walk('绕开挡路石柱，斜向靠近首领', _direction(dx), _direction(dy), 630)
            if abs(dy) > 49:
                if self.realm == '雷霆秘境' and s.cue != 'weak':
                    # 红带消失后才放电。双方还在不同排时，不要为追首领立即走回去。
                    at, row = self.last_lightning_lane
                    gap = s.player[1]-row
                    # 低血量时，在外侧短打，等同排雷针再次放电。
                    low_hp = self.last_hp is not None and self.last_hp <= 50
                    wait, margin = (4.5, 50) if low_hp else (2.2, 60)
                    if t-at < wait and abs(gap) >= margin and gap*dy < 0 and abs(s.enemy[1]-row) < 48:
                        return strike('暂留在放电红带外侧', '一技能', '二技能', '普攻')
                if (self.realm == '水牢秘境' and dy < 0 and s.player[1] >= 400
                        and t-self.last_upper_dodge < 2.4):
                    return strike('躲过上排气泡后暂留在下方攻击')
                if self.realm == '水牢秘境' and dy > 0 and s.enemy[1] >= 365:
                    # 首波从右边来。水柱打断上移时，首领还在下方，直接追过去会撞回同一波气泡。
                    at, gap = self.lower_wave
                    recent = t-self.last_bubble_dodge < 2.4
                    if (recent and t <= 35 and s.player[1] > 360 and s.upper_bubbles_x is None
                            and at == self.last_bubble_dodge == self.last_move and at > self.last_escape
                            and -360 < gap < 0):
                        self.last_bubble_dodge = self.last_dodge = t
                        return walk('追击前补走避开下排气泡', 0, -1, min(1100, max(600, (s.player[1]-310)*9)))
                    near = s.bubbles_x is not None and min(
                        abs(s.player[0]-s.bubbles_x), abs(s.enemy[0]-s.bubbles_x)) < 360
                    if recent or (s.player[1] <= 360 and near):
                        return strike('暂留在下排气泡外侧攻击')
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
                if (self.realm == '烈炎秘境' and self.last_hp is not None and self.last_hp <= 35
                        and (not s.danger or abs(s.player[1]-s.danger) >= 75)):
                    # 红圈消失后才喷火。先避免从火带一侧穿到另一侧，再短暂避开原来的落点。
                    at, row = self.last_fire
                    start, end = s.player[1]-row, s.enemy[1]-row
                    if ((t-at < 1.6 and abs(start) > 20 and start*end < 0)
                            or (t-at < 3.3 and abs(start) > 49 and abs(end) < 48)):
                        return strike('暂留在刚躲开的地火外侧')
                # 被雷球推到场边后，两人可能只差一排却隔着半个场地。短滑常被技能后摇吃掉。
                # 确认已停伤且没有落雷提示时才延长斜走，同时限制纵向距离，避免冲过头。
                if (self.realm == '雷霆秘境' and not s.cue and abs(dx) > 360
                        and self.progress_at > 0 and t-self.progress_at > 6):
                    duration = min(1200, (abs(dx)-90)*3, abs(dy)*14)
                    return walk('雷霆停伤，斜走靠近远端首领', _direction(dx), _direction(dy), duration)
                if self.realm == '落岩秘境' and abs(dx) > 380 and dy > 60 and t-self.progress_at < 5:
                    # 斜走后还在原处，沿石柱边缘下移一次。没有新伤害就保留原来的长距离绕行。
                    at, x, y = self.rock_alignment
                    if (at == self.last_move > max(self.last_escape, self.progress_at) and t-at < 2
                            and abs(s.player[0]-x) < 55 and abs(s.player[1]-y) < 16):
                        return walk('斜走撞上石柱，先下移到首领所在行', 0, 1, min(1080, dy*9))
                    self.rock_alignment = (t, *s.player)
                return walk('对准首领所在行', _direction(dx) if abs(dx) > 205 else 0,
                            _direction(dy), min(720, abs(dy)*6+60))
            # 天道开场奥义结束时，水牢首领常在右侧落地后立刻往下走。
            # 只在这一排看清双方且下排没有气泡时斜走，避免横走后再追一段。
            if (self.realm == '水牢秘境' and s.pain_tendo and 11 <= t <= 13.5
                    and 390 <= s.player[1] <= 425 and 185 <= dx <= 260 and abs(dy) <= 15
                    and s.bubbles_x is None):
                return walk('天道奥义结束，斜走追水牢首领', 1, 1, 650)
            if self.realm == '烈炎秘境' and 184 < abs(dx) <= 350 and t-self.progress_at < 6:
                if _direction(dx) != self.facing:
                    return walk('转向烈炎首领，先在火圈外攻击', _direction(dx), 0, 138)
                return strike('烈炎先在火圈外攻击')
            if abs(dx) > 184:
                return _approach('接近首领', dx)
            if abs(dx) > 53 and _direction(dx) != self.facing:
                return walk('转向首领', _direction(dx), 0, 138)
        if (self.realm == '雷霆秘境' and t - max(self.last_enemy, self.progress_at) > 7
                and t - self.last_move > 3):
            # 只露出半个脚环时沿用刚看到的位置。短滑常被技能后摇吃掉，反向试走会退回墙角。
            player = s.player or (self.last_position if t - self.position_at < 2 else None)
            if player and abs(player[0] - 480) > 210:
                return walk('雷霆长时间没打中，离开场边向内找首领', self._inward(player), 0, 1580)
        if t > 6 and t - max(self.last_move, self.last_enemy) > 5:
            # 换管的闪光会同时遮住目标和脚环，下一管数字要再读一帧才算数。
            # 只延后盲走，不用这次模糊读数刷新伤害时间。
            if (not s.player and s.boss_bar and self.bars and self.bars > 1
                    and self.progress_at > self.healing_at and t-self.progress_at < 4):
                dropping = s.bars and s.bars < self.bars
                flashing = s.bar_percent is None and self.bar_percent is not None and self.bar_percent <= 5
                if dropping or flashing:
                    return self._boss_strike('首领正在换血条，先原地补招', t)
            # 天道开场奥义的黑幕会同时盖住两边脚环，首领刚在画面右侧落地时不要盲目向左走。
            if (self.realm == '水牢秘境' and s.pain_tendo and 11 <= t <= 13.5
                    and not (s.player or s.enemy or s.arrow) and t-self.progress_at < 4
                    and self.last_position and self.last_position[0] < 480):
                return Command('天道奥义收尾，等脚环露出再追')
            side = self._inward(s.player)
            if self.realm == '罡体秘境' and s.barrier and not (s.player or s.arrow):
                # 脚环刚被挡住，结界仍在原处时，别按默认方向走远。
                if (self.ice_at_feet and abs(self.ice_at_feet[0]-s.barrier[0]) < 100
                        and t-self.position_at < 1.25 and self.position_at > self.last_escape):
                    dx = s.barrier[0]-self.last_position[0]
                    if dx*side < -160:
                        return walk('脚环被挡住，朝刚看到的结界走', -side, 0, 760)
                if self._ice_camera_side(s, t) == -side:
                    return walk('按冰墙位置修正寻找方向', -side, 0, 760)
            # 伤害数字会同时挡住结界和脚环。两者都刚看见过，才沿用遮挡前的方向。
            if self.realm == '罡体秘境' and not (s.player or s.arrow or s.barrier or s.right_barrier):
                wall_x, at = self.last_ice_wall
                seen = min(at, self.position_at)
                if t-seen < 1.25 and seen > self.last_escape:
                    dx = wall_x - self.last_position[0]
                    if dx*side < -45:
                        return walk('特效挡住冰墙，朝刚看到的结界走', -side, 0, 760 if abs(dx) > 160 else 150)
            # 左墙仅露窄边时，中间可能还有第二座。只在脚环和完整冰墙都消失一段时间后改盲走方向。
            if (self.realm == '罡体秘境' and s.left_barrier and side > 0
                    and t - max(self.last_ice_wall[1], self.position_at) > 2):
                return walk('失去目标，沿左侧冰墙寻找结界偶忍', -1, 0, 760)
            if self.realm == '罡体秘境' and s.right_barrier and side < 0:
                return walk('失去目标，沿右侧冰墙寻找结界偶忍', 1, 0, 760)
            # 刚打中时还没到长距离追击的时机，短走也不能背离连续两帧的场外箭头。
            if s.arrow and self.arrow == s.arrow and s.arrow != side:
                return walk('失去目标，按连续出现的箭头找回首领', s.arrow, 0, 760)
            return walk('失去目标，向场内重新靠近', side, 0, 760)
        # 石像离屏几秒后已恢复普通连招。陨石仍可能落下，没看见目标时别空放奥义耗尽替身点数。
        if (self.realm == '落岩秘境' and not s.statues and s.cue != 'weak'
                and self.progress_at <= self.stone_seen and t-self.stone_seen < 10
                and t-self.stone_started < 20.5 and self._can_escape_meteors(s, t)):
            return strike('首领和石像都不在画面内，给替身留点', '一技能', '二技能', '普攻')
        return self._boss_strike('首领虚弱，集中输出' if s.cue == 'weak' else '短打后重新观察', t)
