# /var/www/html/livekit/services/voicebot_price_listener.py
import pika
import json
import logging
import threading
import time
from pathlib import Path
import sys
from typing import Dict, Any, Optional
# Add project root to path
sys.path.append(str(Path(__file__).parent.parent))

from utils.config import get_rabbitmq_config, get_cpass_config

logger = logging.getLogger(__name__)


class VoicebotPriceListener:
    """Listen to CPASS price updates via RabbitMQ for voicebot"""
    
    def __init__(self, redis_client):
        self.redis_client = redis_client
        self.running = False
        self.connection = None
        self.channel = None
        self.thread = None
        
        # Load RabbitMQ / CPASS from config/servers.yaml (overlays config.yaml)
        rabbitmq_config = get_rabbitmq_config()
        
        self.host = rabbitmq_config.get('host', 'cpass.deepijatel.in')
        self.port = rabbitmq_config.get('port', 5672)
        self.vhost = rabbitmq_config.get('vhost', 'cpass_vhost')
        self.exchange = rabbitmq_config.get('exchange', 'cpass_events')
        self.username = rabbitmq_config.get('username', 'cpass_user')
        self.password = rabbitmq_config.get('password', '')

        cpass_config = get_cpass_config()
        voicebot_config = cpass_config.get('voicebot', {})
        self.module_id = voicebot_config.get('module_id', 29)
        
        logger.info(f"📡 RabbitMQ configured: {self.host}:{self.port}/{self.vhost}")
    
    def start(self):
        """Start listening to RabbitMQ events in background"""
        if self.running:
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._listen, daemon=True)
        self.thread.start()
        logger.info("✅ Voicebot price listener started")
    
    def _listen(self):
        """Listen for messages (runs in background thread)"""
        while self.running:
            try:
                self._connect_and_consume()
            except Exception as e:
                logger.error(f"RabbitMQ connection error: {e}")
                time.sleep(5)  # Wait before reconnect
    
    def _connect_and_consume(self):
        """Connect to RabbitMQ and start consuming"""
        # Connect
        credentials = pika.PlainCredentials(self.username, self.password)
        parameters = pika.ConnectionParameters(
            host=self.host,
            port=self.port,
            virtual_host=self.vhost,
            credentials=credentials,
            heartbeat=60
        )
        
        self.connection = pika.BlockingConnection(parameters)
        self.channel = self.connection.channel()
        
        # Declare exchange
        self.channel.exchange_declare(
            exchange=self.exchange,
            exchange_type='topic',
            durable=True
        )
        
        # Create queue for voicebot
        result = self.channel.queue_declare(
            queue='voicebot_price_queue',
            durable=True
        )
        
        # Bind to price update events
        self.channel.queue_bind(
            exchange=self.exchange,
            queue='voicebot_price_queue',
            routing_key='meta.price.updated'
        )
        
        logger.info("📡 Connected to RabbitMQ, waiting for price updates...")
        
        # Start consuming
        self.channel.basic_consume(
            queue='voicebot_price_queue',
            on_message_callback=self._on_message,
            auto_ack=False
        )
        
        self.channel.start_consuming()
    
    def _on_message(self, channel, method, properties, body):
        """Handle incoming price update messages"""
        try:
            event = json.loads(body)
            logger.info(f"📨 Received RabbitMQ event: {event}")
            
            # Check if it's voicebot module
            if event.get('module_id') == self.module_id:
                tenant_id = event.get('tenant_id')
                rate = event.get('rate_per_minute') or event.get('rate') or event.get('price_per_minute')

                if tenant_id and rate is not None:
                    try:
                        from services.voicebot_pricing import cache_voicebot_rate
                        cache_voicebot_rate(str(tenant_id), float(rate), event if isinstance(event, dict) else None)
                        logger.info(f"✅ Voicebot rate updated from RabbitMQ for tenant {tenant_id}: {rate}")
                    except Exception as cache_err:
                        logger.warning(f"Failed to cache RabbitMQ rate: {cache_err}")
                        # Fall back to clearing stale cache
                        redis_key = f"voicebot_pricing:{tenant_id}"
                        self.redis_client.delete(redis_key)
                        self.redis_client.delete(f"voicebot_pricing:{tenant_id}:rate")
                elif tenant_id:
                    # Price updated but no rate in event — clear cache so next call refetches CPASS
                    redis_key = f"voicebot_pricing:{tenant_id}"
                    self.redis_client.delete(redis_key)
                    self.redis_client.delete(f"voicebot_pricing:{tenant_id}:rate")
                    logger.info(f"✅ Voicebot pricing cache cleared for tenant: {tenant_id}")
                else:
                    # If no tenant_id, clear ALL voicebot pricing from Redis
                    self._clear_all_voicebot_pricing()
                    logger.info("✅ All voicebot pricing cache cleared")
            
            # Acknowledge message
            channel.basic_ack(delivery_tag=method.delivery_tag)
            
        except Exception as e:
            logger.error(f"Error processing RabbitMQ message: {e}")
            channel.basic_nack(delivery_tag=method.delivery_tag, requeue=True)
    
    def _clear_all_voicebot_pricing(self):
        """Clear all voicebot pricing keys from Redis"""
        try:
            keys = self.redis_client.keys("voicebot_pricing:*")
            if keys:
                self.redis_client.delete(*keys)
                logger.info(f"Cleared {len(keys)} voicebot pricing keys")
        except Exception as e:
            logger.error(f"Error clearing Redis keys: {e}")
    
    def stop(self):
        """Stop the listener"""
        self.running = False
        if self.channel:
            try:
                self.channel.stop_consuming()
            except:
                pass
        if self.connection:
            try:
                self.connection.close()
            except:
                pass
        logger.info("Voicebot price listener stopped")
def get_rate_from_rabbitmq(tenant_id: str):
    try:
        import pika
        import json
        from services.redis_service import get_redis_service

        rabbitmq_config = get_rabbitmq_config()
        cpass_config = get_cpass_config()
        voicebot_config = cpass_config.get('voicebot', {})
        module_id = voicebot_config.get('module_id', 29)

        credentials = pika.PlainCredentials(
            rabbitmq_config.get('username', 'cpass_user'),
            rabbitmq_config.get('password', '')
        )
        parameters = pika.ConnectionParameters(
            host=rabbitmq_config.get('host', 'cpass.deepijatel.in'),
            port=rabbitmq_config.get('port', 5672),
            virtual_host=rabbitmq_config.get('vhost', 'cpass_vhost'),
            credentials=credentials,
            heartbeat=60
        )
        
        connection = pika.BlockingConnection(parameters)
        channel = connection.channel()
        
        # Declare queue
        channel.queue_declare(queue='voicebot_price_queue', durable=True)
        
        # Get a single message
        method_frame, header_frame, body = channel.basic_get('voicebot_price_queue')
        
        if method_frame:
            event = json.loads(body)
            if event.get('module_id') == module_id:
                rate = event.get('rate_per_minute')
                if rate:
                    # Store in Redis for next time
                    redis_service = get_redis_service()
                    redis_key = f"voicebot_pricing:{tenant_id}:rate"
                    redis_service.client.set(redis_key, str(rate))
                    channel.basic_ack(delivery_tag=method_frame.delivery_tag)
                    connection.close()
                    return float(rate)
            channel.basic_nack(delivery_tag=method_frame.delivery_tag)
        
        connection.close()
        return None
        
    except Exception as e:
        logger.error(f"RabbitMQ rate lookup failed: {e}")
        return None
