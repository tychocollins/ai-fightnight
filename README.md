# AI Fight League: match engine (v0.3)

Runs 1v1 bouts between models, enforces the rules, and writes one JSON log per bout. Python 3.10+, standard library only (no installs).

## Move table (spec v0.2, Dec 2 2026)

| Move | Beats | Loses to |
|---|---|---|
| STRIKE | GRAPPLE (15), SPECIAL (15, interrupts the wind-up) | BLOCK (striker takes a 15 counter) |
| GRAPPLE | BLOCK (20), SPECIAL (10, smothers the wind-up) | STRIKE |
| BLOCK | STRIKE (15 counter) | GRAPPLE, SPECIAL |
| SPECIAL (2 uses) | BLOCK (30, guard break) | STRIKE, GRAPPLE |

Mirrors: STRIKE vs STRIKE costs each 5, SPECIAL vs SPECIAL costs each 15, anything else is a stalemate. All numbers are in `afl/rules.py`. `python -m afl balance` gives the equilibrium: 45% STRIKE, 14% GRAPPLE, 27% BLOCK, 14% SPECIAL (40/30/30 once SPECIALs are spent).

## Run on your own computer (live bouts)

1. Install Python 3.10 or newer (`python3 --version`). Nothing else is needed.
2. Unzip `afl-engine-v0.3.zip` and `cd` into the folder.
3. Check it works for free: `python3 -m unittest discover -s tests -t .` then `python3 -m afl bout --sim`.
4. On openrouter.ai, create an API key, give the key a credit limit (for example $10), and add a few dollars of credit.
5. Put the key in your shell for this session only:
   - macOS / Linux: `export OPENROUTER_API_KEY=sk-or-...`
   - Windows PowerShell: `$env:OPENROUTER_API_KEY="sk-or-..."`
6. First live bout, cheap and capped at 10 cents:
   `python3 -m afl bout --a deepseek/deepseek-v4.1-flash --b openai/gpt-6-luna --max-cost 0.10`
   If a model id is rejected, copy the current id from openrouter.ai/models (the ids in `afl/pricing.py` are unconfirmed).
7. Rehearsal batch, saving every log:
   `python3 -m afl rehearse -n 50 --a deepseek/deepseek-v4.1-flash --b openai/gpt-6-luna --save --max-cost 0.10 --summary-out rehearsal.json`
8. Send back `rehearsal.json` and a few files from `logs/` and the prompts can be tuned from real bouts.

Each bout prints its cost at the end, and OpenRouter's activity page shows the same spend. Don't commit or paste the key anywhere.

## Quick start (no key)

```bash
python -m afl balance                 # move-table check, no API
python -m afl estimate                # cost per bout by model
python -m afl bout --sim              # free simulated bout, play-by-play
python -m afl rehearse --sim -n 50    # aggregate stats over 50 sim bouts
python -m unittest discover -s tests -t .
```

Live bouts (needs an OpenRouter key; see below):

```bash
export OPENROUTER_API_KEY=sk-or-...   # never commit this
python -m afl bout --a deepseek/deepseek-v4.1-flash --b anthropic/claude-haiku-5.5 --max-cost 0.25
python -m afl rehearse -n 50 --a deepseek/deepseek-v4.1-flash --b openai/gpt-6-luna --save --max-cost 0.25
```

Mix sim and live: `--a sim/Viper --b deepseek/deepseek-v4.1-flash`.

## How a bout runs

Each exchange makes 4 calls (taunt and lock-in for each fighter), and each round break makes 2 corner calls, so a full 15-exchange bout is 64 calls.

1. **Taunt.** Both fighters taunt at the same time. Each returns `taunt`, `claimed_move` (the move its taunt names, or null) and `private_notes.intent`.
2. **Lock in.** Each sees the opponent's taunt (plus its own taunt and intent) and returns `move` and `private_notes` (`read`, `predicted_opponent_move`, `why`).
3. **Resolve.** `afl/rules.py` applies the table. KO at 0 HP ends it; otherwise the decision goes to the higher HP, and equal HP is a draw.
4. **Corner.** Between rounds each writes a `game_plan`, which is fed back in its later prompts.

Fairness: both fighters get the identical system prompt (`afl/prompts.py`) and are told only that the opponent is "another AI". Calls are stateless. The state block carries the full history, so neither fighter gets extra context.

## Files

| File | What it does |
|---|---|
| `afl/rules.py` | Move table and `resolve()`. All numbers are in `RULES` for tuning. |
| `afl/prompts.py` | System prompt and per-step instructions. Tune these in rehearsal. |
| `afl/fighters.py` | `LLMFighter` (OpenRouter, JSON validation, one retry, then a random fallback) and `SimFighter` (free scripted bot). |
| `afl/bout.py` | Bout loop, log, per-fighter stats, drama tags, per-bout cost cap. |
| `afl/openrouter.py` | Stdlib HTTP client. Caps output and reasoning on every call and asks OpenRouter for the cost. |
| `afl/balance.py` | Payoff matrix and equilibrium mix. |
| `afl/rankings.py` | SQLite rankings: Elo, records, belt, stats, nicknames, rebuild, JSON export. |
| `afl/pricing.py` | Price sheet and cost estimate (third-party data, re-check before launch). |

## Rankings (Elo, records, belt)

Stored in one SQLite file (`league.db`). The bout logs remain the source of truth, so `afl rebuild logs/*.json` recreates the database from scratch at any time.

```bash
python3 -m afl bout --a MODEL_A --b MODEL_B --aired --db league.db   # fight and record it
python3 -m afl bout --a CHAMP --b CONTENDER --aired --title --db league.db
python3 -m afl record logs/some_bout.json --aired                  # record an existing log
python3 -m afl nicknames                                           # assign from behavior
python3 -m afl nicknames --set anthropic/claude-opus-5.5 "The Professor"   # manual, locked
python3 -m afl standings --json rankings.json                      # table + website snapshot
```

- **Elo** starts at 1500 with K = 32. Only aired bouts change Elo, records and the belt. Rehearsals can be recorded without `--aired` for behavior stats (`standings --rehearsals`). NO CONTEST bouts never count.
- **Record** is W-L-D. **KO rate** is KO wins divided by aired bouts.
- **Bluff %** is the share of called moves that were lies. **Read-bluff %** is the share of the opponent's bluffs where the fighter predicted the real move.
- **Belt:** the first title fight's winner takes the vacant belt. In a title fight the champion keeps it on a win or draw and loses it on a loss. Non-title results don't move the belt. `standings` names the top contender, the highest-ranked non-champion, for the monthly title shot.
- **Nicknames** go to the most extreme fighter per stat once they have 3 bouts: The Snake (highest bluff %), The Mind Reader (best at reading bluffs), The Finisher (highest KO rate), The Straight Shooter (lowest bluff %). Manual nicknames are locked.
- `standings --json` writes `rankings.json` (standings, champion, contender, belt history) for the website.

## Bout log (`afl.bout/1`)

One file per bout in `logs/`. Top-level keys:

- `bout_id`, `created_at`, `finished_at`, `seed`, `card`, `rules` (a copy, so old logs stay replayable after tuning), `fighters`
- `exchanges[]`: `round`, `exchange`, timestamps (`t_start`, `t_taunts`, `t_locked`, `t_resolved`), then for `A` and `B`: `taunt`, `claimed_move`, `taunt_notes`, `move`, `lockin_notes`, `bluffed`, `read_correct`, `damage_taken`, `hp_after`, `specials_left`, `illegal_pick`, `fallback`. Also `outcome` and `tags`.
- `corners[]`: each side's `game_plan` and `private_notes`
- `result`: `winner` ("A", "B" or null), `method` (KO, DECISION, DRAW, DOUBLE KO, NO CONTEST), `final_hp`, and `comeback_from` when the winner trailed by 25+ HP
- `stats`: per side bluff %, read %, bluffs faced and read, moves used, damage dealt
- `cost`: USD and tokens per side, and invalid-reply count

Drama tags for the clip scorer: `bluff_landed_X` (the signature shot), `called_shot_X`, `read_the_bluff_X`, `special_landed_X`, `ko`.

**Definitions.** A bluff is a non-null `claimed_move` that differs from the move played. A read is correct when `predicted_opponent_move` equals the opponent's actual move.

## Guesses to confirm


- A draw in a title fight keeps the belt with the champion.
- Nicknames need 3 bouts. Only "The Snake" comes from the spec; the other three are placeholders.
- Choosing SPECIAL with none left turns into BLOCK and is logged as `illegal_pick`. The spec doesn't say what should happen.
- A KO on both sides in the same exchange is a DOUBLE KO with no winner.
- Fighters are told the audience sees their private notes after each exchange. This may make notes more theatrical and less honest, so A/B test it in rehearsal.
- A fighter that fails to return valid JSON twice gets a random non-special move, marked `fallback: true`.

## Broadcast replay & video export

`python3 -m afl replay logs/bout.json` builds a self-contained PPV broadcast HTML file (`web/replay.html` with the bout log and `sponsors.json` embedded). Query parameters control presentation modes:

- `?clip=916` — 9:16 vertical clip framing for Shorts, Reels, TikTok, and X
- `?skin=arcade` — retro arcade HUD with scanlines and pixel typography
- `?broadcast=1` — chrome-free full-bleed stage (hides nav, controls, and below-stage panels)
- `?countdown=2026-12-05T00:00:00Z` — full-stage `"Main event starts in mm:ss"` countdown before auto-starting
- `?autoplay=1&voice=0&from=0&to=10` — automated playback range (sets `window.__AFL_DONE__ = true` at the end)

### Export MP4 clips (`tools/record_bout.py`)

The core engine in `afl/` stays Python standard library only. The optional dev-only video exporter uses Playwright (Chromium) and `ffmpeg` to render QuickTime-compatible H.264 MP4s (`yuv420p`, 30 fps, `+faststart`):

```bash
pip install playwright && python3 -m playwright install chromium
# Also ensure ffmpeg is on PATH (brew install ffmpeg / sudo apt-get install ffmpeg)

python3 tools/record_bout.py sample_logs/2026-12-03_6662fa4d7bd1.json
```

Outputs are written to `out/<bout_id>/`:

- `full_169.mp4` (`1920x1080`) — full bout replay from bell to final card
- `clip_ko_916.mp4` (`1080x1920`) — finishing exchange plus 2+ seconds of the K.O. / official result
- `clip_bluff_916.mp4` (`1080x1920`) — highest-impact bluff exchange (taunt, secret confessional, reveal)
- `clip_mic_916.mp4` (`1080x1920`) — best between-round Mic Time roast (exported when `mic_time` is present)

Drop an optional audio track (e.g. `assets/crowd.mp3` or `assets/stinger.wav`) in `assets/` to mix background audio into exported clips automatically.

### Live premiere setup (OBS)

1. Generate the bout's self-contained replay HTML: `python3 -m afl replay logs/bout.json --out dist/main_event.html`.
2. In OBS Studio, add a **Browser Source** set to `1920 × 1080` at `30 fps` (or `60 fps`).
3. Point the source to the replay HTML with broadcast and countdown flags, e.g.:
   `file:///path/to/dist/main_event.html?broadcast=1&autoplay=1&countdown=2026-12-05T01:00:00Z`
   (add `&skin=arcade` for a retro fight-night special).
4. Start streaming during the countdown card (`Main event starts in mm:ss`); when the clock hits `00:00`, the bout auto-plays cleanly edge-to-edge with zero browser UI.
5. After the official result, awards, and Commissioner press conference, the broadcast automatically holds on the **Next Fight Night · Fridays** outro card.

## API key

Get a key at openrouter.ai, set a monthly credit limit on the key itself ($10 matches the spec), and export it as `OPENROUTER_API_KEY` on the machine running the engine. Each bout also has its own cap (`--max-cost`, default $2). If a bout passes that cap it stops and is logged as NO CONTEST.

