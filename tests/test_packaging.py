import shutil
import subprocess
import sys
import tarfile
from pathlib import Path
from zipfile import ZipFile


SHARED_TEMPLATES = {
    "qq_android": "qq_android_button.png",
    "start_game": "start_game_button.png",
    "switch_account": "qq_account_switch_account.png",
}
SERVICE_TEMPLATES = {
    "add_account", "game_back", "other_login", "qr_heading", "scan_login",
    "startup_ad_close",
    "web_qr_heading", "web_qr_instruction", "web_qr_expired",
    "qq_ios", "wechat_android", "wechat_ios", "wechat_qr_instruction", "wechat_qr_cancel",
}
PACKAGED_TEMPLATES = {
    *SHARED_TEMPLATES.values(),
    "team_raid_label.png", "go_now_button.png", "completed_stamp.png",
    *(f"login_{name}.png" for name in SERVICE_TEMPLATES),
    "announcement_close.png",
    "secret_ninja_confirm.png", "secret_ninja_info.png", "secret_ninja_outfit.png", "secret_ninja_return.png",
    "secret_poison_failure.png", "secret_poison_boss_name.png", "secret_poison_boss_wind.png",
    "secret_exit_battle.png", "secret_exit_question.png", "secret_result_marker.png",
    "secret_reward_overlay.png", "abundance_result_dismiss.png",
}


def copy_build_project(tmp_path):
    project_root = Path(__file__).parents[1]
    build_root = tmp_path / "构建副本"
    build_root.mkdir()
    for filename in ("pyproject.toml", "setup.py"):
        shutil.copy2(project_root / filename, build_root / filename)
    for package in ("naruto_daily", "naruto_weekly", "naruto_team_raid"):
        shutil.copytree(
            project_root / package, build_root / package,
            # 本地模型缓存不属于发行包。
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".env", ".data"),
        )
    shutil.copytree(project_root / "assets", build_root / "assets")
    return build_root


def run_python(code, cwd, *arguments):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code, *map(str, arguments)],
        cwd=cwd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    return result


def test_editable_build_accepts_shared_assets_package(tmp_path):
    run_python(
        "import setuptools.build_meta as backend; backend.get_requires_for_build_editable()",
        copy_build_project(tmp_path),
    )


def test_sdist_rebuilds_wheel_with_shared_templates_usable_outside_checkout(tmp_path):
    build_root = copy_build_project(tmp_path)
    run_python(
        "import setuptools.build_meta as backend; backend.build_sdist('dist')",
        build_root,
    )
    sdist = next((build_root / "dist").glob("*.tar.gz"))
    extracted_source = tmp_path / "源码发行包"
    extracted_source.mkdir()
    with tarfile.open(sdist) as archive:
        archive.extractall(extracted_source, filter="data")
    source_root = next(extracted_source.iterdir())
    assert (source_root / "setup.py").is_file()
    assert (source_root / "assets" / "__init__.py").is_file()
    for filename in PACKAGED_TEMPLATES:
        assert (source_root / "assets" / filename).read_bytes() == (
            build_root / "assets" / filename
        ).read_bytes()

    run_python(
        "import setuptools.build_meta as backend; backend.build_wheel('dist')",
        source_root,
    )
    wheel = next((source_root / "dist").glob("*.whl"))
    installed_root = tmp_path / "安装副本"
    with ZipFile(wheel) as archive:
        expected_pngs = {
            f"naruto_daily/assets/{filename}" for filename in PACKAGED_TEMPLATES
        }
        actual_pngs = {name for name in archive.namelist() if name.endswith(".png")}
        assert actual_pngs == expected_pngs
        for filename in PACKAGED_TEMPLATES:
            assert archive.read(f"naruto_daily/assets/{filename}") == (
                build_root / "assets" / filename
            ).read_bytes()
        archive.extractall(installed_root)

    unrelated_cwd = tmp_path / "其他工作目录"
    unrelated_cwd.mkdir()
    run_python(
        """
import sys
from pathlib import Path

import cv2
import numpy as np

installed_root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(installed_root))
from naruto_daily.login_service import qr_navigation
from naruto_daily.secret_realm import boss_detection, hud, ninja_selection, result_detection

assert Path(hud.__file__).resolve().is_relative_to(installed_root)
assert all(hud._templates()[name].size for name in hud.REALMS)
assert result_detection._failure_templates()
assert boss_detection._ending_templates()
for filename in ("secret_poison_boss_wind.png", "secret_poison_boss_name.png"):
    assert boss_detection._template(filename) is not None
for name in ninja_selection._TARGETS:
    assert ninja_selection._template(name) is not None

from naruto_team_raid.vision import markers, ORIGINS
from naruto_team_raid.lobby import RAID_CARD
from naruto_team_raid.ten_tails import handle_ten_tails
from naruto_weekly.entry import enter_arena
from naruto_weekly.battle import run_duel_battle
from naruto_weekly.more.vision import markers as more_markers
from naruto_daily.runner import ActionRunner
from naruto_daily.common.battle_result import failure_banner_visible

gray = np.zeros((675, 1200), np.uint8)
failure = cv2.imdecode(np.frombuffer(
    (installed_root / 'naruto_daily/assets/secret_poison_failure.png').read_bytes(), np.uint8), 0)
h, w = failure.shape
gray[150:150 + h, 400:400 + w] = failure
assert failure_banner_visible(gray)

assert handle_ten_tails.__module__ == 'naruto_team_raid.ten_tails.handler'
for field in ('template', 'button_template', 'completed_template'):
    template = RAID_CARD[field]
    assert template.is_relative_to(installed_root) and template.is_file()
assert run_duel_battle.__module__ == 'naruto_weekly.battle'
assert enter_arena.__module__ == 'naruto_weekly.entry'
assert {'card_duel', 'card_hundred', 'card_squad', 'card_team', 'stamp'} <= more_markers().keys()
assert (installed_root / 'naruto_weekly/more/README.md').is_file()
assert not (installed_root / 'naruto_daily/arena').exists()
assert not (installed_root / 'naruto_daily/ten_tails').exists()
assert set(markers()) == set(ORIGINS)
assert (installed_root / 'naruto_team_raid/room_names.ps1').is_file()
assert all(mask.dtype == np.uint8 and mask.ndim == 2 for mask in markers().values())
assert Path(qr_navigation.__file__).resolve().is_relative_to(installed_root)
names = ('qq_android', 'start_game', 'switch_account', 'add_account',
         'game_back', 'other_login', 'qr_heading', 'scan_login',
         'startup_ad_close',
         'web_qr_heading', 'web_qr_instruction', 'web_qr_expired',
         'qq_ios', 'wechat_android', 'wechat_ios', 'wechat_qr_instruction', 'wechat_qr_cancel')
for name in names:
    template = qr_navigation._template(name)
    assert template is not None and template.ndim == 2 and template.size > 0, name

def frame_with(*placements):
    frame = np.full((1080, 1920, 3), 255, np.uint8)
    for name, x, y in placements:
        template = qr_navigation._template(name)
        h, w = template.shape
        frame[y:y+h, x:x+w] = cv2.cvtColor(template, cv2.COLOR_GRAY2BGR)
    return frame

frame = frame_with(('qq_android', 1400, 770))
frame[910:942, 142:176] = (100, 235, 45)
assert qr_navigation.choose_action(frame, '').name == 'qq_android'
assert qr_navigation.choose_action(
    frame_with(('switch_account', 900, 905)), ''
).name == 'switch_account'
assert qr_navigation.choose_action(
    frame_with(('start_game', 700, 820), ('game_back', 1680, 30)), ''
).name == 'game_back'

announcement = np.full((1080, 1920, 3), 255, np.uint8)
needle = cv2.imdecode(np.frombuffer(
    (installed_root / 'naruto_daily/assets/announcement_close.png').read_bytes(), np.uint8), 1)
h, w = needle.shape[:2]
announcement[90:90+h, 1530:1530+w] = needle

class Device:
    deadline = 100
    taps = []
    def screenshot(self): return announcement.copy()
    def tap(self, x, y): self.taps.append((x, y))

device = Device()
assert qr_navigation.dismiss_login_announcement(device, announcement,
                                                clock=lambda: 0, sleep=lambda _: None)
assert device.taps == [(1530+w//2, 90+h//2)]
""",
        unrelated_cwd,
        installed_root,
    )
