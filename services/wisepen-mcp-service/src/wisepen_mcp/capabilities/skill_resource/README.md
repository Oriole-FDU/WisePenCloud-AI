# Skill Resource Tools

## Why `read_skill_draft_asset`

`read_skill_draft_asset` intentionally reads only the current editable Skill draft. It is not named `read_skill_asset` because published Skill content already has a separate runtime loading path in the chat service:

- `load_skill` loads the selected published Skill's `SKILL.md` and asset manifest.
- `load_skill_asset` loads a file from that published manifest.

Those built-in tools are part of Skill execution. They require the Skill to be available in the current turn and ensure the model loads published instructions through the established runtime path.

The MCP Skill resource tools serve a different workflow: creating and editing a Skill owned by the current user. An editor must inspect the current draft manifest and read an existing draft file before replacing it. Reusing a generic `read_skill_asset` name for this operation would create two competing ways to read published assets and would blur the boundary between executing a Skill and editing its unpublished draft.

Therefore `read_skill_draft_asset` has a deliberately narrow contract:

- it resolves only the current draft version;
- it requires the current user to own the Skill;
- it accepts only a path present in that draft's asset manifest;
- it never accepts an object storage key from the model;
- it reads UTF-8 text only and enforces a size limit;
- it cannot read published or historical versions.

Use `get_skill_version_bundle_info` to inspect version status and manifests. Use `read_skill_draft_asset` only for draft editing. Use the chat built-ins `load_skill` and `load_skill_asset` to execute a published Skill.
