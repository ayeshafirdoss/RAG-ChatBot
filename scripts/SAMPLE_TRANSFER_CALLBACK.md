# Sample Transfer Callback API — quick test guide

## 1) Start the sample API

```bash
cd /var/www/html/livekit
./venv/bin/python3 scripts/sample_transfer_callback_api.py
```

Listens on **port 9810**.

## 2) Manual curl (ConVoxCCS-style)

```bash
curl --location 'http://127.0.0.1:9810/ConVoxCCS/rest/Customer_Case_Tracking_API' \
  --header 'Content-Type: application/json' \
  --header 'Access-Token: PROD_MIAGCSqGSIb3DQEHAqCAMIACAQExC' \
  --data '{
    "action": "customer_case_tracking",
    "crm_case_tracking_number": "CRM123456",
    "phone_number": "9876543210",
    "customer_name": "John Doe",
    "customer_cif_number": "CIF98765",
    "customer_intent": "Balance Enquiry",
    "authentication_status": "passed",
    "uniq_id": "UNQ123456900"
  }'
```

## 3) Manual curl (LiveKit transfer-notify default body)

```bash
curl --location 'http://127.0.0.1:9810/ConVoxCCS/rest/Customer_Case_Tracking_API' \
  --header 'Content-Type: application/json' \
  --header 'Access-Token: PROD_MIAGCSqGSIb3DQEHAqCAMIACAQExC' \
  --data '{
    "event": "transfer",
    "call_sid": "02e79479-f3ff-4413-bab1-7b0f36b68de8",
    "from_number": "919502076744",
    "to_number": "4065199626",
    "transfer_to": "9948272799",
    "mode": "cold",
    "reason": "caller_requested_agent",
    "mediantip": "192.168.0.184",
    "tenant_id": "vCzmjX6RosRe3HtUXfqdgZzlNXIIsxyW1vB",
    "vendor_id": "5"
  }'
```

## 4) Configure Vendor → Transfer Notify API

In **Vendor Configuration**:

| Field | Value |
|--------|--------|
| Enable transfer notify | ON |
| API URL | `http://127.0.0.1:9810/ConVoxCCS/rest/Customer_Case_Tracking_API` |
| Method | `POST` |

### Optional headers / body mapping (to match ConVoxCCS fields)

Add Transfer Notify params:

| Location | Key | Value |
|----------|-----|--------|
| header | `Access-Token` | `PROD_MIAGCSqGSIb3DQEHAqCAMIACAQExC` |
| body | `action` | `customer_case_tracking` |
| body | `phone_number` | `{{from_number}}` |
| body | `uniq_id` | `{{call_sid}}` |
| body | `customer_intent` | `{{reason}}` |
| body | `crm_case_tracking_number` | `{{call_sid}}` |
| body | `authentication_status` | `passed` |

(Default transfer fields are still merged into the JSON body by LiveKit.)

## 5) Inspect received callbacks

```bash
curl -s 'http://127.0.0.1:9810/ConVoxCCS/rest/Customer_Case_Tracking_API/recent' | jq .
tail -f /var/www/html/livekit/logs/transfer_callback_samples/$(date +%F).jsonl
```

## Production note

Replace `127.0.0.1:9810` with the real call-center host, e.g.:

`https://<Server_IP>/ConVoxCCS/rest/Customer_Case_Tracking_API`
