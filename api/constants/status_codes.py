"""
API Status Codes
All API responses use LK*** format status codes
"""

# Success codes (LK001-LK099)
LK001 = "LK001"  # Success - Single call connected
LK002 = "LK002"  # Success - Bulk calls initiated
LK003 = "LK003"  # Success - File upload accepted
LK004 = "LK004"  # Success - Job status retrieved
LK005 = "LK005"  # Success - Trunk operation succeeded

# Client error codes (LK100-LK199)
LK100 = "LK100"  # Bad Request - Missing filename
LK101 = "LK101"  # Bad Request - Invalid file type
LK102 = "LK102"  # Bad Request - Missing required field
LK103 = "LK103"  # Bad Request - Invalid request data
LK104 = "LK104"  # Bad Request - At least one phone number required
LK105 = "LK105"  # Bad Request - Validation error
LK106 = "LK106"  # Too Many Requests - Rate limit exceeded
LK107 = "LK107"  # Service Unavailable - Channel capacity exhausted
LK108 = "LK108"  # Not Found / Unavailable - DID or trunk unavailable
LK109 = "LK109"  # Conflict - Duplicate idempotency request

# Not Found codes (LK200-LK299)
LK200 = "LK200"  # Not Found - Job not found
LK201 = "LK201"  # Not Found - Resource not found

# Authentication error codes (LK400-LK499)
LK401 = "LK401"  # Unauthorized - Invalid API key or token
LK402 = "LK402"  # Unauthorized - Token generation failed

# Server error codes (LK300-LK399)
LK300 = "LK300"  # Internal Server Error - Call connection failed
LK301 = "LK301"  # Internal Server Error - File processing failed
LK302 = "LK302"  # Internal Server Error - Job status retrieval failed
LK303 = "LK303"  # Internal Server Error - General server error

# Status code descriptions
STATUS_CODE_DESCRIPTIONS = {
    # Success
    LK001: "Call connected successfully",
    LK002: "Bulk calls initiated successfully",
    LK003: "File uploaded and processing started",
    LK004: "Job status retrieved successfully",
    LK005: "Trunk operation succeeded",
    
    # Client errors
    LK100: "Filename is required",
    LK101: "Invalid file type. Only CSV and TXT files are allowed",
    LK102: "Missing required field",
    LK103: "Invalid request data",
    LK104: "At least one phone number is required",
    LK105: "Request validation error",
    LK106: "Rate limit exceeded",
    LK107: "Channel capacity exhausted",
    LK108: "DID or trunk unavailable",
    LK109: "Duplicate request",
    
    # Not found
    LK200: "Job not found",
    LK201: "Resource not found",
    
    # Authentication errors
    LK401: "Invalid API key or token",
    LK402: "Token generation failed",
    
    # Server errors
    LK300: "Call connection failed",
    LK301: "File processing failed",
    LK302: "Job status retrieval failed",
    LK303: "Internal server error",
}
