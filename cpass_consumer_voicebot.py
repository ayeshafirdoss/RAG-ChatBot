import json, pika, redis, requests
from datetime import datetime

from utils.config import (
    apply_servers_to_environ,
    get_cpass_config,
    get_rabbitmq_config,
    get_redis_host,
    get_redis_port,
)

apply_servers_to_environ()

# CPASS RabbitMQ + API — from config/servers.yaml (cpass / rabbitmq blocks).
_rmq = get_rabbitmq_config()
HOST = str(_rmq.get("host") or "").strip()
PORT = int(_rmq.get("port") or 5672)
VHOST = str(_rmq.get("vhost") or "cpass_vhost").strip()
USER = str(_rmq.get("username") or "cpass_user").strip()
PASSWORD = str(_rmq.get("password") or "")
EXCHANGE = str(_rmq.get("exchange") or "cpass_events").strip()
QUEUE = str(_rmq.get("queue") or "cpass_updates_voicebot").strip()

_cpass = get_cpass_config()
CPASS_BASE_URL = str(_cpass.get("base_url") or "https://cpass.deepijatel.in/api/v2").rstrip("/")
CPASS_MODULE_ID = str((_cpass.get("voicebot") or {}).get("module_id") or "4")

if not HOST:
    raise SystemExit("rabbitmq.host missing in config/servers.yaml")

redis_client = redis.StrictRedis(
    host=get_redis_host(),
    port=get_redis_port(),
    db=0,
    decode_responses=True,
)

def fetch_and_cache_pricing(tenant_id):
    """Get pricing from CPASS and save to Redis"""
    try:
        resp = requests.post(
            f"{CPASS_BASE_URL}/billing/pricing-response",
            json={"tenant_id": tenant_id, "module_id": CPASS_MODULE_ID},
            timeout=20
        )
        redis_client.set(f"pricing:{tenant_id}", json.dumps({
            "tenant_id": tenant_id,
            "pricing_response": resp.json(),
            "updated_at": datetime.utcnow().isoformat()
        }))
        print(f"✅ Cached pricing for {tenant_id}")
    except Exception as e:
        print(f"❌ Failed: {e}")

def on_message(ch, method, props, body):
    data = json.loads(body)
    tenant_id = data.get('tenant_id')
    if tenant_id:
        fetch_and_cache_pricing(tenant_id)
    ch.basic_ack(delivery_tag=method.delivery_tag)

# Start consumer
creds = pika.PlainCredentials(USER, PASSWORD)
params = pika.ConnectionParameters(host=HOST, port=PORT, virtual_host=VHOST, credentials=creds)
conn = pika.BlockingConnection(params)
ch = conn.channel()
ch.queue_declare(queue=QUEUE, durable=True)
ch.queue_bind(queue=QUEUE, exchange=EXCHANGE, routing_key='#')
ch.basic_consume(queue=QUEUE, on_message_callback=on_message, auto_ack=False)
print(f"👂 Listening on {HOST}:{PORT}/{VHOST} queue={QUEUE} exchange={EXCHANGE}...")
ch.start_consuming()
