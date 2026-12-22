"""秘境界面的小块字样。坐标统一为 960×540，不读玩家名字。"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from naruto_daily.common.visual import NonRetryableVisualError, TemplateConfigurationError, VisualError, _decode_gray_png

REALMS = ('雷霆', '罡体', '阴阳', '水牢', '毒风', '落岩', '烈炎')
_CUES = {'毒风秘境': ('seal', 'wall', 'venom'), '落岩秘境': ('statues', 'pillars'),
         '雷霆秘境': ('needle', 'weak', 'countdown'), '烈炎秘境': ('fire',), '罡体秘境': ('wind',)}


@lru_cache(maxsize=1)
def _templates():
    try:
        with np.load(Path(__file__).with_name('markers.npz'), allow_pickle=False) as data:
            return {key: data[key] for key in (*REALMS, 'prompt', 'pending', 'victory', 'question', 'cool',
                                                'dismiss', 'dismiss_light', 'caster_drop', 'bars', 'timer', 'imminent',
                                                'stone', 'stone_label', 'barrier', 'zero_tickets', 'ticket_numbers',
                                                'armor_drop', 'rock_mask', 'stone_flash', 'stone_hands', 'pain_tendo', 'gaara',
                                                'other_login', 'home_activity', 'home_guide', 'guide_board',
                                                'guide_rewards', 'guide_tab', 'guide_title', 'guide_go',
                                                *(n for cues in _CUES.values() for n in cues))}
    except (OSError, KeyError, ValueError) as exc:
        raise TemplateConfigurationError('秘境文字模板 markers.npz 缺失或损坏') from exc


def gray_frame(png: bytes) -> np.ndarray | None:
    if not isinstance(png, (bytes, bytearray)) or not png:
        return None
    try:
        screen = _decode_gray_png(png)
    except VisualError:
        return None
    height, width = screen.shape
    if height < 270 or abs(width / height - 16 / 9) > .04:
        return None
    return cv2.resize(screen, (960, 540), interpolation=cv2.INTER_AREA)


def _score(region, template):
    return float(cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED).max())


def has_dialog(gray) -> bool:
    # 提示框后仍能高分命中出战、暂停等按钮。必须先判断前景。
    if gray is None:
        return False
    # 其他设备登录是安卓的白底弹窗，可能盖在加载、对战或房间上。只核对固定字样，不点确定。
    if gray[216:323:6, 282:679:6].mean() > 245:
        message = cv2.GaussianBlur(gray[243:277, 284:452], (5, 5), 1)
        label = cv2.GaussianBlur(_templates()['other_login'], (5, 5), 1)
        if _score(message, label) >= .93:
            raise NonRetryableVisualError('游戏提示当前账号已在其他设备登录，已停止秘境操作')
    # 毒风的解封横幅会盖住“提示”。暂停键变暗时，核对弹窗两侧的米色底和下方亮边。
    if gray[11:39, 917:951].max() < 96:
        sides = gray[190:291:6, (282, 672)]
        if sides.min() >= 155 and sides.max() <= 195 and gray[323:360:6, (282, 672)].min() >= 200:
            return True
    return _score(gray[80:230, 360:600], _templates()['prompt']) >= .80


def dialog_visible(png: bytes) -> bool:
    return has_dialog(gray_frame(png))


def room_ticket_label_visible(gray) -> bool:
    """回房时挑战券栏会从右侧滑入。只用来阻止误点，不放宽读券范围。"""
    return gray is not None and _score(gray[471:507, 230:], _templates()['zero_tickets'][:, :131]) >= .85


def ticket_row(png: bytes) -> np.ndarray | None:
    """定位剩余挑战券一行，不依赖具体券数。"""
    gray = gray_frame(png)
    if gray is None:
        return None
    label = _templates()['zero_tickets']
    area = gray[471:507, 235:416]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area[:, :145], label[:, :131], cv2.TM_CCOEFF_NORMED))
    if score < .92:
        return None
    return area[y:y+23, x:]


def local_ticket_count(png: bytes) -> int | None:
    """只读完整匹配的数字，看不清或超出样本范围时交给模型。"""
    row = ticket_row(png)
    if row is None:
        return None
    templates = _templates()
    label = templates['zero_tickets']
    if (_score(row[:, 133:154], label[:23, 133:154]) > .95
            and row[8:13, 138:142].max() < 125 and row[3:18, 147:164].max() < 128):
        return 0
    # 连同右侧空白一起比对，防止多位数只认出前缀。保留 0 作为易混字的对照。
    digits = row[:22, 134:163]
    best, second, *_ = sorted(((_score(digits, ref), n)
                              for n, ref in enumerate(templates['ticket_numbers'])), reverse=True)
    if best[1] and best[0] >= .985 and best[0] - second[0] >= .065 and digits[:, 18:].max() < 128:
        return best[1]
    return None


def zero_tickets_visible(png: bytes) -> bool:
    return local_ticket_count(png) == 0


def realm_title(gray) -> str | None:
    if gray is None:
        return None
    top = gray[:45, 420:540]
    templates = _templates()
    best, second, *_ = sorted(((_score(top, templates[name]), name) for name in REALMS), reverse=True)
    if best[0] >= .70 and best[0] - second[0] >= .10:
        return best[1] + '秘境'
    return None


def waiting_for_result(gray) -> bool:
    return gray is not None and _score(gray[95:180, 339:596], _templates()['pending']) >= .78


def battle_cue(gray, realm):
    """只看本图机制提示。阴阳两行文案几乎相同，单独读颜色。"""
    for name in _CUES.get(realm, ()):
        if _score(gray[105:149, 250:695], _templates()[name]) >= .745:
            if name == 'countdown' and any(_score(gray[111:142, 493:516], n) >= .87
                                            for n in _templates()['imminent']):
                return 'lightning'
            return name
    return None


def help_button_visible(gray):
    return _score(gray[182:256, 824:911], _templates()['question']) >= .72


def battle_controls_visible(gray):
    """标题被遮住时额外核实倒计时和秘境问号，仍须另行确认暂停键和地图。"""
    return (gray is not None and _score(gray[40:70, 424:490], _templates()['timer']) >= .84
            and help_button_visible(gray))


def cool_scroll_visible(gray):
    return _score(gray[182:256, 824:911], _templates()['cool']) >= .82


def can_close_victory(gray):
    if gray is None:
        return False
    # 文字压在不断变化的地图上，减去背景亮度后比较字形。
    bottom = gray[478:540, 340:625]
    edges = bottom.astype(np.float32) - cv2.GaussianBlur(bottom, (15, 15), 2)
    return (any(_score(edges, _templates()[name]) >= .67 for name in ('dismiss', 'dismiss_light'))
            and victory_animation(gray))


def ground_scroll(gray, *, mirrored=False):
    """秘卷的图标高于拾取点，罡体中图标朝向相反。"""
    icon = _templates()['caster_drop']
    if mirrored:
        icon = cv2.flip(icon, 1)
    strip = gray[157:467, :842]
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(strip, icon, cv2.TM_CCOEFF_NORMED))
    if score >= .80:
        return (x + icon.shape[1] // 2, y + 157 + icon.shape[0] // 2 + 45)
    return None


def poison_scroll_glow(gray, hsv, player):
    """毒雾可能盖住卷轴边框。只在疑似脚环附近看卷心，不据此拾取或判定施术者死亡。"""
    x, y = player
    top, left = max(0, y-124), max(0, x-76)
    area = gray[top:y+35, left:x+76]
    icon = _templates()['caster_drop'][5:28, 6:29]
    _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area, icon, cv2.TM_CCOEFF_NORMED))
    if score >= .82:
        return True
    if score < .75:
        if x >= 76:
            return False
        # 卷轴贴左边时卷心也会被裁开。只在屏幕边缘核对右半边和青色。
        icon = icon[:, 6:]
        _, score, _, (dx, dy) = cv2.minMaxLoc(cv2.matchTemplate(area[:, :23], icon, cv2.TM_CCOEFF_NORMED))
        if score < .88:
            return False
    # 卷心被特效冲淡时，额外核对同一位置的青色。单独降低相似度会误伤真实脚环。
    x, y = left+dx, top+dy
    core = hsv[y:y+icon.shape[0], x:x+icon.shape[1]]
    return cv2.countNonZero(cv2.inRange(core, (81, 70, 80), (101, 255, 255))) >= 125


def poison_scroll_edge(gray, hsv, player):
    """上排卷轴的蓝光能照亮脚环的一侧。另一侧还有蓝弧时保留原站位。"""
    x, y = player
    if y > 330:
        return False
    # 卷轴叠在一起时，蓝光可能比卷心高一层，或者在卷心横向约 70 像素处。
    left = max(0, x-96)
    icon = _templates()['caster_drop'][5:28, 6:29]
    region = gray[y-31:y+92, left:x+97]
    _, score, _, (u, _) = cv2.minMaxLoc(cv2.matchTemplate(region, icon, cv2.TM_CCOEFF_NORMED))
    dx = left+u+icon.shape[1]//2-x
    if score < .82 or abs(dx) < 20:
        return False
    side = hsv[y-5:y+25, max(0, x-56):x-8] if dx > 0 else hsv[y-5:y+25, x+9:x+57]
    return side.shape[1] == 48 and cv2.countNonZero(cv2.inRange(side, (84, 54, 151), (115, 255, 255))) < 12


def pain_tendo_visible(gray):
    # 技能键遮住脚环时，用角色栏核对画面上的衣服、发色。
    return _score(gray[8:31, 60:120], _templates()['pain_tendo']) >= .86


def gaara_visible(gray):
    # 用角色栏核对葫芦、红发和技能光束，避免把特效当作目标。
    return _score(gray[8:31, 60:144], _templates()['gaara']) >= .86


def fire_scroll(gray, hsv, player):
    """烈炎地上常同时有几份秘卷。匹配卷心并核对绿色光效，按脚底距离挑近的。"""
    icon = _templates()['caster_drop'][6:28, 3:28]
    scores = cv2.matchTemplate(gray[157:459], icon, cv2.TM_CCOEFF_NORMED)
    candidates = []
    for _ in range(6):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .74:
            break
        scores[max(0, y-21):y+22, max(0, x-24):x+25] = 0
        cx, cy = x + icon.shape[1]//2, y + 157 + icon.shape[0]//2
        green = cv2.inRange(hsv[cy-20:cy+21, max(0, cx-20):cx+21], (43, 67, 64), (90, 255, 255))
        if cv2.countNonZero(green) >= 300:
            dx, dy = cx-player[0], cy+45-player[1]
            candidates.append((dx*dx + 4*dy*dy, (cx, cy+45)))
    return min(candidates)[1] if candidates else None


def armor_drop(gray, hsv):
    """用问号瓶身定位落岩道具，底座必须是深蓝色，排除角色的冰特效。"""
    icon = _templates()['armor_drop']
    scores = cv2.matchTemplate(gray[152:450], icon, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .66:
        return None
    cx, cy = x + icon.shape[1]//2, y + 152 + icon.shape[0]//2 + 36
    return (cx, cy) if _armor_base(hsv, cx, cy) > 590 else None


def _armor_base(hsv, x, y):
    base = hsv[y-18:y+22, max(0, x-40):x+40]
    return cv2.countNonZero(cv2.inRange(base, (111, 91, 123), (135, 255, 255)))


def armor_edge_glow(gray, hsv, player):
    """场边的霸体瓶常只露出半个问号。核对剩下的瓶身和蓝色底座。"""
    x, y = player
    width = gray.shape[1]
    if 50 < x < width-50 or not 365 <= y <= 475:
        return False
    icon = _templates()['armor_drop']
    half = icon.shape[1]//2
    # 瓶身靠画面边缘时，比起外侧更容易看清朝向场内的一半。
    if x <= 50:
        crop, left, center = icon[:, -11:], 0, 11-half
    else:
        crop, left, center = icon[:, :11], width-61, half
    patch = gray[y-76:y+51, left:left+61]
    _, score, _, (u, v) = cv2.minMaxLoc(cv2.matchTemplate(patch, crop, cv2.TM_CCOEFF_NORMED))
    cx = left+u+center
    if score < .58 or abs(cx-x) > 42:
        return False
    cy = y-76+v+icon.shape[0]//2+36
    return _armor_base(hsv, cx, cy) >= 490


def caster_drop(gray):
    # 被击退的施术者掉落点会下移约 40 像素。两排同时可见时按匹配度选择，不固定优先上排。
    icon = _templates()['caster_drop']
    scores = cv2.matchTemplate(gray[216:416, :810], icon, cv2.TM_CCOEFF_NORMED)
    _, score, _, (_, y) = cv2.minMaxLoc(scores)
    center = y + 216 + icon.shape[0]//2
    if score >= .80 and not 310 <= center < 330:
        return -1 if center < 310 else 1
    return None


def _both_directions(field, template):
    return np.maximum(*(cv2.matchTemplate(field, face, cv2.TM_CCOEFF_NORMED)
                        for face in (template, cv2.flip(template, 1))))


def rock_mask_target(gray):
    """盘坐时面具中心比红圈高约 179 像素。摇杆或技能键遮住红圈时仍能找到面具。"""
    mask = _templates()['rock_mask']
    field = gray[210:296]
    scores = _both_directions(field, mask)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    height, width = mask.shape
    if score < .80:
        # 左侧伤害条挡住面具上半部时，摇杆常常也挡住脚下红圈。
        # 只在伤害条下沿复核同一位置的下半张面具，不在全图搜索残片。
        if score < .60 or x >= 150 or not 38 <= y <= 48:
            return None
        lower = field[y+12:y+height, x:x+width]
        if _both_directions(lower, mask[12:]).max() <= .85:
            return None
    return x + width//2, y + 210 + height//2 + 179


def stone_label_visible(gray):
    return _score(gray[4:32, 782:842], _templates()['stone_label']) >= .85


def _covered_statues(gray, stone):
    """石柱会遮住刚出土的石像两侧。只查出土行的脸，再核对下方合拢的双手。"""
    faces = _both_directions(gray[333:378], stone[8:40, 7:25])
    palms = _templates()['stone_hands'][9:42]
    for _ in range(4):
        _, score, _, (x, y) = cv2.minMaxLoc(faces)
        if score < .80:
            break
        faces[:, max(0, x-38):x+39] = 0
        x, y = x + 9, y + 434
        if 35 <= x <= gray.shape[1]-35:
            patch = gray[y-78:y-39, x-35:x+35]
            if _both_directions(patch, palms).max() >= .60:
                yield x, y


def statue_targets(gray):
    """落岩的第二轮可能没有横幅。石像左右朝向不同，返回落脚点，供走位使用。"""
    stone = _templates()['stone']
    field = gray[176:482]
    scores = _both_directions(field, stone)
    points = []

    def add_if_new(x, y):
        if all(abs(x-px) > 46 or abs(y-py) > 43 for px, py in points):
            points.append((x, y))

    for _ in range(6):
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .82:
            break
        points.append((x + stone.shape[1] // 2, y + 176 + 109))
        scores[max(0, y-43):y+44, max(x-46, 0):x+47] = 0
    if len(points) < 3:
        # 左上排的头部会被「伤害占比」遮住，只在这一小块核对下方合拢的双手。
        hands = _both_directions(gray[254:358, :226], _templates()['stone_hands'])
        _, score, _, (x, y) = cv2.minMaxLoc(hands)
        if score >= .82:
            add_if_new(x + 32, y + 254 + 84)
    if len(points) < 3:
        # 刚出土时三座石像在同一排。命中后头肩闪白，石纹会消失一两帧。
        row = cv2.resize(gray[314:404], (480, 45), interpolation=cv2.INTER_AREA)
        bright = cv2.threshold(row, 195, 255, cv2.THRESH_BINARY)[1]
        match = cv2.matchTemplate(bright, _templates()['stone_flash'], cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(match)
        if score >= .90:
            add_if_new(2*x + 45, 314 + 2*y + 118)
    if len(points) < 3:
        for x, y in _covered_statues(gray, stone):
            add_if_new(x, y)
            if len(points) == 3:
                break
    return tuple(points)


def barrier_targets(screen):
    """从结界上缘的蓝色梯形找冰墙，最清晰的一座排在前面。"""
    field = screen[115:342]
    cyan = cv2.subtract(field[:, :, 0], field[:, :, 2])
    matches = (cv2.matchTemplate(cyan, cap, cv2.TM_CCOEFF_NORMED) for cap in _templates()['barrier'])
    scores = np.maximum(*matches)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .83:
        return ()
    first = (x + 68, y + 115 + 207)
    # 两座冰墙在同一排，相隔约 496 像素。左侧上缘常被伤害统计挡住，
    # 只在已确认另一座时，在对应的小范围内接受被遮住的梯形。
    other = x + (496 if x < scores.shape[1] // 2 else -496)
    left, top = max(0, other - 15), max(0, y - 2)
    if other + 15 < 0 or left >= scores.shape[1]:
        return (first,)
    _, score, _, (dx, dy) = cv2.minMaxLoc(scores[top:y+3, left:other+16])
    if score >= .68:
        bx, by = left + dx + 68, top + dy + 115 + 207
        # 左墙破碎后，远处的冰面也能匹配上缘。弱匹配必须能看到墙顶的亮蓝色。
        if bx < first[0] and score < .83:
            cap_top = screen[by-198:by-166, bx-46:bx+46]
            if cv2.countNonZero(cv2.inRange(cap_top, (230, 160, 30), (255, 255, 217))) < 90:
                return (first,)
        return first, (bx, by)
    # 右墙被问号键和攻击特效挡住时，先用完整左墙定位，再核对右墙左上角的高度。
    if 760 <= other + 68 <= 855 and abs(first[1]-400) <= 5:
        corner = cyan[y-6:y+30, left:other+63]
        edges = (cv2.matchTemplate(corner, cap[:24, :48], cv2.TM_CCOEFF_NORMED)
                 for cap in _templates()['barrier'])
        _, score, _, (_, dy) = cv2.minMaxLoc(np.maximum(*edges))
        if score >= .87 and abs(dy-6) <= 2:
            return first, (other + 68, first[1])
    return (first,)


def left_barrier_visible(screen):
    # 镜头到最右端时，左墙只露约 26 像素。先核对墙身，避免把蓝色特效当成墙角。
    body = cv2.inRange(screen[280:398, :18], (230, 160, 30), (255, 255, 217))
    if cv2.countNonZero(body) < 1650:
        return False
    corner = screen[191:245, :38]
    cyan = cv2.subtract(corner[:, :, 0], corner[:, :, 2])
    return any(cv2.matchTemplate(cyan, cap[:, -30:], cv2.TM_CCOEFF_NORMED).max() >= .72
               for cap in _templates()['barrier'])


def right_wall_in_reach(screen, player) -> bool:
    """右墙在技能键下，只用露出的墙角和墙身判断能不能原地打到。"""
    x, y = player
    if not 600 <= x < 810 or abs(y-400) > 48:
        return False
    # 墙中心在 760 到 855，模板左上角与墙脚相差 68、207 像素。
    patch = screen[191:219, 692:835]
    cyan = cv2.subtract(patch[:, :, 0], patch[:, :, 2])
    scores = (cv2.matchTemplate(cyan, cap[:24, :48], cv2.TM_CCOEFF_NORMED)
              for cap in _templates()['barrier'])
    _, score, _, (dx, dy) = cv2.minMaxLoc(np.maximum(*scores))
    bx, by = 760+dx, 398+dy
    if score < .94 or not 45 < bx-x <= 160 or abs(y-by) > 46:
        return False
    body = screen[by-181:by-132, bx-48:bx+2]
    return cv2.countNonZero(cv2.inRange(body, (230, 160, 30), (255, 255, 217))) >= 1400


def right_barrier_visible(screen, player=None):
    # 脚环在左半场时，右墙还可能被问号键遮住，向左多看一段上缘。
    left = 742 if player and player[0] < 480 else 882
    corner = screen[191:245, left:]
    cyan = cv2.subtract(corner[:, :, 0], corner[:, :, 2])
    return any(cv2.matchTemplate(cyan, cap[:, :44], cv2.TM_CCOEFF_NORMED).max() >= .91
               for cap in _templates()['barrier'])


def locate_boss_bar(gray):
    """只读底部首领倍率。受击时数字和血条会一起晃动，返回相对静止位置的偏移。"""
    strip = gray[462:535, 120:218]
    contrast = cv2.subtract(strip, cv2.GaussianBlur(strip, (9, 9), 2))
    # 12、13 各有两种字形。最后一管刚出现时，×1 右边紧贴亮黄条，掉血后才变成暗底。
    matches = {}
    for count, digit in zip((*range(1, 14), 12, 13, 1), _templates()['bars']):
        _, score, _, point = cv2.minMaxLoc(cv2.matchTemplate(contrast, digit, cv2.TM_CCOEFF_NORMED))
        if count not in matches or score > matches[count][0]:
            matches[count] = score, point
    best, second = sorted(matches, key=matches.get, reverse=True)[:2]
    score, (x, y) = matches[best]
    if score < .88 or score - matches[second][0] < .045:
        return None, (0, 0)
    return best, (x - 34, y - 32)


def boss_bars(gray):
    return locate_boss_bar(gray)[0]


@lru_cache(maxsize=1)
def _victory_scales():
    word = _templates()['victory']
    regions = []
    # 字样从画面中心向上放大，最终左上角约在 (380, 116)。小图全屏搜索会把闪电交点认成胜利。
    # 动画会先放大到定格尺寸的约 1.07 倍再缩回，也可能只截到早期的小字。
    for scale in (1, 1.07, .92, .8, .7, .6, .5, .45, .4, .35, .3, .26, .2, .175):
        template = cv2.resize(word, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        h, w = template.shape
        x, y = round(480-100*scale), round(270-154*scale)
        # 字样几乎沿中线竖直放大。横向多搜 8 像素就可能把雷针旁的砂像当成小字。
        regions.append((np.s_[y-12:y+h+12, x-5:x+w+5], template))
    return tuple(regions)


def victory_animation(gray) -> bool:
    """胜利放大动画只用于停手。它在无券练习中也会出现，不能据此报奖励。"""
    if gray is None or not any(_score(gray[region], word) >= .70 for region, word in _victory_scales()):
        return False
    # 胜利刚出现时最后一管的数字可能还在。明确读到多管时仍在战斗。
    return boss_bars(gray) in (None, 1)
