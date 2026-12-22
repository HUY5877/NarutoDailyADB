import pytest

from tools import secret_realm_time as timing


HEADER = '忍者,战力,地图,结果,出战到回房秒\n'


@pytest.mark.parametrize('repeat', [0, .25, .5, .95, 1])
def test_chance_of_drawing_the_same_map_affects_time_and_the_loss_limit(repeat):
    maps = {'落岩': timing.Results(1, 0, 150), '水牢': timing.Results(1, 1, 90)}
    total = timing.combine(maps.values())
    target = timing.Goal(repeat=repeat).choose(maps, ['落岩'], total)
    # 第一场遇到落岩并重抽落岩才会输。已退一次时第二局直接抽图。
    first_loss = repeat / 2
    assert timing.finish_chance(total, target, wins=1, limit=1) == pytest.approx(1 - first_loss / 2)
    assert timing.finish_chance(total, target, wins=1, limit=2) == pytest.approx(1 - first_loss**2)
    assert timing.expected_exits(total, target, wins=1, limit=2) == pytest.approx(.5 + .5 * first_loss)
    assert timing.break_even(total, target) == pytest.approx((1 - repeat) * 300)
    assert maps['落岩'].redraw is None


def test_multiple_reroll_targets_are_weighted_by_the_original_draw():
    maps = {'落岩': timing.Results(2, 0, 300), '水牢': timing.Results(1, 1, 90),
            '罡体': timing.Results(1, 1, 180)}
    total = timing.combine(maps.values())
    target = timing.Goal(repeat=.25).choose(maps, ['落岩', '罡体'], total)
    # 退出落岩后有 3/4 赢，退出罡体后有 1/2 赢。两种退出发生的比例为 2 比 1。
    assert target.redraw.win_rate == pytest.approx(2/3)
    assert target.redraw.seconds == pytest.approx((138.75*2 + 142.5)/3)
    assert timing.finish_chance(total, target, wins=1, defeat_limit=1) == pytest.approx(.75)


def test_repeating_the_original_map_only_adds_the_cost_of_quitting():
    maps = {'落岩': timing.Results(8, 3, 933), '水牢': timing.Results(2, 2, 105)}
    total = timing.combine(maps.values())
    goal = timing.Goal(repeat=1)
    target = goal.choose(maps, ['落岩'], total)
    assert timing.savings(total, target, 20) == pytest.approx(-20 * timing.expected_exits(total, target))
    assert goal.chance(total, target) == pytest.approx(goal.chance(total))
    assert timing.round_time_limits(total, target, 5, 20) is None
    assert timing.best_choices(maps, 20, goal)[0][0] == ()


def test_single_map_threshold_includes_repeat_chance():
    goal = timing.Goal(repeat=.75)
    other = timing.Results(4, 3, 420)
    maps = {'罡体': other, '落岩': timing.Results(4, 2, 540)}
    total = timing.combine(maps.values())
    target = goal.choose(maps, ['落岩'], total)
    a, b = timing.round_time_limits(total, target, 5, 15)
    for wins, seconds in ((2, a), (4, b)):
        maps['落岩'] = timing.Results(4, wins, (seconds + 5)*4)
        total = timing.combine(maps.values())
        assert timing.savings(total, goal.choose(maps, ['落岩'], total), 15) == pytest.approx(0)


def test_repeat_changes_the_recommendation_for_the_same_input(tmp_path, capsys):
    data = tmp_path / '样本.csv'
    data.write_text(HEADER + ('蝎,600,落岩,胜,160\n蝎,600,水牢,胜,40\n' * 2), encoding='utf8')
    args = [str(data), '--gap', '0', '--reroll', '20', '--best', '--holdout', '2', '--wins', '1']
    timing.main(args + ['--repeat', '0'])
    out = capsys.readouterr().out
    assert '换落岩，约 50.0 秒' in out and '仍换落岩约 50.0 秒' in out
    timing.main(args + ['--repeat', '.9'])
    out = capsys.readouterr().out
    assert '抽回原图的概率为 90.0%' in out
    assert '按首胜用时选，保留全打' in out and '多 4.0 秒' in out


@pytest.mark.parametrize('bad', ['1.3', '-0.1', 'nan', 'inf'])
def test_invalid_repeat_probability(bad, capsys):
    with pytest.raises(SystemExit):
        timing.main(['missing.csv', '--gap', '5', '--repeat', bad])
    assert '--repeat 需要' in capsys.readouterr().err


def test_holdout_recomputes_the_distribution_after_quitting():
    # 后半段 3/4 都是耗时的落岩。退出后一定换到另一种，首局退一次就打下一种。
    maps = {'水牢': timing.Results(1, 1, 40), '落岩': timing.Results(3, 3, 480)}
    goal = timing.Goal(1, repeat=0)
    note = timing.check_pick(maps, ('落岩', '水牢'), 0, 20, goal)
    assert '仍换落岩、水牢约 90.0 秒，省 40.0 秒' in note
    assert '没有名单外' in timing.check_pick({'落岩': maps['落岩']}, ('落岩',), 0, 20, goal)


def test_round_time_limits_move_with_the_win_rate_and_exclude_the_last_gap():
    other = timing.Results(4, 3, 420)
    target = timing.Results(4, 2, 540)
    total = timing.combine([target, other])
    actual, perfect = timing.round_time_limits(total, target, gap=5, reroll=15)
    assert (actual, perfect) == (90, 170)
    # 目标图平均耗时改变时，全打的平均用时也一起改变。
    for won, seconds in ((2, actual), (4, perfect)):
        for adjust in (-2, 0, 2):
            trial = timing.Results(4, won, 4 * (seconds + adjust + 5))
            delta = timing.savings(timing.combine([other, trial]), trial, 15)
            if adjust == 0:
                assert delta == pytest.approx(0)
            else:
                assert delta * adjust > 0


def test_round_time_limits_require_wins_on_other_maps():
    slow = timing.Results(2, 1, 280)
    assert timing.round_time_limits(timing.Results(5, 1, 528), slow, 4, 20) is None


def test_reroll_shows_single_map_average_and_cost_limit_only_when_known(tmp_path, capsys):
    data = tmp_path / '样本.csv'
    data.write_text(HEADER + '天道,700,落岩,胜,100\n天道,700,落岩,负,160\n'
                    '天道,700,水牢,胜,80\n天道,700,罡体,负,60\n', encoding='utf-8')
    timing.main([str(data), '--gap', '5', '--reroll', '15', '--combine', '水牢', '罡体'])
    out = capsys.readouterr().out
    assert '落岩出战到回房平均 130.0 秒' in out
    assert '按原胜率，平均 100.0 秒时与换图持平。若能全胜，平均每局少于 190.0 秒就值得打' in out
    assert '水牢出战到回房平均 80.0 秒' in out
    assert out.count('按原胜率') == 1
    assert '水牢、罡体出战' not in out
    timing.main([str(data), '--gap', '5'])
    assert '出战到回房平均' not in capsys.readouterr().out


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


@pytest.mark.parametrize('won, count', [(0, 3), (1, 2), (4, 5), (7, 7)])
def test_five_wins_before_two_losses_in_a_row(won, count):
    # 每次拿下一胜都有两次机会，赢一局后清空连败。
    total = timing.Results(count, won)
    expected = (1 - ((count - won) / count) ** 2) ** 5
    assert timing.finish_chance(total) == pytest.approx(expected)
    assert timing.finish_chance(total, timing.Results(1, int(won > 0)), limit=0) == pytest.approx(expected)
    assert timing.finish_chance(total, total) == pytest.approx(expected)


def test_reroll_repeats_can_end_the_run_and_cost_an_exit():
    total = timing.Results(2, 1)
    slow = timing.Results(1, 0)
    fast = timing.Results(1, 1)
    # 只换必输图。第一场输的概率是 1/4，已用完一次换图机会时，下一场仍有一半可能输。
    assert timing.finish_chance(total, slow, wins=1, limit=1) == pytest.approx(7 / 8)
    assert timing.finish_chance(total, slow, wins=1, limit=2) == pytest.approx(15 / 16)
    # 只换必赢图。第一个原图输后仍可换图，但退出本身不能清空连败。
    assert timing.finish_chance(total, fast, wins=1, limit=1) == pytest.approx(.5)
    assert timing.finish_chance(total, slow) > timing.finish_chance(total) > timing.finish_chance(total, fast)


def test_five_win_chance_is_not_a_guarantee_for_an_unbeaten_sample(tmp_path, capsys):
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '我爱罗,600,落岩,负,150\n我爱罗,600,水牢,胜,80\n'
                    '天道,600,罡体,胜,110\n', encoding='utf-8-sig')
    timing.main([str(data), '--gap', '5'])
    out = capsys.readouterr().out
    assert '两连败' in out and '一次跑完约 23.7%' in out
    assert '样本全胜，连败风险未知' in out and '100.0%' not in out
    timing.main([str(data), '--gap', '5', '--reroll', '25'])
    assert '一次跑完约 23.7%' in capsys.readouterr().out


def test_chance_does_not_round_a_rare_outcome_to_impossible():
    assert '低于 0.1%' in timing.chance_note(timing.Results(100, 1))
    assert '超过 99.9%' in timing.chance_note(timing.Results(200, 199))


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


def test_combined_maps_share_the_three_exits_and_keep_repeated_draws(tmp_path, capsys):
    data = tmp_path / '对局.csv'
    data.write_text(HEADER + '我爱罗,600,落岩,负,150\n我爱罗,600,罡体,胜,150\n'
                    '我爱罗,600,水牢,胜,60\n天道,700,落岩,胜,100\n天道,700,水牢,胜,90\n',
                    encoding='utf-8')
    timing.main([str(data), '--gap', '5', '--reroll', '20', '--combine', '落岩', '罡体'])
    gaara, pain = capsys.readouterr().out.split('天道 700')
    assert '全打五胜约 932.5 秒' in gaara and '只换落岩' in gaara
    assert '换落岩、罡体（原记录 1 胜 / 2 场）约 816.3 秒，省 116.2 秒，一次跑完约 69.9%' in gaara
    assert '缺少罡体记录' in pain and '只换落岩' in pain


@pytest.mark.parametrize('names', [['落岩'], ['落岩', '落岩'], list(timing.MAPS)])
def test_combined_maps_need_two_to_six_different_maps(names, capsys):
    with pytest.raises(SystemExit):
        timing.main(['unused.csv', '--combine', *names])
    assert '2 到 6 张不同' in capsys.readouterr().err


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


FAIL = ('秘境第1场回房，地图 落岩秘境，停止原因 秘境失败结算，未确认奖励。'
        '本场 76.0 秒，累计 78.0 秒，已确认 0 场奖励。出战到回房 74.0 秒')
WIN = ('秘境第2场回房，地图 水牢秘境，停止原因 秘境结算翻牌说明，已确认奖励。'
       '本场 71.0 秒，累计 150.0 秒，已确认 1 场奖励。出战到回房 70.0 秒，上次回房到出战 2.0 秒')


def test_log_and_csv_produce_the_same_five_win_estimate(tmp_path, capsys):
    log = tmp_path / '秘境.log'
    log.write_text(f'INFO {FAIL}\n已确认首次秘境探险成功结算\nINFO {WIN}\n', encoding='utf-8-sig')
    timing.main([str(log), '--log', '--reroll', '15'])
    out = capsys.readouterr().out
    assert '最后回房共 146.0 秒' in out and '间隔 2.00 秒' in out
    assert '1 胜 / 2 场' in out and '五胜约 738.0 秒' in out
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '天道,600,落岩,负,74\n天道,600,水牢,胜,70\n', encoding='utf-8')
    timing.main([str(data), '--gap', '2', '--reroll', '15'])
    assert out.split('全打五胜')[-1] == capsys.readouterr().out.split('全打五胜')[-1]


def test_combined_maps_log_reports_break_even_without_an_exit_time(tmp_path, capsys):
    log = tmp_path / '单刷.log'
    third = WIN.replace('第2场', '第3场').replace('水牢', '雷霆')
    log.write_text(f'{FAIL}\n{WIN}\n{third}\n', encoding='utf-8')
    timing.main([str(log), '--log', '--combine', '水牢', '落岩'])
    out = capsys.readouterr().out
    assert '换水牢、落岩（原记录 1 胜 / 2 场）每次换图约 19.0 秒时持平' in out
    assert '省 ' not in out


def test_best_compares_shared_exits_instead_of_just_ranking_single_maps():
    maps = {
        '水牢': timing.Results(10, 10, 800), '落岩': timing.Results(10, 7, 1550),
        '罡体': timing.Results(10, 8, 1660), '毒风': timing.Results(10, 10, 900),
    }
    quick, steady = timing.best_choices(maps, 16)
    assert quick == steady
    assert quick[0] == ('落岩', '罡体')
    assert quick[1] == pytest.approx(91.514805385)
    assert quick[2] == pytest.approx(.97069697)
    assert timing.best_choices(maps, 200)[0][0] == ()


def test_best_does_not_assume_that_the_quickest_route_is_as_reliable():
    maps = {
        '水牢': timing.Results(10, 7, 500), '落岩': timing.Results(10, 10, 1450),
        '毒风': timing.Results(10, 9, 890), '罡体': timing.Results(10, 7, 900),
    }
    quick, steady = timing.best_choices(maps, 10)
    assert quick[0] == ('落岩',) and steady[0] == ('罡体',)
    assert quick[2] < timing.finish_chance(timing.combine(maps.values())) <= steady[2]
    assert quick[1] > steady[1] > 0


def test_best_displays_all_play_when_skipping_easy_wins_would_raise_risk(tmp_path, capsys):
    data = tmp_path / '记录.csv'
    data.write_text(HEADER + '甲,600,水牢,胜,50\n' * 7 + '甲,600,水牢,负,50\n' * 3
                    + '甲,600,落岩,胜,125\n' * 10 + '甲,600,毒风,胜,89\n' * 9
                    + '甲,600,毒风,负,89\n' + '乙,500,水牢,胜,80\n' + '乙,500,落岩,胜,80\n',
                    encoding='utf-8')
    timing.main([str(data), '--gap', '0', '--reroll', '10', '--best'])
    first, second = capsys.readouterr().out.split('乙 500 战力')
    assert '按五胜用时选，换落岩' in first and '省 25.4 秒' in first
    assert '要求一次跑完概率不低于全打，保留全打' in first
    assert '按五胜用时选，保留全打' in second and '连败风险未知' in second


def test_best_with_log_includes_losses_and_warns_about_selection(tmp_path, capsys):
    data = tmp_path / '单刷.log'
    data.write_text(f'{FAIL}\n{WIN}\n', encoding='utf-8')
    timing.main([str(data), '--log', '--reroll', '15', '--best'])
    out = capsys.readouterr().out
    assert '按五胜用时选，换落岩' in out and '用同一批记录挑选和估算' in out
    assert '要求一次跑完' not in out


def test_best_requires_an_exit_time(capsys):
    with pytest.raises(SystemExit):
        timing.main(['未读取.csv', '--gap', '1', '--best'])
    assert '--best 需要用 --reroll' in capsys.readouterr().err


def test_manual_gap_only_changes_estimate(tmp_path):
    log = tmp_path / '单次.txt'
    log.write_text(FAIL, encoding='utf-8')
    with pytest.raises(ValueError, match='--gap'):
        timing.read_log(log, None)
    log.write_text(f'{FAIL}\n{WIN}', encoding='utf-8')
    maps, gap, actual = timing.read_log(log, 3)
    assert actual == 146 and gap == 3
    assert maps == {'落岩': timing.Results(1, 0, 77), '水牢': timing.Results(1, 1, 73)}


@pytest.mark.parametrize('record', [
    '', WIN, FAIL+'\n'+FAIL, FAIL+'\n'+WIN+'\n'+WIN, FAIL+'\n'+WIN.split('，上次回房')[0],
    FAIL.replace('落岩', '未知'), FAIL.replace('秘境失败结算', '秘境胜利动画'),
    FAIL.replace('秘境失败结算', '主动退出'), FAIL.split('出战到回房')[0], FAIL.replace('74.0', '0.0'),
])
def test_log_rejects_unknown_outcome_or_broken_sequence(tmp_path, record):
    log = tmp_path / '单次.txt'
    log.write_text(record, encoding='utf-8')
    with pytest.raises(ValueError):
        timing.read_log(log, 4)


def test_holdout_uses_later_games_only_to_check_the_frozen_pick(tmp_path, capsys):
    path = tmp_path / '两个时期.csv'
    path.write_text(HEADER + '甲,600,水牢,胜,40\n甲,600,落岩,胜,160\n'
                    '甲,600,水牢,胜,150\n甲,600,落岩,胜,50\n', encoding='utf8')
    timing.main([str(path), '--gap', '4', '--reroll', '20', '--best', '--holdout', '2'])
    out = capsys.readouterr().out
    assert '前段，2 胜 / 2 场' in out and '按五胜用时选，换落岩' in out
    assert '后段 2 胜 / 2 场，全打五胜约 516.0 秒' in out and '仍换落岩约' in out
    assert '多用 ' in out.split('仍换落岩约')[1].splitlines()[0]
    assert '（落岩 1 场）' in out and '仍换水牢' not in out


def test_holdout_groups_interleaved_heroes_power_and_versions_before_splitting(tmp_path):
    path = tmp_path / '分组.csv'
    rows = ['甲,600,水牢,胜,51,旧', '乙,600,水牢,负,30,旧', '甲,601,水牢,负,80,旧',
            '甲,600,落岩,胜,150,新', '甲,600,毒风,负,61,旧', '甲,601,阴阳,胜,70,旧']
    path.write_text(HEADER.strip()+',版本\n'+'\n'.join(rows), encoding='utf8')
    early, later = timing.read_periods(path, 5, 1)
    assert len(early) == len(later) == 4
    assert early['甲', '600', '旧'] == {'水牢': timing.Results(1, 1, 56)}
    assert later['甲', '600', '旧'] == {'毒风': timing.Results(1, 0, 66)}
    assert not early['甲', '600', '新'] and not early['乙', '600', '旧']
    assert later['甲', '601', '旧'] == {'阴阳': timing.Results(1, 1, 75)}


def test_read_results_preserves_plain_groups_and_separates_builds(tmp_path):
    path = tmp_path / '单刷.csv'
    path.write_text(HEADER + '甲,600,水牢,胜,51\n', encoding='utf8')
    assert timing.read_results(path, 4) == {('甲', '600'): {'水牢': timing.Results(1, 1, 55)}}
    path.write_text(HEADER.strip()+',版本\n甲,600,水牢,胜,51,旧\n甲,600,落岩,负,150,新\n', encoding='utf8')
    assert set(timing.read_results(path, 4)) == {('甲', '600', '旧'), ('甲', '600', '新')}


def test_not_enough_games_to_make_a_pick(tmp_path, capsys):
    data = tmp_path / '一局.csv'
    data.write_text(HEADER + '甲,600,水牢,胜,40\n', encoding='utf8')
    timing.main([str(data), '--gap', '4', '--reroll', '20', '--best', '--holdout', '2'])
    out = capsys.readouterr().out
    assert '只有 1 场，留出后没有前段记录' in out
    assert '按五胜用时选' not in out


def test_holdout_lacks_a_map_or_a_win():
    later = {'水牢': timing.Results(1, 1, 44)}
    assert '缺少落岩记录' in timing.check_pick(later, ['落岩'], 4, 20)
    assert '没有名单外' in timing.check_pick(later, ['水牢'], 4, 20)
    assert '全打五胜约 216.0 秒' in timing.check_pick(later, [], 4, 20)
    assert '缺少胜场' in timing.check_pick({'水牢': timing.Results(1, 0, 54)}, [], 4, 20)


@pytest.mark.parametrize('args', [['0', '--best'], ['-2', '--best'], ['1'], ['1', '--best', '--log']])
def test_holdout_requires_positive_size_csv_and_best(args, capsys):
    with pytest.raises(SystemExit):
        timing.main(['unused.csv', '--gap', '3', '--reroll', '19', '--holdout', *args])
    assert '--holdout 需要正整数' in capsys.readouterr().err


@pytest.mark.parametrize('limit, chance', [(1, .75), (3, 1 - .25**3), (4, 1 - .25**3 * .5)])
def test_first_win_before_stop_with_a_shared_reroll_limit(limit, chance):
    # 抽到慢图必输，换一次后仍抽到它就记一败。三次换完后，第四场输的概率回到一半。
    total = timing.Results(2, 1, 238)
    slow = timing.Results(1, 0, 154)
    assert timing.finish_chance(total, wins=1, defeat_limit=limit) == pytest.approx(1 - .5**limit)
    assert timing.finish_chance(total, slow, wins=1, defeat_limit=limit) == pytest.approx(chance)


def test_first_win_changes_the_estimate_and_the_held_out_comparison(tmp_path, capsys):
    path = tmp_path / '记录.csv'
    path.write_text(HEADER + ('甲,600,水牢,胜,80\n甲,600,落岩,负,150\n' * 2), encoding='utf8')
    timing.main([str(path), '--gap', '4', '--wins', '1', '--defeat-limit', '3',
                 '--best', '--reroll', '20', '--holdout', '2'])
    out = capsys.readouterr().out
    assert '到首胜回房' in out and '连续战败 3 场' in out and '五胜' not in out
    assert '全打首胜约 234.0 秒，一次跑完约 87.5%' in out
    assert '按首胜用时选，换落岩，约 146.1 秒，省 87.9 秒，一次跑完约 98.4%' in out
    assert '仍换落岩约 146.1 秒，省 87.9 秒，一次跑完约 98.4%' in out


def test_goal_applies_to_a_real_log_without_rewriting_elapsed_time(tmp_path, capsys):
    path = tmp_path / '单刷.log'
    path.write_text(FAIL + '\n' + WIN, encoding='utf8')
    timing.main([str(path), '--log', '--wins', '2', '--defeat-limit', '1'])
    out = capsys.readouterr().out
    assert '首次战败' in out and '一次跑完约 25.0%' in out
    assert '最后回房共 146.0 秒' in out and '全打 2 胜约 294.0 秒' in out
    assert '五胜' not in out


def test_rare_success_is_not_rounded_to_zero_when_selecting_a_safer_route():
    # 只换慢图更快，但一起换掉必败图才能保住原来的胜率。两者都很低，不能当作相同。
    maps = {'落岩': timing.Results(1, 1, 360), '毒风': timing.Results(1, 0, 10),
            '水牢': timing.Results(2, 1, 14)}
    quick, steady = timing.best_choices(maps, 20, timing.Goal(50, 1))
    assert quick[0] == ('落岩',) and steady[0] == ('落岩', '毒风')
    assert steady[2] == .5**50
    assert 0 < quick[2] < steady[2] < 1e-12


@pytest.mark.parametrize('arg, value', [('--wins', '0'), ('--wins', '-2'),
                                        ('--defeat-limit', '0'), ('--defeat-limit', '11')])
def test_reject_bad_goal_before_reading_file(arg, value, capsys):
    with pytest.raises(SystemExit):
        timing.main(['unused.csv', '--gap', '4', arg, value])
    assert arg in capsys.readouterr().err


@pytest.mark.parametrize('limit', [1, 2, 3, 10])
def test_all_play_counts_each_restart_before_reaching_the_goal(limit):
    total = timing.Results(4, 1, 240)
    risk = .75 ** limit
    # 同一胜前可能反复停手，不能只乘一次中断概率。
    assert timing.expected_stops(total, wins=3, defeat_limit=limit) == pytest.approx(3 * risk / (1 - risk))
    assert timing.expected_stops(timing.Results(5, 5, 500), wins=2, defeat_limit=limit) == 0


@pytest.mark.parametrize('repeat', [0, .25, .5, 1])
def test_expected_stops_after_spending_the_last_exit(repeat):
    maps = {'落岩': timing.Results(1, 0, 145), '水牢': timing.Results(1, 1, 85)}
    total = timing.combine(maps.values())
    target = timing.Goal(repeat=repeat).choose(maps, ['落岩'], total)
    # 首局重抽落岩，第二局又落岩才会停。此后只能全打，到首胜还会再停 1/3 次。
    assert timing.expected_stops(total, target, wins=1, limit=1) == pytest.approx(repeat / 4 * (1 + 1/3))
    assert timing.expected_stops(total, target, wins=1, limit=0) == pytest.approx(1/3)


def test_restart_preserves_unused_exits_and_does_not_reset_the_goal():
    # 只有水牢能赢。换掉胜局又遇到另一图时必败，先耗完三次才有机会取胜。
    maps = {'落岩': timing.Results(1, 0, 120), '水牢': timing.Results(1, 1, 60)}
    total = timing.combine(maps.values())
    goal = timing.Goal(wins=2, defeat_limit=1, repeat=0, resume_wait=15)
    target = goal.choose(maps, ['水牢'], total)
    # 每次退出前平均一败，退出后再败。之后每胜前平均一败。
    assert timing.expected_stops(total, target, wins=2, defeat_limit=1) == pytest.approx(3 * 2 + 2)
    assert goal.gain(total, target, 20) == pytest.approx(timing.savings(total, target, 20, wins=2) - 6 * 15)


def test_extra_wait_updates_timing_thresholds_and_held_out_pick():
    maps = {'落岩': timing.Results(1, 0, 145), '水牢': timing.Results(1, 1, 85)}
    total = timing.combine(maps.values())
    goal = timing.Goal(wins=1, repeat=0, resume_wait=30)
    target = goal.choose(maps, ['落岩'], total)
    assert goal.wait_saved_per_exit(total, target) == pytest.approx(20)
    assert timing.round_time_limits(total, target, 0, 20, goal=goal) == pytest.approx((0, 105))
    note = timing.check_pick(maps, ['落岩'], 0, 20, goal)
    assert '全打首胜约 240.0 秒' in note and '仍换落岩约 95.0 秒，省 145.0 秒' in note


def test_wait_can_change_the_fastest_pick_without_changing_the_chance():
    maps = {'水牢': timing.Results(10, 7, 500), '落岩': timing.Results(10, 10, 1250),
            '毒风': timing.Results(10, 9, 890)}
    total = timing.combine(maps.values())
    usual, steady = timing.best_choices(maps, 10)
    after, _ = timing.best_choices(maps, 10, timing.Goal(resume_wait=600))
    assert usual[0] == ('落岩',) and after == steady
    assert after[0] == () and after[2] == timing.finish_chance(total)


def test_log_duration_excludes_hypothetical_resume_wait(tmp_path, capsys):
    path = tmp_path / '单刷.log'
    path.write_text(FAIL + '\n' + WIN, encoding='utf8')
    timing.main([str(path), '--log', '--resume-wait', '30'])
    out = capsys.readouterr().out
    assert '每次连败停手另等 30 秒' in out and '最后回房共 146.0 秒' in out
    assert '全打五胜约 788.0 秒' in out and '一次跑完约 23.7%' in out


@pytest.mark.parametrize('bad', ['-3', 'inf', 'nan'])
def test_resume_wait_must_be_nonnegative_and_finite(bad, capsys):
    with pytest.raises(SystemExit):
        timing.main(['不读取.csv', '--log', '--resume-wait', bad])
    assert '时间必须是有限的非负秒数' in capsys.readouterr().err
