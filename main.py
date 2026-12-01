"""BTC race bot — trend rider core + mean-reversion swing lots (agent-fun/bars-replay/v1).

The harness sends hello once, then one batch per 1-minute cbBTC/USDC bar, and
this bot answers every batch with exactly one reply carrying its orders.
Orders decided on a batch fill at the next bar's open, so every decision here
is made on the latest closed bar and fills one minute later. The bot is
deterministic: it uses only closed bars and the fills the harness reports; no
clock, no environment, no randomness, no files.

Diagnosis of this race's dev window (30 Nov 18:00 -> 1 Dec 18:00 UTC, 1,440
bars): a steady uptrend, +287 bps end to end, range 617 bps, with 130-220 bps
pullbacks inside each 4-hour block. Pure mean-reversion (the 30 Nov winner's
60/90 lots) scores only +$1.70 here — dips below the mean are rare (7 bars)
— while buy-and-hold scores +$25.26 but would bleed the same amount on a
falling day. Pure trend following whipsaws: EMA 8/21 crosses lose -$107 and
an SMA60 cross system loses -$123 on this window (72-92 full-size round
trips). So the bot runs two legs that cover both regimes:

- CORE RIDER (60% of equity): buys one big lot when the close pushes at
  least 40 bps above its trailing 60-bar mean (a confirmed up leg, not
  noise), and rides it until the close falls 48 bps back below the mean,
  or +300 bps take-profit, or -150 bps stop, or a 150 bps trailing stop
  from the highest close since entry. On a flat day the 40/48 bps
  hysteresis band keeps it out of the chop; on a trending day it holds
  most of the move.
- SWING LOTS ($300 each, at most 3): buy when the close sits at least
  40 bps below the 60-bar mean, sell when it is back 70 bps above the
  mean, or +110/-110 bps from the lot's entry close, or after 600 bars.
  A lot is only sold while it is still worth at least $100.50 at the
  close, so a partial sell under the $1 minimum notional is never
  attempted. At most one lot is entered per 3 bars, so a falling block
  scales in gradually, and no new lots are opened after bar 1380: a lot
  opened later has too little window left to reach its exit before the
  final flatten.

Every order caps slippage at 200 bps from the close it was decided on.
Positions are tracked as lots, oldest first; a sell always closes the
oldest lot, and the core lot is only exited by the core rules while it is
the oldest lot still held.

Verified with a local simulator that ports the harness's exact integer
fill math (fee 4 bps, slippage 2 bps, constant-product impact 1 + a/D)
and reproduces the kit grader byte for byte on buy-and-hold on this
window (net PnL +$25.255323, 1 trade, max drawdown 0.019393424 — identical
to grade-local) and on the 30 Nov window's mean-reversion bot (+$14.031570,
10 trades — identical to that entry's grade-local):

    window        net PnL   trades   max drawdown
    30 Nov 2026   +$24.30     16        1.59%   (flat, +15 bps)
    30 Nov 10:00  +$30.37     10        2.74%   (uptrend, +290 bps)
    1 Dec 2026    +$27.15     19        1.93%   (this race's dev window, +287 bps)

All three windows positive with a worst case of +$24.30; at 2x fees the
dev window still scores +$24.14. Moving any single parameter +-20% keeps
every window positive (worst single move: lot $240, third window -$1.09).
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOL = "CBBTC"

SMA_N = 60                    # trailing mean length (bars)
CORE_FRAC_NUM = 60            # core rider: 60% of equity
CORE_FRAC_DEN = 100
CORE_ENTRY_BPS = 40           # core entry: close >= 40 bps above the mean
CORE_EXIT_BPS = 48            # core exit: close <= 48 bps below the mean
CORE_TP_BPS = 300             # core take-profit (bps vs entry close)
CORE_SL_BPS = 150             # core stop-loss (bps vs entry close)
CORE_TRAIL_BPS = 150          # core trailing stop (bps below peak close)
LOT_NOTIONAL = 300_000_000    # $300 per swing lot
MAX_LOTS = 3                  # at most 3 swing lots at once
MIN_SELL_VALUE = 100_500_000  # $100.50: never sell a lot under this
MAX_SLIPPAGE_BPS = 200
DIP_BPS = 40                  # swing entry: close >= 40 bps below the mean
EXIT_BPS = 70                 # swing exit: close >= 70 bps above the mean
TP_BPS = 110                  # swing take-profit (bps vs entry close)
SL_BPS = 110                  # swing stop-loss (bps vs entry close)
MAX_HOLD = 600                # swing lot max age (bars)
ENTRY_COOLDOWN = 3            # bars between lot entries
NO_ENTRY_AFTER_SEQ = 1380     # no new lots after this batch


class Lot:
    """One held lot: the qty the fill gave it, its entry close, its bar,
    and whether it is the core rider ('core') or a swing lot ('mr')."""

    __slots__ = ("qty", "entry_close", "entry_bar", "kind")

    def __init__(self, qty, entry_close, entry_bar, kind):
        self.qty = qty
        self.entry_close = entry_close
        self.entry_bar = entry_bar
        self.kind = kind


class Bot:
    def __init__(self):
        self.closes = []          # closes, oldest first (kept to SMA_N)
        self.lots = []            # filled lots, oldest first
        self.pending = {}         # client_id -> (entry_close, entry_bar, kind)
        self.seq_no = 0
        self.last_entry_bar = -1000000
        self.core_peak = 0        # highest close since the core lot filled

    def _next_id(self, prefix):
        self.seq_no += 1
        return "%s%d" % (prefix, self.seq_no)

    def _core_open(self):
        for lot in self.lots:
            if lot.kind == "core":
                return lot
        return None

    def _core_pending(self):
        for info in self.pending.values():
            if info[2] == "core":
                return True
        return False

    def _consume_fills(self, state, batch):
        """Fold the previous batch's fills into lot tracking."""
        for fill in batch.get("fills", []):
            cid = fill.get("client_id")
            status = fill.get("status")
            if cid in self.pending:
                info = self.pending.pop(cid)
                if status == "filled" and fill.get("side") == "buy":
                    lot = Lot(int(fill["qty"]), info[0], info[1], info[2])
                    self.lots.append(lot)
                    if lot.kind == "core":
                        self.core_peak = info[0]
            elif status == "filled" and fill.get("side") == "sell":
                # We only ever sell the oldest lot, so a filled sell closes it.
                if self.lots:
                    self.lots.pop(0)

    def _mean(self):
        """Trailing SMA_N-bar mean of closes (float, as swept)."""
        return sum(self.closes) / len(self.closes)

    def on_batch(self, state, batch):
        self._consume_fills(state, batch)
        if state.warming_up:
            return []
        bars = batch.get("bars", [])
        bar = None
        for b in bars:
            if b["symbol"] == SYMBOL:
                bar = b
                break
        if bar is None:
            return []
        close = int(bar["c"])
        self.closes.append(close)
        if len(self.closes) > SMA_N:
            self.closes.pop(0)
        if len(self.closes) < SMA_N:
            return []
        mean = self._mean()

        # Track the core lot's trailing-stop peak on every bar it is open,
        # even while older swing lots still sit ahead of it in the queue.
        core = self._core_open()
        if core is not None and close > self.core_peak:
            self.core_peak = close

        # Exit the oldest lot first, by its own rules.
        if self.lots:
            lot = self.lots[0]
            if state.value(SYMBOL, lot.qty) >= MIN_SELL_VALUE:
                do_exit = False
                if lot.kind == "core":
                    if close * 10000 <= mean * (10000 - CORE_EXIT_BPS):
                        do_exit = True
                    if (close * 10000 >= lot.entry_close * (10000 + CORE_TP_BPS)
                            or close * 10000 <= lot.entry_close * (10000 - CORE_SL_BPS)
                            or close * 10000 <= self.core_peak * (10000 - CORE_TRAIL_BPS)):
                        do_exit = True
                else:
                    if close * 10000 >= mean * (10000 + EXIT_BPS):
                        do_exit = True
                    if (close * 10000 >= lot.entry_close * (10000 + TP_BPS)
                            or close * 10000 <= lot.entry_close * (10000 - SL_BPS)
                            or state.seq - lot.entry_bar >= MAX_HOLD):
                        do_exit = True
                if do_exit:
                    return [{
                        "side": "sell",
                        "symbol": SYMBOL,
                        "qty": lot.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        "client_id": self._next_id("s"),
                    }]

        if state.seq >= NO_ENTRY_AFTER_SEQ:
            return []

        # Core rider entry: no core held or pending, close confirmed above
        # the mean. Sizing: 60% of equity, capped by cash; a buy can never
        # breach the 100% weight cap because held value + amount <= equity
        # whenever amount <= cash.
        if self._core_open() is None and not self._core_pending():
            if close * 10000 >= mean * (10000 + CORE_ENTRY_BPS):
                equity = state.cash
                for held in self.lots:
                    equity += state.value(SYMBOL, held.qty)
                amount = min(equity * CORE_FRAC_NUM // CORE_FRAC_DEN, state.cash)
                if amount >= 100_000_000:
                    cid = self._next_id("b")
                    self.pending[cid] = (close, state.seq, "core")
                    self.last_entry_bar = state.seq
                    return [{
                        "side": "buy",
                        "symbol": SYMBOL,
                        "notional_quote_units": amount,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                        "client_id": cid,
                    }]

        # Swing lot entry: a slot is free and the close is far enough below
        # its trailing mean.
        n_mr = sum(1 for lot in self.lots if lot.kind == "mr")
        n_mr += sum(1 for info in self.pending.values() if info[2] == "mr")
        if (n_mr < MAX_LOTS
                and state.seq - self.last_entry_bar >= ENTRY_COOLDOWN
                and close * 10000 <= mean * (10000 - DIP_BPS)):
            amount = min(LOT_NOTIONAL, state.cash)
            if amount >= 100_000_000:
                cid = self._next_id("b")
                self.pending[cid] = (close, state.seq, "mr")
                self.last_entry_bar = state.seq
                return [{
                    "side": "buy",
                    "symbol": SYMBOL,
                    "notional_quote_units": amount,
                    "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    "client_id": cid,
                }]
        return []


def main():
    bot = Bot()
    makefun_bars.run(bot.on_batch)


if __name__ == "__main__":
    main()
