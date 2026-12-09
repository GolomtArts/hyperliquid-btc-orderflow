//! Allocation-free paper pre-trade gate. Monetary amounts are integer micro-USDC.
pub const BPS: i128 = 10_000;

#[derive(Clone, Copy, Debug)]
pub struct Limits {
    weight: i64,
    gross: i64,
    daily_loss: i64,
    drawdown: i64,
    max_age: u64,
}
impl Limits {
    pub fn new(weight: i64, gross: i64, daily_loss: i64, drawdown: i64, max_age: u64) -> Option<Self> {
        if !(1..=10000).contains(&weight) || gross <= 0 || !(-9999..0).contains(&daily_loss)
            || !(-9999..0).contains(&drawdown) || max_age == 0 {
            return None;
        }
        Some(Self { weight, gross, daily_loss, drawdown, max_age })
    }
}

#[derive(Clone, Copy, Debug)]
pub struct Account {
    pub equity: i64,
    pub day_open: i64,
    pub peak: i64,
    pub strategy: i64, // signed marked exposure
    pub gross: i64,    // includes abs(strategy)
    pub daily_halted: bool,
    pub drawdown_halted: bool,
}

#[derive(Clone, Copy, Debug)]
pub struct Order {
    pub change: i64,   // signed change in exposure, valued at the common mark
    pub notional: i64, // quantity times executable price
    pub max_order: i64,
    pub reduce_only: bool,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Decision {
    Allow, AllowReduce, Invalid, CancelStop, FlattenAlert, DailyHalt,
    Stale, InvalidReduction, OrderTooLarge, StrategyLimit, GrossLimit,
}

pub fn breaches(a: Account, l: Limits) -> (bool, bool) {
    let equity = i128::from(a.equity) * BPS;
    (a.daily_halted || equity <= i128::from(a.day_open) * (BPS + i128::from(l.daily_loss)),
     a.drawdown_halted || equity <= i128::from(a.peak) * (BPS + i128::from(l.drawdown)))
}

#[inline]
pub fn pre_trade(a: Account, o: Order, l: Limits, age_bars: u64, killed: bool) -> Decision {
    use Decision::*;
    if killed { return CancelStop; }
    let old = i128::from(a.strategy);
    if a.day_open <= 0 || a.peak < a.day_open || a.peak < a.equity || i128::from(a.gross) < old.abs()
        || o.notional <= 0 || o.max_order <= 0 || o.change == 0 { return Invalid; }
    let new = old + i128::from(o.change);
    let (daily, drawdown) = breaches(a, l);
    if o.reduce_only {
        if new.abs() >= old.abs() || (new != 0 && new.signum() != old.signum()) { return InvalidReduction; }
        if age_bars > l.max_age { return Stale; }
        return AllowReduce;
    }
    if drawdown { return FlattenAlert; }
    if daily { return DailyHalt; }
    if age_bars > l.max_age { return Stale; }
    if o.notional > o.max_order { return OrderTooLarge; }
    let equity = i128::from(a.equity);
    if new.abs() * BPS > equity * i128::from(l.weight) { return StrategyLimit; }
    let projected = i128::from(a.gross) - old.abs() + new.abs();
    if projected * BPS > equity * i128::from(l.gross) { return GrossLimit; }
    Allow
}
