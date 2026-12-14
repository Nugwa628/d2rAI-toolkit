# Compare native monster donors

Run the donor advisor against a local D2R data extract before settling on a skeleton. The command prints a JSON report in
candidate order and returns the same success status whether a candidate covers every requirement or has gaps.

```powershell
python -m assetkit.monster3d donor_advisor --root <extracted-data-dir> --chain wing=2 diablo megademon1
```

Pass a local `monster.json` with `--requirements` to check its `modes`, `hd_clips`, `skills`, `aliases` and
`legacy.wclass`. Use repeatable `--chain role=count` arguments for the anatomy the concept needs. Roles include
`axial`, `arm`, `leg`, `wing` and `tail`. Each comparison treats that candidate as the brief's base donor.
Explicit clip sources and `native.chains` retain their own donors. Chain selectors can name a role (`wing`) or a role
and side (`wing_L`). The report checks source clip names and matching chains.
Motion, timing and fit still need review on the assembled rig.

- **Rig.** Review the classified roles, chain IDs and unweighted extra bones. With chain counts supplied, surplus counts
  show how many chains could be spared and list the eligible IDs without assigning them. Joint bounds and each chain's
  root-to-farthest-joint distance divided by the bind rig's height describe proportions in bind space. Extra rigs and
  extreme joints can influence these measurements. The brief's `rig_ignore` applies to the candidates' classification.
- **Clips and states.** Native clips include duration and viewer decodability. States list their weapon bindings, mode,
  skill index and step. Unbound clips and empty sequence states are visible separately from slots the brief could reuse.
  A mode or HD-only action without a matching native name can use a spare slot. The count reserves mode and HD-only
  action names, skill clips and alias slot names, the same rule as `author hd` (`clips.reserved_slots`). A slot named
  only by an alias's source action, such as `walk` for a monster without a WL mode, stays spare. Sequence skills that name a slot outside the mode and HD-only
  actions need that slot in the native file. A sequence skill can reuse a state through the author's explicit-ID, native-skill and fallback rules. Check
  the original state's transitions if it is being reused.
- **LODs.** Read each declared model's native LOD coverage and the torso or base body used by authoring. A missing higher
  LOD can reuse an earlier native model as the template for a new mesh. `null` in the report means the relevant source
  could not be inspected or the comparison did not apply. Empty collections indicate inspected data with no matching entries.

On an offline D2R build 95032 extract, Diablo had 20 native clips, five unbound sequence states and four native torso LODs.
The rig classifier found no wing chain. The `megademon1` extract had 11 native clips, zero sequence states, five native
torso LODs and two classified wing chains. A brief that needs both wings and sequence-state capacity must account for
those different gaps. In the same extract, megademon1's cast state pointed to a clip absent from its native animation file.
Keep the extract and detailed local report with your authoring work files.
