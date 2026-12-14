# HD UI layouts

D2R's HD UI is data: `data/global/ui/layouts/*hd.json` (classic UI: the same names without `hd`). A mod overrides a
layout by shipping the same file. **Patch D2R's own file** (read it from CASC, change the widgets you need, write
it whole) rather than writing a new one: the panel code looks widgets up by name.

## File format

- JSON with comments (`//`) and trailing commas: edit as text (or a lenient parser), don't round-trip through a
  strict JSON library unless it keeps comments.
- Root: `{ "type": "<PanelClass>", "name": "<LayoutName>", "fields": {...}, "children": [ widgets ] }`. The panel
  class (e.g. `PlayerInventoryPanel`, `BankPanel`, `HoradricCubePanel`, `SkillsTreePanel`) is code; the file only
  places its widgets.
- `"basedOn": "<Other>HD.json"` inherits another layout; children listed again with the same name override or
  extend it (e.g. `bankexpansionlayouthd.json` is based on `BankOriginalLayoutHD.json`,
  `playerinventoryexpansionlayouthd.json` on `PlayerInventoryOriginalLayoutHD.json`).
- Each widget: `{ "type": "...", "name": "...", "fields": {...}, "children": [...] }`. Coordinates are relative to
  the parent; children draw in order.
- `$Name` values are variables from `_profilehd.json` (and `_profilelv.json`, `_profileasian.json` for other
  profiles): e.g. `$ItemCellSize` = `{ "x": 98, "y": 98 }`, `$LeftPanelRect` = `{ x 236, y -651, 1162 x 1507 }`,
  `$RightPanelRect` = `{ x -1394, y -651, 1162 x 1507 }`, `$PanelClickCatcherRect` = 1162 x 1507. Text `@key` is a
  string key.
- `rect`: `{ "x", "y" [, "width", "height"] [, "scale"] }`. `"scale"` scales the widget and its contents.
- Panels are 1162 x 1507 HD pixels.

Common widget types: `ImageWidget` (`filename`, `frame`), `ButtonWidget` (`filename`, `hoveredFrame`,
`onClickMessage`, `tooltipString`), `TextBoxWidget` (`text`, `style`), `TabWidget` (`activationRect`,
`onClickMessage`), `TabBarWidget`, `InventoryGridWidget`, `InventorySlotWidget`, `AdvancedStashSlotWidget`,
`AnimatedImageWidget`, `ClickCatcherWidget`, `FocusableWidget` (tooltips), `ToggleButtonWidget`, plain `Widget`
(container).

## Grids

```json
{ "type": "InventoryGridWidget", "name": "grid",
  "fields": { "rect": { "x": 93, "y": 897 }, "cellCount": { "x": 10, "y": 4 }, "cellSize": "$ItemCellSize",
              "gemSocketFilename": "PANEL\\gemsocket" } }
```

- `cellCount` must equal inventory.txt `gridX`/`gridY` for that page (set **every** matching inventory.txt row:
  two rows per page). Personal stash, inventory and cube save positions in 4 bits (16 × 16).
- **Items draw at 98 px per cell whatever `cellSize` says.** Shrinking `cellSize` to fit a larger grid makes items
  overlap. To fit a bigger grid: keep `cellSize` `{ "x": 98, "y": 92 }` (or 98 x 98) and give the grid's `rect` a
  `"scale"` so the whole widget shrinks. The drawn cell is `98 * scale` px: a 12 x 12 grid in the space of
  the vanilla 10 x 10 one needs a scale of at most 10/12 = **0.83** (the showcase example uses 0.8).
- **Equipment slots** (`InventorySlotWidget`, names `slot_head`, `slot_neck`, `slot_torso`, `slot_right_arm`,
  `slot_left_arm`, `slot_right_hand`, `slot_left_hand`, `slot_belt`, `slot_feet`, `slot_gloves`; field `location`):
  keep D2R's native `width`/`height`, add the **same `scale`** as the grid, and centre the scaled box on the
  slot's place in your art: `x = (left + right - width*scale) / 2`.
- D2R's slot sizes (cells of 98): head, gloves, feet 196 x 196; neck and both ring slots (`slot_right_hand`,
  `slot_left_hand`) 98 x 98; torso 196 x 294; weapon arms 196 x 392; belt 196 x 98.

## Panel backgrounds

`"filename": "PANEL\\x\\y"` resolves to `data/hd/global/ui/panel/x/y.sprite` (+ `.lowend.sprite`). Replace a
panel by shipping your sprite under a new folder (e.g. `panel/mymod/inventory.sprite`) and changing the layout's
`filename` to `PANEL\\mymod\\inventory`. The stash lists its backgrounds per tab in the panel's
`backgroundFile` array (personal, shared, gems, materials, runes).

## Measuring positions

1. Draw or take the panel art at 1162 x 1507 (from classic 512 x 704 art: x 2.2695, y 2.1406).
2. Read pixel positions of grid corners and slots off the art; HD position = art position (relative to the
   panel's top-left).
3. Grid `rect.x/y` = top-left of the first cell; with a `scale`, the drawn cell is `98 * scale` wide.
4. Iterate from in-game screenshots: a few pixels off is normal on the first pass.

For widget discovery run `python -m modkit widgets bankexpansionlayouthd.json`. To inspect art, run
`python -m modkit fetch --set hd-ui`, then `python -m modkit sprite2png <cached .sprite> out.png`.
Use `layouts.scaled()` when the source art uses another size. For patch ops use the
[UI operations](modkit-ops.md#ui) and the [showcase](../examples/showcase/) stash example.

## Main layout files (93847 baseline)

| File | Purpose / key widgets |
|---|---|
| `playerinventoryoriginallayouthd.json` | Inventory (Classic/LoD look): `background` (`PANEL\\Inventory\\Classic_Background`), `grid`, `slot_*`, `gold_amount` (+ `gold_amount_tooltip`), `gold_button`, `close` |
| `playerinventoryexpansionlayouthd.json` | Inventory with weapon swap (based on the original): `PANEL\\Inventory\\Background`, swap tabs `background_right_arm(_selected)`, `background_left_arm(_selected)`, `text_i_left`/`text_ii_left`/`text_i_right`/`text_ii_right`, `weaponswap_right_arm`/`weaponswap_left_arm` |
| `bankoriginallayouthd.json` | Classic stash |
| `bankexpansionlayouthd.json` | Expansion stash (based on bankoriginal): `TabBarWidget` **`BankTabs`** (5 tabs: personal, shared, gems, materials, runes), `basicstash_container` with `grid` (10 x 10), `gold_amount`, `gold_withdraw`, `SharedStashTabContainer` -> `StashNavigation` (`StashLeftArrow`, `CurrentSharedStashText`, `StashRightArrow`), `PreviousSeasonToggleDisplay`, `advancedstash_gems` / `advancedstash_materials` / runes (`AdvancedStashSlotWidget` per item code) |
| `horadriccubelayouthd.json` | Cube: `background` (`PANEL\\Horadric_Cube\\HoradricCube_BG`), `grid` (3 x 4), `convert` (transmute button), `flourish` (animation drawn over the grid area: move it off screen, e.g. x/y -5000, if your grid sits there), `close` |
| `skillstreepanelhd.json` | Skill tree: fields `skillRow` (6 y values), `skillColumn` (3 x values), `skillButtonFile` / `skillBackgroundFile` / `textTab0-2` (one entry per class, 8 classes incl. Warlock); widgets `Tab0-2` (`TabWidget`, `activationRect`, `onClickMessage` `SkillsTreePanelMessage:ActivateTab:<n>`, child `Background` frame), `TextTab0-2`, `Title`, `SkillCounter`, `Cancel` |
| `skillselecthd.json` | Skill picker (hotbar left/right skill menu) |
| `tradelayouthd.json` | Player trade window (two grids) |
| `vendorpanellayouthd.json` | NPC shop |
| `hirelinginventorypanelhd.json` | Mercenary equipment |
| `characterstatspanelhd.json`, `advancedstatspanelhd.json` | Character sheet and the advanced stats panel |
| `hudpanelhd.json` | In-game HUD: orbs, belt, skill buttons, run/walk, menus |
| `globaldatahd.json` | Shared definitions (styles, colours) used by other layouts |
| `_profilehd.json` (+ `_profilelv.json`, `_profileasian.json`) | Variables (`$...`) for HD / low-vision / Asian profiles |
| `questlog*`, `waypointspanel*`, `partypanelhd.json`, `npcdialogpanelhd.json`, `automaphd.json`, `minimenupanelhd.json`, `tooltipspanelhd.json` | Other in-game panels |
| `mainmenupanelhd.json`, `characterselectpanelhd.json`, `charactercreatepanelhd.json`, `creategamepanelhd.json` | Front end |
| `controller/*.json` | Controller UI (same names, `basedOn` the PC layout, adds focus navigation `up`/`down`/`left`/`right` by widget **name** and `defaultWidget`); `controller/console/` and `controller/pc/` hold variants, plus `paladinaurapanelhd.json`, `emotewheelpanelhd.json`, `controlleroverlayhd.json` |

When you rename, move or resize widgets, apply the same change to the controller layout of that panel (it
references widgets by name).

## Tab bars

`TabBarWidget` (stash `BankTabs`): one row of `tabCount` tabs, each `tabSize` (195 x 72 in the stash) apart by
`tabPadding`; `filename` (tab sprite with inactive/active/disabled frames per tab), `textStrings` per tab,
`onSwitchTabMessage`. Move the whole bar with its `rect`; it does not wrap.

For the separate skill tree widgets see [Skill tree tabs](#skill-tree-tabs).

## Skill tree tabs

In `skillstreepanelhd.json`, `skilldesc` SkillPage/Row/Column select tab and icon positions. The background
sprites are `data/hd/global/ui/spells/skill_trees/<xx>skilltree.sprite`.

Eight `TabWidget`s in one row (`ActivateTab:0` through `ActivateTab:7`), with their own `TextBoxWidget`
labels, were confirmed in HD. Stock titles stop at `textTab0-2`. Use separate labels or draw titles in the
art. Move the stock per-tab `Background` frames off screen because they assume three tabs. Keep the stock
`TextTab0-2` widgets off screen in case the code looks them up. More than eight tabs or using `SkillPage`
above 3 remains unverified. Check each tab in game.

On build 93847 the stock button builder processes SkillPage 3, 2 and 1 in reverse order into Tab0, Tab1
and Tab2. Its tab setter clamps at 3, which selects the controller's item-skills tab. Extra TabWidgets
can render, but populating additional native skill pages needs changes to the page loop and tab selection.
Upstream traced this statically and observed extended pages in one port. See the [audit](upstream-engine-research.md).

## Waypoint panel

The upstream 93847 trace shows one waypoint tab per actinfo row and a native button table of nine entries
per tab. This panel limit is independent of the waypoint record. Adding layout room alone cannot make the
stock filler produce a tenth button. In one upstream port a native extension produced extra buttons.
See [registry evidence](d2r-93847-addresses.md#host-save-and-client-ui-research-build-93847) and
[SDK coverage](sdk-gaps.md#lifecycle-transactions-and-interfaces) before considering a hook.

The panel code itself (build 93847, `0x14c4520`) only builds **SkillPage 1-3**, and in reverse: `Tab0` holds
SkillPage 3, `Tab1` page 2, `Tab2` page 1; each skill becomes `SkillButton<page> <col>,<row>` under that tab's
`SkillButtonContainer`. The tab setter (`SkillsTreePanelMessage:ActivateTab:<n>`) clamps to 0..3, and 3 is the
controller's item-skills tab. Extra tab widgets therefore show nothing unless a plugin widens the page loop and
the clamp ([engine-limits.md](engine-limits.md)).

## Waypoint panel

`waypointspanelhd.json` (`WaypointsPanel`): one tab per actinfo.txt row, **9 level slots per tab**. The buttons are
made at run time from the layout's `UnselectableButtonTemplate` as `Act<tab>_Button<i>`, one per entry of the
current tab's button table, at y = index x the layout's `buttonOffset` (default 123) + 264. The waypoint record
itself holds 112 numbers per difficulty (levels.txt `Waypoint`).
More than 9 waypoints in one act needs a plugin (build 93847): hook the tab fill `0x1ea9b0`, build a longer
`{level, other}` table in memory within +-2 GB of the image, point the three `lea reg, [rip+disp32]` readers
(`0x1ea198`, `0x1ec05a`, `0x1ec582`) at it and set the count dword `0x2a969d4` (done in game in one port; a tab
then shows more than 9 buttons, so give the layout room).

| What | Value (build 93847) | Confidence |
|-|-|-|
| Tabs II-V enabled | by the client's quest records 7, 15, 23 and 26 (bit 0 each); setting them enabled the tabs in a test | observed |
| Panel opens | when the server sends the waypoint record (message `0x63`), as on touching a waypoint ([network-messages.md](network-messages.md)) | observed |
| Act ranges | from the actinfo rows; take them from there in a plugin too ([plugin-techniques.md](plugin-techniques.md)) | high |

## Panel messages and plugin panels

- Layout buttons can send the stock `PanelManager` messages in `onClickMessage`:
  `PanelManager:OpenPanel:<root name>`, `PanelManager:ClosePanel:<root name>`, `PanelManager:TogglePanel:<root name>`
  (for example the stash root `BankExpansionLayout`). These work for plugin panels too (observed).
- A custom message target in a layout never reaches a plugin's UI message listener (observed): drive plugin
  panels with the `PanelManager` messages and handle state in the plugin.
- Plugin panels (PluginSDK PanelService) can share the left panel slot with a stock panel and close with Esc;
  open them only from the UI thread.
- The SDK's overlay drawing has lines, rectangles and text, no sprites: an icon bar drawn by a plugin has to be
  rectangles (or text) unless you place widgets in a layout.
- An extra page for a stock panel works as a plugin panel in the same slot plus a small page strip on both (for
  example "1 / 2" with arrows) whose arrows send `PanelManager:TogglePanel` / `ClosePanel` for the stock root and the
  plugin root (done for a second personal stash page over `BankExpansionLayout`; observed). Hide the strip when the
  plugin part is off.
- Size and place plugin overlays in units of the window height, measured from the screen centre and bottom like the
  HD HUD, so they stay in place at every resolution and aspect ratio; snap rectangles to whole pixels.
- Buff bars, belt refill and other HUD helpers: [plugin-techniques.md](plugin-techniques.md).

## Gold widgets

Inventory: `gold_button` (drop gold, `PANEL\\GoldButton`), `gold_amount` (`$StyleGoldAmount`) with a
`gold_amount_tooltip` child. Stash: `gold_withdraw` and `gold_amount` inside `basicstash_container`. They can be
moved anywhere on the panel with their `rect`.

## Checklist for a resized grid

1. inventory.txt `gridX`/`gridY` on every row of that page (both resolutions).
2. Layout `cellCount`, `cellSize` 98 x 92 (or 98), `rect.scale` so the grid fits.
3. Slots: native size, same scale, centred.
4. Panel sprite with matching art (1162 x 1507 + lowend).
5. Controller layout for the same panel.
6. Back up saves: a smaller grid later can strand items.
