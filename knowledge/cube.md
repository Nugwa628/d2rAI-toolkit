# Cube recipe matching and portal outputs

Upstream static research for D2R 3.3 build 93847 (PE timestamp `0x6ab3782c`). See the [source and audit](upstream-engine-research.md). Use [Cube recipe fields](tables.md#cube-recipe-fields) for authoring and the [93847 registry](d2r-93847-addresses.md#cube) for address evidence.

## Recipe matching and consumption

- The first matching row in file order wins. A special output can refuse the transmute after the row matches, so a later recipe cannot serve as a fallback.
- In the upstream classic 1.14d comparison, equal inputs follow the inventory list in order of last placement. Moving an item can change which provides the base for `useitem`. Verify an order-sensitive recipe on the D2R build you ship.
- A successful transmute can consume extra items left in the cube. A special output that refuses the transmute leaves the contents intact. Test these cases separately when changing a recipe.
- Upstream traced op 28 as an exact difficulty match for inputs marked as quest items with `questdiffcheck`. For those items the earlier difficulty's copy cannot stand in for the current one. See the [condition limits](engine-limits.md#cube-conditions-and-portal-outputs) for player vs item checks.

## Red Portal

`Cow Portal` has a fixed destination. The D2R-only `Red Portal,lvl=N,qty=K` selects a fixed level through data. The shipped Colossal Summit row is a precedent for the syntax. Upstream traced the following constraints statically on 93847. The generalized recipe still needs an in-game check.

| Condition | Result |
|---|---|
| Player is in a town of the destination's act | Eligible to open a permanent red portal. The destination needs special tile 11 for the far end. |
| Player is outside town, the destination is in another act, or placement fails | Handler refuses, ordinarily with its error sound. Upstream static reading indicates that a near end can remain if only the far end fails. |
| Positive `qty` and the per-game count has reached it | Silent refusal. A zero limit leaves the count unrestricted. The counter is keyed by a value from the output record. Upstream did not trace how the key is assigned, so independence between rows is unverified. |

See [Endgame events](endgame-events.md) for the distinct Pandemonium outputs. Classic 1.14d Cow King lockout findings in the upstream cube trace remain classic evidence.
