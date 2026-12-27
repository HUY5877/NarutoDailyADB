"""秘境战斗内的视觉信号。所有坐标都是半分辨率，仅用作走位依据。"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np

from .hud import (
    armor_drop, armor_edge_glow, barrier_targets, battle_cue, caster_drop, cool_scroll_visible, fire_scroll,
    gaara_visible, ground_scroll, help_button_visible, left_barrier_visible, locate_boss_bar, pain_tendo_visible,
    poison_scroll_edge, poison_scroll_glow, right_barrier_visible, right_wall_in_reach, rock_mask_target,
    statue_targets, stone_label_visible,
)

Point = tuple[int, int]

# 分别是外圈需要的红色像素数、看清黄心后需要的红色像素数。
# 冰面会冲淡红圈，红边或黄心有一处清晰即可。偶忍飞出的橙色面具两者都没有。
_MIN_RED_PIXELS = {'毒风秘境': (320, 65), '落岩秘境': (320, 65), '雷霆秘境': (220, 65), '罡体秘境': (18, 0)}
_PLAYFIELD_TOP = 112


@dataclass(frozen=True)
class Scene:
    player: Point | None = None
    enemy: Point | None = None
    cue: str | None = None
    wall: int | None = None
    outside: int | None = None
    drop: int | None = None
    bars: int | None = None
    bar_percent: int | None = None
    pool: Point | None = None
    hp: int | None = None
    boss_bar: bool = False
    scroll: bool = False
    cursed: bool = False
    danger: int | None = None
    pickup: Point | None = None
    trapped: bool = False
    substitute: bool = False
    statues: tuple[Point, ...] = ()
    barrier: Point | None = None
    arrow: int | None = None
    bubbles_x: int | None = None
    curse_estimate: Point | None = None
    wall_top: bool = False
    pain_tendo: bool = False  # 旧录像中的标记，只用于核查特效遮挡，不决定出招
    ultimate_ready: bool = False
    fire_center_x: int | None = None
    upper_bubbles_x: int | None = None
    first_skill_soon: bool = False
    hit_from: int | None = None  # 受击白条的末端，只用于核对受击前的血量
    right_barrier: bool = False  # 只露出右侧冰墙的一角，没有足够信息定位结界偶忍
    ultimate_casting: bool = False  # 毒风奥义点仍亮，但已出现奥义动画
    gaara: bool = False
    fire_exit_left: bool = False
    water_edge_x: int | None = None  # 只剩底边的一段脚环，只用来躲下排气泡
    left_barrier: bool = False
    water_lower_x: int | None = None  # 只校正刚在下排确认过的站位，不用于追敌
    yin_guard: bool = False
    bolt_y: int | None = None  # 地走的横向电流，仅用于判断纵向闪避方向
    ultimate_points: int | None = None  # 毒风和落岩的奥义点，画面不清时不计数
    other_barrier: Point | None = None  # 罡体脚环被挡时，同排另一座仍可见的冰墙
    yin_white_feet: bool = False  # 要进黑圈，脚下却仍有白炎
    boss_cross: bool = False  # 最后一管已空且首领头像出现红叉，只用于暂停操作
    boss_cross_pending: bool = False  # 首领头像已打叉，最后一管还没确认清空
    near_right_wall: bool = False  # 只纠正近墙旁向左的追击，不参与替身或秘卷判断


def yin_yang(hsv):
    """同时确认属性、属性圈和颜色三个位置，特效盖住任意一个就等下一帧。"""
    strip = hsv[114:140, 280:610]

    def coverage(low, high):
        colored = cv2.inRange(strip, (low, 91, 115), (high, 255, 255))
        return min(cv2.countNonZero(colored[:, a:b]) for a, b in ((8, 75), (180, 224), (267, 317)))

    white, black = coverage(16, 35), coverage(43, 83)
    if white > 45 and black < 20:
        return 'white'
    if black > 45 and white < 20:
        return 'black'
    return None


@lru_cache(maxsize=2)
def _ring_filter(blue):
    # 在四分之一分辨率上给脚下椭圆弧加分，给整片同色地面减分。
    x, y = np.meshgrid(np.arange(-29, 30), np.arange(-13, 14))
    r = np.hypot(x / 22, y / 7.7)
    if blue:
        weight = np.exp(-((r - 1) / .32) ** 2) * (y >= -2) - .19 * (r < .68)
    else:
        weight = np.exp(-((r - .84) / .42) ** 2)
    return (weight - .27 * (r > 1.35)).astype(np.float32), r


@lru_cache(maxsize=1)
def _playfield():
    mask = np.zeros((270, 480), np.uint8)
    mask[_PLAYFIELD_TOP:] = 1
    mask[:135, :83] = 0
    # 右下技能、问号、替身、底部首领血条。
    for x, y, radius in ((429, 222, 40), (383, 187, 27), (428, 160, 29), (433, 109, 21),
                         (374, 240, 24), (324, 237, 24), (281, 253, 20)):
        cv2.circle(mask, (x, y), radius, 0, -1)
    return mask


def _lightning_ring(hsv, x, y):
    # 雷针与首领身上的电弧偏蓝紫。场边有时只能看到脚环的一侧。
    arc = cv2.inRange(hsv[y+2:y+13, x-22:x+23], (84, 113, 130), (102, 255, 255))
    if x < 46 or x > 434:
        return cv2.countNonZero(arc) >= 22
    return min(cv2.countNonZero(arc[:, :22]), cv2.countNonZero(arc[:, 23:])) >= 10


def _red_glow(hsv, x, y, minimum, with_glow):
    # 橙色衣服、分身和技能光效也有亮心。核对红色外圈，红圈较淡时还要看到黄心。
    patch = hsv[y-12:y+13, x-25:x+26]
    red = cv2.inRange(patch, (0, 123, 114), (8, 255, 255)) | cv2.inRange(patch, (165, 123, 114), (179, 255, 255))
    count = cv2.countNonZero(red)
    warm = cv2.inRange(hsv[y-5:y+6, x-12:x+13], (16, 40, 212), (40, 255, 255))
    return count >= minimum or (count >= with_glow and cv2.countNonZero(warm) >= 18)


def _mask_boss_bar(mask, hsv):
    mask[244:258, 60:288] = 0
    # 受击时血条会上下抖动。只遮住两条暗边之间的红条，保留附近的脚环。
    strip = mask[234:268, 60:288]
    if cv2.countNonZero(strip) < 99:
        return
    dark = np.count_nonzero(hsv[234:268, 85:265, 2] < 100, axis=1)
    edges = np.flatnonzero(dark > 145)
    for top, bottom in zip(edges, edges[1:]):
        if 6 <= bottom-top <= 10 and cv2.countNonZero(strip[top+1:bottom]) >= 99:
            strip[top+1:bottom] = 0


def _ring(hsv, blue, wall=None, outside=None, *, icy=False, barrier=None, lightning=False,
          min_red=None, min_blue_arc=.15):
    if blue:
        low = (85, 130, 237) if icy else (85, 57, 157)
        mask = cv2.inRange(hsv, low, (114, 255, 255))
    else:
        mask = cv2.inRange(hsv, (0, 120, 190), (14, 255, 255)) | cv2.inRange(hsv, (173, 120, 190), (179, 255, 255))
        _mask_boss_bar(mask, hsv)
    mask &= _playfield()
    if wall is not None and outside:
        # 毒风的墙外术阵也有蓝圈，只在墙内找玩家。
        if outside < 0:
            mask[:, :wall // 2] = 0
        else:
            mask[:, wall // 2:] = 0
    minimum = 57 if blue else 99
    # 场地遮罩只留下 0 和 1，卷积权重不超过 1。有效像素过少时得分不可能达标。
    if cv2.countNonZero(mask) < minimum:
        return None
    kernel, radius = _ring_filter(blue)
    # 上方已被场地遮罩全部清零，裁掉空白行再卷积，保留原坐标。
    response = np.zeros(mask.shape, dtype=np.float32)
    cv2.filter2D(mask[_PLAYFIELD_TOP:], cv2.CV_32F, kernel, dst=response[_PLAYFIELD_TOP:],
                 borderType=cv2.BORDER_CONSTANT)
    response *= _playfield()
    response[:118] = response[266:] = 0
    response[:, :29] = response[:, -29:] = 0
    # 角色贴住下边缘时，椭圆脚环最下方可能已经出画。
    mask = cv2.copyMakeBorder(mask, 0, 14, 0, 0, cv2.BORDER_CONSTANT)
    for _ in range(5):
        _, score, _, (x, y) = cv2.minMaxLoc(response)
        if score < minimum:
            break
        area = mask[y-13:y+14, x-29:x+30]
        # 圆心、周边不能是特效色块。敌人脚下还有一个明亮的暖色内圈。
        if blue:
            # 罡体结界的亮边会形成半圈。只有紧靠结界底座时才要求看见脚环正下方的弧线。
            near_base = barrier and abs(2*x-barrier[0]) < 116 and -76 < 2*y-barrier[1] < 24
            if ((not near_base or area[18:24, 24:35].sum() >= 10)
                    and (not lightning or _lightning_ring(hsv, x, y))
                    and area[radius < .60].mean() < .12 and area[(radius > 1.35) & (radius < 1.89)].mean() < .13
                    and area[(radius > .7) & (radius < 1.29)].mean() > min_blue_arc):
                return 2*x, 2*y
        else:
            core = cv2.inRange(hsv[y-5:y+6, x-12:x+13], (8, 40, 218), (40, 255, 255))
            if (core.mean() > 62 and area[radius > 1.35].mean() < .18
                    and (not min_red or _red_glow(hsv, x, y, *min_red))):
                return 2*x, 2*y
        cv2.ellipse(response, (x, y), (30, 16), 0, 0, 360, 0, -1)
    return None


def _first_skill_soon(hsv):
    """一技能按键正中只剩黄色的 1，不把 10、11、12 或按钮发光当成即将就绪。"""
    digit = cv2.inRange(hsv[462:494, 730:770], (15, 77, 150), (39, 255, 255))
    x, y, w, h = cv2.boundingRect(digit)
    return 16 <= x <= 20 and 5 <= y <= 9 and 5 <= w <= 9 and 15 <= h <= 21


def _rock_boss(hsv):
    """石柱或摇杆遮住红圈中心时，核对两侧红弧、下缘黄光和盘坐时的白雾。"""
    red = cv2.inRange(hsv, (0, 126, 106), (10, 255, 255)) | cv2.inRange(hsv, (173, 126, 106), (179, 255, 255))
    red[:134] = red[244:] = 0
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((7, 13), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if not (46 <= w <= 74 and 15 <= h <= 28 and 280 <= area <= 1350):
            continue
        x, y = int(x+w//2), int(y+h//2)
        if not 26 <= x < 454 or cv2.countNonZero(red[y-11:y+1, x-7:x+8]) >= 18:
            continue
        sides = min(cv2.countNonZero(red[y-7:y+8, x-22:x-11]), cv2.countNonZero(red[y-7:y+8, x+12:x+23]))
        warm = cv2.inRange(hsv[y+1:y+11, x-11:x+12], (9, 65, 151), (39, 255, 255))
        mist = cv2.inRange(hsv[y-64:y-26, x-24:x+25], (0, 0, 163), (179, 85, 255))
        if sides >= 43 and cv2.countNonZero(warm) >= 32 and cv2.countNonZero(mist) >= 120:
            return 2*x, 2*y
    return None


def _wall(screen):
    """竖线定位结界边缘。镜头转到场内时，顶边仍能确认结界存在。"""
    b, g, r = cv2.split(screen)
    # 这里只取大于 27 的色差，负差截成零不影响判定。避免把整帧三个通道都扩到 16 位。
    purple = (cv2.subtract(cv2.min(b, r), g) > 27) & (r > 92) & (b > 97)
    columns = purple[47:482].sum(axis=0)
    x = int(columns.argmax())
    if columns[x] < 185 or not 3 <= (columns > columns[x]*.65).sum() <= 50:
        # 第一阶段的横线在 y=28 附近，后段剧毒结界在 y=41。排除整块紫光。
        rows = purple[21:36, 124:847].sum(axis=1)
        top = rows[5:10].max() >= 460 and max(rows[0], rows[-1]) < 180
        return None, None, bool(top)
    if x < 60 or x > 900:
        return x, None, False
    # 分辨内外侧仍需要负色差。
    tint = cv2.subtract(b[155:410], g[155:410], dtype=cv2.CV_16S)
    left = np.median(tint[:, max(0, x-144):x-20])
    right = np.median(tint[:, x+20:x+144])
    return x, (-1 if right > left else 1) if abs(left-right) > 5 else None, False


def _spot(hsv, low, high, *, min_area=140, max_width=92):
    mask = cv2.inRange(hsv, low, high)
    mask &= _playfield()
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((4, 8), np.uint8))
    objects = cv2.connectedComponentsWithStats(mask)[2][1:]
    candidates = [(int(area), (int(2*x+w), int(2*y+h))) for x, y, w, h, area in objects
                  if area >= min_area and 10 <= w <= max_width and 7 <= h <= 68]
    if candidates:
        return max(candidates)[1]
    return None


def _rock_cast(hsv, *, through_sand=False):
    """后几轮召唤没有横幅。首领举起两团蓝光，位置比脚下的红圈高约 220 像素。"""
    if through_sand:
        # 砂瀑会同时遮暗两团蓝光。避开两侧按钮，只复核举手位置的青蓝色。
        light = cv2.inRange(hsv[183:268], (85, 42, 145), (113, 207, 255))
        light[:, :90] = light[:, 836:] = 0
    else:
        light = cv2.inRange(hsv[183:268], (82, 20, 223), (114, 185, 255))
    _, _, stats, centers = cv2.connectedComponentsWithStats(light)
    hands = [(int(x), int(y)+183) for (_, _, w, h, size), (x, y) in zip(stats[1:], centers[1:])
             if 160 <= size <= 2600 and 13 <= w <= 72 and 12 <= h <= 73]
    # 奥义的放射光可能分成多束，无法确认哪一对是首领的双手。
    if through_sand and len(hands) > 3:
        return None
    pairs = [((x+u)//2, (y+v)//2) for x, y in hands for u, v in hands
             if 68 <= u-x <= 114 and abs(y-v) <= 30 and 207 <= (y+v)//2 <= 236]
    if pairs:
        x, y = min(pairs, key=lambda p: abs(p[1]-226))
        # 暴风中的两片白云也能对上双手。发白的光心周围仍须有蓝光。
        blue = cv2.inRange(hsv[y-30:y+31, max(0, x-82):x+83], (85, 80, 152), (124, 255, 255))
        if cv2.countNonZero(blue) >= 24:
            return x, 444
    return None


@lru_cache(maxsize=1)
def _arrow_shape():
    outline = np.int32([(7, 8), (46, 34), (7, 59), (16, 34)])
    return cv2.fillPoly(np.zeros((60, 50), np.uint8), [outline], 255)


def _enemy_arrow(hsv):
    """屏幕外敌人的指示箭头。两侧都有或被攻击特效盖住时不猜方向。"""
    def pointed(region):
        center = region[27:41, 15:36]
        value = cv2.mean(center)[2]
        if value < 100:
            return False
        # 明亮的箭头有时会被血条挡住一角。纯色火光也会落入这些分区，须核对完整轮廓。
        orange = cv2.inRange(region, (5, 130, 155), (23, 255, 255))
        if (orange[27:41, 15:36].mean() > 168 and orange[42:52, 10:20].mean() > 91
                and orange[43:55, 33:47].mean() < 70 and orange[19:54, :7].mean() < 82):
            tip = 2
            threshold = .60 if cv2.meanStdDev(center)[1][0, 0] < 1.25 else .32
        else:
            # 闪烁时按中心亮度取色。更严格地核对轮廓和内部亮度变化，排除地面和伤害数字。
            orange = cv2.inRange(region, (5, 155, min(155, int(value*.78))), (23, 255, 255))
            if cv2.countNonZero(orange[27:41, 15:36]) <= 205 or cv2.meanStdDev(center)[1][2, 0] >= 26:
                return False
            tip, threshold = 6, .65
        if cv2.countNonZero(orange[31:37, 36:41]) < tip:
            return False
        return cv2.matchTemplate(orange, _arrow_shape(), cv2.TM_CCOEFF_NORMED)[0, 0] > threshold

    left = pointed(cv2.flip(hsv[240:300, 24:74], 1))
    right = pointed(hsv[240:300, 815:865])
    if left != right:
        return -1 if left else 1
    return None


def _puppet_wrap(feet, *, allow_tilt=False):
    # 白绑腿的上下都有深蓝裤脚或鞋子。单看白斑会把伤害数字当作傀儡。
    wrap = cv2.inRange(feet, (0, 0, 146), (179, 65, 255))
    leg = cv2.inRange(feet, (100, 28, 30), (148, 255, 244))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(wrap)[2][1:]:
        if 5 <= w <= 19 and 5 <= h <= 20 and area >= 32 and 6 <= y and y+h+5 <= len(leg):
            patch = leg[:, x:x+w]
            if min(patch[y-6:y].mean(), patch[y+h:y+h+5].mean()) >= 102:
                return True
            # 朝场外跨步时，裤脚在绑腿内侧，鞋子更靠边。两侧图像已统一朝向。
            if allow_tilt and x >= 6 and x+w+6 <= leg.shape[1]:
                above = leg[y-6:y, x+6:x+w+6]
                below = leg[y+h:y+h+5, x-6:x+w-6]
                if min(above.mean(), below.mean()) >= 102:
                    return True
    return False


def _poison_skill_glow(hsv, player, enemy, danger):
    # 红带和跨排追击都会触发纵移。头顶的深蓝技能光像上排脚环，但缺少亮青色外沿。
    x, y = player
    if y > 330 or (danger is None and (not enemy or enemy[1]-y <= 60)):
        return False
    rim = hsv[y-17:y+23, max(0, x-66):x+66]
    return (cv2.countNonZero(cv2.inRange(rim, (112, 112, 155), (129, 255, 255))) >= 180
            and cv2.countNonZero(cv2.inRange(rim, (85, 112, 201), (99, 255, 255))) < 50)


def _poison_foot_at_skills(hsv, enemy=None):
    # 二技能会切断脚环的左下段，奥义键挡住右上段。左上、右下仍能看到两截青色弧线。
    fallback = None
    cyan = cv2.inRange(hsv[277:414, 670:917], (85, 130, 149), (99, 255, 255))
    closed = cv2.morphologyEx(cyan, cv2.MORPH_CLOSE, np.ones((5, 9), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(closed)[2][1:]:
        if not (24 <= w <= 63 and 7 <= h <= 26 and 125 <= area < 970):
            continue
        x, y = int(x + w//2), int(y + h)
        if not (95 <= x <= 185 and 48 <= y <= 131):
            continue
        upper = cyan[y-48:y-22, x-78:x-32]
        cx, cy = 670 + x - 23, 277 + y - 21
        if cv2.countNonZero(upper) >= 65:
            return cx, cy
        # 上弧完全被奥义键挡住时，检查下弧内侧和深色衣摆。只用它追同排远处的首领。
        if (enemy and 150 < enemy[0] < 520 and abs(enemy[1]-cy) <= 50
                and 770 <= cx <= 820 and 320 <= cy <= 375 and h <= 21 and area < .65*w*h
                and cv2.countNonZero(cyan[y-25:y-13, x-32:x+4]) < 75):
            coat = cv2.inRange(hsv[cy-92:cy-29, cx-25:cx+25], (82, 17, 18), (158, 185, 113))
            if cv2.countNonZero(coat) >= 850:
                fallback = cx, cy
    return fallback


def _poison_at_lower_buttons(hsv, enemy):
    # 普攻和一技能遮住下排的脚环，只露出一小段青色下弧。核对剧毒结界横线和同排的首领。
    if not 62 <= enemy[0] <= 500 or enemy[1] < 400:
        return False
    # 剧毒结界生效时，血条旁有一道横贯画面上方的紫线。
    line = cv2.inRange(hsv[37:44, 210:750], (125, 95, 126), (165, 255, 255))
    if (line > 0).sum(axis=1).max() < 350:
        return False
    x, y = enemy
    legs = cv2.inRange(hsv[y-83:y-4, x-26:x+27], (99, 27, 27), (153, 255, 215))
    if cv2.countNonZero(legs) < .115*legs.size:
        return False
    cyan = cv2.inRange(hsv[432:504, 779:819], (85, 79, 133), (105, 255, 255))
    if not 70 <= cv2.countNonZero(cyan) <= 225:
        return False
    for x, y, w, h, n in cv2.connectedComponentsWithStats(cyan)[2][1:]:
        if not (14 <= w <= 32 and 5 <= h <= 12 and n >= max(68, .5*w*h)):
            continue
        cx, cy = 779 + int(x+w//2), 432 + int(y+h) - 20
        if not 789 <= cx <= 805 or abs(cy-enemy[1]) > 45:
            continue
        return True
    return False


def _poison_right_half_ring(hsv):
    # 二技能遮住左半环时，右半环仍有清楚的上下弧。卷轴底光也像半环，再核对深蓝衣摆。
    cyan = cv2.inRange(hsv[318:414, 760:899], (85, 130, 149), (99, 255, 255))
    rim = _skill_foot_rim()[:, 61:]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCORR_NORMED))
    if score < .54:
        return None
    ring = cyan[y:y+43, x:x+62]
    arc = ring & rim
    cx, cy = 760+x, 339+y
    coat = cv2.inRange(hsv[cy-75:cy-26, cx-24:cx+24], (95, 28, 15), (158, 197, 120))
    if (cv2.countNonZero(arc[:16]) >= 38 and cv2.countNonZero(arc[25:]) >= 160
            and cv2.countNonZero(ring[15:27, 22:44]) <= 36 and cv2.countNonZero(coat) >= 200):
        return cx, cy
    return None


def _ice_boss_on_floor(hsv):
    # 冰面上首领的红圈会被反光冲淡。只认黄白色亮心、两侧粉红外沿和下方弧线都清晰的脚环。
    floor = hsv[126:245]
    warm = cv2.inRange(floor, (16, 22, 233), (40, 175, 255))
    if cv2.countNonZero(warm) < 110:
        return None
    red = cv2.inRange(floor, (0, 52, 165), (10, 255, 255)) | cv2.inRange(floor, (168, 52, 165), (179, 255, 255))
    red &= _playfield()[126:245]
    if cv2.countNonZero(red) < 170:
        return None
    shape, radius = _ring_filter(False)
    score = cv2.filter2D(red, cv2.CV_32F, shape, borderType=cv2.BORDER_CONSTANT)
    _, value, _, (x, y) = cv2.minMaxLoc(score[13:-13, 29:-29])
    if value < 145:
        return None
    x, y = x+29, y+13
    area = red[y-13:y+14, x-29:x+30]
    if (area[radius > 1.35].mean() < .18
            and cv2.countNonZero(warm[y-5:y+6, x-12:x+13]) >= 110
            and cv2.countNonZero(red[y-7:y+8, x-27:x-14]) >= 26
            and cv2.countNonZero(red[y-7:y+8, x+15:x+28]) >= 26
            and cv2.countNonZero(red[y+5:y+12, x-14:x+15]) >= 32):
        return 2*x, 2*(y+126)
    return None


def _ice_boss_at_skills(hsv):
    # 冰墙消失后，右侧按键会盖住首领脚环。近卫也有白腰带，需同时看到绿领、深色上衣和脚下红圈。
    white = cv2.inRange(hsv[174:425, 544:], (0, 0, 137), (179, 91, 255))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(white)[2][1:]:
        if not (23 <= w <= 49 and 13 <= h <= 33 and 275 <= area <= 965):
            continue
        x, y = int(x+w//2) + 544, int(y+h//2) + 174
        if not (590 <= x <= 930 and 208 <= y <= 396):
            continue
        shirt = cv2.inRange(hsv[y-45:y-15, x-18:x+19], (100, 34, 23), (153, 255, 175))
        collar = cv2.inRange(hsv[y-74:y-29, x-49:x+50], (33, 52, 22), (85, 255, 165))
        if cv2.countNonZero(shirt) < 310 or cv2.countNonZero(collar) < 300:
            continue
        feet = hsv[y+62:y+110, x-43:x+44]
        warm = cv2.inRange(feet, (12, 60, 199), (39, 236, 255))
        rim = cv2.inRange(feet, (0, 110, 153), (11, 255, 255))
        if cv2.countNonZero(warm) >= 155 and cv2.countNonZero(rim) >= 200:
            return x, y + 84
    return None


def _poison_boss_at_skills(hsv):
    # 二技能键挡住红圈中心。先找白腰带，再核对深紫色衣裤和按键两侧露出的红弧。
    band = hsv[215:350, 675:850]
    white = cv2.inRange(band, (0, 0, 137), (179, 91, 255))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(white)[2][1:]:
        if not (29 <= w <= 49 and 14 <= h <= 33 and 340 <= area <= 985):
            continue
        x, y = int(x+w//2) + 675, int(y+h//2) + 215
        if not (728 <= x <= 802 and 252 <= y <= 320):
            continue
        cloth = cv2.inRange(hsv[y-36:y+40, x-17:x+18], (100, 50, 24), (152, 255, 176))
        if min(cv2.countNonZero(cloth[:20]), cv2.countNonZero(cloth[-20:])) < 210:
            continue
        feet = hsv[y+67:y+103, 675:850]
        red = cv2.inRange(feet, (0, 100, 128), (10, 255, 255)) | cv2.inRange(feet, (172, 100, 128), (179, 255, 255))
        if min(cv2.countNonZero(red[:, :53]), cv2.countNonZero(red[:, 125:])) >= 155:
            return x, y + 84
    return None


def _poison_arrow_glare(hsv, enemy):
    # 左侧箭头叠在红色预警上时，也能凑出红圈和亮心。检查箭头以外的黄色内圈。
    x, y = enemy
    if not (58 <= x <= 90 and 270 <= y <= 300):
        return False
    arrow = cv2.inRange(hsv[267:281, 38:59], (5, 130, 155), (23, 255, 255))
    core = cv2.inRange(hsv[y-10:y+11, 69:x+23], (16, 45, 210), (40, 255, 255))
    return cv2.countNonZero(arrow) >= 120 and cv2.countNonZero(core) < 18


def _poison_wind(hsv, player, enemy):
    x, y = enemy
    # 最下排预警的上沿也会形成红弧。血条挡在中间，改看血条下方的整排红带。
    if y >= 480:
        lane = cv2.inRange(hsv[516:], (0, 115, 94), (13, 255, 255))
        if cv2.countNonZero(lane) > .60 * lane.size:
            return True
        # 血条下方还会露出旋风的底座。左侧能直接核对旋风与裤脚，右侧技能键会遮住腿。
        if y >= 510 and x < 560:
            swirl = cv2.inRange(hsv[y-100:y+10, max(0, x-115):x+115], (0, 0, 154), (179, 75, 255))
            if cv2.countNonZero(swirl) > .27 * swirl.size:
                legs = cv2.inRange(hsv[y-80:y-30, x-31:x+32], (100, 28, 30), (148, 255, 244))
                if cv2.countNonZero(legs) < .015 * legs.size:
                    return True
    # 红带消失后，旋风底部仍有一圈红光。只在准备跨排或远追时复查，
    # 避免近身连击的白色闪光遮住真身。分身也有绑腿，仍须先找到红圈。
    if not player or (abs(x-player[0]) <= 184 and abs(y-player[1]) <= 49):
        return False
    wind = cv2.inRange(hsv[y-75:y-20, max(0, x-110):x+111], (0, 0, 196), (179, 69, 255))
    if cv2.countNonZero(wind) < .15 * wind.size:
        return False
    legs = cv2.inRange(hsv[y-85:y-5, x-25:x+26], (100, 28, 30), (148, 255, 244))
    return cv2.countNonZero(legs) < .04 * legs.size


def _poison_edge_boss(hsv):
    # 分身也有绑腿，但只有真身脚下有红圈。贴边时黄心已经出画，只剩一小段红弧。
    for start in (906, 0):
        strip = hsv[:, start:start+54]
        red = cv2.inRange(strip, (0, 110, 150), (10, 255, 255)) | cv2.inRange(strip, (172, 110, 150), (179, 255, 255))
        joined = cv2.morphologyEx(red[270:], cv2.MORPH_CLOSE, np.ones((5, 7), np.uint8))
        for x, y, w, h, area in cv2.connectedComponentsWithStats(joined)[2][1:]:
            near_edge = x+w >= 45 if start else x <= 9
            if not (near_edge and 12 <= w < 50 and 12 <= h <= 35 and area >= 110):
                continue
            y = int(y) + 270
            if cv2.countNonZero(red[y-24:y]) + cv2.countNonZero(red[y+h:y+h+22]) >= 80:
                continue
            # 分身挡在真身前面时，白绑腿会与红圈重叠。旋风底部只有一条细红边，
            # 只对有足够高度的红弧补查重叠区域。
            if _puppet_wrap(strip[y-52:y]) or (h >= 16 and _puppet_wrap(strip[y-24:y+18])):
                return (954 if start else 6), int(y+h//2)
    return None


def _poison_caster_at_buttons(hsv):
    # 分身也缠着白绷带。真身举手放毒时，头顶有两团紫光，袖口发绿。
    glow = cv2.inRange(hsv[48:168, 760:945], (125, 70, 158), (170, 255, 255))
    if cv2.countNonZero(glow) < 3300:
        return None
    if min(cv2.countNonZero(glow[:, 32:89]), cv2.countNonZero(glow[:, 98:148])) < 850:
        return None
    arms = cv2.inRange(hsv[140:207, 805:907], (38, 48, 94), (92, 255, 255))
    if cv2.countNonZero(arms) < 52:
        return None
    wrap = cv2.inRange(hsv[142:208, 878:918], (0, 0, 163), (179, 56, 255))
    if not 153 <= cv2.countNonZero(wrap) <= 1110:
        return None
    belt = cv2.inRange(hsv[220:289, 877:923], (0, 0, 140), (179, 65, 255))
    uniform = cv2.inRange(hsv[235:288, 880:919], (100, 37, 25), (160, 255, 172))
    if cv2.countNonZero(belt) >= 160 and cv2.countNonZero(uniform) >= 123:
        y, x = np.nonzero(wrap)
        return round(x.mean()+863), round(y.mean()+282)
    return None


def _poison_edge_core(hsv, *, player_visible=False):
    # 真身的红圈刚好被边界切开时，场外箭头可能指向另一侧的分身。
    # 看见黄心和绑腿才采信，红光向上下延伸的预警带不算。
    for target, strip in ((6, hsv[:, :80]), (954, cv2.flip(hsv[:, 880:], 1))):
        red = cv2.inRange(strip, (0, 110, 150), (10, 255, 255)) | cv2.inRange(strip, (172, 110, 150), (179, 255, 255))
        if cv2.countNonZero(red[300:480]) < 220:
            continue
        warm = cv2.inRange(strip, (11, 50, 198), (37, 242, 255))
        glow = cv2.morphologyEx((red | warm)[290:491], cv2.MORPH_CLOSE, np.ones((4, 6), np.uint8))
        for x, y, w, h, area in cv2.connectedComponentsWithStats(glow)[2][1:]:
            if not (x <= 8 and w >= 25 and 21 <= h <= 53 and area >= 390):
                continue
            top = int(y) + 290
            mid = top + int(h)//2
            if cv2.countNonZero(warm[mid-11:mid+11, :36]) < 70 or cv2.countNonZero(red[top:top+h]) < 220:
                continue
            if cv2.countNonZero(red[top-21:top]) + cv2.countNonZero(red[top+h:top+h+20]) >= 117:
                continue
            if _puppet_wrap(strip[mid-68:mid], allow_tilt=player_visible):
                return target, mid
    return None


def _black_circle_player(mini):
    # 左摇杆压在黑圈上，脚环会变暗。只在圈内放宽亮度，左右都要能看见青色弧线。
    field = mini[160:238, :150]
    mask = cv2.inRange(field, (83, 80, 70), (109, 255, 255)) // 255
    if cv2.countNonZero(mask) < 80:
        return None
    kernel, _ = _ring_filter(True)
    response = cv2.filter2D(mask, cv2.CV_32F, kernel, borderType=cv2.BORDER_CONSTANT)
    _, score, _, (x, y) = cv2.minMaxLoc(response[14:64, 30:118])
    x, y = x+30, y+14
    if score >= 57:
        arc = cv2.inRange(field[y-11:y+12, x-28:x+29], (86, 126, 99), (99, 255, 255))
        left = cv2.countNonZero(arc[:, :17])
        if min(left, cv2.countNonZero(arc[:, -17:])) >= 8:
            return x*2, (y+160)*2
        # 圈内两侧弧线同时变暗时，确认摇杆左右仍有成对的青光。
        if score >= 72 and 58 <= x <= 99 and 24 <= y <= 44:
            rim = cv2.inRange(field[y-4:y+5, x-28:x+29], (86, 79, 82), (102, 255, 255))
            sides = (rim[:, :14], rim[:, -14:])
            counts = [cv2.countNonZero(part) for part in sides]
            # 两段弧都要跨过圈心高度，避免把单侧的半圈和下方零星蓝光拼在一起。
            if (min(counts) >= 10 and max(counts) >= 24 and cv2.countNonZero(rim[:, 18:39]) <= 17
                    and all(cv2.countNonZero(half) >= 2 for part in sides for half in (part[:4], part[4:]))):
                return x*2, (y+160)*2
        # 摇杆左缘盖住脚环右半边时，要求左弧清晰，右下方仍有一段暗青色的弧线。
        if score >= 88 and left >= 28 and 32 <= x <= 56 and 27 <= y <= 46:
            dim = cv2.inRange(field[y+3:y+12, x+10:x+26], (86, 85, 75), (100, 255, 255))
            if cv2.countNonZero(dim) >= 10:
                return x*2, (y+160)*2
    return None


def _bright_lower_arc(hsv, point):
    x, y = point
    arc = cv2.inRange(hsv[y:y+25, max(0, x-58):x+59], (86, 142, 172), (98, 255, 255))
    return cv2.countNonZero(arc) >= 20


def _black_lower_edge(hsv):
    # 脚环被下边缘截断时，一侧可能被技能光遮住几行。要求另一侧仍贴着底边。
    strip = cv2.inRange(hsv[510:, :911], (85, 104, 155), (100, 255, 255))
    parts = [(x+w//2, y, y+h) for x, y, w, h, area in cv2.connectedComponentsWithStats(strip)[2][1:]
             if 8 <= w <= 33 and 5 <= h <= 23 and 36 <= area <= 280 and y >= 7 and y+h >= 24]
    if len(parts) == 2:
        (x, top, bottom), (u, other, end) = sorted(parts)
        if max(bottom, end) >= 28 and 70 <= u-x <= 94 and abs(top-other) <= 7:
            return int((x+u)//2), int(510+(top+other)//2)
    return None


def _white_at_black_circle(hsv, player):
    # 贴着左边缘时蓝色脚环已经碰到黑圈，脚上的白炎却可能还没换掉。
    if not player:
        return False
    x, y = player
    # 圈心约在 (133, 390)。圈下方只认离圈心横向不超过 80 像素的脚环。
    if x > 92 or not 350 <= y < 480 or (y > 425 and x < 53):
        return False
    feet = hsv[y-51:y+10, max(0, x-43):x+44]
    white = cv2.inRange(feet, (0, 0, 235), (179, 47, 255))
    if not 180 <= cv2.countNonZero(white) <= 1700:
        return False
    # 排除上方的伤害数字、黑炎上的闪光，以及脚环已经消失的整屏特效。
    base = cv2.inRange(feet[31:52], (0, 0, 225), (179, 69, 255))
    rim = cv2.inRange(hsv[y+2:y+25, max(0, x-55):x+56], (85, 68, 160), (100, 255, 255))
    return (cv2.countNonZero(base) >= 100 and cv2.countNonZero(rim) >= 60
            and int(np.count_nonzero(feet[:, :, 2] <= 57)) <= 400)


def _yin_guard(hsv, player):
    # 转到黑圈时，绿色回血忍偶能挡住同排横移。只看左前方，绿光需从躯干延续到脚边。
    if not player or player[0] < 240 or not 350 <= player[1] < 420:
        return False
    x = player[0]
    green = cv2.inRange(hsv[265:385, x-115:x-20], (39, 60, 134), (82, 255, 255))
    return cv2.countNonZero(green[:60]) >= 1000 and cv2.countNonZero(green[60:]) >= 1000


def _yin_yang_player(hsv, mini, player, cue):
    # 中间的陷阱和右下按键都会遮住半圈，漏掉时容易把被击退当成已到圈内。
    player = player or _edge_ring(hsv) or _cyan_ring(hsv, None)
    if not player and cue == 'black':
        player = (_black_circle_player(mini) or _feet_at_skills(hsv, include_portrait=True)
                  or _black_lower_edge(hsv))
    if not player:
        return None
    x, y = player
    # 圈上方的蓝色放射光和傀儡线会导致误回圈，复核脚下的亮青色弧线。
    if y < 350:
        return player if _bright_lower_arc(hsv, player) else _saturated_ring(hsv, None)
    # 忍偶受击的蓝光也能拼成椭圆。只有黑圈外的候选缺下弧、圈内的脚环更清楚时才改判。
    if cue == 'black' and x > 236 and not _bright_lower_arc(hsv, player):
        inside = _black_circle_player(mini)
        if inside and _bright_lower_arc(hsv, inside):
            return inside
    return player


def _edge_ring(hsv):
    # 白圈紧邻技能键，通常只露出脚下蓝圈的右侧。只取按键外缘的像素。
    for x in (910, 0):
        strip = cv2.inRange(hsv[246:, x:x+49], (82, 44, 146), (116, 255, 255))
        counts = np.convolve((strip > 0).sum(axis=1), np.ones(38), mode='same')
        if 85 < counts.max() < 720:
            center = int(counts.argmax())
            low = max(0, center-23)
            rows, cols = np.nonzero(strip[low:center+24])
            return x + int(np.median(cols)), 246 + low + int(np.median(rows))
    return None


def _cyan_ring(hsv, candidate):
    # 角色能走到血条和技能键后面。优先找扁长的青色下弧，再查两侧，过滤蓝瓶和石像特效。
    top = 239
    cyan = cv2.inRange(hsv[top:], (84, 110, 141), (102, 255, 255))
    closed = cv2.morphologyEx(cyan, cv2.MORPH_CLOSE, np.ones((5, 13), np.uint8))
    best, highest = None, -1
    for x, y, w, h, area in cv2.connectedComponentsWithStats(closed)[2][1:]:
        if 63 <= w <= 128 and 8 <= h <= 46 and 325 <= area <= 2440:
            # 蝎的傀儡线、雷电特效也可能先被扫到。脚环的青色更亮、更集中。
            arc = hsv[top+y:top+y+h, x:x+w]
            score = cv2.countNonZero(cv2.inRange(arc, (86, 142, 172), (98, 255, 255)))
            if score > highest:
                best, highest = (int(x+w//2), int(top+y+h-14)), score
    if best:
        # 技能蓝光能拼出一条暗弧。先在亮青色里找完整脚环，断开时再核对椭圆两侧。
        if (candidate and highest < 20
                and (abs(best[0]-candidate[0]) > 64 or abs(best[1]-candidate[1]) > 42)):
            feet = _saturated_ring(hsv, candidate)
            x, y = feet or candidate
            if y >= 260:
                # 贯穿中央的实心光束也会很亮。脚环中心留空，两侧的亮点合计应更多。
                arc = cv2.inRange(hsv[y-22:y+23, max(0, x-54):x+55], (86, 142, 172), (98, 255, 255))
                left, right = cv2.countNonZero(arc[:, :32]), cv2.countNonZero(arc[:, -32:])
                if min(left, right) >= 4 and left+right >= cv2.countNonZero(arc[:, 32:-32]):
                    return x, y
            if feet or not highest:
                return None
        return best
    # 摇杆遮住瓶身时，蓝色底座也能通过通用脚环检测，但没有青色的下弧。
    for point in (_edge_ring(hsv), candidate):
        if point:
            x, y = point
            y -= top
            if cv2.countNonZero(cyan[max(0, y-22):y+23, max(0, x-25):x+26]) > 70:
                return point
    return None


def _ice_faded_ring(hsv, candidate, barrier):
    """部分画面里脚环颜色偏淡。只复查已匹配椭圆轮廓的位置，排除冰墙和成片的蓝光。"""
    if not candidate:
        return None
    x, y = candidate
    if y < 274 or (barrier and abs(x-barrier[0]) < 90 and abs(y-barrier[1]) < 66):
        return None
    if (hsv[y-62:y-23, x-36:x+37, 2] > 215).mean() > .63:
        return None
    # 飞过脚下的蓝色招式只有一条亮边。脚环在两侧都会向上弯，暴击数字则带有大片金色。
    pale = cv2.inRange(hsv[y-22:y+25, x-55:x+56], (88, 130, 186), (101, 180, 255))
    top = pale[:22]
    if (cv2.countNonZero(pale[22:, 12:-12]) < 460 or cv2.countNonZero(top) < 200
            or cv2.countNonZero(top[:, :34]) < 25 or cv2.countNonZero(top[:, -34:]) < 25):
        return None
    text = hsv[y-65:y, x-55:x+56]
    if cv2.countNonZero(cv2.inRange(text, (9, 93, 162), (38, 255, 255))) > 580:
        return None
    mask = cv2.inRange(hsv[y-35:y+40, x-53:x+54], (88, 112, 186), (101, 255, 255))
    if cv2.countNonZero(mask[:13]) + cv2.countNonZero(mask[61:]) >= 280:
        return None
    # 脚环中间留空，左、右和下方三段弧线要同时出现。
    lower = mask[35:61, 2:-2]
    if (cv2.countNonZero(mask[29:42, 32:75]) <= 130
            and cv2.countNonZero(lower[:, :34]) >= 135 and cv2.countNonZero(lower[:, -34:]) >= 135
            and cv2.countNonZero(lower[8:, 34:69]) >= 95):
        return candidate
    return None


def _ice_ring_at_bar(hsv, barrier):
    # 首领血条挡住脚环下沿时，核对血条上方两段青弧的间距和中间的空隙。
    strip = cv2.inRange(hsv[465:494, :590], (85, 105, 171), (101, 255, 255))
    if cv2.countNonZero(strip) < 260:
        return None
    arcs = [(int(x+w//2), int(y), int(h)) for x, y, w, h, area in cv2.connectedComponentsWithStats(strip)[2][1:]
            if 12 <= w <= 35 and 14 <= h <= 27 and y >= 2 and y+h >= 26 and 125 <= area <= 510]
    if len(arcs) != 2:
        return None
    (a, y, height), (b, z, other_height) = sorted(arcs)
    if not 68 <= b-a <= 94 or abs(y-z) > 7 or abs(height-other_height) > 7:
        return None
    x = (a+b)//2
    if x < 54 or cv2.countNonZero(strip[:, x-19:x+20]) > 45:
        return None
    # 冰面裂缝也会形成双弧，圈心要有腿脚遮住，不能整块仍是亮冰面。
    center = hsv[465:494, x-19:x+20, 2]
    if (center < 155).mean() < .5:
        return None
    if barrier and abs(x-barrier[0]) < 105:
        return None
    return x, 465 + (y+z)//2 + 12


def _ice_streak(hsv, x, y):
    # 蓝色斩击即使横穿脚环下沿，沿光束方向量仍是一条细长的直线。
    left = max(0, x-76)
    light = cv2.inRange(hsv[y-38:y+41, left:x+77], (88, 130, 186), (103, 255, 255))
    contours, _ = cv2.findContours(light, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        start, top, w, h = cv2.boundingRect(contour)
        if w < 100 or not start+18 < x-left < start+w-18 or top >= 60 or top+h < 46:
            continue
        _, sides, _ = cv2.minAreaRect(contour)
        # 普通脚环宽约一百。只有亮线还延伸到脚下时才放宽长度要求。
        cx = x-left
        spill = cv2.countNonZero(light[63:, max(0, cx-34):cx+35]) >= 140
        if max(sides) >= (110 if spill else 140) and max(sides) >= min(sides)*4:
            return True
    return False


def _saturated_ring(hsv, candidate, *barriers, icy=False, bolt_y=None):
    """找饱和的青色下弧，排除上半部几乎全亮的结界和反光。"""
    top = 240
    cyan = cv2.inRange(hsv[top:], (88, 178, 196), (98, 255, 255))
    closed = cv2.morphologyEx(cyan, cv2.MORPH_CLOSE, np.ones((6, 13), np.uint8))
    points = [(int(x+w//2), int(top+y+h-18))
              for x, y, w, h, area in cv2.connectedComponentsWithStats(closed)[2][1:]
              if 66 <= w <= 127 and 9 <= h <= 48 and 280 <= area <= 2600]
    if candidate:
        points.append(candidate)
    best, highest = None, 120
    for x, y in points:
        if bolt_y is not None and abs(y-bolt_y) <= 24:
            continue
        if y < 274 or any(abs(x-bx) < 70 and abs(y-by) < 55 for bx, by in barriers):
            continue
        if (hsv[y-62:y-23, max(0, x-36):x+37, 2] > 215).mean() > .63:
            continue
        if icy and y < 360:
            # 暴击字样会盖住冰墙上沿，把蓝光截成短弧。上排也可能有真脚环，
            # 只有同时看到黑底金字，且弧线过短或高处被大片文字挡住时才排除。
            text = hsv[y-63:y, max(0, x-50):x+50]
            dark = np.count_nonzero(text[:, :, 2] < 39)
            if dark > 600 and cv2.countNonZero(cv2.inRange(text, (9, 93, 162), (38, 255, 255))) > 300:
                rim = cyan[y-top:y-top+25, max(0, x-58):x+59]
                if (y < 320 and dark > 1800) or np.count_nonzero(rim.any(axis=0)) < 50:
                    continue
        arc = hsv[y:y+25, max(0, x-38):x+39]
        score = cv2.countNonZero(cv2.inRange(arc, (89, 180, 175), (98, 255, 255)))
        if score > highest and not (icy and y < 360 and _ice_streak(hsv, x, y)):
            best, highest = (x, y), score
    return best


def _rock_ring_above_boss(hsv, boss):
    # 首领盘坐在下排时，身体会挡住上一排的脚环。检查面具两侧露出的青弧。
    x, y = boss
    if x < 104 or x + 104 >= hsv.shape[1]:
        return None
    area = hsv[y-165:y-54, x-104:x+105]
    cyan = cv2.inRange(area, (83, 46, 92), (105, 255, 255))
    if not 110 <= cv2.countNonZero(cyan) <= 2100:
        return None
    rim = _skill_foot_rim().copy()
    rim[:, 36:-36] = 0
    _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    if score < .30:
        return None
    patch = cyan[v:v+43, u:u+123]
    arcs = patch & rim
    left = cv2.countNonZero(arcs[:, :36])
    right = cv2.countNonZero(arcs[:, -36:])
    if cv2.countNonZero(patch[:, 36:-36]) > 38:
        return None
    foot = x-104+u+61, y-165+v+21
    if min(left, right) >= 40 and left+right >= .65*cv2.countNonZero(patch):
        return foot
    # 与面具错开时，可能只露出外弧。只看相邻一排，排除手里的技能光和屏幕上的技能键。
    dx = foot[0]-x
    if abs(dx) < 25 or y-foot[1] > 115:
        return None
    edge = foot[0] + (54 if dx > 0 else -54)
    outer = arcs[:, :36] if dx < 0 else arcs[:, -36:]
    if (_playfield()[foot[1]//2, edge//2] and cv2.countNonZero(outer) >= .70*cv2.countNonZero(cyan)
            and all(cv2.countNonZero(part) >= 40 for part in (outer[:15], outer[15:28], outer[28:]))):
        return foot


def _rock_overlapping_player(hsv, enemy):
    # 两个脚环叠在一起时，红圈盖住下沿，青圈只在两边露出小段。
    x, y = enemy
    left = max(0, x-112)
    patch = hsv[y-48:y+33, left:x+113]
    cyan = cv2.inRange(patch, (85, 64, 158), (100, 255, 255))
    if not 185 <= cv2.countNonZero(cyan) <= 1050:
        return None
    parts = [(int(l+w//2), int(t+h//2)) for l, t, w, h, area in cv2.connectedComponentsWithStats(cyan)[2][1:]
             if 10 <= w <= 39 and 6 <= h <= 32 and area >= 78]
    if len(parts) == 2:
        (a, top), (b, bottom) = sorted(parts)
        if 59 <= b-a <= 95 and abs(top-bottom) <= 18:
            return left+(a+b)//2, y-48+(top+bottom)//2
    return None


def _gaara_between_buttons(hsv):
    # 在替身与一技能按钮之间，脚环有时只露下弧。上方同时有红发和长袍才接受。
    strip = cv2.inRange(hsv[471:514, 679:729], (85, 64, 158), (100, 255, 255))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(strip)[2][1:]:
        if not (24 <= w <= 42 and 3 <= h <= 12 and 65 <= area <= 320):
            continue
        row = int(471+y+h//2-16)
        hair = cv2.inRange(hsv[row-187:row-132, 660:740], (161, 60, 60), (179, 220, 220))
        coat = cv2.inRange(hsv[row-59:row-16, 681:722], (161, 35, 60), (179, 220, 220))
        if cv2.countNonZero(hair) >= 180 and cv2.countNonZero(coat) >= 800:
            return int(679+x+w//2), row
    return None


def _rock_feet_at_bar(hsv):
    # 石像阶段的血条遮住脚环下半圈，人物挡住中间。只核对上弧两端和脚下的空隙。
    band = hsv[447:494, 133:570]
    cyan = cv2.inRange(band, (85, 64, 145), (101, 255, 255))
    if cv2.countNonZero(cyan) < 70:
        return None
    rim = _skill_foot_rim()[:21].copy()
    rim[:, 40:-40] = 0
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    if score < .4 or cv2.countNonZero(cyan[y:y+21, x+43:x+80]) > 32:
        return None
    arc = cv2.inRange(band[y:y+21, x:x+123], (85, 125, 152), (99, 255, 255)) & rim
    if min(cv2.countNonZero(arc[:, :40]), cv2.countNonZero(arc[:, -40:])) >= 35:
        return x+194, y+468
    return None


def _rock_feet_between_skills(hsv):
    # 替身和一技能中间只能露出两段青弧。上下都要能看清，中间应有空隙。
    gap = hsv[440:494, 684:718]
    cyan = cv2.inRange(gap, (85, 64, 151), (100, 255, 255))
    if cv2.countNonZero(cyan[22:31]) > 25:
        return None
    upper, lower = cyan[:22], cyan[31:]
    if any(cv2.countNonZero(arc) < 50 or np.count_nonzero(arc.any(axis=0)) < 14 for arc in (upper, lower)):
        return None
    if cv2.countNonZero(cv2.inRange(gap, (85, 105, 170), (100, 255, 255))) < 55:
        return None
    top = np.nonzero(upper)[0].mean()
    bottom = 31 + np.nonzero(lower)[0].mean()
    if 25 <= bottom-top <= 40:
        return 701, 440 + round((top+bottom)/2)
    return None


def _rock_skill_rays(mini, player):
    # 出招时蓝光以角色上半身为中心放射，横向光束下方还有一大片斜向光束。
    x, y = player[0]//2, player[1]//2
    blue = cv2.inRange(mini[50:250, max(0, x-120):x+121], (96, 75, 105), (132, 255, 255))
    if cv2.countNonZero(blue[y-30:]) < 500:
        return False
    return np.count_nonzero(np.count_nonzero(blue, axis=1) >= 6) >= 110


def _rock_player(hsv, player, rays):
    x, y = player
    if not rays:
        if y >= 370:
            return player
        # 横穿上排的技能光束也能拼成宽弧。下方有更清楚的脚环时优先用它。
        lower = _saturated_ring(hsv, None)
        if lower and lower[1] >= 370:
            return lower
    if y < 310 or rays:
        # 受击石像旁的蓝光也会拼成弧。看见长光束时，要求脚环更贴合扁圆。
        mask = cv2.inRange(hsv[289:], (85, 118, 158), (99, 255, 255))
        rim = _skill_foot_rim()
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(mask, rim, cv2.TM_CCOEFF_NORMED))
        arc = mask[y:y+43, x:x+123] & rim
        threshold = .30 if rays else .21
        if score >= threshold and min(cv2.countNonZero(a) for a in (arc[:, :35], arc[:, -35:], arc[23:])) >= 110:
            return x+61, y+310
        return None
    # 石像受击时的蓝光上宽下窄，真脚环在可行走区域内有一段横向下弧。
    arc = cv2.inRange(hsv[y+3:y+23, max(0, x-58):x+59], (86, 120, 141), (99, 255, 255))
    if np.count_nonzero(arc.any(axis=0)) >= 40:
        return player
    return None


def _faint_bolt_row(hsv, x, y):
    # 摇杆或技能键会截掉地走的一段，只剩脚下像青弧的亮斑。
    # 上面没有另一段淡青色弧线，下方还有横穿场地的蓝色电流，才按地走处理。
    upper = hsv[y-18:y-1, max(0, x-52):x+53]
    if cv2.countNonZero(cv2.inRange(upper, (84, 56, 148), (100, 255, 255))) >= 35:
        return None
    line = cv2.inRange(hsv[y+6:y+21], (93, 104, 140), (114, 255, 255))
    widths = np.count_nonzero(line, axis=1)
    if widths.max() >= 220 and np.count_nonzero(widths >= 160) >= 3:
        return y+6+int(widths.argmax())
    return None


def _ring_away_from_bolt(hsv, row):
    # 放电线盖住了圆弧的一部分。遮掉电流，按脚环轮廓找另一排的角色。
    top = 237
    cyan = cv2.inRange(hsv[top:538], (84, 70, 138), (101, 255, 255))
    cyan[max(0, row-top-11):row-top+13] = 0
    rim = _skill_foot_rim()
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    if score < .30:
        return None
    arc = cyan[y:y+43, x:x+123] & rim
    # 第二条电弧也能拼出宽下沿，还要看到往上弯过中线的一段。
    if (cv2.countNonZero(arc[5:18]) < 12 or cv2.countNonZero(arc[28:, 30:93]) < 90
            or cv2.countNonZero(arc[:, :30]) + cv2.countNonZero(arc[:, 93:]) < 250):
        return None
    # 放射状的技能光可能在两侧都伸出脚环。只有一边被照亮时仍可辨认。
    band = cyan[y+13:y+40]
    if (np.count_nonzero(band[:, max(0, x-30):x+3]) >= 60
            and np.count_nonzero(band[:, x+119:x+152]) >= 60):
        return None
    x, y = x+61, top+y+21
    feet = hsv[y-10:y+23, x-52:x+53]
    if abs(y-row) > 26 and cv2.countNonZero(cv2.inRange(feet, (85, 140, 155), (100, 255, 255))) >= 200:
        return x, y
    return None


def _lightning_position(hsv, player):
    # 地走的亮线能穿过技能键，看起来像脚环。只保留它的高度供受击时纵向闪避。
    feet = _lightning_player(hsv, player)
    if not feet or feet[1] > 516:
        return feet, None
    x, y = feet
    base = hsv[y-8:y+24, max(0, x-53):x+54]
    arc = cv2.inRange(base, (85, 146, 156), (99, 255, 255))
    cyan = cv2.countNonZero(arc)
    lower = cv2.countNonZero(arc[20:])
    faint = 75 <= cyan < 220 and lower * 3 >= cyan * 2
    # 亮电流被截成一小段时，青色比淡光多，但仍是窄条，脚环上半段完全不亮。
    flat = (75 <= cyan < 300 and lower * 2 >= cyan and not cv2.countNonZero(arc[:9])
            and np.count_nonzero(arc.any(axis=1)) <= 12)
    if faint or flat:
        row = _faint_bolt_row(hsv, x, y)
        if row is None:
            return feet, None
        required = 400 if faint else max(400, 2*cyan)
    elif lower < 25 and cyan >= 300 and np.count_nonzero(arc, axis=1).max() >= 90:
        row, required = y, cyan
    else:
        return feet, None
    if cv2.countNonZero(cv2.inRange(base, (95, 108, 144), (117, 255, 255))) < required:
        return feet, None
    # 被电中时脚环可能看不清，但人物上半身仍会发蓝。
    body = hsv[y-128:y-34, max(0, x-47):x+48]
    if cv2.countNonZero(cv2.inRange(body, (100, 144, 220), (109, 255, 255))) >= 500:
        return feet, None
    player = _saturated_ring(hsv, None, bolt_y=row)
    if not player and (faint or flat):
        player = _ring_away_from_bolt(hsv, row)
    return player, row


def _lightning_player(hsv, player):
    if not player:
        # 贴近右下角时脚环会落在技能键和首领血条下方。
        player = _cyan_ring(hsv, None)
        if not player:
            return None
        x, y = player
        base = hsv[y-9:y+22, max(0, x-52):x+53]
        if cv2.countNonZero(cv2.inRange(base, (85, 150, 155), (98, 255, 255))) < 300:
            return None
    # 雷针和电球也会形成半圈。电弧偏蓝，角色下弧偏青。
    x, y = player
    base = hsv[y-8:y+24, max(0, x-53):x+54]
    electric = cv2.countNonZero(cv2.inRange(base, (95, 108, 144), (117, 255, 255)))
    if electric < 240:
        return player
    arc = cv2.inRange(base, (85, 146, 156), (99, 255, 255))
    cyan = cv2.countNonZero(arc)
    if cyan < 75:
        # 有些忍者的脚环很淡。只有电弧还向两边延伸，或下方也没有浅青色时才换目标。
        pale = cv2.inRange(hsv[y:y+26, max(0, x-53):x+54], (84, 58, 150), (98, 255, 255))
        if cv2.countNonZero(pale) >= 280:
            line = cv2.inRange(hsv[y-39:y+47], (85, 64, 147), (116, 255, 255))
            if max(np.count_nonzero(line[:, max(0, x-89):max(0, x-60)]),
                   np.count_nonzero(line[:, x+60:x+90])) < 60:
                return player
        return _saturated_ring(hsv, None)
    # 地走横贯下沿，先找另一处完整脚环。脚环正压在电线上时保留原位置。
    if 458 <= y <= 497 and electric > max(340, cyan):
        line = cv2.inRange(hsv[476:507, :600], (93, 104, 140), (114, 255, 255))
        if (line > 0).sum(axis=1).max() > 120:
            curved = cyan >= 300 and np.count_nonzero((arc > 0).sum(axis=1) > 4) >= 13
            return _saturated_ring(hsv, None) or (player if curved else None)
    return player


@lru_cache(maxsize=1)
def _attack_arc():
    y, x = np.ogrid[-9:23, -57:58]
    return (np.abs(np.hypot(x/49, y/16)-1) < .19).astype(np.uint8)


def _red_cloud_pixels(coat):
    red = cv2.inRange(coat, (161, 68, 74), (179, 246, 214)) | cv2.inRange(coat, (0, 68, 74), (7, 246, 214))
    return cv2.countNonZero(red)


def _lightning_at_stick(hsv, gray, enemy):
    # 摇杆会遮住天道的半边脚环。雷针放电也有青弧，额外核对弧线正上方的深色衣袍和红云。
    cyan = cv2.inRange(hsv[334:482, :300], (84, 62, 82), (104, 255, 255))
    if cv2.countNonZero(cyan) < 120:
        return None
    rim = _skill_foot_rim()
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    cx, cy = x+61, y+355
    if score < .27 or abs(cy-enemy[1]) > 55:
        return None
    feet = cyan[y:y+43, x:x+123]
    arc = feet & rim
    if (cv2.countNonZero(arc) < .62*cv2.countNonZero(feet)
            or max(cv2.countNonZero(arc[:, :31]), cv2.countNonZero(arc[:, -31:])) < 65):
        return None
    coat = hsv[cy-125:cy-33, cx-51:cx+52]
    blue = cv2.inRange(coat, (96, 45, 30), (127, 181, 119))
    # 鬼鲛也穿红云袍，水波会被误认成脚环。
    red = _red_cloud_pixels(coat)
    if enemy[0] >= 450 and cv2.countNonZero(blue) >= 1000 and red >= 130 and pain_tendo_visible(gray):
        return cx, cy
    # 我爱罗背对首领时，葫芦位于红衣右侧。要和摇杆下的脚环一起看，免得把电光当成人。
    if cx <= 185 and enemy[0]-cx >= 190 and red >= 1100:
        gourd = cv2.inRange(hsv[cy-148:cy-53, cx+12:cx+66], (8, 38, 148), (22, 96, 242))
        if cv2.countNonZero(gourd) >= 950 and gaara_visible(gray):
            return cx, cy
    return None


def _lightning_at_bottom_right(hsv, gray, enemy):
    # 首领贴着底边时，天道的头发在奥义键下面。核对普攻右侧的半个脚环和上方的红云。
    cyan = cv2.inRange(hsv[432:504, 903:], (85, 62, 80), (104, 255, 255))
    if cv2.countNonZero(cyan) < 405:
        return None
    for x, y, w, h, size in cv2.connectedComponentsWithStats(cyan)[2][1:]:
        if not (x < 7 and 29 <= w <= 50 and 23 <= h <= 39 and 405 <= size <= 970):
            continue
        cy = 432 + int(y+h//2)
        if not 456 <= cy <= 486 or enemy[1]-cy < 40:
            continue
        robe = hsv[cy-112:cy-20, 880:949]
        if _red_cloud_pixels(robe) >= 170 and pain_tendo_visible(gray):
            return 903 + int(x+w) - 55, cy
    return None


def _lightning_split_ring(hsv):
    # 奥义键会挡住整个脚环中段。两侧必须各露出一小段青弧，排除连成片的电光。
    zone = hsv[274:378, 764:951]
    cyan = cv2.inRange(zone, (85, 50, 124), (104, 255, 255))
    if not 120 <= cv2.countNonZero(cyan) <= 1250:
        return None
    spots = cv2.connectedComponentsWithStats(cyan)[2][1:]
    left = []
    right = []
    for x, y, w, h, n in spots:
        if not 4 <= w <= 42 or not 7 <= h <= 36 or n < 22:
            continue
        x, y = 764 + int(x), 274 + int(y+h//2)
        if 780 <= x and 810 <= x+w <= 833:
            left.append((x, y, n))
        if 890 <= x <= 910 and x+w <= 941:
            right.append((x+int(w), y, n))
    for x, y, n in left:
        for u, v, m in right:
            if 95 <= u-x <= 141 and abs(y-v) <= 12 and n+m >= 128 and 298 <= (y+v)//2 <= 345:
                row = (y+v)//2
                line = cv2.inRange(hsv[row-16:row+17, :760], (93, 96, 125), (114, 255, 255))
                if np.count_nonzero(line, axis=1).max() < 160:
                    return (x+u)//2, row
    return None


def _lightning_at_attack(hsv):
    # 贴到右下角时普攻键会遮住脚环上沿。校验下弧两端和中央空隙，排除横贯场地的电弧。
    area = hsv[473:528, 748:]
    cyan = cv2.inRange(area, (85, 64, 158), (100, 255, 255))
    if cv2.countNonZero(cyan) < 385:
        return None
    rim = _attack_arc()
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    if score < .45:
        return None
    part = cyan[y:y+32, x:x+115]
    arc = part & rim
    if (min(cv2.countNonZero(arc[:, :45]), cv2.countNonZero(arc[:, -45:])) < 90
            or cv2.countNonZero(arc[19:]) < 100 or cv2.countNonZero(part[:15, 25:90]) > 70):
        return None
    core = area[y:y+32, x:x+115]
    bright = cv2.inRange(core, (85, 139, 165), (99, 255, 255))
    if cv2.countNonZero(bright & rim) >= 240 and cv2.countNonZero(part) <= 1010:
        return int(805+x), int(482+y)
    return None


def _lightning_between_skills(hsv, gray):
    # 我爱罗站在奥义和普攻之间时，脚环会被按键分开。复核两侧青弧和上方的红袍。
    band = cv2.inRange(hsv[337:423, 790:], (85, 70, 141), (101, 255, 255))
    if cv2.countNonZero(band) < 380 or not gaara_visible(gray):
        return None
    arcs = [(790+int(x+w//2), 337+int(y+h//2)) for x, y, w, h, size in cv2.connectedComponentsWithStats(band)[2][1:]
            if 15 <= w <= 53 and 10 <= h <= 38 and 132 <= size <= 832]
    for x, y in arcs:
        for u, v in arcs:
            if not (65 <= u-x <= 99 and abs(y-v) <= 11):
                continue
            cx, cy = (x+u)//2, (y+v)//2
            if 354 <= cy <= 406 and _red_cloud_pixels(hsv[cy-134:cy-35, cx-70:cx+58]) >= 420:
                return cx, cy
    return None


def _lightning_by_gourd(hsv, gray):
    # 普攻键只露出脚环侧弧。用弧线上方的葫芦和红衣复查角色。
    band = cv2.inRange(hsv[404:475, 730:950], (85, 70, 144), (101, 255, 255))
    if cv2.countNonZero(band) < 65:
        return None
    for x, y, w, h, n in cv2.connectedComponentsWithStats(band)[2][1:]:
        if not (7 <= w <= 46 and 8 <= h <= 35 and 65 <= n <= 570):
            continue
        cx, cy = 730 + int(x+w//2), 404 + int(y+h//2)
        if 756 <= cx <= 820:
            cx += 48
        elif 904 <= cx <= 943:
            cx -= 48
        else:
            continue
        if cy < 418:
            continue
        gourd = cv2.inRange(hsv[cy-155:cy-62, cx-70:cx-18], (8, 38, 148), (22, 96, 242))
        if (cv2.countNonZero(gourd) >= 1050 and _red_cloud_pixels(hsv[cy-165:cy-123, cx-34:cx+22]) >= 180
                and _red_cloud_pixels(hsv[cy-102:cy-42, cx-40:cx+12]) >= 380 and gaara_visible(gray)):
            return cx, cy
    return None


def _lightning_above_ultimate(hsv, gray):
    # 奥义挡住脚环中间时，看两侧短弧，同时确认我爱罗的头发和衣服。
    band = cv2.inRange(hsv[283:323, 777:948], (85, 64, 140), (101, 255, 255))
    left, right = band[:, :57], band[:, 114:]
    a, b = cv2.countNonZero(left), cv2.countNonZero(right)
    if min(a, b) < 22 or a+b < 135 or cv2.countNonZero(band[:, 57:114]) > 72:
        return None
    ly, lx = np.nonzero(left)
    ry, rx = np.nonzero(right)
    x1, y1 = 777 + lx.mean(), 283 + ly.mean()
    x2, y2 = 891 + rx.mean(), 283 + ry.mean()
    if not 76 <= x2-x1 <= 116 or abs(y2-y1) > 9:
        return None
    x, y = round((x1+x2)/2), round((y1+y2)/2)
    if (_red_cloud_pixels(hsv[y-163:y-124, x-18:x+45]) >= 180
            and _red_cloud_pixels(hsv[y-82:y-12, x-55:x+45]) >= 420 and gaara_visible(gray)):
        return x, y
    return None


def _lightning_behind_attack(hsv, enemy):
    # 天道紧贴右侧时，上排技能键和下排普攻键都能挡住脚环。核对右侧短弧和橙发。
    if not enemy or enemy[0] > 600 or not 255 <= enemy[1] <= 485:
        return None
    cyan = cv2.inRange(hsv[260:476, 906:], (85, 75, 136), (101, 255, 255))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(cyan)[2][1:]:
        if not (6 <= w <= 29 and 4 <= h <= 35 and 36 <= area <= 370):
            continue
        cy = 260 + int(y+h//2)
        if abs(cy-enemy[1]) > 43:
            continue
        hair = cv2.inRange(hsv[cy-195:cy-112, 842:923], (4, 135, 119), (23, 255, 255))
        for _, _, hw, hh, size in cv2.connectedComponentsWithStats(hair)[2][1:]:
            if 13 <= hw <= 33 and 8 <= hh <= 26 and 95 <= size <= 510:
                return 906 + int(x+w//2) - 47, cy
    near = _lightning_lower_arc(hsv, enemy[1])
    if near or enemy[1] > 443:
        return near
    # 首领在上排时，复核技能键压住的浅色脚环，避免角色停在正下方空打。
    cyan = cv2.inRange(hsv[431:522, 470:824], (85, 64, 158), (100, 255, 255))
    if cv2.countNonZero(cyan) >= 130:
        feet = _feet_at_skills(hsv, include_portrait=True)
        if feet and feet[1] >= 452 and feet[1]-enemy[1] >= 58:
            return feet
    return None


def _lightning_lower_arc(hsv, boss_y):
    # 在下排，奥义键还会挡住头部。只在首领同排时，核对普攻键右侧的青色亮斑和左下方的短弧。
    if boss_y < 415:
        return None
    bright = cv2.inRange(hsv[444:484, 904:944], (85, 117, 196), (99, 255, 255))
    if cv2.countNonZero(bright) < 74:
        return None
    for x, y, w, h, area in cv2.connectedComponentsWithStats(bright)[2][1:]:
        if not (10 <= w <= 26 and 7 <= h <= 22 and 74 <= area <= 280):
            continue
        cx, cy = 904 + int(x+w//2), 444 + int(y+h//2)
        if abs(boss_y-cy) > 32:
            continue
        arc = cv2.inRange(hsv[cy+12:cy+29, cx-36:cx-5], (84, 65, 127), (101, 255, 255))
        if 63 <= cv2.countNonZero(arc) <= 250:
            return cx-34, cy+3
    return None


def _lightning_edge(hsv, left):
    # 首领走出画面时只露出一小段红圈。把左边缘翻转，与普攻键右侧共用电光和贴边检查。
    edge = cv2.flip(hsv[:, :56], 1) if left else hsv[:, 904:]
    strip = edge[252:]
    red = cv2.inRange(strip, (0, 122, 140), (12, 255, 255)) | cv2.inRange(strip, (172, 122, 140), (179, 255, 255))
    return edge, red


def _lightning_edge_hint(hsv, player):
    # 只有一小段贴边红弧时无法确定距离。把方向交给场外箭头的连续两帧判断。
    def visible(left):
        edge, red = _lightning_edge(hsv, left)
        if cv2.countNonZero(red) < 200:
            return False
        joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 7), np.uint8))
        for x, y, w, h, n in cv2.connectedComponentsWithStats(joined)[2][1:]:
            if x+w != edge.shape[1] or not (12 <= w <= 46 and 20 <= h <= 49 and n >= 200):
                continue
            mid = int(y+h//2)
            row = 252 + mid
            if not 270 <= row <= 495 or cv2.countNonZero(red[mid-9:mid+10, -16:]) < 180:
                continue
            blue = cv2.inRange(edge[row-155:row-20], (96, 82, 115), (135, 255, 255))
            if cv2.countNonZero(blue) >= 260 and cv2.countNonZero(blue[-55:]) >= 110:
                return True
        return False

    left, right = visible(True), visible(False)
    if left != right:
        side = -1 if left else 1
        if not player or (player[0]-480)*side <= 230:
            return side


def _lightning_edge_boss(hsv, player=None, *, left=False):
    edge, red = _lightning_edge(hsv, left)
    if cv2.countNonZero(red) < 350:
        return None
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 7), np.uint8))
    for x, y, w, h, n in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if w < (22 if left else 30) or not 25 <= h <= 49 or n < 490:
            continue
        row = 252 + int(y+h//2)
        warm = cv2.inRange(edge[row-10:row+11], (14, 60, 210), (40, 235, 255))
        blue = cv2.inRange(edge[row-155:row-20], (96, 82, 115), (135, 255, 255))
        power = cv2.countNonZero(blue)
        if power < 300:
            continue
        if not left and power >= 540 and cv2.countNonZero(warm) >= 35:
            return 904 + int(x+w//2), row
        # 首领快出画时黄心和大半电光都被裁掉。只能沿同排追，且要确认红圈紧贴边界，电光连到脚边。
        mid = row - 252
        if (not player or abs(player[1]-row) > 49 or x+w != edge.shape[1]
                or cv2.countNonZero(blue[-55:]) < 140):
            continue
        # 左边露出半圈时，贴边处是黄心而非红弧。只在人物离边缘足够远时认作目标。
        if left and player[0] > 205 and w >= 35 and cv2.countNonZero(warm[:, -16:]) >= 120:
            return 0, row
        if x >= 8 and cv2.countNonZero(red[mid-9:mid+10, -16:]) >= 240:
            return (0 if left else hsv.shape[1]-1), row
    return None


def _lightning_by_controls(hsv, *, left):
    # 摇杆、替身和一技能会截断首领红圈。只在按键旁找残弧，并核对黄心及身体、腿部的电光。
    strip = hsv[403:483, left:left+191]
    red = cv2.inRange(strip, (0, 136, 152), (11, 255, 255)) | cv2.inRange(strip, (171, 136, 152), (179, 255, 255))
    if cv2.countNonZero(red) < 300:
        return None
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((4, 8), np.uint8))
    for x, y, w, h, n in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if not 42 <= w <= 118 or not 15 <= h <= 47 or n < 420:
            continue
        x, y = left + int(x+w//2), 403 + int(y+h//2)
        if not (left+26 <= x <= left+165 and 430 <= y <= 468):
            continue
        core = cv2.inRange(hsv[y-13:y+14, x-21:x+22], (11, 65, 207), (41, 243, 255))
        blue = cv2.inRange(hsv[y-172:y-23, x-39:x+40], (96, 90, 102), (135, 255, 255))
        if cv2.countNonZero(blue) < 950:
            continue
        if cv2.countNonZero(core) >= 135 and cv2.countNonZero(blue[-54:]) >= 170:
            return x, y
        # 摇杆压暗首领脚下的黄心，也会遮住腿部电光。只在摇杆下沿复核红圈和白腰带。
        if left == 75 and 112 <= x <= 212 and y >= 439 and w >= 70 and n >= 690:
            dim = cv2.inRange(hsv[y-10:y+11, x-20:x+22], (13, 93, 166), (33, 248, 255))
            belt = cv2.inRange(hsv[y-140:y-85, x-35:x+43], (0, 0, 168), (179, 68, 255))
            if cv2.countNonZero(dim) >= 285 and cv2.countNonZero(belt) >= 240:
                return x, y
    return None


def _lightning_boss_below_attack(hsv):
    # 下排的首领倒地时，普攻键盖住了身体和电光。按键下方仍会露出亮黄内圈和宽红弧。
    strip = hsv[455:531, 797:]
    red = cv2.inRange(strip, (0, 120, 143), (12, 255, 255)) | cv2.inRange(strip, (173, 120, 143), (179, 255, 255))
    if cv2.countNonZero(red) < 500:
        return None
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 9), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(joined)[2][1:]:
        if not (60 <= w <= 134 and 18 <= h <= 48 and y+h >= 45 and 650 <= area <= .75*w*h):
            continue
        core = strip[max(30, y-8):y+h, x:x+w]
        warm = cv2.inRange(core, (12, 58, 209), (39, 238, 255))
        if cv2.countNonZero(warm) >= 145:
            return 797 + int(x+w//2), 455 + int(y+h//2)
    return None


def _weak_lightning_boss(hsv):
    # 首领虚弱跪地时没有电光。白头巾和腰带之间是深蓝衣服，底下仍能看到一段红圈。
    lower = hsv[361:482, 48:912]
    white = cv2.inRange(lower, (0, 0, 130), (180, 73, 255))
    cloth = [(int(x+w//2)+48, int(y+h//2)+361)
             for x, y, w, h, area in cv2.connectedComponentsWithStats(white)[2][1:]
             if 90 <= area <= 680 and 14 <= w <= 38 and 11 <= h <= 33]
    for x1, y1 in cloth:
        for x2, y2 in cloth:
            if not (54 <= abs(x2-x1) <= 78 and 17 <= y2-y1 <= 36 and 437 <= y2 <= 458):
                continue
            x, y = (x1+x2)//2, y2+40
            torso = hsv[y2-34:y2+8, x-18:x+18]
            if cv2.countNonZero(cv2.inRange(torso, (105, 38, 23), (134, 210, 109))) < 780:
                continue
            feet = hsv[y-19:min(y+3, 494), x-52:x+53]
            red = (cv2.inRange(feet, (0, 105, 151), (11, 255, 255))
                   | cv2.inRange(feet, (173, 105, 151), (179, 255, 255)))
            if cv2.countNonZero(red) >= 95:
                return x, y
    return None


def _lightning_bottom_boss(hsv):
    # 下沿的首领名字会盖住红圈中心。只在字样上方找两段红弧，核对黄心和身上电光。
    strip = hsv[463:485, 370:543]
    red = cv2.inRange(strip, (0, 107, 171), (10, 255, 255)) | cv2.inRange(strip, (172, 107, 171), (179, 255, 255))
    joined = cv2.morphologyEx(red, cv2.MORPH_CLOSE, np.ones((5, 11), np.uint8))
    arcs = [(int(x), int(x+w)) for x, _, w, h, n in cv2.connectedComponentsWithStats(joined)[2][1:]
            if n >= 85 and 9 <= w <= 58 and h >= 6]
    for left, end in arcs:
        for start, right in arcs:
            if 72 <= right-left <= 118 and start-end >= 5:
                x = 370 + (left+right)//2
                warm = cv2.inRange(hsv[460:484, x-20:x+20], (10, 58, 194), (41, 245, 255))
                blue = cv2.inRange(hsv[344:476, x-55:x+56], (96, 85, 111), (135, 255, 255))
                if cv2.countNonZero(warm) >= 18 and cv2.countNonZero(blue) > 1200:
                    return x, 480
    return None


def _fire_skill_burst(mini, player):
    # 出招时，放射状蓝光会在脚环上方拼成假弧。真脚环下方很少再有长蓝光。
    x, y = player[0]//2, player[1]//2
    blue = cv2.inRange(mini[y-100:y+95, max(0, x-120):x+121], (97, 124, 185), (130, 255, 255))
    if cv2.countNonZero(blue[125:]) <= 450 or cv2.countNonZero(blue) > 5000:
        return False
    # 光束纵向穿过很多行，脚环只占一小段。
    width = np.count_nonzero(blue, axis=1)
    return np.count_nonzero(width > 8) >= 90


def _fire_pillar(hsv, player, enemy):
    # 技能键会遮住火柱中段，看起来也像脚下的黄心。跨场追击前查亮光是否一直延伸到按键下方。
    if not player or not enemy or enemy[0] - player[0] < 370:
        return False
    x, y = enemy[0]//2, enemy[1]//2
    if x < 365 or y > 165:
        return False
    bright = cv2.inRange(hsv[y-54:y+71, x-45:x+46], (12, 126, 224), (34, 255, 255))
    rows = np.count_nonzero(bright, axis=1)
    return cv2.countNonZero(bright[78:108]) >= 400 and np.count_nonzero(rows > 12) >= 90


def _fire_boss(hsv):
    # 地火和首领身上的火焰也会形成红弧。瞄准脚底偏白的黄心，确认外圈发亮、下方已经是地面。
    yellow = cv2.inRange(hsv, (17, 80, 225), (35, 177, 255))
    score = cv2.boxFilter(yellow, cv2.CV_32F, (20, 10)) / 255
    score[_playfield() == 0] = 0
    score[:131] = score[238:] = 0
    score[:, :15] = score[:, 467:] = 0
    for _ in range(4):
        _, density, _, (x, y) = cv2.minMaxLoc(score)
        if density < .33:
            break
        score[y-12:y+13, max(0, x-32):x+33] = 0
        base = hsv[y-5:y+9, max(0, x-25):x+26]
        glow = cv2.inRange(base, (0, 102, 215), (36, 255, 255))
        ground = hsv[y+11:y+21, max(0, x-16):x+17, 2]
        if density < .99 and (ground < 177).mean() > .44 and glow.mean() > 80:
            return 2*x, 2*y
    return None


@lru_cache(maxsize=1)
def _fire_rim():
    y, x = np.mgrid[-38:39, -119:120]
    radius = np.hypot(x / 99, y / 29)
    return ((radius > .77) & (radius <= 1.066)).astype(np.uint8)


def _fire_left_exit(screen, player):
    # 拿到左上赤炎散的瞬间，黑祸上沿只在右侧出现。角色在红区左缘时可以斜走出去。
    x, y = player
    if not (320 < x < 420 and y < 303):
        return False
    patch = screen[:24]
    red = cv2.subtract(patch[:, :, 2], patch[:, :, 1]).astype(np.int16)
    rise = red[4:]-red[:-4]

    def top_edge(level):
        edge = (rise >= level) & (rise <= 62)
        right = (edge[:, 360:850].mean(1) > .32) & (edge[:, 360:530].mean(1) > .3)
        return bool((right & (edge[:, 145:290].mean(1) < .15)).any())

    if top_edge(19):
        return True
    # 红区会闪烁。上边缘很淡时，还要核对卷轴左侧连续的竖直分界线。
    if not top_edge(10):
        return False
    patch = screen[150:251, 295:334]
    side = cv2.subtract(patch[:, :, 2], patch[:, :, 1]).astype(np.int16)
    return bool((np.count_nonzero(side[:, 15:] - side[:, :-15] >= 10, axis=0) >= 70).any())


def _fire_landing(hsv):
    """返回砸地前暗红椭圆的中心。"""
    red = cv2.inRange(hsv[87:], (0, 185, 66), (9, 255, 190))
    field = cv2.copyMakeBorder(red, 0, 26, 100, 100, cv2.BORDER_CONSTANT)
    rim = _fire_rim()
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(field, rim, cv2.TM_CCOEFF_NORMED))
    x, y = 2*(x+rim.shape[1]//2-100), 2*(y+rim.shape[0]//2+87)
    if score >= .40:
        return x, y


def _fire_circle(hsv, player):
    circle = _fire_landing(hsv)
    if circle:
        x, y = circle
        if np.hypot((player[0]-x) / 180, (player[1]-y) / 68) < 1:
            return circle


def _covered_fire_center(hsv, row):
    # 暗红圈的下弧也会被认成火带。先排除真正的直边，再核对圈沿附近露出的一小段蓝弧。
    circle = _fire_landing(hsv)
    if not circle or abs(circle[1]-row) > 60 or _straight_fire_edge(hsv):
        return None
    cx, cy = circle
    y = cy//2
    for x in (cx//2-100, cx//2+100):
        if 70 < x < 410:
            patch = hsv[y+2:y+13, x-13:x+14]
            arc = cv2.inRange(patch, (85, 57, 157), (114, 255, 255))
            if cv2.countNonZero(arc & _playfield()[y+2:y+13, x-13:x+14]) >= 12:
                return cx


def _fire_lane_visible(hsv, player):
    # 背景里的熔岩裂缝也会连成红线。脚边已经染红或被技能闪光遮挡时仍躲避。
    x, y = player[0]//2, player[1]//2
    near = hsv[max(0, y-36):y+37, max(0, x-67):x+68]
    red = cv2.inRange(near, (0, 172, 74), (11, 255, 255))
    if np.mean((red > 0) | (near[:, :, 2] >= 205)) >= .18:
        return True
    return _straight_fire_edge(hsv)


def _straight_fire_edge(hsv):
    # 火带可能被角色挡住一部分。上下两条直边只要看清一条就保留预警。
    b, g, r = cv2.split(cv2.cvtColor(hsv[98:245, :410], cv2.COLOR_HSV2BGR))
    tint = cv2.subtract(r, cv2.max(b, g)).astype(np.int16)
    edge = tint[2:] - tint[:-2]
    return max((edge >= 30).sum(1).max(), (edge <= -30).sum(1).max()) >= 120


def _faint_lightning_lane(field):
    # 红带刚出现或变淡时接近地面颜色。只收整条约 48 像素高的预警，排除顶端山坡和大块技能特效。
    red = cv2.inRange(field, (0, 118, 85), (12, 255, 255))
    rows = (red > 0).sum(axis=1)
    band = np.flatnonzero(rows >= 160)
    if (len(band) >= 22 and band[0] > 0 and band[-1]-band[0] < 26
            and np.count_nonzero(rows > 75) <= 30):
        return 220 + int(band[0] + band[-1])


def _bottom_lightning_lane(hsv):
    # 最下排放电横穿首领血条。忽略血条和边框，只在上下都露出宽红带、
    # 两侧外沿相距约 48 像素时补回预警。这里使用半尺寸画面。
    red = cv2.inRange(hsv[210:, :375], (0, 118, 85), (12, 255, 255))
    rows = (red > 0).sum(axis=1)
    rows[35:46] = 0
    band = np.flatnonzero(rows >= 160)
    if (len(band) >= 11 and band[0] < 35 and 46 <= band[-1] < len(rows)-1
            and 21 <= band[-1]-band[0] <= 25):
        return 420 + int(band[0] + band[-1])


def _fire_lane(hsv, player=None, *, lightning=False):
    field = hsv[110:231, :375]
    red = cv2.inRange(field, (0, 145, 95), (8, 255, 255))
    rows = (red > 0).sum(axis=1)
    danger = np.flatnonzero(rows >= 132)
    if len(danger) < 7:
        if lightning:
            return _faint_lightning_lane(field) or _bottom_lightning_lane(hsv)
        return None
    # 雷霆的放电预警是一条平直窄带。天道等忍者的奥义能染红大半屏幕。
    if lightning and (danger[-1]-danger[0] > 30 or np.count_nonzero(rows > 75) > 36):
        return None
    row = 220 + int(danger[0] + danger[-1])
    # 只复核会触发闪避的窄红带。上下沿可能只露出一截，保留原判断。
    if (player and 240 < row < 440 and abs(row-player[1]) < 75
            and danger[-1]-danger[0] < 20 and not _fire_lane_visible(hsv, player)):
        return None
    return row


def _fire_curse(hsv, player):
    """黑祸紫条从右向左填充。用右端估计所在排，不能代替脚环精确瞄准。"""
    if player:
        x, y = player
        left, top = max(0, x-55), y-210
        region = hsv[top:y-108, left:x+56]
    else:
        left, top = 40, 95
        region = hsv[95:365, 40:915]
    mask = cv2.inRange(region, (131, 92, 43), (159, 255, 204))
    return tuple((int(left+x+w-32), int(top+y+170))
                 for x, y, w, h, area in cv2.connectedComponentsWithStats(mask)[2][1:]
                 if (15 if player else 30) <= w <= 75 and 3 <= h <= 8 and area > .65*w*h)


def _ultimate_ready(hsv):
    # 未满时是蓝色菱形。四格都变成金色才向结界折返，避免把单格亮光当作蓄满。
    gold = cv2.inRange(hsv[38:48, 52:92], (10, 95, 192), (42, 255, 255))
    return bool((np.count_nonzero(gold.reshape(10, 4, 10), axis=(0, 2)) >= 12).all())


def _blue_points(hsv):
    # 未蓄满时亮格从左到右连续排列。特效遮住任一空格，宁可等下一帧。
    gauge = hsv[38:48, 52:92]
    bright = cv2.inRange(gauge, (78, 23, 185), (118, 255, 255))
    empty = cv2.inRange(gauge, (90, 88, 42), (129, 255, 152))
    on = np.count_nonzero(bright.reshape(10, 4, 10), axis=(0, 2)) >= 17
    dim = np.count_nonzero(empty.reshape(10, 4, 10), axis=(0, 2)) >= 7
    n = int(on.sum())
    if n < 4 and on[:n].all() and dim[n:].all():
        return n
    return None


def _ultimate_casting(hsv):
    # 奥义放出后金点会短暂重现。按钮变灰并且左侧出现大幅黑边白字，才确认正在放奥义。
    # 单看按钮会混入冷却中的画面，刚攒满时按钮还会闪白。
    gray = cv2.inRange(hsv[302:342, 837:877], (0, 0, 53), (180, 49, 176))
    if cv2.countNonZero(gray) < 800:
        return False
    title = hsv[90:320, 169:396]
    white = cv2.inRange(title, (0, 0, 221), (180, 38, 255))
    dark = cv2.inRange(title, (0, 0, 0), (180, 255, 44))
    return cv2.countNonZero(white) >= 9000 and cv2.countNonZero(dark) >= 8000


def _red_length(strip):
    # 技能闪光和查克拉动画会盖住中间，不能把缺口算成掉血。
    red = cv2.inRange(strip, (2, 130, 94), (17, 255, 255))
    filled = np.count_nonzero(red, axis=0) >= 2
    length = int(filled.sum())
    return length if filled[:length].all() else 0


def _hit_from(hsv, *, water):
    # 陨石的白条约一成血宽。水牢只看剩一列红色时紧跟的短白条。右侧仍须是暗槽。
    strip = hsv[30:34, 55:133]
    length = _red_length(strip)
    if not length or (water and length != 1):
        return None
    pale = cv2.inRange(strip, (0, 0, 145), (180, 87, 255))
    xs = np.flatnonzero(np.count_nonzero(pale, axis=0) >= 2)
    low, high = (2, 7) if water else (6, 11)
    if not low <= len(xs) <= high or not length <= xs[0] <= length+2:
        return None
    # 残血只剩一列红色时，白色拖尾必须紧贴这一列，才能估计受击前的血量。
    if length == 1 and xs[0] != 1:
        return None
    end = int(xs[-1])+1
    if end-xs[0] != len(xs) or np.count_nonzero(strip[:, end:, 2] > 146) > 4:
        return None
    return round(100 * end / strip.shape[1])


def _player_hp(hsv):
    strip = hsv[30:34, 55:133]
    length = _red_length(strip)
    if length < 2:
        return None
    # 战场火光会透过空血槽。亮红条后连着至少三列暗红时，等清晰帧再判断掉血。
    if (length >= 6 and strip[:, length-3:length, 2].max() < 150
            and strip[:, :length-3, 2].max() >= 190):
        return None
    # 查克拉点亮时的橙光会和残血连成一条，甚至把 5% 读成 53%。
    # 血条下沿本应是暗边，整段被照亮时等下一帧。
    if np.count_nonzero(hsv[36, 55:100, 2] > 165) >= 24:
        return None
    tail = strip[:, length:, 2]
    if np.count_nonzero(tail > 146) > 8:
        return None
    # 奥义大字的黑边可能正好截断满血条。空血槽是暗红色，右侧也没有大片白色笔画。
    if (np.count_nonzero(tail < 14) > 48
            and cv2.countNonZero(cv2.inRange(hsv[10:50, 133:210], (0, 0, 222), (180, 44, 255))) > 100):
        return None
    return round(100 * length / strip.shape[1])


def _bar_percent(hsv, bars, offset=(0, 0)):
    """底部大血条从右向左填充。红、黄、橙三色叠放，白色受击闪光和拖尾不计。"""
    if not bars:
        return None
    # 跟着倍率数字取血条中间三行，避免镜头晃动时把黑色边框当作血条已空。
    dx, dy = offset
    band = hsv[499+dy:502+dy, 184+dx:550+dx].astype(np.int16)
    h, s, v = cv2.split(band)
    hues = (5, 21, 13)

    def color(n):
        return (abs(h - hues[n % 3]) <= 3) & (s >= 150) & (v >= 145)

    filled = color(bars)
    if bars > 1:
        below = color(bars - 1)
    else:
        below = v < 100
        # 最后一管左边是半透明底板，会透出水牢的草地和罡体的冰面。
        # 右侧仍能看到一段黄条时才放宽底色，白色受击拖尾仍不参与读数。
        if filled.mean() >= .04:
            below |= (h >= 36) & (h <= 119) & (s >= 20) & (v < 178)
    if (filled | below).mean() < .96:
        return None
    split = round(band.shape[1] * (1 - filled.mean()))
    if filled[:, :split].sum() + below[:, split:].sum() > filled.size * .035:
        return None
    return round(float(filled.mean()) * 100)


def _crossed_boss_icon(hsv, offset):
    """首领头像上红叉的两端和斜笔。随血条移动，排除右侧也整片变红的特效。"""
    dx, dy = offset
    icon = hsv[456+dy:496+dy, 540+dx:592+dx]
    red = cv2.inRange(icon, (0, 175, 171), (8, 255, 255))
    red |= cv2.inRange(icon, (174, 175, 171), (179, 255, 255))
    return (cv2.countNonZero(red[3:15, 4:18]) >= 70
            and cv2.countNonZero(red[9:19, 36:47]) >= 50
            and cv2.countNonZero(red[22:30, 20:29]) >= 30
            and cv2.countNonZero(red[31:39, 9:20]) >= 12
            and cv2.countNonZero(red[19:27, 41:51]) < 12)


def _empty_final_bar(hsv, offset):
    dx, dy = offset
    # 最后一管清空后仍会透出场地颜色。只看灰暗的空槽，残留黄条或亮色拖尾时继续观察。
    band = hsv[499+dy:502+dy, 184+dx:550+dx]
    yellow = cv2.inRange(band, (18, 150, 145), (24, 255, 255))
    return not cv2.countNonZero(yellow) and float((band[:, :, 2] < 130).mean()) >= .96


def _water_tendo_x(hsv):
    # 右下血条和替身键会盖住脚环。用橙发、护额和深色衣领复核天道在下排。
    hair = cv2.inRange(hsv[274:380, 474:734], (6, 151, 173), (22, 255, 255))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(hair)[2][1:]:
        if not (16 <= w <= 30 and 10 <= h <= 22 and area >= .48*w*h):
            continue
        cx, top = int(474+x+w//2), int(274+y+h)
        band = hsv[top-2:top+8, cx-18:cx+19, 2]
        collar = hsv[top+14:top+45, cx-26:cx+27]
        if (cv2.countNonZero(cv2.inRange(band, 0, 117)) >= 90
                and cv2.countNonZero(cv2.inRange(collar, (0, 0, 8), (179, 200, 139))) >= 900):
            return cx
    return None


def _water_edge_x(hsv, bubbles_x):
    # 技能键会遮住从右侧进入的上排气泡，等泡群离开按钮再判断。
    if bubbles_x >= 730:
        return None
    # 脚环几乎全在画面外时，只剩贴底的上弧。排除两侧河水和角色周围的大片蓝光。
    blue = cv2.inRange(hsv[510:], (83, 59, 148), (101, 255, 255))
    parts = [(x, x+w, area) for x, y, w, h, area in cv2.connectedComponentsWithStats(blue)[2][1:]
             if y >= 9 and y+h >= 26 and 6 <= w <= 85 and h >= 2 and area >= 15]
    if not parts:
        return None
    left, right = min(p[0] for p in parts), max(p[1] for p in parts)
    area = sum(p[2] for p in parts)
    x = int((left+right)//2)
    if not (85 <= x <= 875 and 15 <= right-left <= 115 and 45 <= area <= 390):
        return None
    if cv2.countNonZero(blue[:, x-84:x+85]) > area+135:
        return None
    body = hsv[422:501, x-39:x+40]
    if (cv2.countNonZero(cv2.inRange(body[:, :, 2], 0, 94)) > 1700
            and cv2.countNonZero(cv2.inRange(body, (82, 50, 148), (102, 255, 255))) < 145):
        return x
    return None


def _water_feet_behind_bar(hsv):
    # 最下排的脚环会被首领血条切成两段。下方只露出一小截亮青色弧线，
    # 血条上方的同侧还要有侧弧，避免把河水或整片技能光当成脚环。
    cyan = cv2.inRange(hsv[466:], (86, 140, 156), (97, 255, 255))
    strip = cv2.morphologyEx(cyan[46:, 144:540], cv2.MORPH_CLOSE, np.ones((3, 9), np.uint8))
    for x, y, w, h, area in cv2.connectedComponentsWithStats(strip)[2][1:]:
        if y <= 2 and 32 <= w <= 72 and 3 <= h <= 9 and 47 <= area <= 285:
            center = 144 + int(x + w//2)
            arc = cyan[:28, center-63:center+64]
            if (60 <= cv2.countNonZero(arc) < 720
                    and max(cv2.countNonZero(arc[:, :42]), cv2.countNonZero(arc[:, -42:])) >= 45):
                return center, 495
    return None


@lru_cache(maxsize=1)
def _skill_foot_rim():
    y, x = np.ogrid[-21:22, -61:62]
    return (np.abs(np.hypot(x/54, y/19)-1) < .17).astype(np.uint8)


def _feet_at_skills(hsv, *, lightning=False, include_portrait=False):
    # 替身与一技能会挡住下弧，出招白光还会把青色冲淡。一般要求左右两弧都贴合扁圆。
    left = 470 if include_portrait else 552
    cyan = cv2.inRange(hsv[386:522, left:824], (85, 64, 158), (100, 255, 255))
    if not include_portrait:
        cyan[:, :24] = 0  # 首领头像
    rim = _skill_foot_rim()
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(cyan, rim, cv2.TM_CCOEFF_NORMED))
    if score >= (.22 if include_portrait else .30):
        feet = cyan[y:y+43, x:x+123]
        arc = feet & rim
        # 水花也能在按钮边缘拼出弧线。再看环上方有没有角色下半身的暗部。
        cx, cy = left+61+x, 407+y
        legs = hsv[cy-70:cy-24, cx-62:cx+62, 2]
        # 横向电弧偶尔也会绕过按钮。沿用雷霆对亮青色的要求。
        if lightning:
            base = hsv[cy-21:cy+22, cx-61:cx+62]
            if cv2.countNonZero(cv2.inRange(base, (85, 150, 155), (98, 255, 255))) < 300:
                return None
        right = cv2.countNonZero(arc[:, -35:])
        upper, lower = cv2.countNonZero(arc[:20]), cv2.countNonZero(arc[23:])
        whole = score >= .30 and min(cv2.countNonZero(arc[:, :35]), right) >= 60 and min(upper, lower) >= 80
        # 黑圈换边时，头像或技能键会遮住左半边。复核右下弧和遮挡处图标的明暗变化。
        clipped = (include_portrait and cy >= 470 and (cx <= 590 or cx >= 730)
                   and upper >= 16 and min(right, lower) >= 130
                   and cv2.countNonZero(arc) >= .75*cv2.countNonZero(feet)
                   and hsv[450:490, cx-19:cx+19, 2].std() >= 45)
        if ((whole or clipped) and feet[13:30, 20:102].mean() < 50
                and cv2.countNonZero(cv2.inRange(legs, 15, 109)) > .35*legs.size):
            return cx, cy
    return None


def _water_jet(hsv, player):
    """水柱在角色附近形成一束从画面上缘延伸到河面的窄蓝光。"""
    x = player[0]
    blue = cv2.inRange(hsv[40:237, max(0, x-150):x+150], (86, 55, 218), (111, 204, 255))
    width = np.count_nonzero(blue, axis=1)
    if np.count_nonzero((width >= 9) & (width <= 65)) < 150:
        return False
    # 水龙和奥义的蓝光很宽，零散水花则无法连续覆盖同一列。
    columns = np.count_nonzero(blue, axis=0)
    span = np.flatnonzero(columns > 36)
    return bool(columns.max() >= 100 and 30 <= np.ptp(span) < 120)


def _lower_bubbles(hsv, *, min_bottom=0):
    """下排飘来的黄绿色小泡会把角色抓起来吸血。用成群的小圆环定位，排除零星水花。"""
    bright = cv2.inRange(hsv[258:466], (20, 24, 198), (63, 209, 255))
    closed = cv2.morphologyEx(bright, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    centers = []
    lowest = 0
    for contour in cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if (12 <= w <= 29 and 12 <= h <= 27 and .76 <= w/h <= 1.32
                and cv2.contourArea(contour) > .46*w*h):
            centers.append(x + w//2)
            lowest = max(lowest, 258 + y + h//2)
    if lowest >= min_bottom and len(centers) >= 5 and 60 < max(centers)-min(centers) < 480:
        center = sorted(centers)[len(centers)//2]
        # 上排泡群的下沿也会落入此区域。只有底下没有独立小泡、正上方又
        # 确认了同一簇时才排除，避免从安全的下方主动走进上排。
        if lowest <= 340:
            upper = _upper_bubbles(hsv)
            if upper is not None and abs(center-upper) < 160:
                return None
        return center
    return None


@lru_cache(maxsize=2)
def _faint_bubble_rim(radius):
    # 透明气泡的左上角比其余泡边更亮。
    pad = radius + 4
    y, x = np.ogrid[-pad:pad+1, -pad:pad+1]
    rim = np.exp(-.5*((np.hypot(x, y)-radius)/1.02)**2)
    light = np.exp(-((y+.6*radius)**2+(x+.5*radius)**2)/10)
    shape = rim*(1+1.25*light)
    return np.uint8(shape*(250/shape.max()))


def _faint_bubbles(hsv, *, upper):
    # 下排刚出现的泡群还没变黄，上排的泡群会在奥义淡出时贴近玩家。
    # 先确认仍能看见草地或河水，排除奥义中的发光碎石。
    floor = cv2.inRange(hsv[230:441, :600], (33, 53, 47), (103, 255, 247))
    if cv2.countNonZero(floor) < (.12 if upper else .18)*floor.size:
        return None
    value = hsv[83:263, :, 2] if upper else hsv[287:467, :, 2]
    rim = _faint_bubble_rim(8 if upper else 6)
    scores = cv2.matchTemplate(value, rim, cv2.TM_CCOEFF_NORMED)
    peaks = cv2.dilate(scores, np.ones((13, 13), np.uint8))
    y, x = np.nonzero((scores >= .5) & (scores == peaks))
    if len(x) < 7:
        return None
    # 伤害数字和技能按钮明暗差大，且常排成一条横线。
    size = len(rim)
    valid = np.array([5 <= cv2.meanStdDev(value[j:j+size, i:i+size])[1][0, 0] <= 57 for j, i in zip(y, x)])
    x, y = x[valid], y[valid]
    if len(x) >= 7 and 75 < np.ptp(x) < 430 and np.ptp(y) > 62 and scores[y, x].max() > .58:
        return int(np.median(x)) + size//2
    return None


@lru_cache(maxsize=1)
def _small_bubble_rim():
    axis = np.arange(-12, 13)
    return (np.abs(np.hypot(axis[:, None], axis) - 8.5) <= 1.9).astype(np.uint8)


def _upper_bubbles(hsv, *, right_edge=False):
    # 瀑布和树叶会把上排小泡连在一起。找成群的绿白细环，排除金色伤害数字。
    field = hsv[72:263]
    green = cv2.inRange(field, (35, 20, 177), (90, 235, 255))
    bright = green | cv2.inRange(field, (0, 0, 226), (179, 54, 255))
    scores = cv2.matchTemplate(bright, _small_bubble_rim(), cv2.TM_CCOEFF_NORMED)
    peaks = cv2.dilate(scores, np.ones((15, 15), np.uint8))
    centers = np.nonzero((scores >= .4) & (scores == peaks))[1]
    if len(centers) >= 8 and 60 < centers.max()-centers.min() < 480:
        return int(np.median(centers)) + 12
    # 奥义结束时泡边变淡。放宽轮廓要求时要在每个圆环内核对绿色，排除白色技能字和伤害数字。
    y, x = np.nonzero((scores >= .35) & (scores == peaks))
    if len(x) < (5 if right_edge else 8):
        return None
    colored = np.array([cv2.countNonZero(green[j+2:j+23, i+2:i+23]) >= 80 for j, i in zip(y, x)])
    centers = x[colored]
    if len(centers) >= 8 and np.ptp(centers) >= 480:
        # 两排相向经过时，下排顶部也会进入视野。只用画面上方的泡群定位。
        centers = x[colored & (y < 135)]
    if len(centers) >= 8 and 60 < np.ptp(centers) < 480:
        return int(np.median(centers)) + 12
    # 从右边进场时只露出半簇。限制在右上角，至少有五个绿环、分布在不同行，
    # 且有一个轮廓清楚。是否向玩家靠近由战斗策略再核对。
    if right_edge:
        edge = colored & (x >= 688)
        if (np.count_nonzero(edge) >= 5 and x[edge].max() >= 888 and np.ptp(x[edge]) > 60
                and np.ptp(y[edge]) > 55 and scores[y[edge], x[edge]].max() >= .42):
            return int(np.median(x[edge])) + 12
    return None


@lru_cache(maxsize=1)
def _bubble_rim():
    # 480 × 270 画面中升空的水泡半径约 50 像素，中央可以看见角色和背景。
    axis = np.arange(-54, 55)
    return (np.abs(np.hypot(axis[:, None], axis) - 46.5) < 4).astype(np.uint8)


def _water_prison_by_falls(hsv, feet, x, w, bottom):
    # 上排水牢有时和瀑布连成一片。保留至少约一半像素呈青白色的列，重新量水牢的宽度。
    clip = hsv[:bottom, x:x+w]
    cyan = cv2.inRange(clip, (78, 39, 197), (98, 255, 255))
    white = cv2.inRange(clip, (0, 0, 224), (179, 60, 255))
    band = np.flatnonzero(np.count_nonzero(cyan | white, axis=0) > bottom*.48)
    if not 120 <= len(band) <= 170 or band[-1]-band[0] > 178:
        return False
    left, right = band[0], band[-1]+1
    if feet and not x+left-22 <= feet[0]//2 <= x+right+22:
        return False
    # 水龙弹炸开时中心几乎全白，瀑布则缺少白色漩涡。
    color = cv2.countNonZero(cyan[:, left:right])
    return (cv2.countNonZero(cyan[:40, left:right]) > 1600 and color >= 8500
            and 3000 < cv2.countNonZero(white[:, left:right]) < color*.8)


def _bubble(hsv, feet=None):
    """蓝色水牢和黄绿色浮泡都能盖住脚底，按整片轮廓判断，排除漂字和散落的小泡。"""
    def shapes(low, high):
        mask = cv2.inRange(hsv, low, high)
        mask[:40] = 0
        closed = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
        return cv2.connectedComponentsWithStats(closed)[2][1:]

    for x, y, w, h, area in shapes((80, 39, 197), (115, 255, 255)):
        if (y == 40 and 100 <= h <= 155 and w >= h*1.5 and area > 10000
                and _water_prison_by_falls(hsv, feet, x, w, y+h)):
            return True
        if not (115 <= h <= 212 and .8*h < w < 1.5*h and area > 7600):
            continue
        # 水龙弹炸开也会出现圆顶。脚环明确在水花另一侧时，不用替身。
        # 画面宽 480，脚环坐标按 960 计，给两侧各留半个脚环的余量。
        if feet and not x-22 <= feet[0]//2 <= x+w+22:
            continue
        # 水龙弹有大片蓝光，但没有水牢上半部连续的青白色漩涡。
        # 只查上部，避免技能按钮挡住下缘时漏掉真水牢。
        top = hsv[y:y+int(h*.72), x:x+w]
        cyan = cv2.inRange(top, (78, 39, 197), (98, 255, 255))
        white = cv2.inRange(top, (0, 0, 224), (179, 60, 255))
        blue = cv2.inRange(top, (99, 61, 200), (115, 255, 255))
        if cv2.countNonZero(blue)*5 > cv2.countNonZero(cyan):
            continue
        density = cv2.boxFilter(cyan | white, cv2.CV_32F, (72, 72), borderType=cv2.BORDER_CONSTANT)
        if density.max() > .85*255 and (area > .44*w*h or cv2.countNonZero(white) > 2400):
            # 奥义爆炸边缘也像蓝色水牢，但单帧白光能盖住整屏的五分之一。
            # 只排除这次蓝色轮廓，仍检查周围有没有把人举起来的黄绿色泡。
            flash = cv2.inRange(hsv, (0, 0, 244), (179, 30, 255))
            if cv2.countNonZero(flash) > .20 * flash.size:
                continue
            return True
    for x, y, w, h, area in shapes((24, 36, 205), (59, 255, 255)):
        # 黄绿色浮泡中间透出人物，爆炸特效则是实心黄光或白色闪光。
        if 127 <= h <= 222 and .45*h < w < .91*h and 3600 < area < .46*w*h:
            top = hsv[y:y+h//2, x:x+w]
            if cv2.countNonZero(cv2.inRange(top, (0, 0, 228), (179, 60, 255))) < 1600:
                return True
    # 吸血时的浮泡比水牢小，边缘也薄，按整圈弧线核对以排除零散泡沫。
    rim = cv2.inRange(hsv, (24, 22, 194), (94, 255, 255))
    rim |= cv2.inRange(hsv, (0, 0, 229), (179, 55, 255))
    ring = _bubble_rim()
    if cv2.minMaxLoc(cv2.matchTemplate(rim, ring, cv2.TM_CCOEFF_NORMED))[1] > .40:
        return True
    # 上排浮泡会把人物举出画面，地上仍能看见脚环。只在顶边补查下半圈，
    # 同时要有黄绿色弧线，排除奥义动画中的白光。
    arc = ring[54:]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(rim[:109], arc, cv2.TM_CCOEFF_NORMED))
    if score < .40:
        return False
    patch = hsv[y:y+arc.shape[0], x:x+arc.shape[1]]
    green = cv2.inRange(patch, (36, 40, 180), (85, 240, 255))
    return cv2.countNonZero(green & arc) >= 190


def at_ice_spawn(player: Point | None) -> bool:
    return player is not None and 220 <= player[0] <= 380 and 320 <= player[1] <= 365


def observe(screen, gray, realm):
    hsv = cv2.cvtColor(screen, cv2.COLOR_BGR2HSV)
    mini = cv2.cvtColor(cv2.resize(screen, (480, 270), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    cue = yin_yang(hsv) if realm == '阴阳秘境' else battle_cue(gray, realm)
    poison = realm == '毒风秘境'
    wall, outside, wall_top = _wall(screen) if poison else (None, None, False)
    barriers = barrier_targets(screen) if realm == '罡体秘境' else ()
    barrier = barriers[0] if barriers else None
    armor = armor_drop(gray, hsv) if realm == '落岩秘境' else None
    if armor:
        # 蓝色底座也有光圈。先遮掉道具再找人物，避免追着掉落物的坐标反向走。
        x, y = armor[0]//2, armor[1]//2
        mini[y-34:y+13, max(0, x-25):x+26] = 0
    if barrier:
        x, y = barrier[0]//2, barrier[1]//2
        mini[max(0, y-100):y-18, max(0, x-33):x+33] = 0
    ring = _ring(mini, True, wall, outside, icy=realm == '罡体秘境', barrier=barrier,
                 lightning=realm == '雷霆秘境')
    player = ring
    trapped = False
    if realm == '罡体秘境':
        # 右侧技能键会把冰墙底座截成蓝弧。淡脚环要核对完整轮廓，仍可辨认墙前的玩家。
        bases = tuple(w for w in barriers if w == barrier or 760 <= w[0] <= 855)
        feet = _saturated_ring(hsv, player, *bases, icy=True)
        player = feet or _ice_faded_ring(hsv, player, barrier) or _ice_ring_at_bar(hsv, barrier)
        if player and len(barriers) == 2 and abs(player[0]-barriers[1][0]) <= 160:
            barrier = barriers[1]
    if realm == '水牢秘境':
        # 上方水岸常把瓶子底座、瀑布和技能水花连成蓝弧，不能拿来调整站位。
        if player and player[1] < 274:
            player = None
        # 技能键旁的脚环可能只露出下弧。淡色脚环仍可用于走位，不用它排除水牢。
        feet = _saturated_ring(hsv, player)
        player = feet or player
        if player:
            # 开奥义的放射蓝光会一直延伸到人物身上，脚下的细环不会。
            x, y = player
            patch = hsv[y-38:y+6, max(0, x-38):x+39]
            if cv2.inRange(patch, (89, 180, 175), (98, 255, 255)).mean() > .15*255:
                feet = player = None
        trapped = _bubble(mini, feet)
    bolt_y = None
    if realm == '雷霆秘境':
        player, bolt_y = _lightning_position(hsv, player)
    if realm == '阴阳秘境':
        player = _yin_yang_player(hsv, mini, player, cue)
    if realm in ('落岩秘境', '烈炎秘境'):
        # 两张图的地面都偏暖，技能键旁被遮住的青色下弧仍能用。冰面不能用这个判据。
        player = _cyan_ring(hsv, player)
        if player and armor and abs(player[0]-armor[0]) < 60 and abs(player[1]-armor[1]) < 95:
            player = None
    if player is None and wall is not None:
        # 技能键会挡住墙内脚环，位移技能也可能穿墙。全屏补查青色下弧，避开墙外淡蓝的旋风。
        player = _saturated_ring(hsv, None) or _cyan_ring(hsv, None)
        # 两排施术法阵约在 y=290、390，受击时会下移约 45 像素，不能当作穿墙后的脚环。
        if (player and outside and abs(player[0]-wall-outside*320) < 76
                and 249 <= player[1] < 450):
            player = None
    fire = realm == '烈炎秘境'
    enemy = _fire_boss(mini) if fire else _ring(mini, False, min_red=_MIN_RED_PIXELS.get(realm))
    if fire and _fire_pillar(mini, player, enemy):
        enemy = None
    bars, bar_offset = locate_boss_bar(gray)
    statues = ()
    gaara = False
    if realm == '落岩秘境':
        gaara = gaara_visible(gray)
        mask = rock_mask_target(gray)
        enemy = mask or enemy or _rock_boss(mini)
        cast = _rock_cast(hsv) if cue in (None, 'statues') else None
        if gaara and not (cast or cue or mask) and bars in (3, 4, 5):
            cast = _rock_cast(hsv, through_sand=True)
        if gaara and cast and not (cue or mask):
            # 我爱罗放技能时的蓝光会一直射到屏幕上方。首领举手的两团蓝光只在手边。
            # 只数窄光束，排除横跨天空的蓝色光晕。
            x = cast[0]
            rays = cv2.inRange(hsv[55:183, max(0, x-120):x+121], (96, 75, 105), (132, 255, 255))
            widths = np.count_nonzero(rays, axis=1)
            if np.count_nonzero((widths >= 5) & (widths <= 60)) >= 60:
                cast = None
        # 石像受击时整座闪白。右上仍写着“石像”且首领面具没出现，忽略奥义里的假红圈和蓝光。
        if not mask and (enemy or cast) and stone_label_visible(gray):
            enemy = cast = None
        # 奥义闪光也可能分成两团。面具或召唤所在排的红圈能确认首领位置。
        # 其他排的红圈可能是技能特效，双手清晰时以手下方的落点为准。
        if cast:
            anchored = mask or (enemy and abs(enemy[1]-cast[1]) < 20)
            if not anchored or abs(cast[0]-enemy[0]) < 90:
                cue, enemy = 'statues', enemy if anchored else cast
        # 召唤时双手和身旁的蓝光都可能被当成脚环。只在首领上方复核亮青色下弧。
        if (cue == 'statues' and enemy and player
                and abs(player[0]-enemy[0]) < 95 and enemy[1]-player[1] > 95):
            player = _saturated_ring(hsv, player)
        statues = statue_targets(gray)
        if player and (statues or not enemy or player[1] < 310):
            rays = bool(statues) and 310 <= player[1] < 400 and _rock_skill_rays(mini, player)
            player = _rock_player(hsv, player, rays)
        if statues and not player:
            player = _feet_at_skills(hsv) or _rock_feet_between_skills(hsv) or _rock_feet_at_bar(hsv)
        if gaara and not player and enemy and not statues:
            if cue == 'statues':
                player = _rock_overlapping_player(hsv, enemy)
            if not player and mask and 585 <= mask[0] <= 820 and mask[1] >= 395:
                player = _gaara_between_buttons(hsv)
        if not player and mask and not (statues or cue):
            player = _rock_ring_above_boss(hsv, mask)
        if player and armor_edge_glow(gray, hsv, player):
            player = None
    if realm == '雷霆秘境' and not player:
        if enemy and enemy[1] > 380:
            player = _feet_at_skills(hsv, lightning=True)
        player = player or _lightning_at_attack(hsv)
    boss = cv2.inRange(hsv[494:506, 185:537], (0, 130, 125), (26, 255, 255))
    boss_bar = bool((boss > 0).sum(axis=1).max() > 220)
    if realm == '雷霆秘境' and not player and boss_bar:
        player = _lightning_behind_attack(hsv, enemy)
        if not player and enemy and enemy[0] <= 565 and enemy[1] >= 493:
            player = _lightning_at_bottom_right(hsv, gray, enemy)
        if not player and not cue and enemy and enemy[0] >= 320 and 300 <= enemy[1] <= 480:
            player = _lightning_at_stick(hsv, gray, enemy)
    # 最后一管只剩半条时，长血条检测会失效，倍率和远处的红圈仍可交叉确认。
    if realm == '雷霆秘境' and not player and bars and enemy:
        if enemy[0] <= 600 and 255 <= enemy[1] <= 485:
            player = _lightning_between_skills(hsv, gray)
            if not player and enemy[1] >= 330:
                player = _lightning_by_gourd(hsv, gray)
            if not player and boss_bar and enemy[1] <= 355 and cue in (None, 'weak'):
                player = _lightning_split_ring(hsv)
        # 首领贴着右沿时，两人的脚环会在奥义键上、下方同时露出。
        below = enemy[0] <= 760 and 374 <= enemy[1] <= 485
        right = enemy[0] >= 860 and 350 <= enemy[1] <= 400
        if not player and (below or right):
            player = _lightning_above_ultimate(hsv, gray)
    # 两人都在普攻键旁，先看按键间的青弧，再核对右下角有黄心的红圈。
    if realm == '雷霆秘境' and not player and not enemy and bars and boss_bar:
        feet = _lightning_between_skills(hsv, gray)
        if feet:
            edge = _lightning_edge_boss(hsv)
            if edge and edge[1] >= 475:
                player, enemy = feet, edge
    if realm == '雷霆秘境' and not enemy and boss_bar and player and player[1] >= 275:
        if player[1] <= 498:
            enemy = _lightning_bottom_boss(hsv)
        enemy = (enemy or _lightning_edge_boss(hsv, player) or _lightning_by_controls(hsv, left=565)
                 or _lightning_edge_boss(hsv, player, left=True))
        if not enemy and player[0] <= 600 and 340 <= player[1] < 512:
            enemy = _lightning_boss_below_attack(hsv)
        if not enemy:
            enemy = _lightning_by_controls(hsv, left=75)
    if realm == '罡体秘境' and bars and player and not enemy and not barrier:
        enemy = _ice_boss_at_skills(hsv) or _ice_boss_on_floor(mini)
    # 最后一管短于半条时，长血条检查会落空。倍率和右侧黄条都清晰才补查毒风真身。
    bar_percent = _bar_percent(hsv, bars, bar_offset)
    crossed = bars == 1 and _crossed_boss_icon(hsv, bar_offset)
    boss_cross = crossed and bar_percent in (None, 0) and _empty_final_bar(hsv, bar_offset)
    if boss_cross:
        bar_percent = 0
    poison_bar = poison and (boss_bar or (bars == 1 and bar_percent is not None and bar_percent > 0))
    if poison_bar and wall is None:
        if not player or player[1] < 250:
            player = _saturated_ring(hsv, None)
            if not player and enemy:
                player = _poison_foot_at_skills(hsv, enemy)
                if not player and bars and bars <= 7 and enemy[0] < 670:
                    player = _poison_right_half_ring(hsv)
        elif enemy and bars and bars >= 10:
            # 离墙找首领时，旋风底座和脚环可能分居首领两侧。用鲜亮的青色下弧确认位置再转身。
            feet = _saturated_ring(hsv, player)
            if feet and abs(feet[0]-player[0]) > 120:
                player = feet
    # 冰墙出现前，部分忍者的脚环偏淡。双方都在开场位置时才放宽蓝色亮度。
    if (realm == '罡体秘境' and not player and not barrier and not boss_bar and enemy
            and 520 <= enemy[0] <= 670 and 375 <= enemy[1] <= 415):
        spawn = _ring(mini, True)
        if at_ice_spawn(spawn):
            player = spawn
    # 替身可用时木桩是棕黄色，冷却中和次数用完时都是灰色。
    log = cv2.inRange(hsv[461:499, 633:668], (14, 86, 60), (39, 255, 205))
    hotkey = hsv[202:236, 848:882]
    available = (not help_button_visible(gray) and (hotkey[:, :, 2] > 148).mean() > .18
                 and ((hotkey[:, :, 0] < 96) & (hotkey[:, :, 1] > 68)).mean() > .15)
    if fire and cool_scroll_visible(gray):
        available = True
    curses = _fire_curse(hsv, player) if fire else ()
    estimate = curses[0] if not player and len(curses) == 1 else None
    pickup = None
    if not available and (player or estimate):
        if fire:
            pickup = fire_scroll(gray, hsv, player or estimate)
        elif realm == '落岩秘境':
            pickup = armor
        elif realm in ('罡体秘境', '毒风秘境'):
            pickup = ground_scroll(gray, mirrored=realm == '罡体秘境')
    danger = _fire_lane(mini) if poison else None
    # 毒风后半场的紫线也可能被读成墙。红带遮住脚环时，保留原来的躲避判断。
    if poison and player and (wall is None or (
            outside is None and bars and bars <= 7 and danger is None)):
        # 两排卷轴的蓝光像脚环。整卷被挡住时仍可排除蓝光，再找真正的青色下弧。
        near_scroll = pickup and abs(player[0]-pickup[0]) < 65 and abs(player[1]-pickup[1]) < 150
        if (near_scroll or (poison_bar and poison_scroll_glow(gray, hsv, player))
                or (poison_bar and danger is None and bars and bars <= 7 and poison_scroll_edge(gray, hsv, player))):
            player = _saturated_ring(hsv, None)
    if poison and enemy and _poison_wind(hsv, player, enemy):
        enemy = None
    fire_center_x = None
    fire_exit_left = False
    if fire:
        danger = _fire_lane(mini, player)
        if not player and danger is not None and boss_bar:
            fire_center_x = _covered_fire_center(mini, danger)
        elif player and danger is None:
            circle = _fire_circle(mini, player)
            if circle:
                fire_center_x, danger = circle
            elif enemy and not ring and _fire_skill_burst(mini, player):
                player = None
        # 捡到赤炎散时镜头跟着角色移动，脚环下弧可能模糊。椭圆轮廓只用来判定开场撤退方向。
        origin = player or ring
        if (available and not enemy and not boss_bar and fire_center_x is None
                and (danger is None or danger < 345)):
            if not origin and danger is None and bars is None:
                # 拿卷时移动镜头，脚环可能只剩一截下弧。仅用来核对红区左缘，不填进玩家坐标。
                faint = _ring(mini, True, min_blue_arc=.10)
                if faint and 238 <= faint[1] <= 302:
                    origin = faint
            if origin:
                fire_exit_left = _fire_left_exit(screen, origin)
    elif realm == '雷霆秘境':
        danger = _fire_lane(mini, lightning=True)
    arrow = _enemy_arrow(hsv)
    if poison and enemy and _poison_arrow_glare(hsv, enemy):
        enemy = None
        # 红带能遮住左箭头的尖端。右边也有箭头时，不能当作只有右侧有目标。
        if arrow == 1:
            arrow = None
    if realm == '雷霆秘境' and boss_bar and not (arrow or enemy or danger):
        if cue == 'weak' and player and player[1] >= 275:
            enemy = _weak_lightning_boss(hsv)
        elif not cue:
            arrow = _lightning_edge_hint(hsv, player)
    if poison_bar and not enemy and not arrow and danger is None:
        if player and wall is None:
            enemy = _poison_boss_at_skills(hsv)
        if not enemy and bars and bars <= 7:
            edge = _poison_edge_boss(hsv)
            # 贴着右边打分身时，技能键会把玩家脚环也切成两段。双方在同一排才同时补回。
            if edge and edge[0] > 900 and not player and wall is None:
                feet = _poison_foot_at_skills(hsv)
                if feet and abs(feet[1]-edge[1]) < 50:
                    player = feet
            if player:
                enemy = edge
    if poison_bar and not enemy and wall is None and danger is None and bars and bars <= 7:
        enemy = _poison_edge_core(hsv, player_visible=player is not None)
    if (poison_bar and bars and bars <= 7 and wall is None and player
            and _poison_skill_glow(hsv, player, enemy, danger)):
        player = _cyan_ring(hsv, None)
        if danger is not None:
            # 复查红带时不跟着分身的场外箭头长走。
            arrow = None
    if (poison_bar and player and not (enemy or cue or danger or arrow)
            and bars and bars <= 8):
        enemy = _poison_caster_at_buttons(hsv)
        if enemy:
            cue = 'poison_cast'
    if (poison_bar and bars and bars <= 7 and wall is None and enemy
            and not (player or cue or danger or arrow or available or pickup)
            and _poison_at_lower_buttons(hsv, enemy)):
        cue = 'poison_edge'
    water = realm == '水牢秘境' and not trapped
    if water and not cue and player and player[1] <= 480 and _water_jet(hsv, player):
        cue = 'water_jet'
    lower = _lower_bubbles(hsv) if water else None
    if lower is not None and not player:
        player = _water_feet_behind_bar(hsv) or _feet_at_skills(hsv)
    upper = None
    if water and lower is None and bars and bars <= 9 and player and 335 <= player[1] < 490:
        lower = _faint_bubbles(hsv, upper=False)
    if water and player and bars and bars <= 7:
        upper = _upper_bubbles(hsv, right_edge=player[0] < 700 and player[1] <= 395)
        if upper is None and player[1] <= 395:
            upper = _faint_bubbles(hsv, upper=True)
    hp = _player_hp(hsv)
    substitute = cv2.countNonZero(log) > 460
    hit_from = None
    if hp is None and substitute and (water or (realm == '落岩秘境' and not enemy)):
        hit_from = _hit_from(hsv, water=water)
    pain_tendo = lower is not None and lower >= 730 and not player and pain_tendo_visible(gray)
    # 右侧技能键会挡住上排气泡。须在下方也看到独立气泡才参考天道的位置。
    tendo_x = None
    if pain_tendo:
        tendo_x = _water_tendo_x(hsv)
        if tendo_x is not None and _lower_bubbles(hsv, min_bottom=380) is None:
            tendo_x = None
    track_points = poison or realm == '落岩秘境'
    ultimate_ready = track_points and _ultimate_ready(hsv)
    check_edges = realm == '罡体秘境' and not (barrier or enemy or arrow)
    right_barrier = check_edges and right_barrier_visible(screen, player)
    return Scene(
        player=player, enemy=enemy, cue=cue, wall=wall, outside=outside, hp=hp, hit_from=hit_from,
        drop=caster_drop(gray) if poison else None, wall_top=wall_top, bars=bars,
        bar_percent=bar_percent,
        boss_cross=boss_cross,
        boss_cross_pending=crossed and not boss_cross,
        pain_tendo=pain_tendo,
        ultimate_points=(4 if ultimate_ready else _blue_points(hsv)) if track_points else None,
        gaara=gaara, ultimate_ready=ultimate_ready, ultimate_casting=poison and ultimate_ready and _ultimate_casting(hsv),
        boss_bar=boss_bar, scroll=bool(available),
        cursed=bool(curses), curse_estimate=estimate,
        pool=_spot(mini, (90, 141, 174), (114, 255, 255), min_area=210) if poison and not wall else None,
        danger=danger, fire_center_x=fire_center_x, pickup=pickup, bolt_y=bolt_y,
        fire_exit_left=fire_exit_left,
        trapped=trapped, substitute=substitute,
        statues=statues, first_skill_soon=bool(statues) and _first_skill_soon(hsv),
        arrow=arrow, barrier=barrier,
        other_barrier=barriers[1] if len(barriers) == 2 and not player else None,
        right_barrier=right_barrier,
        near_right_wall=(realm == '罡体秘境' and not (barrier or arrow) and player is not None
                         and right_wall_in_reach(screen, player)),
        left_barrier=check_edges and not right_barrier and left_barrier_visible(screen),
        bubbles_x=lower,
        water_edge_x=_water_edge_x(hsv, lower) if lower is not None and not player else None,
        water_lower_x=tendo_x,
        yin_guard=realm == '阴阳秘境' and cue == 'black' and _yin_guard(hsv, player),
        yin_white_feet=realm == '阴阳秘境' and cue == 'black' and _white_at_black_circle(hsv, player),
        upper_bubbles_x=upper,
    )
