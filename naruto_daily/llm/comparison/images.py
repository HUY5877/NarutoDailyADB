"""本地选择题回放沿用历史对测的截图尺寸和编码。"""
import cv2
import numpy as np

from naruto_daily.llm.transport import MultimodalError


MAX_IMAGE_EDGE = 1568


def prepare_image(png: bytes) -> bytes:
    try:
        frame = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_UNCHANGED)
    except cv2.error:
        raise MultimodalError('回放图片无法解析') from None
    if frame is None:
        raise MultimodalError('回放图片无法解析')
    height, width = frame.shape[:2]
    longest_edge = max(width, height)
    if longest_edge <= MAX_IMAGE_EDGE:
        return png
    scale = MAX_IMAGE_EDGE / longest_edge
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    resized = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
    success, encoded = cv2.imencode('.png', resized)
    if not success:
        raise MultimodalError('回放图片缩放编码失败')
    return encoded.tobytes()
