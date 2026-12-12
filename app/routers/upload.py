import uuid
import os
import json
import shutil
import hashlib
import logging
from fastapi import APIRouter, UploadFile, File, Form, BackgroundTasks, HTTPException

from app.config import settings
from app.models.job import Job, JobStatus
from app.models.dtm_result import DTMReport
from app.utils.file_handler import validate_file_extension, save_upload_file
from app.services.cad_parser import load_step_file, extract_geometry_report
from app.services.dtm_engine import run_all_rules
from app.services.mesh_converter import tessellate_shape, export_to_glb

logger = logging.getLogger(__name__)
router = APIRouter()

CACHE_VERSION = "v5"


def get_jobs():
    from app.main import jobs
    return jobs


def _compute_fast_fingerprint(file_path: str) -> str:
    """Fast SHA-256 fingerprint using file size + head/mid/tail 1MB slices (<0.05s on 250MB files)."""
    size = os.path.getsize(file_path)
    h = hashlib.sha256()
    h.update(str(size).encode("utf-8"))
    chunk = 1024 * 1024
    with open(file_path, "rb") as f:
        h.update(f.read(chunk))
        if size > chunk * 2:
            f.seek(size // 2)
            h.update(f.read(chunk))
        if size > chunk:
            f.seek(max(0, size - chunk))
            h.update(f.read(chunk))
    return h.hexdigest()[:16]


def process_cad_job(job_id: str, file_path: str, door_type: str):
    jobs = get_jobs()
    try:
        job = jobs[job_id]
        job.status = JobStatus.PROCESSING

        cache_dir = os.path.join(settings.output_dir, "_cache")
        os.makedirs(cache_dir, exist_ok=True)
        fp = _compute_fast_fingerprint(file_path)
        cache_glb = os.path.join(cache_dir, f"{fp}_{CACHE_VERSION}.glb")
        cache_json = os.path.join(cache_dir, f"{fp}_{CACHE_VERSION}_{door_type}.json")

        glb_path = os.path.join(settings.output_dir, f"{job_id}.glb")
        json_path = os.path.join(settings.output_dir, f"{job_id}.json")

        # Fast-path cache hit: instant copy (<0.2s) for repeat uploads of huge 200MB+ STEP assemblies
        if os.path.exists(cache_glb) and os.path.exists(cache_json):
            shutil.copy2(cache_glb, glb_path)
            with open(cache_json, "r", encoding="utf-8") as cf:
                cached = json.load(cf)
            report_dict = cached["dtm_report"]
            report_dict["job_id"] = job_id

            job.result = {
                "dtm_report": report_dict,
                "glb_url": f"/api/analysis/{job_id}/mesh"
            }
            job.status = JobStatus.COMPLETE
            with open(json_path, "w", encoding="utf-8") as jf:
                json.dump({
                    "dtm_report": report_dict,
                    "glb_url": f"/api/analysis/{job_id}/mesh",
                    "filename": job.filename,
                    "door_type": door_type
                }, jf, default=str)
            return

        # Single-pass CAD load & tessellation (avoids reading 240MB STEP twice)
        shape = load_step_file(file_path)
        tess_data = tessellate_shape(shape)

        geometry_report = extract_geometry_report(shape, tess_data=tess_data)
        dtm_report = run_all_rules(shape, geometry_report, job_id, door_type)

        export_to_glb(shape, glb_path, tessellated_data=tess_data, geometry_report=geometry_report)

        report_dump = dtm_report.model_dump()
        job.result = {
            "dtm_report": report_dump,
            "glb_url": f"/api/analysis/{job_id}/mesh"
        }
        job.status = JobStatus.COMPLETE

        try:
            payload = {
                "dtm_report": dtm_report.model_dump(mode="json"),
                "glb_url": f"/api/analysis/{job_id}/mesh",
                "filename": job.filename,
                "door_type": door_type
            }
            with open(json_path, "w", encoding="utf-8") as jf:
                json.dump(payload, jf, default=str)

            shutil.copy2(glb_path, cache_glb)
            with open(cache_json, "w", encoding="utf-8") as cf:
                json.dump(payload, cf, default=str)
        except Exception as se:
            logger.warning(f"Could not save result/cache json to disk: {se}")
    except Exception as e:
        logger.error(f"Job {job_id} failed: {e}")
        if job_id in jobs:
            jobs[job_id].status = JobStatus.FAILED
            jobs[job_id].result = {
                "error": str(e),
                "dtm_report": {
                    "job_id": job_id,
                    "door_type": door_type,
                    "rules": [],
                    "overall_status": "ERROR",
                    "pass_count": 0,
                    "fail_count": 0
                }
            }


@router.post("")
async def upload_step_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    door_type: str = Form("front")
):
    jobs = get_jobs()

    if not validate_file_extension(file.filename):
        raise HTTPException(status_code=400, detail="Invalid file extension. Only .stp or .step allowed.")

    if file.size and (file.size / (1024 * 1024) > settings.max_file_size_mb):
        raise HTTPException(status_code=413, detail=f"File too large. Max allowed is {settings.max_file_size_mb} MB.")

    job_id = str(uuid.uuid4())
    job = Job(id=job_id, filename=file.filename, door_type=door_type, status=JobStatus.PENDING)
    jobs[job_id] = job

    file_path = await save_upload_file(file, settings.upload_dir)

    background_tasks.add_task(process_cad_job, job_id, file_path, door_type)

    return {"job_id": job_id, "status": "PENDING", "message": "Processing started"}
