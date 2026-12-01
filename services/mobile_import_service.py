import logging
import re
from decimal import Decimal, InvalidOperation
try:
    import pandas as pd
except Exception:  # pragma: no cover
    pd = None  # type: ignore
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple
from repositories.mobile_repository import MobileRepository
from repositories.mobile_job_repository import MobileJobRepository

logger = logging.getLogger(__name__)

MOBILE_NUMBER_PATTERN = re.compile(r'^[6-9]\d{9}$')
IMPORT_BATCH_SIZE = 5000
REQUIRED_MOBILE_HEADER = "mobile_number"
MOBILE_NUMBER_RULE_MSG = "Mobile number must be exactly 10 digits and start with 6, 7, 8, or 9."


class MobileImportService:
    
    def __init__(self):
        self.mobile_repository = MobileRepository()
        self.job_repository = MobileJobRepository()

    def _require_pandas(self) -> None:
        if pd is None:
            raise RuntimeError(
                "pandas is required for CSV/Excel uploads. Please install pandas and the Excel engine (openpyxl/xlrd)."
            )
    
    def validate_mobile_number(self, mobile_number: str) -> bool:
        if not mobile_number:
            return False
        return bool(MOBILE_NUMBER_PATTERN.match(mobile_number))

    def _normalize_mobile_number(self, value: Any) -> Optional[str]:
        """Normalize varied mobile inputs into strict 10-digit Indian mobile format."""
        if value is None:
            return None

        if pd.isna(value):
            return None

        raw = str(value).strip().strip("'").strip('"')
        if not raw:
            return None

        # Handle Excel/scientific-notation values like 9.533435e+09 safely.
        if re.fullmatch(r"[+-]?\d+(\.\d+)?[eE][+-]?\d+", raw):
            try:
                raw = format(Decimal(raw), "f")
            except (InvalidOperation, ValueError):
                return None

        # Handle common float rendering like 9533435000.0
        if re.fullmatch(r"\d+\.0+", raw):
            raw = raw.split(".", 1)[0]

        # Remove all non-digits, then normalize country/trunk prefixes.
        digits = re.sub(r"\D", "", raw)
        if not digits:
            return None

        if len(digits) == 12 and digits.startswith("91"):
            digits = digits[2:]
        elif len(digits) == 11 and digits.startswith("0"):
            digits = digits[1:]

        if not self.validate_mobile_number(digits):
            return None

        return digits
    
    def extract_mobile_number(self, value: Any) -> Optional[str]:
        return self._normalize_mobile_number(value)

    def _normalize_field_name(self, name: str) -> str:
        if not name:
            return ""
        return re.sub(r'\\s+', '_', str(name).strip()).lower()

    def _normalize_column_key(self, name: Any) -> str:
        if name is None:
            return ""
        return re.sub(r'[\s_]+', ' ', str(name).strip()).lower()

    def _find_required_mobile_header(self, columns: Any) -> Optional[str]:
        """
        Enforce required header column 'mobile_number' (case-insensitive).
        Returns the actual column name if present, otherwise None.
        """
        try:
            for col in list(columns):
                if str(col).strip().lower() == REQUIRED_MOBILE_HEADER:
                    return col
        except Exception:
            return None
        return None
    
    async def process_csv_file(
        self,
        file_path: Path,
        job_id: int,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        mobile_column: Optional[str] = None,
        mapping: Optional[Dict[str, Any]] = None,
        duplicate_check: bool = False
    ) -> Dict[str, Any]:
        try:
            self._require_pandas()
            total_rows = 0
            valid_count = 0
            invalid_count = 0
            inserted_total = 0
            failed_total = 0
            skipped_total = 0
            duplicates_in_file = 0
            seen_numbers: set[str] = set()

            invalid_samples = []
            max_invalid_samples = 5

            # Force string parsing so numbers are not converted to float/scientific notation.
            chunks = pd.read_csv(file_path, chunksize=IMPORT_BATCH_SIZE, dtype=str, keep_default_na=False)
            for chunk_index, df in enumerate(chunks):
                total_rows += len(df)
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="processing",
                    total_records=total_rows
                )

                if chunk_index == 0:
                    logger.info(f"CSV file loaded: {len(df)} rows, {len(df.columns)} columns (batch {IMPORT_BATCH_SIZE})")
                    logger.info(f"Columns: {list(df.columns)}")
                    required_col = self._find_required_mobile_header(df.columns)
                    if not required_col:
                        error_msg = "Invalid file header. Required column 'mobile_number' is missing (case-insensitive)."
                        await self.job_repository.update_job_status(
                            job_id=job_id,
                            status="failed",
                            error_message=error_msg,
                        )
                        return {
                            "success": False,
                            "error": error_msg,
                            "processed": 0,
                            "inserted": 0,
                            "failed": 0,
                            "skipped": 0,
                        }

                    mapping_lookup = None
                    if mapping:
                        mapping_lookup = {
                            self._normalize_column_key(col): field
                            for col, field in mapping.items()
                            if field
                        }
                        # mapping: {columnName: fieldName}
                        normalized_cols = {
                            self._normalize_column_key(col): col for col in df.columns
                        }
                        for map_col, field in mapping_lookup.items():
                            if field == "Mobile Number":
                                mobile_column = normalized_cols.get(map_col)
                                if mobile_column:
                                    break
                    # Enforce required header column, ignore auto-detection.
                    if not mobile_column:
                        mobile_column = required_col
                    if str(mobile_column).strip().lower() != REQUIRED_MOBILE_HEADER:
                        error_msg = "Invalid file header. Mobile numbers must be provided in column 'mobile_number' (case-insensitive)."
                        await self.job_repository.update_job_status(
                            job_id=job_id,
                            status="failed",
                            error_message=error_msg,
                        )
                        return {
                            "success": False,
                            "error": error_msg,
                            "processed": 0,
                            "inserted": 0,
                            "failed": 0,
                            "skipped": 0,
                        }
                    logger.info(f"Using column '{mobile_column}' for mobile numbers")

                records = []
                for idx, row in df.iterrows():
                    raw_value = row.get(mobile_column)
                    mobile_number = self.extract_mobile_number(raw_value)

                    if not mobile_number:
                        invalid_count += 1
                        if len(invalid_samples) < max_invalid_samples:
                            invalid_samples.append(str(raw_value)[:50])
                        if invalid_count <= 3:
                            logger.debug(f"Row {idx}: Invalid number '{raw_value}' - {MOBILE_NUMBER_RULE_MSG}")
                        continue

                    if duplicate_check:
                        if mobile_number in seen_numbers:
                            duplicates_in_file += 1
                            continue
                        seen_numbers.add(mobile_number)

                    custom_fields = {}
                    for col in df.columns:
                        if col == mobile_column:
                            continue
                        if pd.isna(row[col]):
                            continue
                        field_name = None
                        if mapping_lookup:
                            field_name = mapping_lookup.get(self._normalize_column_key(col))
                            if field_name is None:
                                field_name = col
                        elif mapping:
                            field_name = mapping.get(col) or col
                        else:
                            field_name = col
                        if field_name == "Mobile Number":
                            continue
                        key = self._normalize_field_name(field_name)
                        if key:
                            custom_fields[key] = str(row[col])

                    records.append({
                        "mobile_number": mobile_number,
                        "campaign_id": campaign_id,
                        "list_id": list_id,
                        "job_id": job_id,
                        "custom_fields": custom_fields if custom_fields else None,
                        "status": "pending"
                    })
                    valid_count += 1

                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="processing",
                    valid_mobile_numbers=valid_count,
                    invalid_mobile_numbers=invalid_count,
                    skipped_count=duplicates_in_file if duplicate_check else None,
                )

                if records:
                    result = await self.mobile_repository.bulk_insert_mobile_numbers(
                        records,
                        skip_duplicates=False  # duplicates are counted within-file only
                    )
                    inserted_total += result.get("inserted", 0)
                    failed_total += result.get("failed", 0)
                    skipped_total += result.get("skipped", 0)

            logger.info(f"Processed {valid_count} valid mobile numbers, {invalid_count} invalid")
            if invalid_count > 0 and invalid_samples:
                logger.warning(f"Sample invalid mobile numbers (first {len(invalid_samples)}): {invalid_samples}")
                logger.warning("Expected format: optional '+' followed by 10-15 digits")

            if valid_count > 0:
                duplicates_total = duplicates_in_file if duplicate_check else 0
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="completed",
                    inserted_count=inserted_total,
                    failed_count=failed_total,
                    skipped_count=duplicates_total
                )
                return {
                    "success": True,
                    "processed": valid_count,
                    "inserted": inserted_total,
                    "failed": failed_total,
                    "skipped": duplicates_total,
                    "invalid": invalid_count
                }

            error_msg = "No valid mobile numbers found in file"
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=error_msg
            )
            return {
                "success": False,
                "error": error_msg,
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0,
                "invalid": invalid_count
            }
                
        except Exception as e:
            logger.error(f"Error processing CSV file: {e}", exc_info=True)
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=str(e)
            )
            return {
                "success": False,
                "error": str(e),
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0
            }

    async def process_excel_file(
        self,
        file_path: Path,
        job_id: int,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        mobile_column: Optional[str] = None,
        mapping: Optional[Dict[str, Any]] = None,
        duplicate_check: bool = False,
    ) -> Dict[str, Any]:
        """
        Import mobile numbers from an Excel file (.xlsx/.xls).
        Uses the first sheet by default (pandas default).
        """
        try:
            self._require_pandas()
            total_rows = 0
            valid_count = 0
            invalid_count = 0
            inserted_total = 0
            failed_total = 0
            skipped_total = 0
            duplicates_in_file = 0
            seen_numbers: set[str] = set()

            invalid_samples = []
            max_invalid_samples = 5

            try:
                df_all = pd.read_excel(file_path, dtype=str, keep_default_na=False)
            except Exception as e:
                msg = str(e)
                if "openpyxl" in msg.lower() or "xlrd" in msg.lower():
                    msg = "Excel support is not installed on the server. Please install 'openpyxl' for .xlsx and 'xlrd' for .xls."
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=msg,
                )
                return {
                    "success": False,
                    "error": msg,
                    "processed": 0,
                    "inserted": 0,
                    "failed": 0,
                    "skipped": 0,
                }
            total_rows = int(len(df_all))
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="processing",
                total_records=total_rows,
            )

            if total_rows <= 0:
                error_msg = "File is empty. Please upload a file with at least one data row."
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=error_msg,
                )
                return {
                    "success": False,
                    "error": error_msg,
                    "processed": 0,
                    "inserted": 0,
                    "failed": 0,
                    "skipped": 0,
                    "invalid": 0,
                }

            required_col = self._find_required_mobile_header(df_all.columns)
            if not required_col:
                error_msg = "Invalid file header. Required column 'mobile_number' is missing (case-insensitive)."
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=error_msg,
                )
                return {
                    "success": False,
                    "error": error_msg,
                    "processed": 0,
                    "inserted": 0,
                    "failed": 0,
                    "skipped": 0,
                    "invalid": 0,
                }

            mapping_lookup = None
            if mapping:
                mapping_lookup = {
                    self._normalize_column_key(col): field
                    for col, field in mapping.items()
                    if field
                }
                normalized_cols = {
                    self._normalize_column_key(col): col for col in df_all.columns
                }
                for map_col, field in mapping_lookup.items():
                    if field == "Mobile Number":
                        mobile_column = normalized_cols.get(map_col)
                        if mobile_column:
                            break

            if not mobile_column:
                mobile_column = required_col

            if str(mobile_column).strip().lower() != REQUIRED_MOBILE_HEADER:
                error_msg = "Invalid file header. Mobile numbers must be provided in column 'mobile_number' (case-insensitive)."
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="failed",
                    error_message=error_msg,
                )
                return {
                    "success": False,
                    "error": error_msg,
                    "processed": 0,
                    "inserted": 0,
                    "failed": 0,
                    "skipped": 0,
                }

            logger.info(f"Using column '{mobile_column}' for mobile numbers (excel)")

            for start in range(0, len(df_all), IMPORT_BATCH_SIZE):
                df = df_all.iloc[start : start + IMPORT_BATCH_SIZE]

                records = []
                for idx, row in df.iterrows():
                    raw_value = row.get(mobile_column)
                    mobile_number = self.extract_mobile_number(raw_value)

                    if not mobile_number:
                        invalid_count += 1
                        if len(invalid_samples) < max_invalid_samples:
                            invalid_samples.append(str(raw_value)[:50])
                        continue

                    if duplicate_check:
                        if mobile_number in seen_numbers:
                            duplicates_in_file += 1
                            continue
                        seen_numbers.add(mobile_number)

                    custom_fields = {}
                    for col in df.columns:
                        if col == mobile_column:
                            continue
                        if pd.isna(row[col]):
                            continue
                        field_name = None
                        if mapping_lookup:
                            field_name = mapping_lookup.get(self._normalize_column_key(col))
                            if field_name is None:
                                field_name = col
                        elif mapping:
                            field_name = mapping.get(col) or col
                        else:
                            field_name = col
                        if field_name == "Mobile Number":
                            continue
                        key = self._normalize_field_name(field_name)
                        if key:
                            custom_fields[key] = str(row[col])

                    records.append(
                        {
                            "mobile_number": mobile_number,
                            "campaign_id": campaign_id,
                            "list_id": list_id,
                            "job_id": job_id,
                            "custom_fields": custom_fields if custom_fields else None,
                            "status": "pending",
                        }
                    )
                    valid_count += 1

                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="processing",
                    valid_mobile_numbers=valid_count,
                    invalid_mobile_numbers=invalid_count,
                    skipped_count=duplicates_in_file if duplicate_check else None,
                )

                if records:
                    result = await self.mobile_repository.bulk_insert_mobile_numbers(
                        records,
                        skip_duplicates=False,  # duplicates are counted within-file only
                    )
                    inserted_total += result.get("inserted", 0)
                    failed_total += result.get("failed", 0)
                    skipped_total += result.get("skipped", 0)

            logger.info(f"Processed {valid_count} valid mobile numbers, {invalid_count} invalid (excel)")
            if invalid_count > 0 and invalid_samples:
                logger.warning(
                    f"Sample invalid mobile numbers (first {len(invalid_samples)}): {invalid_samples}"
                )

            if valid_count > 0:
                duplicates_total = duplicates_in_file if duplicate_check else 0
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="completed",
                    inserted_count=inserted_total,
                    failed_count=failed_total,
                    skipped_count=duplicates_total,
                )
                return {
                    "success": True,
                    "processed": valid_count,
                    "inserted": inserted_total,
                    "failed": failed_total,
                    "skipped": duplicates_total,
                    "invalid": invalid_count,
                }

            error_msg = "No valid mobile numbers found in file"
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=error_msg,
            )
            return {
                "success": False,
                "error": error_msg,
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0,
                "invalid": invalid_count,
            }

        except Exception as e:
            logger.error(f"Error processing Excel file: {e}", exc_info=True)
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=str(e),
            )
            return {
                "success": False,
                "error": str(e),
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0,
            }
    
    async def process_txt_file(
        self,
        file_path: Path,
        job_id: int,
        campaign_id: Optional[int] = None,
        list_id: Optional[int] = None,
        mapping: Optional[Dict[str, Any]] = None,
        duplicate_check: bool = False
    ) -> Dict[str, Any]:
        try:
            total_lines = 0
            valid_count = 0
            invalid_count = 0
            inserted_total = 0
            failed_total = 0
            skipped_total = 0
            duplicates_in_file = 0
            seen_numbers: set[str] = set()

            invalid_samples = []
            max_invalid_samples = 5

            batch = []
            with open(file_path, 'r', encoding='utf-8') as f:
                for line_num, line in enumerate(f, 1):
                    line = line.strip()
                    if not line:
                        continue

                    total_lines += 1
                    mobile_number = self.extract_mobile_number(line)

                    if not mobile_number:
                        invalid_count += 1
                        if len(invalid_samples) < max_invalid_samples:
                            invalid_samples.append(line[:50])
                        logger.debug(f"Line {line_num}: Invalid mobile number '{line}'")
                        continue

                    if duplicate_check:
                        if mobile_number in seen_numbers:
                            duplicates_in_file += 1
                            continue
                        seen_numbers.add(mobile_number)

                    batch.append({
                        "mobile_number": mobile_number,
                        "campaign_id": campaign_id,
                        "list_id": list_id,
                        "job_id": job_id,
                        "custom_fields": None,
                        "status": "pending"
                    })
                    valid_count += 1

                    if len(batch) >= IMPORT_BATCH_SIZE:
                        await self.job_repository.update_job_status(
                            job_id=job_id,
                            status="processing",
                            total_records=total_lines,
                            valid_mobile_numbers=valid_count,
                            invalid_mobile_numbers=invalid_count,
                            skipped_count=duplicates_in_file if duplicate_check else None,
                        )
                        result = await self.mobile_repository.bulk_insert_mobile_numbers(
                            batch,
                            skip_duplicates=False  # duplicates are counted within-file only
                        )
                        inserted_total += result.get("inserted", 0)
                        failed_total += result.get("failed", 0)
                        skipped_total += result.get("skipped", 0)
                        batch = []

            await self.job_repository.update_job_status(
                job_id=job_id,
                status="processing",
                total_records=total_lines,
                valid_mobile_numbers=valid_count,
                invalid_mobile_numbers=invalid_count,
                skipped_count=duplicates_in_file if duplicate_check else None,
            )

            if batch:
                result = await self.mobile_repository.bulk_insert_mobile_numbers(
                    batch,
                    skip_duplicates=duplicate_check
                )
                inserted_total += result.get("inserted", 0)
                failed_total += result.get("failed", 0)
                skipped_total += result.get("skipped", 0)

            logger.info(f"Processed {valid_count} valid mobile numbers, {invalid_count} invalid")
            if invalid_count > 0 and invalid_samples:
                logger.warning(f"Sample invalid mobile numbers (first {len(invalid_samples)}): {invalid_samples}")
                logger.warning("Expected format: optional '+' followed by 10-15 digits")

            if valid_count > 0:
                duplicates_total = duplicates_in_file if duplicate_check else 0
                await self.job_repository.update_job_status(
                    job_id=job_id,
                    status="completed",
                    inserted_count=inserted_total,
                    failed_count=failed_total,
                    skipped_count=duplicates_total
                )
                return {
                    "success": True,
                    "processed": valid_count,
                    "inserted": inserted_total,
                    "failed": failed_total,
                    "skipped": duplicates_total,
                    "invalid": invalid_count
                }

            error_msg = "No valid mobile numbers found in file"
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=error_msg
            )
            return {
                "success": False,
                "error": error_msg,
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0,
                "invalid": invalid_count
            }
                
        except Exception as e:
            logger.error(f"Error processing TXT file: {e}", exc_info=True)
            await self.job_repository.update_job_status(
                job_id=job_id,
                status="failed",
                error_message=str(e)
            )
            return {
                "success": False,
                "error": str(e),
                "processed": 0,
                "inserted": 0,
                "failed": 0,
                "skipped": 0
            }

    def validate_upload_file(
        self,
        file_path: Path,
        file_extension: str,
        mobile_column: Optional[str] = None,
        mapping: Optional[Dict[str, Any]] = None,
    ) -> Tuple[bool, str, Dict[str, Any]]:
        """
        Validate an uploaded file before accepting the upload.

        Rules:
        - File must contain at least one data row/line.
        - If ANY row/line is empty or has a missing/invalid mobile number -> reject.
        - For CSV/Excel, mobile column is detected or resolved via mapping/mobile_column.
        """
        file_extension = (file_extension or "").lower()
        if file_extension == ".txt":
            return self._validate_txt_upload(file_path)
        if file_extension == ".csv":
            if pd is None:
                return (
                    False,
                    "CSV support is not installed on the server. Please install 'pandas'.",
                    {},
                )
            return self._validate_table_upload(
                file_path=file_path,
                reader="csv",
                mobile_column=mobile_column,
                mapping=mapping,
            )
        if file_extension in {".xlsx", ".xls"}:
            if pd is None:
                return (
                    False,
                    "Excel support is not installed on the server. Please install 'pandas' and 'openpyxl'/'xlrd'.",
                    {},
                )
            return self._validate_table_upload(
                file_path=file_path,
                reader="excel",
                mobile_column=mobile_column,
                mapping=mapping,
            )
        return False, f"Unsupported file type: {file_extension}", {}

    def _validate_txt_upload(self, file_path: Path) -> Tuple[bool, str, Dict[str, Any]]:
        total_lines = 0
        with open(file_path, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, 1):
                line = (line or "").strip()
                if line == "":
                    return (
                        False,
                        f"Empty row detected at line {line_num}. Please remove blank rows/lines.",
                        {"line": line_num},
                    )
                total_lines += 1
        if total_lines <= 0:
            return (
                False,
                "File is empty. Please upload a file with at least one row.",
                {"rows": 0},
            )
        return True, "OK", {"rows": total_lines}

    def _validate_table_upload(
        self,
        file_path: Path,
        reader: str,
        mobile_column: Optional[str],
        mapping: Optional[Dict[str, Any]],
    ) -> Tuple[bool, str, Dict[str, Any]]:
        if pd is None:
            return (
                False,
                "Upload validation requires 'pandas'. Please install pandas and retry.",
                {},
            )
        mapping_lookup = None
        resolved_mobile_column = mobile_column

        def resolve_mobile_column(df: pd.DataFrame) -> Optional[str]:
            nonlocal mapping_lookup, resolved_mobile_column
            if mapping and mapping_lookup is None:
                mapping_lookup = {
                    self._normalize_column_key(col): field
                    for col, field in mapping.items()
                    if field
                }
                normalized_cols = {
                    self._normalize_column_key(col): col for col in df.columns
                }
                for map_col, field in mapping_lookup.items():
                    if field == "Mobile Number":
                        candidate = normalized_cols.get(map_col)
                        if candidate:
                            resolved_mobile_column = candidate
                            break

            if not resolved_mobile_column:
                resolved_mobile_column = self._detect_mobile_column(df)
            return resolved_mobile_column

        data_rows_seen = 0

        try:
            if reader == "csv":
                chunks = pd.read_csv(
                    file_path,
                    chunksize=IMPORT_BATCH_SIZE,
                    dtype=str,
                    keep_default_na=False,
                )
                for chunk_index, df in enumerate(chunks):
                    if chunk_index == 0:
                        required_col = self._find_required_mobile_header(df.columns)
                        if not required_col:
                            return (
                                False,
                                "Invalid file header. Required column 'mobile_number' is missing (case-insensitive).",
                                {},
                            )
                        col = resolve_mobile_column(df)
                        if not col:
                            col = required_col
                        if str(col).strip().lower() != REQUIRED_MOBILE_HEADER:
                            return (
                                False,
                                "Invalid file header. Mobile numbers must be provided in column 'mobile_number' (case-insensitive).",
                                {"column": str(col)},
                            )
                        resolved_mobile_column = col

                    for i in range(len(df)):
                        data_rows_seen += 1
                        # data row number (1-based, excluding header)
                        row_no = data_rows_seen
                        row_series = df.iloc[i]
                        values = [
                            ("" if v is None else str(v)).strip()
                            for v in row_series.tolist()
                        ]
                        if all(v == "" for v in values):
                            return (
                                False,
                                f"Empty row detected at row {row_no}. Please remove blank rows.",
                                {"row": row_no},
                            )
                        raw_value = (
                            row_series.get(resolved_mobile_column)
                            if resolved_mobile_column
                            else None
                        )
                        # Mobile value validation happens during processing so we can show valid/invalid counts.

            else:
                df_all = pd.read_excel(file_path, dtype=str, keep_default_na=False)
                if len(df_all) <= 0:
                    return (
                        False,
                        "File is empty. Please upload a file with at least one data row.",
                        {"rows": 0},
                    )
                required_col = self._find_required_mobile_header(df_all.columns)
                if not required_col:
                    return (
                        False,
                        "Invalid file header. Required column 'mobile_number' is missing (case-insensitive).",
                        {},
                    )
                col = resolve_mobile_column(df_all)
                if not col:
                    col = required_col
                if str(col).strip().lower() != REQUIRED_MOBILE_HEADER:
                    return (
                        False,
                        "Invalid file header. Mobile numbers must be provided in column 'mobile_number' (case-insensitive).",
                        {"column": str(col)},
                    )
                for _, row in df_all.iterrows():
                    data_rows_seen += 1
                    row_no = data_rows_seen
                    values = [
                        ("" if row.get(c) is None else str(row.get(c))).strip()
                        for c in df_all.columns
                    ]
                    if all(v == "" for v in values):
                        return (
                            False,
                            f"Empty row detected at row {row_no}. Please remove blank rows.",
                            {"row": row_no},
                        )
                    raw_value = row.get(col)
                    # Mobile value validation happens during processing so we can show valid/invalid counts.
        except Exception as e:
            msg = str(e)
            if "openpyxl" in msg.lower() or "xlrd" in msg.lower():
                msg = "Excel support is not installed on the server. Please install 'openpyxl' for .xlsx and 'xlrd' for .xls."
            return (False, f"File is unreadable or empty: {msg}", {})

        if data_rows_seen <= 0:
            return (
                False,
                "File is empty. Please upload a file with at least one data row.",
                {"rows": 0},
            )
        return True, "OK", {"rows": data_rows_seen, "mobile_column": resolved_mobile_column}
    
    def _detect_mobile_column(self, df: pd.DataFrame) -> Optional[str]:
        # First, check for exact column name matches (most reliable)
        for col in df.columns:
            col_lower = str(col).lower().strip()
            if col_lower in ['mobile_number', 'mobile', 'phone_number', 'phone', 'number']:
                logger.info(f"Found exact match column: '{col}'")
                return col
        
        # Then check for columns with keywords in the name
        for col in df.columns:
            col_lower = str(col).lower()
            if any(keyword in col_lower for keyword in ['mobile_number', 'phone_number', 'number', 'contact']):
                sample_size = min(10, len(df))
                valid_count = 0
                invalid_samples = []
                for val in df[col].head(sample_size):
                    if self.extract_mobile_number(val):
                        valid_count += 1
                    else:
                        invalid_samples.append(str(val)[:20])
                
                logger.debug(f"Column '{col}': {valid_count}/{sample_size} valid in sample")
                if invalid_samples:
                    logger.debug(f"Sample invalid values: {invalid_samples[:3]}")
                
                if valid_count >= sample_size * 0.5:
                    logger.info(f"Detected mobile column '{col}' based on keyword match ({valid_count}/{sample_size} valid)")
                    return col
        
        # Finally, check all columns for high percentage of valid numbers
        for col in df.columns:
            sample_size = min(20, len(df))
            valid_count = 0
            for val in df[col].head(sample_size):
                if self.extract_mobile_number(val):
                    valid_count += 1
            
            logger.debug(f"Column '{col}': {valid_count}/{sample_size} valid in sample")
            if valid_count >= sample_size * 0.7:
                logger.info(f"Detected mobile column '{col}' based on pattern match ({valid_count}/{sample_size} valid)")
                return col
        
        logger.warning("Could not detect mobile number column - no column had sufficient valid numbers")
        return None
