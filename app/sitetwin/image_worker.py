"""Only the isolated child imports Pillow or decodes untrusted photograph bytes."""

import hashlib
import json
import resource
import sys
import warnings
from pathlib import Path

from PIL import Image, ImageOps, JpegImagePlugin, PngImagePlugin  # noqa: F401

from app.models.ifc_sandbox import SandboxError, restrict_process

MAX_PIXELS = 12_000_000
MAX_SIDE = 4096
MAX_PREVIEW_BYTES = 32 * 1024 * 1024


def decode(source: Path, preview: Path, expected_hash: str):
    # This dependency reuses the unchanged IFC Linux Landlock/seccomp policy;
    # SiteTwin imposes smaller resource limits after all native codecs preload.
    restrict_process(source, preview.parent)
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_PREVIEW_BYTES, MAX_PREVIEW_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    warnings.simplefilter("error", Image.DecompressionBombWarning)
    if hashlib.sha256(source.read_bytes()).hexdigest() != expected_hash:
        raise ValueError("source_integrity")
    with Image.open(source, formats=("JPEG", "PNG")) as image:
        width, height = image.size
        if min(width, height) < 1 or max(width, height) > MAX_SIDE or width * height > MAX_PIXELS:
            raise ValueError("image_dimensions")
        if getattr(image, "n_frames", 1) != 1 or getattr(image, "is_animated", False):
            raise ValueError("animated_image")
        media_type = {"JPEG": "image/jpeg", "PNG": "image/png"}[image.format]
        image.verify()
    with Image.open(source, formats=("JPEG", "PNG")) as image:
        image.load()
        orientation = image.getexif().get(274, 1)
        transposed = ImageOps.exif_transpose(image)
        mode = "RGBA" if "A" in transposed.getbands() or "transparency" in image.info else "RGB"
        converted = transposed.convert(mode)
        # New pixels-only image: no ICC, EXIF, XMP, text, filename or GPS retained.
        clean = Image.frombytes(mode, converted.size, converted.tobytes())
        clean.save(preview, format="PNG", optimize=False, compress_level=6)
        width, height = clean.size
    return {
        "source_hash": expected_hash,
        "source_media_type": media_type,
        "width": width,
        "height": height,
        "orientation_applied": orientation in (2, 3, 4, 5, 6, 7, 8),
    }


def main():
    source, preview, output = map(Path, sys.argv[1:4])
    try:
        result = decode(source, preview, sys.argv[4])
    except SandboxError:
        result = {"error_code": "sandbox_unavailable"}
    except (MemoryError, OSError):
        result = {"error_code": "invalid_image"}
    except Exception as exc:
        code = str(exc)
        result = {
            "error_code": code
            if code in {"source_integrity", "image_dimensions", "animated_image"}
            else "invalid_image"
        }
    output.write_text(json.dumps(result), encoding="utf-8")
    return 1 if "error_code" in result else 0


if __name__ == "__main__":
    raise SystemExit(main())
