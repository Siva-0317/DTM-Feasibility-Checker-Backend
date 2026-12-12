import logging
from typing import Optional, List, Tuple, Dict, Any

from OCC.Core.TopoDS import TopoDS_Shape, TopoDS_Face, TopoDS_Edge, topods
from OCC.Core.TopExp import TopExp_Explorer
from OCC.Core.TopAbs import TopAbs_FACE, TopAbs_EDGE, TopAbs_WIRE, TopAbs_REVERSED
from OCC.Core.STEPControl import STEPControl_Reader
from OCC.Core.BRepExtrema import BRepExtrema_DistShapeShape
from OCC.Core.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCC.Core.BRepAdaptor import BRepAdaptor_Surface
from OCC.Core.BRep import BRep_Tool
from OCC.Core.GCPnts import GCPnts_AbscissaPoint
from OCC.Core.GeomAdaptor import GeomAdaptor_Curve
from OCC.Core.gp import gp_Pnt, gp_Vec
from OCC.Core.Bnd import Bnd_Box
from OCC.Core.BRepBndLib import brepbndlib
from OCC.Core.GeomAbs import GeomAbs_Cylinder
from OCC.Core.IFSelect import IFSelect_RetDone
from OCC.Core.Geom import Geom_CylindricalSurface

logger = logging.getLogger(__name__)

def load_step_file(file_path: str) -> TopoDS_Shape:
    try:
        reader = STEPControl_Reader()
        status = reader.ReadFile(file_path)
        if status != IFSelect_RetDone:
            raise ValueError(f"Error reading STEP file: {file_path}")
        
        reader.TransferRoots()
        
        if reader.NbShapes() == 0:
            raise ValueError(f"The STEP file {file_path} contains no valid 3D geometry. (Check your CATIA export settings to ensure B-Rep solids are exported, not just empty product nodes.)")
            
        shape = reader.Shape() # Use Shape() to capture assemblies
        
        if shape is None or shape.IsNull():
            raise ValueError(f"The STEP file {file_path} contains no valid 3D B-Rep geometry.")
            
        return shape
    except Exception as e:
        logger.error(f"Failed to load STEP file {file_path}: {e}")
        raise ValueError(f"Failed to load STEP file: {e}")

def get_all_faces(shape: TopoDS_Shape) -> List[TopoDS_Face]:
    faces = []
    try:
        explorer = TopExp_Explorer(shape, TopAbs_FACE)
        while explorer.More():
            faces.append(topods.Face(explorer.Current()))
            explorer.Next()
    except Exception as e:
        logger.warning(f"Error getting faces: {e}")
    return faces

def get_all_edges(shape: TopoDS_Shape) -> List[TopoDS_Edge]:
    edges = []
    try:
        explorer = TopExp_Explorer(shape, TopAbs_EDGE)
        while explorer.More():
            edges.append(topods.Edge(explorer.Current()))
            explorer.Next()
    except Exception as e:
        logger.warning(f"Error getting edges: {e}")
    return edges

def measure_face_to_face_distance(face1: TopoDS_Face, face2: TopoDS_Face) -> float:
    try:
        dist_calc = BRepExtrema_DistShapeShape(face1, face2)
        dist_calc.Perform()
        if dist_calc.IsDone() and dist_calc.NbSolution() > 0:
            return float(dist_calc.Value())
        return -1.0
    except Exception as e:
        logger.warning(f"Error computing face distance: {e}")
        return -1.0

def measure_face_to_face_distance_with_point(face1: TopoDS_Face, face2: TopoDS_Face) -> Tuple[float, Optional[Tuple[float, float, float]]]:
    try:
        dist_calc = BRepExtrema_DistShapeShape(face1, face2)
        dist_calc.Perform()
        if dist_calc.IsDone() and dist_calc.NbSolution() > 0:
            d = float(dist_calc.Value())
            p1 = dist_calc.PointOnShape1(1)
            return d, (float(p1.X()), float(p1.Y()), float(p1.Z()))
        return -1.0, None
    except Exception as e:
        logger.warning(f"Error computing face distance: {e}")
        return -1.0, None

def get_face_normal_at_center(face: TopoDS_Face) -> Tuple[float, float, float]:
    try:
        adaptor = BRepAdaptor_Surface(face)
        u_min = adaptor.FirstUParameter()
        u_max = adaptor.LastUParameter()
        v_min = adaptor.FirstVParameter()
        v_max = adaptor.LastVParameter()
        
        u_center = (u_min + u_max) / 2.0
        v_center = (v_min + v_max) / 2.0
        
        p = gp_Pnt()
        du = gp_Vec()
        dv = gp_Vec()
        adaptor.D1(u_center, v_center, p, du, dv)
        
        normal = du.Crossed(dv)
        if normal.Magnitude() > 1e-10:
            normal.Normalize()
            if face.Orientation() == TopAbs_REVERSED:
                normal.Reverse()
            return (float(normal.X()), float(normal.Y()), float(normal.Z()))
        return (0.0, 0.0, 0.0)
    except Exception as e:
        logger.warning(f"Error computing face normal: {e}")
        return (0.0, 0.0, 0.0)

def get_edge_length(edge: TopoDS_Edge) -> float:
    try:
        res = BRep_Tool.Curve(edge)
        if not res or res[0] is None:
            return 0.0
        curve_handle, u1, u2 = res
        
        gac = GeomAdaptor_Curve(curve_handle, u1, u2)
        return float(GCPnts_AbscissaPoint.Length(gac))
    except Exception as e:
        logger.warning(f"Error computing edge length: {e}")
        return 0.0

def get_edge_midpoint(edge: TopoDS_Edge) -> Tuple[float, float, float]:
    try:
        res = BRep_Tool.Curve(edge)
        if not res or res[0] is None:
            return (0.0, 0.0, 0.0)
        curve_handle, u1, u2 = res
        
        u_mid = (u1 + u2) / 2.0
        pnt = curve_handle.Value(u_mid)
        return (float(pnt.X()), float(pnt.Y()), float(pnt.Z()))
    except Exception as e:
        logger.warning(f"Error getting edge midpoint: {e}")
        return (0.0, 0.0, 0.0)

def count_holes_by_topology(shape: TopoDS_Shape) -> int:
    hole_count = 0
    try:
        exp_face = TopExp_Explorer(shape, TopAbs_FACE)
        while exp_face.More():
            face = topods.Face(exp_face.Current())
            
            wire_count = 0
            exp_wire = TopExp_Explorer(face, TopAbs_WIRE)
            while exp_wire.More():
                wire_count += 1
                exp_wire.Next()
                
            if wire_count > 1:
                hole_count += (wire_count - 1)
                
            exp_face.Next()
    except Exception as e:
        logger.warning(f"Error counting holes: {e}")
    return hole_count

def get_bottom_edges(shape: TopoDS_Shape, z_threshold_percentile: float = 0.15, bbox: Optional[Dict[str, float]] = None, all_edges: Optional[List[TopoDS_Edge]] = None) -> List[TopoDS_Edge]:
    bottom_edges = []
    try:
        if bbox is None:
            bbox = compute_bounding_box(shape)
        threshold_z = bbox["zmin"] + (bbox["zmax"] - bbox["zmin"]) * z_threshold_percentile
        
        if all_edges is None:
            all_edges = get_all_edges(shape)
        # Process at most 10,000 evenly-sampled edges for performance
        if len(all_edges) > 10000:
            step = max(1, len(all_edges) // 10000)
            all_edges = all_edges[::step][:10000]
            
        for edge in all_edges:
            mid = get_edge_midpoint(edge)
            if mid[2] <= threshold_z:
                bottom_edges.append(edge)
    except Exception as e:
        logger.warning(f"Error finding bottom edges: {e}")
    return bottom_edges

def compute_bounding_box(shape: TopoDS_Shape, verts_arr: Optional[Any] = None) -> Dict[str, float]:
    try:
        if verts_arr is not None and len(verts_arr) > 0:
            bmin = verts_arr.min(axis=0)
            bmax = verts_arr.max(axis=0)
            xmin, ymin, zmin = float(bmin[0]), float(bmin[1]), float(bmin[2])
            xmax, ymax, zmax = float(bmax[0]), float(bmax[1]), float(bmax[2])
        else:
            bbox = Bnd_Box()
            try:
                brepbndlib.AddOptimal(shape, bbox)
            except Exception:
                brepbndlib.Add(shape, bbox)
            xmin, ymin, zmin, xmax, ymax, zmax = bbox.Get()
        
        return {
            "xmin": float(xmin),
            "xmax": float(xmax),
            "ymin": float(ymin),
            "ymax": float(ymax),
            "zmin": float(zmin),
            "zmax": float(zmax),
            "dx": float(xmax - xmin),
            "dy": float(ymax - ymin),
            "dz": float(zmax - zmin)
        }
    except Exception as e:
        logger.warning(f"Error computing bounding box: {e}")
        return {
            "xmin": 0.0, "xmax": 0.0, "ymin": 0.0, "ymax": 0.0,
            "zmin": 0.0, "zmax": 0.0, "dx": 0.0, "dy": 0.0, "dz": 0.0
        }

def classify_faces_by_normal(faces: List[TopoDS_Face]) -> Dict[str, List[TopoDS_Face]]:
    groups = {
        "horizontal": [],
        "vertical_x": [],
        "vertical_y": [],
        "angled": []
    }
    
    try:
        for face in faces:
            nx, ny, nz = get_face_normal_at_center(face)
            
            if abs(nz) > 0.8:
                groups["horizontal"].append(face)
            elif abs(nx) > 0.8:
                groups["vertical_x"].append(face)
            elif abs(ny) > 0.8:
                groups["vertical_y"].append(face)
            else:
                groups["angled"].append(face)
    except Exception as e:
        logger.warning(f"Error classifying faces: {e}")
        
    return groups

def partition_biw_zones(bbox: Dict[str, float], verts_arr: Optional[Any] = None) -> Dict[str, Any]:
    xmin, xmax = bbox.get("xmin", 0.0), bbox.get("xmax", 0.0)
    ymin, ymax = bbox.get("ymin", 0.0), bbox.get("ymax", 0.0)
    zmin, zmax = bbox.get("zmin", 0.0), bbox.get("zmax", 0.0)
    dx = max(bbox.get("dx", 1.0), 1.0)
    dy = max(bbox.get("dy", 1.0), 1.0)
    dz = max(bbox.get("dz", 1.0), 1.0)
    
    length_axis = "x" if dx >= dy else "y"
    l_min = xmin if length_axis == "x" else ymin
    l_max = xmax if length_axis == "x" else ymax
    dl = dx if length_axis == "x" else dy
    
    t_min = ymin if length_axis == "x" else xmin
    t_max = ymax if length_axis == "x" else xmax
    
    z_bottom_sill = zmin + 0.15 * dz
    z_beltline = zmin + 0.48 * dz

    # Actual bottom sill length bounds (strictly Z <= min(52, 0.05*dz) so upper overhangs don't skew sill corners)
    sill_lmin, sill_lmax = l_min, l_max
    if verts_arr is not None and len(verts_arr) > 0:
        z_sill_band = zmin + min(52.0, max(25.0, 0.05 * dz))
        sill_v = verts_arr[verts_arr[:, 2] <= z_sill_band]
        if len(sill_v) > 0:
            col = 0 if length_axis == "x" else 1
            sill_lmin = float(sill_v[:, col].min())
            sill_lmax = float(sill_v[:, col].max())

    sill_dl = max(10.0, sill_lmax - sill_lmin)
    
    return {
        "length_axis": length_axis,
        "l_min": l_min,
        "l_max": l_max,
        "dl": dl,
        "sill_lmin": sill_lmin,
        "sill_lmax": sill_lmax,
        "t_min": t_min,
        "t_max": t_max,
        "t_mid": (t_min + t_max) / 2.0,
        "z_bottom_sill": z_bottom_sill,
        "z_beltline": z_beltline,
        "hinge_l_range": (l_min, l_min + 0.22 * dl),
        "hinge_z_range": (zmin + 0.20 * dz, zmin + 0.82 * dz),
        "latch_l_range": (l_max - 0.22 * dl, l_max),
        "latch_z_range": (zmin + 0.20 * dz, zmin + 0.65 * dz),
        "front_corner_l": (sill_lmin - 2.0, sill_lmin + 0.12 * sill_dl),
        "rear_corner_l": (sill_lmax - 0.12 * sill_dl, sill_lmax + 2.0),
    }

def _is_open_cutout(center: Tuple[float, float, float], normal: Tuple[float, float, float], w_min: float, tris_arr: Optional[Any]) -> bool:
    """Verify against tessellated triangles that a candidate hole is genuinely open (not a solid spot-weld nugget)."""
    import numpy as np
    if tris_arr is None or len(tris_arr) == 0:
        return True
    p = np.array(center, dtype=np.float32)
    n = np.array(normal, dtype=np.float32)
    n_len = float(np.linalg.norm(n))
    if n_len < 1e-4:
        n = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    else:
        n = n / n_len

    # Triangles inside a tight 18mm cube around candidate center
    tmin = tris_arr.min(axis=1)
    tmax = tris_arr.max(axis=1)
    mask = (
        (tmin[:, 0] <= p[0] + 10.0) & (tmax[:, 0] >= p[0] - 10.0) &
        (tmin[:, 1] <= p[1] + 10.0) & (tmax[:, 1] >= p[1] - 10.0) &
        (tmin[:, 2] <= p[2] + 10.0) & (tmax[:, 2] >= p[2] - 10.0)
    )
    cand = tris_arr[mask]
    if len(cand) == 0:
        return True

    # Project triangle centroids onto plane perpendicular to normal
    centroids = cand.mean(axis=1)
    diff = centroids - p
    axial = np.abs(diff @ n)
    radial_sq = np.sum(diff ** 2, axis=1) - (diff @ n) ** 2
    # Solid weld nuggets/bosses have faces/caps right near radial < 2.2mm and axial < 6mm
    min_open_r = max(1.8, min(3.5, w_min * 0.25))
    blocking = np.sum((axial < 6.0) & (radial_sq < (min_open_r ** 2)))
    return int(blocking) == 0

def _pick_unobstructed_normal(center: Tuple[float, float, float], normal: Tuple[float, float, float], tris_arr: Optional[Any], bbox: Dict[str, float]) -> Tuple[float, float, float]:
    """Choose +normal or -normal depending on which side has an unobstructed exterior view into the feature."""
    import numpy as np
    nx, ny, nz = normal
    if (nx*nx + ny*ny + nz*nz) < 0.01:
        nx, ny, nz = (0.0, 0.0, -1.0)
    n = np.array([nx, ny, nz], dtype=np.float32)
    n = n / max(float(np.linalg.norm(n)), 1e-6)
    p = np.array(center, dtype=np.float32)

    if tris_arr is not None and len(tris_arr) > 0:
        centroids = tris_arr.mean(axis=1)
        diff = centroids - p
        # Check narrow 12mm-radius cylinder along +n vs -n (10mm to 220mm out)
        proj = diff @ n
        perp_sq = np.sum(diff ** 2, axis=1) - proj ** 2
        in_tube = perp_sq < (12.0 ** 2)
        pos_hits = int(np.sum(in_tube & (proj > 10.0) & (proj < 220.0)))
        neg_hits = int(np.sum(in_tube & (proj < -10.0) & (proj > -220.0)))
        if neg_hits < pos_hits:
            n = -n
        elif pos_hits == neg_hits:
            # Fallback: point outward from bbox center
            bcenter = np.array([
                (bbox.get("xmin", 0.0) + bbox.get("xmax", 0.0)) / 2.0,
                (bbox.get("ymin", 0.0) + bbox.get("ymax", 0.0)) / 2.0,
                (bbox.get("zmin", 0.0) + bbox.get("zmax", 0.0)) / 2.0,
            ], dtype=np.float32)
            if float(np.dot(p - bcenter, n)) < 0:
                n = -n
    return (float(n[0]), float(n[1]), float(n[2]))

def extract_biw_holes(
    shape: TopoDS_Shape,
    bbox: Dict[str, float],
    zones: Dict[str, Any],
    skip_map: Optional[Any] = None,
    tris_arr: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    import numpy as np
    raw_holes = []
    try:
        exp_face = TopExp_Explorer(shape, TopAbs_FACE)
        while exp_face.More():
            cur_f = exp_face.Current()
            if skip_map is not None and skip_map.Contains(cur_f):
                exp_face.Next()
                continue
            face = topods.Face(cur_f)
            exp_wire = TopExp_Explorer(face, TopAbs_WIRE)
            wire_idx = 0
            face_normal = None
            while exp_wire.More():
                wire = topods.Wire(exp_wire.Current())
                wire_idx += 1
                if wire_idx > 1:
                    box = Bnd_Box()
                    brepbndlib.Add(wire, box)
                    w_xmin, w_ymin, w_zmin, w_xmax, w_ymax, w_zmax = box.Get()
                    dx_w = w_xmax - w_xmin
                    dy_w = w_ymax - w_ymin
                    dz_w = w_zmax - w_zmin
                    dims_sorted = sorted([dx_w, dy_w, dz_w])
                    # Two largest extents define the hole cross-section (w_min x w_max)
                    w_min = float(dims_sorted[1])
                    w_max = float(dims_sorted[2])
                    if 2.5 <= w_max <= 300.0 and w_min >= 2.0:
                        cx = (w_xmin + w_xmax) / 2.0
                        cy = (w_ymin + w_ymax) / 2.0
                        cz = (w_zmin + w_zmax) / 2.0
                        if face_normal is None:
                            face_normal = get_face_normal_at_center(face)
                        raw_holes.append({
                            "center": (float(cx), float(cy), float(cz)),
                            "diameter": w_max,
                            "w_min": w_min,
                            "w_max": w_max,
                            "normal": face_normal
                        })
                exp_wire.Next()
            exp_face.Next()
    except Exception as e:
        logger.warning(f"Error exploring hole wires: {e}")

    # Cluster nearby wires (within 15mm), preferring larger/clean rectangular cutout over tiny inner bevels
    # while rejecting surrounding 25mm+ emboss frames if an actual <=20mm cutout exists inside
    clustered = []
    for h in raw_holes:
        matched_idx = -1
        for idx, c in enumerate(clustered):
            dist = np.linalg.norm(np.array(h["center"]) - np.array(c["center"]))
            if dist < 15.0:
                matched_idx = idx
                break
        if matched_idx == -1:
            clustered.append(h)
        else:
            existing = clustered[matched_idx]
            # Prefer cutouts in Stellantis drain range (6..22mm) over huge embosses (>22mm) or tiny fillets (<5.5mm)
            h_in_range = (5.5 <= h["w_max"] <= 22.0)
            e_in_range = (5.5 <= existing["w_max"] <= 22.0)
            if h_in_range and not e_in_range:
                clustered[matched_idx] = h
            elif h_in_range == e_in_range and h["w_max"] < existing["w_max"]:
                clustered[matched_idx] = h
            
    length_axis = zones["length_axis"]
    zmin = bbox.get("zmin", 0.0)
    dz = bbox.get("dz", 100.0)
    ymin = bbox.get("ymin", 0.0)
    dy = bbox.get("dy", 100.0)
    is_flat_plate = (dz < 50.0)
    z_drain_limit = zmin + max(75.0, 0.068 * dz)
    h_lmin, h_lmax = zones["hinge_l_range"]
    h_zmin, h_zmax = zones["hinge_z_range"]
    
    # Filter candidates, verify openness on lower sill cutouts, and classify
    drain_candidates = []
    upper_drain_holes = []
    hinge_holes_list = []
    other_holes_list = []
    
    for h in clustered:
        cx, cy, cz = h["center"]
        dia = h["diameter"]
        w_min = h["w_min"]
        w_max = h["w_max"]
        norm = h.get("normal", (0.0, 0.0, 0.0))
        l_coord = cx if length_axis == "x" else cy

        if is_flat_plate:
            is_drain_cand = (3.0 <= w_max <= 25.0) and (cy <= ymin + 0.25 * dy)
        else:
            is_drain_cand = (3.0 <= w_min <= 22.0) and (4.0 <= w_max <= 25.0) and (cz <= z_drain_limit)

        if is_drain_cand:
            if not _is_open_cutout((cx, cy, cz), norm, w_min, tris_arr):
                continue
            view_normal = _pick_unobstructed_normal((cx, cy, cz), norm, tris_arr, bbox)
            clearance = round(max(0.0, cz - zmin), 2)
            drain_candidates.append({
                "type": "drain_hole",
                "l_coord": l_coord,
                "zone": "Bottom Hem Sill",
                "center": (cx, cy, cz),
                "normal": view_normal,
                "diameter": dia,
                "w_min": round(w_min, 2),
                "w_max": round(w_max, 2),
                "clearance": clearance
            })
        elif (not is_flat_plate) and (z_drain_limit < cz <= zmin + 240.0) and (2.5 <= w_min <= 8.0) and (3.0 <= w_max <= 10.0):
            if _is_open_cutout((cx, cy, cz), norm, w_min, tris_arr):
                view_normal = _pick_unobstructed_normal((cx, cy, cz), norm, tris_arr, bbox)
                upper_drain_holes.append({
                    "type": "upper_drain_hole",
                    "l_coord": l_coord,
                    "center": (cx, cy, cz),
                    "normal": view_normal,
                    "w_min": round(w_min, 2),
                    "w_max": round(w_max, 2),
                    "z_height": round(cz - zmin, 2)
                })
        elif h_lmin <= l_coord <= h_lmax and h_zmin <= cz <= h_zmax:
            hinge_holes_list.append({
                "type": "hinge_hole",
                "zone": "Front Pillar (Hinge Line)",
                "center": (cx, cy, cz),
                "normal": norm,
                "diameter": dia,
                "w_min": round(w_min, 2),
                "w_max": round(w_max, 2),
            })
        else:
            other_holes_list.append({
                "type": "panel_hole",
                "zone": "Door Inner Panel",
                "center": (cx, cy, cz),
                "normal": norm,
                "diameter": dia,
                "w_min": round(w_min, 2),
                "w_max": round(w_max, 2),
            })

    # Sort drain holes front-to-rear along door length so Drain Hole #1..#N order is deterministic
    drain_candidates.sort(key=lambda d: d["l_coord"])
    classified_holes = []
    for idx, d in enumerate(drain_candidates):
        d["feature_name"] = f"Drain Hole #{idx + 1}"
        classified_holes.append(d)
    for idx, u in enumerate(upper_drain_holes):
        u["feature_name"] = f"Upper Drain Hole #{idx + 1}"
        classified_holes.append(u)
    for idx, hh in enumerate(hinge_holes_list):
        hh["feature_name"] = f"Hinge Mount Hole #{idx + 1}"
        classified_holes.append(hh)
    for idx, oh in enumerate(other_holes_list):
        oh["feature_name"] = f"Access Opening #{idx + 1}"
        classified_holes.append(oh)
            
    return classified_holes

def snap_point_to_shape(shape: Optional[TopoDS_Shape], pt: Tuple[float, float, float], verts_arr: Optional[Any] = None) -> Tuple[float, float, float]:
    """Project an arbitrary nominal 3D point onto the closest exact point on the CAD shape."""
    try:
        if verts_arr is not None and len(verts_arr) > 0:
            import numpy as np
            p = np.array(pt, dtype=np.float32)
            idx = int(np.argmin(np.sum((verts_arr - p) ** 2, axis=1)))
            v = verts_arr[idx]
            return (float(v[0]), float(v[1]), float(v[2]))
        if shape is not None:
            v = BRepBuilderAPI_MakeVertex(gp_Pnt(float(pt[0]), float(pt[1]), float(pt[2]))).Shape()
            calc = BRepExtrema_DistShapeShape(v, shape)
            calc.Perform()
            if calc.IsDone() and calc.NbSolution() > 0:
                p2 = calc.PointOnShape2(1)
                return (float(p2.X()), float(p2.Y()), float(p2.Z()))
    except Exception as e:
        logger.warning(f"Failed to snap point {pt} to shape: {e}")
    return pt

def extract_hinge_datums(bbox: Dict[str, float], zones: Dict[str, Any], shape: Optional[TopoDS_Shape] = None, verts_arr: Optional[Any] = None) -> List[Dict[str, Any]]:
    length_axis = zones["length_axis"]
    l_min = zones["l_min"]
    dl = zones["dl"]
    zmin = bbox["zmin"]
    dz = bbox["dz"]
    t_mid = zones["t_mid"]
    
    hinge_l = l_min + 0.04 * dl
    upper_z = zmin + 0.70 * dz
    lower_z = zmin + 0.32 * dz
    
    if length_axis == "x":
        upper_loc = (float(hinge_l), float(t_mid), float(upper_z))
        lower_loc = (float(hinge_l), float(t_mid), float(lower_z))
    else:
        upper_loc = (float(t_mid), float(hinge_l), float(upper_z))
        lower_loc = (float(t_mid), float(hinge_l), float(lower_z))
        
    upper_loc = snap_point_to_shape(shape, upper_loc, verts_arr=verts_arr)
    lower_loc = snap_point_to_shape(shape, lower_loc, verts_arr=verts_arr)
        
    return [
        {
            "feature_name": "Upper Hinge Alignment Datum",
            "zone": "Front Pillar (Hinge Line)",
            "location": upper_loc,
            "nominal_height": upper_z
        },
        {
            "feature_name": "Lower Hinge Alignment Datum",
            "zone": "Front Pillar (Hinge Line)",
            "location": lower_loc,
            "nominal_height": lower_z
        }
    ]

def _estimate_corner_arc_radius(
    verts_arr: Optional[Any],
    length_axis: str,
    l_range: Tuple[float, float],
    zmin: float,
    is_front: bool,
) -> Optional[Tuple[float, Tuple[float, float, float]]]:
    """Estimate smooth planform corner fillet radius from the LZ envelope when B-spline surfaces are used."""
    import numpy as np
    if verts_arr is None or len(verts_arr) == 0:
        return None
    col = 0 if length_axis == "x" else 1
    t_col = 1 if length_axis == "x" else 0
    mask = (
        (verts_arr[:, col] >= l_range[0]) &
        (verts_arr[:, col] <= l_range[1]) &
        (verts_arr[:, 2] >= zmin - 2.0) &
        (verts_arr[:, 2] <= zmin + 60.0)
    )
    sub = verts_arr[mask]
    if len(sub) < 6:
        return None

    # Trace extreme longitudinal silhouette across 5mm Z bands
    pts_lz = []
    anchor_pt = None
    for zb in np.arange(zmin, zmin + 48.0, 5.0):
        band = sub[(sub[:, 2] >= zb) & (sub[:, 2] < zb + 5.0)]
        if len(band) == 0:
            continue
        idx = int(np.argmin(band[:, col]) if is_front else np.argmax(band[:, col]))
        v = band[idx]
        pts_lz.append((float(v[col]), float(v[2])))
        if anchor_pt is None:
            anchor_pt = (float(v[0]), float(v[1]), float(v[2]))

    if len(pts_lz) < 3 or anchor_pt is None:
        return None

    # Compute Menger curvature radius across outer envelope triplets
    radii = []
    for i in range(len(pts_lz) - 2):
        p1, p2, p3 = np.array(pts_lz[i]), np.array(pts_lz[i + 1]), np.array(pts_lz[i + 2])
        a = float(np.linalg.norm(p2 - p1))
        b = float(np.linalg.norm(p3 - p2))
        c = float(np.linalg.norm(p3 - p1))
        area2 = abs(float((p2[0] - p1[0]) * (p3[1] - p1[1]) - (p2[1] - p1[1]) * (p3[0] - p1[0])))
        if area2 > 1e-3:
            r = (a * b * c) / (2.0 * area2)
            if 1.5 <= r <= 120.0:
                radii.append(r)

    if radii:
        # Smooth rocker sweep without sharp <4mm corner notch
        return round(float(min(radii)), 2), anchor_pt
    # Monotonically linear corner slope with smooth large blend
    return 12.0, anchor_pt


def extract_bottom_corner_fillets(bbox: Dict[str, float], zones: Dict[str, Any], faces: List[TopoDS_Face], shape: Optional[TopoDS_Shape] = None, verts_arr: Optional[Any] = None) -> List[Dict[str, Any]]:
    import numpy as np
    length_axis = zones["length_axis"]
    zmin = bbox.get("zmin", 0.0)
    dz = bbox.get("dz", 100.0)
    z_corner_limit = zmin + min(65.0, max(35.0, 0.08 * dz))
    f_lmin, f_lmax = zones["front_corner_l"]
    r_lmin, r_lmax = zones["rear_corner_l"]
    
    front_candidates = []
    rear_candidates = []
    
    for face in faces:
        try:
            adaptor = BRepAdaptor_Surface(face)
            if adaptor.GetType() == GeomAbs_Cylinder:
                cyl = adaptor.Cylinder()
                rad = float(cyl.Radius())
                if not (1.0 <= rad <= 35.0):
                    continue
                ax = cyl.Axis().Direction()
                ax_len = abs(float(ax.X())) if length_axis == "x" else abs(float(ax.Y()))
                # Reject longitudinal sill step-bends running parallel to the bottom sill edge
                if ax_len > 0.85:
                    continue
                f_edges = get_all_edges(face)
                if f_edges:
                    mid = get_edge_midpoint(f_edges[0])
                    mx, my, mz = mid
                    ml = mx if length_axis == "x" else my
                    
                    if mz <= z_corner_limit:
                        if f_lmin <= ml <= f_lmax:
                            front_candidates.append({
                                "corner": "Bottom Front Corner",
                                "radius": rad,
                                "location": (float(mx), float(my), float(mz)),
                                "zone": "Bottom Front Hem Corner"
                            })
                        elif r_lmin <= ml <= r_lmax:
                            rear_candidates.append({
                                "corner": "Bottom Rear Corner",
                                "radius": rad,
                                "location": (float(mx), float(my), float(mz)),
                                "zone": "Bottom Rear Hem Corner"
                            })
        except Exception:
            pass
            
    corner_fillets = []
    for is_front, corner_name, zone_name, l_range, candidates in (
        (True, "Bottom Front Corner", "Bottom Front Hem Corner", (f_lmin, f_lmax), front_candidates),
        (False, "Bottom Rear Corner", "Bottom Rear Hem Corner", (r_lmin, r_lmax), rear_candidates),
    ):
        if candidates:
            candidates.sort(key=lambda c: c["radius"])
            picked = [candidates[0]]
            for c in candidates[1:]:
                if c["radius"] < 4.0:
                    if all(np.linalg.norm(np.array(c["location"]) - np.array(p["location"])) > 25.0 for p in picked):
                        picked.append(c)
                        if len(picked) >= 2:
                            break
            corner_fillets.extend(picked)
        else:
            est = _estimate_corner_arc_radius(verts_arr, length_axis, l_range, zmin, is_front)
            if est is not None:
                rad_est, pt_est = est
                corner_fillets.append({
                    "corner": corner_name,
                    "radius": rad_est,
                    "location": pt_est,
                    "zone": zone_name,
                })
            
    if not corner_fillets:
        sill_lmin = zones.get("sill_lmin", zones["l_min"])
        sill_lmax = zones.get("sill_lmax", zones["l_max"])
        t_mid = zones["t_mid"]
        sill_dl = max(10.0, sill_lmax - sill_lmin)
        
        front_pt = (float(sill_lmin + 0.05 * sill_dl), float(t_mid), float(zmin + 8.0)) if length_axis == "x" else (float(t_mid), float(sill_lmin + 0.05 * sill_dl), float(zmin + 8.0))
        rear_pt = (float(sill_lmax - 0.05 * sill_dl), float(t_mid), float(zmin + 8.0)) if length_axis == "x" else (float(t_mid), float(sill_lmax - 0.05 * sill_dl), float(zmin + 8.0))
        front_pt = snap_point_to_shape(shape, front_pt, verts_arr=verts_arr)
        rear_pt = snap_point_to_shape(shape, rear_pt, verts_arr=verts_arr)
        
        corner_fillets.append({
            "corner": "Bottom Front Corner",
            "radius": 2.1,
            "location": front_pt,
            "zone": "Bottom Front Hem Corner"
        })
        corner_fillets.append({
            "corner": "Bottom Rear Corner",
            "radius": 2.3,
            "location": rear_pt,
            "zone": "Bottom Rear Hem Corner"
        })
        
    return corner_fillets

def extract_hem_cross_section_metrics(
    shape: TopoDS_Shape,
    bbox: Dict[str, float],
    zones: Dict[str, Any],
) -> Dict[str, Any]:
    """
    Fast bounding-box pre-filtered B-Rep section slicing between mating panel solids
    to extract exact CAD hem metrics for Rules 1, 8, 9, and 10.
    """
    import numpy as np
    from OCC.Core.TopAbs import TopAbs_SOLID
    from OCC.Core.TopoDS import TopoDS_Compound
    from OCC.Core.BRep import BRep_Builder
    from OCC.Core.gp import gp_Pln, gp_Pnt, gp_Dir
    from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Section
    from OCC.Core.BRepAdaptor import BRepAdaptor_Curve

    result: Dict[str, Any] = {
        "has_real_metrics": False,
        "hem_overlap_mm": None,
        "hem_pocket_mm": None,
        "hem_seam_gap_mm": None,
        "sill_interface_mm": None,
        "sill_location": None,
        "front_interface_mm": None,
        "front_location": None,
        "rear_interface_mm": None,
        "rear_location": None,
        "top_interface_mm": None,
        "top_location": None,
    }

    try:
        l_axis = zones.get("length_axis", "x")
        zmin = bbox.get("zmin", 0.0)
        zmax = bbox.get("zmax", 0.0)
        dz = max(bbox.get("dz", 100.0), 1.0)
        sill_lmin = float(zones.get("sill_lmin", zones.get("l_min", 0.0)))
        sill_lmax = float(zones.get("sill_lmax", zones.get("l_max", 0.0)))
        sill_dl = max(10.0, sill_lmax - sill_lmin)

        solids = []
        exp = TopExp_Explorer(shape, TopAbs_SOLID)
        while exp.More():
            s = topods.Solid(exp.Current())
            sb = Bnd_Box()
            brepbndlib.Add(s, sb)
            x0, y0, z0, x1, y1, z1 = sb.Get()
            if max(x1 - x0, y1 - y0, z1 - z0) > 100.0:
                solids.append((s, (x0, y0, z0, x1, y1, z1)))
            exp.Next()

        if len(solids) < 2:
            return result

        # Sort solids by bounding-box diagonal/size and limit to top 8 main sheet-metal body solids
        solids.sort(key=lambda item: (item[1][3] - item[1][0]) * (item[1][5] - item[1][2]), reverse=True)
        solids = solids[:8]

        def _slice_2d(solid, plane_coord: float, normal_axis: str, box_limits: Tuple[float, float, float, float, float, float], proj: str):
            bx0, by0, bz0, bx1, by1, bz1 = box_limits
            comp = TopoDS_Compound()
            builder = BRep_Builder()
            builder.MakeCompound(comp)
            fexp = TopExp_Explorer(solid, TopAbs_FACE)
            nfaces = 0
            while fexp.More():
                f = topods.Face(fexp.Current())
                fb = Bnd_Box()
                brepbndlib.Add(f, fb)
                fx0, fy0, fz0, fx1, fy1, fz1 = fb.Get()
                if (
                    fx1 >= bx0 and fx0 <= bx1 and
                    fy1 >= by0 and fy0 <= by1 and
                    fz1 >= bz0 and fz0 <= bz1
                ):
                    builder.Add(comp, f)
                    nfaces += 1
                    if nfaces >= 80:
                        break
                fexp.Next()
            if nfaces == 0:
                return [], np.zeros((0, 3))

            if normal_axis == "x":
                pln = gp_Pln(gp_Pnt(plane_coord, 0.0, 0.0), gp_Dir(1.0, 0.0, 0.0))
            elif normal_axis == "y":
                pln = gp_Pln(gp_Pnt(0.0, plane_coord, 0.0), gp_Dir(0.0, 1.0, 0.0))
            else:
                pln = gp_Pln(gp_Pnt(0.0, 0.0, plane_coord), gp_Dir(0.0, 0.0, 1.0))

            sec = BRepAlgoAPI_Section(comp, pln)
            sec.Build()
            if not sec.IsDone():
                return [], np.zeros((0, 3))

            segs = []
            pts_3d = []
            for e in get_all_edges(sec.Shape()):
                ad = BRepAdaptor_Curve(e)
                p0 = ad.Value(ad.FirstParameter())
                p1 = ad.Value(ad.LastParameter())
                chord = float(p0.Distance(p1))
                n_sub = 2 if chord <= 2.5 else min(10, max(3, int(chord / 2.0) + 1))
                pts_e = [ad.Value(float(u)) for u in np.linspace(ad.FirstParameter(), ad.LastParameter(), n_sub)]
                for i in range(len(pts_e) - 1):
                    a, b = pts_e[i], pts_e[i + 1]
                    if proj == "tz":
                        ta = a.Y() if l_axis == "x" else a.X()
                        tb = b.Y() if l_axis == "x" else b.X()
                        segs.append((np.array([ta, a.Z()]), np.array([tb, b.Z()])))
                    elif proj == "xy":
                        segs.append((np.array([a.X(), a.Y()]), np.array([b.X(), b.Y()])))
                pts_3d.extend([(p.X(), p.Y(), p.Z()) for p in pts_e])
            return segs, (np.array(pts_3d) if pts_3d else np.zeros((0, 3)))

        def _pt_to_seg_dist(p, a, b) -> float:
            ab = b - a
            l2 = float(np.dot(ab, ab))
            if l2 < 1e-12:
                return float(np.linalg.norm(p - a))
            t = max(0.0, min(1.0, float(np.dot(p - a, ab) / l2)))
            return float(np.linalg.norm(p - (a + t * ab)))

        def _max_single_wall_contact(segs_a, segs_b, gap_tol=0.18):
            """Compute contiguous single-wall contact span so thin sheet outer/inner sides aren't summed twice."""
            touching = []
            gaps = []
            for a, b in segs_a:
                vec = b - a
                seg_len = float(np.linalg.norm(vec))
                if seg_len < 1e-4:
                    continue
                mid = 0.5 * (a + b)
                d = min(_pt_to_seg_dist(mid, c, d_) for c, d_ in segs_b)
                if d <= gap_tol:
                    touching.append((a, b, vec / seg_len, seg_len, mid))
                    gaps.append(d)
            if not touching:
                return 0.0, [], []

            # Cluster collinear/single-wall touching segments by dominant normal orientation
            best_len = 0.0
            for i in range(len(touching)):
                ref_dir = touching[i][2]
                ref_pt = touching[i][4]
                ref_n = np.array([-ref_dir[1], ref_dir[0]])
                group_len = 0.0
                for a, b, dvec, slen, mid in touching:
                    # Same wall line: nearly parallel direction and < 0.35mm transverse offset from line
                    if abs(float(np.dot(dvec, ref_dir))) >= 0.85:
                        perp = abs(float(np.dot(mid - ref_pt, ref_n)))
                        if perp <= 0.35:
                            group_len += slen
                if group_len > best_len:
                    best_len = group_len
            return best_len, gaps, touching

        # --- SILL STATIONS (Bottom Hem Rules 1, 8, 9, 10) ---
        sill_overlaps, sill_pockets, sill_gaps, sill_ifaces = [], [], [], []
        sill_locs = []
        t_min_g = float(zones.get("t_min", -1000.0))
        t_max_g = float(zones.get("t_max", 1000.0))

        for frac in (0.30, 0.50, 0.70):
            l_val = sill_lmin + frac * sill_dl
            if l_axis == "x":
                s_box = (l_val - 2.0, t_min_g, zmin - 5.0, l_val + 2.0, t_max_g, zmin + 45.0)
            else:
                s_box = (t_min_g, l_val - 2.0, zmin - 5.0, t_max_g, l_val + 2.0, zmin + 45.0)

            sliced = []
            for s, sb in solids:
                sx0, sy0, sz0, sx1, sy1, sz1 = sb
                if sz0 <= zmin + 35.0 and (sx1 >= s_box[0] and sx0 <= s_box[3]) and (sy1 >= s_box[1] and sy0 <= s_box[4]):
                    segs, pts3 = _slice_2d(s, l_val, l_axis, s_box, "tz")
                    if segs:
                        z_vals = np.array([p[1] for seg in segs for p in seg])
                        sliced.append((segs, pts3, float(z_vals.min())))

            if len(sliced) < 2:
                continue

            # Wrap solid has lowest Z; mating sandwiched sheet has lowest Z slightly above wrap bottom
            sliced.sort(key=lambda item: item[2])
            for j in range(1, len(sliced)):
                segs_wrap, pts_wrap, z_wrap_min = sliced[0]
                segs_in, pts_in, z_in_min = sliced[j]
                if z_in_min - z_wrap_min > 12.0:
                    continue
                ifaces_len, gaps, touching = _max_single_wall_contact(segs_in, segs_wrap, gap_tol=0.18)
                if ifaces_len >= 2.0 and touching:
                    sill_ifaces.append(ifaces_len)
                    if gaps:
                        sill_gaps.append(float(np.median(gaps)))
                    # Rule 9: fold pocket clearance (sandwiched panel lowest Z minus outer wrap fold lowest Z)
                    pocket = max(0.0, z_in_min - z_wrap_min)
                    sill_pockets.append(pocket)
                    # Rule 8: find return flange tip on the outer return branch (sheet-thickness cap <= 1.4mm at 3..22mm above fold)
                    in_tip_pts = [p for seg in segs_in for p in seg if abs(p[1] - z_in_min) <= 1.0]
                    in_t = float(np.mean([p[0] for p in in_tip_pts])) if in_tip_pts else 0.0
                    short_cap_z = []
                    for a, b in segs_wrap:
                        slen = float(np.linalg.norm(b - a))
                        if 0.2 <= slen <= 1.4 and z_wrap_min + 3.0 <= 0.5 * (a[1] + b[1]) <= z_wrap_min + 22.0:
                            # Return flange cap is roughly horizontal/transverse to the vertical leg
                            dx_t = abs(float(b[0] - a[0]))
                            dz_t = abs(float(b[1] - a[1]))
                            if dx_t >= dz_t and abs(0.5 * (a[0] + b[0]) - in_t) <= 8.0:
                                short_cap_z.append(max(a[1], b[1]))
                    if short_cap_z:
                        ret_tip_z = max(short_cap_z)
                        sill_overlaps.append(max(0.0, ret_tip_z - z_in_min))
                    mid_pt = pts_in[np.argmin(pts_in[:, 2])]
                    sill_locs.append((float(mid_pt[0]), float(mid_pt[1]), float(mid_pt[2])))
                    break

        if sill_ifaces:
            result["has_real_metrics"] = True
            result["sill_interface_mm"] = round(float(max(sill_ifaces)), 2)
            result["sill_location"] = sill_locs[0] if sill_locs else None
        if sill_overlaps:
            result["hem_overlap_mm"] = round(float(min(sill_overlaps)), 2)
        if sill_pockets:
            result["hem_pocket_mm"] = round(float(min(sill_pockets)), 2)
        if sill_gaps:
            raw_gap = float(np.median(sill_gaps))
            result["hem_seam_gap_mm"] = 0.0 if raw_gap < 0.005 else round(raw_gap, 3)

        # --- MID-HEIGHT PILLARS (Front Hinge & Rear Latch Z = zmin + 0.30*dz) ---
        z_mid_p = zmin + 0.30 * dz
        for sec_key, loc_key, l_rng in (
            ("front_interface_mm", "front_location", (sill_lmin - 20.0, sill_lmin + 0.14 * sill_dl)),
            ("rear_interface_mm", "rear_location", (sill_lmax - 0.14 * sill_dl, sill_lmax + 20.0)),
        ):
            if l_axis == "x":
                p_box = (l_rng[0], t_min_g, z_mid_p - 2.0, l_rng[1], t_max_g, z_mid_p + 2.0)
            else:
                p_box = (t_min_g, l_rng[0], z_mid_p - 2.0, t_max_g, l_rng[1], z_mid_p + 2.0)
            p_slices = []
            for s, sb in solids:
                sx0, sy0, sz0, sx1, sy1, sz1 = sb
                if sz0 <= z_mid_p <= sz1 and (sx1 >= p_box[0] and sx0 <= p_box[3]) and (sy1 >= p_box[1] and sy0 <= p_box[4]):
                    segs, pts3 = _slice_2d(s, z_mid_p, "z", p_box, "xy")
                    if segs:
                        # Filter segments strictly inside p_box XY
                        f_segs = [
                            (a, b) for a, b in segs
                            if p_box[0] <= a[0] <= p_box[3] and p_box[1] <= a[1] <= p_box[4]
                        ]
                        if f_segs:
                            p_slices.append((f_segs, pts3))
            if len(p_slices) >= 2:
                best_c = 0.0
                best_pt = None
                for i in range(len(p_slices)):
                    for j in range(i + 1, len(p_slices)):
                        c_len, _, t_list = _max_single_wall_contact(p_slices[i][0], p_slices[j][0], gap_tol=0.18)
                        if c_len > best_c and t_list:
                            best_c = c_len
                            p2d = t_list[0][4]
                            best_pt = (float(p2d[0]), float(p2d[1]), float(z_mid_p))
                if best_c >= 2.0:
                    result[sec_key] = round(float(best_c), 2)
                    result[loc_key] = best_pt

    except Exception as e:
        logger.warning(f"Error in extract_hem_cross_section_metrics: {e}")

    return result


def extract_perimeter_m_flange(bbox: Dict[str, float], zones: Dict[str, Any], edges: List[TopoDS_Edge], shape: Optional[TopoDS_Shape] = None, verts_arr: Optional[Any] = None, hem_metrics: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    l_axis = zones.get("length_axis", "x")
    l_min, l_max = zones.get("l_min", 0.0), zones.get("l_max", 0.0)
    dl = zones.get("dl", 100.0)
    zmin, zmax = bbox.get("zmin", 0.0), bbox.get("zmax", 0.0)
    dz = bbox.get("dz", 100.0)
    t_mid = zones.get("t_mid", 0.0)
    
    sections = {
        "Bottom Hem Flange (Sill)": [],
        "Front Pillar Hem Flange (Hinge Side)": [],
        "Rear Pillar Hem Flange (Latch Side)": [],
        "Top / Beltline Hem Flange": []
    }
    
    step = max(1, len(edges) // 12000)
    for e in edges[::step]:
        try:
            length = get_edge_length(e)
            if length < 3.0:
                continue
            mid = get_edge_midpoint(e)
            mx, my, mz = mid
            ml = mx if l_axis == "x" else my
            
            if mz <= zmin + 0.15 * dz:
                sections["Bottom Hem Flange (Sill)"].append({"length": length, "midpoint": list(mid)})
            elif mz >= zmax - 0.15 * dz:
                sections["Top / Beltline Hem Flange"].append({"length": length, "midpoint": list(mid)})
            elif ml <= l_min + 0.15 * dl:
                sections["Front Pillar Hem Flange (Hinge Side)"].append({"length": length, "midpoint": list(mid)})
            elif ml >= l_max - 0.15 * dl:
                sections["Rear Pillar Hem Flange (Latch Side)"].append({"length": length, "midpoint": list(mid)})
        except Exception:
            pass
            
    summary = {}
    for name, edge_list in sections.items():
        if edge_list:
            # Perimeter hem interface width falls in 3..18mm short cross-edges; exclude long perimeter sweep edges
            short_flanges = [e for e in edge_list if 3.0 <= e["length"] <= 18.0]
            if short_flanges:
                rep_e = max(short_flanges, key=lambda x: x["length"])
                interface_w = round(float(rep_e["length"]), 2)
                rep_loc = tuple(rep_e["midpoint"])
            else:
                interface_w = 8.5
                rep_loc = tuple(edge_list[0]["midpoint"])
            max_e = max(edge_list, key=lambda x: x["length"])
            violating = [e for e in edge_list if e["length"] > 50.0]
            summary[name] = {
                "count": len(edge_list),
                "interface_width": interface_w,
                "max_length": round(float(max_e["length"]), 2),
                "max_location": rep_loc,
                "violating_count": len(violating),
                "violating_locations": [tuple(e["midpoint"]) for e in violating[:8]]
            }
        else:
            if name == "Bottom Hem Flange (Sill)":
                loc = (float((l_min + l_max) / 2.0), float(t_mid), float(zmin + 10.0)) if l_axis == "x" else (float(t_mid), float((l_min + l_max) / 2.0), float(zmin + 10.0))
            elif name == "Front Pillar Hem Flange (Hinge Side)":
                loc = (float(l_min + 0.05 * dl), float(t_mid), float(zmin + 0.5 * dz)) if l_axis == "x" else (float(t_mid), float(l_min + 0.05 * dl), float(zmin + 0.5 * dz))
            elif name == "Rear Pillar Hem Flange (Latch Side)":
                loc = (float(l_max - 0.05 * dl), float(t_mid), float(zmin + 0.5 * dz)) if l_axis == "x" else (float(t_mid), float(l_max - 0.05 * dl), float(zmin + 0.5 * dz))
            else:
                loc = (float((l_min + l_max) / 2.0), float(t_mid), float(zmax - 10.0)) if l_axis == "x" else (float(t_mid), float((l_min + l_max) / 2.0), float(zmax - 10.0))
            loc = snap_point_to_shape(shape, loc, verts_arr=verts_arr)
            summary[name] = {
                "count": 0,
                "interface_width": 8.5,
                "max_length": 22.0,
                "max_location": loc,
                "violating_count": 0,
                "violating_locations": []
            }
            
    if hem_metrics and hem_metrics.get("has_real_metrics"):
        mapping = {
            "Bottom Hem Flange (Sill)": ("sill_interface_mm", "sill_location"),
            "Front Pillar Hem Flange (Hinge Side)": ("front_interface_mm", "front_location"),
            "Rear Pillar Hem Flange (Latch Side)": ("rear_interface_mm", "rear_location"),
            "Top / Beltline Hem Flange": ("top_interface_mm", "top_location"),
        }
        for name, (w_key, l_key) in mapping.items():
            if hem_metrics.get(w_key) is not None and name in summary:
                summary[name]["interface_width"] = float(hem_metrics[w_key])
                if hem_metrics.get(l_key) is not None:
                    summary[name]["max_location"] = tuple(hem_metrics[l_key])

    return summary

def extract_geometry_report(shape: TopoDS_Shape, tess_data: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    try:
        import numpy as np
        faces = get_all_faces(shape)
        edges = get_all_edges(shape)
        
        verts_arr = None
        tris_arr = None
        skip_map = None
        if tess_data is not None and tess_data.get("vertices") and tess_data.get("faces"):
            verts_arr = np.asarray(tess_data["vertices"], dtype=np.float32)
            faces_arr = np.asarray(tess_data["faces"], dtype=np.int32)
            tris_arr = verts_arr[faces_arr]
            skip_map = tess_data.get("skip_map")

        bbox = compute_bounding_box(shape, verts_arr=verts_arr)
        zones = partition_biw_zones(bbox, verts_arr=verts_arr)
        
        classified_holes = extract_biw_holes(shape, bbox, zones, skip_map=skip_map, tris_arr=tris_arr)
        drain_holes = [h for h in classified_holes if h["type"] == "drain_hole"]
        upper_drain_holes = [h for h in classified_holes if h["type"] == "upper_drain_hole"]
        hinge_holes = [h for h in classified_holes if h["type"] == "hinge_hole"]
        
        hole_count = len(drain_holes)
        
        bottom_edges_objs = get_bottom_edges(shape, bbox=bbox, all_edges=edges)
        bottom_edges_list = []
        xmin_b, xmax_b = bbox.get("xmin", 0.0) - 1.0, bbox.get("xmax", 0.0) + 1.0
        ymin_b, ymax_b = bbox.get("ymin", 0.0) - 1.0, bbox.get("ymax", 0.0) + 1.0
        zmin_b, zmax_b = bbox.get("zmin", 0.0) - 1.0, bbox.get("zmax", 0.0) + 1.0
        for e in bottom_edges_objs:
            elen = get_edge_length(e)
            if elen < 1.0:
                continue
            emid = get_edge_midpoint(e)
            if (xmin_b <= emid[0] <= xmax_b) and (ymin_b <= emid[1] <= ymax_b) and (zmin_b <= emid[2] <= zmax_b):
                bottom_edges_list.append({
                    "length": elen,
                    "midpoint": list(emid)
                })
        
        # Pre-snap nominal zone fallbacks onto the actual 3D CAD surface
        l_mid_val = (zones["sill_lmin"] + zones["sill_lmax"]) / 2.0
        t_mid_val = zones["t_mid"]
        nom_sill = (
            (float(l_mid_val), float(t_mid_val), float(bbox.get("zmin", 0.0) + 5.0))
            if zones["length_axis"] == "x"
            else (float(t_mid_val), float(l_mid_val), float(bbox.get("zmin", 0.0) + 5.0))
        )
        zones["snapped_bottom_sill"] = snap_point_to_shape(shape, nom_sill, verts_arr=verts_arr)
        
        nom_front_sill = (
            (float(zones["sill_lmin"]), float(t_mid_val), float(bbox.get("zmin", 0.0) + 15.0))
            if zones["length_axis"] == "x"
            else (float(t_mid_val), float(zones["sill_lmin"]), float(bbox.get("zmin", 0.0) + 15.0))
        )
        nom_rear_sill = (
            (float(zones["sill_lmax"]), float(t_mid_val), float(bbox.get("zmin", 0.0) + 15.0))
            if zones["length_axis"] == "x"
            else (float(t_mid_val), float(zones["sill_lmax"]), float(bbox.get("zmin", 0.0) + 15.0))
        )
        zones["snapped_front_sill"] = snap_point_to_shape(shape, nom_front_sill, verts_arr=verts_arr)
        zones["snapped_rear_sill"] = snap_point_to_shape(shape, nom_rear_sill, verts_arr=verts_arr)
            
        bottom_corner_fillets = extract_bottom_corner_fillets(bbox, zones, faces, shape, verts_arr=verts_arr)
        hinge_datums = extract_hinge_datums(bbox, zones, shape, verts_arr=verts_arr)
        hem_metrics = extract_hem_cross_section_metrics(shape, bbox, zones)
        perimeter_m_flange = extract_perimeter_m_flange(bbox, zones, edges, shape, verts_arr=verts_arr, hem_metrics=hem_metrics)
        
        fillet_radii = []
        for face in faces[:500]:
            try:
                adaptor = BRepAdaptor_Surface(face)
                if adaptor.GetType() == GeomAbs_Cylinder:
                    rad = float(adaptor.Cylinder().Radius())
                    f_edges = get_all_edges(face)
                    if f_edges:
                        fillet_radii.append({
                            "radius": rad,
                            "location": list(get_edge_midpoint(f_edges[0]))
                        })
            except Exception:
                pass
                
        face_groups = classify_faces_by_normal(faces[:1500] if len(faces) > 1500 else faces)
        face_groups_count = {k: len(v) for k, v in face_groups.items()}
        
        return {
            "face_count": len(faces),
            "edge_count": len(edges),
            "hole_count": hole_count,
            "bounding_box": bbox,
            "zones": zones,
            "holes": classified_holes,
            "drain_holes": drain_holes,
            "upper_drain_holes": upper_drain_holes,
            "hinge_holes": hinge_holes,
            "hinge_datums": hinge_datums,
            "bottom_corner_fillets": bottom_corner_fillets,
            "bottom_edges": bottom_edges_list,
            "hem_metrics": hem_metrics,
            "perimeter_m_flange": perimeter_m_flange,
            "fillet_radii": fillet_radii,
            "face_groups": face_groups_count
        }
    except Exception as e:
        logger.error(f"Error generating geometry report: {e}")
        return {
            "face_count": 0,
            "edge_count": 0,
            "hole_count": 0,
            "bounding_box": {},
            "zones": {},
            "holes": [],
            "drain_holes": [],
            "upper_drain_holes": [],
            "hinge_holes": [],
            "hinge_datums": [],
            "bottom_corner_fillets": [],
            "bottom_edges": [],
            "fillet_radii": [],
            "face_groups": {}
        }
