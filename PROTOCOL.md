[Overview](README.md)　 / 　[Method catalogue](METHODS.md)　 / 　**Experimental protocol**

# What does one independent search buy?

An investor can run a program generator many times. Looking back, it is easy to find an exceptional strategy. This study asks a harder question. If the generator has to pick a single strategy before the evaluation year begins, what does a typical run deliver?

The target quantity is the **median cumulative return after modeled costs**, across 100 searches of the same kind, including cash outcomes. A positive year is one possible outcome. The main scientific comparison measures how much the evolutionary search adds relative to fresh random programs drawn from the same representation.

## 01 Design

| Dimension | Fixed design |
|:--|:--|
| Market | Dukascopy USATECH.IDX/USD, a US 100 Tech Index instrument |
| Sample | January 3, 2023 through December 14, 2026 inclusive |
| Clock | Scheduled New York equity sessions, including shortened sessions |
| Information | Previous 15 complete one-minute bars, session time, program memory |
| Decision | One target exposure every 15 minutes within a session |
| Search families | 13 C17 implementations, each with a matched independent random generator |
| Input tracks | Raw market features and an assisted track that adds 16 technical features |
| Repetition | 100 paired seed identifiers, 0 to 99 |
| Equal opportunity | 2,400 scored strategy outputs per search |
| Equal compute | 30 process CPU seconds per search |
| Outcomes | 5,200 search decisions per budget, 10,400 in total |

**Primary comparison.** Raw features at equal CPU time. The equal-count comparison is independently reportable as a measure of sample efficiency. The assisted track measures sensitivity to the use of indicators. The two budgets use the same generator, seeds and data. A count run and its corresponding time run share their initial search trajectory. They are dependent observations.

The engine runs outside any live trading platform. It consumes no trading signals, existing strategy templates, broker positions, fitted regime classifications or teacher model predictions.

## 02 The three windows

| Window | Market history | What the search can do |
|:--|:--|:--|
| A · Discovery | 2023 and 2024 | Generate candidates, simulate them, select parents and retain up to 20 finalists |
| B · Selection | 2025 | Replay the frozen shortlist and choose at most one program per search |
| C · Historical evaluation | 2026 through December 14 | Replay every frozen selection at ordinary and doubled costs |

The search process reads A and B only. The coordinator requires all 5,200 selections for a budget and records their file fingerprints before the C process starts. The time protocol is fixed before the count results are opened. No survivor, parameter or seed is passed from one budget into the other.

Every window starts flat with wealth 1. Session memory resets before each trading day. Within the day, a stateful instruction may depend on earlier decisions. Genetic variation ends before B. SMCGP rewiring on B and C follows the previously frozen program. There is no feedback from later profits into its inherited rule.

B is a selection sample. Performance on B is susceptible to selection bias, as discussed by [Cawley and Talbot](https://jmlr.org/papers/v11/cawley10a.html). These years are historical and have been used in other research. A separate forward period is necessary before claiming verified future performance.

## 03 From market observations to an order

The [Dukascopy historical data service](https://www.dukascopy.com/api/data/get/historical-data-export) supplies separate bid and ask minute candles. The instrument follows the Nasdaq-100. Its price path and trading costs can differ from another broker's US100. See [the instrument listing](https://www.dukascopy-node.app/instrument/usatechidxusd).

[quotes.py](quotes.py) decodes UTC BI5 data with a zero-based month in the URL. Each side contains 1,440 records per day. Each row encodes seconds since midnight, open, close, low, high and volume. Integer prices are divided by 1,000. The collector saves an MD5 inventory for reproducibility. [features.py](features.py) uses the America/New_York time zone, a fixed list of full closures and a fixed list of shortened sessions.

**At 09:45 New York time**, a strategy can use data through the 09:44 minute. A market order uses the 09:45 minute's opening quote on the relevant side. The next interval ends at 10:00. The last decision is at 15:45 and the session closes out at the opening quote of the 15:59 minute. A shortened session closes out at 12:59. An uninterrupted regular session contributes 25 decisions and a shortened session contributes 13.

Separate minute opens can come from different underlying tick times. This is a quote proxy. There is no guarantee of a fill at that exact spread, no depth model and no intraminute reconstruction. The [coverage builder](features.py) records missing history, locked and crossed quotes, inactive minutes and decision counts. It excludes invalid completed feature windows. If the next decision has no usable history, the current position exits at the scheduled boundary. A missing required exit prevents a release. An opening quote is never filtered using that minute's subsequent volume or high and low.

### Input tracks

Both arms have access to bounded arithmetic, conditionals, Boolean operations, one-step memory and a recursive smoother. No initial individual is a named trading rule.

| Raw · 16 values | Additional assisted inputs · 16 values |
|:--|:--|
| Bar return, high, low and final minute open relative to the window open | Close versus two moving averages, average gap, EMA gap and close versus EMA |
| Returns over 1, 2, 3, 5 and 10 minutes | MACD histogram, centered RSI and stochastic oscillator, true range and z-score |
| Closing and opening spreads, log bid and ask volume | Return RMS, path efficiency and commodity channel index |
| Elapsed time, weekday, time to close | Volume-weighted deviation, directional balance and weighted average deviation |

Changes and spreads use basis points. Indicators are computed solely from the preceding window, including their warm-up. Volume means the provider's reported field. Price normalization is fixed and causal. The JSON coverage manifest preserves the exact order. The serialized little-endian record uses two 32-bit integers followed by 36 binary64 values, 296 bytes per decision. Execution prices and the next mark are held outside the program's feature vector.

## 04 Position accounting

A real output is clipped to the interval from −1 to +1. A value of −0.4 targets short exposure of 40% of current equity. A value of zero closes any open exposure. The trade at a boundary is the **change in units** needed to reach the new target.

```text
mid           = (bid + ask) / 2
target units  = equity before the trade × clipped output / mid
cost per unit = (ask − bid) / 2 + mid × 0.000035
trading cost  = absolute change in units × cost per unit
new equity    = equity − trading cost + target units × (next mid − mid)
```

The additional 0.35 basis points per side are an explicit modeling choice, with 0.10 bp for commission and 0.25 bp for slippage. Neither is a measured broker tariff. Full liquidation at the end of each session incurs another dealing cost. The stress replay doubles both the half spread and the additional allowance. The exposure program stays fixed. Trades count changes in units above 1e-12 and closing fills. Rebalancing can generate small fills.

The strategy holds no overnight position, so it incurs no overnight financing. Fractional units are allowed. The model omits taxes, market impact, lot-size minimums, cash interest, queue position and order rejection. Drawdown uses the equity after each trade charge and interval mark, including the final exit. Intraminute adverse excursions are unobserved.

### Fixed references

* **Cash** earns zero.
* **Hold** buys at the first ask and sells at the last bid, paying the added dealing allowance at both ends. This fully funded price reference includes overnight price changes and excludes dividends and carry. Its market exposure differs from the intraday programs.
* **Trend** holds a full long position following a positive 15-minute bid return. Otherwise it holds cash, under the same intraday cost model.

## 05 Search and selection

[The catalogue](METHODS.md) specifies how each program is constructed. Every successful construction produces a topologically ordered tape of at most 128 instructions. Boolean truth means positive. Division by a value with absolute magnitude at most 1e-10 returns zero. The log operator computes log(1 + |x|). Intermediate values are clipped to ±1,000,000. Lag and EMA start at zero each session. EMA uses an update weight of 0.125.

**Search on A.** The evolving population holds 64 genomes. Subsequent offspring use two tournament-selected parents or fresh initialization with probability 0.10. A tournament first compares Pareto dominance on five objectives. Greater return and better worst calendar-month return are preferred, along with smaller maximum drawdown, lower cumulative trading costs and fewer active instructions. If neither candidate dominates, half of comparisons use the return-based ordering and the remaining half use a fair random draw. Replacement competes against the loser of a tournament.

Each random control continues drawing directly from the same initializer for the full budget. Every MEP chromosome supplies 24 separately scored outputs with shared computation. Its highest-ranked output represents it in parent selection. Every output is eligible for the shortlist. At equal count this allows 100 MEP chromosomes. A duplicate consumes one evaluation. A construction rejected before scoring is counted as an invalid attempt and consumes CPU time. Neither early losses nor apparent convergence stop a search.

**Shortlist on A.** Candidates must have positive net profit, a maximum drawdown of at most 15% and exposure on at least 10% of available sessions. Up to 20 are ranked by higher net return, lower drawdown, smaller reachable program and lower cost in that order. Repeated syntax is screened with MD5 fingerprints. When net return, worst month, drawdown, costs and fill count match exactly, the shortlist retains the simpler candidate. These filters do not prove behavioral uniqueness.

**Choice on B.** The same eligibility thresholds and ordering apply. The selected program, training score, validation score and run counters are sealed. If the shortlist is empty or no candidate passes B, the run holds cash on C. The 15% criterion is a historical selection rule. A strategy may lose more on C. Such losses stay in the results.

The equal-time clock covers generation, execution on A, selection, fingerprints and in-search monitoring. It stops at the first completed construction at or beyond 30 process CPU seconds. File loading, final distinct-count sorting, B selection, C replay and report generation are excluded. Search progress is recorded at 1, 5, 10, 20 and 30 CPU seconds. The time budget rewards implementation efficiency as well as search quality. Absolute timings depend on hardware and concurrent activity.

## 06 Evidence and uncertainty

| Report measure | Interpretation |
|:--|:--|
| Net C | Median compounded session return over the full C window, including cash decisions |
| Positive | Fraction of all 100 runs finishing strictly above cash |
| P10 and P90 | Dispersion between random initializations on a single shared market path |
| Admitted | Fraction of searches selecting a program after B |
| Drawdown | Maximum observed peak-to-trough loss per run |
| Sharpe | Mean daily return divided by sample standard deviation times √252, zero cash rate, only defined cases |
| Stress | Same code and data with doubled dealing costs |
| Discovery | CPU time to the first program eligible on A, conditional on finding one |
| Throughput | Total candidate outputs evaluated per CPU second of search |
| Decision time | CPU nanoseconds per bar over five passes through the selected program, excluding accounting |
| Diversity | Distinct structural fingerprints among evaluated outputs |
| B minus C | Descriptive difference between cumulative returns over unequal periods |

The inference in [report.py](report.py) uses 10,000 paired resamples for **each** circular block length of 5 and 20 sessions. A draw reuses the same sampled days and seed identifiers across arms. Daily returns compound within each sampled seed before the median is computed. A hundred seeds estimate variability in search outcomes on one history. They supply no new market years.

Each budget has 273 contrasts. There are 156 within-track GP pairs, 26 comparisons with matched random generators, 78 against the fixed references and 13 assisted versus raw comparisons. Simultaneous 97.5% intervals use the maximum absolute centered contrast scaled by its bootstrap standard deviation. The two budget reports share a 5% family error allowance. A positive advantage must persist under both block lengths. Degenerate intervals remain unresolved. The approach draws on [Romano and Wolf's work on multiple comparisons](https://statistics.stanford.edu/technical-reports/stepwise-multiple-testing-formalized-data-snooping) and uses a single-step maximum statistic.

A **numerical leader** has the highest median. A uniquely supported leader must also clear every GP rival on that track, its own random baseline, cash, trend and hold under both block lengths. Differences between statistically unresolved methods remain uncertain. Consider downside, success frequency, stress results and computation alongside the primary ranking. No retrospective result establishes future performance.

## 07 Reproduce the experiment

Use a little-endian Linux x86-64 server with GCC, GNU Make, OpenSSL development headers, timezone data, Python 3.12 and NumPy 2.2.6. Run from the repository root with a dedicated work directory. The reference run uses 36 parallel single-process workers. Adjust the worker count to the available resources.

```text
python3 -m venv .venv
.venv/bin/python -m pip install numpy==2.2.6
make
.venv/bin/python -B -u run.py run --workers 36
```

The first invocation fetches both sides of each scheduled day. Respect the data provider's terms and request limits. The runner stops on an incomplete source inventory. It reuses completed selections on restart and rejects a different source or execution manifest. Interrupted searches without a frozen decision restart from the same seed. A time-limited rerun can complete a different number of evaluations.

The time comparison allocates **43 CPU hours and 20 minutes** across 5,200 searches. With 36 workers, the 145 batches take about 73 minutes at full availability. Data collection, the separate count comparison, validation, replay and inference take additional time. The 30-second budget was set before the first search began.

| Artifact inside the work directory | Contents |
|:--|:--|
| `quotes/MD5SUMS`, `coverage.json`, `market.csv` | Input fingerprints, decision definitions and coverage by session |
| `manifest.json`, `status.json` | Protocol identity and coordinator progress |
| `count/`, `time/` | Separate budget reports and all of the following files |
| `selections.md5`, `selection.csv.gz` | Selection inventory and A/B finalist ledger |
| `progress.csv.gz` | Per-run search progress |
| `programs.csv` | Accepted bytecode, output index and dynamic modifier words |
| `results.csv`, `daily.csv` | One record per search and daily C returns |
| `summary.csv`, `intervals.csv`, `report.html` | Aggregate metrics, simultaneous comparisons and illustrated report |

The bytecode fields are opcode, input A, input B, input C and constant, separated by colons. Operand numbers are zero-based node references, except that an INPUT instruction uses its first field after the opcode as the feature index. See [gp.h](gp.h) for the opcode order and [graphs.c](graphs.c) for self-modification words.

[Back to overview](README.md)　 / 　[Explore the 13 search methods](METHODS.md)
