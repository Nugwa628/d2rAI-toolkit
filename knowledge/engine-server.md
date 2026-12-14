# Server loop, map generation and game objects

Selected upstream static research in D2R 3.3 build 93847 (`0x6ab3782c`), with captured behavior identified below. Single-player and the TCP/IP host both run authoritative game logic inside the game process. See the [source and audit](upstream-engine-research.md) for the detailed upstream traces.

## Map generation and room streaming

Both sides generate the map from the seed. The server populates dynamic units and tells the client when they enter view. Upstream matched unit creation order against three captures. Room build and near-room activation precede population. Treat a missing preset, a missing tile and a spawn rejected by population rules as separate diagnoses.

Rooms and levels are built lazily. The upstream trace suggests generation is order-independent for the geometry (medium confidence). Unit creation order can still differ with traversal. Keep server and client map tables and tile assets aligned when testing an edited level.

## Waypoints, collision and movement

- A waypoint is an object with `OperateFn` 23. The chosen waypoint level also needs a correct record and arrival tile. The waypoint panel and its per-act slot limit are covered in [UI layouts](ui-layouts.md#waypoint-panel).
- Collision tests are mover-specific. Line of sight, walking, a missile and a free placement search can use different footprints and masks. A free tile for one operation does not guarantee eligibility for another.
- A level travel issued during another transition can hang the game (upstream observation). Wait for arrival before scripted travel. Upstream also observed that client missiles do not tick in town. Use a non-town area for missile visuals and client hit tests.

## Object functions and quest state

- `PopulateFn`, `InitFn` and `OperateFn` govern different phases of an object. A cloned object can use the same appearance and still differ in placement, rolled state, or click behavior.
- Several special event objects are markers for scripted spawns. See [Endgame events](endgame-events.md) for the gibbet and Summit statues.
- The upstream quest trace distinguishes quest-log status from reward and progress flags. The quest's level-change and kill callbacks decide who receives credit. In the classic 1.14d trace, sequence filters follow the founder and joiners receive separate events. Treat that as a comparison when investigating a D2R-only quest.
- Upstream traced Act V quest placement and callbacks on 93847. The rescue cages are monsters, while the altar and statues are objects. Changing an Act V area's preset layout can remove a required actor while leaving the quest intact.

## Hirelings, inventory and vendors

- Upstream traced resurrection pricing to the hireling's row at its current level. Distinguish the hire list, live stat refresh and the persisted mercenary record when debugging a replacement mercenary.
- D2R reads mercenary equipment rules from the arm item type fields and `canNotUseTwoHandedItems`. Test a both-arms loadout and a weapon swap separately.
- The belt uses slots as `row * 4 + column`. The bottom slot sets the consumable kind for that column. Upstream observed batches of transfers contend for the same free slot. Let the game accept each transfer before issuing the next.
- The client can show an unchanged item or weapon set if a move or swap refused by the host gets no reply (observed in TCP/IP on 93847). Inspect both sides' state. Use the supported item and inventory services where they cover the operation.
