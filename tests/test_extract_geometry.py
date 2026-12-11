import math
import random

import pytest

from sweetlands.extract.geometry import topology


def sample(rotation, scale):
    cells = {(0, 0), (1, 0), (0, 1)}
    centers = {(2 * q, 2 * r) for q, r in cells}
    mids = {
        (q + dq, r + dr)
        for q, r in centers
        for dq, dr in ((1, 0), (-1, 0), (0, 1), (0, -1), (1, -1), (-1, 1))
    }
    extra = (3, 2)
    sites = sorted(centers | mids | {extra})
    random.Random(310).shuffle(sites)
    snaps = []
    for q, r in sites:
        x, z = q + r / 2, math.sqrt(3) * r / 2
        a, b = math.cos(rotation) * scale, math.sin(rotation) * scale
        snaps.append(
            {"Position": {"x": a * x - b * z + 7, "y": 0, "z": b * x + a * z - 1}}
        )
    return (
        snaps,
        {i for i, s in enumerate(sites, 1) if s in centers},
        sites.index(extra) + 1,
    )


@pytest.mark.parametrize(("rotation", "scale"), [(0, 1), (0.23, 3.5), (2.1, 0.3)])
def test_rotated_grid_boundaries_and_virtual_sides(rotation, scale):
    snaps, centers, orphan = sample(rotation, scale)
    graph = topology(snaps)
    ids = graph["snap_to_id"]
    assert {i for i, key in ids.items() if key.startswith("hex:")} == centers
    assert all(
        len(h["edges"]) == 6 and len(h["neighbors"]) == 2
        for h in graph["hexes"].values()
    )
    degrees = [
        sum(s is not None for s in edge["hexes"]) for edge in graph["edges"].values()
    ]
    assert degrees.count(2) == 3 and degrees.count(1) == 12 and degrees.count(0) == 1
    assert graph["edges"][ids[orphan]]["hexes"] == [None, None]
    frame = graph["axial_frame_xz"]
    for index, key in ids.items():
        if key not in graph["edges"]:
            continue
        edge = graph["edges"][key]
        vertices = [graph["vertices"][v] for v in edge["vertices"]]
        assert len(vertices) == 2
        assert set(edge["neighbors"]) == (
            set(vertices[0]["edges"]) | set(vertices[1]["edges"])
        ) - {key}
        a, b = edge["virtual_sides"]
        q, r = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
        for j, axis in enumerate(("x", "z")):
            assert q * frame["q"][j] + r * frame["r"][j] + frame["origin"][
                j
            ] == pytest.approx(snaps[index - 1]["Position"][axis])
            assert sum(v["local_xz"][j] for v in vertices) / 2 == pytest.approx(
                snaps[index - 1]["Position"][axis]
            )
    baseline = topology(sample(0, 1)[0])
    assert graph["hexes"] == baseline["hexes"]
    assert graph["edges"] == baseline["edges"]
    assert topology(list(reversed(snaps)))["edges"] == graph["edges"]


def test_malformed_grid_rejected():
    snaps, _, _ = sample(0, 1)
    with pytest.raises(ValueError, match="lattice|coincident"):
        topology(snaps + [snaps[0]])
