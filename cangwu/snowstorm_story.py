"""Snowstorm story auto-skip (踏开雪幕 · 故事章节) and shared story player skipper."""
from __future__ import annotations

from datetime import datetime
import time

from .runtime import CST, ROOT, Context, Halt
from .vision import Frame, template_match


TITLE = "风雪薄明活动剧情"
CHAPTERS = (
    ("欢迎参观博洛特-加龙省内", (395, 340)),
    ("城中异变", (745, 470)),
    ("终将破碎的停滞", (1085, 340)),
)


def chapter_hub_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.reward()
            and frame.has("故事章节", region=(180, 0, 450, 90), exact=True)
            and frame.has("欢迎参观博洛特", region=(240, 450, 560, 540)))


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


def story_skip_icon(frame: Frame) -> tuple[int, int] | None:
    return template_match(frame, ROOT / "assets/story_skip.png", (1070, 15, 1180, 95), .82)


def is_story_stage_ready(frame: Frame) -> bool:
    """Confirm the selected node in 故事章节 is a 0-stamina story (not combat)."""
    if not stage_list_page(frame):
        return False
    # Check "开始行动 0" (OCR reads "开始行动0" or "开始行动" + "0" nearby).
    word = frame.find("开始行动", region=(880, 120, 1230, 680))
    if word is None:
        return False
    if "0" in word.text:
        return True
    x1, y1, x2, y2 = word.box
    return frame.has("0", region=(x2 - 5, y1 - 12, min(1279, x2 + 90), y2 + 12), exact=True)


def has_unclaimed_first_clear(frame: Frame) -> bool:
    """On a story node, un-cleared nodes show drop icons without 已领取."""
    if not stage_list_page(frame):
        return False
    return frame.has("掉落素材", region=(30, 575, 220, 665)) and not frame.has("已领取", region=(180, 570, 560, 690))


def skip_current_story(ctx: Context, *, allow_next: bool = True, max_episodes: int = 40) -> tuple[Frame, int, bool]:
    """Skip an active story player. Returns (frame, skipped_count, hit_combat)."""
    skipped = 0
    for _ in range(max_episodes):
        deadline = min(ctx.deadline, time.monotonic() + 30)
        skip_tapped = False
        while time.monotonic() < deadline:
            frame = ctx.frame()
            if frame.is_loading():
                ctx.pause(.5)
                continue
            if frame.reward():
                frame = ctx.dismiss_reward(frame)
                skipped += 1
                continue
            if next_stage_dialog(frame):
                if allow_next:
                    ctx.text(frame, "确认", region=(650, 380, 960, 475), exact=True, reason="前往下一关剧情")
                    skip_tapped = False
                    deadline = min(ctx.deadline, time.monotonic() + 30)
                    continue
                ctx.text(frame, "取消", region=(300, 380, 620, 475), exact=True, reason="结束剧情连续播放")
                return ctx.wait(lambda f: not next_stage_dialog(f), "关闭下一关提示"), skipped, False
            if skip_confirm_dialog(frame):
                ctx.text(frame, "确认", region=(650, 380, 960, 475), exact=True, reason="确认跳过当前剧情")
                skip_tapped = True
                ctx.pause(1.2)
                continue
            if stage_list_page(frame) or chapter_hub_page(frame) or frame.has("支线剧情", region=(180, 0, 450, 90)):
                return frame, skipped, False
            if frame.has("作战准备", "作战开始", region=(900, 540, 1260, 710)):
                # Wait briefly for battle-prep fade-in, then back out safely without starting combat.
                ctx.log("检测到剧情作战关卡（作战开始／作战准备），不自动手打，返回故事列表。")
                ctx.pause(1.2)
                for _ in range(2):
                    frame = ctx.frame()
                    if not frame.has("作战准备", "作战开始", region=(900, 540, 1260, 710)):
                        break
                    ctx.tap(frame, (25, 38), "离开剧情作战准备页面", pause=1.5)
                frame = ctx.wait(lambda f: stage_list_page(f) or chapter_hub_page(f) or f.has("限时活动", region=(180, 0, 450, 90)),
                                 "返回故事列表")
                return frame, skipped, True
            icon = story_skip_icon(frame)
            if icon is not None and not skip_tapped:
                ctx.tap(frame, icon, "跳过剧情")
                continue
            # Some story transitions need a gentle screen tap to advance fade-in.
            if not skip_tapped:
                ctx.tap(frame, (640, 360), "推进剧情画面", pause=.8)
            else:
                ctx.pause(.6)
        raise Halt("跳过剧情等待超时，已停止。")
    return ctx.frame(), skipped, False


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

    total_skipped = 0
    stopped_at_combat = False
    for chapter_name, point in CHAPTERS:
        if not chapter_hub_page(frame):
            if stage_list_page(frame):
                ctx.tap(frame, (25, 38), "返回故事章节列表")
                frame = ctx.wait(chapter_hub_page, "故事章节")
            else:
                break
        ctx.tap(frame, point, f"检查章节：{chapter_name}")
        ctx.pause(1.2)
        frame = ctx.frame()
        if not stage_list_page(frame):
            # Chapter is still locked; later chapters are also locked.
            ctx.log(f"章节「{chapter_name}」尚未解锁，结束剧情检查。")
            break
        # Try to find an un-cleared 0-stamina story node in this chapter.
        for _ in range(3):
            if is_story_stage_ready(frame) and has_unclaimed_first_clear(frame):
                ctx.text(frame, "开始行动", region=(880, 120, 1230, 680), reason=f"开始并跳过 {chapter_name} 剧情")
                ctx.pause(1.8)
                frame, count, hit_combat = skip_current_story(ctx, allow_next=True)
                total_skipped += count
                if hit_combat:
                    stopped_at_combat = True
                    break
            else:
                break
        if stopped_at_combat:
            break
        if stage_list_page(frame):
            ctx.tap(frame, (25, 38), f"离开章节：{chapter_name}")
            frame = ctx.wait(chapter_hub_page, "故事章节")

    if total_skipped:
        detail = f"已自动跳过 {total_skipped} 节活动剧情并领取首通奖励。"
        if stopped_at_combat:
            detail += "遇到剧情作战关卡已安全退出，未手打。"
        ctx.result(TITLE, "completed", detail, frame)
    elif stopped_at_combat:
        ctx.result(TITLE, "already_done", "纯剧情关卡已全部看完；当前剩余剧情作战关卡，已安全退出。", frame)
    else:
        ctx.result(TITLE, "already_done", "当前已解锁的0体力活动剧情均已看过，跳过。", frame)
