"""正式挑战中途可领取阶段奖励。只有通关行或已确认通关才能进入最终结算。"""
import logging

from naruto_daily.common.execution import check_execution, stage_timeout
from naruto_daily.common.visual import VisualError

LOGGER = logging.getLogger('naruto_daily')
COMPLETED_CLOSE = (1150, 620)


def read_missions(raid, frame, *, settling=False, matching=False):
    """先处理可领行，再关空面板。每次输入后重新截图，不沿用上一帧的按钮。"""
    pressed = set()
    bulk = False
    dismiss_after = 0
    close_after = 0
    close_delay = 3
    claim_delay = 16
    end = raid.clock() + claim_delay
    while True:
        check_execution()
        frame = raid.dismiss_collection(frame)
        now = raid.clock()
        page = frame.page
        if page == 'completed' and settling:
            return frame
        if not settling:
            if page in ('teams', 'expired_room', *raid.entry):
                return frame
            if matching and (page == 'member' or (not page and (frame.victory or frame.stage))):
                return frame
            if page == 'missions' and frame.final_claim and (pressed.isdisjoint(frame.claims) or now >= end):
                # 交给通关流程。先让上一次领取的旧行消失，不能因旧行常驻而一直忽略通关行。
                return frame
        if page == 'update_required':
            raise VisualError('游戏要求重启更新，暂停团本')
        if settling and page in ('teams', *raid.entry):
            raise VisualError(f'{raid.name}领奖时离开任务面板，未确认挑战任务奖励')
        if now >= end:
            if not raid.formal:
                raise VisualError(f'{raid.name}未确认挑战任务奖励，停止操作')
            LOGGER.info('%s仍在等待任务面板响应，重新核对奖励，任务剩余 %.0f 秒',
                        raid.name, stage_timeout(16))
            end = now + claim_delay
            if (not settling and page == 'missions' and frame.claims and not frame.final_claim
                    and (bulk or pressed.intersection(frame.claims))):
                # 防止点击丢失。原面板短暂停留不连点，长时间无响应只允许在新图上复核同一阶段。
                row = min(frame.claims)
                raid.pause(.45)
                frame = raid.frame()
                if frame.page == 'missions' and not frame.final_claim and row in frame.claims:
                    pressed.discard(row)
                    bulk = False
                    claim_delay = min(claim_delay * 2, 60)
                continue
        if page == 'collect' and pressed and not bulk:
            # 同时核对专用问句和「一键领取」，绝不将扣券、放弃或其他确认框当作领奖。
            bulk = True
            LOGGER.info('%s确认一键领取当前可用奖励', raid.name)
            raid.tap(585, 510, delay=.5)
        elif page == 'completed' and pressed and now >= dismiss_after:
            # 阶段领奖也可能出现完成提示。只关提示，让下一帧决定是否继续匹配原挑战。
            LOGGER.info('%s阶段领奖后未确认通关，关闭提示继续原挑战', raid.name)
            dismiss_after = now + 5
            raid.tap(*COMPLETED_CLOSE, delay=1.2)
        elif page == 'missions':
            claims = frame.claims if (raid.formal or settling) else {}
            if claims and not bulk and pressed.isdisjoint(claims):
                row = min(claims)
                pressed.add(row)
                end = now + claim_delay
                close_after, close_delay = 0, 3
                LOGGER.info('%s点击领取第 %d 行%s奖励', raid.name, row, '通关' if row == 3 else '阶段')
                raid.tap(*claims[row], delay=.5)
            elif not claims and not settling and now >= close_after:
                # 空面板可能晚于组队页出现，也可能第一次没关上。只点面板外，避开右上「放弃」。
                if close_after:
                    LOGGER.info('%s任务面板仍在，复核无可领项后再次关闭', raid.name)
                # 持续无响应时放慢补点，期间仍逐帧识别新出现的按钮和页面。
                close_after = now + close_delay
                close_delay = min(close_delay * 2, 60)
                raid.tap(1135, 435)
            else:
                raid.pause(.45)
        else:
            # 旧面板、过场或未知弹窗都不能作为领取成功的依据。
            raid.pause(.45)
        frame = raid.frame()
