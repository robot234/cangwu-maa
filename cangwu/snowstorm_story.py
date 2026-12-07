"""Snowstorm story auto-skip & auto-battle (踏开雪幕 · 故事章节) and shared story player skipper."""
from __future__ import annotations

from datetime import datetime
import re
import time

from .runtime import CST, ROOT, Context, Halt
from .vision import Frame, Word, normalized, template_match


TITLE = "风雪薄明活动剧情"
CHAPTER_TITLE_REGION = (60, 460, 1250, 670)
RIGHT_EDGE_CARD_POINT = (1235, 450)
BATTLE_PREP_REGION = (900, 540, 1260, 710)
BATTLE_COST_REGION = (1090, 625, 1225, 680)
BATTLE_DEPLOY_REGION = (900, 520, 1060, 590)


def chapter_hub_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.reward()
            and frame.has("故事章节", region=(180, 0, 450, 90), exact=True)
            and not frame.has("关卡简介", region=(30, 470, 230, 570)))


def stage_list_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.reward()
            and frame.has("故事章节", region=(180, 0, 450, 90), exact=True)
            and frame.has("关卡简介", region=(30, 470, 230, 570)))


def skip_confirm_dialog(frame: Frame) -> bool:
    return (not frame.is_loading()
            and frame.has("是否跳过剧情", region=(450, 250, 830, 355))
            and frame.has("确认", region=(650, 380, 960, 475), exact=True))


def next_stage_dialog(frame: Frame) -> bool:
    return (not frame.is_loading()
            and frame.has("是否前往下一关", region=(450, 250, 830, 355))
            and frame.has("确认", region=(650, 380, 960, 475), exact=True))


def battle_prep_page(frame: Frame) -> bool:
    return (not frame.is_loading()
            and frame.has("作战准备", "作战开始", region=BATTLE_PREP_REGION)
            and frame.has("阵型", region=(0, 120, 120, 240)))


def in_battle_screen(frame: Frame) -> bool:
    return (frame.has("Turn", region=(1020, 520, 1220, 600))
            or frame.has("VICTORY", region=(250, 200, 1000, 500))
            or frame.has("X4", "X2", "X1", region=(1130, 590, 1265, 685)))


def battle_victory_page(frame: Frame) -> bool:
    return (not frame.is_loading()
            and frame.has("战斗胜利", "作战胜利", region=(80, 40, 450, 160))
            and (frame.has("下一关", region=(960, 590, 1250, 700), exact=True)
                 or frame.has("返回", region=(740, 590, 1020, 700), exact=True)))


def battle_defeat_page(frame: Frame) -> bool:
    return (not frame.is_loading()
            and frame.has("战斗失败", "作战失败", "DEFEAT", region=(80, 40, 600, 220)))


def story_skip_icon(frame: Frame) -> tuple[int, int] | None:
    return template_match(frame, ROOT / "assets/story_skip.png", (1070, 15, 1180, 95), .82)


def stage_stamina_cost(frame: Frame) -> int | None:
    """Read stamina cost on the selected 故事章节 stage button (e.g. 开始行动0 or 开始行动 8)."""
    if not stage_list_page(frame):
        return None
    word = frame.find("开始行动", region=(880, 120, 1230, 680))
    if word is None:
        return None
    match = re.search(r"开始行动\D*(\d+)", normalized(word.text))
    if match:
        return int(match[1])
    x1, y1, x2, y2 = word.box
    for nearby in frame.words:
        if nearby.confidence < .75:
            continue
        nx, ny = nearby.center
        if x2 - 5 <= nx <= min(1279, x2 + 120) and y1 - 14 <= ny <= y2 + 14:
            # The stamina bottle icon next to the number can be OCR'd as a leading symbol (e.g. "🍹8").
            digits = re.fullmatch(r"\D{0,2}(\d+)", normalized(nearby.text))
            if digits:
                return int(digits[1])
    return None


def is_story_stage_ready(frame: Frame) -> bool:
    """Confirm the selected node in 故事章节 is a 0-stamina story (not paid combat)."""
    return stage_stamina_cost(frame) == 0


def has_unclaimed_first_clear(frame: Frame) -> bool:
    """On a story/combat node, un-cleared nodes show drop icons without 已领取."""
    if not stage_list_page(frame):
        return False
    return frame.has("掉落素材", region=(30, 575, 220, 665)) and not frame.has("已领取", region=(180, 570, 560, 690))


def visible_chapter_cards(frame: Frame) -> list[tuple[str, tuple[int, int]]]:
    """Return [(chapter_title, tap_point)] for all OCR-visible chapters on 故事章节 hub."""
    if not chapter_hub_page(frame):
        return []
    cards: list[tuple[int, str, tuple[int, int]]] = []
    for word in frame.words:
        if word.confidence < .8:
            continue
        x, y = word.center
        if not (CHAPTER_TITLE_REGION[0] <= x <= CHAPTER_TITLE_REGION[2]
                and CHAPTER_TITLE_REGION[1] <= y <= CHAPTER_TITLE_REGION[3]):
            continue
        text = normalized(word.text).lstrip("✓√vVyY")
        if len(text) < 2 or re.fullmatch(r"[A-Za-z0-9/+\-._]+", text):
            continue
        tap_x = max(120, min(1235, x))
        tap_y = max(240, min(500, y - 180))
        cards.append((x, text, (tap_x, tap_y)))
    cards.sort(key=lambda item: item[0])
    return [(title, point) for _, title, point in cards]


def _dismiss_paid_or_back(ctx: Context, frame: Frame) -> Frame:
    cancel = frame.find("取消", region=(300, 380, 660, 580), exact=True)
    if cancel is not None:
        ctx.tap(frame, cancel.center, "取消体力补充／付费提示", pause=1.0)
        return ctx.wait(lambda f: not f.paid_dialog(), "付费提示关闭")
    ctx.tap(frame, (25, 38), "离开当前界面", pause=1.0)
    return ctx.frame()


def skip_current_story(ctx: Context, *, allow_next: bool = True, allow_combat: bool = False,
                       max_episodes: int = 40) -> tuple[Frame, int, bool]:
    """Skip an active story player (and optionally auto-fight combat stages).

    Returns (frame, completed_count, stopped_early).
    """
    completed = 0
    for _ in range(max_episodes):
        deadline = min(ctx.deadline, time.monotonic() + 30)
        skip_tapped = False
        in_battle = False
        battle_start_attempts = 0
        battle_counted = False
        while time.monotonic() < deadline:
            frame = ctx.frame()
            if frame.is_loading():
                ctx.pause(.6)
                continue
            if frame.paid_dialog():
                ctx.log("检测到补充体力或付费弹窗，拒绝消耗，安全停止。")
                frame = _dismiss_paid_or_back(ctx, frame)
                return frame, completed, True
            if frame.level_up_prompt():
                frame = ctx.dismiss_level_up(frame)
                continue
            raid_cancel = frame.union_raid_cancel()
            if raid_cancel is not None:
                ctx.tap(frame, raid_cancel.center, "关闭联合讨伐提醒，继续活动剧情", pause=.8)
                continue
            if frame.reward():
                frame = ctx.dismiss_reward(frame)
                completed += 1
                skip_tapped = False
                continue
            if next_stage_dialog(frame):
                if allow_next:
                    ctx.text(frame, "确认", region=(650, 380, 960, 475), exact=True, reason="前往下一关剧情")
                    skip_tapped = False
                    in_battle = False
                    battle_start_attempts = 0
                    battle_counted = False
                    deadline = min(ctx.deadline, time.monotonic() + 30)
                    continue
                ctx.text(frame, "取消", region=(300, 380, 620, 475), exact=True, reason="结束剧情连续播放")
                return ctx.wait(lambda f: not next_stage_dialog(f), "关闭下一关提示"), completed, False
            if skip_confirm_dialog(frame):
                ctx.text(frame, "确认", region=(650, 380, 960, 475), exact=True, reason="确认跳过当前剧情")
                skip_tapped = True
                ctx.pause(1.2)
                continue
            if battle_victory_page(frame):
                if not battle_counted:
                    completed += 1
                    battle_counted = True
                in_battle = False
                skip_tapped = False
                battle_start_attempts = 0
                if allow_next and frame.has("下一关", region=(960, 590, 1250, 700), exact=True):
                    ctx.text(frame, "下一关", region=(960, 590, 1250, 700), exact=True, reason="战斗胜利，前往下一关")
                    battle_counted = False
                    deadline = min(ctx.deadline, time.monotonic() + 35)
                    ctx.pause(1.5)
                    continue
                ctx.text(frame, "返回", region=(740, 590, 1020, 700), exact=True, reason="战斗胜利，返回故事列表")
                frame = ctx.wait(lambda f: not battle_victory_page(f), "离开战斗结算页面")
                continue
            if battle_defeat_page(frame):
                ctx.log("剧情战斗未能通关，已安全返回故事列表，请手动调整阵容。")
                ret = frame.find("返回", region=(650, 560, 1220, 705), exact=True)
                ctx.tap(frame, ret.center if ret else (640, 640), "离开战斗失败页面", pause=1.5)
                frame = ctx.wait(lambda f: stage_list_page(f) or chapter_hub_page(f) or not battle_defeat_page(f), "离开失败界面")
                return frame, completed, True
            if stage_list_page(frame) or chapter_hub_page(frame) or frame.has("支线剧情", region=(180, 0, 450, 90)):
                return frame, completed, False
            if battle_prep_page(frame):
                if not allow_combat:
                    ctx.log("检测到剧情作战关卡（作战开始／作战准备），不自动手打，返回故事列表。")
                    ctx.pause(1.2)
                    for _ in range(2):
                        frame = ctx.frame()
                        if not battle_prep_page(frame):
                            break
                        ctx.tap(frame, (25, 38), "离开剧情作战准备页面", pause=1.5)
                    frame = ctx.wait(lambda f: stage_list_page(f) or chapter_hub_page(f) or f.has("限时活动", region=(180, 0, 450, 90)),
                                     "返回故事列表")
                    return frame, completed, True
                # Wait briefly for fade-in and stamina/network label to settle before tapping 作战开始.
                cost_pair = frame.number_fraction(BATTLE_COST_REGION)
                if frame.has("网络波动") or cost_pair is None:
                    ctx.pause(1.0)
                    continue
                if cost_pair[0] < cost_pair[1]:
                    ctx.log(f"当前体力 {cost_pair[0]} 不足以开始剧情作战（需 {cost_pair[1]}），安全返回。")
                    ctx.tap(frame, (25, 38), "体力不足，离开剧情作战页面", pause=1.5)
                    frame = ctx.wait(lambda f: stage_list_page(f) or chapter_hub_page(f), "返回故事列表")
                    return frame, completed, True
                deploy = frame.number_fraction(BATTLE_DEPLOY_REGION)
                if deploy is not None and deploy[0] <= 0:
                    ctx.log("当前作战编队人数为 0，不自动开始，返回故事列表。")
                    ctx.tap(frame, (25, 38), "无编队，离开剧情作战页面", pause=1.5)
                    frame = ctx.wait(lambda f: stage_list_page(f) or chapter_hub_page(f), "返回故事列表")
                    return frame, completed, True
                if battle_start_attempts >= 3:
                    raise Halt("连续点击「作战开始」未能进入战斗，已停止。")
                battle_start_attempts += 1
                ctx.text(frame, "作战开始", "作战准备", region=BATTLE_PREP_REGION, reason="沿用当前阵型开始活动剧情战斗")
                in_battle = True
                skip_tapped = False
                battle_counted = False
                deadline = min(ctx.deadline, time.monotonic() + 180)
                ctx.pause(2.5)
                continue
            if in_battle_screen(frame):
                in_battle = True
                ctx.pause(2.0)
                continue
            if in_battle:
                # Battle transition / victory banner animation in progress.
                ctx.pause(1.5)
                continue
            icon = story_skip_icon(frame)
            if icon is not None and not skip_tapped:
                ctx.tap(frame, icon, "跳过剧情")
                continue
            # Some story transitions need a gentle screen tap to advance fade-in.
            if not skip_tapped:
                ctx.tap(frame, (640, 360), "推进剧情画面", pause=.8)
            else:
                ctx.pause(.6)
        raise Halt("跳过剧情或等待战斗结算超时，已停止。")
    return ctx.frame(), completed, False


def _clear_opened_chapter(ctx: Context, frame: Frame, label: str) -> tuple[Frame, int, bool]:
    """Inside an opened 故事章节 stage list, clear all unclaimed affordable stages."""
    cleared = 0
    out_of_stamina = False
    for _ in range(12):
        if not stage_list_page(frame):
            break
        cost = stage_stamina_cost(frame)
        if cost is None or not has_unclaimed_first_clear(frame):
            break
        if cost > 0:
            stamina = frame.number_fraction((1050, 0, 1279, 85))
            if stamina is None or stamina[0] < cost:
                ctx.log(f"章节「{label}」当前关卡需要 {cost} 体力，现有体力不足，跳过（不补体力）。")
                out_of_stamina = True
                break
        ctx.text(frame, "开始行动", region=(880, 120, 1230, 680),
                 reason=f"开始推进「{label}」（消耗体力 {cost}）")
        ctx.pause(1.8)
        frame, count, stopped_early = skip_current_story(ctx, allow_next=True, allow_combat=True)
        cleared += count
        if stopped_early:
            out_of_stamina = True
            break
    return frame, cleared, out_of_stamina


def event_story(ctx: Context) -> None:
    config = ctx.config["event"]
    if datetime.now(CST) >= datetime.fromisoformat(config["expires_at"]):
        ctx.result(TITLE, "already_done", "当前限时活动已过探索截止时间，跳过。")
        return
    frame = ctx.home()
    entry = template_match(frame, ROOT / config["entry_template"], (0, 60, 300, 390), .88)
    if entry is None:
        ctx.result(TITLE, "already_done", "未识别到活动横幅，限时活动可能已结束，跳过。", frame)
        return
    ctx.tap(frame, entry, f"进入活动：{config['name']}")
    frame = ctx.wait(lambda f: f.has("限时活动", region=(230, 0, 440, 90)) and f.has("踏开雪幕"), "活动主页面")
    ctx.text(frame, "踏开雪幕", region=(830, 280, 1120, 420), reason="进入踏开雪幕（活动剧情）")
    frame = ctx.wait(chapter_hub_page, "故事章节")
    ctx.save("event_story_hub", frame)

    visited_titles: set[str] = set()
    right_edge_checked = False
    total_cleared = 0
    any_stopped_early = False

    def return_to_hub(cur: Frame) -> Frame:
        if chapter_hub_page(cur):
            return cur
        if stage_list_page(cur):
            ctx.tap(cur, (25, 38), "返回故事章节列表")
            return ctx.wait(chapter_hub_page, "故事章节")
        return cur

    # Scan across horizontal scroll positions (initial view + up to 2 right-to-left swipes).
    for page_idx in range(3):
        frame = return_to_hub(frame)
        if not chapter_hub_page(frame):
            break
        if page_idx > 0:
            before_titles = [title for title, _ in visible_chapter_cards(frame)]
            ctx.swipe(frame, (1100, 560), (150, 560), "向右翻动故事章节列表", duration=600)
            frame = ctx.wait(chapter_hub_page, "故事章节")
            after_titles = [title for title, _ in visible_chapter_cards(frame)]
            # If we already reached the right end and checked the right-edge card, we are done.
            if after_titles == before_titles and right_edge_checked:
                break

        # Visit every newly visible OCR-titled chapter card on the current viewport.
        while True:
            frame = return_to_hub(frame)
            if not chapter_hub_page(frame):
                break
            pending = [(title, pt) for title, pt in visible_chapter_cards(frame) if title not in visited_titles]
            if not pending:
                break
            title, point = pending[0]
            visited_titles.add(title)
            ctx.tap(frame, point, f"检查章节：{title}")
            ctx.pause(1.2)
            frame = ctx.frame()
            if not stage_list_page(frame):
                ctx.log(f"章节「{title}」未打开（可能尚未解锁），继续检查其余章节。")
                continue
            frame, count, stopped = _clear_opened_chapter(ctx, frame, title)
            total_cleared += count
            any_stopped_early = any_stopped_early or stopped
            frame = return_to_hub(frame)

        # At the rightmost scroll position, Chapter 4's card peeks on the right edge without
        # its title fully inside 1280px; probe it once if visible.
        if page_idx >= 1 and not right_edge_checked and chapter_hub_page(frame):
            right_edge_checked = True
            ctx.tap(frame, RIGHT_EDGE_CARD_POINT, "检查右侧章节")
            ctx.pause(1.2)
            frame = ctx.frame()
            if stage_list_page(frame):
                frame, count, stopped = _clear_opened_chapter(ctx, frame, "右侧章节")
                total_cleared += count
                any_stopped_early = any_stopped_early or stopped
                frame = return_to_hub(frame)

    if total_cleared:
        detail = f"已完成 {total_cleared} 关活动剧情／作战并领取首通奖励。"
        if any_stopped_early:
            detail += "部分后续关卡因体力不足或战况未通关已安全停下，未补体力。"
        ctx.result(TITLE, "completed", detail, frame)
    elif any_stopped_early:
        ctx.result(TITLE, "already_done", "已检查全部故事章节；剩余关卡当前体力不足或需调整阵容，已安全跳过。", frame)
    else:
        ctx.result(TITLE, "already_done", "当前已解锁的活动故事章节均已完成，跳过。", frame)
