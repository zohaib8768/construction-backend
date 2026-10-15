from decimal import Decimal, localcontext

from app.quantities.schemas import QuantityResult


def decimal_string(value: Decimal) -> str:
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def rectangular_quantities(parameters: dict[str, str | int | None]) -> list[QuantityResult]:
    """SI only, exact Decimal arithmetic; no pricing or engineering inference."""
    w = Decimal(parameters["footprint_width_m"])
    d = Decimal(parameters["footprint_depth_m"])
    n = parameters["storeys"]
    h = Decimal(parameters["floor_height_m"])
    t = parameters["slab_thickness_m"]
    with localcontext() as ctx:
        ctx.prec = 50
        definitions = [
            ("footprint", w * d, "m2", "W * D", ["footprint_width_m", "footprint_depth_m"]),
            (
                "gross_floor_area",
                w * d * n,
                "m2",
                "W * D * N",
                ["footprint_width_m", "footprint_depth_m", "storeys"],
            ),
            (
                "gross_envelope_wall_area",
                2 * (w + d) * n * h,
                "m2",
                "2 * (W + D) * N * H",
                ["footprint_width_m", "footprint_depth_m", "storeys", "floor_height_m"],
            ),
            (
                "slab_volume",
                w * d * n * Decimal(t) if t is not None else None,
                "m3",
                "W * D * N * T",
                ["footprint_width_m", "footprint_depth_m", "storeys", "slab_thickness_m"],
            ),
        ]
        return [
            QuantityResult(
                kind=kind,
                value=decimal_string(value) if value is not None else None,
                unit=unit,
                status="available" if value is not None else "unavailable",
                method=method,
                inputs={key: parameters[key] for key in keys},
                warnings=(
                    ["Slab thickness was not provided; volume is unavailable."]
                    if value is None
                    else ["Gross envelope only; no opening deductions."]
                    if kind == "gross_envelope_wall_area"
                    else ["Full rectangular slab at each storey; no void deductions."]
                    if kind == "slab_volume"
                    else []
                ),
            )
            for kind, value, unit, method, keys in definitions
        ]
