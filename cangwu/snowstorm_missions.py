"""Claim daily and achievement rewards inside the Snowstorm event (预案笔记)."""
from __future__ import annotations

from datetime import datetime
import time

from .runtime import CST, ROOT, Context, Halt
from .vision import Frame, template_match


TITLE = "风雪薄明活动任务"
TABS = (
    ("每日任务", ("每日任务", "每日任務"), (820, 0, 1060, 75)),
    ("成就任务", ("成就任务", "成就任務"), (1050, 0, 1279, 75)),
)
CLAIM_REGION = (1000, 605, 1265, 705)
CLAIM_LABELS = ("一键领取", "-键领取", "键领取", "一建领取", "-建领取", "建领取",
                "一鍵領取", "-鍵領取", "鍵領取", "全部领取", "全部領取")


def mission_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.paid_dialog() and not frame.reward()
            and frame.has("活动任务", region=(180, 0, 450, 90), exact=True)
            and frame.has("每日任务", "每日任務", region=(820, 0, 1060, 75))
            and frame.has("成就任务", "成就任務", region=(1050, 0, 1279, 75)))


def claim_button(frame: Frame):
    button = frame.find(*CLAIM_LABELS, region=CLAIM_REGION)
    if button is None and frame.vision is not None:
        words = frame.vision.region_words(frame, (1030, 620, 1245, 690))
        button = Frame(frame.image, frame.original_size, words, frame.png).find(*CLAIM_LABELS, region=CLAIM_REGION)
    return button


def open_event_missions(ctx: Context) -> Frame | None:
    config = ctx.config["event"]
    if datetime.now(CST) >= datetime.fromisoformat(config["expires_at"]):
        ctx.result(TITLE, "already_done", "当前限时活动已过探索截止时间，跳过。")
        return None
    frame = ctx.home()
    entry = template_match(frame, ROOT / config["entry_template"], (0, 60, 300, 390), .88)
    if entry is None:
        ctx.result(TITLE, "already_done", "未识别到活动横幅，限时活动可能已结束，跳过。", frame)
        return None
    ctx.tap(frame, entry, f"进入活动：{config['name']}")
    frame = ctx.wait(lambda f: f.has("限时活动", region=(230, 0, 440, 90))
                     and f.has("预案笔记", region=(0, 540, 220, 670)), "活动主页面")
    ctx.text(frame, "预案笔记", region=(0, 540, 220, 670), reason="打开预案笔记（活动任务）")
    return ctx.wait(mission_page, "活动任务页面")


def event_missions(ctx: Context) -> None:
    frame = open_event_missions(ctx)
    if frame is None:
        return
    ctx.save("event_missions_before", frame)
    claimed_tabs = []
    for label, aliases, region in TABS:
        ctx.text(frame, *aliases, region=region, reason=f"切换活动任务：{label}")
        frame = ctx.wait(mission_page, f"活动任务：{label}")
        button = claim_button(frame)
        if button is None:
            # The game hides 一鍵領取 when this tab has no claimable rewards.
            continue
        ctx.save(f"event_missions_{label}_before", frame)
        ctx.tap(frame, button.center, f"活动任务{label}：一键领取", pause=.6)
        claimed = False
        until = min(ctx.deadline, time.monotonic() + 8)
        while time.monotonic() < until:
            frame = ctx.frame()
            if frame.has("跳过", region=(1130, 15, 1270, 150), exact=True) and frame.has("NEW", region=(1080, 250, 1260, 355)):
                claimed = True
                ctx.text(frame, "跳过", region=(1130, 15, 1270, 150), exact=True, reason="跳过新角色获得演出")
                until = min(ctx.deadline, time.monotonic() + 8)
                continue
            if frame.reward():
                claimed = True
                frame = ctx.dismiss_reward(frame)
                until = min(ctx.deadline, time.monotonic() + 4)
                continue
            if mission_page(frame) and claimed:
                break
            ctx.pause(.5)
        frame = ctx.wait(mission_page, f"活动任务{label}返回")
        if claimed:
            claimed_tabs.append(label)
    detail = ("已领取：" + "、".join(claimed_tabs) + "奖励。") if claimed_tabs else "每日任务与成就任务当前没有可领取的奖励。"
    ctx.result(TITLE, "completed" if claimed_tabs else "already_done", detail, frame)
