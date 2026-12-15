[![Genetic programming on Pepperstone NAS100 with 40 paired seeds](figures/cover.svg)](https://investments-ro.github.io/gp/#results)

<p align="center">
  <strong><a href="https://investments-ro.github.io/gp/">Explore the study</a></strong>　 ·　
  <a href="https://investments-ro.github.io/gp/#results">Results &amp; charts</a>　 ·　
  <a href="METHODS.md">13 method profiles</a>　 ·　
  <a href="PROTOCOL.md">Research protocol</a>　 ·　
  <a href="PROTOCOL.md#07-reproduce-the-experiment">Reproduce</a>
</p>

# Which generator gets there first?

Give thirteen generators the same market history and **30 CPU seconds**. Which one finds a qualifying strategy fastest when the market opens lower and volatility is high? Does the same method win in a quiet, rising market?

Every search faces six market conditions. Each has a companion generator drawing fresh random programs from the same starting distribution. If evolution adds value, it should reach a durable result earlier or more often than its random counterpart.

> [!IMPORTANT]
> [**Follow each completed search**](https://investments-ro.github.io/gp/#live) for per-run timings and sortable execution rankings. [**See discovery results by market condition**](https://investments-ro.github.io/gp/#results) for confirmation rates and the comparison with random generation. The [30-second report](https://investments-ro.github.io/gp/time/report.html#discovery) and the [2,400-output report](https://investments-ro.github.io/gp/count/report.html#discovery) open after all 2,080 selections in their respective groups have been replayed and the uncertainty intervals calculated.

| **Pepperstone NAS100** | **40** paired seeds | **2,080** searches per budget | **4,160** searches in total |
|:--|:--|:--|:--|
| Jan 3, 2023 to Dec 11, 2026 | Every outcome counts | 13 methods with matched controls | Two input tracks and two budgets |

We use Pepperstone NAS100 one-minute bid bars timestamped in UTC and align them with New York trading sessions. At each decision, we estimate the ask by adding the most recent positive spread from a completed minute to the opening bid. Tick counts supply the volume inputs.

## 01 What does evolution add?

We time the **first** strategy that clears the historical requirements in each regime. Its choice is frozen. If it also passes in 2026, the clock reading counts. A missing strategy or failed confirmation costs the entire allowance. Lower average cost across six equally weighted regimes and all 40 starts is better.

| Opening direction at 09:45 New York | Low volatility | High volatility |
|:--|:--|:--|
| Falling | Down · low | Down · high |
| Sideways | Flat · low | Flat · high |
| Rising | Up · low | Up · high |

An eligible program earns a positive net return, stays within 15% drawdown and trades on at least 10% of the regime's sessions. It must pass in 2023–24, repeat in 2025 and survive the 2026 replay. Both later periods also require a pass with doubled trading costs. The opening label uses only the first 15 minutes and the preceding twenty valid openings.

[![The three chronological windows on Pepperstone NAS100](figures/protocol.svg)](PROTOCOL.md#02-the-three-windows)

A program makes one decision every 15 minutes. It can trade short, stay in cash or go long, including fractional exposure. Every decision uses the preceding market window. The strategy closes its position within the session.

| Question | Comparison | What to look for |
|:--|:--|:--|
| Does inheritance help? | Evolution vs. its own random generator | A repeatable advantage after costs |
| Do indicators help? | 16 raw inputs vs. the same inputs plus 16 indicators | Improvement on unseen dates |
| Can good ideas survive friction? | Base costs vs. doubled costs | A positive result after higher costs |
| Does more speed buy better strategies? | Equal evaluation count vs. equal CPU time | How the ranking changes with the budget |
| Did evolution find it? | Inherited offspring vs. fresh draws | How often the first confirmed hit came from parents |

## 02 Two ways to compete

### 2,400 outputs per search　 /　 Equal count

The count budget allocates **4,992,000 scored outputs** across 2,080 searches. A single Multi Expression Programming chromosome supplies 24 outputs, so it consumes 24 opportunities. Repeated expressions still consume their share. The count score measures how many ideas a method needs to make a confirmed discovery.

### 30 seconds per search　 /　 Equal time

Every generator receives **30 process CPU seconds per search**, shared across all six conditions. Timing includes the qualification checks. Progress at 1, 5, 10, 20 and 30 seconds records how discovery unfolds. Raw inputs under this budget form the primary comparison. We also report unpenalized discovery times among successes and the number of programs evaluated per second.

[See the two Pepperstone NAS100 reports →](https://investments-ro.github.io/gp/#results)

## 03 Meet the search methods

| Family | Explore | The idea |
|:--|:--|:--|
| Trees | [Tree GP](METHODS.md#01-tree-gp) · [STGP](METHODS.md#02-stgp) | Evolve branches of a decision with or without type constraints. |
| Instructions | [LGP](METHODS.md#03-lgp) · [MEP](METHODS.md#04-mep) · [GEP](METHODS.md#05-gep) | Use registers, multiple expressions or a string that unfolds into a tree. |
| Graphs | [CGP](METHODS.md#06-cgp) · [PDGP](METHODS.md#07-pdgp) | Connect reusable calculations across a grid. |
| Grammars | [GE](METHODS.md#08-ge) · [TAG3P](METHODS.md#09-tag3p) | Generate programs through productions or insert a new branch around an existing rule. |
| Stacks | [PushGP](METHODS.md#10-pushgp) | Evolve a sequence that operates on typed stacks. |
| Behavior | [GSGP](METHODS.md#11-gsgp) | Evolve a signal by blending or perturbing other signals. |
| Adaptation | [Meta-GP](METHODS.md#12-meta-gp) · [SMCGP](METHODS.md#13-smcgp) | Evolve the editing rules or allow a graph to change connections during a session. |

[Read all 13 profiles, implementation choices and primary references →](METHODS.md)

## 04 What would convince us?

The method with the lowest average discovery cost is the numerical leader. To establish an advantage, it must clear the other twelve methods on the same track and its own random generator. The reports examine **1,274 discovery contrasts per budget** with 10,000 paired bootstrap draws. A result found before the first offspring exists is credited to initialization.

All 40 starts use the same NAS100 market history. Those repetitions estimate search variability. Historical confirmation cannot establish future profitability. Separate tables report execution speed, memory, market returns and risk.

[Read the decision rule and uncertainty analysis →](PROTOCOL.md#06-evidence-and-uncertainty)

## 05 Inside the experiment

| Component | Implementation |
|:--|:--|
| Historical prices | [Pepperstone NAS100 inputs](PROTOCOL.md#from-market-observations-to-an-order) · [Causal features and coverage](features.py) |
| C17 search | [Instruction set](gp.h) · [Trees and grammars](trees.c) · [Graphs, linear programs and stacks](graphs.c) |
| Execution | [Exposure, dealing costs and equity accounting](market.c) |
| Discovery | [First-hit clocks and Pareto selection](study.c) · [Regime rankings](discovery.py) |
| Reproduction | [Coordinator](run.py) · [Build instructions](PROTOCOL.md#07-reproduce-the-experiment) |
| Evidence | [Bootstrap inference and chart generation](report.py) · [Study dashboard](https://investments-ro.github.io/gp/) |

**Market and limits.** Both budgets use 15-minute decisions and identical commission, slippage and doubled-cost assumptions. The estimated ask may miss a sudden spread change. Invalid minute windows are excluded. December 31 sessions end at 14:45 New York time because the archive stops early. The replay cannot establish the price available for an actual order.

---

**Investments.RO　 /　 Quantitative Research**　 ·　 [Marian Vasile](https://marianvasile.com/)　 ·　 [Explore the study ↗](https://investments-ro.github.io/gp/)
