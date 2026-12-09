use engine::{breaches, pre_trade, Account, Limits, Order};
use std::io::{self, BufRead, Write};

fn flag(s: &str) -> Option<bool> {
    match s { "0" => Some(false), "1" => Some(true), _ => None }
}
fn run() -> Option<()> {
    // The Python loader uses the standard TOML parser and passes exact basis points.
    let args: Vec<_> = std::env::args().skip(1).collect();
    let [w, g, loss, dd, age] = args.as_slice() else { return None };
    let limits = Limits::new(w.parse().ok()?, g.parse().ok()?, loss.parse().ok()?,
                             dd.parse().ok()?, age.parse().ok()?)?;
    let mut stdout = io::BufWriter::new(io::stdout().lock());
    for line in io::stdin().lock().lines() {
        let line = line.ok()?;
        let mut items = line.split_ascii_whitespace();
        let mut next = || items.next();
        let op = next()?;
        let account = Account {
            equity: next()?.parse().ok()?, day_open: next()?.parse().ok()?, peak: next()?.parse().ok()?,
            strategy: next()?.parse().ok()?, gross: next()?.parse().ok()?,
            daily_halted: flag(next()?)?, drawdown_halted: flag(next()?)?,
        };
        let (daily, drawdown) = breaches(account, limits);
        if op == "mark" && next().is_none() {
            writeln!(stdout, "Mark {} {}", u8::from(daily), u8::from(drawdown)).ok()?;
            stdout.flush().ok()?;
            continue;
        }
        if op != "order" { return None; }
        let order = Order { change: next()?.parse().ok()?, notional: next()?.parse().ok()?,
                            max_order: next()?.parse().ok()?, reduce_only: flag(next()?)? };
        let age = next()?.parse().ok()?;
        let kill = flag(next()?)?;
        if next().is_some() { return None; }
        writeln!(stdout, "{:?} {} {}", pre_trade(account, order, limits, age, kill),
                 u8::from(daily), u8::from(drawdown)).ok()?;
        stdout.flush().ok()?;
    }
    Some(())
}

fn main() {
    if run().is_none() {
        eprintln!("invalid risk configuration, request, or pipe");
        std::process::exit(2);
    }
}
