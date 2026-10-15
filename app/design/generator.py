import hashlib
import json
from decimal import Decimal, localcontext

from app.design.schemas import (
    FACTORS,
    CanonicalDesign,
    ConceptInput,
    DesignPreview,
    ElementRead,
    Geometry,
    NormalizedParameters,
)
from app.quantities.calculator import decimal_string, rectangular_quantities
from app.quantities.schemas import QuantityRead

ENGINE_VERSION = "rectangular-concept/1.0.0"


def generate(payload: ConceptInput) -> DesignPreview:
    with localcontext() as ctx:
        ctx.prec = 50
        return _generate(payload)


def _generate(payload: ConceptInput) -> DesignPreview:
    p, b = payload.plot, payload.building
    pf, bf = FACTORS[p.unit], FACTORS[b.unit]
    w, d, h = b.footprint_width * bf, b.footprint_depth * bf, b.floor_to_floor_height * bf
    t = b.slab_thickness * bf if b.slab_thickness is not None else None
    parameters = NormalizedParameters(
        plot_width_m=decimal_string(p.width * pf),
        plot_depth_m=decimal_string(p.depth * pf),
        footprint_width_m=decimal_string(w),
        footprint_depth_m=decimal_string(d),
        storeys=b.storeys,
        floor_height_m=decimal_string(h),
        slab_thickness_m=decimal_string(t) if t is not None else None,
    )
    inputs = parameters.model_dump()

    def element(key, kind, name, size, center, storey=None, render=True, primitive="box"):
        return ElementRead(
            key=key,
            element_type=kind,
            name=name,
            storey=storey,
            geometry=Geometry(
                primitive=primitive,
                size_m=tuple(map(decimal_string, size)),
                center_m=tuple(map(decimal_string, center)),
                render=render,
            ),
            method="Centered rectangular massing; storey base = (storey - 1) * H",
            inputs=inputs,
        )

    zero = Decimal(0)
    elements = [
        element(
            "plot",
            "plot",
            "Plot",
            (p.width * pf, zero, p.depth * pf),
            (zero, zero, zero),
            primitive="plane",
        ),
        element(
            "building",
            "building",
            "Building aggregate",
            (w, h * b.storeys, d),
            (zero, h * b.storeys / 2, zero),
            render=False,
        ),
    ]
    for i in range(b.storeys):
        elements.append(
            element(
                f"storey-{i + 1}",
                "storey_massing",
                f"Storey {i + 1}",
                (w, h, d),
                (zero, h * (Decimal(i) + Decimal("0.5")), zero),
                i + 1,
            )
        )
        if t is not None:
            elements.append(
                element(
                    f"slab-{i + 1}",
                    "slab",
                    f"Slab {i + 1}",
                    (w, t, d),
                    (zero, h * i + t / 2, zero),
                    i + 1,
                )
            )
    canonical = CanonicalDesign(
        engine_version=ENGINE_VERSION,
        coordinate_system="local_x_width_y_up_z_depth",
        canonical_unit_system="SI",
        design_status="conceptual",
        parameters=parameters,
        elements=sorted(elements, key=lambda item: item.key),
        quantities=[
            QuantityRead(**q.model_dump(), element_key="building")
            for q in rectangular_quantities(inputs)
        ],
        assumptions=[
            "Building is centered on the rectangular plot; local origin at ground level.",
            "Identical full rectangular footprint on every storey; no setbacks or voids.",
            "Storey massing is a volume for visualization, not a material quantity.",
            "When provided, one full slab per storey begins at its base; no additional roof slab.",
            "Conceptual only; human review required. No structural safety or building-code assessment.",
        ],
        exclusions=[
            "Openings and net wall area",
            "Roof quantities",
            "Columns, beams, foundations and reinforcement",
            "Partitions and MEP",
            "Costs, schedules, IFC export and professional certification",
        ],
    )
    canonical.quantities.sort(key=lambda item: item.kind)
    # Stable semantic content: excludes names, UUIDs, timestamps and lineage.
    encoded = json.dumps(
        canonical.model_dump(mode="json"), sort_keys=True, separators=(",", ":")
    ).encode()
    return DesignPreview(**canonical.model_dump(), content_hash=hashlib.sha256(encoded).hexdigest())
