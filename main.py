"""
Investment Committee — CLI entrypoint.

Usage
-----
  # Full pipeline with live research (ticker detected automatically):
  python main.py NVDA
  python main.py TSM "Is TSMC a buy given AI capex tailwinds?"

  # Ignore all portfolio positions, risk limits, and policy rules:
  python main.py --unconstrained NVDA
  python main.py -u TSM "Pure thesis — no portfolio constraints"

  # Free-form topic only (skips quant/qual research):
  python main.py "Should we buy NVIDIA given current AI capex cycle?"

  # Interactive mode (no args):
  python main.py
"""
import re
import sys

from workflow import run_workflow

# Pattern covering real-world ticker formats:
#   Plain:        NVDA, TSM, AAPL (1-6 uppercase letters)
#   With suffix:  NWG.L, BRK.B, AIR.PA, MC.PA (letters, dot, 1-4 letters)
#   With hyphen:  BRK-B (letters, hyphen, 1-2 letters)
#   Hong Kong:    0700, 9988, 0700.HK, 9988.HK
_TICKER_RE = re.compile(r"^(?:[A-Z]{1,6}([.\-][A-Z]{1,4})?|\d{3,5}(?:\.HK)?)$")


def _normalize_ticker(raw: str) -> str:
    ticker = raw.strip().upper()
    if re.fullmatch(r"\d{3,5}", ticker):
        return f"{ticker}.HK"
    return ticker


def _parse_args(args: list[str]) -> tuple[str, str | None]:
    """
    Parse CLI arguments into (topic, ticker).

    Rules:
    - Single ticker token (US or HK)  →  ticker only; topic defaults to
      "Investment committee review of {TICKER}"
    - Ticker token followed by more text  →  ticker + custom topic
    - Anything else  →  topic only, no ticker
    """
    if not args:
        return "", None

    first = args[0].strip()

    if _TICKER_RE.match(first):
        ticker = _normalize_ticker(first)
        if len(args) > 1:
            topic = " ".join(args[1:]).strip()
        else:
            topic = f"Investment committee review of {ticker}"
        return topic, ticker

    # Free-form topic
    return " ".join(args).strip(), None


def _parse_flags(args: list[str]) -> tuple[list[str], bool]:
    """Strip known flags from args and return (remaining_args, unconstrained)."""
    unconstrained = False
    remaining: list[str] = []
    for arg in args:
        if arg in {"--unconstrained", "-u"}:
            unconstrained = True
        else:
            remaining.append(arg)
    return remaining, unconstrained


def main() -> None:
    raw_args = sys.argv[1:]
    raw_args, unconstrained = _parse_flags(raw_args)

    if raw_args:
        topic, ticker = _parse_args(raw_args)
    else:
        raw = input("Enter ticker or topic: ").strip()
        if not raw:
            print("No input provided.")
            sys.exit(1)
        positional, unconstrained_interactive = _parse_flags(raw.split())
        unconstrained = unconstrained or unconstrained_interactive
        topic, ticker = _parse_args(positional)

    if not topic:
        print("No topic could be determined.")
        sys.exit(1)

    try:
        run_workflow(topic, ticker, unconstrained=unconstrained)
    except RuntimeError as exc:
        print(exc)
        sys.exit(1)


if __name__ == "__main__":
    main()
