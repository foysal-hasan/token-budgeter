# Token budgeter

See which feature spends your AI budget, what caching would save and what next month will cost.

![Cost per feature, and what a prompt cache would save](docs/images/main.png)

## What it does

Token budgeter reads the usage log of your own AI features and answers three questions: which feature spends the
money, what a prompt cache would have saved, and what the coming weeks will cost. It is for teams that call language
models and get one bill for all of it.

- Cost, calls and cost per call, for each feature and each model
- Calls without a known price, listed with the reason and never counted as free
- What a 5-minute prompt cache would have saved or cost, for each shared start of a prompt
- Known cost per day, as a chart and a table
- A forecast for 1 to 366 days, with a range, a test on the last week, and the day a budget runs out
- Your own prices, which replace or extend the built-in ones
- Suggestions by the AI on what to do first, if you ask for them

![Cost per day and the forecast against a budget](docs/images/forecast.png)

## How it works

```
JSONL or CSV, one row for each call
        │  read each row; a row that cannot be used is reported, never guessed
        ▼
 price of each call ──► totals per feature, model and day ──► forecast
        │
        ▼
 replay in order of time, as if each shared start had a 5-minute cache ──► saving
        │
        ▼
 the totals are kept, the uploaded log is deleted
```

A row needs `ts`, `model`, `input_tokens` (without cached tokens) and `output_tokens`. Add `feature` for the cost per
feature, and `prefix_id` with `prefix_tokens`, the name and size of the shared start, for the cache.

The replay charges the first call for writing the cache. A call within 5 minutes of the one before reads it and starts
the 5 minutes again.

The forecast tries the average of the last 7 days, a straight trend and, from 21 days on, a weekday pattern. It holds
back the last week, and uses the method that would have predicted that week best.

## Where AI is used, and how it is checked

Costs, savings and forecasts are plain arithmetic, without AI.

If you ask for advice, the model receives the totals and suggests at most five actions. Code rejects a suggestion
that names a feature that is not in the log, or a number that is not in the report. Rejected suggestions stay
visible with the reason. The check does not prove that a number belongs to the feature it is used for, and it does not
see numbers written as words. Without an Anthropic key, everything except the advice works.

## How good it is

The forecast range was tested on invented spend with 10% noise on each day: 300 series for each line, 30 days ahead.

| Spend | Days in the log | Real cost was inside the range | Median error |
|---|---|---|---|
| Flat | 10 | 77% | 3% |
| Flat | 28 | 92% | 3% |
| Half as much at weekends | 10 | 94% | 3% |
| Half as much at weekends | 28 | 98% | 2% |
| Half as much at weekends, growing 1% a day | 28 | 0% | 20% |

```sh
uv run pytest -q -s tests/unit/test_token_budgeter.py -k range
```

So the range is useful for steady spend. For spend that keeps growing, the forecast is too low, and the range does not
show it. Real logs have launches and quiet weeks that this test does not have.

Live model output has not been tried, so the quality of the advice is not known.

## Try it with the API

```sh
curl http://127.0.0.1:8000/api/v1/token-budgeter/logs -H "Authorization: Bearer $KEY" -F file=@wanderly-usage.csv
```

```json
{"id": "01a2a698-6c25-7c25-b4c8-5f67a472186e", "name": "wanderly-usage.csv", "status": "reading", "analysis": null, ...}
```

```sh
curl http://127.0.0.1:8000/api/v1/token-budgeter/logs/$ID -H "Authorization: Bearer $KEY"
```

```json
{"status": "ready", "calls": 14062, "known_cost": "146.699888",
 "analysis": {"features": [{"name": "trip-assistant", "calls": 2518, "cost": "81.474020", "unpriced": 0, ...}, ...],
              "unpriced": [{"reason": "no price for whisper-local", "calls": 363}], ...}, ...}
```

```sh
curl "http://127.0.0.1:8000/api/v1/token-budgeter/logs/$ID/forecast?days=30&budget=137" -H "Authorization: Bearer $KEY"
```

```json
{"method": "weekday pattern", "days": 30, "total": "134.067716", "low": "128.505793", "high": "139.629640",
 "backtest_error": "0.041486", "exhausted_on": null, "over_budget": false, "unpriced_calls": 363}
```

The log in these examples is invented. `POST /logs/sample` adds another invented one.

## Limits

- 5 MB, 100,000 calls and 800 days for each log. 500 different features and 500 models.
- UTF-8 only. Times must be ISO 8601. A time without a zone counts as UTC, and days are UTC days.
- Prices are built in for three models: `claude-opus-5-6`, `claude-sonnet-5-6` and `claude-haiku-5-5`, compared with
  Anthropic's price page on 24 December 2026. Add others on the prices page, and compare all of them with your contract.
- One price for each model. Higher prices for long prompts, batch discounts, fast mode, 1-hour cache writes, regional
  surcharges and tool fees are not counted. Calls above the size that a price is valid for are listed as unknown. For
  `claude-haiku-5-5` that is 100,000 tokens.
- A changed price is used for new uploads only. Upload the log again to apply it.
- The cache saving is an estimate. Calls that start at the same moment would each write the cache, but count as one
  write. Calls that used a cache already are left out.
- The forecast needs 7 days, and starts after the last day of the log. Its weakness with growing spend is described
  above.

## Data and privacy

The uploaded log is stored until it has been read, normally for seconds, and then deleted. Kept are the totals per
feature, model and day, the cache results, and the messages about up to 100 rows that could not be used. A message can
repeat up to 40 characters of a wrong time. The file name and the email address of the person who added the log are
kept too.

Everyone in the organization can see and delete logs, and change the prices. Totals stay until someone deletes the
log. Daily backups keep a copy for 14 more days.

Only if you ask for advice, the totals go to Anthropic, with the names of your features and models. The log itself is
never sent.


## Run it on your computer

Needs [uv](https://docs.astral.sh/uv/) and Docker or Podman.

```sh
uv sync
deploy/dev.sh up                                                        # database, Redis, migrations
uv run uvicorn --factory entrypoints.api:create --port 8000 --reload    # http://127.0.0.1:8000
uv run platform-worker                                                  # in a second terminal
```

Sign up on the page. Without a mail server, the link to confirm your address is printed in the worker's log.
Everything except the AI features works without a key. To switch them on, set `ANTHROPIC_API_KEY` for the worker.

## Put it online

```sh
deploy/setup.sh                 # asks for domain, email and AI settings; creates passwords
deploy/deploy.sh --monitoring   # builds, backs up, migrates and starts everything with HTTPS
```

One server with 2 CPUs and 4 GB memory is enough to start. [docs/OPERATIONS.md](docs/OPERATIONS.md) covers the first
deployment, updates and undoing them, backups and restore, and what to do when something is wrong.

## What it comes with

| Part | What it does |
|---|---|
| Accounts | Sign-up, email confirmation, password reset, teams with roles, API keys, history |
| Separate customers | Every query names the customer, and Postgres row-level security enforces it again |
| AI spending limits | Per customer and for the whole service, reserved before each call |
| Background jobs | A queue in Postgres, saved together with the change that needs it |
| Monitoring | Grafana dashboard, Prometheus, and warnings by email: errors, speed, jobs, AI cost, database, disk, backups |
| Backups | Every day, checked when they are made, with a tested restore script |
| Build | GitHub checks lint, types and all tests against real Postgres and Redis, then publishes the image |

## Code

```
src/
  products/token_budgeter/
    domain/             rules and calculations, without any framework
    application/        use cases, and the interfaces they need
    infrastructure/     Postgres and other outside systems
    api/  web/          HTTP routes, pages
  foundation/           accounts, limits, jobs, AI access, in the same layers
  entrypoints/          API server, worker, operator's commands
migrations/  deploy/  tests/  docs/
```

- [API](docs/API.md): every route. A running service describes each field at `/docs`.
- [Architecture](docs/ARCHITECTURE.md): how the parts work together, and why.

```sh
uv run ruff check . && uv run mypy && uv run pytest -q -n 4    # needs deploy/dev.sh up
```

## Not included

- Payments. Plans exist and are enforced; an operator sets them with `platform-admin set-plan`.
- Terms of service and a privacy policy. You need both before you take customers. Customers' texts are sent to
  Anthropic for the AI features, so name it as a processor of their data.
- Two-factor sign-in, single sign-on, and running on more than one server without changes to `compose.yaml`.

This repository is generated from a larger one that shares the foundation between products.
