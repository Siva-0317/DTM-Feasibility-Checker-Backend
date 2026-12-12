import logging
import os
import numpy as np
if not hasattr(np, 'ptp'):
    def _ptp(a, axis=None, out=None, keepdims=False):
        return np.max(a, axis=axis, keepdims=keepdims) - np.min(a, axis=axis, keepdims=keepdims)
    np.ptp = _ptp
import trimesh
from typing import Dict, Any, Tuple, Optional

from OCC.Core.TopoDS import TopoDS_Shape, topods
from OCC.Core.BRepMesh import BRepMesh_IncrementalMesh
from OCC.Core.BRep import BRep_Tool
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_REVERSED, TopAbs_SOLID
from OCC.Core.TopLoc import TopLoc_Location
from OCC.Core.TopTools import TopTools_MapOfShape
from OCC.Core.Bnd import Bnd_Box
from OCC.Core.BRepBndLib import brepbndlib

from app.services.cad_parser import load_step_file, compute_bounding_box

logger = logging.getLogger(__name__)

def _collect_weld_nugget_faces(shape: TopoDS_Shape, max_extent: float = 22.0) -> TopTools_MapOfShape:
    """Identify faces belonging to tiny closed spot-weld / fastener solids (<22mm) in large assemblies."""
    skip_map = TopTools_MapOfShape()
    try:
        exp_sol = TopExp_Explorer(shape, TopAbs_SOLID)
        while exp_sol.More():
            solid = exp_sol.Current()
            box = Bnd_Box()
            brepbndlib.Add(solid, box)
            xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
            if max(xmax - xmin, ymax - ymin, zmax - zmin) < max_extent:
                exp_f = TopExp_Explorer(solid, TopAbs_FACE)
                while exp_f.More():
                    skip_map.Add(exp_f.Current())
                    exp_f.Next()
            exp_sol.Next()
    except Exception as e:
        logger.warning(f"Failed collecting tiny weld solids: {e}")
    return skip_map

def tessellate_shape(
    shape: TopoDS_Shape,
    linear_deflection: Optional[float] = None,
    angular_deflection: Optional[float] = None,
    face_count: Optional[int] = None,
    skip_small_solids: bool = True,
) -> Dict[str, Any]:
    if face_count is None:
        fc = 0
        exp_c = TopExp_Explorer(shape, TopAbs_FACE)
        while exp_c.More():
            fc += 1
            exp_c.Next()
        face_count = fc

    if linear_deflection is None or angular_deflection is None:
        if face_count > 6000:
            linear_deflection = 1.6
            angular_deflection = 0.55
        elif face_count > 2000:
            linear_deflection = 0.8
            angular_deflection = 0.40
        else:
            linear_deflection = 0.5
            angular_deflection = 0.35

    skip_map = _collect_weld_nugget_faces(shape) if (skip_small_solids and face_count > 6000) else None

    try:
        mesh_alg = BRepMesh_IncrementalMesh(shape, linear_deflection, False, angular_deflection, True)
        mesh_alg.Perform()
    except Exception as e:
        logger.warning(f"BRepMesh_IncrementalMesh failed: {e}")
    
    vertices = []
    faces = []
    
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    vertex_offset = 0
    
    while exp.More():
        cur_face = exp.Current()
        if skip_map is not None and skip_map.Contains(cur_face):
            exp.Next()
            continue

        face = topods.Face(cur_face)
        
        location = TopLoc_Location()
        poly = None
        try:
            poly = BRep_Tool.Triangulation(face, location)
        except TypeError:
            res = BRep_Tool.Triangulation(face)
            if isinstance(res, tuple):
                poly, location = res
            else:
                poly = res
                location = face.Location()
                
        if poly is not None and poly:
            nb_nodes = poly.NbNodes()
            nb_triangles = poly.NbTriangles()
            
            transf = location.Transformation()
            
            for i in range(1, nb_nodes + 1):
                pnt = poly.Node(i)
                pnt.Transform(transf)
                vertices.append([pnt.X(), pnt.Y(), pnt.Z()])
                
            reverse = (face.Orientation() == TopAbs_REVERSED)
            
            for i in range(1, nb_triangles + 1):
                t = poly.Triangle(i)
                idx1, idx2, idx3 = t.Get()
                
                v1 = idx1 - 1 + vertex_offset
                v2 = idx2 - 1 + vertex_offset
                v3 = idx3 - 1 + vertex_offset
                
                if reverse:
                    faces.append([v1, v3, v2])
                else:
                    faces.append([v1, v2, v3])
                    
            vertex_offset += nb_nodes
            
        exp.Next()
        
    return {
        "vertices": vertices,
        "faces": faces,
        "face_count": len(faces),
        "skip_map": skip_map,
    }

def _submesh_from_mask(verts_arr: np.ndarray, faces_arr: np.ndarray, face_mask: np.ndarray) -> Optional[trimesh.Trimesh]:
    """Create a compact Trimesh for a boolean mask of faces without duplicating unused vertices."""
    sub_faces = faces_arr[face_mask]
    if len(sub_faces) == 0:
        return None
    unique_v_idx, inverse = np.unique(sub_faces.ravel(), return_inverse=True)
    sub_verts = verts_arr[unique_v_idx]
    remapped_faces = inverse.reshape(-1, 3)
    return trimesh.Trimesh(vertices=sub_verts, faces=remapped_faces, process=False)


def shape_to_segmented_scene(
    shape: TopoDS_Shape,
    tessellated_data: Optional[Dict[str, Any]] = None,
    geometry_report: Optional[Dict[str, Any]] = None,
) -> trimesh.Scene:
    """Build a Siemens-NX-style segmented GLB scene with named CAD feature zones."""
    data = tessellated_data if tessellated_data is not None else tessellate_shape(shape)
    if not data["vertices"] or not data["faces"]:
        raise ValueError("Shape contains no tessellable faces or tessellation failed.")

    verts_arr = np.asarray(data["vertices"], dtype=np.float32)
    faces_arr = np.asarray(data["faces"], dtype=np.int32)
    tri_centers = verts_arr[faces_arr].mean(axis=1)
    n_faces = len(faces_arr)

    bmin = verts_arr.min(axis=0)
    bmax = verts_arr.max(axis=0)
    extents = bmax - bmin
    dx, dy, dz = float(extents[0]), float(extents[1]), float(extents[2])
    zmin, zmax = float(bmin[2]), float(bmax[2])

    zones = (geometry_report or {}).get("zones", {})
    l_axis = zones.get("length_axis", "x" if dx >= dy else "y")
    l_col = 0 if l_axis == "x" else 1
    is_flat_plate = (dz < 50.0)

    assigned = np.zeros(n_faces, dtype=bool)
    scene = trimesh.Scene()

    # 1. Drain Holes & Sill Cutout Zone (within 24mm of each detected drain hole)
    drain_mask = np.zeros(n_faces, dtype=bool)
    drain_holes = (geometry_report or {}).get("drain_holes", [])
    radius_sq = (16.0 if is_flat_plate else 24.0) ** 2
    for h in drain_holes:
        hc = np.array(h.get("center", (0.0, 0.0, 0.0)), dtype=np.float32)
        d_sq = np.sum((tri_centers - hc) ** 2, axis=1)
        drain_mask |= (d_sq <= radius_sq)
    assigned |= drain_mask
    drain_mesh = _submesh_from_mask(verts_arr, faces_arr, drain_mask)
    if drain_mesh is not None:
        scene.add_geometry(drain_mesh, node_name="drain_sill_zone", geom_name="drain_sill_zone")

    # 2 & 3. Bottom Front & Rear Corner Fillet Zones
    if is_flat_plate:
        front_mask = np.zeros(n_faces, dtype=bool)
        rear_mask = np.zeros(n_faces, dtype=bool)
    else:
        sill_lmin = float(zones.get("sill_lmin", bmin[l_col]))
        sill_lmax = float(zones.get("sill_lmax", bmax[l_col]))
        sill_dl = max(10.0, sill_lmax - sill_lmin)
        z_corner = zmin + max(55.0, 0.065 * dz)
        front_mask = (~assigned) & (tri_centers[:, 2] <= z_corner) & (tri_centers[:, l_col] <= sill_lmin + 0.14 * sill_dl)
        rear_mask = (~assigned) & (tri_centers[:, 2] <= z_corner) & (tri_centers[:, l_col] >= sill_lmax - 0.14 * sill_dl)
    assigned |= front_mask | rear_mask

    front_mesh = _submesh_from_mask(verts_arr, faces_arr, front_mask)
    if front_mesh is not None:
        scene.add_geometry(front_mesh, node_name="bottom_front_corner", geom_name="bottom_front_corner")
    rear_mesh = _submesh_from_mask(verts_arr, faces_arr, rear_mask)
    if rear_mesh is not None:
        scene.add_geometry(rear_mesh, node_name="bottom_rear_corner", geom_name="bottom_rear_corner")

    # 4. Outer Hem Flange Perimeter (25-slice contour tracking along bottom, front, rear, top/beltline)
    flange_mask = np.zeros(n_faces, dtype=bool)
    if is_flat_plate:
        band = 24.0
        flange_mask = (~assigned) & (
            (tri_centers[:, 0] <= float(bmin[0]) + band) | (tri_centers[:, 0] >= float(bmax[0]) - band) |
            (tri_centers[:, 1] <= float(bmin[1]) + band) | (tri_centers[:, 1] >= float(bmax[1]) - band)
        )
    else:
        z_bot_band = zmin + max(24.0, 0.025 * dz)
        z_top_band = zmax - max(28.0, 0.03 * dz)
        flange_mask |= (~assigned) & ((tri_centers[:, 2] <= z_bot_band) | (tri_centers[:, 2] >= z_top_band))

        # Trace slanted front & rear pillar outer contours across 25 horizontal Z slices
        n_slices = 25
        z_edges = np.linspace(zmin, zmax, n_slices + 1)
        band_w = 28.0
        for s_idx in range(n_slices):
            z0, z1 = z_edges[s_idx], z_edges[s_idx + 1]
            in_slice = (tri_centers[:, 2] >= z0) & (tri_centers[:, 2] <= z1)
            if not np.any(in_slice):
                continue
            slice_l = tri_centers[in_slice, l_col]
            l_lo = float(slice_l.min())
            l_hi = float(slice_l.max())
            flange_mask |= (~assigned) & in_slice & (
                (tri_centers[:, l_col] <= l_lo + band_w) | (tri_centers[:, l_col] >= l_hi - band_w)
            )
    assigned |= flange_mask
    flange_mesh = _submesh_from_mask(verts_arr, faces_arr, flange_mask)
    if flange_mesh is not None:
        scene.add_geometry(flange_mesh, node_name="hem_flange_perimeter", geom_name="hem_flange_perimeter")

    # 5. Main Door Body (remaining structural inner/outer panels & window sash)
    body_mask = ~assigned
    body_mesh = _submesh_from_mask(verts_arr, faces_arr, body_mask)
    if body_mesh is not None:
        scene.add_geometry(body_mesh, node_name="door_main_body", geom_name="door_main_body")

    return scene


def shape_to_trimesh(shape: TopoDS_Shape, tessellated_data: Optional[Dict[str, Any]] = None) -> trimesh.Trimesh:
    data = tessellated_data if tessellated_data is not None else tessellate_shape(shape)
    
    if not data["vertices"] or not data["faces"]:
        raise ValueError("Shape contains no tessellable faces or tessellation failed.")
        
    verts_arr = np.asarray(data["vertices"], dtype=np.float32)
    faces_arr = np.asarray(data["faces"], dtype=np.int32)
    mesh = trimesh.Trimesh(vertices=verts_arr, faces=faces_arr, process=(len(faces_arr) <= 100000))
    return mesh

def export_to_glb(
    shape: TopoDS_Shape,
    output_path: str,
    tessellated_data: Optional[Dict[str, Any]] = None,
    geometry_report: Optional[Dict[str, Any]] = None,
) -> str:
    try:
        scene = shape_to_segmented_scene(shape, tessellated_data=tessellated_data, geometry_report=geometry_report)
        scene.export(output_path, file_type='glb')
        return output_path
    except Exception as e:
        logger.error(f"Failed to export GLB to {output_path}: {e}")
        raise RuntimeError(f"Export failed: {e}")

def convert_step_to_glb(
    step_path: str,
    job_id: str,
    output_dir: str,
    shape: Optional[TopoDS_Shape] = None,
    tessellated_data: Optional[Dict[str, Any]] = None,
    geometry_report: Optional[Dict[str, Any]] = None,
) -> str:
    try:
        if shape is None:
            shape = load_step_file(step_path)
        os.makedirs(output_dir, exist_ok=True)
        out_path = os.path.join(output_dir, f"{job_id}.glb")
        return export_to_glb(shape, out_path, tessellated_data=tessellated_data, geometry_report=geometry_report)
    except Exception as e:
        logger.error(f"Error converting step {step_path} to glb: {e}")
        raise

def get_model_center(shape: TopoDS_Shape) -> Tuple[float, float, float]:
    try:
        bbox = compute_bounding_box(shape)
        cx = (bbox.get("xmin", 0) + bbox.get("xmax", 0)) / 2.0
        cy = (bbox.get("ymin", 0) + bbox.get("ymax", 0)) / 2.0
        cz = (bbox.get("zmin", 0) + bbox.get("zmax", 0)) / 2.0
        return (cx, cy, cz)
    except Exception as e:
        logger.warning(f"Failed to compute model center: {e}")
        return (0.0, 0.0, 0.0)
