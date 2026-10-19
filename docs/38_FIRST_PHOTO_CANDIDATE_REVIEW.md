# P09.2 first-photo candidate appearance review

This bounded workflow does not need a reviewed reference photo or labelled image pixels. An editor selects one to eight actual saved IFC elements and supplies a rectified-pinhole camera for the canonical private preview. It produces a transient review, never a registration, observed pixel, approval or domain calculation.

## Implementation boundary

`POST /api/v1/projects/{project_id}/site-registrations/review-candidates/` requires current project write access, normal session/CSRF/Origin checks and strict `confirm_hosted_image_transfer:true`. It validates the camera and independently verifies original photo, canonical preview, IFC source, snapshot and saved native mesh hashes. The viewer must contain every saved element; malformed triangle indices, unsupported coordinates and models above 20,000 triangles fail explicitly.

The deterministic engine projects native SI geometry through the supplied camera. It checks at most eight in-frame triangle-centroid rays per element against all retained model triangles, including self-occlusion and equal-depth competing surfaces. Behind-camera, outside-image and unsupported near-plane cases abstain. Same-class projected boxes with IoU at least 0.5 cause ambiguity even when the competing element was not selected. This is sampled model visibility, not proof of complete surface or real-site visibility.

Only unambiguous, sampled-visible candidates in the twelve-class allowlist can enter image review: column, beam, wall/wall-standard-case, slab, door, window, roof, stair, footing, member and plate. A fresh metadata-free RGB PNG thumbnail of at most 512 pixels per side is sent, alongside thumbnail dimensions, candidate indexes, IFC classes and projected thumbnail boxes. Original files, IFC bytes, UUIDs, names, authored descriptions, camera provenance and project details are excluded. No image is sent when every candidate abstains.

OpenAI uses the existing fixed `/v1/responses` transport, configured `AI_MODEL`, strict indexed output, no tools/history/retries/fallback, `store:false`, bounded output, response model/envelope/usage verification and a 120-second deadline. The existing six-attempt/project/minute and one-active-inference global/project leases also bound local analysis. The optional pinned Ollama text model explicitly does not support this image workflow. Disabled/missing-key/provider failures remain errors. The server ends database read transactions before inference, then rechecks current session/membership/write access and every evidence hash before publishing a result.

The only model output is an allowlisted assessment: appearance compatible, appearance inconsistent, possible obstruction or uncertain. It cannot return coordinates, numbers, prose, geometry or a verified identity. Complete, distinct candidate indexes are enforced. Provider/model/request/schema/context/thumbnail hashes and token usage are returned with original evidence provenance. The response is not persisted. Inspecting native vertices remains an explicit navigation action, with no camera fit, point copy, registration save, review or quantity/cost/schedule mutation.

The independent UI provides separate camera/element selection and photo-transfer consent. Inputs and source changes abort pending requests and discard late/stale results. Viewer/reviewer roles cannot invoke the action. The saved-registration workflow remains separate.

## Acceptance and limits

Analytic geometry fixtures establish projection and ray arithmetic only. API integration uses genuine uploaded private synthetic photo bytes and the pinned native inch-column IFC, with mocked Responses HTTP output clearly labelled as such. No mock establishes image recognition accuracy. Genuine hosted image inference and independent real-site accuracy remain unverified; the optional live provider rerun is not performed. Synthetic data, geometry-only samples and appearance compatibility do not establish semantic IFC identity, progress, structural adequacy or general viewpoint registration.

Verification results and resource cleanup will be recorded after the applicable checks finish. The pre-existing matcher and generated-view work remains intact. No schema migration or dependency change is needed for this transient endpoint.

## API references

The request shape was checked against the official [image input guide](https://developers.openai.com/api/docs/guides/images-vision) and [configured default model documentation](https://developers.openai.com/api/docs/models/gpt-5.4-mini). Model/key configuration remains in the private backend environment; no frontend secret or cloud storage integration is introduced.

## Executed slice checks

- New backend API/geometry tests: **30 passed in 237.45s**. The real test PostgreSQL database exercises upgrade → base → head and schema drift before the API tests. An initial run passed 15 API cases and failed only because a synthetic outsider used a reserved `.test` email; the corrected complete subset passed. A pure geometry-only run also passed all 14 cases independently in 0.68s.
- Backend Ruff lint and format checks: passed, 149 files checked.
- Frontend ESLint, TypeScript and all **180 tests / 14 files** passed; the new panel has eight component cases. An initial type check found the missing required FormError ID, corrected before the passing run.
- Production `npm run build`: passed in a dedicated offline one-CPU/1-GiB container using the unchanged cached dependency layer; compilation 34.5s and TypeScript 29.4s. The standard standalone runtime was assembled from that output. The initial concurrent uncapped Docker build was interrupted when the daemon became unresponsive; it is not counted as a pass. This verifies the production build command/runtime, not a fresh canonical dependency rebuild.
- New genuine Chromium/private API/native-worker first-photo consent case: **1 passed in 56.1s**, AI disabled. No provider call occurs before consent; the explicit request returns the disabled-provider error and leaves registration count zero and manual inputs blank. At 390px there was no document horizontal overflow. An earlier attempt reached the port before the runtime finished assembling; rerunning unchanged after `/health` succeeded passed. No assertions/timeouts were weakened.
- OpenAPI was regenerated from the current app and copied identically into both repositories; whitespace checks passed.

The subsequent candidate provenance/table CSS refinement passed the full frontend checks and the final affected browser run; final backend regression and cleanup are recorded in doc 41 with the later authorized research extensions. No genuine hosted-image inference or real-site accuracy is established by these checks.
