# Matching synthetic image / IFC pair

This is a small, self-contained **synthetic** development dataset prepared at the user's request. The shaded image actually depicts the included IFC column. It replaces the need for a real photograph when testing the supplied-camera workflow, but does not establish real-world vision accuracy.

## Files and permission

- `source.ifc`: byte-identical copy of the existing pinned buildingSMART IFC4 inch-column sample.
- `render.png`: unlabelled 512×384 shaded rendering of its actual native mesh, with a visible synthetic-data notice. Upload this image as demonstration/test data.
- `labels.png`: the same render with seven native corner labels and leader lines for inspection. Do not use this overlay as the input image for future image-model evaluation.
- `pair.json`: camera intrinsics/extrinsics, exact native vertex indexes/world coordinates, generated image-pixel labels, source/asset checksums and explicit limitations.
- `SOURCE_LICENSE.txt`: unmodified upstream copyright/licence notice.

**Attribution:** IFC authored/published by buildingSMART International Ltd., [Certification datasets](https://github.com/buildingSMART/Certification-datasets), commit `80d976a9b193a26a8e928c3e79bff67af1de68a8`. The [original column file](https://github.com/buildingSMART/Certification-datasets/blob/80d976a9b193a26a8e928c3e79bff67af1de68a8/IFC%204.0.2.1%20%28IFC%204%20ADD2%20TC1%29/ISO%20Spec%20-%20ReferenceView_V1.2/column-straight-rectangle-tessellation.ifc) is unmodified; its SHA256 is `58bb9b2cae96edf2c368de95f526650f3f282e4e7fc37c0065c501bdbeed00a1`. It remains under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/), with the original notice retained. See also [existing attribution](../../ifc/ATTRIBUTION.md).

The derived renders, calibration and labels are distributed under CC BY 4.0 with the same attribution. Changes from the source are a virtual camera, neutral shading, text notices and a separate label overlay; no IFC geometry was modified. This dataset contains no customer photo, real site or personal data. No new third-party dataset/archive or model was downloaded; the already licensed source was reused.

## Use in the application

1. In a local project, upload `source.ifc` through **Open IFC models**, explicitly marking it demonstration/test data and retaining the source attribution. Let the existing isolated native import finish.
2. Upload `render.png` through **Open site observations**, also as demonstration/test data. Describe the location as a virtual render, with an explicitly synthetic observation timestamp rather than a claimed real capture time. The image has no EXIF rotation or lens distortion; the canonical preview keeps its pixel dimensions.
3. In **Open site registrations**, select these two saved sources. Copy the complete `calibration` from `pair.json`: `fx=fy=650` px, principal point `(256,192)` px, the stored rotation/translation and the supplied provenance. Confirm that the coordinates describe the full 512×384 preview.
4. Choose the imported `ifc:71` / `IfcColumn` element. Use its actual saved element UUID for each point; `ifc:71` is a source key, not an application UUID. Add the seven `points` from `pair.json`, retaining their exact `vertex_index`, label and observed `(u,v)` values. The existing reference-vertex catalogue must agree with the stored world coordinates. Index order is tied to the pinned native importer and source.
5. Save a new registration and inspect its overlay/table/provenance. The expected synthetic agreement is below `1e-9` px in the existing engine, with seven supported points. This tolerance checks floating-point reproducibility, not physical accuracy. Leave human review explicit; there is no automatic verification.
6. To run the [offline evaluator](../../../docs/30_REGISTRATION_EVALUATION.md), place the normal saved-registration JSON in a manifest case with `dataset_kind: synthetic`, `project_group: buildingsmart-inch-column`, `split: development`, and the label partition/provenance from `pair.json`. All seven labels are generated after the virtual camera is defined, so `calibration_labels` is empty. No physical calibration or independent label measurement is claimed. Keep all views/revisions of this source in the same development group; this bundle supplies no held-out real project.

`pair.json` is an input data bundle, not a saved application interaction or evaluator manifest. Application IDs and provenance must come from actual authenticated upload/import/save endpoints. Do not substitute invented UUIDs or relabel this bundle as real data. Startup imports nothing automatically.

## Reproduce with bounded resources

From the repository root, with the existing API image available and an empty writable output directory mounted at `/output`:

```sh
mkdir -p /tmp/construction-pair-output
docker run --rm --network none --cpus 1 --memory 512m \
  --user "$(id -u):$(id -g)" -e PYTHONPATH=/app \
  -v "$PWD/scripts:/checks:ro" -v "$PWD/fixtures:/fixtures:ro" \
  -v /tmp/construction-pair-output:/output \
  construction-ai-api:latest \
  python /checks/build-registration-pair.py --output /output/new-pair
```

The destination `new-pair` must not exist. The generator checks the pinned source checksum, uses the existing Linux-sandboxed IfcOpenShell parser, inverts its viewer transform into native IFC world metres, then uses a separate renderer implementation of the virtual pinhole camera. Segment/triangle ray tests exclude the hidden corner. Back-face culling and flat triangle painting are intentionally limited to this pinned convex eight-corner column. This is not a general renderer or photorealistic image generator. It uses existing dependencies only and requires no network, `.env`, key, database, worker or app server. The copied source and generated JSON/PNGs regenerate byte-for-byte in the verified pinned runtime; this README is documentation, not generated output.

## Research choice and limits

The public [ConSLAM repository](https://github.com/mac137/ConSLAM) and [ConSLAM BIM/GT-pose dataset](https://doi.org/10.14459/2024MP1743877) were considered as real-data candidates on 2026-10-15. The repository describes sensor data and the BIM extension provides a model/poses, rather than a ready-labelled input bundle for this exact workflow. Their data permissions, camera/IFC coordinate adaptation and independent pixel labels were not established during this setup; no assets from them were imported. This is a bounded source review, not a claim that no suitable public real dataset exists. The user explicitly allowed setting up our own pair, so this small, licensed synthetic pair was selected.

The virtual camera is specified, not estimated from a physical lens. Labels and render share source geometry and pinhole mathematics: low residuals establish pipeline consistency only. Thin column geometry, flat shading, one camera and one source group are not representative training or benchmark data. Automatic visual detection, camera-pose fitting, real-site validation, independent holdout accuracy and full P09.2 remain future work.

## Executed verification — 2026-10-15

The complete standalone script suite passed **95 tests in 25.82 seconds** (eight new pair tests), with one CPU, 512 MiB and no network, key or servers. Tests validate asset/source/licence hashes, exact regeneration through the native sandbox, independent authored-inch corner checks, agreement with the application projection, visible pixels at labels, ray occlusion, source tampering and no overwrite/reparse of an existing destination. Both render and overlay were visually inspected; labels use readable leader lines and the source image carries a synthetic-data notice.

The complete registration integration/security module passed **28 tests in 97.00 seconds**, including the new matching-pair workflow. After refining the test to read the bundled IFC directly and use explicitly virtual observation metadata, that case passed again in **24.67 seconds**. The real authenticated ASGI/API paths uploaded the PNG, sandbox-imported the IFC, resolved saved native vertices, retained seven supported projected labels and source/demo provenance, and replayed unchanged history. The resulting real saved-registration response passed the offline evaluator, with development RMSE below 1e-9 px, an empty/null evaluation split and real-world-accuracy claims false. The test does not invent a persisted record or bypass the business endpoints.

These checks used only PostgreSQL and Redis plus a one-shot test process with an isolated `_test` database, Redis DB 1, one CPU and 1 GiB; no API/web/worker/model server or hosted inference was started. The test session exercised migration upgrade/downgrade/upgrade and Alembic drift checking. Ruff lint/format passed for all backend files and the affected scripts/tests; `sh -n scripts/check.sh` and secret-silent `docker compose --profile test config --quiet` passed. Whitespace checks exclude only the byte-identical upstream licence notice, which retains its original trailing space. Compose mounts scripts read-only into the test service for the cross-boundary evaluation check; release checks include the generator. No runtime module, API contract, dependency or database schema changed. Broader backend, frontend/browser, full release and hosted CI suites were not rerun for this dataset/test/tooling change.

All verification containers were stopped/removed, and the temporary resource-override file was deleted. Private configuration, persistent volumes, current runtime images and unrelated applications were preserved. No images or model weights were built/downloaded, and no host build cache was created. The generated source/image/calibration/label files are the requested retained dataset, not disposable test artifacts. Changed code/configuration is limited to `scripts/build-registration-pair.py`, its tests, the new registration integration case, the read-only test mount and release lint coverage; README/data/ADR/backlog documents record the setup.
