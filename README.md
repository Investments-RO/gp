[![Can evolution find a trading edge?](figures/cover.svg)](https://investments-ro.github.io/gp/)

<p align="center">
  <strong><a href="https://investments-ro.github.io/gp/">Explore the study</a></strong>　 ·　
  <a href="https://investments-ro.github.io/gp/#results">Results &amp; charts</a>　 ·　
  <a href="METHODS.md">13 method profiles</a>　 ·　
  <a href="PROTOCOL.md">Research protocol</a>　 ·　
  <a href="PROTOCOL.md#07-reproduce-the-experiment">Reproduce</a>
</p>

# The trading strategy a search actually picks

Give a computer a market history and 30 seconds to invent a trading strategy. It can try thousands of ideas. **Which one does it trust with the next year?**

We put thirteen families of genetic programming through the same decision. For every evolutionary search, a companion generator draws fresh random programs from the same starting distribution. If evolution adds value, it should show up in the difference between those two outcomes.

> [!IMPORTANT]
> **Publication status.** [The results page](https://investments-ro.github.io/gp/#results) tracks each comparison separately. A report appears only after every search in its group has made a selection, the historical replay has finished and the uncertainty intervals have been calculated. All figures below describe the experimental design.

| **13** methods | **100** paired seeds | **991** scheduled sessions | **10,400** planned searches |
|:--|:--|:--|:--|
| Each has a random control | Every outcome counts | January 2023 to December 2026 | Two input tracks and two budgets |

## 01 What does evolution add?

A generator can look exceptional when someone picks its single best result after seeing the market. Our primary score measures the **median return after costs across 100 independent starts**. A run that finds no eligible strategy holds cash and contributes zero.

[![The three chronological windows for search, selection and historical evaluation](figures/protocol.svg)](PROTOCOL.md#02-the-three-windows)

A program makes one decision every 15 minutes. It can trade short, stay in cash or go long, including fractional exposure. Every decision uses the preceding market window. The strategy closes its position within the session.

| Question | Comparison | What to look for |
|:--|:--|:--|
| Does inheritance help? | Evolution vs. its own random generator | A repeatable advantage after costs |
| Do indicators help? | 16 raw inputs vs. the same inputs plus 16 indicators | Improvement on unseen dates |
| Can good ideas survive friction? | Base costs vs. doubled costs | A positive result after wider costs |
| Does more speed buy better strategies? | Equal evaluation count vs. equal CPU time | How the ranking changes with the budget |
| How bad can a typical failure be? | Median vs. lower-decile returns | Downside hidden by the headline result |

## 02 Two ways to compete

### 12,480,000 strategy evaluations　 /　 Equal count

Each of 5,200 searches receives **2,400 scored outputs**. A single Multi Expression Programming chromosome supplies 24 outputs, so it consumes 24 opportunities. Repeated expressions still consume their share. This comparison measures the return on a fixed number of ideas.

### 30 seconds per search　 /　 Equal time

Every generator receives **30 process CPU seconds per search**. A fast representation can evaluate more ideas. A slower one can spend more effort on each candidate. Progress at 1, 5, 10, 20 and 30 seconds records how discovery unfolds. Raw inputs under this budget form the primary comparison.

[See the results and availability of both comparisons →](https://investments-ro.github.io/gp/#results)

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

The method with the highest median is the numerical leader. To establish a unique advantage, it must clear the other twelve methods on the same track, its matched random generator, cash, a trend rule and passive exposure. The reports display **273 comparisons per budget**, with 10,000 paired bootstrap draws at each of two block lengths.

A lead that disappears under one of the block lengths stays unresolved. All 100 starts share the same historical market. They help estimate search variability, while a future market period is still needed for independent confirmation.

[Read the decision rule and uncertainty analysis →](PROTOCOL.md#06-evidence-and-uncertainty)

## 05 Inside the experiment

| Component | Implementation |
|:--|:--|
| Historical prices | [Dukascopy minute candles](quotes.py) · [Causal features and coverage](features.py) |
| C17 search | [Instruction set](gp.h) · [Trees and grammars](trees.c) · [Graphs, linear programs and stacks](graphs.c) |
| Execution | [Exposure, dealing costs and equity accounting](market.c) |
| Selection | [Pareto tournaments, finalist screening and historical replay](study.c) |
| Reproduction | [Coordinator](run.py) · [Build instructions](PROTOCOL.md#07-reproduce-the-experiment) |
| Evidence | [Bootstrap inference and chart generation](report.py) · [Study dashboard](https://investments-ro.github.io/gp/) |

**Market and limits.** The instrument is Dukascopy USATECH.IDX/USD, which tracks the Nasdaq-100. Its quotes can differ from another broker's US100. We use the [provider's historical data](https://www.dukascopy.com/api/data/get/historical-data-export) through December 14, 2026. Separate bid and ask minute opens approximate dealing prices. We model spread, commission and slippage. Liquidity and intraminute execution remain uncertain. Historical simulations do not establish future returns.

---

**Investments.RO　 /　 Quantitative Research**　 ·　 [Marian Vasile](https://marianvasile.com/)　 ·　 [Explore the study ↗](https://investments-ro.github.io/gp/)
