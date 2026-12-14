# Monster AI, spawn order and bosses

Upstream D2R 3.3 build 93847 research (PE timestamp `0x6ab3782c`). Act I population was checked against recorded spawns and parts of the AI loop against live think logs. Classic and static-only evidence is labeled below. See the [source and audit](upstream-engine-research.md) for the full upstream per-routine reference and unresolved comparisons.

## Spawn order and population

The server populates rooms as needed. Level and room seeds drive map and population decisions, while unit allocation and individual AI routines consume their own streams. The order of room presets, tile-created objects and random population matters when comparing captures. Keep the same game edition, difficulty, seed and traversal order when investigating a divergence.

Superuniques normally spawn once per game. Upstream traced an exception when their `Stacks` flag is set (static 93847). A monster's pack, level, unique modifiers and area eligibility are different steps. Compare `monstats`, `superuniques`, `levels` and the treasure class at the step that diverges. The [registry](d2r-93847-addresses.md#monster-ai-table-build-93847) records the AI table and bound.

## AI parameters and scheduling

`aip1` through `aip8` are routine-specific and difficulty-specific. Moving a monster to another AI row changes how those columns are read. Some routines count thinks instead of frames. Attack and movement modes can change when the next think runs. Check the stock monster's `Skill1`–`Skill8` and `Sk1mode`–`Sk8mode` alongside the AIP settings.

| Routine | Finding | Evidence |
|---|---|---|
| Fallen Shaman | Its resurrect skill uses a monseq name in `Sk1mode`. Preserve the mode/sequence linkage when changing the skill. | Static 93847 |
| Mephisto | Reads aip2 and aip3 for weakest-enemy and closest-player target selection. Upstream found the aip3 branch live in D2R. | Static, 1.14d and 93847 target scan |
| Summoner | The aip6 roll consumes RNG, but the same think's later cast or wander replaces the back-off movement. | Static 1.14d |
| PantherJavelin | aip3 is compared against squared distance. The PantherWoman comparison is in subtiles. | Static classic comparison |
| CatapultSpotter and FetishShaman | The compendium and classic traces disagree on spotter search direction and the shaman's last movement step, respectively. | Open in 93847 |
| Arrow traps | The per-routine research says aip4 is stored but unread. The companion monster notes describe a second delay. | Open |
| Casting monsters (custom map-boss AI) | A cast reads the skill slot's `SkNmode`; an empty slot (skill, mode and level cleared) reads mode 0, which is DT (death), so a boss that casts an empty slot dies the moment it spawns. Skip empty slots in the cast. | Observed 95032, a mod's map-boss AI after its summon skill was cleared |

## Act bosses and corpse use

- Throne Baal casts in S3. That mode needs cast callbacks, so check the skill mode and event timing together when substituting his skills. Chamber Baal uses a separate weighted chooser and tracks whether a living clone already exists. These behaviors were traced statically on 93847 with classic comparison.
- Nihlathak's AI calls quest code on think and searches nearby corpses for his corpse skill. A monster's dead mode alone does not establish that the corpse qualifies for a skill. The [combat notes](combat-formulas.md#skill-and-missile-timing) cover further skill-side distinctions.
- The classic 1.14d table reader treats `monstats2.SizeX` as a signed byte. Values of 128–255 can break distance and leash tests, including Blood Raven's. Keep it in 0–127 for classic-compatible inputs. D2R's binary table reader was not independently checked for this behavior.
