"""为旧模型对测从原始截图重建冻结的竖牌候选图及坐标。"""

import cv2
import numpy as np

from naruto_daily.common.visual import VisualError


def entry_candidates(png):
    """提出白字深色描边的竖排文字区域；不判断文字含义、不匹配模板。"""
    frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise VisualError('秘境入口截图无法解码')
    height, width = frame.shape[:2]
    scale = width / 1920
    low, high = frame.min(axis=2), frame.max(axis=2)
    dark = cv2.dilate((high < 95).astype(np.uint8), np.ones((max(1, round(9*scale)),)*2, np.uint8))
    mask = ((low > 175) & ((high.astype(int)-low) < 65) & (dark > 0)).astype(np.uint8)*255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                           np.ones((max(1, round(27*scale)), max(1, round(9*scale))), np.uint8))
    boxes = []
    for contour in cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, y, w, h = cv2.boundingRect(contour)
        if (90*scale <= h <= 400*scale and 15*scale <= w <= 180*scale
                and h > w*1.5 and y > height*.11 and y+h < height*.84):
            boxes.append((x, y, w, h))
    boxes.sort(key=lambda box: (box[0], box[1]))
    if not boxes or len(boxes) > 32:
        return None, {}
    columns = min(8, len(boxes))
    sheet = np.full((((len(boxes)+columns-1)//columns)*300, columns*180, 3), 245, np.uint8)
    centers = {}
    for index, (x, y, w, h) in enumerate(boxes, start=1):
        centers[index] = (x+w//2, y+h//2)
        # 给模型看文字周围少量背景，编号在图片外，不遮挡文字。
        pad = max(4, round(10*scale))
        crop = frame[max(0,y-pad):min(height,y+h+pad), max(0,x-pad):min(width,x+w+pad)]
        ratio = min(160/crop.shape[1], 255/crop.shape[0])
        crop = cv2.resize(crop, (max(1,round(crop.shape[1]*ratio)), max(1,round(crop.shape[0]*ratio))))
        sx, sy = ((index-1)%columns)*180, ((index-1)//columns)*300
        cv2.putText(sheet, str(index), (sx+70,sy+28), cv2.FONT_HERSHEY_SIMPLEX, .8, (0,0,0), 2)
        sheet[sy+40:sy+40+crop.shape[0],sx+10:sx+10+crop.shape[1]] = crop
    return cv2.imencode('.png', sheet)[1].tobytes(), centers


def parse_entry_center(result, page, name, centers):
    """模型只选当前截图中的候选编号，原图坐标由代码持有。"""
    if not isinstance(result, dict) or result.get('page') != page or result.get('name') != name:
        return None
    candidate_id = result.get('candidate_id')
    if type(candidate_id) is not int:
        return None
    return centers.get(candidate_id)
