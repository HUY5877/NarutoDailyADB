"""用已有选关、任务和扣券文字拼接离线样例，不能替代实机首次用券验证。"""
import cv2
import numpy as np
import pytest

from naruto_daily.common.visual import VisualError
from naruto_team_raid.limbo.vision import LimboFrame
from naruto_team_raid.shinobi_war.raid import WarRaid
from naruto_team_raid.tailed_beasts.raid import BeastRaid
from naruto_team_raid.vision import Frame, ORIGINS, markers
from test_limbo import stamp
from test_squad_practice import action, lobby, named_home, scene, selected, setup_raid, victory
from test_ten_tails import hall, home_screen, member, picture

SHURA = (WarRaid, BeastRaid)


def title(cls):
    beast = markers()['beast_shura_mission']
    if cls is BeastRaid:
        return beast
    # 从深色“忍界大战”取字形并补描边，再拼上已有任务面板里的“修罗”。
    _, labels, stats, _ = cv2.connectedComponentsWithStats(1 - markers()['war_selected'])
    body = np.uint8((stats[:, 4] < 500)[labels])[:37, 10:]
    padded = np.pad(body, ((0, 0), (0, 63)))
    tile = 1 - (cv2.dilate(padded, np.ones((7, 7), np.uint8)) - padded)
    tile[:, 115:] = beast[:, 115:]
    return tile


def question(cls, *, suffix=True, scale=1.19, missing=None):
    ref = markers()['limbo_question']
    label = title(cls) if suffix else title(cls)[:, :114]
    name = cv2.resize(label * 255, None, fx=scale, fy=1.16, interpolation=cv2.INTER_CUBIC)
    line = np.full((44, 136 + name.shape[1] + 105), 255, np.uint8)
    line[:, :136], line[:, -105:] = ref[:, :136] * 255, ref[:, -105:] * 255
    line[:name.shape[0], 136:-105] = name
    if missing is not None:
        x = 136 + missing * 34
        line[:, x:x+33] = 255
    img = picture('confirm', 'cancel', 'cost').bgr
    x = 720 - line.shape[1] // 2
    img[318:362, x:x+line.shape[1]] = line[:, :, None]
    return img


def missions(cls, *, final=False):
    img = picture('mission').bgr
    img[148:185, 555:730] = title(cls)[:, :, None] * 255
    f = cls.frame_type(img)
    if final:
        stamp(f, 'claim', (802, 558))
    return f


def active(cls, *, x=1221):
    f = selected(cls, '修罗', 'one')
    stamp(f, 'squad_active', (x, f.mode_y + 39))
    return f


@pytest.mark.parametrize('cls', SHURA)
@pytest.mark.parametrize('suffix', [True, False])
def test_shura_selects_the_right_difficulty_confirms_once_and_collects_once(cls, suffix):
    chosen = selected(cls, '修罗', 'one')
    start = cls.frame_type(question(cls, suffix=suffix))
    map_view = scene(cls, 'squad_stats', 'squad_switch', 'squad_column', 'phase_time', 'phase_1')
    won = victory(cls)
    home = named_home()
    r = setup_raid(cls, selected(cls, '普通', 'one'), chosen, start, missions(cls), lobby(cls, '修罗'),
                   cls.frame_type(member('twelve').bgr), scene(cls, 'skip'), map_view, action(cls),
                   won, won, hall(), home, home, active(cls), missions(cls, final=True),
                   scene(cls, 'claim_dialog', 'collect'), scene(cls, 'completed'), hall(), home_screen(),
                   mode='修罗')
    r.member.matches_profile = r.home_member(home).matches_profile
    assert r.run(180, practice=False, max_retries=0) == 'cleared'
    assert r.client.skills > 0 and not r.client.connected
    assert r.client.taps[:3] == [(1608, round(chosen.mode_y * 4 / 3)), (1693, 900), (780, 680)]
    assert r.client.taps.count((1289, 885)) == 1
    assert r.client.taps.count((1845, 537)) == r.client.taps.count((1132, 657)) == 1
    assert r.client.taps.count((780, 680)) == 2  # 首开与领奖
    assert (1133, 680) not in r.client.taps


@pytest.mark.parametrize('cls,other', [(WarRaid, BeastRaid), (BeastRaid, WarRaid)])
def test_wrong_raid_missing_characters_and_unverified_rewards_are_rejected(cls, other):
    for scale in (1.16, 1.19, 1.22):
        assert cls.frame_type(question(cls, scale=scale)).verified_cost()
    for i in range(6):
        assert not cls.frame_type(question(cls, missing=i)).verified_cost()
    assert missions(cls).page == 'missions'
    assert cls.frame_type(missions(other).bgr).page is None
    assert scene(cls, 'mission', 'ten').page is None
    assert scene(cls, 'mission', 'limbo_mission').page is None
    chosen = selected(cls, '修罗', 'two')
    for prompt in (cls.frame_type(question(other)), scene(cls, 'confirm', 'cancel', 'cost', 'question'),
                   scene(cls, 'confirm', 'cancel', 'no_reward')):
        r = setup_raid(cls, prompt, chosen, hall(), home_screen(), mode='修罗')
        assert r.enter(chosen, False) is None
        assert (780, 680) not in r.client.taps and (1133, 680) in r.client.taps


@pytest.mark.parametrize('cls', SHURA)
def test_shura_never_spends_a_second_ticket_or_claims_another_difficulty(cls):
    page = active(cls)
    prompt = cls.frame_type(question(cls))
    r = setup_raid(cls, prompt, page, hall(), home_screen(), mode='修罗')
    assert r.enter(page, False, retry=True) is None
    assert (780, 680) not in r.client.taps
    r = setup_raid(cls, lobby(cls, '修罗'), mode='修罗')
    assert r.enter(page, False, retry=True).page == 'teams'
    assert r.client.taps == [(1693, 900)]
    other = active(cls, x=1026)
    r = setup_raid(cls, mode='修罗')
    with pytest.raises(VisualError, match='未放弃'):
        r.enter(other, False)
    with pytest.raises(VisualError, match='未确认正在挑战'):
        r.collect(other)
    assert not r.client.taps
    r = setup_raid(cls, hall(), home_screen(), mode='修罗')
    assert r.enter(selected(cls, '修罗'), False) is None
    assert (1693, 900) not in r.client.taps


@pytest.mark.parametrize('frame_type', [Frame, LimboFrame, WarRaid.frame_type, BeastRaid.frame_type])
@pytest.mark.parametrize('dx,dy', [(-5, 3), (0, 0), (4, -4)])
def test_verify_the_quantity_independently_of_the_cost_sentence(frame_type, dx, dy):
    if frame_type in (Frame, LimboFrame):
        image = picture(frame_type.question_label, 'confirm', 'cancel', 'cost').bgr
    else:
        image = question(WarRaid if frame_type is WarRaid.frame_type else BeastRaid)
    x, y = ORIGINS['cost']
    text = markers()['cost']
    h, w = text.shape
    image[y-5:y+h+6, x-6:x+w+36] = 255
    x, y = x + dx, y + dy
    image[y:y+h, x:x+w] = text[:, :, None] * 255
    assert frame_type(image).verified_cost()
    for replace in ('隐藏', '2', '10', '11'):
        bad = image.copy()
        if replace in ('隐藏', '2'):
            bad[y:y+h, x+370:x+w] = 255
        if replace == '11':
            bad[y:y+h, x+w+1:x+w+18] = image[y:y+h, x+370:x+w]
        elif replace != '隐藏':
            start = x + (370 if replace == '2' else w + 1)
            cv2.putText(bad, replace[-1], (start, y+32), cv2.FONT_HERSHEY_SIMPLEX, .9, (0, 0, 0), 3)
        assert not frame_type(bad).verified_cost()
