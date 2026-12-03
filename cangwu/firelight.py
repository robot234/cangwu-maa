"""Claim daily login rewards in the limited-time Firelight sign-in (不再停滞的火光)."""
from __future__ import annotations

import time

from .feature_config import game_day, load_state, save_state
from .limited_events import open_activity
from .runtime import ROOT, Context, Halt, NeedsSetup
from .vision import Frame, template_match


TITLE = "不再停滞的火光"
CLAIM_REGION = (980, 605, 1180, 670)
CLAIM_LABELS = ("一键领取", "-键领取", "键领取", "一建领取", "-建领取", "建领取",
                "一鍵領取", "-鍵領取", "鍵領取", "全部领取")


def firelight_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.paid_dialog() and not frame.reward()
            and frame.has(TITLE, region=(0, 150, 215, 650), exact=True, confidence=.9)
            and frame.has("活动期间每日登录即可领取奖励", region=(420, 170, 860, 240), confidence=.9)
            and frame.has("第1天", "第2天", "第3天", "第4天", "第5天", "第6天", "第7天", "CLAIMED",
                          region=(450, 240, 1180, 520), confidence=.8))


def claim_point(frame: Frame) -> tuple[int, int] | None:
    word = frame.find(*CLAIM_LABELS, region=CLAIM_REGION)
    if word is not None:
        return word.center
    return template_match(frame, ROOT / "assets/firelight_claim.png", CLAIM_REGION, .8)


def firelight(ctx: Context) -> None:
    path = ROOT / "runtime/state/firelight.json"
    state = load_state(path, {"version": 1, "last": None})
    if state.get("version") != 1:
        raise NeedsSetup("火光签到记录格式无效。")
    today = game_day()
    if state.get("last") is not None and state["last"].get("day") == today:
        ctx.result(TITLE, "already_done", "今日已完成火光签到检查，跳过。")
        return
    frame = open_activity(ctx, TITLE, firelight_page)
    if frame is None:
        return
    ctx.save("firelight_before", frame)
    point = claim_point(frame)
    if point is None:
        # Once all available rewards are claimed, the button may dim or disappear.
        state["last"] = {"day": today, "claimed": False, "evidence": ctx.save("firelight_no_button", frame)}
        save_state(path, state)
        ctx.result(TITLE, "already_done", "火光签到页面当前没有可点击的一键领取按钮，跳过。", frame)
        return
    ctx.tap(frame, point, "火光签到：一键领取", pause=.6)
    claimed = False
    until = min(ctx.deadline, time.monotonic() + 4)
    while time.monotonic() < until:
        frame = ctx.frame()
        if frame.reward():
            claimed = True
            frame = ctx.dismiss_reward(frame)
            break
        ctx.pause(.5)
    frame = ctx.wait(firelight_page, "火光签到返回")
    if not firelight_page(frame):
        raise Halt("火光签到后未能回到签到页面。")
    state["last"] = {"day": today, "claimed": claimed, "after_evidence": ctx.save("firelight_after", frame)}
    save_state(path, state)
    ctx.result(TITLE, "completed" if claimed else "already_done",
               "已领取今日火光签到奖励。" if claimed else "今日火光签到奖励已领取，跳过。", frame)
