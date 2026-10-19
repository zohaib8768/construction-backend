# Generated concrete-textured IFC views

These are **synthetic development fixtures**, generated at the user's request on 2026-10-19. They depict the actual pinned native IFC column with an AI-generated concrete material. They are not photographs of a physical site, independent calibration measurements, training data or a real-project holdout.

## Assets and provenance

- `ai-concrete.png`: built-in Codex image generation output, SHA256 `7407b19ba63dc76177cf3e1a37b5f112290f69e7bcfd8baa8682affc6bfd0a91`. No customer image, project file or provider API key was submitted. The material is an invented surface, not a recovered material specification.
- `views/reference.png`, `zoom-roll.png`, `wide-roll.png`, `occluded.png`: 512 × 384 perspective-correct texture renders with a depth buffer and visible synthetic notices. The latter three use predeclared focal multipliers/rolls of 1.25/+15°, 0.8/−15° and 1.25/+15° with a flat image-space occluder.
- `views/bundle.json`: exact virtual pinhole intrinsics/extrinsics, image/source hashes, seven native vertex indices/world positions, visible pixel labels and null labels for declared occlusion. The bundle is input data, not a saved application registration, review or evaluator manifest. Actual application UUIDs/reviews must come from authenticated endpoints.

The unchanged geometry comes from the existing [IFC fixture](../../ifc/column-straight-rectangle-tessellation.ifc), SHA256 `58bb9b2cae96edf2c368de95f526650f3f282e4e7fc37c0065c501bdbeed00a1`. Attribution: buildingSMART International Ltd., [Certification datasets](https://github.com/buildingSMART/Certification-datasets), commit `80d976a9b193a26a8e928c3e79bff67af1de68a8`. The source and derived geometry renders/calibration/labels retain CC BY 4.0 attribution; see the [original notice](../rendered-column/SOURCE_LICENSE.txt) and [source attribution](../../ifc/ATTRIBUTION.md). Changes are the virtual cameras, generated material, notices and declared occluder; no IFC geometry was edited. The generated material has no third-party photograph attribution or claim of physical provenance.

The exact built-in image-generation prompt was:

> Use case: photorealistic-natural. Asset type: albedo texture for a calibrated synthetic BIM computer-vision test fixture. Generate one square seamless flat front-on photographic texture of weathered cast-in-place construction concrete, light neutral gray, realistic irregular fine aggregate, random small dark pores and subtle mottling, several natural hairline marks. Entire image is the concrete material at uniform scale. Diffuse even lighting with no directional shadows, no perspective or depth, no objects, no building geometry, no people, no writing, no logo, no borders or watermark. Rich unique nonrepeating local details suitable for image correspondence. This will be used only as clearly synthetic surface texture on a separately calibrated IFC render, not as a real construction photograph.

The prompt requests a texture; virtual geometry and calibration are computed separately, never inferred from the generated pixels. Re-running image generation need not reproduce the same material. The pinned image plus native runtime reproduces the derived views byte-for-byte.

## Reproduce and use

From the backend repository, with its existing image and an empty writable output parent:

```sh
mkdir -p /tmp/construction-textured-views
docker run --rm --network none --cpus 1 --memory 512m \
  --user "$(id -u):$(id -g)" -e PYTHONPATH=/app \
  -v "$PWD/app:/app/app:ro" -v "$PWD/scripts:/checks:ro" \
  -v "$PWD/fixtures:/fixtures:ro" -v /tmp/construction-textured-views:/output \
  construction-ai-api:latest \
  python /checks/build-textured-registration-pair.py --output /output/new-views
```

The destination must not exist. The script verifies the IFC/texture hashes, parses the source through the existing native sandbox, resolves world metres, defines cameras before producing labels and renders using a separate rasterizer. It needs no database, worker, app server, network or `.env`. It is a fixture generator for this pinned convex column, not a general-purpose renderer. All views share `buildingsmart-inch-column` / `development`, including the older shaded fixture; they must never be split into independent real-project evaluation groups.

Upload the existing source IFC and these PNGs as demonstration data through the normal application workflow. For the reference view, use the exact stored calibration/labels and the actual imported element UUID for `element_key: ifc:71`, then save and explicitly review it. For a target view, supply its predeclared calibration, select the reviewed reference and preview matches. Inspect every proposed pixel before explicitly using, confirming and saving it. Do not upload labels or the bundle as a real capture record, use target labels to fit/tune the camera, or automatically approve a registration. The new backend integration test executes actual authenticated uploads, native import, reference save/review and target matching; the source remains unchanged.

## Recorded development diagnostics

Engine `sitetwin-patch-match/2.0.0`, fixed 2-pixel scoring tolerance, seven references per target:

| Target | Proposals | Abstentions | Correct proposals | Incorrect proposals |
| --- | ---: | ---: | ---: | ---: |
| zoom-roll | 2 | 5 | 1 | 1 |
| wide-roll | 2 | 5 | 2 | 0 |
| occluded | 2 | 5 | 1 | 1 |
| Total | 6 | 15 | 4 | 2 |

Two proposals have about 2.092-pixel error, above the declared scoring tolerance; no proposal targets a declared unmatchable label. This deliberately retains errors and missing coverage. Six proposals out of 21 labels is not a successful general-vision benchmark. Thin geometry, hard face boundaries, invented texture, exact cameras and related views make the bundle unrepresentative of real site conditions. Generated labels share the rendering geometry; they test consistency, not independent annotation quality. All scores are development diagnostics, not estimated production accuracy, visibility or semantic IFC identification. Full P09.2 remains partial; see [verification and limitations](../../../docs/37_TEXTURED_IFC_MATCHING.md).
