---
name: d2r-in-game-testing
description: Run and report Diablo II Resurrected checks in a game slot. Use before any slot operation, when a change needs in-game proof, or before handing a check to the owner.
---

# Check a change in the real game

1. Run targeted build and offline checks first. Reserve full suites for milestones. Follow [slot commands](../../../docs/testing.md#slot-commands-for-a-lane) and project instructions. Use [the check brief](../../../templates/game-check-prompt.md).
2. Set the lane environment. Make one lock attempt (`--wait 0`) on a permitted named slot, never slot 1. If busy, route `ready-for-agent` with steps. Keep the lock through cleanup. Use background harness input only. Leave the owner's game and saves untouched.
3. Verify ownership before install or stop. With the game closed, back up the slot's mod by [renaming it in place](../../../docs/testing.md#back-up-a-slots-mod-by-renaming-it); if a rename fails, stop and report what is where. Install and verify the slot savepath. For player-facing changes use [release install and restore](../../../docs/testing.md#test-what-players-get). If needed follow [DS1 pinning](../../../docs/testing.md#pin-a-ds1-variant).
4. Use the slot's level 99 Reign of the Warlock character on Hell. See the testing guide's test-character section if absent. Scan startup logs with all plugins. Use console before clicks and check the cursor before inventory clicks. God mode one-shots targets. Use test commands for boss life. See [practical hazards](../../../docs/testing.md#practical-hazards) for cheats, misleading acknowledgements, exact life, clipboard-safe `copylog` and spawning items. Use the [missile sweep](../../../docs/missile-audit.md#live-sweep) for HD-only drawing failures.
5. Keep screenshots, logs and saves outside Git. Stop only your PIDs and remove lane overrides. Follow [project closeout](../../../docs/testing.md#close-out-a-test-build) for retention or restore. Confirm unlock and report evidence and pass/fail/skip counts. For inaccessible input, player judgement, owner-game checks or five minutes without progress, follow [handoff](../../../docs/testing.md#who-runs-the-check).

## Driving the slot

- Batch predictable actions in one call. For example, run `game_ctl --slot 2 key i` and on success `game_ctl --slot 2 shot inventory` together. Inspect the shot before choosing an item.
- Set the provider's wait above the expected runtime. Allow 30 seconds for action chains and 180 for startup. Wait on any returned session.
- Skip shell sleeps beside driver commands. Use `wait_for` or `wait_log` for conditions.
