"""Snowstorm Bartender Machine (全自动调酒机) & Fireside Tales (炉边逸话) side stories."""
from __future__ import annotations

from datetime import datetime
import time

from .runtime import CST, ROOT, Context, Halt
from .shops import field_integer
from .snowstorm_story import skip_current_story, story_skip_icon, skip_confirm_dialog
from .vision import Frame, template_match


TITLE = "全自动调酒机"
MIX_POINT = (626, 610)


def bartender_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.paid_dialog() and not frame.reward()
            and frame.has("限时活动", region=(180, 0, 450, 90))
            and frame.has("炉边逸话", region=(980, 580, 1240, 700)))


def side_plot_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.paid_dialog() and not frame.reward()
            and frame.has("支线剧情", region=(180, 0, 450, 90), exact=True))


def coin_balance(frame: Frame) -> int:
    value = field_integer(frame, (1080, 10, 1260, 58))
    if value is None and frame.vision is not None:
        words = frame.vision.region_words(frame, (1085, 12, 1245, 55), scale=3)
        value = field_integer(Frame(frame.image, frame.original_size, words, frame.png), (1080, 10, 1260, 58))
    if value is None or value < 0:
        raise Halt("调酒机代币数量未读清，停止投币。")
    return value


def event_bartender(ctx: Context) -> None:
    config = ctx.config["event"]
    if datetime.now(CST) >= datetime.fromisoformat(config["expires_at"]):
        ctx.result(TITLE, "already_done", "当前限时活动已过探索截止时间，跳过。")
        return
    # If resuming from an already-open chibi result overlay or bartender page, finish it first.
    frame = ctx.frame()
    if bartender_page(frame):
        # Dismiss any active chibi overlay by tapping outside its center box.
        if frame.has("员工培训", "吧台", "运气", "化合物", "调酒", region=(150, 470, 1130, 580)) or float(frame.image[10:60, 10:120].mean()) < 18:
            ctx.tap(frame, (640, 640), "收起上次调酒结果画面", pause=.8)
            frame = ctx.wait(lambda f: f.reward() or bartender_page(f), "调酒奖励弹窗", timeout=10)
            if frame.reward():
                frame = ctx.dismiss_reward(frame)
            frame = ctx.wait(bartender_page, "全自动调酒机页面")
    else:
        frame = ctx.home()
        entry = template_match(frame, ROOT / config["entry_template"], (0, 60, 300, 390), .88)
        if entry is None:
            ctx.result(TITLE, "already_done", "未识别到活动横幅，限时活动可能已结束，跳过。", frame)
            return
        ctx.tap(frame, entry, f"进入活动：{config['name']}")
        frame = ctx.wait(lambda f: f.has("限时活动", region=(230, 0, 440, 90))
                         and f.has("调酒机", "全自动", region=(0, 80, 180, 220)), "活动主页面")
        ctx.text(frame, "调酒机", "全自动", region=(0, 80, 180, 220), reason="进入全自动调酒机")
        frame = ctx.wait(bartender_page, "全自动调酒机页面")
    ctx.save("bartender_before", frame)

    coins = coin_balance(frame)
    mixed = 0
    for _ in range(min(coins, 20)):
        before = coin_balance(frame)
        if before <= 0:
            break
        ctx.tap(frame, MIX_POINT, f"调酒机投币（当前代币 {before}）")
        # Sequence: tap LET'S MIX!! -> chibi result overlay (dimmed) -> tap outside box (640, 640) -> 获得资源 -> dismiss.
        deadline = min(ctx.deadline, time.monotonic() + 25)
        reward_seen = False
        while time.monotonic() < deadline:
            frame = ctx.frame()
            if frame.is_loading():
                ctx.pause(.5)
                continue
            if frame.reward():
                frame = ctx.dismiss_reward(frame)
                reward_seen = True
                break
            if story_skip_icon(frame) is not None or skip_confirm_dialog(frame):
                frame, _, _ = skip_current_story(ctx, allow_next=False, max_episodes=3)
                reward_seen = True
                break
            # Tap outside the chibi illustration frame to advance into 获得资源.
            ctx.tap(frame, (640, 640), "收起调酒结果画面", pause=.8)
        if not reward_seen:
            raise Halt("调酒机投币后未出现奖励弹窗，停止后续投币。")
        frame = ctx.wait(lambda f: bartender_page(f) and coin_balance(f) < before, "等待调酒机返回主界面", timeout=15)
        mixed += 1
        ctx.save(f"bartender_mixed_{mixed}", frame)

    # Check 炉边逸话 (支线剧情) for any unlocked side stories marked with 点击领取.
    # Viewing each unlocked side story sequentially unlocks the next one.
    stories_watched = 0
    ctx.text(frame, "炉边逸话", region=(980, 580, 1240, 700), reason="查看炉边逸话（支线剧情）")
    frame = ctx.wait(side_plot_page, "支线剧情列表")
    ctx.save("bartender_side_plots", frame)
    for _ in range(10):
        claim = frame.find("点击领取", region=(200, 540, 1250, 625), exact=True)
        if claim is None:
            for _ in range(2):
                ctx.swipe(frame, (1050, 380), (450, 380), "翻看后续炉边逸话", duration=850)
                frame = ctx.wait(side_plot_page, "支线剧情列表")
                claim = frame.find("点击领取", region=(200, 540, 1250, 625), exact=True)
                if claim is not None:
                    break
        if claim is None:
            break
        ctx.tap(frame, (claim.center[0], 360), "打开炉边逸话支线剧情（点击领取）")
        ctx.pause(1.8)
        frame, count, _ = skip_current_story(ctx, allow_next=True, max_episodes=10)
        stories_watched += max(1, count)
        frame = ctx.wait(side_plot_page, "返回支线剧情列表")

    summary = []
    if mixed:
        summary.append(f"已投币运行调酒机 {mixed} 次")
    if stories_watched:
        summary.append(f"已跳过 {stories_watched} 节炉边逸话支线剧情")
    detail = "；".join(summary) if summary else f"当前调酒代币 {coins}，暂无可投币或未读炉边逸话，跳过。"
    ctx.result(TITLE, "completed" if summary else "already_done", detail, frame)
