"""Selling prices and the money available (spec D12)."""
import math

from .data import Context

SELL_ON_FEE = 0.5  # FPL keeps half of any price rise when you sell


def selling_price(bought: float, now: float) -> float:
    if now <= bought:
        return now
    rise_tenths = round((now - bought) * 10)
    return round(bought + math.floor(rise_tenths * SELL_ON_FEE) / 10, 1)


def purchase_prices(ctx: Context, transfers: list) -> dict:
    """Last price paid for each player (season-start price if never transferred in)."""
    paid = {}
    for t in sorted(transfers, key=lambda t: t["time"]):
        paid[t["element_in"]] = t["element_in_cost"] / 10
    return paid


def squad_selling_prices(ctx: Context, squad_ids: list, transfers: list) -> dict:
    paid = purchase_prices(ctx, transfers)
    prices = {}
    for pid in squad_ids:
        player = ctx.players[pid]
        prices[pid] = selling_price(paid.get(pid, player.start_price), player.price)
    return prices


def total_budget(selling: dict, bank: float) -> float:
    return round(sum(selling.values()) + bank, 1)
