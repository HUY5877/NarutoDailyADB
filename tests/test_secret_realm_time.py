import pytest

from tools import secret_realm_time as timing


HEADER = '忍者,战力,地图,结果,出战到回房秒\n'


def test_only_reroll_one_map_and_never_twice_in_a_row():
    # 两张图均能赢，每次换完都要打下一场，包括又抽到原图的情况。
    # 五次可换机会各一半概率抽到落岩，最多换三次。平均换 73/32 次。
    all_maps = timing.Results(2, 2, 200)
    rock = timing.Results(1, 1, 160)
    assert timing.expected_exits(all_maps, rock) == pytest.approx(73 / 32)
    assert timing.break_even(all_maps, rock) == pytest.approx(60)
    assert timing.savings(all_maps, rock, 20) == pytest.approx(91.25)
    assert timing.savings(all_maps, rock, 60) == pytest.approx(0)
    assert timing.savings(all_maps, rock, 90) < 0


def test_include_losses_and_stop_charging_for_exits_after_three():
    # 每轮抽到快图就赢，抽到慢图必输。已用完换图机会时继续计失败的用时。
    both = timing.Results(2, 1, 240)
    slow = timing.Results(1, 0, 150)
    assert timing.expected_exits(both, slow, wins=1, limit=1) == pytest.approx(.5)
    assert timing.expected_exits(both, slow, limit=0) == 0
    assert timing.expected_exits(both, slow) <= 3
    assert timing.break_even(both, slow) == pytest.approx(150)
    assert timing.savings(both, slow, 150) == pytest.approx(0)
    assert timing.savings(both, slow, 20) > 0
    assert timing.savings(both, timing.Results(1, 1, 90), 20) < 0


def test_csv_separates_power_and_hero_and_omits_final_gap(tmp_path, capsys):
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '我爱罗,600,落岩,负,150\n我爱罗,600,水牢,胜,80\n'
                    '天道,600,罡体,胜,110\n我爱罗,800,落岩,负,70\n', encoding='utf-8-sig')
    timing.main([str(data), '--gap', '5', '--reroll', '20'])
    out = capsys.readouterr().out
    assert '我爱罗 600' in out and '1195.0 秒' in out
    assert '天道 600' in out and '570.0 秒' in out
    assert '我爱罗 800' in out and '没有胜场' in out
    assert '只换落岩' in out and '只换罡体' not in out
    assert '每次换图约 155.0 秒时持平' in out
    assert '换图即使不花时间也不会更快' in out


def test_can_find_maximum_reroll_time_without_quitting_a_game(tmp_path, capsys):
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '天道,600,落岩,胜,160\n天道,600,水牢,胜,40\n', encoding='utf-8')
    timing.main([str(data), '--gap', '4'])
    out = capsys.readouterr().out
    assert '全打五胜约 516.0 秒' in out
    assert '每次换图约 60.0 秒时持平' in out
    assert '换图即使不花时间也不会更快' in out
    assert '省 ' not in out


def test_no_savings_even_for_free_when_both_maps_take_the_same_time(tmp_path, capsys):
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '天道,600,落岩,胜,40\n天道,600,水牢,胜,40\n', encoding='utf-8')
    timing.main([str(data), '--gap', '0', '--reroll', '0'])
    out = capsys.readouterr().out
    assert out.count('与全打持平') == 2
    assert out.count('换图即使不花时间也不会更快') == 2


@pytest.mark.parametrize('line', [
    '天道,600,水牢,退出,5', '天道,600,未识别,胜,78', '天道,600,毒风,胜,0',
    '天道,600,毒风,负,nan', '天道,600,毒风,胜,inf', '天道,600,雷霆,胜', ',600,雷霆,胜,10',
])
def test_bad_row_never_counted_as_a_loss_or_fast_win(tmp_path, line):
    data = tmp_path / 'bad.csv'
    data.write_text(HEADER + line, encoding='utf-8')
    with pytest.raises(ValueError, match='第 2 行'):
        timing.read_results(data, gap=4)


@pytest.mark.parametrize('args', [['--gap', '-1'], ['--reroll', 'nan'], ['--reroll', 'inf']])
def test_invalid_cost_fails_before_reading_file(args, capsys):
    with pytest.raises(SystemExit):
        timing.main(['unused.csv', '--gap', '3', '--reroll', '20', *args])
    assert '非负' in capsys.readouterr().err
