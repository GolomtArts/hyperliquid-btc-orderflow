"""Bridge from paper order intents to the persistent Rust risk worker."""
import subprocess
import tomllib
from dataclasses import dataclass
from decimal import Decimal as D, ROUND_FLOOR, ROUND_CEILING, ROUND_UP
from pathlib import Path

from research.sizing import finite

ROOT = Path(__file__).resolve().parents[1]
MICRO = D(1_000_000)


@dataclass(frozen=True)
class Limits:
    weight: D
    gross: D
    daily: D
    drawdown: D
    age: int
    kill: Path

    @classmethod
    def load(cls, path):
        with path.open("rb") as f:
            config = tomllib.load(f, parse_float=D)
        keys = {"max_strategy_weight","max_gross_exposure","daily_loss_halt","max_drawdown",
                "max_data_age_bars","kill_switch_file"}
        if config.keys() != keys:
            raise ValueError("missing or unknown risk limits")
        weight, gross, daily, drawdown = (finite(config[k]) for k in (
            "max_strategy_weight","max_gross_exposure","daily_loss_halt","max_drawdown"))
        age, name = config["max_data_age_bars"], config["kill_switch_file"]
        if (not 0 < weight <= 1 or gross <= 0 or not -1 < daily < 0 or not -1 < drawdown < 0
                or type(age) is not int or age <= 0):
            raise ValueError("invalid risk limits")
        if not isinstance(name, str) or Path(name).name != name or name in ("", ".", ".."):
            raise ValueError("invalid kill filename")
        return cls(weight, gross, daily, drawdown, age, path.resolve().parent.parent / name)

    def arguments(self):
        values = [v*10000 for v in (self.weight,self.gross,self.daily,self.drawdown)]
        if any(v != int(v) for v in values):
            raise ValueError("limits must be whole basis points")
        return [str(int(v)) for v in values] + [str(self.age)]

    def killed(self):
        try:
            self.kill.lstat()
        except FileNotFoundError:
            return False
        return True


def micros(amount, rounding):
    return int((finite(amount)*MICRO).to_integral_value(rounding=rounding))


class RiskGate:
    def __init__(self, limits, binary=None):
        binary = binary or ROOT / "engine/target/release/risk-gate"
        self.worker = subprocess.Popen([binary, *limits.arguments()], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, text=True, bufsize=1)

    def __enter__(self):
        return self

    def __exit__(self, typ, exc, tb):
        try:
            self.worker.stdin.close()
        finally:
            self.worker.stdout.close()
            status = self.worker.wait()
        if status and exc is None:
            raise RuntimeError("Rust risk worker terminated unsuccessfully")

    def request(self, op, account, extra=()):
        self.worker.stdin.write(" ".join(map(str,(op,*account,*extra)))+"\n")
        self.worker.stdin.flush()
        fields = self.worker.stdout.readline().split()
        if len(fields) != 3 or any(x not in ("0","1") for x in fields[1:]):
            raise RuntimeError("invalid response from Rust risk worker")
        return fields[0], fields[1] == "1", fields[2] == "1"


def snapshot(equity, day_open, peak, signed, daily_halted, drawdown_halted):
    exposed = micros(signed, ROUND_UP)
    return (micros(equity, ROUND_FLOOR), micros(day_open, ROUND_CEILING),
            micros(peak, ROUND_CEILING), exposed, abs(exposed), int(daily_halted), int(drawdown_halted))
