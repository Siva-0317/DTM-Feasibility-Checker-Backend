import os
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from app.config import settings

router = APIRouter()

def get_jobs():
    from app.main import jobs
    return jobs

@router.get("/{job_id}")
async def get_job_analysis(job_id: str):
    jobs = get_jobs()
    if job_id in jobs:
        return jobs[job_id]
        
    json_path = os.path.join(settings.output_dir, f"{job_id}.json")
    if os.path.exists(json_path):
        import json
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return {
                "id": job_id,
                "filename": data.get("filename", "model.step"),
                "door_type": data.get("door_type", "front"),
                "status": "COMPLETE",
                "result": data.get("result", data)
            }
            
    raise HTTPException(status_code=404, detail="Job not found")

@router.get("/{job_id}/mesh")
async def get_job_mesh(job_id: str):
    glb_path = os.path.join(settings.output_dir, f"{job_id}.glb")
    if os.path.exists(glb_path):
        return FileResponse(glb_path, media_type="model/gltf-binary", filename=f"{job_id}.glb", headers={"Access-Control-Allow-Origin": "*"})
        
    jobs = get_jobs()
    if job_id not in jobs:
        raise HTTPException(status_code=404, detail="Job not found")
        
    raise HTTPException(status_code=404, detail="Mesh file not found")
