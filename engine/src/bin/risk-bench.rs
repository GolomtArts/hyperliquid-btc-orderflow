use engine::{pre_trade, Account, Limits, Order};
use std::{hint::black_box, time::Instant};

fn main() {
    let mut args = std::env::args().skip(1);
    let ceiling = args.next().map(|x| x.parse::<u128>().expect("expected p99 budget in ns"));
    assert!(args.next().is_none(), "at most one p99 budget");
    let limits = Limits::new(3000, 10000, -200, -1500, 2).unwrap();
    let a = Account { equity: 1000, day_open: 1000, peak: 1000, strategy: 0, gross: 0,
                      daily_halted: false, drawdown_halted: false };
    let mut samples = Vec::with_capacity(100_000);
    for i in 0..110_000 {
        let o = Order { change: i % 500 + 1, notional: i % 500 + 1, max_order: 400, reduce_only: false };
        let start = Instant::now();
        black_box(pre_trade(black_box(a), black_box(o), limits, 0, false));
        let ns = start.elapsed().as_nanos();
        if i >= 10000 { samples.push(ns); }
    }
    samples.sort_unstable();
    println!("samples={} p50_ns={} p99_ns={} scope=rust_gate_including_timer", samples.len(),
             samples[49999], samples[98999]);
    if let Some(limit) = ceiling {
        if samples[98999] > limit { std::process::exit(1); }
    }
}
