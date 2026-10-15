"""Generate deterministic, synthetic test-only IFC4 revision datasets (no native dependency)."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).parent
ALPHABET = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def guid(label):
    value = int.from_bytes(hashlib.sha256(label.encode()).digest()[:16], "big")
    result = ""
    for _ in range(22):
        result = ALPHABET[value % 64] + result
        value //= 64
    return "'" + result + "'"


def string(value):
    return "$" if value is None else "'" + value.replace("'", "''") + "'"


def model(*, after=False, ambiguous=False, duplicate_properties=False, reorder=True):
    entities = {}

    def add(key, value):
        assert key not in entities
        entities[key] = value
        return "@" + key + "@"

    origin = add("origin", "IFCCARTESIANPOINT((0.,0.,0.))")
    up = add("up", "IFCDIRECTION((0.,0.,1.))")
    xdir = add("xdir", "IFCDIRECTION((1.,0.,0.))")
    axis = add("axis", f"IFCAXIS2PLACEMENT3D({origin},{up},{xdir})")
    context = add(
        "context", f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,0.00001,{axis},$)"
    )
    length = add("lengthunit", "IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    area = add("areaunit", "IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    volume = add("volumeunit", "IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    units = add("units", f"IFCUNITASSIGNMENT(({length},{area},{volume}))")
    project = add(
        "project",
        f"IFCPROJECT({guid('project')},$,'Synthetic test-only revisions',$,$,$,$,({context}),{units})",
    )
    placement = add("storeyplacement", f"IFCLOCALPLACEMENT($,{axis})")
    storey = add(
        "storey",
        f"IFCBUILDINGSTOREY({guid('storey')},$,'Synthetic ground level',$,$,{placement},$,$,.ELEMENT.,0.)",
    )
    add(
        "aggregate", f"IFCRELAGGREGATES({guid('aggregate')},$,$,$,{project},({storey}))"
    )
    profile = add("profile", "IFCRECTANGLEPROFILEDEF(.AREA.,$,$,1.,1.)")
    solid = add("solid", f"IFCEXTRUDEDAREASOLID({profile},{axis},{up},2.)")
    representation = add(
        "representation",
        f"IFCSHAPEREPRESENTATION({context},'Body','SweptSolid',({solid}))",
    )
    shape = add("shape", f"IFCPRODUCTDEFINITIONSHAPE($,$,({representation}))")
    specifications = [
        ("stable", "Stable synthetic wall", "IFCWALL", "stable", "30", "2", True),
        (
            "changed",
            "Changed <script>alert(1)</script> column"
            if after
            else "Changed synthetic wall",
            "IFCCOLUMN" if after else "IFCWALL",
            "changed",
            "60" if after else "30",
            "3" if after else "2",
            after,
        ),
        (
            "added" if after else "removed",
            "Added synthetic wall" if after else "Removed synthetic wall",
            "IFCWALL",
            "added" if after else "removed",
            "30",
            "2",
            True,
        ),
    ]
    if ambiguous:
        specifications.extend(
            [
                (
                    "duplicate-a",
                    "Duplicate GUID first occurrence",
                    "IFCWALL",
                    "duplicate",
                    "30",
                    "2",
                    True,
                ),
                (
                    "duplicate-b",
                    "Duplicate GUID second occurrence",
                    "IFCWALL",
                    "duplicate",
                    "30",
                    "2",
                    True,
                ),
                (
                    "missing",
                    "No original GUID (test-only malformed identity)",
                    "IFCWALL",
                    None,
                    "30",
                    "2",
                    True,
                ),
            ]
        )
    products = []
    for index, (
        key,
        name,
        native,
        identity,
        rating,
        net_volume,
        authored_area,
    ) in enumerate(specifications):
        point = add(key + "point", f"IFCCARTESIANPOINT(({index * 3}.,0.,0.))")
        local_axis = add(key + "axis", f"IFCAXIS2PLACEMENT3D({point},{up},{xdir})")
        local = add(key + "placement", f"IFCLOCALPLACEMENT({placement},{local_axis})")
        product = add(
            key,
            f"{native}({guid(identity) if identity else '$'},$,{string(name)},$,'Synthetic occurrence',{local},{shape},{string(key)},$)",
        )
        products.append(product)
        rating_prop = add(
            key + "rating",
            f"IFCPROPERTYSINGLEVALUE('FireRating',$,IFCLABEL('{rating}'),$)",
        )
        phase_prop = add(
            key + "phase", "IFCPROPERTYSINGLEVALUE('Phase',$,IFCLABEL('Test-only'),$)"
        )
        properties = [rating_prop, phase_prop]
        if duplicate_properties and key == "stable":
            properties.append(
                add(
                    key + "duplicaterating",
                    "IFCPROPERTYSINGLEVALUE('FireRating',$,IFCLABEL('90'),$)",
                )
            )
        if after:
            properties.reverse()
        pset = add(
            key + "pset",
            f"IFCPROPERTYSET({guid(key + 'pset')},$,'Pset_SyntheticReview',$,({','.join(properties)}))",
        )
        add(
            key + "propsrelation",
            f"IFCRELDEFINESBYPROPERTIES({guid(key + 'propsrelation')},$,$,$,({product}),{pset})",
        )
        net = add(key + "net", f"IFCQUANTITYVOLUME('NetVolume',$,$,{net_volume}.,$)")
        length_q = add(key + "length", "IFCQUANTITYLENGTH('Length',$,$,2.,$)")
        qs = [net, length_q]
        if authored_area:
            qs.append(add(key + "area", "IFCQUANTITYAREA('NetArea',$,$,10.,$)"))
        qto = add(
            key + "qto",
            f"IFCELEMENTQUANTITY({guid(key + 'qto')},$,'Qto_TestBaseQuantities',$,$,({','.join(qs)}))",
        )
        add(
            key + "qtorelation",
            f"IFCRELDEFINESBYPROPERTIES({guid(key + 'qtorelation')},$,$,$,({product}),{qto})",
        )
    add(
        "contained",
        f"IFCRELCONTAINEDINSPATIALSTRUCTURE({guid('contained')},$,$,$,({','.join(products)}),{storey})",
    )
    keys = list(entities)
    if after and reorder:
        keys.reverse()
    numbers = {
        key: 1 + index * (3 if after and reorder else 1)
        for index, key in enumerate(keys)
    }
    rows = []
    for key in keys:
        value = entities[key]
        for target, number in numbers.items():
            value = value.replace("@" + target + "@", "#" + str(number))
        assert "@" not in value
        rows.append(f"#{numbers[key]}={value};")
    return (
        "ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('Synthetic test-only revision fixture'),'2;1');\nFILE_NAME('synthetic-revision.ifc','2026-10-14T00:00:00',('Repository test authors'),('Construction AI test fixtures'),'Deterministic fixtures/revisions/generate.py','Test-only','');\nFILE_SCHEMA(('IFC4'));\nENDSEC;\nDATA;\n"
        + "\n".join(rows)
        + "\nENDSEC;\nEND-ISO-10303-21;\n"
    ).encode()


def main():
    specs = {
        "clean-before.ifc": {},
        "clean-after.ifc": {"after": True},
        "ambiguous-before.ifc": {"ambiguous": True},
        "ambiguous-after.ifc": {"after": True, "ambiguous": True},
        "duplicate-properties-after.ifc": {"after": True, "duplicate_properties": True},
    }
    files = []
    for name, options in specs.items():
        raw = model(**options)
        (ROOT / name).write_bytes(raw)
        files.append(
            {
                "name": name,
                "sha256": hashlib.sha256(raw).hexdigest(),
                "size_bytes": len(raw),
            }
        )
    (ROOT / "metadata.json").write_text(
        json.dumps(
            {
                "is_demo_data": True,
                "author": "Repository test authors",
                "source": "Original deterministic synthetic IFC4 STEP fixtures; no third-party dataset copied",
                "license": "CC0-1.0",
                "generator": "generate.py",
                "files": files,
            },
            indent=2,
        )
        + "\n"
    )


if __name__ == "__main__":
    main()
