"""Price sheet for budgeting. USD per 1M tokens (input, output).

SOURCE: third-party OpenRouter price trackers read on 2026-12-02
(benchlm.ai/hosts/openrouter, prices dated 2026-11-23; thefrontierwire.com,
2026-10-21). openrouter.ai itself was not reachable from the build machine.
Re-check at https://openrouter.ai/models before launch; prices change often.
"""

# tier, OpenRouter model id, input $/M, output $/M
PRICES = [
    ("main", "anthropic/claude-opus-5.5",          4.00, 20.00),
    ("main", "anthropic/claude-fable-5.2",         8.00, 40.00),
    ("main", "openai/gpt-6.2-astra",               8.00, 40.00),
    ("main", "google/gemini-4-carbon",             2.00, 10.00),
    ("main", "x-ai/grok-4.7",                      2.00,  6.00),
    ("under", "anthropic/claude-sonnet-5.5",       2.00, 10.00),
    ("under", "anthropic/claude-haiku-5.5",        0.10,  0.50),
    ("under", "openai/gpt-6-luna",                 0.10,  0.50),
    ("under", "google/gemini-3.8-flash",           0.82,  4.13),
    ("under", "deepseek/deepseek-v4.1-flash",      0.05,  0.20),
    ("under", "qwen/qwen4-max",                    1.43,  4.28),
    ("under", "moonshotai/kimi-k2.6",              0.65,  3.41),
    ("under", "mistralai/mistral-large-4-0",       1.36,  4.18),
    ("free", "google/gemma-4-31b-it:free",         0.0,   0.0),
    ("free", "nvidia/nemotron-3.5-super-vl:free",  0.0,   0.0),
]

# Spec's per-fight volume, split evenly between the two fighters.
FIGHT_IN, FIGHT_OUT = 150_000, 15_000
CARD_FEE = 0.055  # OpenRouter card top-up fee (5.5%, $0.80 min), per ofox.ai 2026-09


def per_fighter(model_in, model_out, tin=FIGHT_IN / 2, tout=FIGHT_OUT / 2):
    return (tin * model_in + tout * model_out) / 1e6


def estimate_table() -> str:
    lines = [f"Cost per fighter per bout ({FIGHT_IN//2:,} in / {FIGHT_OUT//2:,} out tokens). "
             "A bout costs fighter A + fighter B.",
             f"{'tier':<6} {'model':<40} {'$/bout-side':>11}"]
    for tier, mid, pi, po in PRICES:
        lines.append(f"{tier:<6} {mid:<40} {per_fighter(pi, po):>11.4f}")
    lines.append(f"Add ~{CARD_FEE:.1%} for OpenRouter's credit-card top-up fee. "
                 "Reasoning tokens bill as output; keep them capped.")
    return "\n".join(lines)
