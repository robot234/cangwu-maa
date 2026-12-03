"""Snowstorm Event Shop (篝火酒吧 · 活动商店) with sequential clear and daily shield fallback."""
from __future__ import annotations

from datetime import datetime
import re

from .feature_config import game_day, load_state, read_parameter, save_state
from .runtime import CST, ROOT, Context, Halt, NeedsSetup
from .shops import field_integer
from .vision import Frame, Word, normalized, template_match


TITLE = "活动商店"
ALL_NODE = "CangwuParam_event_shop_all"
DAILY_SHIELD_NODE = "CangwuParam_event_shop_daily_shield"

# Ordered left-to-right, top-to-bottom matching the live 篝火酒吧 Event Shop.
EVENT_SHOP_ITEMS = (
    {"id": "elite_ticket", "name": "精英调度券", "aliases": ("精英调度券",), "price": 750, "limit": 10},
    {"id": "resonance_factor", "name": "超越共鸣因子", "aliases": ("超越共鸣因子",), "price": 1000, "limit": 2},
    {"id": "bartender_token", "name": "全自动调酒代币", "aliases": ("全自动调酒代币",), "price": 500, "limit": 6},
    {"id": "echo_gold", "name": "耀闪的残响", "aliases": ("耀闪的残响",), "price": 1875, "limit": 20},
    {"id": "echo_goruka", "name": "戈露卡的残响", "aliases": ("戈露卡的残响",), "price": 200, "limit": 120},
    {"id": "echo_purple", "name": "绀紫的残响", "aliases": ("绀紫的残响",), "price": 300, "limit": 50},
    {"id": "echo_blue", "name": "湛苍的残响", "aliases": ("湛苍的残响",), "price": 50, "limit": 100},
    {"id": "perfect_core10", "name": "完美核心结晶*10", "aliases": ("完美核心结晶*10", "完美核心结晶10"), "price": 150, "limit": 20},
    {"id": "core_block10", "name": "原始核心晶块*10", "aliases": ("原始核心晶块*10", "原始核心晶块10"), "price": 50, "limit": 40},
    {"id": "core_chip10", "name": "原始核心晶片*10", "aliases": ("原始核心晶片*10", "原始核心品片*10", "原始核心晶片10", "原始核心品片10"), "price": 25, "limit": 300},
    {"id": "core_fragment10", "name": "原始核心碎片*10", "aliases": ("原始核心碎片*10", "原始核心碎片10"), "price": 15, "limit": 1000},
    {"id": "energy_concentrate", "name": "浓缩能量合剂", "aliases": ("浓缩能量合剂",), "price": 150, "limit": 10},
    {"id": "star_fragment10", "name": "幻化星碎*10", "aliases": ("幻化星碎*10", "幻化星碎10"), "price": 30, "limit": 30},
    {"id": "secret_report", "name": "绝密报告资料", "aliases": ("绝密报告资料", "絶密报告资料"), "price": 60, "limit": 60},
    {"id": "snowstorm_cg", "name": "风雪薄明", "aliases": ("风雪薄明",), "price": 500, "limit": 1},
    {"id": "origin_stone10", "name": "共鸣原石*10", "aliases": ("共鸣原石*10", "共鸣原石10"), "price": 10, "limit": 30},
    {"id": "shield1000", "name": "盾币*1000", "aliases": ("盾币*1000", "盾币+1000", "盾币1000"), "price": 4, "limit": 500},
)
UNLIMITED_SHIELD = {
    "id": "shield100", "name": "盾币*100",
    "aliases": ("盾币*100", "盾币+100", "盾币100"), "price": 6, "limit": None,
}


def item_param_node(item_id: str) -> str:
    return f"CangwuParam_event_shop_{item_id}"


def _clean_name(text: str) -> str:
    return re.sub(r"[*+×？?·\s]", "", normalized(text))


def _name_matches(observed: str, item: dict) -> bool:
    obs = _clean_name(observed)
    return any(obs == _clean_name(alias) for alias in item["aliases"])


def shop_page(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.paid_dialog() and not frame.reward()
            and frame.has("活动商店", region=(180, 0, 450, 90), exact=True)
            and not frame.has("是否购买", region=(350, 140, 850, 225)))


def modal_open(frame: Frame) -> bool:
    return (not frame.is_loading() and not frame.reward()
            and frame.has("是否购买", region=(350, 140, 850, 225))
            and frame.has("确认", region=(640, 460, 950, 560), exact=True)
            and frame.has("取消", region=(300, 460, 620, 560), exact=True))


def token_balance(frame: Frame) -> int:
    value = field_integer(frame, (1035, 10, 1245, 58))
    if value is None and frame.vision is not None:
        words = frame.vision.region_words(frame, (1045, 12, 1235, 55), scale=3)
        value = field_integer(Frame(frame.image, frame.original_size, words, frame.png), (1035, 10, 1245, 58))
    if value is None or value < 0:
        raise Halt("活动商店代币余额未读清，停止兑换。")
    return value


def find_card_word(frame: Frame, item: dict) -> Word | None:
    for word in frame.words:
        if word.confidence < .73:
            continue
        x, y = word.center
        if not (340 <= x <= 1255 and (95 <= y <= 165 or 400 <= y <= 470)):
            continue
        if _name_matches(word.text, item):
            return word
    return None


def card_sold_out(frame: Frame, word: Word) -> bool:
    cx, cy = word.center
    # Sold-out card shows "已售罄" (OCR may read "已售馨") or "剩余0" within the card bounds.
    region = (max(320, cx - 100), cy, min(1279, cx + 100), min(719, cy + 245))
    if frame.has("已售罄", "已售馨", "售罄", "售馨", region=region):
        return True
    for w in frame.words:
        if w.confidence < .73:
            continue
        x, y = w.center
        if region[0] <= x <= region[2] and region[1] + 120 <= y <= region[1] + 210:
            text = normalized(w.text)
            if re.fullmatch(r"[剩利]?余0", text):
                return True
    return False


def locate_card(ctx: Context, frame: Frame, item: dict) -> tuple[Frame, Word | None]:
    word = find_card_word(frame, item)
    if word is not None:
        return frame, word
    # Scroll right up to 4 times, then back left up to 4 times.
    for start, end in (((1120, 400), (420, 400)), ((420, 400), (1120, 400))):
        for _ in range(4):
            ctx.swipe(frame, start, end, f"在活动商店查找：{item['name']}", duration=850)
            frame = ctx.wait(shop_page, "活动商店")
            word = find_card_word(frame, item)
            if word is not None:
                return frame, word
    return frame, None


def modal_stock(frame: Frame) -> int | None:
    """Return remaining stock (None means unlimited, 0 means sold out)."""
    for w in frame.words:
        if w.confidence < .8:
            continue
        x, y = w.center
        if not (760 <= x <= 1040 and 155 <= y <= 220):
            continue
        text = normalized(w.text)
        if "无限制" in text or "无限" in text:
            return None
        match = re.search(r"(\d+)", text)
        if match:
            return int(match[1])
    raise Halt("活动商店弹窗的剩余数量未读清，拒绝兑换。")


def modal_title_ok(frame: Frame, item: dict) -> bool:
    for w in frame.words:
        if w.confidence < .8:
            continue
        x, y = w.center
        if 380 <= x <= 820 and 145 <= y <= 215 and "是否购买" in normalized(w.text):
            body = normalized(w.text).replace("是否购买", "")
            if _name_matches(body, item):
                return True
    return False


def modal_quantity_and_cost(frame: Frame) -> tuple[int, int]:
    qty = field_integer(frame, (550, 365, 705, 420))
    cost = field_integer(frame, (600, 415, 795, 465))
    if qty is None and frame.vision is not None:
        words = frame.vision.region_words(frame, (570, 370, 695, 418), scale=3)
        qty = field_integer(Frame(frame.image, frame.original_size, words, frame.png), (550, 365, 705, 420))
    if cost is None and frame.vision is not None:
        words = frame.vision.region_words(frame, (615, 418, 790, 462), scale=3)
        cost = field_integer(Frame(frame.image, frame.original_size, words, frame.png), (600, 415, 795, 465))
    if qty is None or cost is None or qty <= 0 or cost <= 0:
        raise Halt("活动商店弹窗的数量或消耗未读清，拒绝兑换。")
    return qty, cost


def event_shop_config(context) -> tuple[bool, list[dict], int]:
    """Read MXU parameters: (exchange_all, selected_items, daily_shield_target)."""
    if context is None:
        return True, list(EVENT_SHOP_ITEMS), 5
    try:
        all_opt = read_parameter(context, ALL_NODE)
        shield_opt = read_parameter(context, DAILY_SHIELD_NODE)
    except NeedsSetup:
        return True, list(EVENT_SHOP_ITEMS), 5
    exchange_all = bool(all_opt["enabled"])
    daily_target = int(shield_opt.get("quantity", 5))
    if not 0 <= daily_target <= 20:
        raise Halt("活动商店每日保底兑换次数必须为 0～20。")
    if exchange_all:
        return True, list(EVENT_SHOP_ITEMS), daily_target
    selected = []
    for item in EVENT_SHOP_ITEMS:
        opt = read_parameter(context, item_param_node(item["id"]))
        if opt["enabled"]:
            selected.append(item)
    return False, selected, daily_target


def open_event_shop(ctx: Context) -> Frame | None:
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
                     and f.has("篝火酒吧", "箐火酒吧", "火酒吧", region=(0, 380, 220, 490)), "活动主页面")
    ctx.text(frame, "篝火酒吧", "箐火酒吧", "火酒吧", region=(0, 380, 220, 490), reason="进入活动商店（篝火酒吧）")
    return ctx.wait(shop_page, "活动商店")


def buy_item(ctx: Context, frame: Frame, item: dict, word: Word, state: dict, path,
             *, single_unit: bool = False) -> tuple[Frame, int, bool]:
    """Purchase item (MAX affordable or 1 unit). Returns (frame, qty_bought, fully_cleared)."""
    before_balance = token_balance(frame)
    if before_balance < item["price"]:
        return frame, 0, False
    # Tap the middle of the card (below the title) to open the purchase modal.
    ctx.tap(frame, (word.center[0], word.center[1] + 95), f"打开活动商店商品：{item['name']}")
    frame = ctx.wait(modal_open, f"活动商店确认弹窗：{item['name']}")
    if not modal_title_ok(frame, item):
        ctx.text(frame, "取消", region=(300, 460, 620, 560), exact=True, reason="商品名称不符，取消弹窗")
        raise Halt(f"打开的商品弹窗不是「{item['name']}」，已取消。")
    stock = modal_stock(frame)
    if stock == 0:
        ctx.text(frame, "取消", region=(300, 460, 620, 560), exact=True, reason=f"{item['name']}已售罄，关闭弹窗")
        frame = ctx.wait(shop_page, "活动商店")
        return frame, 0, True
    if single_unit:
        expected_qty = 1
    else:
        max_affordable = before_balance // item["price"]
        expected_qty = max_affordable if stock is None else min(stock, max_affordable)
        if expected_qty > 1:
            ctx.text(frame, "MAX", region=(740, 355, 895, 430), exact=True, reason=f"{item['name']} 选择最大可兑数量")
            frame = ctx.wait(modal_open, "更新兑换数量")
    qty, cost = modal_quantity_and_cost(frame)
    if qty != expected_qty or cost != qty * item["price"] or cost > before_balance:
        ctx.text(frame, "取消", region=(300, 460, 620, 560), exact=True, reason="数量或单价核对不一致，取消兑换")
        raise Halt(f"{item['name']} 数量/消耗异常（{qty}份/{cost}代币，预期{expected_qty}份/{expected_qty * item['price']}代币），已取消。")
    evidence = ctx.save(f"event_shop_{item['id']}_preview", frame)
    ctx.check()
    state["pending"] = {
        "item_id": item["id"], "name": item["name"], "quantity": qty,
        "unit_price": item["price"], "total_cost": cost,
        "before_balance": before_balance, "expected_balance": before_balance - cost,
        "created_at": datetime.now(CST).isoformat(), "evidence": evidence,
    }
    save_state(path, state)
    ctx.text(frame, "确认", region=(640, 460, 950, 560), exact=True,
             reason=f"兑换 {item['name']} ×{qty}，消耗 {cost} 代币（{before_balance} → {before_balance - cost}）")
    frame = ctx.wait(lambda f: f.reward() or shop_page(f), f"等待{item['name']}兑换结果", timeout=25)
    if frame.reward():
        frame = ctx.dismiss_reward(frame)
    frame = ctx.wait(shop_page, "兑换后返回活动商店")
    after_balance = token_balance(frame)
    if after_balance != before_balance - cost:
        raise Halt(f"{item['name']} 兑换后代币余额不符（实际 {after_balance}，预期 {before_balance - cost}）；保留待核对记录。")
    today = game_day()
    state["daily_tx"][today] = state["daily_tx"].get(today, 0) + 1
    state["last"] = {**state["pending"], "after_balance": after_balance,
                     "verified_at": datetime.now(CST).isoformat(),
                     "after_evidence": ctx.save(f"event_shop_{item['id']}_done", frame)}
    state["pending"] = None
    save_state(path, state)
    fully_cleared = stock is not None and qty >= stock
    return frame, qty, fully_cleared


def event_shop(ctx: Context) -> None:
    path = ROOT / "runtime/state/event_shop.json"
    state = load_state(path, {"version": 1, "pending": None, "last": None, "daily_tx": {}, "sold_out": []})
    if state.get("version") != 1 or "pending" not in state:
        raise NeedsSetup("活动商店兑换记录格式无效，请先核对上次记录。")
    if state["pending"] is not None:
        raise NeedsSetup(f"上次活动商店兑换已提交但结果待核对，不会重复兑换。请核对记录：{path}")
    state.setdefault("daily_tx", {})
    state.setdefault("sold_out", [])
    exchange_all, selected, daily_target = event_shop_config(ctx.maa)
    if not selected and daily_target == 0:
        ctx.result(TITLE, "already_done", "未勾选任何活动商店商品且未开启每日保底兑换，跳过。")
        return
    frame = open_event_shop(ctx)
    if frame is None:
        return
    ctx.save("event_shop_start", frame)
    bought_summary = []
    stopped_by_tokens = None

    # 1. Sequential exchange of finite items in strict catalog order.
    for item in selected:
        if item["id"] in state["sold_out"]:
            continue
        balance = token_balance(frame)
        if balance < item["price"]:
            stopped_by_tokens = f"{item['name']}（需 {item['price']}，当前 {balance}）"
            ctx.log(f"代币不足以继续按顺序兑换 {stopped_by_tokens}，留待下次有足够代币继续。")
            break
        frame, word = locate_card(ctx, frame, item)
        if word is None:
            raise Halt(f"活动商店未找到商品「{item['name']}」，停止顺序兑换。")
        if card_sold_out(frame, word):
            if item["id"] not in state["sold_out"]:
                state["sold_out"].append(item["id"])
                save_state(path, state)
            continue
        frame, qty, fully_cleared = buy_item(ctx, frame, item, word, state, path, single_unit=False)
        if qty > 0:
            bought_summary.append(f"{item['name']}×{qty}")
        if fully_cleared:
            if item["id"] not in state["sold_out"]:
                state["sold_out"].append(item["id"])
                save_state(path, state)
        else:
            # Partially bought because remaining tokens < unit price; preserve strict order.
            rem = token_balance(frame)
            stopped_by_tokens = f"{item['name']} 剩余库存（需 {item['price']}，当前 {rem}）"
            ctx.log(f"已兑完当前可负担的 {item['name']}×{qty}，剩余代币 {rem} 不足继续，留待次日继续。")
            break

    # 2. Daily mission fallback: exchange last unlimited 盾币*100 until today's tx >= daily_target.
    today = game_day()
    tx_done = state["daily_tx"].get(today, 0)
    fallback_needed = max(0, daily_target - tx_done)
    fallback_bought = 0
    if fallback_needed > 0 and token_balance(frame) >= UNLIMITED_SHIELD["price"]:
        frame, word = locate_card(ctx, frame, UNLIMITED_SHIELD)
        if word is None:
            raise Halt("活动商店未找到无限兑换的「盾币*100」，停止保底兑换。")
        for _ in range(fallback_needed):
            if token_balance(frame) < UNLIMITED_SHIELD["price"]:
                break
            word = find_card_word(frame, UNLIMITED_SHIELD)
            if word is None:
                frame, word = locate_card(ctx, frame, UNLIMITED_SHIELD)
            if word is None:
                break
            frame, qty, _ = buy_item(ctx, frame, UNLIMITED_SHIELD, word, state, path, single_unit=True)
            if qty:
                fallback_bought += 1
        if fallback_bought:
            bought_summary.append(f"保底{UNLIMITED_SHIELD['name']}×{fallback_bought}次")

    parts = []
    if bought_summary:
        parts.append("已兑换：" + "、".join(bought_summary))
    if stopped_by_tokens:
        parts.append("代币暂不足于 " + stopped_by_tokens + "，下次自动续兑")
    if not parts:
        parts.append("所选商品均已售罄或代币不足，今日保底次数已达标")
    detail = "；".join(parts) + f"（剩余代币 {token_balance(frame)}）。"
    ctx.result(TITLE, "completed" if bought_summary else "already_done", detail, frame)
