"""角色外观只用来核对脚环和特效。出招测试见 test_secret_rock_ultimate.py。"""

import cv2
import numpy as np
import pytest

from naruto_daily.secret_realm.hud import _templates
from naruto_daily.secret_realm.vision import _rock_overlapping_player, observe


def test_gaara_appearance_and_ultimate_charge_are_independent():
    gray = np.zeros((540, 960), np.uint8)
    gray[13:26, 64:137] = _templates()['gaara']
    pic = np.zeros((540, 960, 3), np.uint8)
    pic[38:48, 52:82] = (15, 186, 244)
    first = observe(pic, gray, '落岩秘境')
    assert first.gaara and not first.pain_tendo and not first.ultimate_ready
    pic[38:48, 82:92] = (15, 186, 244)
    full = observe(pic, gray, '落岩秘境')
    assert full.ultimate_ready and not full.ultimate_casting
    assert not observe(pic, gray, '水牢秘境').gaara
    gray[:, 98:] = 0  # 只看清名字，未确认形态。
    unknown = observe(pic, gray, '落岩秘境')
    assert not unknown.gaara and unknown.ultimate_ready


@pytest.mark.parametrize('extra,visible', [('重叠', True), ('单边', False), ('太高', False),
                                         ('亮片', False), ('太近', False)])
def test_rock_requires_two_close_aligned_fragments_of_the_same_ring(extra, visible):
    hsv = np.zeros((540, 960, 3), np.uint8)
    hsv[426:438, 221:239] = (93, 126, 204)
    if extra != '单边':
        top, x = (402 if extra == '太高' else 415), (255 if extra == '太近' else 293)
        hsv[top:top+12, x:x+20] = (91, 156, 244)
    if extra == '亮片':
        hsv[409:447, 283:350] = (91, 156, 244)
    player = _rock_overlapping_player(hsv, (291, 444))
    assert player == ((266, 426) if visible else None)


@pytest.mark.parametrize('missing', [None, 'robe', 'hair', 'arc', 'wide', 'gaara', 'mask', 'far'])
def test_gaara_hidden_between_buttons_requires_hair_robe_and_arc(monkeypatch, missing):
    from naruto_daily.secret_realm import vision

    mask = None if missing == 'mask' else (320 if missing == 'far' else 675, 444)
    monkeypatch.setattr(vision, 'rock_mask_target', lambda gray: mask)
    gray = np.zeros((540, 960), np.uint8)
    if missing != 'gaara':
        gray[13:26, 64:137] = _templates()['gaara']

    hsv = np.zeros((540, 960, 3), np.uint8)
    if missing != 'hair':
        hsv[320:335, 682:712] = (173, 112, 140)
    if missing != 'robe':
        hsv[422:458, 689:718] = (174, 96, 102)
    if missing != 'arc':
        hsv[493:499, 688:720] = (92, 180, 215)
    if missing == 'wide':
        hsv[493:499, 669:742] = (92, 180, 215)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert scene.player == ((704, 480) if missing is None else None)


@pytest.mark.parametrize('value,gaara,columns,height,banner,detect', [
    (255, True, 9, 112, False, False), (172, True, 9, 112, False, False),
    (255, True, 9, 112, True, True), (255, False, 9, 112, False, True),
    (255, True, 180, 112, False, True), (255, True, 9, 31, False, True),
])
def test_gaara_skill_rays_dont_start_a_statue_wave(monkeypatch, value, gaara, columns, height, banner, detect):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda gray: (4, (0, 0)))
    if banner:
        monkeypatch.setattr(vision, 'battle_cue', lambda gray, realm: 'statues')
    gray = np.zeros((540, 960), np.uint8)
    if gaara:
        gray[13:26, 64:137] = _templates()['gaara']
    hsv = np.zeros((540, 960, 3), np.uint8)
    for x in (286, 393):
        cv2.circle(hsv, (x, 223), 11, (96, 128, value), -1)
    hsv[62:62+height, 295:295+columns] = (114, 179, 230)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert (scene.cue == 'statues') == detect
    if not detect:
        assert scene.enemy is None


@pytest.mark.parametrize('bars,gaara,lights,detect', [
    (4, True, 2, True), (3, True, 2, True), (6, True, 2, False),
    (4, False, 2, False), (4, True, 1, False), (4, True, 4, False),
])
def test_rock_rechecks_dim_hands_only_in_late_sandstorm(monkeypatch, bars, gaara, lights, detect):
    from naruto_daily.secret_realm import vision

    monkeypatch.setattr(vision, 'locate_boss_bar', lambda gray: (bars, (0, 0)))
    gray = np.zeros((540, 960), np.uint8)
    if gaara:
        gray[13:26, 64:137] = _templates()['gaara']
    hsv = np.zeros((540, 960, 3), np.uint8)
    for center in [(286, 216), (393, 231), (345, 220), (440, 225)][:lights]:
        cv2.circle(hsv, center, 11, (96, 128, 172), -1)
    scene = observe(cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR), gray, '落岩秘境')
    assert (scene.cue == 'statues') == detect
    if detect:
        assert scene.enemy == (339, 444)
