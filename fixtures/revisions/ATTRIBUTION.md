# Synthetic IFC revision fixtures

These original, deterministic IFC4 STEP datasets are **test-only demonstration data**, authored for this repository by its test authors. They do not describe real buildings, market prices, certified geometry, or engineering approvals. No third-party IFC dataset was copied.

The datasets and generator are provided under **CC0-1.0**, https://creativecommons.org/publicdomain/zero/1.0/ . `metadata.json` pins their exact bytes and SHA-256 hashes. Regenerate with `python3 fixtures/revisions/generate.py`; no production endpoint or data seeder imports this generator.

`clean-before.ifc`/`clean-after.ifc` contain unchanged, changed, added and removed GUIDs. The changed occurrence changes native class, name, a scalar property, authored net volume and missing-to-present authored net area. The second version renumbers and reorders EXPRESS entities and scalar property order; stable semantic occurrences remain unchanged.

`ambiguous-before.ifc`/`ambiguous-after.ifc` also contain a repeated original GUID and an absent original GUID. They deliberately test safe ambiguity and unmatched handling. `duplicate-properties-after.ifc` repeats a scalar property identity with conflicting values, requiring explicit ambiguity. These identity/property pathologies must never be silently repaired or approved.
