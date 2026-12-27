from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
import sys

import cv2
import numpy as np

from .ldplayer_capture import BMP_HEADER, FRAME_SIZE


def configure_opencv_threads() -> None:
    # 秘境已经并行检查同一帧。只在任务进程启动时设置，避免每个实例再占满所有核。
    if sys.platform == "win32":
        cv2.setNumThreads(1)


class VisualError(RuntimeError):
    """当前截图无法解析或尚未确认；观察可以重新截图。"""


class NonRetryableVisualError(VisualError):
    """资源或配置无效，重新观察无法恢复。"""


class TemplateConfigurationError(NonRetryableVisualError):
    """模板资源或检测区域配置无效，重新截图无法恢复。"""


def is_memory_error(error: BaseException) -> bool:
    return isinstance(error, MemoryError) or (isinstance(error, cv2.error) and error.code == cv2.Error.StsNoMem)


@contextmanager
def stop_on_memory_error():
    """任务停止后清空截图缓存，明确报告内存不足，避免再当作画面未识别。"""
    try:
        yield
    except (MemoryError, cv2.error) as exc:
        if not is_memory_error(exc):
            raise
        clear_frame_cache()
        raise NonRetryableVisualError("系统内存不足，已停止当前任务。请释放内存后重试") from exc


def bundled_template(filename: str) -> Path:
    """内置模板在安装包内，源码运行时则在项目根目录的 assets 下。"""
    package = Path(__file__).resolve().parents[1]
    installed = package / "assets" / filename
    return installed if installed.is_file() else package.parent / "assets" / filename


def decode_frame_once(data, mode: int = cv2.IMREAD_COLOR) -> np.ndarray:
    try:
        if mode == cv2.IMREAD_COLOR and len(data) == len(BMP_HEADER) + FRAME_SIZE and data.startswith(BMP_HEADER):
            # 仅处理与雷电战斗截图逐字节一致的位图头。一次翻转得到连续像素，
            # 灰度仍用原解码器，避免另做灰度转换时的舍入差异影响模板识别。
            pixels = np.frombuffer(data, np.uint8, offset=len(BMP_HEADER))
            image = pixels.reshape(1080, 1920, 3)[::-1].copy()
        else:
            image = cv2.imdecode(np.frombuffer(data, dtype=np.uint8), mode)
    except cv2.error as exc:
        if is_memory_error(exc):
            raise
        raise VisualError("无法解析 ADB 截图") from exc
    if image is None:
        raise VisualError("无法解析 ADB 截图")
    image.setflags(write=False)
    return image


_decode_frame = lru_cache(maxsize=4)(decode_frame_once)


def clear_frame_cache() -> None:
    """释放最近的截图及其解码结果，保留静态模板。"""
    _decode_frame.cache_clear()


def _decode_png(data: bytes) -> np.ndarray:
    return _decode_frame(bytes(data), cv2.IMREAD_COLOR)


def _decode_gray_png(data: bytes) -> np.ndarray:
    return _decode_frame(bytes(data), cv2.IMREAD_GRAYSCALE)


def _template_key(path: Path) -> tuple[Path, int, int]:
    try:
        resolved = Path(path).resolve()
        stat = resolved.stat()
    except OSError as exc:
        raise TemplateConfigurationError(f"无法读取模板图片：{path}") from exc
    return resolved, stat.st_mtime_ns, stat.st_size


@lru_cache(maxsize=128)
def _read_template(path: Path, mtime_ns: int, size: int) -> np.ndarray:
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError as exc:
        raise TemplateConfigurationError(f"无法读取模板图片：{path}") from exc
    try:
        template = cv2.imdecode(data, cv2.IMREAD_UNCHANGED)
    except cv2.error as exc:
        if is_memory_error(exc):
            raise
        raise TemplateConfigurationError(f"无法解析模板图片：{path}") from exc
    if template is None:
        raise TemplateConfigurationError(f"无法解析模板图片：{path}")
    template.setflags(write=False)
    return template


def _load_template(path: Path) -> np.ndarray:
    return _read_template(*_template_key(path))


@lru_cache(maxsize=128)
def _prepare_template(
    path: Path, mtime_ns: int, size: int,
) -> tuple[np.ndarray, np.ndarray | None, bool]:
    loaded_template = _read_template(path, mtime_ns, size)
    mask = None
    if loaded_template.ndim == 3 and loaded_template.shape[2] == 4:
        template = loaded_template[:, :, :3]
        alpha = loaded_template[:, :, 3]
        if not np.any(alpha):
            raise TemplateConfigurationError("透明模板没有任何可识别内容")
        mask = cv2.merge((alpha, alpha, alpha))
        mask.setflags(write=False)
    else:
        template = loaded_template
    return template, mask, float(template.std()) < 1e-6


@lru_cache(maxsize=8)
def _strong_channel(path: Path, mtime_ns: int, size: int):
    template, _, _ = _prepare_template(path, mtime_ns, size)
    _, std = cv2.meanStdDev(template)
    channel = int(std.argmax())
    if std[channel, 0] < 25:
        return None
    single = cv2.extractChannel(template, channel)
    single.setflags(write=False)
    return channel, single


@lru_cache(maxsize=4)
def _close_shapes(path: Path, mtime_ns: int, size: int):
    source = _read_template(path, mtime_ns, size)
    shapes = []
    # 常规页面、招募、街景和展开中的提示框。透明区域也参与比较，保留笔画间的空隙。
    for scale in (1.0, 0.9, 0.8, 0.7, 0.6, 0.5):
        scaled = cv2.resize(source, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        shape = cv2.GaussianBlur(scaled[:, :, 3], (3, 3), 0)
        shapes.append((shape, scaled))
    return tuple(shapes)


def _locate_close(region: np.ndarray, shapes):
    height, width = region.shape[:2]
    candidates = [(shape, image) for shape, image in shapes
                  if shape.shape[0] <= height and shape.shape[1] <= width]
    if not candidates:
        raise TemplateConfigurationError("模板尺寸大于检测区域")

    # 只保留亮橙色，排除棕色木梁和被弹窗遮暗的叉。平滑处理缩放造成的边缘差异。
    orange = cv2.inRange(cv2.cvtColor(region, cv2.COLOR_BGR2HSV), (2, 165, 150), (22, 255, 255))
    orange = cv2.GaussianBlur(orange, (3, 3), 0)

    best = None
    for shape, image in candidates:
        scores = cv2.matchTemplate(orange, shape, cv2.TM_CCOEFF_NORMED)
        _, score, _, point = cv2.minMaxLoc(scores)
        if best is None or score > best[0]:
            best = score, point, image
    return best


def find_template_in_png(
    png_data: bytes,
    template_path: Path,
    roi: tuple[int, int, int, int],
    threshold: float,
    *,
    presence_only: bool = False,
) -> tuple[tuple[int, int] | None, float]:
    """仅判断是否命中时，可提前排除明显不符的颜色。提前排除时不计算实际分数。"""
    screen = _decode_png(png_data)
    key = _template_key(template_path)
    template, mask, flat = _prepare_template(*key)
    left, top, right, bottom = roi
    region = screen[top:bottom, left:right]
    if key[0].name == "promo_close.png" and mask is not None and not mask.all():
        shape_score, (x, y), close = _locate_close(region, _close_shapes(*key))
        if shape_score < 0.90:
            return None, shape_score
        # 只在最佳轮廓位置核对原有的彩色相似度和配置阈值，避免再次选中别处的木梁。
        left, top = left + x, top + y
        region = region[y:y + close.shape[0], x:x + close.shape[1]]
        template, mask = close[:, :, :3], close[:, :, 3]

    template_height, template_width = template.shape[:2]
    if region.shape[0] < template_height or region.shape[1] < template_width:
        raise TemplateConfigurationError("模板尺寸大于检测区域")

    if mask is not None:
        result = cv2.matchTemplate(region, template, cv2.TM_CCORR_NORMED, mask=mask)
        result = np.nan_to_num(result, nan=-1.0, posinf=-1.0, neginf=-1.0)
        _, maximum, _, maximum_location = cv2.minMaxLoc(result)
        score = float(maximum)
        location = maximum_location
    elif flat:
        result = cv2.matchTemplate(region, template, cv2.TM_SQDIFF_NORMED)
        minimum, _, minimum_location, _ = cv2.minMaxLoc(result)
        score = 1.0 - float(minimum)
        location = minimum_location
    else:
        if (presence_only and threshold >= .9 and template.ndim == 3 and template.shape[2] == 3
                and template.dtype == np.uint8):
            # 去均值后，变化最大的通道至少占模板能量的 1/3。若该通道最高相关性不到 .4，
            # 三通道得分至多 sqrt(2/3 + .4²/3) < .85。所有可能命中的位置仍用彩色原图核对。
            strong = _strong_channel(*key)
            if strong:
                channel, single = strong
                scores = cv2.matchTemplate(cv2.extractChannel(region, channel), single, cv2.TM_CCOEFF_NORMED)
                if cv2.minMaxLoc(scores)[1] < .4:
                    return None, -1.
        result = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, maximum, _, maximum_location = cv2.minMaxLoc(result)
        score = float(maximum)
        location = maximum_location

    if score < threshold:
        return None, score
    center = (left + location[0] + template_width // 2, top + location[1] + template_height // 2)
    return center, score
