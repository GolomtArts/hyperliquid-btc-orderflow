use engine::{breaches, pre_trade, Account, Decision::*, Limits, Order};

fn limits() -> Limits { Limits::new(3000, 10000, -200, -1500, 2).unwrap() }
fn account() -> Account {
    Account { equity: 10000, peak: 10000, day_open: 10000, strategy: 0, gross: 0,
              daily_halted: false, drawdown_halted: false }
}
fn order(change: i64) -> Order {
    Order { change, notional: change.abs(), max_order: 5000, reduce_only: false }
}

#[test]
fn equalities_and_precedence() {
    let mut a = account();
    assert_eq!(pre_trade(a, order(3000), limits(), 2, false), Allow);
    assert_eq!(pre_trade(a, order(3001), limits(), 0, false), StrategyLimit);
    assert_eq!(pre_trade(a, order(5001), limits(), 0, false), OrderTooLarge);
    a.gross = 9000;
    assert_eq!(pre_trade(a, order(1001), limits(), 0, false), GrossLimit);
    assert_eq!(pre_trade(a, order(1000), limits(), 3, false), Stale);
    a.equity = 9800;
    assert_eq!(pre_trade(a, order(10), limits(), 0, false), DailyHalt);
    a.equity = 8500;
    assert_eq!(pre_trade(a, order(10), limits(), 0, false), FlattenAlert);
    assert_eq!(pre_trade(a, order(10), limits(), 0, true), CancelStop);
    a.equity = 10000;
    a.daily_halted = true;
    assert_eq!(breaches(a, limits()), (true, false));
}

#[test]
fn reduce_only_can_flatten_without_reversing() {
    let mut a = account();
    a.strategy = -8000;
    a.gross = 8000;
    a.drawdown_halted = true;
    for (change, expected) in [(8000, AllowReduce), (7999, AllowReduce),
                                (8001, InvalidReduction), (-10, InvalidReduction)] {
        let o = Order { reduce_only: true, ..order(change) };
        assert_eq!(pre_trade(a, o, limits(), 0, false), expected);
    }
    let o = Order { reduce_only: true, ..order(8000) };
    assert_eq!(pre_trade(a, o, limits(), 3, false), Stale);
    assert_eq!(pre_trade(a, o, limits(), 0, true), CancelStop);
}

#[test]
fn extreme_inputs_fail_without_overflow() {
    let mut a = account();
    a.strategy = i64::MIN;
    let o = Order { change: i64::MIN, ..order(1000) };
    assert_eq!(pre_trade(a, o, limits(), 0, false), Invalid);
    a.strategy = 0;
    a.gross = i64::MAX;
    assert_eq!(pre_trade(a, o, limits(), 0, false), StrategyLimit);
    assert!(Limits::new(3000, 10000, 200, -1500, 2).is_none());
}

// Reproducible property generator; each permitted decision must respect every invariant.
#[test]
fn two_million_generated_orders() {
    let mut seed = 140737488355333_u64;
    let mut random = |max: u64| -> i64 {
        seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1442695040888963407);
        ((seed >> 16) % max) as i64
    };
    let (mut entries, mut exits) = (0, 0);
    for _ in 0..2_000_000 {
        let equity = random(100000)+1;
        let strategy = random(10001)-5000;
        let a = Account { equity, strategy, day_open: equity+random(3000), peak: equity+3000,
                          gross: strategy.abs()+random(15000), daily_halted: random(20)==0,
                          drawdown_halted: random(30)==0 };
        let change = random(10001)-5000;
        let o = Order { change, notional: change.abs(), max_order: random(5000)+1, reduce_only: random(3)==0 };
        let age = random(5) as u64;
        let kill = random(64)==0;
        let verdict = pre_trade(a, o, limits(), age, kill);
        let new = strategy+change;
        if verdict == Allow || verdict == AllowReduce {
            assert!(!kill && age <= 2 && change != 0);
            if verdict == Allow {
                entries += 1;
                assert!(!o.reduce_only && !a.daily_halted && !a.drawdown_halted);
                assert!(100*equity > 98*a.day_open && 100*equity > 85*a.peak);
                assert!(change.abs() <= o.max_order && 10*new.abs() <= 3*equity);
                assert!(a.gross-strategy.abs()+new.abs() <= equity);
            } else {
                exits += 1;
                assert!(o.reduce_only && new.abs() < strategy.abs());
                assert!(new == 0 || new.signum() == strategy.signum());
            }
        }
    }
    assert!(entries > 10000 && exits > 10000);
}
