[Study overview](README.md)　 / 　**Method catalogue**　 / 　[Tree operators](trees.c)　 / 　[Graph and linear operators](graphs.c)

# Thirteen ways to discover a trading strategy

What happens when two strategies share a useful idea? A tree can pass a whole rule to its offspring. A graph can reuse the same calculation in several places. A semantic operator can blend both parents' signals, changing the weight with market conditions.

All thirteen methods face the same decision. Given the information available now, **how much exposure should the strategy take next?** The experiment measures how quickly each method discovers a strategy meeting a specified condition. [The protocol](PROTOCOL.md) separates this question from execution speed and historical returns.

| Start with a question | Explore the methods |
|:--|:--|
| Does it help to separate numbers from conditions? | [Tree GP](#01-tree-gp) · [STGP](#02-stgp) |
| How much can one sequence of instructions express? | [LGP](#03-lgp) · [MEP](#04-mep) · [GEP](#05-gep) |
| Can several rules share one calculation? | [CGP](#06-cgp) · [PDGP](#07-pdgp) |
| How does a grammar shape the search? | [GE](#08-ge) · [TAG3P](#09-tag3p) |
| What can a program do with a stack of instructions? | [PushGP](#10-pushgp) |
| What changes when evolution acts on signals, editing instructions or connections? | [GSGP](#11-gsgp) · [Meta-GP](#12-meta-gp) · [SMCGP](#13-smcgp) |

## What the comparison measures

**Each method has its own random control.** Both searches pay for the first 64 valid genomes, maintain a population and run Pareto tournaments to choose two references. The evolutionary arm changes or combines selected parents. The control draws a fresh candidate independently on every attempt. Initialization and the 10% refresh attempts earn no discovery credit in either arm.

**A qualifying child must retain something and improve something.** At least one calculation used by its output must match an operator and its operands in a parent program. A shared input or constant alone is insufficient. This structural check gives evidence of reuse, though identical calculations can arise independently. Both arms require a previously unseen program fingerprint and an improvement of at least 25 basis points in net return minus maximum drawdown over the stronger reference on the same condition.

The [strict quality requirements](PROTOCOL.md#the-first-eligible-program) cover return, drawdown, daily profit factor, Sharpe and exposure. Each applies at ordinary and doubled costs in each historical window. The rerun uses a fresh random stream with the same 40 paired identifiers. The 2026 market history had already been examined, so results remain exploratory.

**Execution speed is a secondary comparison.** The time budget measures outputs per CPU second over 30 seconds. The count budget measures CPU time to score 2,400 outputs. Each ranking uses the median of 40 searches, with raw and assisted inputs reported separately. An implementation can process many candidates quickly yet need more time to find an eligible solution.

**The scope is deliberately specific.** These are C17 implementations adapted to a [shared instruction set](gp.h) with a 128-node ceiling. Some entries differ in their representation, others in how they create offspring. The papers explain the ideas behind each entry. The performance figures apply to the particular choices below.

## 01 Tree GP

**Tree-based genetic programming** · A rule can travel as a single branch.

An expression starts with market inputs and constants at its leaves. Each branch combines earlier values. To change one part of a strategy, the search picks a node and replaces its entire branch. It draws that branch from the other parent with 65% probability and grows a fresh one otherwise. A mutation that would replace the entire tree with a new random expression is rejected.

This implementation uses a single value domain. A comparison can feed a calculation directly. That freedom provides a useful reference for measuring what type constraints change.

[John Koza, *Genetic Programming* (1992)](https://mitpress.mit.edu/9780262527910/genetic-programming/) · [Implementation](trees.c)

## 02 STGP

**Strongly typed genetic programming** · A condition stays a condition.

An expression such as `IF(condition, long_size, short_size)` needs one Boolean and two numbers. STGP enforces those roles while growing and exchanging branches. If the second parent lacks a branch of the required type, the search grows a compatible replacement.

The study uses two types, numeric and Boolean. Prices, returns and constants share the numeric type. A valid expression can still compare quantities with incompatible financial units.

[David Montana, *Strongly Typed Genetic Programming* (1995)](https://gpbib.cs.ucl.ac.uk/gp-html/montana_stgpEC.html) · [Implementation](trees.c)

## 03 LGP

**Linear genetic programming** · Eight registers hold intermediate results.

The chromosome initializes eight registers and executes 24 instructions. Each instruction can read earlier results and write a new value. The final instruction supplies the signal. Before evaluation, the decoder discards instructions that cannot affect that output.

An overwrite can make a long stretch of code inactive. The experiment measures the cost of the remaining calculation using the shared evaluator. The register count and instruction count stay fixed.

[Markus Brameier and Wolfgang Banzhaf, *Linear Genetic Programming* (2007)](https://link.springer.com/book/10.1007/978-0-387-31030-5) · [Implementation](graphs.c)

## 04 MEP

**Multi Expression Programming** · One chromosome offers 24 possible signals.

Every position defines an expression. A later expression can reuse any earlier one. The search can therefore consider both a simple signal and a more elaborate rule built from it in the same pass.

The 24 outputs share a calculation history. They can be highly correlated or even identical. At 2,400 evaluations, MEP scores 100 chromosomes while a single-output method scores 2,400. Both simulate 2,400 accounts. MEP's 64 initial chromosomes consume 1,536 evaluations. That leaves 36 chromosomes, or 864 outputs, before accounting for refresh attempts and duplicate programs.

For each market condition the comparison takes the highest return minus drawdown among all 24 outputs of each parent. A child must improve on the stronger of those two scores. Only the calculations feeding the candidate output can demonstrate retained structure. The [workload counters](PROTOCOL.md#what-counts-as-one-evaluation) show how much of the calculation MEP shares.

[Mihai Oltean, *Multi Expression Programming: An In-Depth Description* (2006)](https://mepx.org/mep2006.pdf) · [Implementation](graphs.c)

## 05 GEP

**Gene Expression Programming** · A fixed string can encode a small or large tree.

The first 12 symbols can hold functions, inputs or constants. The following 25 symbols can only supply inputs or constants. Reading the string in breadth-first order fills the open branches of an expression until the tree is complete.

The decoder ignores any remaining symbols. An edit near the beginning can bring that unused material into play. This entry uses one gene with a maximum of 37 symbols and no separate function for linking multiple genes.

[Cândida Ferreira, *Gene Expression Programming* (2001)](https://www.gene-expression-programming.com/webpapers/GEP.pdf) · [Implementation](graphs.c)

## 06 CGP

**Cartesian genetic programming** · One calculation can serve several branches.

The program occupies a grid of six rows and five columns. Each function can read from earlier columns. A volatility calculation, for instance, could influence both the direction and the size of a position without being computed twice.

The last grid position supplies the output. The decoder keeps only its dependencies. Inactive nodes stay in the chromosome, where a future connection change can make them useful.

[Julian Miller and Peter Thomson, *Cartesian Genetic Programming* (2000)](https://gpbib.pmacs.upenn.edu/gpbib.cs.ucl.ac.uk/gp-html/miller_2000_CGP.html) · [Implementation](graphs.c)

## 07 PDGP

**Parallel distributed genetic programming** · Each layer reads the previous layer.

In this six-row, five-column grid, a wire can carry a result forward unchanged. Crossover picks a node from a donor and transfers the upstream network that produces it. This preserves a group of connected calculations during reproduction.

The layer structure exposes independent computations. The shared evaluator executes them sequentially, so this entry measures the effect of the representation and its operators. It makes no claim about parallel hardware speedups.

[Riccardo Poli, *Evolution of Graph-like Programs with Parallel Distributed Genetic Programming* (1997)](https://gpbib.pmacs.upenn.edu/gpbib.cs.ucl.ac.uk/gp-html/poli_1997_eglpPDGP.html) · [Implementation](graphs.c)

## 08 GE

**Grammatical Evolution** · A sequence of choices builds a rule.

The decoder reads 16-bit integers called codons. Each codon selects an available grammar production or a terminal value. A single early edit can redirect how the decoder interprets every subsequent choice.

The chromosome has 512 codons. The grammar distinguishes conditions from numeric values, limits recursive expansion and reads forward without wrapping. Crossover and mutation operate on the sequence. STGP provides a comparison with direct edits to a typed tree.

[Michael O’Neill and Conor Ryan, *Grammatical Evolution* (2001)](https://www.brinckerhoff.org/tmp/grammatica_evolution_ieee_tec_2001.pdf) · [Implementation](trees.c)

## 09 TAG3P

**Tree-adjunct grammar guided genetic programming** · A new rule can wrap an existing one.

Suppose a branch computes a position size. An auxiliary tree can place that calculation inside a new conditional rule. The original branch fills a designated opening of the same type, called the foot. This operation is known as adjunction.

Three quarters of variation attempts use adjunction, drawing a compatible context from a donor tree or generating one. The remainder use typed substitution. The implementation works directly on expression trees with numeric and Boolean categories.

[N. X. Hoai and colleagues, *Solving the Symbolic Regression Problem with Tree-Adjunct Grammar Guided Genetic Programming* (2002)](https://dynamics.org/Altenberg/UH_ICS/EC_REFS/GP_REFS/IEEE/WCCI2002/7203.pdf) · [Implementation](trees.c)

## 10 PushGP

**Push genetic programming** · Instructions can move other instructions.

The decoder processes 48 instructions using separate stacks for numbers, Booleans, code and pending execution. It can duplicate a value, exchange two items, quote a pending instruction or schedule quoted code for execution.

An instruction with insufficient arguments has no effect. If no numeric output remains, the candidate is invalid. Stack operations take place during decoding. The resulting calculation runs on each bar, which bounds execution and excludes open-ended runtime code generation.

[Lee Spector and Alan Robinson, *Genetic Programming and Autoconstructive Evolution with the Push Programming Language* (2002)](https://gpbib.cs.ucl.ac.uk/gp-html/spector_2002_GPEM.html) · [Implementation](graphs.c)

## 11 GSGP

**Geometric semantic genetic programming** · Offspring can blend the parents' signals.

Crossover generates a third expression, `z`, that sets the weight `w = (1 + tanh(z)) / 2`. The child emits `w × parent₁ + (1 − w) × parent₂`. The weight can change on each bar as market inputs change.

Mutation adds `0.05 × (tanh(u) − tanh(v))` using two freshly generated expressions. Crossover has a 65% probability. Both operators preserve earlier computations, so the shared node ceiling can constrain this method particularly quickly. A bounded signal change can still produce a large change in turnover.

[Alberto Moraglio, Krzysztof Krawiec and Colin Johnson, *Geometric Semantic Genetic Programming* (2012)](https://kar.kent.ac.uk/69663/) · [Implementation](trees.c)

## 12 Meta-GP

**Meta-genetic programming** · The editing instructions evolve alongside the strategy.

Each individual carries a tree and a short program for transforming trees. Parents pass on parts of their editing programs. Variation can change bits, add an instruction or remove one. The resulting program then edits the strategy, for instance by pruning a branch or combining it with a donor expression.

The editing program contains one to six instructions and shares the fate of the strategy it produces. This is a linked form of operator evolution. There is no separate population with an independent score for the editing operators.

[Bruce Edmonds, *Meta-Genetic Programming: Co-evolving the Operators of Variation* (2001)](https://journals.tubitak.gov.tr/elektrik/vol9/iss1/2/) · [Implementation](trees.c)

## 13 SMCGP

**Self-modifying Cartesian genetic programming** · A strategy can rewire itself as the market changes.

A 30-node graph carries two additional modification instructions. Each watches the sign of a node value and chooses between two earlier sources. The rule can update one incoming connection on its assigned node at an interval of one to sixteen steps.

Only the final two nodes can receive these edits. The graph retains its size and its connections always point backward. The inherited rules determine the rewiring during evaluation. Meta-GP, by comparison, edits a child during reproduction.

[Simon Harding, Julian Miller and Wolfgang Banzhaf, *Developments in Cartesian Genetic Programming: Self-Modifying CGP* (2010)](https://link.springer.com/article/10.1007/s10710-010-9114-1) · [Implementation](graphs.c)

---

[Return to the study](README.md) · [Browse all 13 methods](#thirteen-ways-to-discover-a-trading-strategy)
