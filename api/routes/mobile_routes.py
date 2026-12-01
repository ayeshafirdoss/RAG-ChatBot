import logging
import shutil
import asyncio
import json
from pathlib import Path
from typing import Optional
try:
    import pandas as pd
except Exception:  # pragma: no cover
    pd = None  # type: ignore
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, BackgroundTasks, Depends
from fastapi.responses import JSONResponse, FileResponse

from services.mobile_import_service import MobileImportService
from repositories.mobile_job_repository import MobileJobRepository
from services.redis_service import get_redis_service
from repositories.query_builder import get_query_builder
from repositories.mobile_list_repository import MobileListRepository
from repositories.mobile_repository import MobileRepository
from repositories.campaign_repository import CampaignRepository
from repositories.tenant_repository import TenantRepository
from api.dependencies.tenant_dependencies import get_tenant_context, require_tenant_id
from api.constants.status_codes import (
    LK003, LK004, LK100, LK101, LK102, LK105, LK200, LK301, LK302
)
from utils.datetime_utc import to_utc_iso

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(get_tenant_context)])
redis_service = get_redis_service()
tenant_repo = TenantRepository()

UPLOAD_DIR = Path("/var/www/html/livekit/database/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

def _quick_validate_upload(
    file_path: Path,
    file_extension: str,
) -> tuple[bool, str]:
    """
    Fast validation for huge uploads:
    - verify required header 'mobile_number' for CSV/Excel
    - verify at least 1 data row/line exists
    Avoids scanning the entire file before returning 202.
    Full validation happens during background processing.
    """
    ext = (file_extension or "").lower()
    if ext == ".txt":
        try:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                for line in f:
                    if (line or "").strip():
                        return True, "OK"
        except Exception:
            return False, "File is unreadable"
        return False, "File is empty. Please upload a file with at least one row."

    if ext in (".csv", ".xlsx", ".xls"):
        if pd is None:
            return False, "Server is missing dependency 'pandas' for CSV/Excel."
        try:
            if ext == ".csv":
                df = pd.read_csv(file_path, nrows=1, dtype=str, keep_default_na=False)
            else:
                df = pd.read_excel(file_path, nrows=1, dtype=str, keep_default_na=False)
        except Exception as e:
            msg = str(e)
            if "openpyxl" in msg.lower() or "xlrd" in msg.lower():
                msg = "Excel support is not installed on the server. Please install 'openpyxl' for .xlsx and 'xlrd' for .xls."
            return False, f"File is unreadable or empty: {msg}"

        # NOTE: pandas returns an Index for df.columns; don't use boolean checks (`or []`)
        # because Index truthiness is ambiguous.
        cols_raw = getattr(df, "columns", None)
        cols = [str(c) for c in (list(cols_raw) if cols_raw is not None else [])]
        if not any(c.strip().lower() == "mobile_number" for c in cols):
            return False, "Invalid file header. Required column 'mobile_number' is missing (case-insensitive)."
        if int(len(df.index)) <= 0:
            return False, "File has header but no data rows."
        return True, "OK"

    return False, f"Unsupported file type: {ext}"


def _ensure_campaign_access(campaign_id: int, tenant_id: str) -> None:
    if not tenant_repo.campaign_belongs_to_tenant(campaign_id, tenant_id):
        raise HTTPException(status_code=403, detail="Campaign not accessible for this tenant")


def _ensure_list_access(list_id: int, tenant_id: str) -> None:
    if not tenant_repo.list_belongs_to_tenant(list_id, tenant_id):
        raise HTTPException(status_code=404, detail="List not found")


def _ensure_job_access(job_id: int, tenant_id: str) -> None:
    if not tenant_repo.job_belongs_to_tenant(job_id, tenant_id):
        raise HTTPException(status_code=404, detail="Job not found")


async def process_file_background(
    job_id: int,
    file_path: Path,
    file_extension: str,
    campaign_id: int,
    list_id: Optional[int],
    mobile_column: Optional[str],
    mapping: Optional[dict],
    duplicate_check: bool
):
    try:
        mobile_service = MobileImportService()
        
        if file_extension == '.csv':
            await mobile_service.process_csv_file(
                file_path=file_path,
                job_id=job_id,
                campaign_id=campaign_id,
                list_id=list_id,
                mobile_column=mobile_column,
                mapping=mapping,
                duplicate_check=duplicate_check
            )
        elif file_extension in ('.xlsx', '.xls'):
            await mobile_service.process_excel_file(
                file_path=file_path,
                job_id=job_id,
                campaign_id=campaign_id,
                list_id=list_id,
                mobile_column=mobile_column,
                mapping=mapping,
                duplicate_check=duplicate_check
            )
        else:
            await mobile_service.process_txt_file(
                file_path=file_path,
                job_id=job_id,
                campaign_id=campaign_id,
                list_id=list_id,
                mapping=mapping,
                duplicate_check=duplicate_check
            )
    except Exception as e:
        logger.error(f"Error in background processing for job {job_id}: {e}", exc_info=True)
        job_repo = MobileJobRepository()
        await job_repo.update_job_status(
            job_id=job_id,
            status="failed",
            error_message=str(e)
        )


@router.post("/api/v1/mobile-numbers/upload", tags=["Mobile Numbers"])
async def upload_mobile_numbers_file(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="CSV, Excel, or TXT file containing mobile numbers"),
    campaign_id: int = Form(..., description="Campaign ID (required)"),
    list_name: str = Form(..., description="List name (required)"),
    list_active: bool = Form(True, description="List active status"),
    start_time: Optional[str] = Form(None, description="Start time (HH:MM)"),
    end_time: Optional[str] = Form(None, description="End time (HH:MM)"),
    multiple_dialing: bool = Form(False, description="Allow multiple dialing"),
    duplicate_check: bool = Form(False, description="If true, skip duplicate mobile numbers"),
    mobile_column: Optional[str] = Form(None, description="Column name for mobile numbers (CSV only, auto-detect if not provided)"),
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        _ensure_campaign_access(campaign_id, tenant_id)
        if not file.filename:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK100,
                    "message": "Filename is required",
                    "error": "Filename is required"
                }
            )
        
        file_extension = Path(file.filename).suffix.lower()
        if file_extension not in ['.csv', '.txt', '.xlsx', '.xls']:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK101,
                    "message": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}",
                    "error": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}"
                }
            )
        
        allowed_content_types = {
            '.csv': ['text/csv', 'application/csv', 'text/plain', 'application/vnd.ms-excel'],
            '.txt': ['text/plain', 'text/txt'],
            '.xlsx': ['application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', 'application/octet-stream'],
            '.xls': ['application/vnd.ms-excel', 'application/octet-stream'],
        }
        
        content_type = file.content_type or ''
        if content_type and content_type not in allowed_content_types.get(file_extension, []):
            logger.warning(f"Content type mismatch: {content_type} for extension {file_extension}")
        
        campaign_repository = CampaignRepository()
        if not await campaign_repository.campaign_exists(campaign_id):
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK102,
                    "message": f"Campaign ID {campaign_id} does not exist",
                    "error": f"Campaign ID {campaign_id} does not exist"
                }
            )
        
        temp_file_path = UPLOAD_DIR / f"temp_{file.filename}"
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        if temp_file_path.stat().st_size == 0:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": "File is empty. Please upload a file with at least one row.",
                    "error": "File is empty. Please upload a file with at least one row.",
                },
            )

        # Fast validation only (header + at least one row). Full scan happens in background.
        ok, msg = _quick_validate_upload(temp_file_path, file_extension)
        if not ok:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": msg,
                    "error": msg,
                },
            )

        list_repo = MobileListRepository()
        list_id = await list_repo.create_list(
            list_name=list_name.strip(),
            campaign_id=campaign_id,
            is_active=bool(list_active),
            start_time=start_time,
            end_time=end_time,
            multiple_dialing=bool(multiple_dialing),
            tenant_id=tenant_id,
        )
        if not list_id:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK301,
                    "message": "Failed to create list",
                    "error": "Failed to create list"
                }
            )

        job_repository = MobileJobRepository()
        job_id = await job_repository.create_job(
            file_name=file.filename,
            file_path=str(temp_file_path),
            campaign_id=campaign_id,
            list_id=list_id,
            duplicate_check=duplicate_check
        )
        
        if not job_id:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK301,
                    "message": "Failed to create job",
                    "error": "Failed to create import job"
                }
            )
        
        file_path = UPLOAD_DIR / f"{job_id}_{file.filename}"
        temp_file_path.rename(file_path)
        
        await job_repository.update_job_file_path(job_id, str(file_path))
        
        logger.info(f"File uploaded: {file.filename} -> {file_path} (Job ID: {job_id})")
        
        background_tasks.add_task(
            process_file_background,
            job_id=job_id,
            file_path=file_path,
            file_extension=file_extension,
            campaign_id=campaign_id,
            list_id=list_id,
            mobile_column=mobile_column,
            mapping=None,
            duplicate_check=duplicate_check
        )
        
        return JSONResponse(
            status_code=202,
            content={
                "status_code": LK003,
                "status": "accepted",
                "message": "File uploaded successfully. Processing started.",
                "job_id": job_id,
                "file_name": file.filename,
                "list_id": list_id
            }
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading file: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK301,
                "message": "File processing failed",
                "error": f"Error processing file: {str(e)}"
            }
        )


@router.post("/api/v1/mobile-lists/{list_id}/upload", tags=["Mobile Numbers"])
async def upload_mobile_numbers_to_list(
    list_id: int,
    background_tasks: BackgroundTasks,
    file: UploadFile = File(..., description="CSV, Excel, or TXT file containing mobile numbers"),
    duplicate_check: bool = Form(False, description="If true, skip duplicate mobile numbers"),
    mobile_column: Optional[str] = Form(None, description="Column name for mobile numbers (CSV only, auto-detect if not provided)"),
    has_header: bool = Form(False, description="Whether file has header"),
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        _ensure_list_access(list_id, tenant_id)
        list_repo = MobileListRepository()
        list_row = await list_repo.get_list(list_id)
        if not list_row:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"List {list_id} not found",
                    "error": "List not found"
                }
    )

        campaign_id = list_row.get("campaign_id")
        if not campaign_id:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK102,
                    "message": "List has no campaign",
                    "error": "List campaign_id is missing"
                }
            )

        if not file.filename:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK100,
                    "message": "Filename is required",
                    "error": "Filename is required"
                }
            )

        file_extension = Path(file.filename).suffix.lower()
        if file_extension not in ['.csv', '.txt', '.xlsx', '.xls']:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK101,
                    "message": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}",
                    "error": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}"
                }
            )

        temp_file_path = UPLOAD_DIR / f"temp_{file.filename}"
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        if temp_file_path.stat().st_size == 0:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": "File is empty. Please upload a file with at least one row.",
                    "error": "File is empty. Please upload a file with at least one row.",
                },
            )

        # Fast validation only (header + at least one row). Full scan happens in background.
        ok, msg = _quick_validate_upload(temp_file_path, file_extension)
        if not ok:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": msg,
                    "error": msg,
                },
            )

        job_repository = MobileJobRepository()
        job_id = await job_repository.create_job(
            file_name=file.filename,
            file_path=str(temp_file_path),
            campaign_id=campaign_id,
            list_id=list_id,
            duplicate_check=duplicate_check
        )

        if not job_id:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK301,
                    "message": "Failed to create job",
                    "error": "Failed to create import job"
                }
            )

        file_path = UPLOAD_DIR / f"{job_id}_{file.filename}"
        temp_file_path.rename(file_path)

        await job_repository.update_job_file_path(job_id, str(file_path))

        background_tasks.add_task(
            process_file_background,
            job_id=job_id,
            file_path=file_path,
            file_extension=file_extension,
            campaign_id=campaign_id,
            list_id=list_id,
            mobile_column=mobile_column,
            mapping=None,
            duplicate_check=duplicate_check
        )

        return JSONResponse(
            status_code=202,
            content={
                "status_code": LK003,
                "status": "accepted",
                "message": "File uploaded successfully. Processing started.",
                "job_id": job_id,
                "file_name": file.filename,
                "list_id": list_id
            }
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error uploading file to list: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK301,
                "message": "File processing failed",
                "error": f"Error processing file: {str(e)}"
            }
        )


@router.post("/api/v1/mobile-lists/{list_id}/upload/preview", tags=["Mobile Numbers"])
async def preview_mobile_list_upload(
    list_id: int,
    file: UploadFile = File(..., description="CSV, Excel, or TXT file containing mobile numbers"),
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        _ensure_list_access(list_id, tenant_id)
        if not file.filename:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK100,
                    "message": "Filename is required",
                    "error": "Filename is required"
                }
            )

        file_extension = Path(file.filename).suffix.lower()
        if file_extension not in ['.csv', '.txt', '.xlsx', '.xls']:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK101,
                    "message": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}",
                    "error": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}"
                }
            )

        temp_name = f"preview_{list_id}_{file.filename}"
        temp_file_path = UPLOAD_DIR / temp_name
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        if temp_file_path.stat().st_size == 0:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": "File is empty. Please upload a file with at least one row.",
                    "error": "File is empty. Please upload a file with at least one row.",
                },
            )

        columns = []
        rows = []
        try:
            if pd is None and file_extension in ('.csv', '.xlsx', '.xls'):
                return JSONResponse(
                    status_code=500,
                    content={
                        "status_code": LK301,
                        "message": "Preview failed",
                        "error": "Server is missing required dependency 'pandas' for CSV/Excel preview.",
                    },
                )
            if file_extension == '.csv':
                df = pd.read_csv(temp_file_path, nrows=3)
                columns = [str(c) for c in df.columns]
                rows = [["" if pd.isna(v) else str(v) for v in row] for row in df.values.tolist()]
            elif file_extension in ('.xlsx', '.xls'):
                df = pd.read_excel(temp_file_path, nrows=3)
                columns = [str(c) for c in df.columns]
                rows = [["" if pd.isna(v) else str(v) for v in row] for row in df.values.tolist()]
            else:
                with open(temp_file_path, "r", encoding="utf-8") as f:
                    lines = []
                    for _ in range(3):
                        line = f.readline()
                        if not line:
                            break
                        lines.append(line.strip())
                columns = ["Column1"]
                rows = [[ln] for ln in lines]
        except Exception:
            columns = []
            rows = []

        # Enforce required header for CSV/Excel previews
        if file_extension in ('.csv', '.xlsx', '.xls'):
            has_mobile_header = any(str(c).strip().lower() == "mobile_number" for c in (columns or []))
            if not has_mobile_header:
                temp_file_path.unlink(missing_ok=True)
                return JSONResponse(
                    status_code=400,
                    content={
                        "status_code": LK105,
                        "message": "Invalid file header. Required column 'mobile_number' is missing (case-insensitive).",
                        "error": "Invalid file header. Required column 'mobile_number' is missing (case-insensitive).",
                    },
                )

        # If we cannot preview any row/column, treat as empty/invalid upload.
        if not rows:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": "File is empty or unreadable. Please upload a file with at least one row.",
                    "error": "File is empty or unreadable. Please upload a file with at least one row.",
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "file_name": file.filename,
                "temp_file": temp_name,
                "columns": columns,
                "rows": rows
            }
        )
    except Exception as e:
        logger.error(f"Error previewing upload: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK301,
                "message": "Preview failed",
                "error": str(e)
            }
        )


@router.post("/api/v1/mobile-lists/{list_id}/upload/commit", tags=["Mobile Numbers"])
async def commit_mobile_list_upload(
    list_id: int,
    background_tasks: BackgroundTasks,
    temp_file: str = Form(..., description="Temp file name"),
    file_name: str = Form(..., description="Original file name"),
    mobile_column: Optional[str] = Form(None, description="Column name for mobile numbers"),
    mapping: Optional[str] = Form(None, description="JSON mapping of columns to fields"),
    duplicate_check: bool = Form(False, description="If true, skip duplicate mobile numbers"),
    tenant_id: str = Depends(require_tenant_id),
):
    try:
        _ensure_list_access(list_id, tenant_id)
        list_repo = MobileListRepository()
        list_row = await list_repo.get_list(list_id)
        if not list_row:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"List {list_id} not found",
                    "error": "List not found"
                }
            )

        campaign_id = list_row.get("campaign_id")
        if not campaign_id:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK102,
                    "message": "List has no campaign",
                    "error": "List campaign_id is missing"
                }
            )

        temp_file_path = UPLOAD_DIR / temp_file
        if not temp_file_path.exists():
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK301,
                    "message": "Temp file not found",
                    "error": "Temp file not found"
                }
            )

        file_extension = Path(file_name).suffix.lower()
        if file_extension not in ['.csv', '.txt', '.xlsx', '.xls']:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK101,
                    "message": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}",
                    "error": f"Invalid file type. Only CSV (.csv), Excel (.xlsx/.xls) and TXT (.txt) files are allowed. Got: {file_extension or 'no extension'}"
                }
            )

        if temp_file_path.stat().st_size == 0:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": "File is empty. Please upload a file with at least one row.",
                    "error": "File is empty. Please upload a file with at least one row.",
                },
            )

        mapping_dict = None
        if mapping:
            try:
                mapping_dict = json.loads(mapping)
            except Exception:
                mapping_dict = None

        # Fast validation only (header + at least one row). Full scan happens in background.
        ok, msg = _quick_validate_upload(temp_file_path, file_extension)
        if not ok:
            temp_file_path.unlink(missing_ok=True)
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK105,
                    "message": msg,
                    "error": msg,
                },
            )

        job_repository = MobileJobRepository()
        job_id = await job_repository.create_job(
            file_name=file_name,
            file_path=str(temp_file_path),
            campaign_id=campaign_id,
            list_id=list_id,
            duplicate_check=duplicate_check
        )

        if not job_id:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK301,
                    "message": "Failed to create job",
                    "error": "Failed to create import job"
                }
            )

        file_path = UPLOAD_DIR / f"{job_id}_{file_name}"
        temp_file_path.rename(file_path)

        await job_repository.update_job_file_path(job_id, str(file_path))

        background_tasks.add_task(
            process_file_background,
            job_id=job_id,
            file_path=file_path,
            file_extension=file_extension,
            campaign_id=campaign_id,
            list_id=list_id,
            mobile_column=mobile_column,
            mapping=mapping_dict,
            duplicate_check=duplicate_check
        )

        return JSONResponse(
            status_code=202,
            content={
                "status_code": LK003,
                "status": "accepted",
                "message": "File uploaded successfully. Processing started.",
                "job_id": job_id,
                "file_name": file_name,
                "list_id": list_id
            }
        )
    except Exception as e:
        logger.error(f"Error committing upload: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK301,
                "message": "File processing failed",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-numbers/job/{job_id}", tags=["Mobile Numbers"])
async def get_job_status(job_id: int, tenant_id: str = Depends(require_tenant_id)):
    try:
        _ensure_job_access(job_id, tenant_id)
        job_repository = MobileJobRepository()
        job = await job_repository.get_job(job_id)
        
        if not job:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"Job not found: {job_id}",
                    "error": f"Job not found: {job_id}"
                }
            )
        
        created_dt = job.get("created_datetime")
        completed_dt = job.get("completed_datetime")
        updated_dt = job.get("updated_datetime")
        
        return JSONResponse(
            status_code=200,
            content={
                "status_code": LK004,
                "message": "Job status retrieved successfully",
                "job_id": job.get("job_id"),
                "status": job.get("status"),
                "file_name": job.get("file_name"),
                "file_path": job.get("file_path"),
                "campaign_id": job.get("campaign_id"),
                "duplicate_check": bool(job.get("duplicate_check", False)),
                "total_records": job.get("total_records", 0),
                "valid_mobile_numbers": job.get("valid_mobile_numbers", 0),
                "invalid_mobile_numbers": job.get("invalid_mobile_numbers", 0),
                "inserted_count": job.get("inserted_count", 0),
                "failed_count": job.get("failed_count", 0),
                "skipped_count": job.get("skipped_count", 0),
                "error_message": job.get("error_message"),
                "created_datetime": to_utc_iso(created_dt),
                "completed_datetime": to_utc_iso(completed_dt),
                "updated_datetime": to_utc_iso(updated_dt)
            }
        )
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting job status: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK302,
                "message": "Job status retrieval failed",
                "error": f"Error retrieving job status: {str(e)}"
            }
        )


@router.get("/api/v1/mobile-lists/progress", tags=["Mobile Numbers"])
async def get_mobile_list_progress(tenant_id: str = Depends(require_tenant_id)):
    """Get lists with latest job progress details."""
    try:
        list_repo = MobileListRepository()
        lists = await list_repo.get_lists_with_progress(tenant_id=tenant_id)

        results = []
        for row in lists:
            created_dt = row.get("created_datetime")
            job_created_dt = row.get("job_created_datetime")
            results.append({
                "list_id": row.get("list_id"),
                "list_name": row.get("list_name"),
                "campaign_id": row.get("campaign_id"),
                "campaign_name": row.get("campaign_name"),
                "is_active": bool(row.get("is_active")),
                "start_time": str(row.get("start_time")) if row.get("start_time") is not None else None,
                "end_time": str(row.get("end_time")) if row.get("end_time") is not None else None,
                "multiple_dialing": bool(row.get("multiple_dialing")),
                "created_datetime": to_utc_iso(created_dt),
                "job_id": row.get("job_id"),
                "job_status": row.get("job_status"),
                "total_records": row.get("total_records") or 0,
                "valid_mobile_numbers": row.get("valid_mobile_numbers") or 0,
                "invalid_mobile_numbers": row.get("invalid_mobile_numbers") or 0,
                "inserted_count": row.get("inserted_count") or 0,
                "failed_count": row.get("failed_count") or 0,
                "skipped_count": row.get("skipped_count") or 0,
                "job_created_datetime": to_utc_iso(job_created_dt),
            })

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "lists": results,
                "count": len(results)
            }
        )
    except Exception as e:
        logger.error(f"Error fetching list progress: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to retrieve list progress",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-lists", tags=["Mobile Numbers"])
async def get_mobile_lists(tenant_id: str = Depends(require_tenant_id)):
    """Get list details only (no upload history)."""
    try:
        list_repo = MobileListRepository()
        lists = await list_repo.get_lists(tenant_id=tenant_id)

        latest_job_ids = [
            row.get("latest_job_id") for row in lists if row.get("latest_job_id") is not None
        ]
        jobs_by_id = {}
        if latest_job_ids:
            qb = get_query_builder()
            job_rows = qb.execute_query(
                'select',
                'convoxccs_mobile_import_jobs',
                columns=['job_id', 'status', 'total_records', 'inserted_count', 'failed_count', 'skipped_count'],
                where={'job_id': {'operator': 'IN', 'value': latest_job_ids}}
            )
            jobs_by_id = {row.get('job_id'): row for row in job_rows}

        results = []
        for row in lists:
            created_dt = row.get("created_datetime")
            job = jobs_by_id.get(row.get("latest_job_id"))
            results.append({
                "list_id": row.get("list_id"),
                "list_name": row.get("list_name"),
                "campaign_id": row.get("campaign_id"),
                "campaign_name": row.get("campaign_name"),
                "is_active": bool(row.get("is_active")),
                "start_time": str(row.get("start_time")) if row.get("start_time") is not None else None,
                "end_time": str(row.get("end_time")) if row.get("end_time") is not None else None,
                "multiple_dialing": bool(row.get("multiple_dialing")),
                "latest_job_id": row.get("latest_job_id"),
                "job_status": job.get("status") if job else None,
                "total_records": job.get("total_records") if job else 0,
                "inserted_count": job.get("inserted_count") if job else 0,
                "failed_count": job.get("failed_count") if job else 0,
                "skipped_count": job.get("skipped_count") if job else 0,
                "created_datetime": to_utc_iso(created_dt),
            })

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "lists": results,
                "count": len(results)
            }
        )
    except Exception as e:
        logger.error(f"Error fetching lists: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to retrieve lists",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-lists/{list_id}/stats", tags=["Mobile Numbers"])
async def get_mobile_list_stats(list_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Get counts by status for a list."""
    try:
        _ensure_list_access(list_id, tenant_id)
        list_repo = MobileListRepository()
        stats = await list_repo.get_list_stats(list_id)
        by_status = stats.get("by_status", {})
        total = stats.get("total", 0)
        dialed = int(by_status.get("completed", 0))
        to_be_dialed = int(by_status.get("pending", 0))

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "list_id": list_id,
                "by_status": by_status,
                "dialed_leads": dialed,
                "to_be_dialed": to_be_dialed,
                "total_leads": total
            }
        )
    except Exception as e:
        logger.error(f"Error fetching list stats: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to retrieve list stats",
                "error": str(e)
            }
        )


@router.post("/api/v1/mobile-lists/{list_id}/reset", tags=["Mobile Numbers"])
async def reset_mobile_list(list_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Clear all mobile numbers for a list."""
    try:
        _ensure_list_access(list_id, tenant_id)
        list_repo = MobileListRepository()
        deleted = await list_repo.reset_list(list_id)
        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "list_id": list_id,
                "deleted": deleted,
                "message": "List reset successfully"
            }
        )
    except Exception as e:
        logger.error(f"Error resetting list: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to reset list",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-lists/{list_id}/download", tags=["Mobile Numbers"])
async def download_mobile_list_file(list_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Download latest uploaded file for a list."""
    try:
        _ensure_list_access(list_id, tenant_id)
        job_repo = MobileJobRepository()
        job = await job_repo.get_latest_job_for_list(list_id)
        if not job:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"No upload found for list {list_id}",
                    "error": "No upload found"
                }
            )

        file_path = job.get("file_path")
        file_name = job.get("file_name")
        if not file_path:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": "File path not found",
                    "error": "File path not found"
                }
            )

        return FileResponse(
            path=file_path,
            filename=file_name or f"list_{list_id}.csv",
            media_type="application/octet-stream"
        )
    except Exception as e:
        logger.error(f"Error downloading list file {list_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to download list file",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-lists/{list_id}/jobs", tags=["Mobile Numbers"])
async def get_mobile_list_jobs(list_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Get upload job history for a list."""
    try:
        _ensure_list_access(list_id, tenant_id)
        job_repo = MobileJobRepository()
        jobs = await job_repo.get_jobs_for_list(list_id)
        queue_len = 0
        if jobs:
            campaign_id = jobs[0].get("campaign_id")
            queue_key = redis_service.get_queue_key(campaign_id)
            queue_len = redis_service.get_queue_length(queue_key)

        results = []
        for job in jobs:
            created_dt = job.get("created_datetime")
            results.append({
                "job_id": job.get("job_id"),
                "status": job.get("status"),
                "campaign_id": job.get("campaign_id"),
                "list_id": job.get("list_id"),
                "queue": queue_len,
                "created_datetime": to_utc_iso(created_dt),
            })

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "jobs": results,
                "count": len(results)
            }
        )
    except Exception as e:
        logger.error(f"Error fetching jobs for list {list_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to retrieve jobs",
                "error": str(e)
            }
        )


@router.get("/api/v1/mobile-numbers/job/{job_id}/download", tags=["Mobile Numbers"])
async def download_mobile_job_file(job_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Download uploaded file for a specific job."""
    try:
        _ensure_job_access(job_id, tenant_id)
        job_repo = MobileJobRepository()
        job = await job_repo.get_job(job_id)
        if not job:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"Job not found: {job_id}",
                    "error": "Job not found"
                }
            )

        file_path = job.get("file_path")
        file_name = job.get("file_name")
        if not file_path:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": "File path not found",
                    "error": "File path not found"
                }
            )

        return FileResponse(
            path=file_path,
            filename=file_name or f"job_{job_id}.csv",
            media_type="application/octet-stream"
        )
    except Exception as e:
        logger.error(f"Error downloading job file {job_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to download job file",
                "error": str(e)
            }
        )


@router.delete("/api/v1/mobile-numbers/job/{job_id}", tags=["Mobile Numbers"])
async def delete_mobile_job(
    job_id: int,
    list_id: Optional[int] = None,
    tenant_id: str = Depends(require_tenant_id),
):
    """Delete job and all mobile numbers linked to it."""
    try:
        _ensure_job_access(job_id, tenant_id)
        job_repo = MobileJobRepository()
        job = await job_repo.get_job(job_id)
        if not job:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"Job not found: {job_id}",
                    "error": "Job not found"
                }
            )

        if list_id is not None and int(job.get("list_id") or 0) != int(list_id):
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK200,
                    "message": "Job does not belong to list",
                    "error": "List mismatch"
                }
            )

        # Delete mobile numbers linked to job
        try:
            from repositories.query_builder import get_query_builder
            qb = get_query_builder()
            qb.execute_query('delete', 'convoxccs_mobile_numbers', where={'job_id': job_id})
        except Exception as e:
            logger.error(f"Error deleting mobile numbers for job {job_id}: {e}", exc_info=True)

        # Delete job record
        deleted = await job_repo.delete_job(job_id)

        # Attempt to remove file
        file_path = job.get("file_path")
        if file_path:
            try:
                Path(file_path).unlink(missing_ok=True)
            except Exception:
                pass

        if not deleted:
            return JSONResponse(
                status_code=500,
                content={
                    "status_code": LK200,
                    "message": "Failed to delete job",
                    "error": "Delete returned no rows"
                }
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "job_id": job_id,
                "message": "Job deleted successfully"
            }
        )
    except Exception as e:
        logger.error(f"Error deleting job {job_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to delete job",
                "error": str(e)
            }
        )


@router.put("/api/v1/mobile-numbers/job/{job_id}", tags=["Mobile Numbers"])
async def update_mobile_job(job_id: int, payload: dict, tenant_id: str = Depends(require_tenant_id)):
    """Update job status."""
    try:
        _ensure_job_access(job_id, tenant_id)
        status = payload.get("status")
        if not status:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK200,
                    "message": "Status is required",
                    "error": "Missing status"
                }
            )

        job_repo = MobileJobRepository()
        success = await job_repo.update_job_status_simple(job_id, status)
        if not success:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"Job not found: {job_id}",
                    "error": "Job not found"
                }
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "job_id": job_id,
                "message": "Job updated successfully"
            }
        )
    except Exception as e:
        logger.error(f"Error updating job {job_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to update job",
                "error": str(e)
            }
        )


@router.post("/api/v1/mobile-numbers/jobs/reset", tags=["Mobile Numbers"])
async def reset_mobile_numbers_by_jobs(job_ids: list[int], tenant_id: str = Depends(require_tenant_id)):
    """Reset mobile numbers by job IDs as fresh pending leads."""
    try:
        if not job_ids:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK200,
                    "message": "No job IDs provided",
                    "error": "Empty job_ids"
                }
            )

        for job_id in job_ids:
            _ensure_job_access(job_id, tenant_id)

        mobile_repo = MobileRepository()
        updated = await mobile_repo.reset_numbers_by_job_ids(job_ids)

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "Mobile numbers reset successfully",
                "job_ids": job_ids,
                "updated": updated,
            }
        )
    except Exception as e:
        logger.error(f"Error resetting mobile numbers: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to reset mobile numbers",
                "error": str(e)
            }
        )


@router.put("/api/v1/mobile-lists/{list_id}", tags=["Mobile Numbers"])
async def update_mobile_list(list_id: int, payload: dict, tenant_id: str = Depends(require_tenant_id)):
    """Update list details."""
    try:
        _ensure_list_access(list_id, tenant_id)
        if "campaign_id" in payload and payload.get("campaign_id") is not None:
            _ensure_campaign_access(int(payload["campaign_id"]), tenant_id)
        list_repo = MobileListRepository()
        values = {}
        for key in ["list_name", "campaign_id", "is_active", "start_time", "end_time", "multiple_dialing"]:
            if key in payload:
                values[key] = payload.get(key)

        if not values:
            return JSONResponse(
                status_code=400,
                content={
                    "status_code": LK200,
                    "message": "No fields provided",
                    "error": "Empty payload"
                }
            )

        success = await list_repo.update_list(list_id, values)
        if not success:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"List not found: {list_id}",
                    "error": "List not found"
                }
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "List updated successfully",
                "list_id": list_id
            }
        )
    except Exception as e:
        logger.error(f"Error updating list {list_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to update list",
                "error": str(e)
            }
        )


@router.delete("/api/v1/mobile-lists/{list_id}", tags=["Mobile Numbers"])
async def delete_mobile_list(list_id: int, tenant_id: str = Depends(require_tenant_id)):
    """Delete list, its jobs, files, and mobile numbers."""
    try:
        _ensure_list_access(list_id, tenant_id)
        list_repo = MobileListRepository()
        job_repo = MobileJobRepository()
        try:
            from services.list_schedule_service import get_list_schedule_service
            get_list_schedule_service().invalidate_list(list_id)
        except Exception:
            pass

        list_row = await list_repo.get_list(list_id)
        campaign_id = list_row.get("campaign_id") if list_row else None
        try:
            redis_service.purge_list_from_campaign_queues(campaign_id, list_id)
        except Exception:
            pass

        jobs = await job_repo.get_jobs_for_list(list_id)
        for job in jobs:
            file_path = job.get("file_path")
            if file_path:
                try:
                    Path(file_path).unlink(missing_ok=True)
                except Exception:
                    pass

        qb = get_query_builder()
        qb.execute_query('delete', 'convoxccs_mobile_numbers', where={'list_id': list_id})
        qb.execute_query('delete', 'convoxccs_mobile_import_jobs', where={'list_id': list_id})

        deleted = await list_repo.delete_list(list_id)
        if not deleted:
            return JSONResponse(
                status_code=404,
                content={
                    "status_code": LK200,
                    "message": f"List not found: {list_id}",
                    "error": "List not found"
                }
            )

        return JSONResponse(
            status_code=200,
            content={
                "status_code": 200,
                "message": "List deleted successfully",
                "list_id": list_id
            }
        )
    except Exception as e:
        logger.error(f"Error deleting list {list_id}: {e}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={
                "status_code": LK200,
                "message": "Failed to delete list",
                "error": str(e)
            }
        )
