"""The top skin left open is measured on exact sections (tdmg.color_slicing.open_skin_area).

Regression (2026-12-02): tdmg slice refused roadie-holiday-ornament's traced plan with
"the bodies leave 6.8676e-08 mm^2 of the top skin open ... rounding bound 4.1e-11 mm^2".
The geometry here is the job's own, read from its STLs (ams-base and ams-color-1-394a3f,
near model (34.56136, 53.10590) mm): a cell vertex O and the vertex P one storage-grid step
(2^-18 mm) below it, shared by both bodies. The sections were trimesh's Mesh.section
(tdmg.printed.model_section), which merges segment ends that round to the same 5 decimals
(trimesh 5.2.0, tol_path.merge 1e-5 mm): O and P became one point, each body's section kept
a different one, and a sliver no body leaves open appeared between them.
"""
import numpy as np
from shapely.geometry import Polygon

import tdmg.color_slicing as cs
from tdmg.color_checks import mesh_section
from tdmg.color_geometry import prism_mesh, vertex_dist
from tdmg.threemf import Shell

G = 2.0 ** -18                          # the job's grid_mm (storage_grid_mm of 60 mm)
X0, Y0 = 9060052 * G, 13921393 * G      # the job's O: (34.56135559082031, 53.105899810791016)
T, D = 3.0, 0.6                         # the job's thickness_mm and skin_mm


def _cell(*pts):
    return Polygon([(X0 + i * G, Y0 + j * G) for i, j in pts])


# In grid steps from O, as in the job: the line color's cell B and two base-color cells,
# meeting the outline at O and P, P one step below O.
B = _cell((-2574, 0), (0, -2574), (0, -1), (0, 0))
A1 = _cell((-2574, 2573), (-2574, 0), (0, 0))
A2 = _cell((0, -2574), (2572, -2573), (0, -1))


def _shell(name, index, mesh):
    return Shell(name, "base" if index == 0 else "inlay", index, "#000000",
                 np.asarray(mesh.vertices, dtype=np.float32), np.asarray(mesh.faces))


def test_the_exact_section_keeps_a_one_grid_step():
    # What open_skin_area relies on: one prism whose ring has the one-step edge O-P has, at
    # mid height, the cell's area up to the overlay rounding bound (perimeter x vertex_dist).
    mesh = prism_mesh([B], [(T - D, T)], grid_mm=G)
    section = mesh_section(mesh, T - D / 2)
    bound = B.length * vertex_dist([B])
    assert abs(section.area - B.area) <= bound, (section.area - B.area, bound)


def test_the_jobs_cells_leave_no_skin_open():
    # The job's corner, built as colored_flat builds it: the base body spans the whole
    # outline below the skin and its own color's cells to the top; the line color's body
    # is the skin over B. They fill the skin, so open_skin_area is within its bound and
    # check_grooves_recorded accepts the record without grooves. (Before the fix: 9.36e-09
    # mm^2 open against a bound of 6.2e-15.)
    base = prism_mesh([A1, A2, B], [(0.0, T), (0.0, T), (0.0, T - D)], grid_mm=G)
    line = prism_mesh([B], [(T - D, T)], grid_mm=G)
    shells = [_shell("ams-base", 0, base), _shell("ams-color-1", 1, line)]
    record = {"identity": {"params": {"thickness_mm": T, "skin_mm": {"value": D}}}}
    area, bound = cs.open_skin_area(record, shells)
    assert area <= bound, (area, bound)
    cs.check_grooves_recorded(record, shells, None)
