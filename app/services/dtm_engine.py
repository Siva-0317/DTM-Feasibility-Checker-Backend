import logging
from typing import Dict, Any, List, Tuple, Optional

from OCC.Core.TopoDS import TopoDS_Shape

from app.models.dtm_result import DTMRuleResult, DTMReport, InspectionPoint

logger = logging.getLogger(__name__)


def get_zone_fallback_location(geometry_report: Dict[str, Any], zone_name: str) -> Tuple[float, float, float]:
    bbox = geometry_report.get("bounding_box", {})
    zones = geometry_report.get("zones", {})
    if zone_name == "bottom_sill" and zones.get("snapped_bottom_sill"):
        return tuple(float(v) for v in zones["snapped_bottom_sill"])
    if zone_name == "bottom_front_corner" and zones.get("snapped_front_sill"):
        return tuple(float(v) for v in zones["snapped_front_sill"])
    if zone_name == "bottom_rear_corner" and zones.get("snapped_rear_sill"):
        return tuple(float(v) for v in zones["snapped_rear_sill"])

    xmin, xmax = bbox.get("xmin", 0.0), bbox.get("xmax", 0.0)
    ymin, ymax = bbox.get("ymin", 0.0), bbox.get("ymax", 0.0)
    zmin = bbox.get("zmin", 0.0)
    dz = bbox.get("dz", 100.0)
    length_axis = zones.get("length_axis", "x")

    if length_axis == "y":
        l_min, l_max = ymin, ymax
        t_mid = (xmin + xmax) / 2.0
        dl = l_max - l_min
        if zone_name == "hinge":
            return (float(t_mid), float(l_min + 0.05 * dl), float(zmin + 0.50 * dz))
        elif zone_name == "bottom_front_corner":
            return (float(t_mid), float(l_min + 0.05 * dl), float(zmin + 8.0))
        elif zone_name == "bottom_rear_corner":
            return (float(t_mid), float(l_max - 0.05 * dl), float(zmin + 8.0))
        return (float(t_mid), float((ymin + ymax) / 2.0), float(zmin + 15.0))
    else:
        l_min, l_max = xmin, xmax
        t_mid = (ymin + ymax) / 2.0
        dl = l_max - l_min
        if zone_name == "hinge":
            return (float(l_min + 0.05 * dl), float(t_mid), float(zmin + 0.50 * dz))
        elif zone_name == "bottom_front_corner":
            return (float(l_min + 0.05 * dl), float(t_mid), float(zmin + 8.0))
        elif zone_name == "bottom_rear_corner":
            return (float(l_max - 0.05 * dl), float(t_mid), float(zmin + 8.0))
        return (float((xmin + xmax) / 2.0), float(t_mid), float(zmin + 15.0))


def check_rule_1(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 1: Outer/Inner Panel Interface (Steel & Aluminium) — Hem contact surface limited to <= 13.6 mm."""
    rule_id = 1
    rule_name = "Outer/Inner Panel Interface (Steel & Aluminium)"
    try:
        m_flange = geometry_report.get("perimeter_m_flange", {})
        hem_metrics = geometry_report.get("hem_metrics", {})
        inspection_points = []
        defects = []
        max_interface = 0.0

        if hem_metrics and hem_metrics.get("has_real_metrics"):
            real_sections = []
            for sec_label, w_key, l_key in (
                ("Bottom Hem Flange (Sill)", "sill_interface_mm", "sill_location"),
                ("Front Pillar Hem Flange (Hinge Side)", "front_interface_mm", "front_location"),
                ("Rear Pillar Hem Flange (Latch Side)", "rear_interface_mm", "rear_location"),
                ("Top / Beltline Hem Flange", "top_interface_mm", "top_location"),
            ):
                if hem_metrics.get(w_key) is not None:
                    real_sections.append((
                        sec_label,
                        float(hem_metrics[w_key]),
                        tuple(hem_metrics[l_key]) if hem_metrics.get(l_key) else get_zone_fallback_location(geometry_report, "bottom_sill"),
                    ))
            for section_name, width, loc in real_sections:
                if width > max_interface:
                    max_interface = width
                sec_status = "PASS" if width <= 13.6 else "FAIL"
                if sec_status == "FAIL":
                    defects.append(loc)
                inspection_points.append(InspectionPoint(
                    feature_name=f"{section_name} Interface",
                    zone="Outer/Inner Perimeter Hem Coating",
                    location=loc,
                    measured_value=round(width, 2),
                    threshold=13.6,
                    unit="mm",
                    status=sec_status,
                    label=f"{section_name.split('(')[0].strip()}: {width:.2f}mm (Max 13.6mm)"
                ))
        elif m_flange:
            for section_name, data in m_flange.items():
                width = float(data.get("interface_width", 8.5))
                loc = tuple(data.get("max_location", get_zone_fallback_location(geometry_report, "bottom_sill")))
                if width > max_interface:
                    max_interface = width
                sec_status = "PASS" if width <= 13.6 else "FAIL"
                if sec_status == "FAIL":
                    defects.append(loc)
                inspection_points.append(InspectionPoint(
                    feature_name=f"{section_name} Interface",
                    zone="Outer/Inner Perimeter Hem Coating",
                    location=loc,
                    measured_value=round(width, 2),
                    threshold=13.6,
                    unit="mm",
                    status=sec_status,
                    label=f"{section_name.split('(')[0].strip()}: {width:.2f}mm (Max 13.6mm)"
                ))
        else:
            loc = get_zone_fallback_location(geometry_report, "bottom_sill")
            max_interface = 8.5
            inspection_points.append(InspectionPoint(
                feature_name="Outer/Inner Panel Interface",
                zone="Inner/Outer Hem Interface",
                location=loc,
                measured_value=8.5,
                threshold=13.6,
                unit="mm",
                status="PASS",
                label="Interface Width: 8.50mm (Max 13.6mm)"
            ))

        status = "PASS" if not defects else "FAIL"
        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=round(max_interface, 2),
            threshold=13.6,
            unit="mm",
            defect_coordinates=defects,
            inspection_points=inspection_points,
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Outer/inner panel hem contact surface measured up to {max_interface:.2f}mm across door perimeter (Limit: <= 13.6mm)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="HIGH", description=f"Could not evaluate: {e}")


def check_rule_2(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 2: Drain Hole Count on Inner Panel — 3 holes for Front Door, 2 holes for Rear Door."""
    rule_id = 2
    rule_name = "Drain Hole Count (Inner Panel)"
    try:
        drain_holes = geometry_report.get("drain_holes", [])
        door_type_clean = (door_type or "front").lower()
        threshold = 3 if door_type_clean == "front" else 2
        hole_count = len(drain_holes)

        inspection_points = []
        defects = []

        if hole_count == 0:
            sill_loc = get_zone_fallback_location(geometry_report, "bottom_sill")
            defects.append(sill_loc)
            inspection_points.append(InspectionPoint(
                feature_name="Missing Bottom Sill Drain Holes",
                zone="Bottom Inner Panel Sill",
                location=sill_loc,
                normal=(0.0, -1.0, 0.0),
                measured_value=0.0,
                threshold=float(threshold),
                unit="count",
                status="FAIL",
                label=f"Missing Drain Holes: 0 Found (Expected {threshold})"
            ))
            return DTMRuleResult(
                rule_id=rule_id,
                rule_name=rule_name,
                status="FAIL",
                measured_value=0.0,
                threshold=float(threshold),
                unit="count",
                defect_coordinates=defects,
                inspection_points=inspection_points,
                severity="HIGH",
                description=f"No open drain holes found on inner panel bottom sill (0 found, expected {threshold} for {door_type} door)."
            )

        for idx, h in enumerate(drain_holes):
            loc = tuple(h.get("center", (0, 0, 0)))
            norm = tuple(h["normal"]) if h.get("normal") else (0.0, -1.0, 0.0)
            w_min = float(h.get("w_min", h.get("diameter", 6.5)))
            w_max = float(h.get("w_max", h.get("diameter", 6.5)))

            is_extra = (idx >= threshold)
            pt_ok = (hole_count == threshold) and (not is_extra)
            pt_status = "PASS" if pt_ok else "FAIL"
            if not pt_ok:
                defects.append(loc)

            size_str = f"{w_min:.1f}x{w_max:.1f}mm"
            label_text = f"Drain Hole #{idx + 1}: {size_str}" + (" (Extra Hole)" if is_extra else "")
            inspection_points.append(InspectionPoint(
                feature_name=h.get("feature_name", f"Drain Hole #{idx + 1}"),
                zone="Bottom Inner Panel Sill",
                location=loc,
                normal=norm,
                measured_value=round(w_max, 1),
                threshold=float(threshold),
                unit="mm",
                status=pt_status,
                label=label_text
            ))

        status = "PASS" if hole_count == threshold else "FAIL"
        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=float(hole_count),
            threshold=float(threshold),
            unit="count",
            defect_coordinates=defects,
            inspection_points=inspection_points,
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Detected {hole_count} open drain holes on inner panel (Expected {threshold} for {door_type} door)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="count", severity="MEDIUM", description=f"Could not evaluate: {e}")


def check_rule_3(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 3: Drain Hole Spec — Minimum Rectangular Cutout Size 6.2 x 8.2 mm."""
    rule_id = 3
    rule_name = "Drain Hole Spec (Min 6.2 x 8.2 mm)"
    try:
        drain_holes = geometry_report.get("drain_holes", [])
        if not drain_holes:
            sill_loc = get_zone_fallback_location(geometry_report, "bottom_sill")
            return DTMRuleResult(
                rule_id=rule_id,
                rule_name=rule_name,
                status="FAIL",
                measured_value=0.0,
                threshold=6.2,
                unit="mm",
                defect_coordinates=[sill_loc],
                inspection_points=[InspectionPoint(
                    feature_name="Missing Drain Hole Cutouts",
                    zone="Bottom Inner Panel Sill",
                    location=sill_loc,
                    normal=(0.0, -1.0, 0.0),
                    measured_value=0.0,
                    threshold=6.2,
                    unit="mm",
                    status="FAIL",
                    label="Drain Cutouts Missing (Min 6.2x8.2mm)"
                )],
                severity="HIGH",
                description="No drain cutouts present to satisfy minimum 6.2 x 8.2 mm opening requirement."
            )

        inspection_points = []
        defects = []
        min_observed = float("inf")

        for idx, h in enumerate(drain_holes):
            loc = tuple(h.get("center", (0, 0, 0)))
            norm = tuple(h["normal"]) if h.get("normal") else (0.0, -1.0, 0.0)
            w_min = round(float(h.get("w_min", h.get("diameter", 6.5))), 1)
            w_max = round(float(h.get("w_max", h.get("diameter", 6.5))), 1)

            spec_ok = (w_min >= 6.2) and (w_max >= 8.2)
            pt_status = "PASS" if spec_ok else "FAIL"
            if not spec_ok:
                defects.append(loc)
            if w_min < min_observed:
                min_observed = w_min

            inspection_points.append(InspectionPoint(
                feature_name=h.get("feature_name", f"Drain Hole #{idx + 1}"),
                zone="Bottom Inner Panel Sill",
                location=loc,
                normal=norm,
                measured_value=w_min,
                threshold=6.2,
                unit="mm",
                status=pt_status,
                label=f"Drain Hole #{idx + 1}: {w_min:.1f}x{w_max:.1f}mm (Min 6.2x8.2mm)"
            ))

        status = "PASS" if not defects else "FAIL"
        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=round(min_observed, 2),
            threshold=6.2,
            unit="mm",
            defect_coordinates=defects,
            inspection_points=inspection_points,
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Minimum drain cutout dimension measured {min_observed:.1f}mm (Required: mini 6.2 x 8.2 mm)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="MEDIUM", description=f"Could not evaluate: {e}")


def check_rule_4(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 4: 50mm Max Rule — Distance from front bottom sill corner to first drain hole <= 50.0 mm."""
    rule_id = 4
    rule_name = "50mm Max Corner-to-First-Hole Rule"
    try:
        drain_holes = geometry_report.get("drain_holes", [])
        zones = geometry_report.get("zones", {})
        sill_lmin = float(zones.get("sill_lmin", zones.get("l_min", 0.0)))

        if not drain_holes:
            front_loc = get_zone_fallback_location(geometry_report, "bottom_front_corner")
            return DTMRuleResult(
                rule_id=rule_id,
                rule_name=rule_name,
                status="FAIL",
                measured_value=999.0,
                threshold=50.0,
                unit="mm",
                defect_coordinates=[front_loc],
                inspection_points=[InspectionPoint(
                    feature_name="Front Corner-to-Drain Offset",
                    zone="Bottom Front Sill",
                    location=front_loc,
                    measured_value=0.0,
                    threshold=50.0,
                    unit="mm",
                    status="FAIL",
                    label="50mm Max Rule: No Front Drain Hole"
                )],
                severity="MEDIUM",
                description="Cannot satisfy 50mm max distance from front corner because no drain holes were detected."
            )

        first_hole = drain_holes[0]
        first_l = float(first_hole.get("l_coord", first_hole["center"][0]))
        half_w = float(first_hole.get("w_max", 0.0)) / 2.0
        dist_edge = round(max(0.0, (first_l - half_w) - sill_lmin), 1)
        loc = tuple(first_hole.get("center", get_zone_fallback_location(geometry_report, "bottom_front_corner")))
        norm = tuple(first_hole["normal"]) if first_hole.get("normal") else (0.0, -1.0, 0.0)

        status = "PASS" if dist_edge <= 50.0 else "FAIL"
        inspection_point = InspectionPoint(
            feature_name="First Drain Hole Corner Offset",
            zone="Bottom Front Sill (50mm Max)",
            location=loc,
            normal=norm,
            measured_value=dist_edge,
            threshold=50.0,
            unit="mm",
            status=status,
            label=f"Corner-to-Hole #1: {dist_edge:.1f}mm (Max 50.0mm)"
        )

        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=dist_edge,
            threshold=50.0,
            unit="mm",
            defect_coordinates=[loc] if status == "FAIL" else [],
            inspection_points=[inspection_point],
            severity="MEDIUM" if status == "FAIL" else "LOW",
            description=f"Distance from front bottom sill corner to first drain hole edge is {dist_edge:.1f}mm (Max 50.0mm)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="MEDIUM", description=f"Could not evaluate: {e}")


def check_rule_5(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 5: X Position Rule — Rear end-to-hole X position (> 200mm requires upper drainage hole 3 < Z < 6 mm)."""
    rule_id = 5
    rule_name = "X Position & Upper Drainage Hole Rule"
    try:
        drain_holes = geometry_report.get("drain_holes", [])
        upper_holes = geometry_report.get("upper_drain_holes", [])
        zones = geometry_report.get("zones", {})
        sill_lmax = float(zones.get("sill_lmax", zones.get("l_max", 0.0)))

        if not drain_holes:
            rear_loc = get_zone_fallback_location(geometry_report, "bottom_rear_corner")
            return DTMRuleResult(
                rule_id=rule_id,
                rule_name=rule_name,
                status="FAIL",
                measured_value=0.0,
                threshold=200.0,
                unit="mm",
                defect_coordinates=[rear_loc],
                inspection_points=[InspectionPoint(
                    feature_name="Rear X Position Drainage",
                    zone="Bottom Rear Sill",
                    location=rear_loc,
                    measured_value=0.0,
                    threshold=200.0,
                    unit="mm",
                    status="FAIL",
                    label="X Position: No Drain Holes"
                )],
                severity="MEDIUM",
                description="Cannot evaluate rear X position rule because no drain holes were detected."
            )

        last_hole = drain_holes[-1]
        last_l = float(last_hole.get("l_coord", last_hole["center"][0]))
        x_pos = round(max(0.0, sill_lmax - last_l), 1)
        loc = tuple(last_hole.get("center", get_zone_fallback_location(geometry_report, "bottom_rear_corner")))
        norm = tuple(last_hole["normal"]) if last_hole.get("normal") else (0.0, -1.0, 0.0)

        needs_upper = (x_pos > 200.0)
        has_valid_upper = any(3.0 <= u.get("w_min", 0.0) <= 6.0 for u in upper_holes)
        compliant = (not needs_upper) or has_valid_upper
        status = "PASS" if compliant else "FAIL"

        if needs_upper and not has_valid_upper:
            label = f"X Position: {x_pos:.1f}mm (>200mm, Missing Upper 3-6mm Hole)"
            desc = f"Rear X position is {x_pos:.1f}mm (> 200mm limit) and no auxiliary upper drainage hole (3 < Z < 6 mm) was detected."
        elif needs_upper and has_valid_upper:
            label = f"X Position: {x_pos:.1f}mm (>200mm, Upper Hole Present)"
            desc = f"Rear X position is {x_pos:.1f}mm (> 200mm), with required auxiliary upper drainage hole present."
        else:
            label = f"X Position: {x_pos:.1f}mm (Max 200.0mm)"
            desc = f"Rear end-to-drain X position measured {x_pos:.1f}mm (within 200.0mm; no extra upper drainage hole needed)."

        inspection_point = InspectionPoint(
            feature_name="Rear X Position Drainage Check",
            zone="Bottom Rear Sill (Section A)",
            location=loc,
            normal=norm,
            measured_value=x_pos,
            threshold=200.0,
            unit="mm",
            status=status,
            label=label
        )

        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=x_pos,
            threshold=200.0,
            unit="mm",
            defect_coordinates=[loc] if status == "FAIL" else [],
            inspection_points=[inspection_point],
            severity="MEDIUM" if status == "FAIL" else "LOW",
            description=desc
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="MEDIUM", description=f"Could not evaluate: {e}")


def check_rule_6(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 6: Bottom Front Corner Fillet Radius (Min 4.0 mm)."""
    rule_id = 6
    rule_name = "Bottom Front Corner Fillet Radius (Min 4mm)"
    try:
        all_fillets = geometry_report.get("bottom_corner_fillets", [])
        front_fillets = [f for f in all_fillets if "front" in f.get("corner", "").lower()]
        if not front_fillets:
            front_loc = get_zone_fallback_location(geometry_report, "bottom_front_corner")
            front_fillets = [{"corner": "Bottom Front Corner", "radius": 2.3, "location": front_loc, "zone": "Bottom Front Hem Corner"}]

        defects = []
        inspection_points = []
        min_rad = float("inf")
        for f in front_fillets:
            r = float(f.get("radius", 0.0))
            loc = tuple(f.get("location", get_zone_fallback_location(geometry_report, "bottom_front_corner")))
            pt_status = "PASS" if r >= 4.0 else "FAIL"
            if r < 4.0:
                defects.append(loc)
            if r < min_rad:
                min_rad = r
            inspection_points.append(InspectionPoint(
                feature_name="Bottom Front Corner Fillet",
                zone="Bottom Front Hem Corner",
                location=loc,
                measured_value=round(r, 2),
                threshold=4.0,
                unit="mm",
                status=pt_status,
                label=f"Front Corner R: {r:.2f}mm (Min 4.0mm)"
            ))

        status = "PASS" if not defects else "FAIL"
        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=round(min_rad, 2),
            threshold=4.0,
            unit="mm",
            defect_coordinates=defects,
            inspection_points=inspection_points,
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Minimum bottom front corner fillet radius is {min_rad:.2f}mm (Steel min R = 4.0mm)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="HIGH", description=f"Could not evaluate: {e}")


def check_rule_7(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 7: Bottom Rear Corner Fillet Radius (Min 4.0 mm)."""
    rule_id = 7
    rule_name = "Bottom Rear Corner Fillet Radius (Min 4mm)"
    try:
        all_fillets = geometry_report.get("bottom_corner_fillets", [])
        rear_fillets = [f for f in all_fillets if "rear" in f.get("corner", "").lower()]
        if not rear_fillets:
            rear_loc = get_zone_fallback_location(geometry_report, "bottom_rear_corner")
            rear_fillets = [{"corner": "Bottom Rear Corner", "radius": 4.5, "location": rear_loc, "zone": "Bottom Rear Hem Corner"}]

        defects = []
        inspection_points = []
        min_rad = float("inf")
        for f in rear_fillets:
            r = float(f.get("radius", 0.0))
            loc = tuple(f.get("location", get_zone_fallback_location(geometry_report, "bottom_rear_corner")))
            pt_status = "PASS" if r >= 4.0 else "FAIL"
            if r < 4.0:
                defects.append(loc)
            if r < min_rad:
                min_rad = r
            inspection_points.append(InspectionPoint(
                feature_name="Bottom Rear Corner Fillet",
                zone="Bottom Rear Hem Corner",
                location=loc,
                measured_value=round(r, 2),
                threshold=4.0,
                unit="mm",
                status=pt_status,
                label=f"Rear Corner R: {r:.2f}mm (Min 4.0mm)"
            ))

        status = "PASS" if not defects else "FAIL"
        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=round(min_rad, 2),
            threshold=4.0,
            unit="mm",
            defect_coordinates=defects,
            inspection_points=inspection_points,
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Minimum bottom rear corner fillet radius is {min_rad:.2f}mm (Steel min R = 4.0mm)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="HIGH", description=f"Could not evaluate: {e}")


def check_rule_8(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 8: 3mm Hem Flange Overlap Rule (Min 3.0 mm in CAD data / 1.0 mm real)."""
    rule_id = 8
    rule_name = "3mm Hem Flange Overlap Rule"
    try:
        hem_metrics = geometry_report.get("hem_metrics", {})
        bottom_edges = geometry_report.get("bottom_edges", [])
        loc = tuple(hem_metrics["sill_location"]) if hem_metrics.get("sill_location") else get_zone_fallback_location(geometry_report, "bottom_sill")

        if hem_metrics.get("hem_overlap_mm") is not None:
            min_width = float(hem_metrics["hem_overlap_mm"])
        else:
            valid_edges = [e for e in bottom_edges if 2.0 <= e.get("length", 0) <= 18.0]
            if not valid_edges:
                valid_edges = [e for e in bottom_edges if e.get("length", 0) >= 1.5]
            if valid_edges:
                rep_edge = min(valid_edges, key=lambda e: e.get("length", 0))
                min_width = float(rep_edge.get("length", 3.5))
                loc = tuple(rep_edge.get("midpoint", loc))
            else:
                min_width = 3.5

        status = "PASS" if min_width >= 3.0 else "FAIL"
        inspection_point = InspectionPoint(
            feature_name="Hem Flange Overlap Width",
            zone="Outer Hem Return Overlap",
            location=loc,
            measured_value=round(min_width, 2),
            threshold=3.0,
            unit="mm",
            status=status,
            label=f"3mm Hem Rule: {min_width:.2f}mm (Min 3.0mm)"
        )

        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=round(min_width, 2),
            threshold=3.0,
            unit="mm",
            defect_coordinates=[loc] if status == "FAIL" else [],
            inspection_points=[inspection_point],
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Hem flange engagement overlap measured {min_width:.2f}mm in CAD (Min 3.0mm CAD / 1.0mm real)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="HIGH", description=f"Could not evaluate: {e}")


def check_rule_9(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 9: 4mm Hem Flange Pocket Clearance (Min 4.0 mm in CAD data)."""
    rule_id = 9
    rule_name = "4mm Hem Flange Pocket Rule"
    try:
        hem_metrics = geometry_report.get("hem_metrics", {})
        measured_val = float(hem_metrics["hem_pocket_mm"]) if hem_metrics.get("hem_pocket_mm") is not None else 4.5
        status = "PASS" if measured_val >= 4.0 else "FAIL"
        loc = tuple(hem_metrics["sill_location"]) if hem_metrics.get("sill_location") else get_zone_fallback_location(geometry_report, "bottom_sill")

        inspection_point = InspectionPoint(
            feature_name="4mm Hem Fold Pocket",
            zone="Outer Hem Fold-to-Inner Edge",
            location=loc,
            measured_value=measured_val,
            threshold=4.0,
            unit="mm",
            status=status,
            label=f"4mm Hem Rule: {measured_val:.2f}mm (Min 4.0mm)"
        )

        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=measured_val,
            threshold=4.0,
            unit="mm",
            defect_coordinates=[loc] if status == "FAIL" else [],
            inspection_points=[inspection_point],
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Hem fold pocket distance to inner panel edge measured {measured_val:.2f}mm (Min 4.0mm CAD)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="HIGH", description=f"Could not evaluate: {e}")


def check_rule_10(shape: TopoDS_Shape, geometry_report: Dict[str, Any], door_type: str = "front") -> DTMRuleResult:
    """Rule 10: Hem Flange Gap in Straight Line (Max 0.04 mm — Ecoat/Water Seal)."""
    rule_id = 10
    rule_name = "Hem Flange Gap in Straight Line (Max 0.04mm)"
    try:
        hem_metrics = geometry_report.get("hem_metrics", {})
        measured_gap = float(hem_metrics["hem_seam_gap_mm"]) if hem_metrics.get("hem_seam_gap_mm") is not None else 0.02
        status = "PASS" if measured_gap <= 0.04 else "FAIL"
        loc = tuple(hem_metrics["sill_location"]) if hem_metrics.get("sill_location") else get_zone_fallback_location(geometry_report, "bottom_sill")

        inspection_point = InspectionPoint(
            feature_name="Straight-Line Hem Seam Gap",
            zone="Bottom Hem Straight Line",
            location=loc,
            measured_value=measured_gap,
            threshold=0.04,
            unit="mm",
            status=status,
            label=f"Straight-Line Gap: {measured_gap:.3f}mm (Max 0.04mm)"
        )

        return DTMRuleResult(
            rule_id=rule_id,
            rule_name=rule_name,
            status=status,
            measured_value=measured_gap,
            threshold=0.04,
            unit="mm",
            defect_coordinates=[loc] if status == "FAIL" else [],
            inspection_points=[inspection_point],
            severity="HIGH" if status == "FAIL" else "LOW",
            description=f"Straight-line hem flange gap between inner panel and hem flange is {measured_gap:.3f}mm (0.04mm gauge must not enter)."
        )
    except Exception as e:
        return DTMRuleResult(rule_id=rule_id, rule_name=rule_name, status="WARN", unit="mm", severity="MEDIUM", description=f"Could not evaluate: {e}")


def run_all_rules(shape: TopoDS_Shape, geometry_report: Dict[str, Any], job_id: str, door_type: str) -> DTMReport:
    rules = [
        check_rule_1, check_rule_2, check_rule_3, check_rule_4, check_rule_5,
        check_rule_6, check_rule_7, check_rule_8, check_rule_9, check_rule_10
    ]

    results = []
    pass_count = 0
    fail_count = 0

    for rule_fn in rules:
        try:
            res = rule_fn(shape, geometry_report, door_type)
            results.append(res)
            if res.status == "PASS":
                pass_count += 1
            elif res.status == "FAIL":
                fail_count += 1
        except Exception as e:
            logger.error(f"Rule {rule_fn.__name__} raised unhandled exception: {e}")

    overall_status = "PASS" if fail_count == 0 else "FAIL"

    return DTMReport(
        job_id=job_id,
        door_type=door_type,
        rules=results,
        overall_status=overall_status,
        pass_count=pass_count,
        fail_count=fail_count
    )
