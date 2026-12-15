[Overview](README.md)　 / 　[Method catalogue](METHODS.md)　 / 　**Experimental protocol**

# How quickly can a search find an eligible strategy?

The primary question is how much processor time each implementation needs to find a strategy that meets a specified condition. A fast search can score many candidates and still take a long time to reach that target.

**The primary measure is time to a confirmed first discovery.** Each run has one 30-second allowance shared across six conditions. A failed discovery costs the full allowance. The equal-count comparison measures outputs required to reach the same target. Execution speed and whole-market profitability are secondary.

## 01 Design

| Dimension | Fixed design |
|:--|:--|
| Market | Dukascopy USATECH.IDX/USD, a US 100 Tech Index instrument |
| Sample | January 3, 2023 through December 14, 2026 inclusive |
| Market clock | Scheduled New York equity sessions, including shortened sessions |
| Execution clocks | Process CPU time for ranking and monotonic wall time for elapsed duration |
| Information | Previous 15 complete one-minute bars, session time, program memory |
| Decision | One target exposure every 15 minutes within a session |
| Search families | 13 C17 implementations, each with a matched independent random generator |
| Input tracks | Raw market features and an assisted track that adds 16 technical features |
| Repetition | 100 paired seed identifiers, 0 to 99 |
| Time budget | 30 process CPU seconds per search, lower mean discovery cost is better |
| Count budget | 2,400 scored outputs per search, fewer outputs to discovery is better |
| Searches | 13 methods × 2 input tracks × 2 search modes × 100 seeds = 5,200 per budget, 10,400 total |

**Read each comparison separately.** The raw track is the reference for execution speed. The assisted track adds indicators and has its own tables for each budget. Both tracks use precomputed features, so the timings exclude feature preparation. Each evolutionary method also faces a control that generates fresh programs in the same representation. Their speed difference captures the combined effect of reproduction, population management and the programs these operators produce.

The two budgets use the same generator, seed identifiers and data. A count run and its corresponding time run share their initial search trajectory. They are dependent observations. Neither budget reranks the other.

The engine runs outside any live trading platform. It consumes no trading signals, existing strategy templates, broker positions, fitted regime classifications or teacher model predictions.

## 02 The three windows

| Window | Market history | What the search can do |
|:--|:--|:--|
| A · Discovery | 2023 and 2024 | Generate candidates, simulate them by condition and select parents |
| B · Validation | 2025 | Lock the first A-eligible program passing normal and doubled dealing costs in each regime |
| C · Confirmation | 2026 through December 14 | Replay the frozen first choices for discovery scoring at ordinary and doubled costs |

The coordinator requires 5,200 outcomes and their file fingerprints before the C process starts. The separate whole-market diagnostic uses its own shortlist. Its results cannot replace a failed discovery.

Each window starts flat with wealth 1. Session memory resets before each trading day. Within the day, a stateful instruction may depend on earlier decisions. Genetic parent and replacement choices use A only. SMCGP rewiring on B and C follows the previously frozen program. Once a regime has a hit, validation stops for that regime. This saves CPU time for the rest of the common search. No validation score is a fitness input.

### Six opening conditions

At 09:45 New York time the opening move is the basis-point change from the first bid open to the last bid close in the preceding 15 minutes. Let R be the root mean square of the 14 successive one-minute close returns in basis points. The direction is up above +0.5 × √15 × R, down below −0.5 × √15 × R and sideways otherwise. High volatility means R strictly exceeds the median R of the preceding 20 valid openings. Otherwise volatility is low. The reference window rolls across years using earlier observations only.

Every eligible session keeps its opening label throughout the day. The first 20 valid openings and days with an invalid opening window have no regime. Those days contribute only to the whole-market diagnostic if they have valid decision rows. Separate accounts compound the returns on each condition's sessions and hold cash otherwise. Labels are used to measure performance and select parents. They are never supplied as hindsight market inputs.

### The first eligible program

Every attempt rotates the tournament objective across the six regimes with the starting offset set by the seed. All successful constructions are evaluated on A across every regime. For each unresolved condition the discovery rule requires positive net return, maximum drawdown of at most 15% and exposure in at least 10% of that condition's sessions. The program must pass all three criteria on A and again on B under both normal and doubled dealing costs.

The first successful candidate is permanent. MEP's batch is scored together and ties are resolved by ascending gene index. The elapsed CPU time and cumulative number of evaluated outputs are recorded after both validation passes. Candidates completing validation after the 30-second limit cannot claim a timed hit. Each regime's first program must then pass the same criteria on C at both cost levels. A later program can never rescue an earlier failed choice. Multiple validations on B create selection pressure. C remains sealed to that search.

B is a selection sample. Performance on B is susceptible to selection bias, as discussed by [Cawley and Talbot](https://jmlr.org/papers/v11/cawley10a.html). These years are historical and have been used in other research. A separate forward period is necessary before claiming verified future performance.

## 03 The workload

### What the clocks include

Each search runs in its own process. The CPU clock uses `CLOCK_PROCESS_CPUTIME_ID`. It charges processor time consumed by the process, including system calls. A second reading from `CLOCK_MONOTONIC` measures elapsed wall time, including periods when the worker waited for the processor. The two clocks answer different questions on a shared server.

The measured loop generates candidates, checks the tape, simulates A, records fingerprints, screens eligible discoveries on B, maintains the whole-market shortlist and updates the population for evolutionary runs. Intermediate progress recording also consumes time. Loading files, sorting the final ledger, picking the separate whole-market finalist on B, replaying C and reporting fall outside the timed loop. The node and account-step counters measure A workloads only.

The time budget ends at the first completed attempt reaching 30 CPU seconds. A candidate already in progress finishes its simulation. Throughput uses the **observed** CPU duration, including that final attempt. The count budget ends after exactly 2,400 scores. Invalid attempts use time but contribute no scores. A repeated expression still consumes a score. The progress log records the 1, 5, 10, 20 and 30 CPU-second milestones for timed searches.

### What counts as one evaluation

One evaluation scores one output over **all decisions on A**. A single bar, a single simulated trade and a generated chromosome are different units of work.

| Work on the count budget | Single-output method | MEP |
|:--|--:|--:|
| Scored outputs per valid chromosome | 1 | 24 |
| Valid chromosomes | 2,400 | 100 |
| Full account histories scored | 2,400 | 2,400 |
| Instruction tape executions per market decision across the search | 2,400 | 100 |

MEP shares the calculation of intermediate values across its 24 outputs. Each output still maintains its own simulated account. The benchmark credits that sharing. The workload counter sums the number of executed tape nodes across all decisions and valid chromosomes, counting each shared calculation once. It measures operations in the interpreter. It cannot equate the cost of a comparison with that of a transcendental function or account for all work performed by the processor.

### From market observations to an order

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

### Supplementary whole-market diagnostic

On A, retain up to twenty profitable programs with drawdown at most 15% and exposure on at least 10% of sessions. Rank by net return, then lower drawdown, smaller size and lower cumulative cost. Collapse duplicate syntax and exact matches on net return, drawdown, costs, fill count and worst month, preferring the simpler expression.

**Choice on B.** The same eligibility thresholds and ordering apply. The selected program, training score, validation score and run counters are sealed. If the shortlist is empty or no candidate passes B, the run holds cash on C. The 15% criterion is a historical selection rule. A strategy may lose more on C. Such losses stay in the results.

## 06 Evidence and uncertainty

### Primary comparison of discovery

For each regime a confirmed first hit costs the elapsed CPU time until validation passed. A missing hit or failed confirmation costs 30 seconds. At fixed count, the corresponding values are scored outputs consumed through the hit or 2,400 on failure. We take the mean across six conditions within a seed, then the mean across 100 seeds. We also report the success fraction and conditional median time separately. A short time conditional on occasional success can coexist with a poor overall score.

The primary table is the raw track under equal CPU time. [Discovery inference](discovery.py) resamples the 100 paired seeds 10,000 times, preserving all six outcomes together. Within each budget the maximum absolute standardized contrast yields simultaneous 97.5% intervals over 2 tracks × 7 scopes (six regimes plus pooled) × 91 comparisons (78 GP pairs and 13 matched controls). A positive interval means the first method saves time or evaluations. A supported overall winner must clear all 12 competitors and its matched random generator. An unresolved comparison leaves a numerical ranking only.

The inherited column measures the fraction of all run-condition pairs confirmed through a program constructed from parents. A random initial draw, including one in a GP run, can win the race before evolution starts. Matched random controls help distinguish this initialization effect from improvements due to reproduction. The discovery, execution and return interval families have separate error allowances. Only discovery is the primary inference.

### Secondary comparison of execution speed

| Budget | Per-seed measurement | Ranking across 100 seeds |
|:--|:--|:--|
| Time | Scored outputs divided by actual process CPU seconds | Highest median throughput |
| Count | Actual process CPU seconds to score 2,400 outputs | Lowest median CPU time |

The median gives each search the same weight. The 10th and 90th percentiles describe observed variation across seeds. They answer a different question from the confidence interval for a difference between two methods.

### Measuring the gap

The speed comparison has **182 simultaneous contrasts per budget**. Within each input track there are 78 pairs of evolutionary methods and 13 comparisons of an evolutionary method with its own random generator. Cash, Hold and Trend have no search loop, so they play no role in this ranking. A positive gap favors the first method. At equal time the gap measures additional outputs per CPU second. At equal count it measures CPU seconds saved, calculated as the second median duration minus the first.

1. [The reporting code](report.py) draws 100 seed identifiers with replacement, reusing the same draw across every method, mode and input track in that budget. It repeats this procedure 10,000 times. Market sessions stay fixed.
2. Each draw recomputes the median for every group and each difference of medians. The point estimate uses the original 100 seeds.
3. Each difference is centered on its point estimate and scaled by its bootstrap standard deviation. The largest absolute standardized difference across the 182 contrasts supplies one maximum per draw.
4. The 97.5th percentile of these maxima supplies a common critical value. Multiplying it by the standard deviation of each contrast gives that interval's half-width. A degenerate comparison cannot establish a lead.

The resulting intervals are simultaneous at **97.5% per budget**. Allocating 2.5% error probability to each budget gives a combined 5% allowance without assuming independent budgets. This single-step maximum statistic accounts for the fact that the fastest observed method was selected from many comparisons. See [Romano and Wolf on multiple comparisons](https://statistics.stanford.edu/technical-reports/stepwise-multiple-testing-formalized-data-snooping).

The fastest median identifies the numerical leader. To establish a unique speed lead among the 13 evolutionary methods, the corresponding simultaneous intervals must favor that method over all 12 competitors on the same track. Its gap to matched random search answers a separate question about the cost of evolution. Where the intervals span zero, the data leave the ordering unresolved.

### Interpreting execution cost

| Measure | Interpretation |
|:--|:--|
| Output count | Number of full strategy histories scored on A, including repeated expressions |
| Invalid attempts | Constructions rejected before scoring, divided by all construction attempts for a rate |
| Distinct outputs | Number of distinct structural fingerprints. SMCGP fingerprints include its modification rules. Distinct structures may still emit identical trades. |
| Program instructions | Sum of tape length × A decision rows over valid chromosomes. MEP shares the tape across 24 accounts. |
| Account steps | Scored output count × A decision rows, including idle positions |
| Wall time | Elapsed duration of the search loop on a monotonic clock |
| Peak resident memory | Linux process high-water mark, sampled with `getrusage(RUSAGE_SELF)` immediately after search, before fingerprint sorting and B selection |
| Decision latency | CPU nanoseconds per decision over five passes through the selected program on C, excluding account calculations and conditional on selection |

Peak RSS includes the process and resident inputs up to that point. CPU time excludes time descheduled but remains sensitive to clock frequency, cache contention, CPU model and compiler choices. The intervals quantify variation across paired searches on the observed machine and workload. They cannot establish a universal speed ordering across processors.

### Historical diagnostics

The supplementary results retain selection frequency, time to the first eligible program on A, net returns on C, positive-run frequency, maximum drawdown, fill count and the doubled-cost replay. A rejected search records a cash outcome. A daily Sharpe ratio uses the sample standard deviation, a zero cash rate and a factor of √252 when the denominator is positive. Comparisons of cumulative B and C returns span different dates and durations.

An implementation can score many repeated programs rapidly. Reading throughput alongside diversity and workload makes this trade-off visible. The financial diagnostics describe this particular simulation. No profit threshold, market return or trading reference determines an execution winner.

## 07 Reproduce the experiment

Use a little-endian Linux x86-64 server with GCC, GNU Make, OpenSSL development headers, timezone data, Python 3.12 and NumPy 2.2.6. Run from the repository root with a dedicated work directory. The reference run uses 36 parallel single-process workers. Adjust the worker count to the available resources.

```text
python3 -m venv .venv
.venv/bin/python -m pip install numpy==2.2.6
make
.venv/bin/python -B -u run.py run --workers 36
```

The first invocation fetches both sides of each scheduled day. Respect the data provider's terms and request limits. The runner stops on an incomplete source inventory. It reuses completed selections on restart and rejects a different source or execution manifest. Interrupted searches without a frozen decision restart from the same seed. A time-limited rerun can complete a different number of evaluations.

The time comparison allocates **43 CPU hours and 20 minutes** across 5,200 searches before the final attempt overruns. With 36 workers this takes about 73 minutes at full availability. The count comparison evaluates **12,480,000 outputs** across its 5,200 searches. Data collection, B selection, C replay and inference take additional time.

| Artifact inside the work directory | Contents |
|:--|:--|
| `quotes/MD5SUMS`, `coverage.json`, `market.csv` | Input fingerprints, decision definitions and coverage by session |
| `manifest.json`, `status.json` | Protocol identity and coordinator progress |
| `count/`, `time/` | Separate budget reports and all of the following files |
| `selections.md5`, `selection.csv.gz` | Selection inventory and A/B finalist ledger |
| `progress.csv.gz` | Per-run search progress |
| `programs.csv` | Accepted bytecode, output index and dynamic modifier words |
| `results.csv`, `daily.csv` | Execution counters and diagnostics per search, plus daily C returns |
| `discovery.csv`, `discovery-summary.csv`, `discovery-intervals.csv` | First hits, costs, confirmations and paired uncertainty by condition |
| `summary.csv`, `report.html` | Execution summaries and matched speed intervals in the CSV, all 182 speed comparisons in the report |
| `intervals.csv` | Supplementary historical return comparisons |

The bytecode fields are opcode, input A, input B, input C and constant, separated by colons. Operand numbers are zero-based node references, except that an INPUT instruction uses its first field after the opcode as the feature index. See [gp.h](gp.h) for the opcode order and [graphs.c](graphs.c) for self-modification words.

[Back to overview](README.md)　 / 　[Explore the 13 search methods](METHODS.md)
