"""团本使用当局主页昵称定位自己，画面坐标以 1440×810 为准。"""
import cv2
import numpy as np

from .vision import markers


_DAMAGE_ROWS = (386, 433, 480)
_FLAG = np.zeros((23, 17), np.uint8)
_FLAG[3:20, 3:6] = 1
cv2.fillConvexPoly(_FLAG, np.array([(3, 3), (14, 8), (3, 13)]), 1)


def _orange_heights(area):
    blue, green, red = cv2.split(area)
    orange = (red - blue > 90) & (red - green > 46) & (green - blue > 15)
    return np.count_nonzero(orange, axis=0)


def _tiny_percentage(digits, zero):
    # 百分号位置固定，数字 1 较窄，会让“0.”向右移四像素。
    score, x, top = _match(digits[:, 37:], zero[:, 37:])
    if score < .82 or abs(x - 8) > 2 or abs(top - 6) > 2:
        return False
    text = digits[top:top + zero.shape[0], x:x + zero.shape[1]]
    # 小数位被遮住时，不能只凭两侧的字形确认非零。
    if not 65 <= cv2.countNonZero(text[2:16, 16:36]) <= 220:
        return False
    if any(_match(text[:, dx:dx+16], zero[:, :16])[0] >= .80 for dx in (0, 4)):
        return True
    # 第一名占绝大部分输出时，第二名的 1.05% 也只有三列。核对 1 的竖笔、起笔和小数点。
    for i in (9, 12):
        if (cv2.countNonZero(text[6:14, i:i+3]) >= 21
                and cv2.countNonZero(text[6:14, i-2:i]) <= 2
                and cv2.countNonZero(text[6:14, i+3:i+5]) <= 2
                and cv2.countNonZero(text[3:5, i-2:i+2]) >= 5
                and cv2.countNonZero(text[14:17, i+4:i+7]) >= 3):
            return True
    return False


def _nonzero_tenths(text, zero):
    # 0.40%、0.70%、0.80% 整行都很像零伤。先确认两端的「0.」和「0%」未被遮挡。
    if _match(text[:, :16], zero[:, :16])[0] < .91 or _match(text[:, 26:], zero[:, 26:])[0] < .91:
        return False
    # 十分位既要有穿过零字中空处的笔画，也要缺少原有的外圈，排除亮斑填心和断笔。
    digit = text[2:16, 16:26]
    base = zero[2:16, 16:26]
    return (50 <= cv2.countNonZero(digit) <= 105 and digit.any(axis=1).all()
            and cv2.countNonZero(digit[5:10, 4:7]) >= 8
            and cv2.countNonZero(digit & ~base) >= 12 and cv2.countNonZero(base & ~digit) >= 5)


def player_defeated(frame):
    """十二人小战左上角是自己的头像。底部红叉属于敌人。"""
    red = cv2.inRange(frame.hsv[17:94, 14:111], (0, 140, 140), (15, 255, 255))
    cross = cv2.resize(markers()['red_cross'], (56, 56))
    return _match(red, cross)[0] > .61


def _match(area, template):
    _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(area, template, cv2.TM_CCOEFF_NORMED))
    return score, x, y


def _unique(matches, minimum):
    (best, value), (second, _) = sorted(matches, reverse=True)[:2]
    if best >= minimum and best - second > .08:
        return value


class RaidMember:
    """只保留本次任务的昵称小图。重名、遮挡或没有定位依据时返回 None。"""

    def __init__(self, name):
        self.name = name
        self.room = cv2.resize(name, None, fx=.80, fy=.80, interpolation=cv2.INTER_AREA)
        self.map_name = cv2.resize(name, None, fx=1.10, fy=1.10)
        self.tally = cv2.resize(name, None, fx=.75, fy=.75, interpolation=cv2.INTER_AREA)

    @classmethod
    def from_home(cls, frame):
        if frame.page != 'home':
            return None
        band = cv2.cvtColor(frame.bgr[11:40, 222:402], cv2.COLOR_BGR2GRAY)
        # 主页的资料栏会滑入。文字尚未显示完整时，留给下一帧判断。
        cols = np.flatnonzero((band > 170).sum(axis=0) >= 2)
        if not cols.size or cols[0] > 11:
            return None
        end = np.split(cols, np.where(np.diff(cols) > 11)[0] + 1)[0][-1]
        # 资料栏还在下滑时，上沿可能只有昵称的末几行，下沿已经露出战力数字。
        if end < 31 or not np.any(band[9:20, :end + 1] > 170):
            return None
        return cls(band[:, :end + 3].copy())

    def matches_profile(self, other):
        """只比较本次任务的两张完整昵称。留出一像素抖动，拒绝滑动中的裁切和相同前缀。"""
        width = min(self.name.shape[1], other.name.shape[1])
        if width < 31 or abs(self.name.shape[1] - other.name.shape[1]) > 2:
            return False
        sample = self.name[1:-1, 1:width-1]
        area = other.name[:, :width]
        # 纯色过场也会通过亮列筛选，常量模板的归一化相关度没有意义。
        if np.ptp(sample) < 60 or np.ptp(area) < 60:
            return False
        score, x, y = _match(area, sample)
        if score < .88:
            return False
        aligned = area[y:y+sample.shape[0], x:x+sample.shape[1]]
        # 长昵称只有末字不同时，整行的相关度也可能很高。
        return all(_match(a, b)[0] >= .80 for a, b in zip(
            np.array_split(sample, 4, axis=1), np.array_split(aligned, 4, axis=1)))

    def seat(self, frame):
        """返回小队号和队内位置，均从 1 开始。团长可能在准备前换位。"""
        if not frame.has('room_id') or not frame.twelve_seats:
            return None
        matches = []
        for row, y in enumerate((312, 578)):
            for col, x in enumerate((140, 355, 570, 822, 1037, 1252)):
                area = cv2.cvtColor(frame.bgr[y - 3:y + 32, x:x + 161], cv2.COLOR_BGR2GRAY)
                score = _match(area, self.room)[0]
                matches.append((score, (1 + row * 2 + col // 3, 1 + col % 3)))
        return _unique(matches, .66)

    def loading_position(self, frame):
        """进入小战时可以重新分队。只读加载页的队内顺序，不推断队号。"""
        names = cv2.cvtColor(frame.bgr[625:665], cv2.COLOR_BGR2GRAY)
        # 单人和三人队的昵称都可能居中。先看左右两张卡上的等级是否同时存在。
        slots = [224, 477, 731, 984, 1237]
        present = [np.count_nonzero(frame.mask[625:660, x - 81:x - 13]) > 200 for x in slots]
        if present == [True, False, True, False, True]:
            slots = slots[::2]
        elif present == [False, True, False, True, False]:
            slots = slots[1::2]
        else:
            return None
        matches = []
        for position, x in enumerate(slots, 1):
            area = names[:, x - 10:x + 10 + self.name.shape[1]]
            score = _match(area, self.name)[0]
            matches.append((score, position))
        return _unique(matches, .67)

    def six_feet(self, frame, height, *, under_map=False, right_edge=False):
        """六人团过门时蓝圈可能消失。用本号名牌和该场景的角色高度估计脚底。"""
        area = cv2.cvtColor(frame.bgr[198:612, 60:], cv2.COLOR_BGR2GRAY)
        dx, dy = 60 + self.map_name.shape[1] // 2 - 33, 198 + height
        matches = cv2.matchTemplate(area, self.map_name, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(matches)
        if score < .69 and right_edge and self.map_name.shape[1] >= 56:
            # 带土变身后从营地再进右门，贴墙时昵称的后半截被屏幕边缘或攻略按钮遮住。
            # 只认右下角的清晰前缀，并在下方排除画面中有第二个同名前缀的情况。
            matches = cv2.matchTemplate(area, self.map_name[:, :56], cv2.TM_CCOEFF_NORMED)
            _, score, _, (x, y) = cv2.minMaxLoc(matches)
            if score < .82 or not (1240 <= x + dx <= 1450 and 700 <= y + dy <= 820):
                return None
        elif score < .69:
            # 十尾二阶段营地的半透明小地图会盖住昵称中间。两端都要在相同位置匹配。
            width = self.map_name.shape[1]
            if not under_map or width < 100:
                return None
            if score >= .58 and x + 60 + 56 <= 1016 < x + 60 + width and y + 198 < 326:
                # 名字后半被地图盖住时，全名仍要有匹配，未遮挡的前段必须清晰且唯一。
                matches = cv2.matchTemplate(area, self.map_name[:, :56], cv2.TM_CCOEFF_NORMED)
                score = matches[y, x]
                if score < .86:
                    return None
            else:
                offset = width - 40
                start = cv2.matchTemplate(area[:, :-offset], self.map_name[:, :40], cv2.TM_CCOEFF_NORMED)
                end = cv2.matchTemplate(area[:, offset:], self.map_name[:, -40:], cv2.TM_CCOEFF_NORMED)
                matches = np.minimum(start, end)
                _, score, _, (x, y) = cv2.minMaxLoc(matches)
                if score < .80 or not (x + 60 < 1016 < x + 60 + width and y + 198 < 326):
                    return None
        # 遮挡、重名或同一画面有两处相近候选时，不代入队友位置。
        matches[max(0, y - 23):y + 23, max(0, x - 100):x + 100] = 0
        if matches.max() > score - .10:
            return None
        return x + dx, y + dy

    def _map_name_position(self, frame):
        """只用本号昵称左侧完整的金色菱形，跳过重叠或缺角的名牌。"""
        gray = cv2.cvtColor(frame.bgr[174:648], cv2.COLOR_BGR2GRAY)
        scores = cv2.matchTemplate(gray, self.map_name, cv2.TM_CCOEFF_NORMED)
        _, score, _, (x, y) = cv2.minMaxLoc(scores)
        if score < .67 or x < 122:
            return None
        scores[max(0, y - 10):y + 11, max(0, x - 15):x + 16] = 0
        if score - scores.max() < .08:
            return None

        y += 174
        # 昵称前依次有金色菱形队号和等级。确认队号还在，避免把技能、聊天当地图。
        badge = frame.hsv[y - 6:y + 41, x - 101:x - 59]
        # 他人的金色称号可能恰好遮住数字。菱形左右两角要同时可见。
        gold = cv2.inRange(badge, (14, 104, 119), (35, 255, 255))
        if cv2.countNonZero(gold[13:34, :9]) < 16 or cv2.countNonZero(gold[13:34, -9:]) < 16:
            return None
        return x, y

    def map_role(self, frame):
        """返回队长标志和小队编号。看不清红旗或队号时分别保留未知。"""
        location = self._map_name_position(frame)
        if location is None:
            return None, None
        x, y = location
        badge = frame.mask[y:y + 35, x - 94:x - 65]
        scores = [(_match(badge, markers()[f'squad_digit_{n}'])[0], n) for n in range(1, 5)]
        squad = _unique(scores, .73)
        area = frame.bgr[y + 5:y + 31, x - 122:x - 102].astype(np.int16)
        blue, green, red = cv2.split(area)
        mask = np.uint8((red - green > 50) & (red - blue > 52) & (red > 85))
        if _match(mask, _FLAG)[0] > .69:
            # 两个等级图标并排，第二个盖住昵称开头，无法确认队号和红旗属于谁。
            ranks = cv2.inRange(frame.hsv[y + 4:y + 32, x - 56:x + 28], (14, 105, 130), (36, 255, 255))
            if cv2.countNonZero(ranks[:, :35]) > 200 and cv2.countNonZero(ranks[:, 42:]) > 320:
                return None, None
            return True, squad
        # 名牌重叠时，队友的白字黑边会盖住红旗。此时能读出队号，不能据此撤销队长。
        white = (blue > 145) & (green > 145) & (red > 145)
        if np.count_nonzero(white) > 80 and np.count_nonzero(red < 45) > 45:
            return None, squad
        # 昵称只挡住旗面时，底下仍能看见旗杆。两处都缺少红色才确认不是队长。
        if cv2.countNonZero(mask[5:12, 5:16]) < 12 and cv2.countNonZero(mask[12:22, 4:9]) < 16:
            return False, squad
        return None, squad

    def map_captain(self, frame):
        return self.map_role(frame)[0]

    def damage_row(self, frame):
        """返回自己的昵称行顶端。战斗中排名会变化，不能复用上一帧的行号。"""
        matches = []
        for y in _DAMAGE_ROWS:
            area = frame.bgr[y - 5:y + 27, 23:39 + self.tally.shape[1]]
            score, x, dy = _match(cv2.cvtColor(area, cv2.COLOR_BGR2GRAY), self.tally)
            if abs(x - 8) > 4 or abs(dy - 6) > 2:
                score = 0
            matches.append((score, y))
        return _unique(matches, .55)

    def damage_bar(self, frame):
        """返回本号的伤害行和橙条长度。长度只表示相对值，不能直接换算成百分比。"""
        y = self.damage_row(frame)
        if y is None:
            return None
        return self._bar_at(frame, y)

    @staticmethod
    def _bar_at(frame, y, *, teammate=False):
        # 只在条带为空且百分比正好是 0.00% 时判零。100.00% 有相同的后缀。
        area = frame.bgr[y + 25:y + 35, 32:221].astype(np.int16)
        digits = frame.mask[y - 4:y + 26, 161:229]
        if not frame.attack_button and frame.has('squad_clock', .47):
            # 胜负横幅会把整张表压暗到约六成。数字和橙条要一起还原，避免把 100.00% 当成零。
            gray = cv2.cvtColor(frame.bgr[y - 4:y + 26, 161:229], cv2.COLOR_BGR2GRAY)
            if 135 <= gray.max() <= 178:
                digits = np.uint8(gray > 86)
                area = area * 8 // 5
        heights = _orange_heights(area)
        columns = heights >= 4
        width = int(np.count_nonzero(columns))
        if width >= 5 and np.count_nonzero(columns[:4]) >= 2:
            # 橙色奥义特效会从昵称一直盖到条框下方。正常条头的上下边沿是暗色。
            if frame.attack_button and np.all(heights[:5] == 10):
                edge = frame.bgr[y+35:y+36, 32:37].astype(np.int16)
                if _orange_heights(edge).all():
                    return None
            # 奥义大字也可能从条尾一直盖到百分号，露出的橙条看似连续。
            # 同时看到大片黑白笔画且百分号消失时，等下一帧，避免把恢复满条当成新伤害。
            if width < 180 and frame.attack_button:
                end = frame.bgr[y-7:y+46, 32+width:96+width]
                if (cv2.countNonZero(cv2.inRange(end, (220, 220, 220), (255, 255, 255))) >= 650
                        and cv2.countNonZero(cv2.inRange(end, (0, 0, 0), (27, 27, 27))) >= 340
                        and _match(digits[:, 37:], markers()['zero_damage'][:, 37:])[0] < .65):
                    return None
            # 奥义文字会遮住橙条中间一段。允许边缘有少量杂点，明显断开的条等下一帧。
            if columns[width + 3:].any():
                if not teammate or not frame.attack_button:
                    return None
                # 队友名牌的白字黑边可能伸到橙条左端。首尾都连续且缺口只在名牌下方时
                # 用右端估计队友条长。本号伤害进展、零伤和首伤判断始终不用补全值。
                end = int(np.flatnonzero(columns)[-1]) + 1
                gaps = np.flatnonzero(~columns[:end])
                if gaps[0] < 5 or gaps[-1] >= 64 or end - gaps[-1] <= 5:
                    return None
                cover = area[:, gaps]
                white = (cover.min(axis=2) > 128) & (np.ptp(cover, axis=2) < 45)
                if white.mean() < .10 or (cover.max(axis=2) < 75).mean() < .25:
                    return None
                width = end
            return y, width
        zero = markers()['zero_damage']
        score, x, top = _match(digits, zero)
        if y in _DAMAGE_ROWS[1:] and width <= 1 and frame.attack_button:
            # 后两名占比很小时，橙条可能只落在常规测量范围左侧的两列。
            # 要求条头和文字同时可信。长度 1 仅表示可见的最短条，不推断精确比例。
            head = _orange_heights(frame.bgr[y+25:y+35, 29:32].astype(np.int16))
            if head[0] <= 5 and np.all((head[1:] >= 7) & (head[1:] <= 9)):
                if width and heights[0] < 7:
                    return None
                if score < .78:
                    return (y, 1) if _tiny_percentage(digits, zero) else None
                if abs(x - 8) <= 1 and abs(top - 6) <= 1:
                    text = digits[top:top + zero.shape[0], x:x + zero.shape[1]]
                    if _nonzero_tenths(text, zero):
                        return y, 1
                return None
        if width:
            # 占比很低时只有两三列。必须从条头连续填满，排除单点闪光和仍显示 0.00% 的画面。
            if (2 <= width < 5 and np.all(heights[:width] >= 6) and score < .75
                    and cv2.countNonZero(digits) >= 200):
                return y, width
            return None
        # 0.08% 的条可能不到一像素。先定位整串，再分别确认三个 0。
        if score < .78:
            return None
        text = digits[top:top + zero.shape[0], x:x + zero.shape[1]]
        for column in (2, 16, 26):
            if cv2.countNonZero(text[7:12, column + 4:column + 7]) > 1:
                return None
            part = np.s_[1:18, column:column + 10]
            if _match(text[part], zero[part])[0] < .78:
                return None
        return y, 0


class LowDamageWatch:
    """按同帧排行橙条的总长估算本号占比。持续偏低只触发复查，不能据此认定打空。"""

    def __init__(self):
        self.share = None
        self.since = self.seen = 0
        self.lowest = 1
        self.active = False

    @staticmethod
    def last_bar_faded(frame):
        """只确认前两条仍清晰、末行只剩条头。不能据此认定本号排名或伤害。"""
        if not frame.attack_button:
            return False
        first, second, last = _DAMAGE_ROWS
        top = RaidMember._bar_at(frame, first, teammate=True)
        middle = RaidMember._bar_at(frame, second, teammate=True)
        if not top or not middle or top[1] < 180 or not 5 <= middle[1] <= top[1]:
            return False
        if RaidMember._bar_at(frame, last) is not None:
            return False
        # 名字或百分比突然被遮挡，但后半段仍能看见橙条时，不能当作过短。
        tail = frame.bgr[last+25:last+35, 34:221].astype(np.int16)
        return not (_orange_heights(tail) >= 4).any()

    @staticmethod
    def _last_row_negligible(frame, row):
        """只供第二名计算占比上界，不能据此把末名判为零伤。"""
        area = frame.bgr[row+25:row+35, 32:221].astype(np.int16)
        heights = _orange_heights(area)
        if (heights[1:] >= 4).any():
            return False
        if cv2.countNonZero(frame.mask[row:row+21, 174:217]) < 40:
            return heights[0] < 4
        # 末名占比降到百分之一左右时，数字还在，橙条只剩首列或已短到不显示。
        # 要求看清百分号和数字区域，整条消失时还要确认开头的“0.”。
        digits = frame.mask[row-4:row+26, 161:229]
        zero = markers()['zero_damage']
        score, x, y = _match(digits[:, 37:], zero[:, 37:])
        if score < .86 or abs(x - 8) > 2 or abs(y - 6) > 2:
            return False
        if 200 <= cv2.countNonZero(digits) <= 450:
            if heights[0] >= 6:
                return True
            if heights[0] < 4 and _match(digits[y:y+zero.shape[0], x:x+16], zero[:, :16])[0] >= .85:
                return True
        # 末名显示 0.51% 等窄数字时，百分号不动，“0.”向右移四像素。
        # 场景中的亮色会透过数字周围，只在橙条完全消失时复核文字黑边内的笔画。
        if heights[0] >= 4 or score < .89:
            return False
        body = digits[y+1:y+17, x:x+zero.shape[1]]
        return (210 <= cv2.countNonZero(body) <= 390
                and any(_match(body[:, dx:dx+16], zero[1:17, :16])[0] >= .84 for dx in (0, 4)))

    @staticmethod
    def _share(frame, damage):
        if not damage or damage[0] not in _DAMAGE_ROWS[1:] or not 0 < damage[1] < 96:
            # 第一名的橙条总是满格。零伤由开场逻辑单独处理。
            return
        widths = []
        for row in _DAMAGE_ROWS:
            bar = damage if damage[0] == row else RaidMember._bar_at(frame, row, teammate=True)
            if not bar:
                # 队员离开或末名橙条过短时，前两条给出占比上界。
                # 上界也低于两成才计入低伤观察，第一行或本号缺失仍然中断。
                if (row == _DAMAGE_ROWS[2] and damage[0] == _DAMAGE_ROWS[1]
                        and widths[0] >= 180 and 4 * damage[1] < widths[0]
                        and frame.attack_button and not frame.impact_flash
                        and LowDamageWatch._last_row_negligible(frame, row)):
                    return damage[1] / sum(widths)
                return
            widths.append(bar[1])
        # 加载占位、排名切换和特效遮挡时不估算。
        if widths[0] >= 180 and widths[0] >= widths[1] >= widths[2]:
            return damage[1] / sum(widths)

    def observe(self, frame, elapsed, damage):
        share = self._share(frame, damage)
        # 连续约三秒低于两成，且没有明显回升。允许短条有一两个像素的抖动。
        if (share is None or share >= .20 or self.share is None or self.share >= .20
                or not 0 < elapsed - self.seen <= 4.5 or share > self.lowest + .01):
            self.since = elapsed
            self.lowest = 1
        if share is not None:
            self.lowest = min(self.lowest, share)
        self.seen, self.share = elapsed, share
        self.active = elapsed - self.since >= 3
        return self.active
