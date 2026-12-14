# Endgame events and Uber Ancients

Upstream static reading of D2R 3.3 build 93847 (`0x6ab3782c`). See [source and audit](upstream-engine-research.md). This describes server behavior. Test the exact difficulty and recipe in a new game when changing event data.

## Pandemonium portals and Uber Tristram

- Keys and organs come from monster drops. In addition to row difficulty conditions, the Pandemonium output checks for Hell and Harrogath. It selects among the three mini levels, records which opened this game, and keeps the fourth key set when all three are used. The finale output targets level 136.
- Mini-level boss placement is event code. Upstream found that the Uber Duriel branch uses room-origin coordinates even though it reads the marker coordinates. Replacing a marker alone may have no effect.
- Uber Tristram uses Cain's gibbet as a spawn marker and skips the normal room monster-preset pass. The three bosses are created when the marker is seen. Preserve the marker when replacing the map.
- The Uber bosses use dedicated AI rows and summon their reinforcements during their fight. A monster row's minion columns do not describe the whole encounter.

## Colossal Summit and Uber Ancients

- The shipped `ua1`–`ua5` recipe uses op 28, minimum difficulty 2 and `Red Portal,lvl=137,qty=1`. The town, act and placement constraints are described in [Cube Red Portal](cube.md#red-portal).
- Altar activation and statue animation drive the transition to live Ancients. The event tracks the altar, statues and living monsters in shared per-game state. A missing statue stops the altar's operate path.
- The stock Ancients' behavior and their Uber counterparts are separate. The Summit routines vary with life thresholds and how many Ancients survive. Treat the spirits and event reset as part of the encounter when modifying deaths or join behavior.
