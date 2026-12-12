from OCC.Core.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCylinder
from OCC.Core.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCC.Core.gp import gp_Pnt, gp_Ax2, gp_Dir
from OCC.Core.STEPControl import STEPControl_Writer, STEPControl_AsIs

print("Generating CAD geometry with holes...")
# Create a sheet metal plate: 800mm (X) x 600mm (Y) x 1.2mm (Z)
base_shape = BRepPrimAPI_MakeBox(800.0, 600.0, 1.2).Shape()

# Create 3 Cylinders to cut out drain holes (R=5.0)
cyl1 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(100, 50, -5), gp_Dir(0, 0, 1)), 5.0, 20.0).Shape()
cyl2 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(400, 50, -5), gp_Dir(0, 0, 1)), 5.0, 20.0).Shape()
cyl3 = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(700, 50, -5), gp_Dir(0, 0, 1)), 5.0, 20.0).Shape()

# Perform Boolean Cuts
cut1 = BRepAlgoAPI_Cut(base_shape, cyl1).Shape()
cut2 = BRepAlgoAPI_Cut(cut1, cyl2).Shape()
final_shape = BRepAlgoAPI_Cut(cut2, cyl3).Shape()

# Initialize the STEP Exporter
step_writer = STEPControl_Writer()
step_writer.Transfer(final_shape, STEPControl_AsIs)

# Save the file
output_filename = "test_upload_plate_holes.step"
status = step_writer.Write(output_filename)

if status == 1:
    print(f"Success! Test file saved as: {output_filename}")
else:
    print("Error generating STEP file.")