import os
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import (
    TemplateConfigurationError, VisualError, _decode_gray_png, _decode_png, _load_template, find_template_in_png,
)


def encode(image):
    ok, data = cv2.imencode(".png", image)
    assert ok
    return data.tobytes()


@pytest.mark.parametrize('channel', range(3))
def test_presence_rejects_unrelated_frames_without_a_full_color_match(tmp_path, channel):
    rng = np.random.default_rng(231)
    template = np.full((35, 47, 3), 117, np.uint8)
    template[:, :, channel] = rng.integers(0, 256, template.shape[:2], dtype=np.uint8)
    path = tmp_path / 'title.png'
    path.write_bytes(encode(template))
    frame = encode(rng.integers(0, 256, (90, 120, 3), dtype=np.uint8))
    args = frame, path, (0, 0, 120, 90), .9
    with patch.object(cv2, 'matchTemplate', wraps=cv2.matchTemplate) as match:
        assert find_template_in_png(*args, presence_only=True) == (None, -1.)
    assert match.call_count == 1
    assert match.call_args.args[1].ndim == 2
    center, score = find_template_in_png(*args)
    assert center is None and -1 < score < .9


@pytest.mark.parametrize('noise', [0, 18, 23, 45])
def test_presence_keeps_the_color_score_and_coordinates_for_candidates(tmp_path, noise):
    rng = np.random.default_rng(44)
    template = rng.integers(51, 205, (32, 44, 3), dtype=np.uint8)
    path = tmp_path / 'overlay.png'
    path.write_bytes(encode(template))
    screen = np.zeros((100, 120, 3), np.uint8)
    screen[37:69, 36:80] = np.clip(template + rng.normal(0, noise, template.shape), 0, 255)
    args = encode(screen), path, (10, 15, 108, 78), .9
    center, score = find_template_in_png(*args)
    assert center == ((58, 53) if noise <= 18 else None)
    assert find_template_in_png(*args, presence_only=True) == (center, score)


def test_a_matching_strong_channel_cannot_confirm_a_wrong_color(tmp_path):
    rng = np.random.default_rng(137)
    template = rng.integers(0, 256, (40, 50, 3), dtype=np.uint8)
    path = tmp_path / 'color.png'
    path.write_bytes(encode(template))
    channel = np.argmax(template.std(axis=(0, 1)))
    screen = 255-template
    screen[:, :, channel] = template[:, :, channel]
    assert find_template_in_png(encode(screen), path, (0, 0, 50, 40), .9, presence_only=True)[0] is None


@pytest.mark.parametrize('kind', ['透明', '单色', '低对比度', '低阈值'])
def test_presence_leaves_other_matching_modes_unchanged(tmp_path, kind):
    rng = np.random.default_rng(751)
    template = rng.integers(0, 256, (32, 40, 3), dtype=np.uint8)
    if kind == '透明':
        template = np.dstack((template, np.full(template.shape[:2], 220, np.uint8)))
    if kind == '单色':
        template[:] = 150
    if kind == '低对比度':
        template = 120 + template // 8
    path = tmp_path / 'other.png'
    path.write_bytes(encode(template))
    screen = encode(rng.integers(0, 256, (60, 80, 3), dtype=np.uint8))
    args = screen, path, (0, 0, 80, 60), .8 if kind == '低阈值' else .9
    assert find_template_in_png(*args, presence_only=True) == find_template_in_png(*args)


def test_same_frame_and_templates_are_decoded_once(tmp_path):
    screen = np.random.default_rng(176).integers(0, 256, (30, 40, 3), dtype=np.uint8)
    png = encode(screen)
    paths = [tmp_path / "first.png", tmp_path / "second.png"]
    for x, path in zip((2, 20), paths):
        template = cv2.cvtColor(screen[10:16, x:x+6], cv2.COLOR_BGR2BGRA)
        template[0, 0, 3] = 0
        assert cv2.imwrite(str(path), template)

    with (patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode,
          patch.object(cv2, 'merge', wraps=cv2.merge) as merge,
          patch.object(cv2, 'matchTemplate', wraps=cv2.matchTemplate) as match):
        for _ in range(2):
            for path, expected_x in zip(paths, (5, 23)):
                center, _ = find_template_in_png(png, path, (0, 0, 40, 30), .99)
                assert center == (expected_x, 13)
        assert [call.args[1] for call in decode.call_args_list] == [
            cv2.IMREAD_COLOR, cv2.IMREAD_UNCHANGED, cv2.IMREAD_UNCHANGED,
        ]
        assert merge.call_count == 2
        for call in match.call_args_list:
            assert not call.args[0].flags.writeable
            assert not call.args[1].flags.writeable
            assert not call.kwargs['mask'].flags.writeable
        assert not _load_template(paths[0]).flags.writeable


@pytest.mark.parametrize('change_size', [False, True], ids=['mtime', 'size'])
def test_replacing_template_invalidates_preprocessing(tmp_path, change_size):
    screen = np.random.default_rng(42).integers(0, 256, (20, 40, 3), dtype=np.uint8)
    png = encode(screen)
    path = tmp_path / 'button.bmp'
    assert cv2.imwrite(str(path), screen[4:10, 2:8])
    roi = (0, 0, 40, 20)
    assert find_template_in_png(png, path, roi, .99)[0] == (5, 7)
    before = path.stat()

    width = 10 if change_size else 6
    assert cv2.imwrite(str(path), screen[4:10, 20:20+width])
    mtime = before.st_mtime_ns if change_size else before.st_mtime_ns + 2_000_000_000
    os.utime(path, ns=(before.st_atime_ns, mtime))
    assert find_template_in_png(png, path, roi, .99)[0] == (20 + width // 2, 7)


@pytest.mark.parametrize('data', [b'', b'corrupt image'])
def test_failed_screenshot_decode_is_retried(data):
    with patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode:
        for _ in range(2):
            with pytest.raises(VisualError, match='无法解析 ADB 截图'):
                _decode_png(data)
        assert decode.call_count == 2


def test_gray_frame_uses_original_decoder_and_snapshots_mutable_input():
    rng = np.random.default_rng(249)
    data = bytearray(encode(rng.integers(0, 256, (16, 19, 3), dtype=np.uint8)))
    expected = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_GRAYSCALE)
    gray = _decode_gray_png(data)
    assert np.array_equal(gray, expected) and not gray.flags.writeable
    assert _decode_gray_png(bytes(data)) is gray
    assert _decode_png(data).shape == (16, 19, 3)
    data[:] = encode(np.zeros((16, 19, 3), np.uint8))
    assert not _decode_gray_png(data).any()
    assert np.array_equal(gray, expected)


def test_battle_bitmap_color_is_contiguous_read_only_and_gray_uses_the_original_decoder():
    screen = np.random.default_rng(17).integers(0, 256, (1080, 1920, 3), dtype=np.uint8)
    bmp = cv2.imencode('.bmp', screen)[1]
    data = bmp.tobytes()
    expected = cv2.imdecode(bmp, cv2.IMREAD_GRAYSCALE)
    with patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode:
        color = _decode_png(data)
        assert np.array_equal(color, screen)
        assert color.flags.c_contiguous and not color.flags.writeable
        assert _decode_png(data) is color
        decode.assert_not_called()
        assert np.array_equal(_decode_gray_png(data), expected)
        assert decode.call_count == 1


def test_same_size_top_down_bitmap_uses_normal_decoder():
    import struct
    screen = np.zeros((1080, 1920, 3), np.uint8)
    screen[0, 0] = (32, 128, 254)
    bmp = cv2.imencode('.bmp', screen[::-1])[1]
    struct.pack_into('<i', bmp, 22, -1080)
    with patch.object(cv2, 'imdecode', wraps=cv2.imdecode) as decode:
        assert np.array_equal(_decode_png(bmp.tobytes()), screen)
        assert decode.call_count == 1


def test_missing_corrupt_and_transparent_template_errors(tmp_path):
    path = tmp_path / 'template.png'
    png = encode(np.zeros((10, 10, 3), np.uint8))
    for content, message in [(None, '无法读取'), (b'', '无法解析'), (encode(np.zeros((4, 4, 4), np.uint8)), '透明模板')]:
        if content is not None:
            path.write_bytes(content)
        with pytest.raises(TemplateConfigurationError, match=message):
            find_template_in_png(png, path, (0, 0, 10, 10), .9)


def test_find_template_returns_android_center_and_score(tmp_path):
    template = np.zeros((20, 30, 3), dtype=np.uint8)
    template[:, :10] = (0, 128, 255)
    template[5:15, 12:25] = (255, 255, 255)
    screen = np.zeros((200, 300, 3), dtype=np.uint8)
    screen[90:110, 140:170] = template
    template_path = tmp_path / "claim.png"
    cv2.imwrite(str(template_path), template)

    center, score = find_template_in_png(encode(screen), template_path, (100, 60, 220, 150), 0.85)

    assert center == (155, 100)
    assert score >= 0.99


def test_find_template_returns_none_below_threshold(tmp_path):
    template = np.full((20, 30, 3), 255, dtype=np.uint8)
    screen = np.zeros((200, 300, 3), dtype=np.uint8)
    template_path = tmp_path / "claim.png"
    cv2.imwrite(str(template_path), template)

    center, score = find_template_in_png(encode(screen), template_path, (100, 60, 220, 150), 0.85)

    assert center is None
    assert score < 0.85


def test_transparent_template_ignores_popup_background(tmp_path):
    template = np.zeros((24, 24, 4), dtype=np.uint8)
    cv2.line(template, (3, 3), (20, 20), (0, 80, 255, 255), 5)
    cv2.line(template, (20, 3), (3, 20), (0, 80, 255, 255), 5)
    screen = np.full((120, 180, 3), (130, 60, 170), dtype=np.uint8)
    alpha = template[:, :, 3] > 0
    target = screen[50:74, 90:114]
    target[alpha] = template[:, :, :3][alpha]
    template_path = tmp_path / "透明关闭叉.png"
    cv2.imencode(".png", template)[1].tofile(template_path)

    center, score = find_template_in_png(encode(screen), template_path, (60, 30, 140, 100), 0.80)

    assert center == (102, 62)
    assert score >= 0.99


def test_claim_template_rejects_unreached_reward():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "prayer_unreached.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "prayer_claim.png",
        (0, 0, 341, 255),
        0.85,
    )

    assert center is None
    assert score < 0.5


def test_organization_prayer_label_rejects_ninja_recruit_card():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "ninja_recruit_card.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "organization_pray_label.png",
        (0, 0, 400, 220),
        0.85,
    )

    assert center is None
    assert score < 0.6


def test_coin_fortune_label_matches_task_card():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "coin_fortune_card.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "coin_fortune_label.png",
        (0, 300, 373, 430),
        0.85,
    )

    assert center == (187, 365)
    assert score >= 0.99


def test_free_fortune_template_matches_free_button_but_rejects_paid_button():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "coin_fortune_buttons.png").read_bytes()
    template = project_root / "assets" / "free_fortune_once.png"

    free_center, free_score = find_template_in_png(screenshot, template, (0, 0, 450, 188), 0.85)
    paid_center, paid_score = find_template_in_png(screenshot, template, (450, 0, 809, 188), 0.85)

    assert free_center == (252, 85)
    assert free_score >= 0.99
    assert paid_center is None
    assert paid_score < 0.85


def test_generic_close_template_rejects_real_main_page_top_right_icons():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "main_page_top_right.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "promo_close.png",
        (0, 0, 220, 180),
        0.95,
    )

    assert center is None
    assert score < 0.95


def test_ninja_recruit_label_matches_only_its_task_card():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "ninja_recruit_card.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "ninja_recruit_label.png",
        (0, 0, 400, 220),
        0.85,
    )

    assert center == (232, 100)
    assert score >= 0.99


def test_recruit_sidebar_templates_match_labels_and_dedicated_red_dots():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "advanced_recruit_page.png").read_bytes()

    advanced_tab, advanced_tab_score = find_template_in_png(
        screenshot,
        project_root / "assets" / "advanced_recruit_tab.png",
        (0, 150, 300, 350),
        0.90,
    )
    advanced_dot, advanced_dot_score = find_template_in_png(
        screenshot,
        project_root / "assets" / "recruit_red_dot.png",
        (170, 180, 270, 300),
        0.95,
    )
    ordinary_tab, ordinary_tab_score = find_template_in_png(
        screenshot,
        project_root / "assets" / "ordinary_recruit_tab.png",
        (0, 780, 300, 1030),
        0.90,
    )
    ordinary_dot, ordinary_dot_score = find_template_in_png(
        screenshot,
        project_root / "assets" / "recruit_red_dot.png",
        (170, 800, 270, 980),
        0.95,
    )

    assert advanced_tab == (127, 260)
    assert advanced_tab_score >= 0.99
    assert advanced_dot == (219, 230)
    assert advanced_dot_score >= 0.99
    assert ordinary_tab == (128, 909)
    assert ordinary_tab_score >= 0.99
    assert ordinary_dot == (219, 871)
    assert ordinary_dot_score >= 0.95


def test_recruit_confirm_template_matches_left_confirm_and_rejects_paid_choices():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "recruit_result.png").read_bytes()
    template = project_root / "assets" / "recruit_confirm.png"

    confirm_center, confirm_score = find_template_in_png(
        screenshot,
        template,
        (350, 700, 800, 1000),
        0.90,
    )
    paid_center, paid_score = find_template_in_png(
        screenshot,
        template,
        (800, 700, 1500, 1000),
        0.90,
    )

    assert confirm_center == (598, 843)
    assert confirm_score >= 0.99
    assert paid_center is None
    assert paid_score < 0.90


def test_fortune_close_is_found_only_after_extending_recruit_return_area_downward():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "fortune_page_close.png").read_bytes()
    template = project_root / "assets" / "promo_close.png"

    old_center, old_score = find_template_in_png(
        screenshot,
        template,
        (1700, 0, 1920, 180),
        0.95,
    )
    extended_center, extended_score = find_template_in_png(
        screenshot,
        template,
        (1650, 0, 1920, 300),
        0.95,
    )

    assert old_center is None
    assert old_score < 0.95
    assert extended_center == (1754, 175)
    assert extended_score >= 0.99


def test_extended_fortune_close_area_still_rejects_main_page_activity_button():
    project_root = Path(__file__).parents[1]
    screenshot = (project_root / "tests" / "fixtures" / "main_page_activity_icon.png").read_bytes()

    center, score = find_template_in_png(
        screenshot,
        project_root / "assets" / "promo_close.png",
        (1650, 0, 1920, 300),
        0.95,
    )

    assert center is None
    assert score < 0.95


def test_configured_ordinary_recruit_targets_cover_both_sidebar_layouts():
    from naruto_daily.config import load_settings

    root = Path(__file__).parents[1]
    settings = load_settings(root / "config.example.json")
    action = next(a for a in settings.tasks["recruit"] if a["type"] == "handle_free_recruit")
    for filename, expected_dot, expected_tab in (
        ("advanced_recruit_page.png", (219, 871), (128, 909)),
        ("recruit_sidebar_shifted.png", (218, 742), (127, 780)),
    ):
        png = (root / "tests/fixtures" / filename).read_bytes()
        for key, expected in (("ordinary_red_dot", expected_dot), ("ordinary_tab", expected_tab)):
            target = action[key]
            center, score = find_template_in_png(
                png, root / target["template"],
                tuple(target[k] for k in ("left", "top", "right", "bottom")), target["threshold"],
            )
            assert center == expected, (filename, key, center, score)


def test_configured_ordinary_recruit_tab_matches_near_screen_bottom():
    from naruto_daily.config import load_settings

    root = Path(__file__).parents[1]
    settings = load_settings(root / "config.example.json")
    action = next(a for a in settings.tasks["recruit"] if a["type"] == "handle_free_recruit")
    target = action["ordinary_tab"]
    fixture = root / "tests/fixtures/recruit_sidebar_shifted.png"
    screen = cv2.imdecode(np.fromfile(fixture, dtype=np.uint8), cv2.IMREAD_COLOR)
    sidebar = screen[200:, :250]
    # 将原图中 y=780 的标签移到 y=1007，字样完整可见，模板下沿到达 y=1034。
    sidebar[:] = np.roll(sidebar, 1007 - 780, axis=0)

    roi = tuple(target[k] for k in ("left", "top", "right", "bottom"))
    center, score = find_template_in_png(encode(screen), root / target["template"], roi, target["threshold"])
    assert center == (127, 1007), score


def test_shifted_sidebar_still_rejects_missing_advanced_dot():
    from naruto_daily.config import load_settings

    root = Path(__file__).parents[1]
    settings = load_settings(root / "config.example.json")
    action = next(a for a in settings.tasks["recruit"] if a["type"] == "handle_free_recruit")
    png = (root / "tests/fixtures/recruit_sidebar_shifted.png").read_bytes()
    for key in ("advanced_red_dot",):
        target = action[key]
        center, score = find_template_in_png(
            png, root / target["template"],
            tuple(target[k] for k in ("left", "top", "right", "bottom")), target["threshold"],
        )
        assert center is None, (key, center, score)
