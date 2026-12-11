from collections import defaultdict

import numpy as np

from .inventory import walk

DIRECTIONS = ((1, 0), (0, 1), (-1, 1), (-1, 0), (0, -1), (1, -1))


def _lattice(points):
    if len(points) < 7 or not np.isfinite(points).all():
        raise ValueError("expected finite snaps around at least one complete cell")
    offsets = points[None, :, :] - points[:, None, :]
    distances = np.linalg.norm(offsets, axis=2)
    np.fill_diagonal(distances, np.inf)
    pitch = np.median(np.min(distances, axis=1))
    if pitch <= 0:
        raise ValueError("coincident snaps")
    near = offsets[(distances > pitch * 0.8) & (distances < pitch * 1.2)]
    pitch = np.median(np.linalg.norm(near, axis=1))
    angles = np.arctan2(near[:, 1], near[:, 0])
    angle = np.angle(np.mean(np.exp(6j * angles))) / 6
    axes = angle + np.array([0, np.pi / 3])
    basis = pitch * np.column_stack((np.cos(axes), np.sin(axes)))
    grid = np.rint((points - points[0]) @ np.linalg.inv(basis)).astype(int)
    design = np.column_stack((grid, np.ones(len(grid))))
    fit, _, rank, _ = np.linalg.lstsq(design, points, rcond=None)
    error = np.linalg.norm(design @ fit - points, axis=1)
    if rank != 3 or max(error) > 0.25 * pitch:
        raise ValueError("snap positions do not fit a regular triangular lattice")
    sites = [tuple(map(int, site)) for site in grid]
    occupied = set(sites)
    if len(occupied) != len(sites):
        raise ValueError("multiple snaps at one lattice location")
    phases = []
    for parity in {(q % 2, r % 2) for q, r in sites}:
        cells = [(q, r) for q, r in sites if (q % 2, r % 2) == parity]
        if all((q + dq, r + dr) in occupied for q, r in cells for dq, dr in DIRECTIONS):
            phases.append(parity)
    if len(phases) != 1:
        raise ValueError(
            f"expected one complete cell-center lattice, found {len(phases)}"
        )
    return grid - phases[0]


def _canonical_grid(grid):
    best = None
    for _ in DIRECTIONS:
        cells = grid[np.all(grid % 2 == 0, axis=1)]
        shifted = grid - np.min(cells, axis=0)
        signature = tuple(sorted(map(tuple, shifted.tolist())))
        if best is None or signature < best[0]:
            best = signature, shifted
        q, r = grid.T
        grid = np.column_stack((-r, q + r))
    return best[1]


def _cells_at_edge(site):
    q, r = site
    for dq, dr in DIRECTIONS[:3]:
        if (q - dq) % 2 == 0 and (r - dr) % 2 == 0:
            return ((q - dq) // 2, (r - dr) // 2), ((q + dq) // 2, (r + dr) // 2)
    raise ValueError("expected a half-step between adjacent cells")


def _corners(a, b):
    def touching(cell):
        return {(cell[0] + dq, cell[1] + dr) for dq, dr in DIRECTIONS}

    return sorted(
        (a[0] + b[0] + q, a[1] + b[1] + r) for q, r in touching(a) & touching(b)
    )


def topology(snaps):
    points = np.array([[s["Position"][axis] for axis in ("x", "z")] for s in snaps])
    grid = _canonical_grid(_lattice(points))
    axes, _, _, _ = np.linalg.lstsq(
        np.column_stack((grid / 2, np.ones(len(grid)))), points, rcond=None
    )
    cells = {}
    boundaries = {}
    for index, (q, r) in enumerate(grid.tolist(), 1):
        if q % 2 == 0 and r % 2 == 0:
            cells[q // 2, r // 2] = index
        else:
            boundaries[q, r] = index
    cell_ids = {site: f"hex:{i}" for i, site in enumerate(sorted(cells), 1)}
    hexes = {
        key: {"axial": site, "edges": [], "neighbors": []}
        for site, key in cell_ids.items()
    }
    mapping = {cells[site]: key for site, key in cell_ids.items()}
    edges = {}
    incident = defaultdict(list)
    for i, site in enumerate(sorted(boundaries), 1):
        key = f"edge:{i}"
        mapping[boundaries[site]] = key
        a, b = _cells_at_edge(site)
        sides = [cell_ids.get(a), cell_ids.get(b)]
        for own, other in (sides, sides[::-1]):
            if own is not None:
                hexes[own]["edges"].append(key)
                if other is not None:
                    hexes[own]["neighbors"].append(other)
        corners = _corners(a, b)
        for corner in corners:
            incident[corner].append(key)
        edges[key] = {"hexes": sides, "virtual_sides": [a, b], "vertices": corners}
    vertex_ids = {site: f"vertex:{i}" for i, site in enumerate(sorted(incident), 1)}
    vertices = {}
    for site, key in vertex_ids.items():
        local = np.array([site[0] / 3, site[1] / 3, 1]) @ axes
        vertices[key] = {
            "axial_thirds": site,
            "local_xz": local.tolist(),
            "edges": incident[site],
        }
    for key, edge in edges.items():
        corners = edge["vertices"]
        edge["neighbors"] = sorted(
            set(incident[corners[0]] + incident[corners[1]]) - {key}
        )
        edge["vertices"] = [vertex_ids[corner] for corner in corners]
    return {
        "snap_to_id": dict(sorted(mapping.items())),
        "hexes": hexes,
        "edges": edges,
        "vertices": vertices,
        "axial_frame_xz": dict(zip(("q", "r", "origin"), axes.tolist())),
    }


def build_geometry(save, roles, config):
    maps = set(roles[config["map_role"]])
    boards = set(roles[config["board_role"]])
    result = {"snap_index_base": 1, "maps": {}, "boards": {}}
    expected = config.get("expected", {})
    reference = None
    for path, _, obj in walk(save):
        guid = obj.get("GUID")
        if guid not in maps | boards:
            continue
        snaps = obj.get("AttachedSnapPoints") or []
        entry = {"path": path, "snaps": snaps}
        if guid in boards:
            if "board_snaps" in expected and len(snaps) != expected["board_snaps"]:
                raise ValueError(f"unexpected personal board snaps at {path}")
            result["boards"][guid] = entry
        if guid in maps:
            graph = topology(snaps)
            incidence = [0, 0, 0]
            for edge in graph["edges"].values():
                incidence[sum(h is not None for h in edge["hexes"])] += 1
            counts = {
                "hexes": len(graph["hexes"]),
                "edges": len(graph["edges"]),
                "incidence": incidence,
            }
            if any(
                key in expected and value != expected[key]
                for key, value in counts.items()
            ):
                raise ValueError(f"unexpected topology counts at {path}: {counts}")
            signature = (graph["hexes"], graph["edges"])
            if reference is not None and reference != signature:
                raise ValueError(f"inconsistent normalized topology at {path}")
            reference = signature
            result["maps"][guid] = {**entry, **graph}
    return result
