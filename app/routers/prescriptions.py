import uuid
from pathlib import Path
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    UploadFile,
    status
)
from sqlalchemy.orm import Session

from app.database.database import get_db
from app.models.user import User
from app.models.prescription import Prescription
from app.core.security.dependencies import get_current_user

from src.parse_pdf import extract_drug_names
from src.ddi_pipeline import process_drugs
from src.input_processing import prepare_drug_names
from fastapi.responses import StreamingResponse
import json

from src.ddi_pipeline import stream_process_drugs

router = APIRouter(
    prefix="/prescriptions",
    tags=["Prescriptions"]
)

UPLOAD_DIR = Path("uploads")
MAX_FILE_SIZE = 5 * 1024 * 1024  # 5 MB


def serialize_ddi_results(results):
    serialized = {}

    for pair, result in results.items():
        pair_key = f"{pair[0]} + {pair[1]}"

        serialized[pair_key] = {
            key: (
                str(value)
                if isinstance(value, Exception)
                else value
            )
            for key, value in result.items()
        }

    return serialized

def format_sse(event):
    event_name = event["event"]
    data = json.dumps(event["data"], ensure_ascii=False)

    return f"event: {event_name}\ndata: {data}\n\n"


@router.post("/upload", status_code=status.HTTP_201_CREATED)
async def upload_prescription(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    # Validate file extension
    if Path(file.filename or "").suffix.lower() != ".pdf":
        raise HTTPException(
            status_code=400,
            detail="Only PDF files are allowed"
        )

    # Validate content type
    if file.content_type != "application/pdf":
        raise HTTPException(
            status_code=400,
            detail="Invalid file content type"
        )

    # Read file and enforce size limit
    content = await file.read(MAX_FILE_SIZE + 1)

    if len(content) > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=413,
            detail="File exceeds the 5 MB limit"
        )

    # Verify PDF signature
    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=400,
            detail="Invalid PDF file"
        )

    # Generate unique filename
    filename = f"{uuid.uuid4()}.pdf"

    user_upload_dir = UPLOAD_DIR / str(current_user.id)
    user_upload_dir.mkdir(parents=True, exist_ok=True)

    file_path = user_upload_dir / filename

    try:
        # Save PDF
        file_path.write_bytes(content)

        # Extract drug names
        drugs = extract_drug_names(str(file_path))
        # Run the DDI pipeline
        ddi_results = process_drugs(drugs,max_search_seconds=20)
        ddi_results = serialize_ddi_results(ddi_results)

        if not drugs:
            raise HTTPException(
                status_code=400,
                detail="No drugs found in prescription"
            )

        # Save prescription metadata
        prescription = Prescription(
            user_id=current_user.id,
            original_filename=file.filename,
            file_path=str(file_path),
            extracted_drugs=drugs,
            ddi_results=ddi_results,
            status="analyzed"
            )

        db.add(prescription)
        db.commit()
        db.refresh(prescription)

    except HTTPException:
        file_path.unlink(missing_ok=True)
        raise

    except Exception:
        db.rollback()
        file_path.unlink(missing_ok=True)

        raise HTTPException(
            status_code=500,
            detail="Could not process prescription"
        )

    finally:
        await file.close()
    return {
        "message": "Prescription analyzed successfully",
        "prescription_id": prescription.id,
        "filename": prescription.original_filename,
        "extracted_drugs": drugs,
        "ddi_results": ddi_results,
        "status": prescription.status
        }

@router.post("/analyze-stream")
async def analyze_stream(
    file: UploadFile | None = File(None),
    manual_drugs: str | None = Form(None),
    current_user: User = Depends(get_current_user),
):
    file_path = None

    try:
        # Require exactly one input method
        if file is not None and manual_drugs and manual_drugs.strip():
            raise HTTPException(
                status_code=400,
                detail="Choose either PDF upload or manual drug input, not both."
            )

        if file is None and not manual_drugs:
            raise HTTPException(
                status_code=400,
                detail="Please upload a PDF or enter drug names."
            )

        # Process PDF if provided
        if file is not None:
            if Path(file.filename or "").suffix.lower() != ".pdf":
                raise HTTPException(
                    status_code=400,
                    detail="Only PDF files are allowed"
                )

            content = await file.read(MAX_FILE_SIZE + 1)

            if len(content) > MAX_FILE_SIZE:
                raise HTTPException(
                    status_code=413,
                    detail="File exceeds the 5 MB limit"
                )

            if not content.startswith(b"%PDF-"):
                raise HTTPException(
                    status_code=400,
                    detail="Invalid PDF file"
                )

            filename = f"{uuid.uuid4()}.pdf"

            user_upload_dir = UPLOAD_DIR / str(current_user.id)
            user_upload_dir.mkdir(parents=True, exist_ok=True)

            file_path = user_upload_dir / filename
            file_path.write_bytes(content)

        # Prepare drug names
        drugs = prepare_drug_names(
            pdf_path=str(file_path) if file_path else None,
            manual_drugs=manual_drugs
        )

    except HTTPException:
        if file_path:
            file_path.unlink(missing_ok=True)
        raise

    except ValueError as err:
        if file_path:
            file_path.unlink(missing_ok=True)

        raise HTTPException(
            status_code=400,
            detail=str(err)
        )

    except Exception:
        if file_path:
            file_path.unlink(missing_ok=True)

        raise HTTPException(
            status_code=400,
            detail="Could not process the provided input"
        )

    finally:
        if file is not None:
            await file.close()

    def event_generator():
        yield format_sse({
            "event": "started",
            "data": {
                "filename": file.filename if file else None,
                "drugs": drugs
            }
        })

        try:
            for event in stream_process_drugs(drugs):
                yield format_sse(event)

        except Exception as err:
            yield format_sse({
                "event": "pipeline_error",
                "data": {"error": str(err)}
            })

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no"
        }
    )
